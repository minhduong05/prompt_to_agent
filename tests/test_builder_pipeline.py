"""Đầu ra Builder, hỏi bổ sung nhiều lượt và skill none/native; không gọi mạng."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.schemas.builder import BuilderAgentPayload, NativeSkillsBuilderPayload
from app.schemas.profile import AgentProfile, SkillReference
from app.schemas.requests import ConversationTurnRequest
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreateProfileResponse, CreationFeedback
from app.services.builder_payload import BuilderPayloadError, build_builder_payload
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever
from examples.builder_payload_demo import DemoLLM, PROMPT, run_demo


def profile(provider="MyOpenAI", model="gpt-4.1-mini"):
    return AgentProfile.model_validate({
        "name": "Báo cáo", "description": "Xuất báo cáo",
        "provider": provider, "model": model,
        "model_selection_reason": "Đề xuất thử, chưa kiểm chứng deployment.",
        "instructions": "Đơn vị {currency}; nhận kỳ rồi xuất Excel.",
        "tools": [{"name": "read_crm_revenue"}, {"name": "export_excel"}],
        "skills": None,
        "agent_input": {"key": "input", "description": "Khoảng thời gian và bộ lọc"},
        "agent_output": {"key": "output", "description": "File Excel có đường dẫn tải"},
        "variables": {
            "currency": {"description": "Đơn vị tiền", "value": "VND"},
            "filter": {"description": "Bộ lọc tùy chọn", "value": None},
        },
        "conversation_starters": ["Tôi muốn xuất báo cáo."],
    })


def requirements():
    return ParsedRequirements.model_validate({
        "goal": "Xuất báo cáo", "tasks": [{"id": "read", "description": "Đọc dữ liệu",
                                               "required_capabilities": ["crm.revenue.read"]}],
        "runtime_inputs": [{"key": "period", "description": "Kỳ cần báo cáo", "required": True}],
        "expected_output": "Báo cáo doanh thu Excel",
        "constraints": ["Chỉ đọc CRM nội bộ"],
    })


class BuilderPayloadTests(unittest.TestCase):
    def test_exact_builder_keys_compiled_values_and_no_internal_metadata(self):
        original = profile()
        payload = build_builder_payload(
            original, requirements(), CreationFeedback(can_build=True, user_message="Đủ cấu hình"), Settings(),
        )
        data = payload.model_dump(mode="json")
        self.assertEqual(set(data), {
            "name", "description", "instructions", "provider", "model", "model_parameters",
            "tools", "conversation_starters",
        })
        self.assertEqual(data["tools"], ["read_crm_revenue", "export_excel"])
        self.assertEqual(data["provider"], "MyOpenAI")
        self.assertEqual(data["model"], "gpt-4.1-mini")
        self.assertEqual(data["model_parameters"], {})
        self.assertIn("Đơn vị VND", data["instructions"])
        self.assertNotIn("{currency}", data["instructions"])
        self.assertIn("Kỳ cần báo cáo", data["instructions"])
        self.assertIn("hỏi người dùng nếu chưa có", data["instructions"])
        self.assertIn("File Excel có đường dẫn tải", data["instructions"])
        self.assertIn("Chỉ đọc CRM nội bộ", data["instructions"])
        self.assertIn("Bộ lọc tùy chọn", data["instructions"])
        self.assertIn("không tự suy đoán", data["instructions"])
        self.assertEqual(original.instructions, "Đơn vị {currency}; nhận kỳ rồi xuất Excel.")
        self.assertIsNone(original.skills)

    def test_no_payload_for_blocked_profile_or_missing_runtime_placeholder(self):
        feedback = CreationFeedback(
            can_build=False, user_message="Thiếu CRM",
            missing_information=[{"field": "crm", "reason": "Chưa rõ", "question": "CRM nào?"}],
        )
        self.assertIsNone(build_builder_payload(profile(), requirements(), feedback, Settings()))
        data = profile()
        data.instructions = "Dùng bộ lọc {filter}."
        with self.assertRaises(BuilderPayloadError):
            build_builder_payload(data, requirements(), CreationFeedback(can_build=True, user_message="OK"), Settings())

    def test_disabled_skills_cannot_be_exported_and_native_skills_stay_separate(self):
        data = profile()
        data.skills = [SkillReference(name="monthly_revenue_analysis")]
        feedback = CreationFeedback(can_build=True, user_message="OK")
        with self.assertRaises(BuilderPayloadError):
            build_builder_payload(data, requirements(), feedback, Settings())
        payload = build_builder_payload(data, requirements(), feedback, Settings(builder_skills_mode="native"))
        self.assertIsInstance(payload, NativeSkillsBuilderPayload)
        self.assertEqual(payload.skills, ["monthly_revenue_analysis"])
        self.assertNotIn("monthly_revenue_analysis", payload.instructions)
        self.assertNotIn("skillhub", payload.instructions)

    def test_response_cannot_publish_blocked_or_missing_ready_payload(self):
        ready = CreationFeedback(can_build=True, user_message="OK")
        with self.assertRaises(ValueError):
            CreateProfileResponse(request_id="id", status="ready", profile=profile(), creation_feedback=ready)
        valid = build_builder_payload(profile(), requirements(), ready, Settings())
        blocked = CreationFeedback(
            can_build=False, user_message="Thiếu", missing_information=[
                {"field": "crm", "reason": "Thiếu", "question": "CRM nào?"},
            ],
        )
        with self.assertRaises(ValueError):
            CreateProfileResponse(
                request_id="id", status="needs_clarification", profile=profile(),
                creation_feedback=blocked, builder_payload=valid,
            )


class ClarificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_exports_real_json_files_without_network_or_skillhub_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("socket.socket.connect", side_effect=AssertionError("Không được gọi mạng")), \
                 patch.object(MockSkillhub, "list_skills", side_effect=AssertionError("Skill đang tắt")):
                summary = await run_demo(Path(directory))
            self.assertEqual(summary["first_status"], "needs_clarification")
            self.assertEqual(summary["final_status"], "ready")
            self.assertEqual(summary["fake_llm_calls"], 4)
            payload_path = Path(summary["builder_payload_path"])
            payload = BuilderAgentPayload.model_validate_json(payload_path.read_text(encoding="utf-8"))
            before = json.loads((Path(directory) / "01_needs_clarification.json").read_text(encoding="utf-8"))
            after = json.loads((Path(directory) / "03_ready_response.json").read_text(encoding="utf-8"))
            self.assertIsNone(before["builder_payload"])
            self.assertIsNone(before["profile"])
            request = json.loads((Path(directory) / "02_clarification_request.json").read_text(encoding="utf-8"))
            self.assertEqual(request, {"conversation_id": "demo", "message": "CRM nội bộ VietinBank"})
            self.assertIsNone(after["profile"]["skills"])
            self.assertNotIn("skills", payload.model_dump())
            self.assertIn("CRM nội bộ VietinBank", payload.instructions)
            self.assertNotIn("monthly_revenue_analysis", payload.instructions)
            self.assertNotIn("{currency}", payload.instructions)

    async def test_partial_and_ambiguous_answers_keep_blockers_across_multiple_rounds(self):
        class MultiRoundLLM(DemoLLM):
            async def generate(self, messages):
                response = json.loads(await super().generate(messages))
                context = json.loads(messages[1].content)
                if "catalog" not in context and "selected_resources" not in context:
                    previous = context["previous_requirements"]
                    confirmed = set(previous["constraints"]) if previous else set()
                    confirmed.add(context["message"])
                    missing = []
                    for field, expected in (("crm_system", "CRM nội bộ"), ("branch", "Hà Nội")):
                        if expected not in confirmed:
                            missing.append({"task_id": "read", "field": field,
                                            "reason": "Chưa xác nhận", "question": f"Bổ sung {field}?"})
                    response["constraints"] = sorted(confirmed & {"CRM nội bộ", "Hà Nội"})
                    response["missing_information"] = missing
                return json.dumps(response, ensure_ascii=False)

        client = MultiRoundLLM()
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = Settings(conversation_db_path=directory / "chat.sqlite3")
        service = ProfileCreationService(ResourceRetriever(MockToolCatalog(), MockSkillhub()), client, settings)
        rounds = [PROMPT, "không rõ", "CRM nội bộ", "Hà Nội"]
        expected = [{"crm_system", "branch"}, {"crm_system", "branch"}, {"branch"}, set()]
        for message, fields in zip(rounds, expected):
            call_index = len(client.calls)
            result = await service.create_from_turn(ConversationTurnRequest(conversation_id="chat", message=message))
            self.assertEqual({item.field for item in result.creation_feedback.missing_information}, fields)
            self.assertEqual(result.builder_payload is None, bool(fields))
            self.assertEqual(json.loads(client.calls[call_index][1].content)["message"], message)

    def test_invalid_skill_setting(self):
        with self.assertRaises(ValueError):
            Settings(builder_skills_mode="inline")
        with self.assertRaises(ValueError):
            Settings(builder_model_mode="auto")
        with self.assertRaises(ValueError):
            Settings(builder_default_provider="MyOpenAI")
        with self.assertRaises(ValueError):
            Settings(catalog_profile="unknown")

    async def test_pure_qa_agent_exports_empty_tools_and_default_builder_contract(self):
        class PureQALLM:
            async def generate(self, messages):
                context = json.loads(messages[1].content)
                if "selected_resources" in context:
                    return json.dumps({
                        "name": "Trợ lý VietinBank",
                        "description": "Agent hỏi đáp",
                        "category": "General",
                        "instructions": "Trả lời bằng tiếng Việt có dấu.",
                        "provider": "MyOpenAI",
                        "model": "gpt-4.1-mini",
                        "model_parameters": {},
                        "model_selection_reason": "Dùng cặp mặc định theo cấu hình default của Builder.",
                        "tools": [],
                        "skills": None,
                        "conversation_starters": ["Xin chào"],
                        "agent_input": {"key": "question", "description": "Câu hỏi người dùng nhập trong chat"},
                        "agent_output": {"key": "answer", "description": "Câu trả lời bằng tiếng Việt có dấu"},
                        "variables": {},
                    }, ensure_ascii=False)
                if "catalog" in context:
                    return json.dumps({
                        "selected_tools": [],
                        "selected_skills": [],
                        "task_coverage": [{
                            "task_id": "qa",
                            "status": "covered",
                            "tool_names": [],
                            "skill_names": [],
                            "reason": "Nhiệm vụ hỏi đáp thuần LLM, không cần tool ngoài.",
                        }],
                        "uncovered_task_ids": [],
                    }, ensure_ascii=False)
                return json.dumps({
                    "goal": "Hỏi đáp bằng tiếng Việt có dấu",
                    "tasks": [{
                        "id": "qa",
                        "description": "Trả lời câu hỏi người dùng bằng tiếng Việt có dấu",
                        "required": True,
                        "requires_external_resources": False,
                        "required_capabilities": ["text.qa"],
                    }],
                    "runtime_inputs": [{"key": "question", "description": "Câu hỏi của người dùng", "required": True}],
                    "expected_output": "Câu trả lời rõ ràng bằng tiếng Việt có dấu",
                    "constraints": ["Trả lời bằng tiếng Việt có dấu"],
                    "missing_information": [],
                }, ensure_ascii=False)

        with tempfile.TemporaryDirectory() as directory:
            service = ProfileCreationService(
                ResourceRetriever(MockToolCatalog(), MockSkillhub()),
                PureQALLM(),
                Settings(conversation_db_path=Path(directory) / "qa.sqlite3"),
            )
            result = await service.create_from_turn(ConversationTurnRequest(
                conversation_id="qa_chat",
                message="Tạo trợ lý VietinBank hỏi đáp, trả lời bằng tiếng Việt có dấu.",
            ))
        self.assertEqual(result.status, "ready")
        self.assertIsNotNone(result.builder_payload)
        payload = result.builder_payload.model_dump(mode="json")
        self.assertEqual(set(payload), {
            "name", "description", "instructions", "provider", "model",
            "model_parameters", "tools", "conversation_starters",
        })
        self.assertEqual(payload["name"], "Trợ lý VietinBank")
        self.assertEqual(payload["provider"], "MyOpenAI")
        self.assertEqual(payload["model"], "gpt-4.1-mini")
        self.assertEqual(payload["model_parameters"], {})
        self.assertEqual(payload["tools"], [])
        self.assertEqual(payload["conversation_starters"], ["Xin chào"])


class SkillModeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db_path = directory / "chat.sqlite3"

    async def test_native_mode_uses_real_skill_references_without_inlining_content(self):
        class NativeLLM(DemoLLM):
            async def generate(self, messages):
                context = json.loads(messages[1].content)
                if "selected_resources" in context:
                    response = json.loads(await super().generate(messages))
                    response["skills"] = context["selected_resources"]["skills"]
                    response["instructions"] = "Nhận dữ liệu và dùng quy trình được Builder gắn để tổng hợp."
                elif "catalog" in context:
                    self.calls.append(list(messages))
                    if not context["catalog"]["skills"]:
                        raise AssertionError("Native mode phải đọc Skillhub")
                    response = {
                        "selected_tools": ["read_crm_revenue"], "selected_skills": ["monthly_revenue_analysis"],
                        "task_coverage": [{"task_id": "aggregate", "status": "covered",
                                           "skill_names": ["monthly_revenue_analysis"], "reason": "Skill có phụ thuộc đọc CRM"}],
                        "uncovered_task_ids": [],
                    }
                else:
                    self.calls.append(list(messages))
                    response = {"goal": "Tổng hợp tháng", "tasks": [{
                        "id": "aggregate", "description": "Tổng hợp tháng",
                        "required_capabilities": ["revenue.monthly.aggregate"],
                    }], "expected_output": "Tổng doanh thu theo tháng"}
                return json.dumps(response, ensure_ascii=False)

        service = ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), NativeLLM(),
            Settings(builder_skills_mode="native", conversation_db_path=self.db_path),
        )
        result = await service.create_from_turn(ConversationTurnRequest(
            conversation_id="chat", message="Tổng hợp doanh thu theo tháng",
        ))
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.profile.skills[0].name, "monthly_revenue_analysis")
        self.assertEqual(result.builder_payload.skills, ["monthly_revenue_analysis"])
        roundtrip = CreateProfileResponse.model_validate_json(result.model_dump_json())
        self.assertEqual(roundtrip.builder_payload.skills, ["monthly_revenue_analysis"])
        self.assertNotIn("quy trình tổng hợp, kiểm tra và trình bày", result.builder_payload.instructions)

    async def test_skill_only_task_is_not_ready_when_skills_are_disabled(self):
        class SkillOnlyLLM(DemoLLM):
            async def generate(self, messages):
                context = json.loads(messages[1].content)
                if "selected_resources" in context:
                    response = json.loads(await super().generate(messages))
                    response["tools"] = []
                    return json.dumps(response, ensure_ascii=False)
                self.calls.append(list(messages))
                if "catalog" in context:
                    if context["catalog"]["skills"]:
                        raise AssertionError("Không được dùng skill khi mode=none")
                    response = {"selected_tools": [], "selected_skills": [], "task_coverage": [{
                        "task_id": "aggregate", "status": "uncovered", "reason": "Không có tool tổng hợp theo tháng",
                    }], "uncovered_task_ids": ["aggregate"]}
                else:
                    response = {"goal": "Tổng hợp tháng", "tasks": [{
                        "id": "aggregate", "description": "Tổng hợp tháng",
                        "required_capabilities": ["revenue.monthly.aggregate"],
                    }], "expected_output": "Tổng doanh thu theo tháng"}
                return json.dumps(response, ensure_ascii=False)

        service = ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), SkillOnlyLLM(),
            Settings(conversation_db_path=self.db_path),
        )
        result = await service.create_from_turn(ConversationTurnRequest(
            conversation_id="chat", message="Tổng hợp doanh thu theo tháng",
        ))
        self.assertEqual(result.status, "unsupported")
        self.assertIsNone(result.profile.skills)
        self.assertIsNone(result.builder_payload)
        self.assertTrue(result.creation_feedback.missing_capabilities)
