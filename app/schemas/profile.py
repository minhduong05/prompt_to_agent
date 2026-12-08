from typing import Annotated, Any, Literal
from pydantic import BaseModel, Field

BuilderCategory = Literal[
    "General",
    "Search & Research",
    "Documents & Content",
    "Data & Analysis",
    "Communication",
    "Meetings & Scheduling",
    "Reporting & Presentation",
    "Planning & Decision Support",
    "Workflow & Automation",
    "Marketing",
    "Sales & Customer Service",
    "Credit & Lending",
    "Risk & Compliance",
    "Finance & Accounting",
    "Legal & Procurement",
    "IT",
]


class KeyDescription(BaseModel):
    key: str = Field(min_length=1)
    description: str = Field(min_length=1)


class AgentVariable(BaseModel):
    """Biến nghiệp vụ; tên biến là khóa trong dictionary variables."""

    description: str = Field(min_length=1)
    value: str | int | float | bool | None


class ToolReference(BaseModel):
    """Tham chiếu tool bằng nguồn và tên trong Tool Market."""

    source: Literal["tool_market"] = "tool_market"
    name: str = Field(min_length=1)
    description: str | None = Field(default=None, min_length=1)
    version: str | None = Field(default=None, min_length=1)
    binding_ref: str | None = Field(default=None, min_length=1)


class SkillReference(BaseModel):
    """Tham chiếu skill bằng nguồn và tên trong Skillhub."""

    source: Literal["skillhub"] = "skillhub"
    name: str = Field(min_length=1)
    description: str | None = Field(default=None, min_length=1)
    version: str | None = Field(default=None, min_length=1)
    content_ref: str | None = Field(default=None, min_length=1)


class AgentProfile(BaseModel):
    """Nội dung cấu hình và các tài nguyên được chọn cho agent."""

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    category: BuilderCategory = Field(
        default="General",
        description="Danh mục gợi ý theo giao diện MyGenie Agent Builder; metadata nội bộ.",
    )
    instructions: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    model_parameters: dict[str, Any] = Field(default_factory=dict, max_length=0)
    model_selection_reason: str = Field(min_length=1, description=(
        "Lý do ngắn gọn đề xuất cặp provider/model; nêu giới hạn thông tin. "
        "Metadata nội bộ, không phải trường payload của Builder."
    ))
    tools: list[ToolReference] = Field(default_factory=list)
    skills: list[SkillReference] | None = None
    conversation_starters: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=list, max_length=4,
    )
    agent_input: KeyDescription
    agent_output: KeyDescription
    variables: dict[str, AgentVariable] = Field(default_factory=dict)
