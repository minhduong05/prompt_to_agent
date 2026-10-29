from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, Query

from app.schemas.profile import AgentProfile, KeyDescription
from app.schemas.requests import CreateProfileRequest
from app.schemas.responses import (
    CreateProfileResponse,
    CreationFeedback,
    MissingCapability,
    MissingInformation,
)

app = FastAPI(
    title="Prompt-to-Agent",
    description="API thử schema. Hiện trả dữ liệu mẫu, chưa gọi LLM hoặc catalog thật.",
)


@app.post(
    "/v1/agent-profiles",
    response_model=CreateProfileResponse,
    summary="Thử JSON profile và creation_feedback bằng dữ liệu mẫu",
)
def create_agent_profile(
    request: CreateProfileRequest,
    demo_case: Literal["ready", "needs_clarification", "unsupported", "both"] = Query(
        default="ready",
        description=(
            "Chọn kịch bản mẫu để thử schema, không phải kết quả phân tích prompt. "
            "both nghĩa là thiếu cả thông tin và năng lực bắt buộc. "
            "Tham số này sẽ bỏ khi nối pipeline thật."
        ),
    ),
) -> CreateProfileResponse:
    missing_information = []
    missing_capabilities = []

    if demo_case in {"needs_clarification", "both"}:
        missing_information.append(
            MissingInformation(
                task_id="task_read_revenue",
                field="crm_system",
                reason="Ví dụ: chưa xác định hệ thống CRM cần kết nối.",
                question="Bạn muốn agent lấy dữ liệu từ hệ thống CRM nào?",
            )
        )

    if demo_case in {"unsupported", "both"}:
        missing_capabilities.append(
            MissingCapability(
                task_id="task_export_excel",
                task_description="Xuất báo cáo thành file Excel",
                capability="report.export.xlsx",
                required=True,
                reason="Ví dụ giả lập thiếu tool xuất Excel; chưa tra cứu catalog thật.",
            )
        )

    if missing_information:
        status = "needs_clarification"
    elif missing_capabilities:
        status = "unsupported"
    else:
        status = "ready"

    can_build = status == "ready"
    messages = ["Đây là dữ liệu mẫu để kiểm tra API, chưa xác minh năng lực thực tế."]
    messages.extend(item.question for item in missing_information)
    messages.extend(item.reason for item in missing_capabilities)
    if can_build:
        messages.append("Kịch bản mẫu đủ điều kiện cấu hình.")

    profile = AgentProfile(
        name="Agent mẫu",
        description=f"Yêu cầu nhận được: {request.prompt}",
        instructions=(
            "Đây là profile minh họa cấu trúc JSON; chưa có logic xử lý nghiệp vụ "
            "hoặc kết nối tool/skill thật."
            + (" Đây là bản dự thảo, cần xử lý creation_feedback trước khi tạo agent."
               if not can_build else "")
        ),
        tools=[],
        skills=[],
        agent_input=KeyDescription(
            key="agent_request",
            description="Dữ liệu người dùng cung cấp khi chạy agent; mô tả mẫu.",
        ),
        agent_output=KeyDescription(
            key="agent_result",
            description="Kết quả xử lý nghiệp vụ; mô tả mẫu.",
        ),
    )

    return CreateProfileResponse(
        request_id=uuid4().hex,
        status=status,
        profile=profile,
        creation_feedback=CreationFeedback(
            can_build=can_build,
            missing_information=missing_information,
            missing_capabilities=missing_capabilities,
            user_message=" ".join(messages),
        ),
    )
