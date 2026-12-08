"""Phân tích prompt bằng LLM rồi xác minh JSON bằng ParsedRequirements."""

import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.services.structured_output import load_json_object
from app.trace import trace_event


CAPABILITY_ALIASES = {
    "file.excel.export": "report.export.xlsx",
    "file.export.excel": "report.export.xlsx",
    "excel.export": "report.export.xlsx",
    "communication.email.send": "email.send",
    "notification.email.send": "email.send",
    "email.report.send": "email.send",
    "mail.send": "email.send",
    "task.follow_up.create": "task.create",
    "task.tracking.create": "task.create",
    "task.assign": "task.create",
    "workflow.task.create": "task.create",
    "task.track": "task.list",
    "task.tracking": "task.list",
    "task.monitor": "task.list",
}


class RequirementParsingError(LLMError):
    """LLM không trả yêu cầu hợp lệ sau số vòng sửa cho phép."""


class RequirementsTooLong(ValueError):
    pass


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

    async def parse_turn(
        self, message: str, prior_requirements: ParsedRequirements | None = None, prior_reply: str | None = None,
        *, history: tuple[ChatMessage, ...] = (),
    ) -> ParsedRequirements:
        return await self._parse({
            "message": message,
            "history": [asdict(item) for item in history],
            "previous_requirements": prior_requirements.model_dump(mode="json") if prior_requirements else None,
            "previous_assistant_message": prior_reply,
        })

    async def _parse(self, payload: dict) -> ParsedRequirements:
        messages = [
            ChatMessage("system", self.system_prompt),
            ChatMessage("user", json.dumps(payload, ensure_ascii=False)),
        ]
        try:
            async with asyncio.timeout(self.settings.parser_timeout_seconds):
                for attempt in range(self.settings.parser_max_repairs + 1):
                    content = await self.client.generate(messages)
                    if not isinstance(content, str):
                        raise LLMResponseError("LLM client phải trả nội dung văn bản.")
                    try:
                        requirements = self._parse_content(content)
                        if len(requirements.model_dump_json()) > 16000:
                            raise RequirementsTooLong("Rút gọn yêu cầu đã phân tích xuống tối đa 16000 ký tự JSON.")
                        return requirements
                    except (ValueError, RecursionError) as exc:
                        trace_event("llm.output_rejected", attempt=attempt + 1, error=type(exc).__name__)
                        if attempt == self.settings.parser_max_repairs:
                            raise RequirementParsingError(
                                "LLM chưa trả ParsedRequirements hợp lệ sau các lượt sửa."
                            ) from None
                        if isinstance(exc, ValidationError):
                            errors = [
                                {"path": list(item["loc"]), "message": item["msg"]}
                                for item in exc.errors(include_input=False, include_url=False)
                            ]
                        elif isinstance(exc, RequirementsTooLong):
                            errors = [{"message": str(exc)}]
                        else:
                            errors = [{"message": "JSON sai cú pháp, có key lặp hoặc chứa chuỗi/giá trị không hợp lệ."}]
                        messages.extend([
                            ChatMessage("assistant", content[:80_000]),
                            ChatMessage("user", "Sửa kết quả theo schema hệ thống và giữ đúng yêu cầu hiện tại. "
                                        "Chỉ trả JSON hợp lệ. Lỗi: " + json.dumps(errors, ensure_ascii=False)),
                        ])
        except TimeoutError:
            raise RequirementParsingError("Đã hết thời gian phân tích yêu cầu.") from None
        raise AssertionError("Unreachable parser state")

    @staticmethod
    def _parse_content(content: str) -> ParsedRequirements:
        data = load_json_object(content)
        requirements = ParsedRequirements.model_validate(data, strict=True, extra="forbid")
        changed = 0
        for task in requirements.tasks:
            canonical = [CAPABILITY_ALIASES.get(value, value) for value in task.required_capabilities]
            if canonical != task.required_capabilities:
                task.required_capabilities = list(dict.fromkeys(canonical))
                changed += 1
        if changed:
            trace_event("requirements.capability_normalized", tasks=changed)
        return requirements
