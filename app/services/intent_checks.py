"""Kiểm tra các mâu thuẫn có bằng chứng cụ thể trong yêu cầu và chỉ dẫn."""

import re
import unicodedata

from app.schemas.requirements import ParsedRequirements, TaskRequirement
from app.schemas.responses import MissingInformation
from app.services.capabilities import can_run_locally, canonical_capability

# Trích dẫn dữ liệu mẫu bằng ngoặc kép. Tên công cụ trong backtick vẫn là định danh.
_QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”')
_NEGATIVE = re.compile(
    r"\b(?:không(?: được| cần| dùng| sử dụng| có| hỗ trợ| yêu cầu)?|cấm|tránh|bỏ qua|"
    r"do not|don't|never|without|no|avoid|must not|not allowed to)\b"
)
_OCR = re.compile(r"\b(?:ocr|nhận dạng (?:ký tự|chữ)|optical character recognition)\b")
_USAGE = re.compile(
    r"\b(?:gọi|dùng|sử dụng|qua|bằng|chạy|kích hoạt|thực thi|invoke|use|call|run|via|using|with)"
    r"\s+(?:(?:tool|công cụ|hàm|the|function|mcp)\s+)*[\x60'\x22]*([a-z][a-z0-9_]+)\b"
)


def _clauses(text: str):
    text = unicodedata.normalize("NFC", text).lower()
    for line in text.splitlines():
        if re.match(r"\s*(?:ví dụ|example|dữ liệu mẫu)\s*:", line):
            continue
        yield from re.split(r"[.;!?,]|\b(?:nhưng|but|thay vào đó|sau đó)\b", _QUOTED.sub(" ", line))


def _positive(clause: str, start: int) -> bool:
    before = clause[:start]
    # “Nếu không có dữ liệu thì gọi ...” vẫn yêu cầu thực hiện hành động sau điều kiện.
    context = re.split(r"\b(?:thì|then)\b", before)[-1]
    return not _NEGATIVE.search(context)


_REVOKE_OCR = re.compile(
    r"\b(?:bỏ|loại bỏ|hủy|huỷ|gỡ|remove|drop|cancel|disable|skip)"
    r"(?:\s+(?:yêu cầu|bước|việc|dùng|sử dụng|the|requirement|for|to|use))*\s*$"
)
_OCR_DISABLED = re.compile(
    r"^\s+(?:không (?:còn|cần|bắt buộc)|đã (?:bỏ|hủy)|(?:is )?(?:no longer|not required|disabled))\b"
)


def requires_ocr(text: str) -> bool:
    for clause in _clauses(text):
        for match in _OCR.finditer(clause):
            if (_positive(clause, match.start())
                    and not _REVOKE_OCR.search(clause[:match.start()])
                    and not _OCR_DISABLED.match(clause[match.end():])):
                return True
    return False


_NO_MAILBOX = re.compile(
    r"\b(?:(?:không|cấm|thu hồi|không được|do not|don't|never|no)\b.{0,36}"
    r"(?:truy cập|kết nối|thao tác|sử dụng|access|use)\b.{0,20}(?:hộp thư|mailbox|inbox)"
    r"|no mailbox access)\b"
)
_CHAT_ONLY = re.compile(r"\b(?:chỉ\b.{0,45}\bchat|chat only|only\b.{0,35}\bchat)\b")
_SAVE_DRAFT = re.compile(r"\b(?:lưu|ghi|save|store)\b.{0,40}\b(?:nháp|drafts?|hộp thư|mailbox)\b")
_KNOWLEDGE = re.compile(r"\b(?:kho (?:tri thức|kiến thức)|knowledge base)\b")
_LOAN_SCHEDULE = re.compile(r"\b(?:lịch trả nợ|repayment schedule)\b")
_OVERDUE = re.compile(r"\b(?:(?:khoản vay|nợ|khoản nợ) quá hạn|overdue loans?)\b")
# Chỉ sửa khi có động từ thực hiện, tránh hiểu "đọc giao dịch chuyển khoản"
# hoặc "thống kê số lần chuyển tiền" thành yêu cầu phát lệnh.
_TRANSFER = re.compile(
    r"(?:^\s*|\b(?:thì|rồi|bắt buộc|thực hiện|tự động|then|must)\s+)"
    r"(?:chuyển (?:khoản(?! vay)|tiền|\d[\d ]*\s*(?:vnd|đồng|usd|đ))|transfer (?:money|funds|\d+))\b"
)


def _requested(pattern: re.Pattern, text: str) -> bool:
    return any(_positive(c, m.start()) for c in _clauses(text) for m in pattern.finditer(c))


def _replace(task: TaskRequirement, old: str, new: str) -> None:
    task.required_capabilities = list(dict.fromkeys(
        new if label == old else label for label in task.required_capabilities
    ))


def _check_mailbox(requirements: ParsedRequirements, message: str) -> None:
    # Chỉ xét tin mới và các ràng buộc còn hiệu lực, không khôi phục lệnh cấm từ lịch sử.
    clauses = list(_clauses("\n".join([message, *requirements.constraints])))
    denied = any(_NO_MAILBOX.search(c) for c in clauses)
    chat_only = any(_CHAT_ONLY.search(c) for c in clauses)
    for task in requirements.tasks:
        local_draft = denied or chat_only or not task.requires_external_resources
        if (local_draft and "email.draft" in task.required_capabilities
                and not _requested(_SAVE_DRAFT, task.description)):
            _replace(task, "email.draft", "text.draft")
            task.requires_external_resources = not can_run_locally(task.required_capabilities)
        if denied and any(canonical_capability(c) in {"email.read", "email.send", "email.draft"}
                          for c in task.required_capabilities):
            if not requirements.missing_information:
                requirements.missing_information.append(MissingInformation(
                    task_id=task.id, field="mailbox_access",
                    reason="Tác vụ cần hộp thư nhưng yêu cầu hiện hành cấm truy cập.",
                    question="Bạn muốn chỉ soạn trong chat hay cho phép thao tác với hộp thư?",
                ))
            return


def _check_bank_task(task: TaskRequirement) -> None:
    if "bank.transactions.read" not in task.required_capabilities:
        return
    # Không suy ra quyền chuyển tiền từ mô tả của một truy vấn lịch sử chuyển khoản.
    text = unicodedata.normalize("NFC", task.description).lower()
    if re.search(r"\b(?:lịch sử|history|danh sách giao dịch|transaction list)\b", text):
        return
    # Tách câu sau khi bỏ dấu phân cách hàng nghìn trong số tiền.
    text = re.sub(r"(?<=\d)[.,](?=\d)", "", text)
    if _requested(_TRANSFER, text):
        _replace(task, "bank.transactions.read", "bank.transfer.execute")
    elif not re.search(r"\b(?:giao dịch|transactions?)\b", text):
        schedule = _requested(_LOAN_SCHEDULE, text)
        overdue = _requested(_OVERDUE, text)
        if schedule != overdue:
            _replace(task, "bank.transactions.read",
                     "loan.repayments.schedule.read" if schedule else "loan.overdue.read")


def normalize_task_intents(requirements: ParsedRequirements, message: str) -> None:
    """Sửa nhãn theo phạm vi từng nhiệm vụ trước khi kiểm tra catalog."""
    _check_mailbox(requirements, message)
    searched = False
    for task in requirements.tasks:
        _check_bank_task(task)
        source = _requested(_KNOWLEDGE, task.description)
        if "knowledge.search" in task.required_capabilities and source:
            _replace(task, "knowledge.search", "knowledge.documents.search")
        if "knowledge.documents.search" in task.required_capabilities:
            searched = True
        # document.read cũng có thể là tệp người dùng tải lên. Chỉ dùng quyền kho
        # khi nhiệm vụ ghi rõ nguồn hoặc đọc kết quả của bước tìm trong kho.
        from_results = searched and re.search(r"\b(?:kết quả tìm kiếm|search results?)\b", task.description, re.I)
        if "document.read" in task.required_capabilities and (source or from_results):
            _replace(task, "document.read", "knowledge.documents.read")


def check_document_tasks(requirements: ParsedRequirements, message: str) -> None:
    """Ngăn thao tác đọc lớp chữ được dùng thay cho nhận dạng ảnh scan."""
    readers = [t for t in requirements.tasks if "document.pdf.text.read" in t.required_capabilities]
    explicit = any("document.pdf.ocr" in t.required_capabilities for t in requirements.tasks)
    for task in readers:
        if requires_ocr(task.description) or (
            len(readers) == 1 and not explicit and requires_ocr(message)
            and not re.search(r"\b(tùy chọn|nếu có|optional|if available)\b", message.lower())
        ):
            task.required_capabilities = list(dict.fromkeys(
                "document.pdf.ocr" if c == "document.pdf.text.read" else c for c in task.required_capabilities
            ))
            task.requires_external_resources = True


def check_instructions(text: str, tools: list[str], catalog_names: set[str]) -> None:
    """Chặn tham chiếu thực thi đến tool không được cấp, bỏ qua ví dụ và câu cấm."""
    denied = catalog_names.difference(tools)
    for clause in _clauses(text):
        for match in _USAGE.finditer(clause):
            name = match[1]
            # Các tên như email, slide cũng là danh từ thông thường.
            if name in denied and ("_" in name or re.search(r"\b(tool|công cụ|mcp|hàm|function)\b", match[0])):
                if _positive(clause, match.start()):
                    raise ValueError(f"Chỉ dẫn sử dụng {name} ngoài danh sách tool được cấp.")
        for call in re.finditer(r"\b([a-z][a-z0-9_]+)\(", clause):
            if call[1] in denied and _positive(clause, call.start()):
                raise ValueError(f"Không được gọi tool {call[1]} chưa được cấp.")
