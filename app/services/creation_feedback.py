"""Tổng hợp feedback bằng code từ yêu cầu và lựa chọn đã được xác minh."""

from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreationFeedback, MissingCapability, MissingInformation, VerificationIssue
from app.schemas.selection import CatalogSnapshot, SelectionResult
from app.services.capabilities import canonical_capability, supported_capabilities


def build_creation_feedback(
    requirements: ParsedRequirements, result: SelectionResult, catalog: CatalogSnapshot,
) -> CreationFeedback:
    tasks = {task.id: task for task in requirements.tasks}
    rows = result.selection.task_coverage
    if {row.task_id for row in rows} != tasks.keys():
        raise ValueError("Coverage phải khớp toàn bộ nhiệm vụ trước khi tạo feedback.")
    available_capabilities = supported_capabilities([*catalog.tools, *catalog.skills])
    missing: list[MissingCapability] = []
    issues: list[VerificationIssue] = []
    for row in rows:
        task = tasks[row.task_id]
        if row.status == "uncovered":
            absent = [
                label for label in dict.fromkeys(task.required_capabilities)
                if canonical_capability(label) not in available_capabilities
            ]
            if not absent:
                raise ValueError("Chưa có bằng chứng xác nhận năng lực thiếu của task uncovered.")
            missing.extend(
                MissingCapability(
                    task_id=task.id, task_description=task.description,
                    capability=capability, required=task.required, reason=row.reason,
                ) for capability in absent
            )
        elif row.status == "unknown":
            issues.append(VerificationIssue(task_id=task.id, message=row.reason, required=task.required))
    information = [item.model_copy(deep=True) for item in requirements.missing_information]
    # Phần tùy chọn chỉ có thể bỏ qua khi vẫn còn ít nhất một nhiệm vụ thực hiện được.
    if not information and not any(t.required for t in tasks.values()) and not any(
        row.status == "covered" for row in rows
    ):
        information.append(MissingInformation(
            field="goal", reason="Không còn nhiệm vụ khả dụng.",
            question="Chưa có nhiệm vụ nào thực hiện được. Bạn muốn thay đổi mục tiêu nào?",
        ))
    blocked = bool(information) or any(item.required for item in [*missing, *issues])
    messages = [
        "Profile là bản dự thảo, cần xử lý các điểm còn thiếu trước khi tạo agent."
        if blocked else
        "Đủ điều kiện tạo cấu hình theo yêu cầu và catalog đã kiểm tra; chưa thực thi nghiệp vụ."
    ]
    messages.extend(item.question for item in information)
    messages.extend(
        f"{'Thiếu năng lực bắt buộc' if item.required else 'Chưa hỗ trợ phần tùy chọn'}: "
        f"{item.capability} ({item.task_description})." for item in missing
    )
    messages.extend(f"Cần xác minh nhiệm vụ {item.task_id}: {item.message}" for item in issues)
    return CreationFeedback(
        can_build=not blocked, missing_information=information,
        missing_capabilities=missing, verification_issues=issues,
        user_message=" ".join(messages),
    )
