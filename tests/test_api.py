"""Kiểm tra API qua ASGI; override dependency để không gọi LLM thật."""

import asyncio
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.clients.catalog import CatalogError
from app.clients.llm import ChatMessage, LLMConfigurationError, LLMConnectionError
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import MissingInformation
from app.services.conversation_store import ConversationConflictError, ConversationState, ConversationStore, ConversationStoreError
from main import app, get_profile_service


async def call_api(body, *, method="POST", path="/v1/agent-profiles", request_key=None):
    messages = []

    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "scheme": "http",
        "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "server": ("test", 80), "client": ("127.0.0.1", 1234),
    }
    if request_key is not None:
        scope["headers"].append((b"idempotency-key", request_key.encode()))
    await asyncio.wait_for(app(scope, receive, send), timeout=3)
    status = next(message["status"] for message in messages if message["type"] == "http.response.start")
    data = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    if method == "GET":
        return status, dict(messages[0]["headers"]), data
    return status, json.loads(data)


class ApiTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    async def test_studio_entrypoint_and_isolated_builder(self):
        code, headers, _ = await call_api(None, method="GET", path="/")
        self.assertIn(code, (302, 307))
        self.assertEqual(headers[b"location"], b"/chat-lab")
        code, headers, html = await call_api(None, method="GET", path="/chat-lab")
        self.assertEqual((code, headers[b"cache-control"]), (200, b"no-store"))
        self.assertIn(b"lab.js", html)
        self.assertEqual((await call_api(None, method="GET", path="/api/agents"))[0], 404)

    async def test_service_configuration_errors(self):
        body = {"conversation_id": "local", "message": "Read CRM"}
        with patch("main.Settings.from_env", side_effect=ValueError("hidden")):
            status, data = await call_api(body)
            self.assertEqual(status, 503)
            self.assertNotIn("hidden", data["detail"])
        with patch("main.Settings.from_env", return_value=Settings()):
            status, data = await call_api(body)
            self.assertEqual(status, 503)
            self.assertIn("LLM", data["detail"])

    async def test_conversation_errors_keep_http_status(self):
        for error, code in [(ConversationConflictError("conflict"), 409),
                            (ConversationStoreError("store"), 503)]:
            class Unavailable:
                async def create_from_turn(self, request):
                    raise error

            app.dependency_overrides[get_profile_service] = Unavailable
            status, data = await call_api({"conversation_id": "local", "message": "Read CRM"})
            self.assertEqual((status, data), (code, {"detail": str(error)}))

    async def test_retry_key_persists_across_instances_and_is_scoped_to_conversation(self):
        from app.clients.mock_catalog import create_mock_catalogs
        from app.services.profile_creation import ProfileCreationService
        from app.services.resource_retriever import ResourceRetriever
        from examples.run_chat_lab import LabDemoLLM

        temp = self.enterContext(TemporaryDirectory())
        cfg = Settings(conversation_db_path=Path(temp) / "api.db")
        llm = LabDemoLLM()
        app.dependency_overrides[get_profile_service] = lambda: ProfileCreationService(
            ResourceRetriever(*create_mock_catalogs()), llm, cfg,
        )
        msg = dict(conversation_id="a", message="Tạo trợ lý hỏi đáp")
        first = await call_api(msg, request_key="key-1")
        self.assertEqual(first[0], 200)
        self.assertEqual(len(llm.calls), 3)
        self.assertEqual(await call_api(msg, request_key="key-1"), first)
        self.assertEqual((await call_api(dict(msg, message="Khác"), request_key="key-1"))[0], 409)
        self.assertEqual((await call_api(msg, request_key=" "))[0], 422)
        self.assertEqual(len(llm.calls), 3)
        second = await call_api(msg, request_key="key-2")
        self.assertEqual(second[1]["revision"], 2)
        self.assertEqual(await call_api(msg, request_key="key-1"), first)
        self.assertEqual((await call_api(dict(msg, conversation_id="b"), request_key="key-1"))[1]["revision"], 1)
        self.assertEqual((await call_api(msg))[1]["revision"], 3)

    async def test_bad_input_does_not_call_service(self):
        class UnusedService:
            async def create_from_turn(self, request):
                raise AssertionError("Invalid request must not reach the service")

        app.dependency_overrides[get_profile_service] = lambda: UnusedService()
        for body in (
            {},
            {"prompt": "old format"},
            {"messages": [{"role": "user", "content": "old format"}]},
            {"conversation_id": "chat", "message": "   "},
            {"conversation_id": "chat", "message": "\u200b\ufeff"},
            {"conversation_id": "\u2060", "message": "test"},
            {"conversation_id": "   ", "message": "request"},
            {"conversation_id": "chat", "message": "x" * 12001},
            {"conversation_id": "chat", "message": "request", "clarifications": []},
        ):
            with self.subTest(body_length=len(str(body))):
                status, _ = await call_api(body)
                self.assertEqual(status, 422)

    async def test_technical_errors_are_not_business_feedback_or_secret_leaks(self):
        for exception, expected in (
            (LLMConnectionError("sensitive-upstream-detail"), 502),
            (LLMConfigurationError("sensitive-upstream-detail"), 503),
            (CatalogError("sensitive-upstream-detail"), 503),
        ):
            class BrokenService:
                async def create_from_turn(self, request):
                    raise exception

            app.dependency_overrides[get_profile_service] = lambda: BrokenService()
            status, data = await call_api({"conversation_id": "chat", "message": "Read CRM"})
            self.assertEqual(status, expected)
            self.assertNotIn("sensitive-upstream-detail", json.dumps(data))
            self.assertNotIn("profile", data)

    async def test_conversation_questions_and_profile_updates_use_the_same_request(self):
        from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
        from app.services.profile_creation import ProfileCreationService
        from app.services.resource_retriever import ResourceRetriever
        from examples.builder_payload_demo import DemoLLM, PROMPT

        class TurnLLM(DemoLLM):
            async def generate(self, messages):
                context = json.loads(messages[1].content)
                result = json.loads(await super().generate(messages))
                if "previous_requirements" not in context:
                    return json.dumps(result)
                previous = context["previous_requirements"]
                if previous:
                    result = previous
                    result["missing_information"] = []
                    crm = context["message"]
                    if crm == "Quay lại CRM lúc đầu":
                        crm = next(item["content"] for item in context["history"]
                                   if item["role"] == "user" and item["content"].startswith("CRM "))
                    result["constraints"] = ["Chỉ đọc", f"Nguồn CRM: {crm}"]
                return json.dumps(result)

        with TemporaryDirectory() as directory:
            settings = Settings(conversation_db_path=Path(directory) / "conversation.sqlite3")
            client = TurnLLM()

            def service():
                return ProfileCreationService(ResourceRetriever(MockToolCatalog(), MockSkillhub()), client, settings)

            app.dependency_overrides[get_profile_service] = service
            with patch.object(ResourceRetriever, "retrieve", side_effect=AssertionError("Catalog called too early")):
                status, initial = await call_api({"conversation_id": "a", "message": PROMPT})
            self.assertEqual(status, 200)
            self.assertEqual(initial["conversation_id"], "a")
            self.assertEqual(initial["revision"], 1)
            self.assertEqual(initial["status"], "needs_clarification")
            self.assertEqual(initial["assistant_message"]["role"], "assistant")
            self.assertIsNone(initial["profile"])
            self.assertEqual(len(client.calls), 1)
            self.assertIsNone(initial["builder_payload"])

            status, resolved = await call_api({"conversation_id": "a", "message": "  CRM VietinBank  "})
            self.assertEqual(status, 200)
            self.assertEqual(resolved["revision"], 2)
            self.assertIn("CRM VietinBank", resolved["builder_payload"]["instructions"])
            context = json.loads(client.calls[1][1].content)
            self.assertEqual(context["message"], "CRM VietinBank")
            self.assertEqual(context["history"], [
                {"role": "user", "content": PROMPT}, initial["assistant_message"],
            ])
            self.assertEqual(context["previous_assistant_message"], initial["assistant_message"]["content"])
            self.assertEqual(context["previous_requirements"]["tasks"][1]["id"], "export")

            status, revised = await call_api({"conversation_id": "a", "message": "CRM Techcombank"})
            self.assertEqual(status, 200)
            self.assertEqual(revised["revision"], 3)
            self.assertIn("CRM Techcombank", revised["builder_payload"]["instructions"])
            self.assertNotIn("CRM VietinBank", revised["builder_payload"]["instructions"])
            self.assertIn("export_excel", revised["builder_payload"]["tools"])

            status, restored = await call_api({"conversation_id": "a", "message": "Quay lại CRM lúc đầu"})
            self.assertEqual(status, 200)
            self.assertEqual(restored["revision"], 4)
            self.assertIn("CRM VietinBank", restored["builder_payload"]["instructions"])
            self.assertNotIn("CRM Techcombank", restored["builder_payload"]["instructions"])
            self.assertEqual(json.loads(client.calls[7][1].content)["history"], [
                {"role": "user", "content": PROMPT},
                initial["assistant_message"],
                {"role": "user", "content": "CRM VietinBank"},
                {"role": "user", "content": "CRM Techcombank"},
            ])

            status, fresh = await call_api({"conversation_id": "b", "message": PROMPT})
            self.assertEqual(status, 200)
            self.assertEqual(fresh["revision"], 1)
            fresh_context = json.loads(client.calls[10][1].content)
            self.assertIsNone(fresh_context["previous_requirements"])
            self.assertEqual(fresh_context["history"], [])
            self.assertEqual(service().conversations.load("a").revision, 4)

    async def test_vague_first_turn_only_asks_for_clarification(self):
        from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
        from app.services.profile_creation import ProfileCreationService
        from app.services.resource_retriever import ResourceRetriever
        from examples.builder_payload_demo import DemoLLM

        class VagueTurnLLM(DemoLLM):
            async def generate(self, messages):
                context = json.loads(messages[1].content)
                if "previous_requirements" in context:
                    return json.dumps({
                        "goal": "Tìm hiểu nhu cầu",
                        "expected_output": "Chưa rõ",
                        "missing_information": [{
                            "field": "goal", "reason": "Chưa có mục đích",
                            "question": "Bạn muốn agent giúp việc gì?",
                        }],
                    })
                return await super().generate(messages)

        with TemporaryDirectory() as directory:
            settings = Settings(conversation_db_path=Path(directory) / "conversation.sqlite3")
            service = ProfileCreationService(
                ResourceRetriever(MockToolCatalog(), MockSkillhub()), VagueTurnLLM(), settings,
            )
            app.dependency_overrides[get_profile_service] = lambda: service
            with patch.object(service.retriever, "retrieve", side_effect=AssertionError("Chưa cần catalog")):
                status, data = await call_api({"conversation_id": "vague", "message": "Tạo giúp tôi một agent"})
            self.assertEqual(status, 200)
            self.assertIsNone(data["profile"])
            self.assertEqual(data["assistant_message"]["content"], "Bạn muốn agent giúp việc gì?")
            self.assertIsNone(data["builder_payload"])

    async def test_configuration_error_in_dependency_is_handled(self):
        def unavailable():
            raise LLMConfigurationError("No configured model")

        app.dependency_overrides[get_profile_service] = unavailable
        status, _ = await call_api({"conversation_id": "chat", "message": "Read CRM"})
        self.assertEqual(status, 503)

    def test_openapi_documents_real_response_and_technical_errors(self):
        endpoint = app.openapi()["paths"]["/v1/agent-profiles"]["post"]
        response = endpoint["responses"]["200"]
        self.assertEqual(
            response["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1],
            "ConversationProfileResponse",
        )
        request_schema = endpoint["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(request_schema["$ref"].rsplit("/", 1)[-1], "ConversationTurnRequest")
        self.assertIn("502", endpoint["responses"])
        self.assertIn("503", endpoint["responses"])
        self.assertFalse(any(parameter["name"] == "demo_case" for parameter in endpoint.get("parameters", [])))


class ConversationStoreTests(unittest.TestCase):
    def test_stale_revision_does_not_overwrite_saved_requirements(self):
        with TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite3")
            original = ParsedRequirements(
                goal="Xuất Excel", expected_output="File Excel",
                missing_information=[MissingInformation(field="crm", reason="Chưa rõ", question="CRM nào?")],
            )
            store.save("chat", ConversationState(1, original, "CRM nào?"),
                       user_message="Tạo báo cáo", assistant_reply="CRM nào?")
            updated = original.model_copy(update={"constraints": ["Dùng CRM Techcombank"]})
            store.save("chat", ConversationState(2, updated, None), user_message="CRM Techcombank")
            with self.assertRaises(ConversationConflictError):
                store.save("chat", ConversationState(2, original, None), user_message="CRM khác")
            state = store.load("chat")
            self.assertEqual(state.requirements.constraints, ["Dùng CRM Techcombank"])
            self.assertEqual(state.history, (
                ChatMessage("user", "Tạo báo cáo"), ChatMessage("assistant", "CRM nào?"),
                ChatMessage("user", "CRM Techcombank"),
            ))

    def test_windowed_load_keeps_latest_complete_turns_without_deleting_any(self):
        with TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "history.db")
            req = ParsedRequirements(
                goal="CRM", expected_output="Excel",
                missing_information=[MissingInformation(field="crm", reason="Chưa rõ", question="CRM nào?")],
            )
            for i in range(1, 26):
                store.save("long", ConversationState(i, req, "CRM nào?"),
                           user_message=str(i).ljust(12000, "x"), assistant_reply="CRM nào?")
            latest = store.load("long", max_history_chars=25000)
            self.assertTrue(latest.history_truncated)
            self.assertEqual(latest.revision, 25)
            self.assertEqual(latest.requirements, req)
            entire = store.load("long")
            self.assertEqual(len(entire.history), 50)
            self.assertEqual(latest.history, entire.history[-4:])
            self.assertFalse(entire.history_truncated)

    def test_old_database_keeps_summary_and_starts_recording_new_turns(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite3"
            requirements = ParsedRequirements(
                goal="Xuất Excel", expected_output="File Excel",
                missing_information=[MissingInformation(field="crm", reason="Chưa rõ", question="CRM nào?")],
            )
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute("""CREATE TABLE conversations (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL, requirements TEXT NOT NULL, assistant_message TEXT
                )""")
                connection.execute("INSERT INTO conversations VALUES (?, ?, ?, ?)",
                                   ("chat", 3, requirements.model_dump_json(), "CRM nào?"))
            store = ConversationStore(path)
            self.assertEqual(store.load("chat"), ConversationState(3, requirements, "CRM nào?"))
            store.save("chat", ConversationState(4, requirements, "CRM nào?"),
                       user_message="Tôi chưa biết", assistant_reply="CRM nào?")
            self.assertEqual(store.load("chat").history, (
                ChatMessage("user", "Tôi chưa biết"), ChatMessage("assistant", "CRM nào?"),
            ))
