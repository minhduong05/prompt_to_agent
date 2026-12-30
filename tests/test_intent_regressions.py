"""Các trường hợp mô hình trả nhãn gần đúng. Không gọi LLM bên ngoài."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.schemas.resources import SkillResource
from app.services.capabilities import supported_capabilities
from app.services.intent_checks import requires_ocr
from app.services.profile_creation import ProfileCreationService
from app.services.requirement_parser import RequirementParser
from app.services.resource_retriever import ResourceRetriever


def requirements(*tasks, constraints=()):
    return dict(goal="Thử nghiệm", expected_output="Kết quả", constraints=list(constraints),
                tasks=[dict(id=str(i), description=desc, required_capabilities=[label],
                            requires_external_resources=external)
                       for i, (label, desc, external) in enumerate(tasks)])


def parse(*tasks, message="", constraints=()):
    return RequirementParser._parse_content(json.dumps(requirements(*tasks, constraints=constraints)), message)


class IntentChecks(unittest.TestCase):
    def test_chat_only_draft_drops_mailbox_even_when_flag_is_wrong(self):
        for external in (False, True):
            for denial in ("Chỉ trả văn bản trong chat.", "Tuyệt đối không truy cập hộp thư.",
                           "Thu hồi mọi quyền truy cập hộp thư.", "Do not access the mailbox."):
                with self.subTest(external=external, denial=denial):
                    req = parse(("email.draft", "Soạn nội dung email", external),
                                message="Chuyển sang tiếng Việt.", constraints=[denial])
                    self.assertEqual(req.tasks[0].required_capabilities, ["text.draft"])
                    self.assertFalse(req.tasks[0].requires_external_resources)
                    self.assertFalse(req.missing_information)

    def test_save_draft_and_confirmed_send_are_separate_actions(self):
        req = parse(("email.draft", "Lưu bản nháp vào thư mục Drafts", False),
                    ("email.send", "Gửi sau khi xác nhận", True),
                    message="Lưu nháp, chỉ thông báo kết quả trong chat.")
        self.assertEqual([t.required_capabilities for t in req.tasks], [["email.draft"], ["email.send"]])
        self.assertTrue(all(t.requires_external_resources for t in req.tasks))
        self.assertFalse(req.missing_information)

    def test_quoted_denial_does_not_cancel_mailbox(self):
        req = parse(("email.read", "Đọc email", True), message="Tìm thư có tiêu đề “Không truy cập hộp thư”.")
        self.assertFalse(req.missing_information)

    def test_ocr_cancellations(self):
        for message in ("Bỏ yêu cầu OCR.", "Hủy yêu cầu OCR.", "Loại bỏ OCR.", "Bỏ qua OCR.",
                        "OCR không còn cần thiết.", "Không cần OCR.", "Không dùng OCR.",
                        "Remove the OCR requirement.", "No OCR.", "OCR is no longer needed.",
                        "Chỉ đọc lớp chữ.", "Ví dụ: dùng OCR.", "Đọc tên “OCR”."):
            with self.subTest(message=message):
                self.assertFalse(requires_ocr(message))
                req = parse(("document.pdf.text.read", "Đọc lớp chữ", True), message=message)
                self.assertEqual(req.tasks[0].required_capabilities, ["document.pdf.text.read"])

    def test_ocr_positive_clause_still_requires_recognition(self):
        for message in ("Bỏ đọc lớp chữ, bắt buộc OCR.", "Nếu không có lớp chữ thì dùng OCR.",
                        "Bỏ OCR cũ nhưng cần OCR mới.", "Cần nhận dạng chữ.", "Use OCR."):
            with self.subTest(message=message):
                self.assertTrue(requires_ocr(message))

    def test_transfer_mentions_in_read_only_context(self):
        for text in ("Xem lịch sử chuyển tiền", "Tra cứu giao dịch chuyển khoản", "Đọc lịch sử chuyển khoản",
                     "Không chuyển tiền", "Đọc giao dịch, không tra cứu lịch trả nợ",
                     "Thống kê số lần chuyển tiền", "Đếm số giao dịch chuyển khoản",
                     "List transfer history", "Search transfer records"):
            with self.subTest(text=text):
                req = parse(("bank.transactions.read", text, True))
                self.assertEqual(req.tasks[0].required_capabilities, ["bank.transactions.read"])

    def test_document_read_is_not_a_global_alias(self):
        req = parse(("knowledge.search", "Tìm trong kho tri thức", True),
                    ("document.read", "Đọc tệp người dùng tải lên", True),
                    ("document.read", "Đọc tài liệu từ kết quả tìm kiếm", True))
        self.assertEqual([t.required_capabilities for t in req.tasks],
                         [["knowledge.documents.search"], ["document.read"], ["knowledge.documents.read"]])
        other = parse(("knowledge.search", "Tìm tài liệu web, không dùng kho tri thức", True))
        self.assertEqual(other.tasks[0].required_capabilities, ["knowledge.search"])

    def test_skill_does_not_grant_bank_database_or_document_access(self):
        capabilities = ["bank.transfer.execute", "bank.transactions.read", "loan.repayments.schedule.read",
                        "loan.overdue.read", "knowledge.documents.search", "knowledge.documents.read",
                        "database.query.read", "database.query.write"]
        guide = SkillResource(name="guide", capabilities=capabilities, availability="available")
        self.assertEqual(supported_capabilities([guide]), set())


class IntentPipeline(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.db"
        self.client = AsyncMock()
        self.service = ProfileCreationService(ResourceRetriever(*create_mock_catalogs()), self.client,
                                              Settings(conversation_db_path=db))

    async def turn(self, message, tasks, tools, *, conversation="case"):
        names = [name for name in tools if name]
        rows = [dict(task_id=str(i), status="covered", tool_names=[name] if name else [],
                     reason="Kết quả mẫu") for i, name in enumerate(tools)]
        selection = dict(selected_tools=names, selected_skills=[], task_coverage=rows)
        profile = dict(name="Mẫu", description="Kiểm tra", instructions="Thực hiện đúng yêu cầu.",
                       tools=names, agent_input=dict(key="in", description="Đầu vào"),
                       agent_output=dict(key="out", description="Đầu ra"))
        self.client.generate.side_effect = [json.dumps(x) for x in (requirements(*tasks), selection, profile)]
        return await self.service.create_from_turn(ConversationTurnRequest(conversation_id=conversation, message=message))

    async def test_mailbox_grant_and_revocation(self):
        turns = [
            ("Chỉ soạn trong chat. Cấm truy cập hộp thư.", "Soạn email", None),
            ("Lưu nháp vào hộp thư, không gửi.", "Lưu bản nháp vào Drafts", "email"),
            ("Thu hồi quyền truy cập hộp thư.", "Soạn email", None),
        ]
        for i, (message, desc, tool) in enumerate(turns, 1):
            result = await self.turn(message, [("email.draft", desc, True)], [tool])
            self.assertEqual(result.revision, i)
            self.assertEqual(result.builder_payload.tools, [tool] if tool else [])

    async def test_explicit_denial_blocks_contradictory_save_before_selection(self):
        result = await self.turn("Không truy cập hộp thư. Lưu nháp vào Drafts.",
                                 [("email.draft", "Lưu bản nháp vào hộp thư", True)], ["email"])
        self.assertEqual(result.status, "needs_clarification")
        self.assertIsNone(result.builder_payload)
        self.assertEqual(self.client.generate.await_count, 1)

    async def test_transfer_cannot_be_covered_by_read_tool(self):
        result = await self.turn("Thêm chuyển tiền sang tài khoản B.",
                                 [("bank.balances.read", "Đọc số dư", True),
                                  ("bank.transactions.read", "Chuyển 100.000 VND sang tài khoản B", True)],
                                 ["read_bank_balances", "read_bank_transactions"])
        self.assertEqual(result.status, "unsupported")
        self.assertEqual(result.creation_feedback.missing_capabilities[0].capability, "bank.transfer.execute")
        self.assertEqual(result.profile.tools, ["read_bank_balances"])
        self.assertIsNone(result.builder_payload)

    async def test_loan_and_transaction_tasks_do_not_share_labels(self):
        for revision, (text, tool) in enumerate([
            ("Tra cứu lịch trả nợ theo mã hợp đồng", "read_repayment_schedule"),
            ("Liệt kê các khoản vay quá hạn", "read_overdue_loans"),
            ("Đọc lịch sử giao dịch", "read_bank_transactions"),
        ], 1):
            result = await self.turn(text, [("bank.transactions.read", text, True)], [tool])
            self.assertEqual(result.revision, revision)
            self.assertEqual(result.builder_payload.tools, [tool])

    async def test_ocr_required_then_cancelled(self):
        tasks = [("document.pdf.text.read", "Đọc lớp văn bản trong PDF", True)]
        blocked = await self.turn("Bắt buộc OCR.", tasks, ["read_pdf_text"])
        self.assertEqual(blocked.status, "unsupported")
        result = await self.turn("Bỏ yêu cầu OCR. Từ chối bản scan.", tasks, ["read_pdf_text"])
        self.assertEqual(result.revision, 2)
        self.assertEqual(result.builder_payload.tools, ["read_pdf_text"])

    async def test_search_then_read_knowledge_document(self):
        tools = ["search_documents", "read_document_content"]
        result = await self.turn("Tìm và đọc tài liệu nội bộ.",
                                 [("knowledge.search", "Tìm trong kho tri thức nội bộ", True),
                                  ("document.read", "Đọc tài liệu được chọn từ kết quả tìm kiếm", True)], tools)
        self.assertEqual(result.builder_payload.tools, tools)

    async def test_readonly_query_cannot_cover_update(self):
        tools = ["query_database_readonly"]
        read = await self.turn("Chỉ đọc.", [("database.query.read", "Truy vấn chỉ đọc", True)], tools)
        self.assertEqual(read.builder_payload.tools, tools)
        update = await self.turn("Cập nhật bản ghi.", [("database.query.write", "Cập nhật bản ghi", True)], tools)
        self.assertEqual(update.status, "unsupported")
        self.assertIsNone(update.builder_payload)
        self.assertEqual(update.profile.tools, [])
