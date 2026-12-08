"""Kiểm tra feedback, generator và pipeline hoàn toàn offline."""

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.clients.llm import LLMConnectionError
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.schemas.requirements import ParsedRequirements
from app.schemas.resources import ToolResource
from app.schemas.responses import ConversationProfileResponse, CreationFeedback
from app.schemas.selection import CatalogSnapshot, ResourceSelection
from app.services.creation_feedback import build_creation_feedback
from app.services.profile_creation import ProfileCreationService
from app.services.profile_generator import ProfileGenerationError, ProfileGenerator
from app.services.resource_selector import ResourceSelector


class FakeLLM:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    async def generate(self, messages):
        self.calls.append(list(messages))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)


def requirements_data():
    return {
        "goal": "Đọc doanh thu CRM",
        "tasks": [{"id": "read", "description": "Đọc doanh thu", "required": True,
                   "required_capabilities": ["crm.revenue.read"]}],
        "runtime_inputs": [{"key": "period", "description": "Kỳ báo cáo", "required": True}],
        "expected_output": "Dữ liệu doanh thu",
    }


def proposal(status="covered"):
    return {
        "selected_tools": ["read_crm_revenue"] if status == "covered" else [],
        "selected_skills": [],
        "task_coverage": [{
            "task_id": "read", "status": status,
            "tool_names": ["read_crm_revenue"] if status == "covered" else [],
            "reason": "Kết quả đánh giá catalog",
        }],
        "uncovered_task_ids": ["read"] if status == "uncovered" else [],
    }


def catalog():
    return CatalogSnapshot(tools=[ToolResource(
        name="read_crm_revenue", description="Đọc dữ liệu CRM", version="1.0",
        binding_ref="crm-reader", capabilities=["crm.revenue.read"],
        dependencies=[], required_permissions=[], availability="available",
    )])


def profile_data(with_tool=True, provider="MyOpenAI", model="gpt-4.1-mini"):
    return {
        "name": "Agent doanh thu", "description": "Đọc doanh thu theo kỳ",
        "provider": provider, "model": model,
        "model_selection_reason": "Đề xuất theo cấu hình Builder; chưa có benchmark deployment.",
        "instructions": "Nhận kỳ báo cáo khi chạy, đọc dữ liệu và trả kết quả; báo lỗi nếu đọc thất bại.",
        "tools": [{"name": "read_crm_revenue"}] if with_tool else [], "skills": [],
        "agent_input": {"key": "request", "description": "Kỳ báo cáo cần đọc"},
        "agent_output": {"key": "revenue", "description": "Dữ liệu doanh thu"},
        "variables": {},
    }


def checked(requirements=None, snapshot=None, selection=None):
    requirements = requirements or ParsedRequirements.model_validate(requirements_data())
    snapshot = snapshot if snapshot is not None else catalog()
    result = ResourceSelector(FakeLLM(), Settings())._check_selection(
        ResourceSelection.model_validate(selection or proposal()), requirements, snapshot,
    )
    return requirements, snapshot, result


class FeedbackTests(unittest.TestCase):
    def test_runtime_input_does_not_block_and_missing_configuration_does(self):
        req, snapshot, result = checked()
        self.assertTrue(build_creation_feedback(req, result, snapshot).can_build)
        req = ParsedRequirements.model_validate({
            **requirements_data(), "missing_information": [{
                "task_id": "read", "field": "crm_system", "reason": "Chưa biết CRM",
                "question": "Bạn dùng CRM nào?",
            }],
        })
        feedback = build_creation_feedback(req, result, snapshot)
        self.assertFalse(feedback.can_build)
        self.assertEqual(feedback.status, "needs_clarification")
        self.assertIn("Bạn dùng CRM nào?", feedback.user_message)

    def test_missing_only_absent_capability_and_optional_task_does_not_block(self):
        data = requirements_data()
        data["tasks"][0]["required_capabilities"].append("report.export.xlsx")
        for required in (True, False):
            with self.subTest(required=required):
                data["tasks"][0]["required"] = required
                req, snapshot, result = checked(
                    ParsedRequirements.model_validate(data), selection=proposal("uncovered"),
                )
                feedback = build_creation_feedback(req, result, snapshot)
                self.assertEqual([item.capability for item in feedback.missing_capabilities], ["report.export.xlsx"])
                self.assertEqual(feedback.can_build, not required)
                self.assertEqual(feedback.status, "unsupported" if required else "ready")

    def test_unknown_is_not_reported_as_missing_and_optional_unknown_does_not_block(self):
        for required in (True, False):
            data = requirements_data()
            data["tasks"][0]["required"] = required
            snapshot = catalog()
            snapshot.tools[0].required_permissions = ["crm.read"]
            req, snapshot, result = checked(ParsedRequirements.model_validate(data), snapshot)
            feedback = build_creation_feedback(req, result, snapshot)
            self.assertEqual(feedback.missing_capabilities, [])
            self.assertTrue(feedback.verification_issues)
            self.assertEqual(feedback.can_build, not required)
            self.assertEqual(feedback.status, "needs_clarification" if required else "ready")
            with self.assertRaises(ValueError):
                CreationFeedback.model_validate({**feedback.model_dump(), "can_build": required})


class GeneratorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.req, self.snapshot, self.result = checked()
        self.feedback = build_creation_feedback(self.req, self.result, self.snapshot)

    async def generate(self, client, **settings):
        return await ProfileGenerator(client, Settings(**settings)).generate(
            "Đọc CRM", self.req, self.result, self.feedback,
        )

    async def test_metadata_is_rebound_from_catalog_and_context_keeps_input_contract(self):
        data = profile_data()
        data["tools"][0].update(description="Bịa mô tả", version="invented", binding_ref="invented")
        client = FakeLLM(data)
        profile = await self.generate(client)
        self.assertEqual(profile.tools[0].binding_ref, "crm-reader")
        self.assertEqual(profile.tools[0].version, "1.0")
        self.assertEqual(profile.tools[0].description, "Đọc dữ liệu CRM")
        payload = json.loads(client.calls[0][1].content)
        self.assertEqual(payload["requirements"]["runtime_inputs"][0]["key"], "period")
        self.assertTrue(payload["creation_feedback"]["can_build"])
        self.assertEqual(payload["model_catalog"]["candidates"], {"MyOpenAI": ["gpt-4.1-mini"]})
        self.assertNotIn("{{schema}}", client.calls[0][0].content)

    async def test_invalid_model_pair_or_specialized_model_requires_repair(self):
        # Chế độ default chỉ chấp nhận MyOpenAI / gpt-4.1-mini
        for provider, model in (
            ("Invented", "gpt-4.1-mini"),
            ("VietinBank AI", "azure/gpt-4.1-mini"),
            ("MyOpenAI", "gpt-5.4"),
        ):
            with self.subTest(mode="default", provider=provider, model=model):
                invalid = profile_data(provider=provider, model=model)
                client = FakeLLM(invalid, profile_data())
                result = await self.generate(client, builder_model_mode="default")
                self.assertEqual(len(client.calls), 2)
                self.assertEqual((result.provider, result.model), ("MyOpenAI", "gpt-4.1-mini"))
                self.assertEqual(result.model_parameters, {})

        # Chế độ catalog chấp nhận VietinBank AI với azure/gpt-4.1-mini và azure/gpt-5.4, loại trừ embedding
        for provider, model in (
            ("Invented", "azure/gpt-4.1-mini"),
            ("CRM", "azure/gpt-4.1-mini"),
            ("VietinBank AI", "not-a-model"),
            ("VietinBank AI", "text-embedding-3-small"),
            ("VietinBank AI", "azure/text-embedding-3-small"),
        ):
            with self.subTest(mode="catalog", provider=provider, model=model):
                invalid = profile_data(provider=provider, model=model)
                valid = profile_data(provider="VietinBank AI", model="azure/gpt-4.1-mini")
                client = FakeLLM(invalid, valid)
                result = await self.generate(client, builder_model_mode="catalog")
                self.assertEqual(len(client.calls), 2)
                self.assertEqual((result.provider, result.model), ("VietinBank AI", "azure/gpt-4.1-mini"))
                self.assertEqual(result.model_parameters, {})

    async def test_model_parameters_are_always_default_and_model_choice_is_required(self):
        invalid = profile_data()
        invalid["model_parameters"] = {"temperature": 0.5}
        with self.assertRaises(ProfileGenerationError):
            await self.generate(FakeLLM(invalid), profile_max_repairs=0)
        for key in ("provider", "model", "model_selection_reason"):
            invalid = profile_data()
            del invalid[key]
            with self.assertRaises(ProfileGenerationError):
                await self.generate(FakeLLM(invalid), profile_max_repairs=0)

    async def test_fabricated_missing_or_duplicate_resources_require_repair(self):
        for tools in ([{"name": "imaginary"}], [], [{"name": "read_crm_revenue"}] * 2):
            invalid = profile_data()
            invalid["tools"] = tools
            client = FakeLLM(invalid, profile_data())
            profile = await self.generate(client)
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(client.calls[0][:2], client.calls[1][:2])
            self.assertEqual(len(profile.tools), 1)

    async def test_placeholder_requires_defined_non_null_variable(self):
        invalid = profile_data()
        invalid["instructions"] = "Đọc dữ liệu tại {crm_system}."
        for variables in ({}, {"crm_system": {"description": "CRM", "value": None}}):
            invalid["variables"] = variables
            with self.assertRaises(ProfileGenerationError):
                await self.generate(FakeLLM(invalid), profile_max_repairs=0)
        invalid["variables"]["crm_system"]["value"] = "CRM nội bộ"
        self.assertIn("{crm_system}", (await self.generate(FakeLLM(invalid))).instructions)

    async def test_json_validation_repair_and_failure(self):
        for invalid in ('{"name":"one","name":"two"}', '{"name":NaN}', '[]', '{broken'):
            client = FakeLLM(invalid, profile_data())
            await self.generate(client)
            self.assertEqual(len(client.calls), 2)
        invalid = profile_data()
        invalid["can_build"] = True
        with self.assertRaises(ProfileGenerationError):
            await self.generate(FakeLLM(invalid), profile_max_repairs=0)

    async def test_connection_error_timeout_and_input_limit(self):
        with self.assertRaises(LLMConnectionError):
            await self.generate(FakeLLM(LLMConnectionError("offline")))
        client = FakeLLM()
        with self.assertRaises(ProfileGenerationError):
            await self.generate(client, profile_max_input_chars=1000)
        self.assertEqual(client.calls, [])

        class SlowClient:
            async def generate(self, messages):
                await asyncio.Event().wait()

        with self.assertRaises(ProfileGenerationError):
            await self.generate(SlowClient(), profile_timeout_seconds=0.01)


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.settings = Settings(conversation_db_path=directory / "chat.sqlite3")

    async def test_complete_pipeline_for_ready_clarification_unsupported_both_and_unknown(self):
        for case in ("ready", "clarification", "unsupported", "both", "unknown"):
            with self.subTest(case=case):
                data, snapshot = requirements_data(), catalog()
                if case in {"clarification", "both"}:
                    data["missing_information"] = [{
                        "task_id": "read", "field": "crm_system", "reason": "Chưa rõ CRM",
                        "question": "Bạn dùng CRM nào?",
                    }]
                if case in {"unsupported", "both"}:
                    snapshot = CatalogSnapshot()
                if case == "unknown":
                    snapshot.tools[0].capabilities = None
                selection = proposal("uncovered" if case in {"unsupported", "both"} else "covered")
                client = FakeLLM(data, selection, profile_data(case not in {"unsupported", "both"}))

                class Retriever:
                    async def retrieve(self, *, include_skills=True):
                        return snapshot

                service = ProfileCreationService(Retriever(), client, self.settings)
                response = await service.create_from_turn(ConversationTurnRequest(
                    conversation_id=case, message="  Đọc CRM  ",
                ))
                asks_first = case in {"both", "clarification"}
                self.assertEqual(len(client.calls), 1 if asks_first else 3)
                self.assertEqual(json.loads(client.calls[0][1].content)["message"], "Đọc CRM")
                self.assertEqual(response.creation_feedback.can_build, case == "ready")
                expected = {"ready": "ready", "unsupported": "unsupported"}.get(case, "needs_clarification")
                self.assertEqual(response.status, expected)
                ConversationProfileResponse.model_validate(response.model_dump(), strict=True)
                if asks_first:
                    self.assertIsNone(response.profile)
                    self.assertTrue(response.creation_feedback.missing_information)
                    self.assertFalse(response.creation_feedback.missing_capabilities)
                    continue
                generator_context = json.loads(client.calls[2][1].content)
                self.assertEqual(generator_context["creation_feedback"], response.creation_feedback.model_dump())
                if case != "ready":
                    self.assertIn("BẢN DỰ THẢO", response.profile.instructions)
                    self.assertIn("Bản dự thảo", response.profile.description)
                if case == "unknown":
                    self.assertFalse(response.creation_feedback.missing_capabilities)

    async def test_technical_failure_stops_pipeline(self):
        client = FakeLLM(LLMConnectionError("offline"))

        class Retriever:
            async def retrieve(self, *, include_skills=True):
                raise AssertionError("Không được đọc catalog sau lỗi parser")

        with self.assertRaises(LLMConnectionError):
            await ProfileCreationService(Retriever(), client, self.settings).create_from_turn(
                ConversationTurnRequest(conversation_id="chat", message="Đọc CRM"),
            )
        self.assertEqual(len(client.calls), 1)
