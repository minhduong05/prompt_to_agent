"""Hợp đồng gửi Builder; không chứa metadata hoặc feedback nội bộ."""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

NonEmptyText = Annotated[str, Field(min_length=1)]


class BuilderAgentPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NonEmptyText
    description: NonEmptyText
    instructions: NonEmptyText
    provider: NonEmptyText
    model: NonEmptyText
    model_parameters: dict[str, Any] = Field(default_factory=dict, max_length=0)
    tools: list[NonEmptyText]
    conversation_starters: list[NonEmptyText] = Field(min_length=1, max_length=4)

    @field_validator("tools", "conversation_starters")
    @classmethod
    def distinct_nonblank_names(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(values) != len(set(values)):
            raise ValueError("Danh sách không được chứa chuỗi trắng hoặc phần tử trùng.")
        return values


class NativeSkillsBuilderPayload(BuilderAgentPayload):
    """Adapter dự kiến cho Builder tương lai; chỉ bật khi bên họ hỗ trợ trường skills."""

    skills: list[NonEmptyText]
