import argparse
import asyncio
import json
from uuid import uuid4

from app.clients.llm import LLMError, create_llm_client
from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.services.profile_creation import ProfileCreationService
from app.services.requirement_parser import RequirementParser
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector


PROMPT = (
    "Tạo agent đọc doanh thu CRM, "
    "tổng hợp theo tháng và xuất Excel."
)


async def main(include_selection: bool, include_profile: bool = False, prompt: str = PROMPT) -> None:
    # Tự đọc .env thông qua Settings.from_env().
    settings = Settings.from_env()
    client = create_llm_client(settings)
    tools_client, skills_client = create_mock_catalogs(settings.catalog_profile)
    retriever = ResourceRetriever(tool_catalog=tools_client, skillhub=skills_client)
    request = ConversationTurnRequest(conversation_id=uuid4().hex, message=prompt)

    print(
        f"LLM pipeline: {settings.llm_model} | "
        f"builder_model_mode={settings.builder_model_mode} | "
        f"catalog_profile={settings.catalog_profile} | "
        f"skills_mode={settings.builder_skills_mode}"
    )

    if include_profile:
        service = ProfileCreationService(retriever, client, settings)
        response = await service.create_from_turn(request)
        print("\nKẾT QUẢ PROFILE VÀ CREATION_FEEDBACK (CATALOG MẪU):")
        print(response.model_dump_json(indent=2))
        if response.builder_payload is not None:
            print("\nBUILDER PAYLOAD SẴN SÀNG GỬI POST /api/agents:")
            print(response.builder_payload.model_dump_json(indent=2))
        return

    # Bước 1: gọi model thật để phân tích yêu cầu.
    parser = RequirementParser(client=client, settings=settings)
    requirements = await parser.parse_turn(request.message)

    print("\nKẾT QUẢ PHÂN TÍCH:")
    print(json.dumps(
        requirements.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
    ))

    if include_selection:
        # Bước 2: đọc catalog mẫu theo cấu hình PTA_CATALOG_PROFILE và PTA_BUILDER_SKILLS_MODE.
        catalog = await retriever.retrieve(include_skills=settings.builder_skills_mode == "native")

        print(
            f"\nCatalog ({settings.catalog_profile}): {len(catalog.tools)} tool, "
            f"{len(catalog.skills)} skill."
        )

        # Gọi model thật để lựa chọn tài nguyên.
        selector = ResourceSelector(client=client, settings=settings)
        result = await selector.select(requirements, catalog)

        print("\nKẾT QUẢ LỰA CHỌN:")
        print(json.dumps(
            result.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        ))


if __name__ == "__main__":
    arguments = argparse.ArgumentParser()
    arguments.add_argument(
        "--select",
        action="store_true",
        help="Chạy thêm bước chọn tool/skill.",
    )
    arguments.add_argument(
        "--profile", action="store_true",
        help="Chạy toàn bộ pipeline và trả profile cùng creation_feedback; vẫn dùng catalog mẫu.",
    )
    arguments.add_argument("--prompt", default=PROMPT, help="Yêu cầu tạo agent cần phân tích.")
    args = arguments.parse_args()

    try:
        asyncio.run(main(args.select, args.profile, args.prompt))
    except LLMError as exc:
        print(f"Lỗi gọi hoặc xử lý kết quả LLM: {exc}")
        raise SystemExit(1)
    except ValueError as exc:
        print(f"Lỗi cấu hình hoặc dữ liệu: {exc}")
        raise SystemExit(1)
