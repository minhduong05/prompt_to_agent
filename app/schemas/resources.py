"""Metadata từ catalog để tìm, đánh giá và chọn tool/skill.

Resource mở rộng Reference trong profile.py bằng metadata phục vụ lựa chọn.
Tài nguyên được định danh bằng source + name; không yêu cầu ID từ catalog.
Với metadata dạng danh sách: None nghĩa là chưa được catalog cung cấp;
[] nghĩa là catalog xác nhận danh sách rỗng. Không coi metadata chưa biết
là bằng chứng tài nguyên đã đủ năng lực, phụ thuộc hoặc quyền sử dụng.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.profile import SkillReference, ToolReference


class ResourceDependency(BaseModel):
    """Tham chiếu tài nguyên phụ thuộc theo nguồn và tên; phiên bản nếu có."""

    source: Literal["tool_market", "skillhub"]
    name: str = Field(min_length=1)
    version: str | None = Field(default=None, min_length=1)
    required: bool = True


class ToolResource(ToolReference):
    """Tool từ Tool Market, kèm metadata để kiểm tra mức phù hợp."""

    capabilities: list[str] | None = None
    input_schema: dict[str, Any] | bool | None = None
    output_schema: dict[str, Any] | bool | None = None
    dependencies: list[ResourceDependency] | None = None
    required_permissions: list[str] | None = None
    availability: Literal["available", "unavailable", "unknown"] = "unknown"


class SkillResource(SkillReference):
    """Skill từ Skillhub, kèm năng lực và các tool/skill phụ thuộc."""

    capabilities: list[str] | None = None
    dependencies: list[ResourceDependency] | None = None
    required_permissions: list[str] | None = None
    availability: Literal["available", "unavailable", "unknown"] = "unknown"
