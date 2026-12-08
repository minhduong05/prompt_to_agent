"""Test catalog và LLM selection hoàn toàn offline."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.clients.catalog import CatalogError
from app.clients.llm import LLMConnectionError
from app.clients.mock_catalog import MockSkillhub, MockToolCatalog, create_mock_catalogs
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.schemas.resources import SkillResource, ToolResource
from app.schemas.selection import CatalogSnapshot
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import CatalogTooLargeError, ResourceSelectionError, ResourceSelector


def setUpModule():
    dotenv_patch = patch("app.config.load_dotenv", return_value=False)
    dotenv_patch.start()
    unittest.addModuleCleanup(dotenv_patch.stop)
    clean_environment = {name: value for name, value in os.environ.items() if not name.startswith("PTA_")}
    env_patch = patch.dict(os.environ, clean_environment, clear=True)
    env_patch.start()
    unittest.addModuleCleanup(env_patch.stop)


def requirements():
    return ParsedRequirements.model_validate({
        "goal": "Báo cáo doanh thu CRM demo",
        "tasks": [
            {"id": "read", "description": "Đọc CRM", "required_capabilities": ["crm.revenue.read"]},
            {"id": "aggregate", "description": "Tổng hợp", "required_capabilities": ["revenue.monthly.aggregate"]},
            {"id": "export", "description": "Xuất Excel", "required_capabilities": ["report.export.xlsx"]},
        ],
        "expected_output": "Báo cáo Excel",
    })


def selection():
    return {
        "selected_tools": ["read_crm_revenue", "export_excel"],
        "selected_skills": ["monthly_revenue_analysis"],
        "task_coverage": [
            {"task_id": "read", "status": "covered", "tool_names": ["read_crm_revenue"], "skill_names": [], "reason": "Đọc CRM"},
            {"task_id": "aggregate", "status": "covered", "tool_names": [], "skill_names": ["monthly_revenue_analysis"], "reason": "Tổng hợp"},
            {"task_id": "export", "status": "covered", "tool_names": ["export_excel"], "skill_names": [], "reason": "Xuất Excel"},
        ],
        "uncovered_task_ids": [],
    }


class FakeLLM:
    def __init__(self, *results):
        self.results = iter(results)
        self.calls = []

    async def generate(self, messages):
        self.calls.append(list(messages))
        return next(self.results)


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_catalog_and_get_by_name(self):
        tools, skills = MockToolCatalog(), MockSkillhub()
        catalog = await ResourceRetriever(tools, skills).retrieve()
        self.assertEqual(len(catalog.tools), 30)
        self.assertEqual(len(catalog.skills), 20)
        self.assertIsNone(await tools.get_tool("missing"))
        self.assertEqual((await skills.get_skill("monthly_revenue_analysis")).dependencies[0].name, "read_crm_revenue")
        self.assertNotIn("id", catalog.tools[0].model_dump())

    async def test_mygenie_catalog_profile_loads_12_mcp_servers_and_8_skills(self):
        tools, skills = create_mock_catalogs("mygenie")
        catalog = await ResourceRetriever(tools, skills).retrieve()
        self.assertEqual(
            {item.name for item in catalog.tools},
            {
                "col_mcp", "dashboard", "email", "gen_file", "get_timezone_tool", "meeting",
                "sandbox", "schedule_tool", "slide", "task_tools", "trinh_ky", "workflow",
            },
        )
        self.assertEqual(
            {item.name for item in catalog.skills},
            {
                "email-usage", "genie-task", "create-readme", "writing-great-skills",
                "feature-forge", "analyze", "pandas-pro", "datanalysis-credit-risk",
            },
        )
        self.assertEqual((await skills.get_skill("email-usage")).dependencies[0].name, "email")
        self.assertEqual((await skills.get_skill("genie-task")).dependencies[0].name, "task_tools")

    async def test_all_catalog_profile_merges_mock_and_mygenie_without_duplicates(self):
        tools, skills = create_mock_catalogs("all")
        catalog = await ResourceRetriever(tools, skills).retrieve()
        self.assertEqual(len(catalog.tools), 42)
        self.assertEqual(len(catalog.skills), 28)
        self.assertIsNotNone(await tools.get_tool("read_crm_revenue"))
        self.assertIsNotNone(await tools.get_tool("trinh_ky"))
        self.assertIsNotNone(await skills.get_skill("monthly_revenue_analysis"))
        self.assertIsNotNone(await skills.get_skill("email-usage"))

    async def test_broken_catalog_is_not_empty_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.json"
            with self.assertRaises(CatalogError):
                await MockToolCatalog(missing).list_tools()
            invalid = Path(directory) / "invalid.json"
            invalid.write_text('{"tools": []}', encoding="utf-8")
            with self.assertRaises(CatalogError):
                await MockToolCatalog(invalid).list_tools()

    def test_duplicate_names_are_rejected_per_source(self):
        with self.assertRaises(ValueError):
            CatalogSnapshot(tools=[ToolResource(name="same"), ToolResource(name="same")])
        CatalogSnapshot(tools=[ToolResource(name="same")], skills=[SkillResource(name="same")])


class SelectorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.catalog = await ResourceRetriever(MockToolCatalog(), MockSkillhub()).retrieve()

    async def run_selection(self, result=None, catalog=None, settings=None):
        client = FakeLLM(json.dumps(result if result is not None else selection()))
        selector = ResourceSelector(client, settings or Settings(selector_max_repairs=0))
        return await selector.select(requirements(), catalog if catalog is not None else self.catalog)

    async def test_llm_receives_entire_catalog_without_keyword_filter(self):
        client = FakeLLM(json.dumps(selection()))
        result = await ResourceSelector(client).select(requirements(), self.catalog)
        payload = json.loads(client.calls[0][1].content)
        self.assertEqual(
            payload["catalog"], self.catalog.model_dump(mode="json")
        )
        self.assertIn("send_email", [tool["name"] for tool in payload["catalog"]["tools"]])
        self.assertEqual(client.calls[0][0].role, "system")
        self.assertNotIn("{{schema}}", client.calls[0][0].content)
        self.assertEqual(result.tools[0].name, "read_crm_revenue")
        self.assertEqual(len(result.selection.task_coverage), 3)
        self.assertFalse(result.verification_issues)

    async def test_fabricated_name_triggers_repair(self):
        invalid = selection()
        invalid["selected_tools"].append("imaginary_tool")
        client = FakeLLM(json.dumps(invalid), json.dumps(selection()))
        result = await ResourceSelector(client).select(requirements(), self.catalog)
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(client.calls[0][1], client.calls[1][1])
        self.assertEqual(len(result.tools), 2)

    async def test_wrong_names_missing_tasks_or_unselected_references_are_rejected(self):
        invalid = selection()
        invalid["selected_tools"] = ["wrong_name", "export_excel"]
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(invalid)
        invalid = selection()
        invalid["task_coverage"].pop()
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(invalid)
        invalid = selection()
        invalid["task_coverage"][0]["tool_names"] = ["send_email"]
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(invalid)

    async def test_missing_dependency_is_rejected(self):
        invalid = selection()
        invalid["selected_tools"].remove("read_crm_revenue")
        invalid["task_coverage"][0].update(status="unknown", tool_names=[])
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(invalid)

    async def test_cycles_are_rejected(self):
        data = self.catalog.model_dump()
        data["tools"][0]["dependencies"] = [{"source": "skillhub", "name": "monthly_revenue_analysis"}]
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(catalog=CatalogSnapshot.model_validate(data))

    async def test_limits_include_dependencies(self):
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(settings=Settings(max_tools=1, selector_max_repairs=0))

    async def test_all_relevant_overlapping_resources_can_exceed_ten_per_type(self):
        metadata = {
            "capabilities": ["data.analyze"], "dependencies": [],
            "required_permissions": [], "availability": "available",
        }
        # Hai nguồn có thể dùng cùng tên; chức năng trùng không bị loại.
        names = [f"analysis_{index}" for index in range(15)]
        catalog = CatalogSnapshot(
            tools=[ToolResource(name=name, **metadata) for name in names],
            skills=[SkillResource(name=name, **metadata) for name in names],
        )
        request = ParsedRequirements.model_validate({
            "goal": "Phân tích dữ liệu",
            "tasks": [{"id": "analyze", "description": "Phân tích", "required_capabilities": ["data.analyze"]}],
            "expected_output": "Kết quả phân tích",
        })
        proposal = {
            "selected_tools": names, "selected_skills": names,
            "task_coverage": [{"task_id": "analyze", "status": "covered", "tool_names": names,
                               "skill_names": names, "reason": "Tất cả tài nguyên đều hỗ trợ phân tích dữ liệu."}],
            "uncovered_task_ids": [],
        }
        client = FakeLLM(json.dumps(proposal))
        result = await ResourceSelector(client, Settings()).select(request, catalog)
        self.assertEqual(result.selection.selected_tools, names)
        self.assertEqual(result.selection.selected_skills, names)
        self.assertEqual(len(result.tools), 15)
        self.assertEqual(len(result.skills), 15)
        self.assertEqual(result.selection.task_coverage[0].status, "covered")
        self.assertFalse(result.verification_issues)
        payload = json.loads(client.calls[0][1].content)
        self.assertEqual(payload["limits"], {"max_tools": None, "max_skills": None})
        self.assertEqual(len(payload["catalog"]["tools"]), 15)
        self.assertEqual(len(payload["catalog"]["skills"]), 15)

    async def test_unavailable_and_unrelated_resources_are_rejected(self):
        catalog = self.catalog.model_copy(deep=True)
        catalog.tools[0].availability = "unavailable"
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(catalog=catalog)
        invalid = selection()
        invalid["selected_tools"].append("send_email")
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(invalid)

    async def test_metadata_unknown_downgrades_covered_to_unknown(self):
        catalog = self.catalog.model_copy(deep=True)
        catalog.tools[0].capabilities = None
        result = await self.run_selection(catalog=catalog)
        self.assertEqual(result.selection.task_coverage[0].status, "unknown")
        self.assertEqual(result.selection.task_coverage[1].status, "unknown")
        self.assertEqual(len(result.verification_issues), 2)

    async def test_declared_permissions_require_verification(self):
        catalog = self.catalog.model_copy(deep=True)
        catalog.tools[0].required_permissions = ["crm.read"]
        result = await self.run_selection(catalog=catalog)
        self.assertEqual(result.selection.task_coverage[0].status, "unknown")

    async def test_capability_mismatch_is_rejected(self):
        invalid = selection()
        invalid["task_coverage"][2]["tool_names"] = ["read_crm_revenue"]
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(invalid)

    async def test_missing_export_is_reported_without_hallucinating_tool(self):
        catalog = self.catalog.model_copy(deep=True)
        catalog.tools = [tool for tool in catalog.tools if tool.name != "export_excel"]
        proposal = selection()
        proposal["selected_tools"].remove("export_excel")
        proposal["task_coverage"][2].update(status="uncovered", tool_names=[])
        proposal["uncovered_task_ids"] = ["export"]
        result = await self.run_selection(proposal, catalog)
        self.assertEqual(result.selection.uncovered_task_ids, ["export"])

    async def test_uncovered_with_unknown_catalog_is_not_confirmed_missing(self):
        catalog = CatalogSnapshot(tools=[ToolResource(name="mysterious_tool")])
        proposal = {"selected_tools": [], "selected_skills": [], "uncovered_task_ids": ["read", "aggregate", "export"],
                    "task_coverage": [{"task_id": task.id, "status": "uncovered", "reason": "No evidence"}
                                      for task in requirements().tasks]}
        result = await self.run_selection(proposal, catalog)
        self.assertEqual(result.selection.uncovered_task_ids, [])
        self.assertTrue(all(row.status == "unknown" for row in result.selection.task_coverage))

    async def test_names_only_resources_are_allowed_but_not_verified(self):
        catalog = CatalogSnapshot(
            tools=[ToolResource(name="read_crm_revenue"), ToolResource(name="export_excel")],
            skills=[SkillResource(name="monthly_revenue_analysis")],
        )
        result = await self.run_selection(catalog=catalog)
        self.assertTrue(all(row.status == "unknown" for row in result.selection.task_coverage))

    async def test_catalog_too_large_does_not_get_silently_truncated(self):
        client = FakeLLM()
        with self.assertRaises(CatalogTooLargeError):
            await ResourceSelector(client, Settings(selector_max_input_chars=1000)).select(requirements(), self.catalog)
        self.assertEqual(client.calls, [])

    async def test_llm_connection_error_propagates(self):
        class BrokenClient:
            async def generate(self, messages):
                raise LLMConnectionError("offline")

        with self.assertRaises(LLMConnectionError):
            await ResourceSelector(BrokenClient()).select(requirements(), self.catalog)

    async def test_selection_timeout(self):
        class SlowClient:
            async def generate(self, messages):
                await asyncio.Event().wait()

        with self.assertRaises(ResourceSelectionError):
            await ResourceSelector(SlowClient(), Settings(selector_timeout_seconds=0.01)).select(requirements(), self.catalog)

    async def test_pure_llm_task_is_covered_without_external_tools(self):
        request = ParsedRequirements.model_validate({
            "goal": "Hỏi đáp tiếng Việt",
            "tasks": [{
                "id": "qa",
                "description": "Trả lời câu hỏi người dùng bằng tiếng Việt",
                "requires_external_resources": False,
                "required_capabilities": ["text.qa"],
            }],
            "expected_output": "Câu trả lời tiếng Việt có dấu",
        })
        proposal = {
            "selected_tools": [],
            "selected_skills": [],
            "task_coverage": [{
                "task_id": "qa",
                "status": "covered",
                "tool_names": [],
                "skill_names": [],
                "reason": "Nhiệm vụ thuần LLM, không cần tool ngoài.",
            }],
            "uncovered_task_ids": [],
        }
        result = await ResourceSelector(FakeLLM(json.dumps(proposal)), Settings(selector_max_repairs=0)).select(
            request, self.catalog,
        )
        self.assertEqual(result.tools, [])
        self.assertEqual(result.selection.task_coverage[0].status, "covered")
        self.assertFalse(result.verification_issues)
