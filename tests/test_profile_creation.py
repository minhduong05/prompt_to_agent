"""Kiểm tra feedback, generator và pipeline hoàn toàn offline."""

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from unittest.mock import AsyncMock, patch

from app.clients.llm import LLMConnectionError, LLMResponseError
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.schemas.requirements import ParsedRequirements
from app.schemas.resources import SkillResource, ToolResource
from app.schemas.responses import ConversationProfileResponse, CreationFeedback
from app.schemas.selection import CatalogSnapshot, ResourceSelection
from app.services.creation_feedback import build_creation_feedback
from app.services.profile_creation import ProfileCreationService
from app.services.profile_generator import ProfileGenerationError, ProfileGenerator
from app.services.resource_selector import ResourceSelector
from app.services.requirement_parser import RequirementParser
from app.services.builder_model_catalog import BuilderModelCatalog, DefaultModelChoice
from app.schemas.profile import AgentProfile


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
    }


def catalog():
    return CatalogSnapshot(tools=[ToolResource(
        name="read_crm_revenue", description="Đọc dữ liệu CRM", version="1.0",
        capabilities=["crm.revenue.read"], availability="available",
    )])


def profile_data(with_tool=True, provider="MyOpenAI", model="gpt-4.1-mini"):
    return {
        "name": "Agent doanh thu", "description": "Đọc doanh thu theo kỳ",
        "provider": provider, "model": model,
        "instructions": "Nhận kỳ báo cáo khi chạy, đọc dữ liệu và trả kết quả; báo lỗi nếu đọc thất bại.",
        "tools": ["read_crm_revenue"] if with_tool else [], "skills": [],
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
    def test_uncovered_requires_evidence_and_complete_task_coverage(self):
        req, snapshot, result = checked(selection=proposal("uncovered"))
        self.assertEqual(result.selection.task_coverage[0].status, "unknown")
        self.assertEqual(build_creation_feedback(req, result, snapshot).status, "needs_clarification")
        result.selection.task_coverage[0].status = "uncovered"
        with self.assertRaisesRegex(ValueError, "bằng chứng"):
            build_creation_feedback(req, result, snapshot)
        result.selection.task_coverage.clear()
        with self.assertRaisesRegex(ValueError, "Coverage"):
            build_creation_feedback(req, result, snapshot)

    def test_disabled_tool_cannot_satisfy_requirement(self):
        snapshot = catalog()
        snapshot.tools[0].availability = "unavailable"
        req, _, result = checked(snapshot=snapshot, selection=proposal("uncovered"))
        self.assertEqual(build_creation_feedback(req, result, snapshot).status, "unsupported")

    def test_blank_model_and_starter_are_rejected(self):
        with self.assertRaises(ValueError):
            DefaultModelChoice(provider=" ", model="chat")
        with self.assertRaises(ValueError):
            BuilderModelCatalog(providers={"demo": ["chat", " "]})
        with self.assertRaises(ValueError):
            AgentProfile(**profile_data(), conversation_starters=["  "])

    def test_inconsistent_conversation_is_rejected(self):
        data = dict(request_id="id", conversation_id="session", revision=1, profile=None,
                    creation_feedback=CreationFeedback(can_build=False, user_message="CRM?",
                        missing_information=[{"field": "crm", "reason": "missing", "question": "CRM?"}]))
        with self.assertRaisesRegex(ValueError, "status phải"):
            ConversationProfileResponse(**data, status="ready")
        with self.assertRaisesRegex(ValueError, "câu hỏi"):
            ConversationProfileResponse(**data, status="needs_clarification")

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

    def test_missing_only_absent_capability_and_no_usable_optional_task(self):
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
                self.assertFalse(feedback.can_build)
                self.assertEqual(feedback.status, "unsupported" if required else "needs_clarification")

    def test_missing_capabilities_exclude_approved_aliases(self):
        data = requirements_data()
        data["tasks"][0]["required_capabilities"] = ["document.approval.submit", "communication.zalo_oa.send"]
        snapshot = catalog()
        snapshot.tools[0].capabilities = ["approval.submit"]
        req, snapshot, result = checked(
            ParsedRequirements.model_validate(data), snapshot, proposal("uncovered"),
        )
        feedback = build_creation_feedback(req, result, snapshot)
        self.assertEqual([m.capability for m in feedback.missing_capabilities], ["communication.zalo_oa.send"])

    def test_unknown_only_task_requires_clarification_even_if_optional(self):
        for required in (True, False):
            data = requirements_data()
            data["tasks"][0]["required"] = required
            snapshot = catalog()
            snapshot.tools[0].availability = "unknown"
            req, snapshot, result = checked(ParsedRequirements.model_validate(data), snapshot)
            feedback = build_creation_feedback(req, result, snapshot)
            self.assertEqual(feedback.missing_capabilities, [])
            self.assertTrue(feedback.verification_issues)
            self.assertFalse(feedback.can_build)
            self.assertEqual(feedback.status, "needs_clarification")
            with self.assertRaises(ValueError):
                CreationFeedback.model_validate({**feedback.model_dump(), "can_build": True})


class GeneratorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.req, self.snapshot, self.result = checked()
        self.feedback = build_creation_feedback(self.req, self.result, self.snapshot)

    async def generate(self, client, **settings):
        return await ProfileGenerator(client, Settings(**settings)).generate(
            "Đọc CRM", self.req, self.result, self.feedback,
        )

    async def test_resources_order_and_context_keep_input_contract(self):
        client = FakeLLM(profile_data())
        profile = await self.generate(client)
        self.assertEqual(profile.tools, ["read_crm_revenue"])
        self.assertIsNone(profile.skills)
        payload = json.loads(client.calls[0][1].content)
        self.assertEqual(payload["requirements"]["runtime_inputs"][0]["key"], "period")
        self.assertEqual(payload["selected_resources"]["tools"][0]["description"], "Đọc dữ liệu CRM")
        self.assertNotIn("resource_metadata", payload)
        self.assertTrue(payload["creation_feedback"]["can_build"])
        self.assertEqual(payload["model_catalog"]["candidates"], {"MyOpenAI": ["gpt-4.1-mini"]})
        self.assertNotIn("{{schema}}", client.calls[0][0].content)

    async def test_default_mode_binds_provider_model_and_catalog_mode_validates(self):
        # Chế độ default: server tự gắn đúng cặp mặc định, không tốn vòng LLM sửa.
        for provider, model in (
            ("Invented", "gpt-4.1-mini"),
            ("VietinBank AI", "azure/gpt-4.1-mini"),
            ("MyOpenAI", "gpt-5.4"),
        ):
            with self.subTest(mode="default", provider=provider, model=model):
                client = FakeLLM(profile_data(provider=provider, model=model))
                result = await self.generate(client, builder_model_mode="default")
                self.assertEqual(len(client.calls), 1)
                self.assertEqual((result.provider, result.model), ("MyOpenAI", "gpt-4.1-mini"))

        # Chế độ catalog: chấp nhận VietinBank AI với azure/gpt-4.1-mini và azure/gpt-5.4, loại trừ embedding.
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

    async def test_removed_fields_are_forbidden_and_model_choice_required_in_catalog_mode(self):
        for extra_field in ("model_parameters", "category", "model_selection_reason"):
            invalid = profile_data()
            invalid[extra_field] = {} if extra_field == "model_parameters" else "General"
            with self.assertRaises(ProfileGenerationError):
                await self.generate(FakeLLM(invalid), profile_max_repairs=0)
        for key in ("provider", "model"):
            invalid = profile_data(provider="VietinBank AI", model="azure/gpt-4.1-mini")
            del invalid[key]
            with self.assertRaises(ProfileGenerationError):
                await self.generate(FakeLLM(invalid), builder_model_mode="catalog", profile_max_repairs=0)

    async def test_fabricated_missing_or_duplicate_resources_require_repair(self):
        for tools in (["imaginary"], [], ["read_crm_revenue"] * 2):
            invalid = profile_data()
            invalid["tools"] = tools
            client = FakeLLM(invalid, profile_data())
            profile = await self.generate(client)
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(client.calls[0][:2], client.calls[1][:2])
            self.assertEqual(profile.tools, ["read_crm_revenue"])

    async def test_placeholder_keeps_valued_variables_and_unwraps_runtime_or_null(self):
        # Lỗi thực tế ở test live: LLM hay viết {period} (runtime input) hoặc {crm_system} (null) trong instructions.
        data = profile_data()
        data["instructions"] = "Đọc kỳ {period} tại {crm_system} với đơn vị {currency}."
        for variables, expected_snippet in (
            ({}, "Đọc kỳ period tại crm_system với đơn vị currency."),
            (
                {"crm_system": {"description": "CRM", "value": None}, "currency": {"description": "Tiền tệ", "value": "VND"}},
                "Đọc kỳ period tại crm_system với đơn vị {currency}.",
            ),
        ):
            data["variables"] = variables
            generated = await self.generate(FakeLLM(data), profile_max_repairs=0)
            self.assertEqual(generated.instructions, expected_snippet)

    async def test_starters_are_deduplicated_before_builder_without_an_extra_call(self):
        data = profile_data()
        data["conversation_starters"] = [" Bắt đầu ", "Xem báo cáo", "Bắt đầu", "Xem báo cáo"]
        client = FakeLLM(data)
        profile = await self.generate(client, profile_max_repairs=0)
        self.assertEqual(profile.conversation_starters, ["Bắt đầu", "Xem báo cáo"])
        self.assertEqual(len(client.calls), 1)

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

    async def test_false_local_task_never_exports_or_claims_success(self):
        data = requirements_data()
        data["tasks"][0]["requires_external_resources"] = False
        invalid = proposal()
        invalid["selected_tools"] = []
        invalid["task_coverage"][0].update(tool_names=[], reason="Đã có đủ công cụ đọc CRM")
        client = FakeLLM(data, invalid, profile_data(with_tool=False))

        class Retriever:
            async def retrieve(self, *, include_skills=True):
                return catalog()

        service = ProfileCreationService(Retriever(), client, self.settings)
        result = await service.create_from_turn(ConversationTurnRequest(conversation_id="crm", message="Đọc CRM"))
        self.assertEqual(result.status, "needs_clarification")
        self.assertIsNone(result.builder_payload)
        self.assertFalse(result.creation_feedback.can_build)
        self.assertNotIn("Đã có đủ", result.assistant_message.content)
        self.assertIn("Đọc doanh thu", result.assistant_message.content)
        self.assertTrue(service.conversations.load("crm").requirements.tasks[0].requires_external_resources)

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


class GenerationBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def test_each_prompt_requires_one_schema(self):
        original = Path.read_text
        for template in ("empty", "{{schema}}{{schema}}"):
            def read_template(path, *args, **kwargs):
                if path.suffix == ".md":
                    return template
                return original(path, *args, **kwargs)

            with patch.object(Path, "read_text", read_template):
                for component in (RequirementParser, ResourceSelector, ProfileGenerator):
                    with self.subTest(component=component), self.assertRaisesRegex(ValueError, "schema"):
                        component(FakeLLM(), Settings())

    async def test_non_text_client_and_skill_in_disabled_mode(self):
        client = AsyncMock()
        client.generate.return_value = None
        req, snapshot, result = checked()
        feedback = build_creation_feedback(req, result, snapshot)
        with self.assertRaises(LLMResponseError):
            await RequirementParser(client, Settings()).parse_turn("CRM")
        generator = ProfileGenerator(client, Settings())
        with self.assertRaises(LLMResponseError):
            await generator.generate("CRM", req, result, feedback)
        result.skills.append(SkillResource(name="disabled"))
        with self.assertRaises(ProfileGenerationError):
            await generator.generate("CRM", req, result, feedback)
        self.assertEqual(client.generate.await_count, 2)

    async def test_profile_repair_includes_error_path(self):
        client = FakeLLM({"name": ["invalid"]}, profile_data())
        req, snapshot, result = checked()
        profile = await ProfileGenerator(client, Settings()).generate(
            "CRM", req, result, build_creation_feedback(req, result, snapshot))
        self.assertEqual(profile.name, profile_data()["name"])
        self.assertIn("name", client.calls[1][-1].content)
        self.assertNotIn("invalid", client.calls[1][-1].content)
