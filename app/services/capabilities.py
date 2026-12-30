"""Quy tắc đối chiếu nhãn giữa yêu cầu, tài nguyên và feedback."""

from collections.abc import Iterable

from app.schemas.resources import CatalogResource, SkillResource

# Chỉ thêm cặp cùng nghiệp vụ. Ví dụ giao việc và tạo việc là hai hành động khác nhau.
CAPABILITY_ALIASES = {
    "file.excel.export": "report.export.xlsx",
    "file.export.excel": "report.export.xlsx",
    "excel.export": "report.export.xlsx",
    "file.csv.write": "report.export.csv",
    "document.pdf.ocr.read": "document.pdf.ocr",
    "pdf.ocr": "document.pdf.ocr",
    "communication.email.send": "email.send",
    "notification.email.send": "email.send",
    "email.report.send": "email.send",
    "mail.send": "email.send",
    "task.follow_up.create": "task.create",
    "task.tracking.create": "task.create",
    "workflow.task.create": "task.create",
    "document.approval.submit": "approval.submit",
    "database.query.read": "database.query.readonly",
}

# Chỉ áp dụng khi parser cũng xác nhận dữ liệu đã có và không cần thao tác ngoài.
LOCAL_CAPABILITIES = frozenset({
    "text.qa", "text.summarize", "text.translate", "text.draft", "text.rewrite",
    "text.generate", "text.format", "text.analyze", "text.compare", "text.classify", "text.extract",
    "data.analyze", "data.aggregate", "data.compare", "data.summarize", "data.format",
    "revenue.monthly.aggregate",
})


def canonical_capability(label: str) -> str:
    return CAPABILITY_ALIASES.get(label, label)


def can_run_locally(labels: Iterable[str]) -> bool:
    return all(canonical_capability(label) in LOCAL_CAPABILITIES for label in labels)


# Skill mô tả quy trình không thể chứng minh khả năng truy cập hệ thống ngoài.
TOOL_REQUIRED = frozenset({
    "email.send", "email.read", "email.draft", "communication.zalo_oa.send",
    "bank.transactions.read", "bank.balances.read", "bank.transfer.execute",
    "loan.repayments.schedule.read", "loan.overdue.read",
    "knowledge.documents.search", "knowledge.documents.read",
    "database.query.readonly", "database.query.write",
    "document.pdf.ocr", "document.pdf.text.read", "file.csv.read", "file.xlsx.read",
    "task.create", "task.list", "task.update", "task.report", "staff.directory.read",
    "approval.submit", "approval.status.read", "document.sign.route",
    "crm.revenue.read", "crm.customers.read", "crm.opportunities.read", "crm.activities.read",
    "report.export.xlsx", "report.export.pdf", "report.export.csv", "report.export.docx",
    "report.export.pptx", "workflow.run", "automation.trigger", "code.execute",
})


def supported_capabilities(resources: Iterable[CatalogResource]) -> set[str]:
    supported = set()
    for item in resources:
        if item.availability == "unavailable":
            continue
        labels = set(map(canonical_capability, item.capabilities or []))
        if isinstance(item, SkillResource):
            labels -= TOOL_REQUIRED
        supported.update(labels)
    return supported
