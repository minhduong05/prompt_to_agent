"""Interface để thay catalog giả lập bằng client MCP khi có kết nối thật."""

from typing import Protocol

from app.schemas.resources import SkillResource, ToolResource


class CatalogError(Exception):
    """Lỗi catalog; không được chuyển thành danh sách tài nguyên rỗng."""


class ToolCatalogClient(Protocol):
    async def list_tools(self) -> list[ToolResource]: ...

    async def get_tool(self, name: str) -> ToolResource | None: ...


class SkillhubClient(Protocol):
    async def list_skills(self) -> list[SkillResource]: ...

    async def get_skill(self, name: str) -> SkillResource | None: ...
