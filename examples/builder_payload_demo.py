"""Demo toàn bộ luồng với LLM giả lập; không nạp .env, không gọi API.

Chạy: python -m examples.builder_payload_demo
"""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever

PROMPT = "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND."


class DemoLLM:
    """Fixture có thể lặp lại để kiểm tra nối luồng và JSON, không đo chất lượng LLM."""

    def __init__(self):
        self.calls = []

    async def generate(self, messages):
        self.calls.append(list(messages))
        context = json.loads(messages[1].content)
        if "selected_resources" in context:
            candidates = context["model_catalog"]["candidates"]
            provider = next(iter(candidates))
            model = candidates[provider][0]
            response = {
                "name": "Trợ lý xuất doanh thu CRM",
                "description": "Đọc doanh thu CRM theo kỳ và xuất dữ liệu thành file Excel.",
                "category": "Reporting & Presentation",
                "instructions": (
                    "Bạn hỗ trợ xuất dữ liệu doanh thu. Hỏi khoảng thời gian trước khi xử lý. "
                    "Gọi read_crm_revenue với kỳ đã nhận, sau đó gọi export_excel với các dòng dữ liệu. "
                    "Đơn vị tiền là {currency}. Không sửa dữ liệu CRM hoặc tự bịa số liệu. "
                    "Nếu đọc thất bại thì thông báo lỗi và không tuyên bố đã xuất file."
                ),
                "provider": provider, "model": model, "model_parameters": {},
                "model_selection_reason": "Lựa chọn theo model_catalog trong demo giả lập; chưa đánh giá model thực tế.",
                "tools": context["selected_resources"]["tools"], "skills": None,
                "conversation_starters": ["Tôi muốn xuất doanh thu CRM ra Excel."],
                "agent_input": {"key": "report_request", "description": "Khoảng thời gian cần lấy doanh thu."},
                "agent_output": {"key": "excel_file", "description": "File Excel và đường dẫn tải file nếu xuất thành công."},
                "variables": {"currency": {"description": "Đơn vị tiền báo cáo", "value": "VND"}},
            }
        elif "catalog" in context:
            response = {
                "selected_tools": ["read_crm_revenue", "export_excel"], "selected_skills": [],
                "task_coverage": [
                    {"task_id": "read", "status": "covered", "tool_names": ["read_crm_revenue"],
                     "reason": "Tool mẫu công bố crm.revenue.read."},
                    {"task_id": "export", "status": "covered", "tool_names": ["export_excel"],
                     "reason": "Tool mẫu công bố report.export.xlsx."},
                ],
                "uncovered_task_ids": [],
            }
        else:
            crm = context["message"] if context.get("previous_assistant_message") else None
            response = {
                "goal": "Đọc doanh thu CRM và xuất dữ liệu ra Excel",
                "tasks": [
                    {"id": "read", "description": "Đọc doanh thu CRM", "required_capabilities": ["crm.revenue.read"]},
                    {"id": "export", "description": "Xuất Excel", "required_capabilities": ["report.export.xlsx"]},
                ],
                "runtime_inputs": [{"key": "report_period", "description": "Khoảng thời gian lấy doanh thu", "required": True}],
                "expected_output": "File Excel chứa doanh thu CRM theo kỳ yêu cầu",
                "constraints": ["Không sửa dữ liệu CRM", "Đơn vị tiền VND"]
                + ([f"Hệ thống CRM đã xác nhận: {crm}"] if crm else []),
                "missing_information": [] if crm else [{
                    "task_id": "read", "field": "crm_system", "reason": "Chưa rõ hệ thống CRM cần đọc",
                    "question": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?",
                }],
            }
        return json.dumps(response, ensure_ascii=False)


async def run_demo(output_dir: Path) -> dict:
    client = DemoLLM()
    first_turn = ConversationTurnRequest(conversation_id="demo", message=PROMPT)
    follow_up = ConversationTurnRequest(conversation_id="demo", message="CRM nội bộ VietinBank")
    with TemporaryDirectory() as directory:
        settings = Settings(conversation_db_path=Path(directory) / "demo.sqlite3")
        service = ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), client, settings,
        )
        first = await service.create_from_turn(first_turn)
        final = await service.create_from_turn(follow_up)
    if first.builder_payload is not None or final.builder_payload is None:
        raise AssertionError("Demo phải chặn lượt đầu và chỉ xuất payload sau khi bổ sung CRM.")
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts = {
        "01_needs_clarification.json": first,
        "02_clarification_request.json": follow_up,
        "03_ready_response.json": final,
        "builder_agent.json": final.builder_payload,
    }
    for name, data in artifacts.items():
        (output_dir / name).write_text(data.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return {
        "offline_demo": True, "real_api_requests": 0,
        "fake_llm_calls": len(client.calls),
        "first_status": first.status, "final_status": final.status,
        "profile_skills": final.profile.skills,
        "builder_payload_path": str((output_dir / "builder_agent.json").resolve()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/builder_demo"))
    arguments = parser.parse_args()
    print(json.dumps(asyncio.run(run_demo(arguments.output_dir)), ensure_ascii=False, indent=2))
