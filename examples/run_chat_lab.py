"""Mở giao diện kiểm thử cục bộ và ghi nhật ký pipeline."""

import argparse
import json
import logging
from dataclasses import replace
from pathlib import Path

import uvicorn

from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever
from app.trace import trace_event
from examples.builder_payload_demo import PROMPT, DemoLLM
from examples.fake_builder import builder_router
from main import app, get_profile_service


class LabDemoLLM(DemoLLM):
    """Kịch bản mẫu xác định theo nội dung và trạng thái hội thoại."""

    QA_GOAL = "Hỏi đáp bằng tiếng Việt có dấu"

    async def generate(self, messages):
        trace_event("llm.mock")
        context = json.loads(messages[1].content)
        previous = context.get("previous_requirements") or {}
        prior_goal = previous.get("goal")
        if "requirements" in context:
            goal = context["requirements"]["goal"]
        else:
            text = context["message"].casefold()
            goal = ("Gửi Zalo OA" if "zalo" in text else "Gửi email" if "gửi email" in text else
                    prior_goal if "hỏi đáp" not in text and context["message"] != PROMPT else None)
        if goal in {"Gửi email", "Gửi Zalo OA"}:
            self.calls.append(list(messages))
            blocked = goal == "Gửi Zalo OA"
            if "selected_resources" in context:
                result = {
                    "name": "Trợ lý gửi thông báo", "description": goal,
                    "skills": [s["name"] for s in context["selected_resources"]["skills"] or []] or None,
                    "instructions": "Chưa hỗ trợ Zalo OA." if blocked else
                                    "Xác nhận người nhận và nội dung thư trước khi dùng send_email.",
                    "tools": [] if blocked else ["send_email"], "conversation_starters": ["Soạn thông báo mới"],
                    "agent_input": {"key": "message", "description": "Người nhận và nội dung."},
                    "agent_output": {"key": "status", "description": "Trạng thái gửi."},
                }
            elif "catalog" in context:
                tools = [] if blocked else ["send_email"]
                skills = ["email-usage"] if not blocked and any(
                    item["name"] == "email-usage" for item in context["catalog"]["skills"]
                ) else []
                result = {"selected_tools": tools, "selected_skills": skills, "task_coverage": [{
                    "task_id": "notify", "status": "uncovered" if blocked else "covered", "tool_names": tools,
                    "skill_names": skills, "reason": "Chưa có tool Zalo OA." if blocked else "Tool gửi thư có trong catalog.",
                }]}
            else:
                result = {"goal": goal, "tasks": [{"id": "notify", "description": goal,
                          "required_capabilities": ["communication.zalo_oa.send" if blocked else "email.send"]}],
                          "expected_output": "Trạng thái gửi"}
            return json.dumps(result, ensure_ascii=False)
        if "requirements" in context:
            is_qa = context["requirements"]["goal"] == self.QA_GOAL
        else:
            message = context["message"]
            is_qa = "hỏi đáp" in message.casefold() or (
                previous.get("goal") == self.QA_GOAL and message != PROMPT
            )
            if not is_qa and previous and not previous["missing_information"] and message != PROMPT:
                self.calls.append(list(messages))
                return json.dumps(previous, ensure_ascii=False)
        if not is_qa:
            return await super().generate(messages)

        self.calls.append(list(messages))
        if "selected_resources" in context:
            response = {
                "name": "Trợ lý hỏi đáp", "description": self.QA_GOAL,
                "instructions": "Trả lời bằng tiếng Việt có dấu. Nếu chưa rõ, hỏi lại. Không tự bịa thông tin.",
                "tools": [], "skills": None, "conversation_starters": ["Bạn có thể giúp tôi những gì?"],
                "agent_input": {"key": "question", "description": "Câu hỏi của người dùng."},
                "agent_output": {"key": "answer", "description": "Câu trả lời bằng tiếng Việt."},
            }
        elif "catalog" in context:
            response = {
                "selected_tools": [], "selected_skills": [],
                "task_coverage": [{"task_id": "qa", "status": "covered", "reason": "Hỏi đáp thuần LLM."}],
            }
        else:
            response = {
                "goal": self.QA_GOAL,
                "tasks": [{"id": "qa", "description": self.QA_GOAL,
                           "requires_external_resources": False, "required_capabilities": ["text.qa"]}],
                "expected_output": "Câu trả lời bằng tiếng Việt có dấu.",
            }
        return json.dumps(response, ensure_ascii=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path, help="Thư mục riêng cho log, agent mẫu và hội thoại kiểm thử.")
    parser.add_argument("--native", action="store_true", help="Bật skill mẫu trong chế độ --mock.")
    parser.add_argument("--mock", action="store_true", help="Dùng LLM giả lập, 0 request thật.")
    args = parser.parse_args()
    if args.native and not args.mock:
        parser.error("Dùng --native cùng --mock. Với LLM thật, đặt PTA_BUILDER_SKILLS_MODE trong môi trường.")
    directory = args.data_dir.resolve() if args.data_dir else Path(__file__).resolve().parents[1] / "artifacts" / "chat-lab"
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / ("mock.log" if args.mock else "live.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")],
    )
    if args.mock:
        settings = Settings(conversation_db_path=directory / "mock.sqlite3",
                            builder_skills_mode="native" if args.native else "none")
    else:
        settings = Settings.from_env()
        if args.data_dir:
            settings = replace(settings, conversation_db_path=directory / "live.sqlite3")
    app.dependency_overrides[get_profile_service] = lambda: ProfileCreationService(
        ResourceRetriever(*create_mock_catalogs(settings.catalog_profile)),
        LabDemoLLM() if args.mock else None, settings,
    )
    mode = "mock" if args.mock else "live"
    db = directory / f"builder-{mode}-{settings.builder_skills_mode}.sqlite3"
    app.include_router(builder_router(settings, db, mock=args.mock))
    logging.info("Chat Lab | mode=%s | catalog=%s | skills=%s | http://127.0.0.1:%s/chat-lab",
                 mode, settings.catalog_profile, settings.builder_skills_mode, args.port)
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
