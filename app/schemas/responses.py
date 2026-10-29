from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.profile import AgentProfile


class MissingInformation(BaseModel):
    """Thông tin người dùng cần bổ sung để hoàn thiện cấu hình."""

    task_id: str | None = None
    field: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    question: str = Field(min_length=1)


class MissingCapability(BaseModel):
    """Năng lực chưa có tài nguyên phù hợp để đáp ứng nghiệp vụ."""

    task_id: str = Field(min_length=1)
    task_description: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    required: bool = True
    reason: str = Field(min_length=1)


class CreationFeedback(BaseModel):
    """Thông tin để Builder quyết định tạo agent hoặc phản hồi người dùng."""

    can_build: bool
    missing_information: list[MissingInformation] = Field(default_factory=list)
    missing_capabilities: list[MissingCapability] = Field(default_factory=list)
    user_message: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_can_build(self) -> "CreationFeedback":
        has_blockers = bool(self.missing_information) or any(
            item.required for item in self.missing_capabilities
        )
        if self.can_build == has_blockers:
            raise ValueError(
                "can_build phải là false khi thiếu thông tin hoặc năng lực bắt buộc; "
                "ngược lại phải là true."
            )
        return self


class CreateProfileResponse(BaseModel):
    """Luôn chứa một profile; nếu bị chặn thì profile là bản dự thảo."""

    request_id: str = Field(min_length=1)
    status: Literal["ready", "needs_clarification", "unsupported"]
    profile: AgentProfile
    creation_feedback: CreationFeedback

    @model_validator(mode="after")
    def validate_status(self) -> "CreateProfileResponse":
        feedback = self.creation_feedback
        if feedback.missing_information:
            expected_status = "needs_clarification"
        elif any(item.required for item in feedback.missing_capabilities):
            expected_status = "unsupported"
        else:
            expected_status = "ready"

        if self.status != expected_status:
            raise ValueError(
                f"status phải là '{expected_status}' theo creation_feedback."
            )
        return self
