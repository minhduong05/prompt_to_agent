"""Hai nguồn dữ liệu mẫu độc lập; không kết nối hoặc thực thi MCP."""

import asyncio
import json
from pathlib import Path

from app.clients.catalog import CatalogError
from app.schemas.resources import SkillResource, ToolResource
from app.schemas.selection import CatalogSnapshot

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
CATALOG_PROFILES = {
    "mock": ("tools.json", "skills.json"),
    "mygenie": ("mygenie_tools.json", "mygenie_skills.json"),
}


def create_mock_catalogs(profile: str = "mock") -> tuple["MockToolCatalog", "MockSkillhub"]:
    if profile not in CATALOG_PROFILES:
        raise CatalogError(f"Profile catalog không hợp lệ: {profile}.")
    tools_file, skills_file = CATALOG_PROFILES[profile]
    return MockToolCatalog(FIXTURES_DIR / tools_file), MockSkillhub(FIXTURES_DIR / skills_file)


def _load(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CatalogError("Không đọc được catalog mẫu.") from None
    if not isinstance(data, list):
        raise CatalogError("Catalog mẫu phải là danh sách JSON.")
    return data


class MockToolCatalog:
    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else FIXTURES_DIR / "tools.json"

    async def list_tools(self) -> list[ToolResource]:
        data = await asyncio.to_thread(_load, self.path)
        try:
            resources = [ToolResource.model_validate(item, strict=True, extra="forbid") for item in data]
            return CatalogSnapshot(tools=resources).tools
        except ValueError:
            raise CatalogError("Metadata hoặc tên tool trong catalog mẫu không hợp lệ.") from None

    async def get_tool(self, name: str) -> ToolResource | None:
        return next((item for item in await self.list_tools() if item.name == name), None)


class MockSkillhub:
    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else FIXTURES_DIR / "skills.json"

    async def list_skills(self) -> list[SkillResource]:
        data = await asyncio.to_thread(_load, self.path)
        try:
            resources = [SkillResource.model_validate(item, strict=True, extra="forbid") for item in data]
            return CatalogSnapshot(skills=resources).skills
        except ValueError:
            raise CatalogError("Metadata hoặc tên skill trong catalog mẫu không hợp lệ.") from None

    async def get_skill(self, name: str) -> SkillResource | None:
        return next((item for item in await self.list_skills() if item.name == name), None)
