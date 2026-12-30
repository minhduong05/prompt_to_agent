"""Metadata catalog dùng để chọn và kiểm tra tool/skill.

Tool (Tool Market / MCP Servers) và Skill (Skillhub) là hai nguồn ĐỘC LẬP,
nằm ở hai danh sách riêng của CatalogSnapshot nên không cần trường source,
và không có quan hệ phụ thuộc giữa chúng (giao diện MyGenie cũng không có).
Thẻ trên MyGenie chỉ hiển thị tên, mô tả, phiên bản/trạng thái; capabilities
là nhãn năng lực server dùng để kiểm chứng lựa chọn bằng code.
capabilities=None nghĩa là catalog chưa cung cấp, không phải danh sách rỗng.
"""

from typing import Literal

from pydantic import BaseModel, Field


class CatalogResource(BaseModel):
    name: str = Field(min_length=1)
    description: str | None = Field(default=None, min_length=1)
    version: str | None = Field(default=None, min_length=1)
    capabilities: list[str] | None = None
    availability: Literal["available", "unavailable", "unknown"] = "unknown"


class ToolResource(CatalogResource):
    """Một MCP server/tool trong Tool Market."""


class SkillResource(CatalogResource):
    """Một skill trong Skillhub; không phụ thuộc và không thay thế tool."""
