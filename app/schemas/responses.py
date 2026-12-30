from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.profile import AgentProfile
from app.schemas.builder import BuilderAgentPayload, NativeSkillsBuilderPayload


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


class VerificationIssue(BaseModel):
    """Nhiệm vụ có coverage=unknown: chưa xác minh được, không phải đã xác nhận thiếu."""

    task_id: str = Field(min_length=1)
    message: str = Field(min_length=1)
    required: bool = True


class CreationFeedback(BaseModel):
    """Thông tin để Builder quyết định tạo agent hoặc phản hồi người dùng."""

    can_build: bool
    missing_information: list[MissingInformation] = Field(default_factory=list)
    missing_capabilities: list[MissingCapability] = Field(default_factory=list)
    verification_issues: list[VerificationIssue] = Field(default_factory=list)
    user_message: str = Field(min_length=1)

    @property
    def has_blockers(self) -> bool:
        return bool(self.missing_information) or any(
            item.required for item in [*self.missing_capabilities, *self.verification_issues]
        )

    @property
    def status(self) -> Literal["ready", "needs_clarification", "unsupported"]:
        if self.missing_information:
            return "needs_clarification"
        if any(item.required for item in self.missing_capabilities):
            return "unsupported"
        if any(item.required for item in self.verification_issues):
            return "needs_clarification"
        return "ready"

    @model_validator(mode="after")
    def validate_can_build(self) -> "CreationFeedback":
        if self.can_build == self.has_blockers:
            raise ValueError(
                "can_build phải là false khi thiếu thông tin, năng lực hoặc xác minh bắt buộc; "
                "ngược lại phải là true."
            )
        return self


class CreateProfileResponse(BaseModel):
    """Luôn chứa một profile; nếu bị chặn thì profile là bản dự thảo."""

    request_id: str = Field(min_length=1)
    status: Literal["ready", "needs_clarification", "unsupported"]
    profile: AgentProfile
    creation_feedback: CreationFeedback
    builder_payload: NativeSkillsBuilderPayload | BuilderAgentPayload | None = None

    @model_validator(mode="after")
    def validate_status(self) -> "CreateProfileResponse":
        feedback = self.creation_feedback
        expected_status = feedback.status

        if self.status != expected_status:
            raise ValueError(
                f"status phải là '{expected_status}' theo creation_feedback."
            )
        if self.creation_feedback.can_build != (self.builder_payload is not None):
            raise ValueError("Chỉ được có builder_payload khi can_build=true; bản dự thảo không có payload để gửi.")
        return self


class AssistantMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str = Field(min_length=1)


class ConversationProfileResponse(CreateProfileResponse):
    conversation_id: str
    revision: int = Field(ge=1)
    profile: AgentProfile | None
    assistant_message: AssistantMessage | None = None

    @model_validator(mode="after")
    def validate_question(self) -> "ConversationProfileResponse":
        if self.profile is None and (
            not self.creation_feedback.missing_information or self.assistant_message is None
        ):
            raise ValueError("Lượt chưa có profile phải trả câu hỏi bổ sung.")
        return self
