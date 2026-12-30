"""Các ca hồi quy khó. Chạy với SQLite tạm và phản hồi LLM được kiểm soát."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from app.clients.llm import LLMConnectionError
from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.schemas.profile import AgentVariable
from app.schemas.requests import ConversationTurnRequest
from app.services.conversation_store import ConversationConflictError
from app.services.intent_checks import check_instructions
from app.services.profile_creation import ProfileCreationService
from app.services.profile_generator import ProfileGenerationError
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelectionError
from app.services.structured_output import load_json_object
from examples.run_chat_lab import LabDemoLLM


def task(label, description="Gửi email", required=True, local=False):
    return dict(id=label, description=description, required=required,
                requires_external_resources=not local, required_capabilities=[label])


def selection(label, tools=(), skills=(), status="covered"):
    return dict(selected_tools=list(tools), selected_skills=list(skills), task_coverage=[dict(
        task_id=label, status=status, tool_names=list(tools), skill_names=list(skills), reason="Kiểm thử",
    )])


def profile(tools=(), instructions="Thực hiện đúng yêu cầu.", **changes):
    return dict(name="Mẫu", description="Kiểm tra", instructions=instructions,
                tools=list(tools), agent_input=dict(key="in", description="Dữ liệu"),
                agent_output=dict(key="out", description="Kết quả"), **changes)


def scripted(tasks, *responses):
    req = dict(goal="Kiểm thử", tasks=tasks, expected_output="Kết quả")
    values = [r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in (req, *responses)]
    return AsyncMock(generate=AsyncMock(side_effect=values))


class HardCases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "turns.db"
        self.request = ConversationTurnRequest(conversation_id="test", message="Gửi email")

    def service(self, llm, **options):
        return ProfileCreationService(ResourceRetriever(*create_mock_catalogs()), llm,
                                      Settings(conversation_db_path=self.db, **options))

    def test_nonfinite_and_nested_variables(self):
        for number in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999"):
            with self.assertRaises(ValueError):
                load_json_object('{"vars":[{"v":' + number + '}]}')
        for value in (float("inf"), float("-inf"), float("nan"), "{unknown}"):
            with self.assertRaises(ValueError):
                AgentVariable(description="Ngưỡng", value=value)
        for value in (0, False, 1.25, "{{literal}}"):
            self.assertEqual(AgentVariable(description="Ngưỡng", value=value).value, value)

    async def test_invalid_value_repaired_before_commit(self):
        tools = ["send_email"]
        bad = profile(tools, "Hạn mức {limit}", variables={"limit": dict(description="Mức", value="MARK")})
        invalid = json.dumps(bad).replace('"MARK"', "1e999")
        client = scripted([task("email.send")], selection("email.send", tools), invalid,
                          invalid.replace("1e999", "1500"))
        response = await self.service(client).create_from_turn(self.request)
        self.assertIn("Hạn mức 1500", response.builder_payload.instructions)
        self.assertNotIn("Infinity", response.model_dump_json())
        self.assertEqual(response.revision, 1)

    async def test_crm_tool_in_email_profile_rejected_and_not_persisted(self):
        tools = ["send_email"]
        client = scripted([task("email.send")], selection("email.send", tools),
                          profile(tools, "Chỉ đọc CRM qua read_crm_customers. Không gửi email."))
        svc = self.service(client, profile_max_repairs=0)
        with self.assertRaises(ProfileGenerationError):
            await svc.create_from_turn(self.request)
        self.assertIsNone(svc.conversations.load("test"))

    def test_instructions_negation_examples_and_real_call(self):
        names = {"send_email", "read_crm_customers"}
        for line in ("Không gọi send_email.", "Ví dụ: gọi send_email", "Phân loại “gọi send_email”.",
                     "Do not use send_email.", "Dùng read_crm_customers."):
            check_instructions(line, ["read_crm_customers"], names)
        check_instructions("Gửi email (khi được duyệt).", ["send_email"], {"email", "send_email"})
        for line in ("Nếu đủ dữ liệu thì gọi send_email.", "Call send_email().", "Dùng tool send_email"):
            with self.assertRaises(ValueError):
                check_instructions(line, ["read_crm_customers"], names)

    async def test_ocr_cannot_fall_back_to_pdf_text(self):
        label = "document.pdf.text.read"
        for i, msg in enumerate(("Bắt buộc OCR ảnh scan, không đọc lớp chữ.", "Read scanned PDF using OCR.")):
            suggested = profile(["read_pdf_text"], "Gọi read_pdf_text để OCR.") if i == 0 else profile()
            client = scripted([task(label, "Đọc PDF")], selection(label, ["read_pdf_text"]), suggested)
            req = ConversationTurnRequest(conversation_id=str(i), message=msg)
            response = await self.service(client).create_from_turn(req)
            self.assertEqual(response.status, "unsupported")
            self.assertIsNone(response.builder_payload)
            self.assertEqual(response.creation_feedback.missing_capabilities[0].capability, "document.pdf.ocr")
            self.assertEqual(response.profile.tools, [])
            self.assertNotIn("Gọi read_pdf_text", response.profile.instructions)

    async def test_pdf_text_without_ocr_remains_supported(self):
        label = "document.pdf.text.read"
        tools = ["read_pdf_text"]
        msg = "Đọc lớp văn bản PDF, không dùng OCR."
        client = scripted([task(label, msg)], selection(label, tools), profile(tools))
        result = await self.service(client).create_from_turn(self.request.model_copy(update={"message": msg}))
        self.assertEqual(result.builder_payload.tools, tools)

    async def test_skill_alone_cannot_write_to_mailbox(self):
        label = "email.draft"
        client = scripted([task(label, "Lưu nháp vào hộp thư")], selection(label, skills=["email-usage"]))
        with self.assertRaises(ResourceSelectionError):
            await self.service(client, builder_skills_mode="native", selector_max_repairs=0).create_from_turn(self.request)

    async def test_mailbox_tool_with_skill_is_allowed(self):
        label = "email.draft"
        tools, skills = ["email"], ["email-usage"]
        client = scripted([task(label, "Lưu nháp vào hộp thư")], selection(label, tools, skills),
                          profile(tools, skills=skills))
        result = await self.service(client, builder_skills_mode="native").create_from_turn(self.request)
        self.assertEqual(result.builder_payload.skills, skills)
        self.assertEqual(result.builder_payload.tools, tools)

    async def test_repair_duplicate_sender(self):
        label = "email.send"
        client = scripted([task(label)], selection(label, ["email", "send_email"]),
                          selection(label, ["send_email"]), profile(["send_email"]))
        result = await self.service(client).create_from_turn(self.request)
        self.assertEqual(client.generate.await_count, 4)
        self.assertEqual(result.builder_payload.tools, ["send_email"])

    async def test_selector_can_recover_missed_csv(self):
        label = "report.export.csv"
        for tool in ("gen_file", "write_csv"):
            client = scripted([task(label, "Xuất CSV")], selection(label, status="uncovered"),
                              selection(label, [tool]), profile([tool]))
            result = await self.service(client).create_from_turn(self.request)
            self.assertEqual(result.builder_payload.tools, [tool])
            self.assertEqual(client.generate.await_count, 4)

    async def test_no_usable_optional_task(self):
        label = "communication.zalo_oa.send"
        client = scripted([task(label, "Gửi Zalo nếu được", required=False)],
                          selection(label, status="uncovered"), profile())
        response = await self.service(client).create_from_turn(self.request)
        self.assertEqual(response.status, "needs_clarification")
        self.assertTrue(response.assistant_message.content)
        self.assertIsNone(response.builder_payload)

    async def test_optional_can_be_dropped_if_main_task_remains(self):
        label = "communication.zalo_oa.send"
        choice = selection("text.qa")
        choice["task_coverage"].extend(selection(label, status="uncovered")["task_coverage"])
        client = scripted([task("text.qa", "Hỏi đáp", local=True), task(label, "Gửi Zalo", required=False)],
                          choice, profile())
        result = await self.service(client).create_from_turn(self.request)
        self.assertEqual(result.status, "ready")
        self.assertFalse(result.creation_feedback.missing_capabilities[0].required)

    async def test_busy_conversation_does_not_call_llm_for_losers(self):
        entered, finish = asyncio.Event(), asyncio.Event()

        class SlowModel(LabDemoLLM):
            async def generate(self, messages):
                entered.set()
                await finish.wait()
                return await super().generate(messages)

        model = SlowModel()
        winner = asyncio.create_task(self.service(model).create_from_turn(self.request, request_key="one"))
        await asyncio.wait_for(entered.wait(), 5)
        loser = AsyncMock()
        try:
            calls = [self.service(loser).create_from_turn(self.request) for _ in range(15)]
            results = await asyncio.gather(*calls, return_exceptions=True)
            self.assertTrue(all(isinstance(r, ConversationConflictError) for r in results))
            loser.generate.assert_not_called()
        finally:
            finish.set()
            final = await winner
        self.assertEqual(len(model.calls), 3)
        self.assertEqual(final.revision, 1)
        repeated = await self.service(loser).create_from_turn(self.request, request_key="one")
        self.assertEqual(repeated, final)
        loser.generate.assert_not_called()

    async def test_expired_lease_cannot_release_new_owner(self):
        store = self.service(LabDemoLLM()).conversations
        store.reserve("test", "stale", -1, "message", None)
        store.reserve("test", "current", 60, "message", None)
        store.release("test", "stale")
        with self.assertRaises(ConversationConflictError):
            store.reserve("test", "third", 60, "message", None)
        store.release("test", "current")
        self.assertIsNone(store.load("test"))

    async def test_failure_releases_lease_and_retry_uses_same_key(self):
        failing = AsyncMock()
        failing.generate.side_effect = LLMConnectionError("test")
        with self.assertRaises(LLMConnectionError):
            await self.service(failing).create_from_turn(self.request, request_key="retry")
        result = await self.service(LabDemoLLM()).create_from_turn(self.request, request_key="retry")
        self.assertEqual(result.revision, 1)

    async def test_cancellation_releases_conversation(self):
        entered = asyncio.Event()

        async def block(messages):
            entered.set()
            await asyncio.Event().wait()

        model = AsyncMock()
        model.generate.side_effect = block
        worker = asyncio.create_task(self.service(model).create_from_turn(self.request))
        await asyncio.wait_for(entered.wait(), 5)
        worker.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await worker
        result = await self.service(LabDemoLLM()).create_from_turn(self.request)
        self.assertEqual(result.revision, 1)
