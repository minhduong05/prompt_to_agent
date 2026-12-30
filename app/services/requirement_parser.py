"""Phân tích prompt bằng LLM rồi xác minh JSON bằng ParsedRequirements."""

import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.services.capabilities import LOCAL_CAPABILITIES, can_run_locally, canonical_capability
from app.services.structured_output import load_json_object
from app.services.intent_checks import check_document_tasks, normalize_task_intents
from app.trace import trace_event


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
        template = template.replace("{{local_capabilities}}", ", ".join(sorted(LOCAL_CAPABILITIES)))
        stage_prompt = template.replace(
            "{{schema}}",
            json.dumps(ParsedRequirements.model_json_schema(), ensure_ascii=False, indent=2),
        )
        self.system_prompt = shared_prompt + "\n\n" + stage_prompt

    async def parse_turn(
        self, message: str, prior_requirements: ParsedRequirements | None = None, prior_reply: str | None = None,
        *, history: tuple[ChatMessage, ...] = (), history_truncated: bool = False,
    ) -> ParsedRequirements:
        payload = {
            "message": message,
            "history": [asdict(item) for item in history],
            "previous_requirements": prior_requirements.model_dump(mode="json") if prior_requirements else None,
            "previous_assistant_message": prior_reply,
        }
        if history_truncated:
            payload["history_truncated"] = True
        return await self._parse(payload)

    def _messages(self, payload: dict, repair: list[ChatMessage]) -> list[ChatMessage]:
        """Giữ nguyên tin mới và bản yêu cầu. Chỉ lược các lượt cũ nguyên vẹn."""
        history = payload["history"]
        budget = self.settings.parser_max_input_chars - len(self.system_prompt)

        def encode(start: int) -> str:
            data = {**payload, "history": history[start:]}
            if start:
                data["history_truncated"] = True
            return json.dumps(data, ensure_ascii=False)

        # Chỉ giữ lỗi gần nhất. Nếu model trả dữ liệu quá dài, yêu cầu sinh lại từ đầu.
        minimum = len(encode(len(history)))
        if repair and minimum + sum(len(m.content) for m in repair) > budget:
            repair = [
                ChatMessage("assistant", "Kết quả trước vượt ngân sách sửa."),
                ChatMessage("user", "Hãy phân tích lại yêu cầu gốc và chỉ trả JSON hợp lệ theo schema."),
            ]
        repair_chars = sum(len(m.content) for m in repair)
        budget -= repair_chars
        content = encode(0)
        truncated = len(content) > budget
        if truncated:
            if minimum > budget:
                raise RequirementParsingError("Đầu vào bắt buộc vượt giới hạn parser.")
            # Tìm hậu tố dài nhất bắt đầu ở tin user. Đo sau khi escape JSON.
            starts = [i for i, item in enumerate(history) if i and item["role"] == "user"]
            starts.append(len(history))
            lo, hi = 0, len(starts) - 1
            while lo < hi:
                mid = (lo + hi) // 2
                if len(encode(starts[mid])) <= budget:
                    hi = mid
                else:
                    lo = mid + 1
            content = encode(starts[lo])
        if payload.get("history_truncated") or truncated:
            trace_event("history.truncated", input_chars=len(content) + len(self.system_prompt) + repair_chars)
        return [ChatMessage("system", self.system_prompt), ChatMessage("user", content), *repair]

    async def _parse(self, payload: dict) -> ParsedRequirements:
        repair: list[ChatMessage] = []
        try:
            async with asyncio.timeout(self.settings.parser_timeout_seconds):
                for attempt in range(self.settings.parser_max_repairs + 1):
                    messages = self._messages(payload, repair)
                    content = await self.client.generate(messages)
                    if not isinstance(content, str):
                        raise LLMResponseError("LLM client phải trả nội dung văn bản.")
                    try:
                        requirements = self._parse_content(content, payload["message"])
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
                        repair = [
                            ChatMessage("assistant", content[:80_000]),
                            ChatMessage("user", "Sửa kết quả theo schema hệ thống và giữ đúng yêu cầu hiện tại. "
                                        "Chỉ trả JSON hợp lệ. Lỗi: " + json.dumps(errors, ensure_ascii=False)),
                        ]
        except TimeoutError:
            raise RequirementParsingError("Đã hết thời gian phân tích yêu cầu.") from None
        raise AssertionError("Unreachable parser state")

    @staticmethod
    def _parse_content(content: str, message: str = "") -> ParsedRequirements:
        data = load_json_object(content)
        requirements = ParsedRequirements.model_validate(data, strict=True, extra="forbid")
        # Phân biệt ý định trước khi suy ra nhu cầu dùng tool từ nhãn.
        # Ví dụ, soạn thư trong chat có thể bị model gắn nhầm email.draft.
        normalize_task_intents(requirements, message)
        changed = 0
        for task in requirements.tasks:
            canonical = list(dict.fromkeys(map(canonical_capability, task.required_capabilities)))
            if not task.requires_external_resources and not can_run_locally(canonical):
                task.requires_external_resources = True
                trace_event("requirements.external_required", task_id=task.id)
            if canonical != task.required_capabilities:
                task.required_capabilities = canonical
                changed += 1
        if changed:
            trace_event("requirements.capability_normalized", tasks=changed)
        check_document_tasks(requirements, message)
        return requirements
