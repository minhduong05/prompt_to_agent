"""Tổng hợp feedback bằng code từ yêu cầu và lựa chọn đã được xác minh."""

from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreationFeedback, MissingCapability, VerificationIssue
from app.schemas.selection import CatalogSnapshot, SelectionResult


def build_creation_feedback(
    requirements: ParsedRequirements, result: SelectionResult, catalog: CatalogSnapshot,
) -> CreationFeedback:
    tasks = {task.id: task for task in requirements.tasks}
    rows = result.selection.task_coverage
    if {row.task_id for row in rows} != tasks.keys():
        raise ValueError("Coverage phải khớp toàn bộ nhiệm vụ trước khi tạo feedback.")
    available_capabilities = {
        capability
        for resource in [*catalog.tools, *catalog.skills]
        if resource.availability != "unavailable"
        for capability in resource.capabilities or []
    }
    missing = []
    issues = [
        VerificationIssue(
            **issue.model_dump(), required=tasks[issue.task_id].required,
        ) for issue in result.verification_issues
    ]
    for row in rows:
        task = tasks[row.task_id]
        if row.status == "uncovered":
            absent = set(task.required_capabilities) - available_capabilities
            if not absent:
                raise ValueError("Chưa có bằng chứng xác nhận năng lực thiếu của task uncovered.")
            missing.extend(
                MissingCapability(
                    task_id=task.id, task_description=task.description,
                    capability=capability, required=task.required, reason=row.reason,
                ) for capability in dict.fromkeys(task.required_capabilities) if capability in absent
            )
        elif row.status == "unknown" and not any(issue.task_id == task.id for issue in issues):
            issues.append(VerificationIssue(
                task_id=task.id, code="COVERAGE_UNVERIFIED",
                message=row.reason, required=task.required,
            ))
    information = [item.model_copy(deep=True) for item in requirements.missing_information]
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
