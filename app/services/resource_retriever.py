"""Lấy toàn bộ danh sách từ hai nguồn, chưa lọc theo từ khóa."""

import asyncio

from app.clients.catalog import SkillhubClient, ToolCatalogClient
from app.schemas.selection import CatalogSnapshot


class ResourceRetriever:
    def __init__(self, tool_catalog: ToolCatalogClient, skillhub: SkillhubClient):
        self.tool_catalog = tool_catalog
        self.skillhub = skillhub

    async def retrieve(self) -> CatalogSnapshot:
        tools, skills = await asyncio.gather(
            self.tool_catalog.list_tools(), self.skillhub.list_skills()
        )
        return CatalogSnapshot(tools=tools, skills=skills)
