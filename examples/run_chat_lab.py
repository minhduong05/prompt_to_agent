"""Mở giao diện kiểm thử cục bộ và ghi nhật ký pipeline."""

import argparse
import logging
from pathlib import Path

import uvicorn

from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever
from app.trace import trace_event
from examples.builder_payload_demo import DemoLLM
from main import app, get_profile_service


class LabDemoLLM(DemoLLM):
    async def generate(self, messages):
        trace_event("llm.mock")
        return await super().generate(messages)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--mock", action="store_true", help="Dùng LLM giả lập, 0 request thật.")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parents[1] / "artifacts" / "chat-lab"
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / ("mock.log" if args.mock else "live.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")],
    )
    if args.mock:
        settings = Settings(conversation_db_path=directory / "mock.sqlite3")
        app.dependency_overrides[get_profile_service] = lambda: ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), LabDemoLLM(), settings,
        )
        logging.info("Chat Lab | mode=mock | http://127.0.0.1:%s/chat-lab | log=%s", args.port, log_path)
    else:
        settings = Settings.from_env()
        logging.info(
            "Chat Lab | mode=live | model=%s | timeout=%ss | retries=%s | model_mode=%s | catalog=%s | http://127.0.0.1:%s/chat-lab | log=%s",
            settings.llm_model, settings.llm_timeout_seconds, settings.llm_max_retries,
            settings.builder_model_mode, settings.catalog_profile, args.port, log_path,
        )
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
