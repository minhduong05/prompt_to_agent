"""Kiểm tra các mẫu Chat Lab và giới hạn lịch sử qua service, hoàn toàn offline."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever
from examples.builder_payload_demo import PROMPT
from examples.run_chat_lab import LabDemoLLM


class ChatLabTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.client = LabDemoLLM()
        self.service = ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), self.client,
            Settings(conversation_db_path=directory / "lab.db"),
        )

    async def turn(self, message, chat="test"):
        return await self.service.create_from_turn(ConversationTurnRequest(conversation_id=chat, message=message))

    async def test_mock_qa_sample_and_its_followup_do_not_start_crm(self):
        for message in ("Tạo trợ lý VietinBank hỏi đáp, trả lời bằng tiếng Việt có dấu.", "Trả lời ngắn gọn"):
            result = await self.turn(message)
            self.assertEqual(result.status, "ready")
            self.assertEqual(result.builder_payload.tools, [])
            self.assertNotIn("CRM", result.builder_payload.instructions)
        self.assertEqual((await self.turn(PROMPT)).status, "needs_clarification")

    async def test_crm_mock_retains_confirmed_crm(self):
        self.assertEqual((await self.turn(PROMPT)).status, "needs_clarification")
        for message in ("CRM nội bộ", "Đồng ý"):
            result = await self.turn(message)
            self.assertEqual(result.status, "ready")
            self.assertIn("CRM nội bộ", result.builder_payload.instructions)
            self.assertEqual(result.builder_payload.tools, ["read_crm_revenue", "export_excel"])

    async def test_25_long_turns_keep_storage_and_bound_parser_input(self):
        for i in range(25):
            await self.turn(str(i).ljust(12000, "x"))
        state = self.service.conversations.load("test")
        self.assertEqual(state.revision, 25)
        self.assertEqual(sum(m.role == "user" for m in state.history), 25)
        calls = [msgs for msgs in self.client.calls if "history" in json.loads(msgs[1].content)]
        self.assertEqual(len(calls), 25)
        self.assertLessEqual(max(sum(len(m.content) for m in msgs) for msgs in calls), 120000)
        last = json.loads(calls[-1][1].content)
        self.assertTrue(last["history_truncated"])
        self.assertEqual(last["history"][-1]["content"], "23".ljust(12000, "x"))
        self.assertEqual(last["message"], "24".ljust(12000, "x"))
