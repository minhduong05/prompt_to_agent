"""Kiểm tra API qua ASGI; override dependency để không gọi LLM thật."""

import asyncio
import json
import unittest

from app.clients.catalog import CatalogError
from app.clients.llm import LLMConfigurationError, LLMConnectionError
from app.schemas.profile import AgentProfile, KeyDescription
from app.schemas.builder import BuilderAgentPayload
from app.schemas.responses import CreateProfileResponse, CreationFeedback, MissingInformation
from main import app, get_profile_service


async def call_api(body):
    messages = []

    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/v1/agent-profiles", "raw_path": b"/v1/agent-profiles",
        "query_string": b"", "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "server": ("test", 80), "client": ("127.0.0.1", 1234),
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=3)
    status = next(message["status"] for message in messages if message["type"] == "http.response.start")
    data = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return status, json.loads(data)


class ApiTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    async def test_response_comes_from_service_with_normalized_prompt(self):
        for blocked in (False, True):
            information = [MissingInformation(field="crm", reason="Unknown CRM", question="Which CRM?")] if blocked else []
            feedback = CreationFeedback(
                can_build=not blocked, missing_information=information, user_message="Service feedback",
            )
            response = CreateProfileResponse(
                request_id="request-123", status=feedback.status, creation_feedback=feedback,
                builder_payload=None if blocked else BuilderAgentPayload(
                    name="Service profile", description="Service description", instructions="Service instructions",
                    provider="CRM", model="azure/gpt-4.1-mini", tools=[],
                    conversation_starters=["Start"],
                ),
                profile=AgentProfile(
                    provider="CRM", model="azure/gpt-4.1-mini",
                    model_selection_reason="Test model selection, no real API call.",
                    name="Service profile", description="Service description", instructions="Service instructions",
                    agent_input=KeyDescription(key="request", description="Request"),
                    agent_output=KeyDescription(key="result", description="Result"),
                ),
            )

            class FakeService:
                async def create(self, prompt, clarifications=None):
                    self.prompt = prompt
                    return response

            service = FakeService()
            app.dependency_overrides[get_profile_service] = lambda: service
            status, data = await call_api({"prompt": "  Read CRM  "})
            self.assertEqual(status, 200)
            self.assertEqual(service.prompt, "Read CRM")
            self.assertEqual(data, response.model_dump(mode="json"))

    async def test_bad_input_does_not_call_service(self):
        class UnusedService:
            async def create(self, prompt, clarifications=None):
                raise AssertionError("Invalid request must not reach the service")

        app.dependency_overrides[get_profile_service] = lambda: UnusedService()
        for body in ({}, {"prompt": "   "}, {"prompt": "x" * 12001}):
            with self.subTest(body_length=len(str(body))):
                status, _ = await call_api(body)
                self.assertEqual(status, 422)

    async def test_api_clarification_roundtrip_returns_only_ready_builder_payload(self):
        from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
        from app.config import Settings
        from app.services.profile_creation import ProfileCreationService
        from app.services.resource_retriever import ResourceRetriever
        from examples.builder_payload_demo import DemoLLM, PROMPT

        client = DemoLLM()
        service = ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), client, Settings(),
        )
        app.dependency_overrides[get_profile_service] = lambda: service
        status, first = await call_api({"prompt": PROMPT})
        self.assertEqual(status, 200)
        self.assertEqual(first["status"], "needs_clarification")
        self.assertIsNone(first["builder_payload"])
        self.assertIsNone(first["profile"]["skills"])
        answers = [{"task_id": "read", "field": "crm_system", "answer": "CRM nội bộ VietinBank"}]
        status, ready = await call_api({"prompt": PROMPT, "clarifications": answers})
        self.assertEqual(status, 200)
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(set(ready["builder_payload"]), {
            "name", "description", "instructions", "provider", "model", "model_parameters",
            "tools", "conversation_starters",
        })
        self.assertEqual(json.loads(client.calls[3][1].content)["clarifications"], answers)
        self.assertIn("CRM nội bộ VietinBank", ready["builder_payload"]["instructions"])
        self.assertIsNone(ready["profile"]["skills"])

    async def test_technical_errors_are_not_business_feedback_or_secret_leaks(self):
        for exception, expected in (
            (LLMConnectionError("sensitive-upstream-detail"), 502),
            (LLMConfigurationError("sensitive-upstream-detail"), 503),
            (CatalogError("sensitive-upstream-detail"), 503),
        ):
            class BrokenService:
                async def create(self, prompt, clarifications=None):
                    raise exception

            app.dependency_overrides[get_profile_service] = lambda: BrokenService()
            status, data = await call_api({"prompt": "Read CRM"})
            self.assertEqual(status, expected)
            self.assertNotIn("sensitive-upstream-detail", json.dumps(data))
            self.assertNotIn("profile", data)

    async def test_configuration_error_in_dependency_is_handled(self):
        def unavailable():
            raise LLMConfigurationError("No configured model")

        app.dependency_overrides[get_profile_service] = unavailable
        status, _ = await call_api({"prompt": "Read CRM"})
        self.assertEqual(status, 503)

    def test_openapi_documents_real_response_and_technical_errors(self):
        endpoint = app.openapi()["paths"]["/v1/agent-profiles"]["post"]
        response = endpoint["responses"]["200"]
        self.assertTrue(response["content"]["application/json"]["schema"]["$ref"].endswith("CreateProfileResponse"))
        self.assertIn("502", endpoint["responses"])
        self.assertIn("503", endpoint["responses"])
        self.assertFalse(any(parameter["name"] == "demo_case" for parameter in endpoint.get("parameters", [])))
