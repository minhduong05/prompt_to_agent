"""Test catalog và LLM selection hoàn toàn offline."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.clients.catalog import CatalogError
from app.clients.llm import LLMConnectionError, LLMResponseError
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
        self.assertIsNotNone(await skills.get_skill("monthly_revenue_analysis"))
        tool_dict = catalog.tools[0].model_dump()
        self.assertEqual(set(tool_dict), {"name", "description", "version", "capabilities", "availability"})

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

    def test_extra_legacy_resource_fields_are_forbidden_in_mock_catalogs(self):
        for field_name, value in (("dependencies", []), ("input_schema", {}), ("required_permissions", []), ("source", "tool_market")):
            with self.assertRaises(ValueError):
                ToolResource.model_validate({"name": "bad_tool", field_name: value}, strict=True, extra="forbid")
            with self.assertRaises(ValueError):
                SkillResource.model_validate({"name": "bad_skill", field_name: value}, strict=True, extra="forbid")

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
    async def test_repair_schema_and_recursion_then_derive_selection(self):
        client = FakeLLM("{}", "[" * 5000 + "]" * 5000, json.dumps(selection()))
        result = await ResourceSelector(client, Settings()).select(requirements(), self.catalog)
        self.assertEqual(result.selection.selected_tools, selection()["selected_tools"])
        self.assertEqual(len(client.calls), 3)
        self.assertIn("selected_tools", client.calls[1][-1].content)
        self.assertIn("quá sâu", client.calls[2][-1].content)

    async def test_repair_history_limit_and_non_text_client(self):
        for value, error in [(None, LLMResponseError), ("x" * 80001, CatalogTooLargeError)]:
            client = FakeLLM(value)
            selector = ResourceSelector(client, Settings(selector_max_input_chars=75000))
            with self.assertRaises(error):
                await selector.select(requirements(), self.catalog)
            self.assertEqual(len(client.calls), 1)

    async def test_unavailable_or_missing_skill_is_rejected(self):
        for availability in ("unavailable", "missing"):
            snapshot = self.catalog.model_copy(deep=True)
            skill = next(s for s in snapshot.skills if s.name == "monthly_revenue_analysis")
            if availability == "missing":
                snapshot.skills.remove(skill)
            else:
                skill.availability = availability
            client = FakeLLM(json.dumps(selection()))
            with self.assertRaises(ResourceSelectionError):
                await ResourceSelector(client, Settings(selector_max_repairs=0)).select(requirements(), snapshot)

    async def test_local_task_must_not_attach_resources_or_claim_uncovered(self):
        req = requirements()
        req.tasks[0].requires_external_resources = False
        req.tasks[0].required_capabilities = ["text.qa"]
        attached, missing = selection(), selection()
        missing["selected_tools"].remove("read_crm_revenue")
        missing["task_coverage"][0].update(status="uncovered", tool_names=[])
        contradictory = selection()
        contradictory["task_coverage"][0]["status"] = "uncovered"
        for parsed, candidate in ((req, attached), (req, missing), (requirements(), contradictory)):
            client = FakeLLM(json.dumps(candidate))
            with self.assertRaises(ResourceSelectionError):
                await ResourceSelector(client, Settings(selector_max_repairs=0)).select(parsed, self.catalog)

    async def asyncSetUp(self):
        self.catalog = await ResourceRetriever(MockToolCatalog(), MockSkillhub()).retrieve()

    async def run_selection(self, result=None, catalog=None, settings=None, reqs=None):
        client = FakeLLM(json.dumps(result if result is not None else selection()))
        selector = ResourceSelector(client, settings or Settings(selector_max_repairs=0))
        return await selector.select(reqs or requirements(), catalog if catalog is not None else self.catalog)

    async def test_llm_receives_entire_catalog_without_keyword_filter(self):
        client = FakeLLM(json.dumps(selection()))
        result = await ResourceSelector(client).select(requirements(), self.catalog)
        payload = json.loads(client.calls[0][1].content)
        self.assertEqual(
            payload["catalog"], self.catalog.model_dump(mode="json", exclude_none=True)
        )
        self.assertIn("send_email", [tool["name"] for tool in payload["catalog"]["tools"]])
        self.assertEqual(client.calls[0][0].role, "system")
        self.assertNotIn("{{schema}}", client.calls[0][0].content)
        self.assertEqual(result.tools[0].name, "read_crm_revenue")
        self.assertEqual(len(result.selection.task_coverage), 3)
        self.assertTrue(all(row.status == "covered" for row in result.selection.task_coverage))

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

    async def test_capability_matches_allows_synonym_on_selected_tool_and_blocks_fake_mapping(self):
        # Prompt khó: parser sinh nhãn "document.approval.submit", tool trinh_ky công bố "approval.submit".
        mygenie_tools, _ = create_mock_catalogs("mygenie")
        catalog = CatalogSnapshot(tools=await mygenie_tools.list_tools(), skills=[])
        req = ParsedRequirements.model_validate({
            "goal": "Trình ký hồ sơ nội bộ",
            "tasks": [{"id": "sign", "description": "Trình ký văn bản", "required_capabilities": ["document.approval.submit"]}],
            "expected_output": "Hồ sơ được trình ký",
        })
        valid = {
            "selected_tools": ["trinh_ky"], "selected_skills": [],
            "task_coverage": [{
                "task_id": "sign", "status": "covered", "tool_names": ["trinh_ky"], "skill_names": [],
                "capability_matches": {"document.approval.submit": "approval.submit"},
                "reason": "MCP server trinh_ky hỗ trợ quy trình trình ký hồ sơ nội bộ (approval.submit).",
            }],
        }
        result = await self.run_selection(valid, catalog=catalog, reqs=req)
        self.assertEqual(result.selection.task_coverage[0].status, "covered")
        self.assertEqual(result.tools[0].name, "trinh_ky")

        # Ánh xạ sang một capability KHÔNG có trên tool đã chọn phải bị từ chối.
        bad_mapping = {
            "selected_tools": ["trinh_ky"], "selected_skills": [],
            "task_coverage": [{
                "task_id": "sign", "status": "covered", "tool_names": ["trinh_ky"], "skill_names": [],
                "capability_matches": {"document.approval.submit": "zalo_oa.send"},
                "reason": "Bịa capability.",
            }],
        }
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(bad_mapping, catalog=catalog, reqs=req)

    async def test_wrong_channel_is_rejected_even_if_destination_exists_then_repaired(self):
        req = requirements()
        req.tasks[0].required_capabilities = ["communication.zalo_oa.send"]
        bad = selection()
        bad["selected_tools"][0] = "send_email"
        bad["task_coverage"][0].update(
            tool_names=["send_email"], capability_matches={"communication.zalo_oa.send": "email.send"},
        )
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(bad, reqs=req)
        fixed = selection()
        fixed["selected_tools"].remove("read_crm_revenue")
        fixed["task_coverage"][0].update(status="uncovered", tool_names=[])
        client = FakeLLM(json.dumps(bad), json.dumps(fixed))
        result = await ResourceSelector(client, Settings()).select(req, self.catalog)
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(result.selection.uncovered_task_ids, ["read"])
        self.assertEqual(result.selection.selected_tools, ["export_excel"])

    async def test_external_operations_cannot_be_marked_as_local_text_processing(self):
        for caps in (["communication.zalo_oa.send"], ["email.send"], ["text.qa", "crm.revenue.read"],
                     ["report.export.xlsx"], ["custom.operation"]):
            with self.subTest(caps=caps):
                req = requirements()
                req.tasks[0].required_capabilities = caps
                req.tasks[0].requires_external_resources = False
                bad = selection()
                bad["selected_tools"].remove("read_crm_revenue")
                bad["task_coverage"][0]["tool_names"] = []
                result = await self.run_selection(bad, reqs=req)
                self.assertEqual(result.selection.task_coverage[0].status, "unknown")

    async def test_extra_tool_or_skill_attached_to_a_valid_row_is_rejected(self):
        for field, name in (("tool", "send_email"), ("skill", "customer_segmentation")):
            with self.subTest(field=field):
                bad = selection()
                bad[f"selected_{field}s"].append(name)
                bad["task_coverage"][0][f"{field}_names"].append(name)
                with self.assertRaises(ResourceSelectionError):
                    await self.run_selection(bad)

    async def test_optional_unknown_cannot_grant_unverified_tools(self):
        req = requirements()
        req.tasks[0].required = False
        self.catalog.tools[0].availability = "unknown"
        result = await self.run_selection(reqs=req)
        self.assertEqual(result.selection.task_coverage[0].status, "unknown")
        self.assertEqual(result.selection.task_coverage[0].tool_names, [])
        self.assertEqual(result.selection.selected_tools, ["export_excel"])
        self.assertEqual([tool.name for tool in result.tools], ["export_excel"])

    async def test_optional_unknown_does_not_remove_a_tool_verified_for_another_task(self):
        req = requirements()
        req.tasks.append(req.tasks[0].model_copy(update={"id": "maybe", "required": False}))
        data = selection()
        data["task_coverage"].append({
            "task_id": "maybe", "status": "unknown", "tool_names": ["read_crm_revenue"], "reason": "Chưa rõ",
        })
        result = await self.run_selection(data, reqs=req)
        self.assertEqual(result.selection.selected_tools, ["read_crm_revenue", "export_excel"])
        self.assertEqual(result.selection.task_coverage[-1].tool_names, [])

    async def test_skill_describing_email_cannot_replace_the_send_tool(self):
        req = requirements()
        req.tasks = [req.tasks[0].model_copy(update={"required_capabilities": ["email.send"]})]
        snapshot = await ResourceRetriever(*create_mock_catalogs("mygenie")).retrieve()
        proposal = {
            "selected_tools": [], "selected_skills": ["email-usage"],
            "task_coverage": [{"task_id": "read", "status": "covered", "skill_names": ["email-usage"],
                               "reason": "Hướng dẫn gửi thư."}],
        }
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(proposal, snapshot, reqs=req)
        proposal["selected_tools"] = ["email"]
        proposal["task_coverage"][0]["tool_names"] = ["email"]
        result = await self.run_selection(proposal, snapshot, reqs=req)
        self.assertEqual(result.selection.task_coverage[0].status, "covered")

    async def test_excess_tool_can_be_removed_during_repair(self):
        bad = selection()
        bad["selected_tools"].append("send_email")
        bad["task_coverage"][0]["tool_names"].append("send_email")
        client = FakeLLM(json.dumps(bad), json.dumps(selection()))
        result = await ResourceSelector(client, Settings()).select(requirements(), self.catalog)
        self.assertEqual(len(client.calls), 2)
        self.assertIn("send_email", client.calls[-1][-1].content)
        self.assertEqual(result.selection.selected_tools, ["read_crm_revenue", "export_excel"])

    async def test_limits_reject_excess_selected_tools_or_skills(self):
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(settings=Settings(max_tools=1, selector_max_repairs=0))
        with self.assertRaises(ResourceSelectionError):
            await self.run_selection(settings=Settings(max_skills=0, selector_max_repairs=0))

    async def test_all_relevant_overlapping_resources_can_exceed_ten_per_type(self):
        metadata = {"capabilities": ["data.analyze"], "availability": "available"}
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
        }
        client = FakeLLM(json.dumps(proposal))
        result = await ResourceSelector(client, Settings()).select(request, catalog)
        self.assertEqual(result.selection.selected_tools, names)
        self.assertEqual(result.selection.selected_skills, names)
        self.assertEqual(len(result.tools), 15)
        self.assertEqual(len(result.skills), 15)
        self.assertEqual(result.selection.task_coverage[0].status, "covered")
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
        self.assertEqual(result.selection.task_coverage[1].status, "covered")

    async def test_unknown_availability_requires_verification(self):
        catalog = self.catalog.model_copy(deep=True)
        catalog.tools[0].availability = "unknown"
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
        result = await self.run_selection(proposal, catalog)
        self.assertEqual(result.selection.uncovered_task_ids, ["export"])

    async def test_uncovered_with_unknown_catalog_is_not_confirmed_missing(self):
        catalog = CatalogSnapshot(tools=[ToolResource(name="mysterious_tool")])
        proposal = {"selected_tools": [], "selected_skills": [],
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
        }
        result = await ResourceSelector(FakeLLM(json.dumps(proposal)), Settings(selector_max_repairs=0)).select(
            request, self.catalog,
        )
        self.assertEqual(result.tools, [])
        self.assertEqual(result.selection.task_coverage[0].status, "covered")
