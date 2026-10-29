"""Phân tích prompt bằng LLM rồi xác minh JSON bằng ParsedRequirements."""

import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.requests import CreateProfileRequest
from app.schemas.requirements import ParsedRequirements


class RequirementParsingError(LLMError):
    """LLM không trả yêu cầu hợp lệ sau số vòng sửa cho phép."""


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON có key bị lặp.")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError("JSON không được chứa NaN hoặc Infinity.")


def _validate_strings(value) -> None:
    if isinstance(value, str) and not value.strip():
        raise ValueError("Không được dùng chuỗi rỗng hoặc chỉ chứa khoảng trắng.")
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_strings(key)
            _validate_strings(item)
    elif isinstance(value, list):
        for item in value:
            _validate_strings(item)


class RequirementParser:
    def __init__(self, client: LLMClient | None = None, settings: Settings | None = None):
        self.settings = settings or Settings.from_env()
        self.client = client if client is not None else create_llm_client(self.settings)
        prompts_dir = Path(__file__).resolve().parents[1] / "prompts"
        shared_prompt = (prompts_dir / "system.md").read_text(encoding="utf-8")
        template = (prompts_dir / "requirements.md").read_text(encoding="utf-8")
        if template.count("{{schema}}") != 1:
            raise ValueError("Prompt phân tích phải có đúng một vị trí chèn {{schema}}.")
        stage_prompt = template.replace(
            "{{schema}}",
            json.dumps(ParsedRequirements.model_json_schema(), ensure_ascii=False, indent=2),
        )
        self.system_prompt = shared_prompt + "\n\n" + stage_prompt

    async def parse(self, prompt: str) -> ParsedRequirements:
        """Kết quả chỉ là yêu cầu đã phân tích, chưa phải profile agent."""
        request = CreateProfileRequest(prompt=prompt)
        messages = [
            ChatMessage("system", self.system_prompt),
            ChatMessage("user", json.dumps({"prompt": request.prompt}, ensure_ascii=False)),
        ]
        try:
            async with asyncio.timeout(self.settings.parser_timeout_seconds):
                for attempt in range(self.settings.parser_max_repairs + 1):
                    content = await self.client.generate(messages)
                    if not isinstance(content, str):
                        raise LLMResponseError("LLM client phải trả nội dung văn bản.")
                    try:
                        return self._parse_content(content)
                    except (ValueError, RecursionError) as exc:
                        if attempt == self.settings.parser_max_repairs:
                            raise RequirementParsingError(
                                "LLM chưa trả ParsedRequirements hợp lệ sau các lượt sửa."
                            ) from None
                        if isinstance(exc, ValidationError):
                            errors = [
                                {"path": list(item["loc"]), "message": item["msg"]}
                                for item in exc.errors(include_input=False, include_url=False)
                            ]
                        else:
                            errors = [{"message": "JSON sai cú pháp, có key lặp hoặc chứa chuỗi/giá trị không hợp lệ."}]
                        messages.extend([
                            ChatMessage("assistant", content[:80_000]),
                            ChatMessage("user", "Sửa kết quả theo schema hệ thống và giữ nguyên yêu cầu gốc. "
                                        "Chỉ trả JSON hợp lệ. Lỗi: " + json.dumps(errors, ensure_ascii=False)),
                        ])
        except TimeoutError:
            raise RequirementParsingError("Đã hết thời gian phân tích yêu cầu.") from None
        raise AssertionError("Unreachable parser state")

    @staticmethod
    def _parse_content(content: str) -> ParsedRequirements:
        if not isinstance(content, str) or len(content) > 80_000:
            raise ValueError("Kết quả LLM không hợp lệ hoặc quá dài.")
        text = content.strip()
        # Chấp nhận một khối JSON được bọc code fence, không trích JSON từ văn bản tùy ý.
        lines = text.splitlines()
        if len(lines) >= 3 and lines[0].lower() in {"```", "```json"} and lines[-1] == "```":
            text = "\n".join(lines[1:-1])
        data = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        _validate_strings(data)
        return ParsedRequirements.model_validate(data, strict=True, extra="forbid")
