import argparse
import asyncio
import json

from app.clients.llm import LLMError, create_llm_client
from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.services.requirement_parser import RequirementParser
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector
from app.services.profile_creation import ProfileCreationService


PROMPT = (
    "Tạo agent đọc doanh thu CRM, "
    "tổng hợp theo tháng và xuất Excel."
)


async def main(include_selection: bool, include_profile: bool = False, prompt: str = PROMPT) -> None:
    # Tự đọc .env thông qua code bạn đã thêm.
    settings = Settings.from_env()

    if not settings.llm_api_key:
        raise ValueError("Chưa có PTA_LLM_API_KEY trong cấu hình.")

    client = create_llm_client(settings)
    print(f"Model đang sử dụng: {settings.llm_model}")

    if include_profile:
        service = ProfileCreationService(
            ResourceRetriever(MockToolCatalog(), MockSkillhub()), client, settings,
        )
        response = await service.create(prompt)
        print("\nKẾT QUẢ PROFILE VÀ CREATION_FEEDBACK (CATALOG MẪU):")
        print(response.model_dump_json(indent=2))
        return

    # Bước 1: gọi model thật để phân tích yêu cầu.
    parser = RequirementParser(client=client, settings=settings)
    requirements = await parser.parse(prompt)

    print("\nKẾT QUẢ PHÂN TÍCH:")
    print(json.dumps(
        requirements.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
    ))

    if include_selection:
        # Bước 2: đọc hai catalog mẫu.
        retriever = ResourceRetriever(
            tool_catalog=MockToolCatalog(),
            skillhub=MockSkillhub(),
        )
        catalog = await retriever.retrieve()

        print(
            f"\nCatalog: {len(catalog.tools)} tool, "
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
