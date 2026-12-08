"""Ghép các bước hiện có bằng fake LLM; không gọi API/MCP thật."""

import json
import unittest

from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.services.requirement_parser import RequirementParser
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector


class PipelineComponentsTests(unittest.IsolatedAsyncioTestCase):
    async def test_input_to_requirements_to_full_catalog_to_selection(self):
        class FakeLLM:
            def __init__(self):
                self.calls = []

            async def generate(self, messages):
                self.calls.append(list(messages))
                if len(self.calls) == 1:
                    return json.dumps({
                        "goal": "Đọc doanh thu CRM",
                        "tasks": [{"id": "read", "description": "Đọc doanh thu", "required_capabilities": ["crm.revenue.read"]}],
                        "expected_output": "Dữ liệu doanh thu",
                        "missing_information": [{"task_id": "read", "field": "crm_system", "reason": "Chưa biết CRM", "question": "Bạn dùng CRM nào?"}],
                    })
                return json.dumps({
                    "selected_tools": ["read_crm_revenue"], "selected_skills": [],
                    "task_coverage": [{"task_id": "read", "status": "covered", "tool_names": ["read_crm_revenue"], "reason": "Tool mẫu công bố năng lực đọc doanh thu."}],
                    "uncovered_task_ids": [],
                })

        request = ConversationTurnRequest(conversation_id="chat", message="  Tạo agent đọc doanh thu CRM  ")
        settings, client = Settings(), FakeLLM()
        requirements = await RequirementParser(client, settings).parse_turn(request.message)
        catalog = await ResourceRetriever(MockToolCatalog(), MockSkillhub()).retrieve()
        result = await ResourceSelector(client, settings).select(requirements, catalog)
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(json.loads(client.calls[0][1].content)["message"], request.message)
        selector_input = json.loads(client.calls[1][1].content)
        self.assertEqual(selector_input["requirements"], requirements.model_dump(mode="json"))
        self.assertEqual(selector_input["catalog"], catalog.model_dump(mode="json"))
        self.assertEqual(result.tools[0].name, "read_crm_revenue")
        # Coverage của tài nguyên không xóa câu hỏi cấu hình; chưa đủ để can_build.
        self.assertEqual(requirements.missing_information[0].field, "crm_system")
        self.assertNotIn("can_build", result.model_dump())
