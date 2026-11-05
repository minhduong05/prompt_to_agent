from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ClarificationAnswer(BaseModel):
    """Một câu trả lời bổ sung cấu hình, gửi lại cùng prompt gốc."""

    model_config = ConfigDict(extra="forbid")

    task_id: str | None = Field(default=None, min_length=1, max_length=200)
    field: str = Field(min_length=1, max_length=200)
    answer: str = Field(min_length=1, max_length=4000)

    @field_validator("task_id", "field", "answer")
    @classmethod
    def trim_text(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("Câu trả lời và tên trường không được để trống.")
        return value


class CreateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=12000)
    clarifications: list[ClarificationAnswer] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_clarifications(self) -> "CreateProfileRequest":
        keys = [(item.task_id, item.field) for item in self.clarifications]
        if len(keys) != len(set(keys)):
            raise ValueError("Mỗi task/field chỉ có một câu trả lời hiện tại; thay giá trị cũ khi sửa.")
        if sum(len(item.answer) for item in self.clarifications) > 12000:
            raise ValueError("Tổng câu trả lời bổ sung không được vượt quá 12000 ký tự.")
        return self

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Prompt không được để trống")

        return value
