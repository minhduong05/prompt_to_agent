"""AgentProfile: Single-Agent Form của AutoAgent (Listing 9) + các trường Builder.

Chỉ giữ trường thực sự được dùng:
- name, description, instructions, tools, agent_input, agent_output, variables
  theo Listing 9 (arXiv 2502.05957v3, mục 6.6.1).
- provider, model, conversation_starters (và skills khi Builder hỗ trợ) theo
  body POST /api/agents của MyGenie Agent Builder.
tools/skills chỉ là TÊN tài nguyên server đã chọn; metadata nằm ở catalog.
model_parameters luôn là {} nên do bước xuất payload tự điền, không bắt LLM sinh.
"""

import re
from typing import Annotated

from pydantic import BaseModel, Field, FiniteFloat, field_validator

NonEmptyName = Annotated[str, Field(min_length=1)]

# {ten_bien} là placeholder; {{...}} là văn bản thường, không phải placeholder.
PLACEHOLDER_PATTERN = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})")


class KeyDescription(BaseModel):
    key: str = Field(min_length=1)
    description: str = Field(min_length=1)


class AgentVariable(BaseModel):
    """Biến nghiệp vụ; tên biến là khóa trong dictionary variables."""

    description: str = Field(min_length=1)
    value: str | int | FiniteFloat | bool | None

    @field_validator("value")
    @classmethod
    def reject_nested_placeholder(cls, value):
        if isinstance(value, str) and PLACEHOLDER_PATTERN.search(value):
            raise ValueError("Biến không được tham chiếu placeholder khác. Dùng {{...}} cho văn bản.")
        return value


class AgentProfile(BaseModel):
    """Cấu hình MỘT agent; tools/skills là tên đúng như catalog."""

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    tools: list[NonEmptyName] = Field(default_factory=list)
    skills: list[NonEmptyName] | None = None
    conversation_starters: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=list, max_length=4,
    )
    agent_input: KeyDescription
    agent_output: KeyDescription
    variables: dict[str, AgentVariable] = Field(default_factory=dict)

    @field_validator("conversation_starters")
    @classmethod
    def unique_starters(cls, values: list[str]) -> list[str]:
        # Giữ câu đầu tiên và thứ tự gợi ý. Không tự bỏ câu trắng do model trả sai.
        trimmed = [value.strip() for value in values]
        if any(not value for value in trimmed):
            raise ValueError("Câu gợi ý không được để trống.")
        return list(dict.fromkeys(trimmed))
