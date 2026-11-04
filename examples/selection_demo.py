"""Chạy: python -m examples.selection_demo. Toàn bộ dữ liệu/LLM đều giả lập."""

import asyncio
import json

from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.schemas.requirements import ParsedRequirements, TaskRequirement
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector


class DemoLLM:
    """Phản hồi cố định để thử luồng; không đánh giá chất lượng LLM thực tế."""

    async def generate(self, messages):
        return json.dumps({
            "selected_tools": ["read_crm_revenue", "export_excel"],
            "selected_skills": ["monthly_revenue_analysis"],
            "task_coverage": [
                {"task_id": "read", "status": "covered", "tool_names": ["read_crm_revenue"], "skill_names": [], "reason": "Tool mẫu đọc CRM."},
                {"task_id": "aggregate", "status": "covered", "tool_names": [], "skill_names": ["monthly_revenue_analysis"], "reason": "Skill mẫu tổng hợp doanh thu; phụ thuộc tool đọc CRM."},
                {"task_id": "export", "status": "covered", "tool_names": ["export_excel"], "skill_names": [], "reason": "Tool mẫu xuất Excel."},
            ],
            "uncovered_task_ids": [],
        }, ensure_ascii=False)


async def main():
    requirements = ParsedRequirements(
        goal="Tạo agent đọc doanh thu CRM demo, tổng hợp theo tháng và xuất Excel",
        tasks=[
            TaskRequirement(id="read", description="Đọc CRM", required_capabilities=["crm.revenue.read"]),
            TaskRequirement(id="aggregate", description="Tổng hợp", required_capabilities=["revenue.monthly.aggregate"]),
            TaskRequirement(id="export", description="Xuất Excel", required_capabilities=["report.export.xlsx"]),
        ],
        expected_output="Báo cáo Excel",
    )
    catalog = await ResourceRetriever(MockToolCatalog(), MockSkillhub()).retrieve()
    result = await ResourceSelector(client=DemoLLM(), settings=Settings()).select(requirements, catalog)
    # ensure_ascii=True giúp terminal Windows hiển thị JSON mà không lỗi encoding.
    print(json.dumps({"demo": True, "result": result.model_dump(mode="json")}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
