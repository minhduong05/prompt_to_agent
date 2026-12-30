"""LLM client độc lập với logic phân tích yêu cầu.

Chưa chọn nhà cung cấp/model. ChatCompletionsClient là adapter cho endpoint
nhận {model, messages} và trả choices[0].message.content. Với giao thức khác,
implement LLMClient.generate() và truyền client vào RequirementParser.
Endpoint cấu hình là URL đầy đủ; client không tự thêm đường dẫn API.
"""

import asyncio
import json
import socket
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from dataclasses import asdict, dataclass
from http.client import HTTPException as HTTPProtocolError
from typing import Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.config import Settings
from app.trace import current_trace, trace_event


class LLMError(Exception):
    """Lỗi kỹ thuật, không phải kết luận nghiệp vụ không được hỗ trợ."""


class LLMConfigurationError(LLMError):
    pass


class LLMConnectionError(LLMError):
    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None,
                 retry_after: float = 0):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after


def _retry_after(value: str | None) -> float:
    """Retry-After có thể là số giây hoặc thời điểm HTTP theo UTC."""
    if not value:
        return 0
    try:
        if value.strip().isdecimal():
            return float(value)
        return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


class LLMResponseError(LLMError):
    pass


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


class LLMClient(Protocol):
    async def generate(self, messages: list[ChatMessage]) -> str:
        """Trả nội dung văn bản do model sinh; raise LLMError nếu gọi thất bại."""
        ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ChatCompletionsClient:
    def __init__(self, settings: Settings):
        if settings.llm_api_style != "chat_completions":
            raise LLMConfigurationError("Chưa chọn giao thức LLM: PTA_LLM_API_STYLE.")
        if not settings.llm_endpoint or not settings.llm_model:
            raise LLMConfigurationError("Cần cấu hình PTA_LLM_ENDPOINT và PTA_LLM_MODEL.")
        self.settings = settings

    async def generate(self, messages: list[ChatMessage]) -> str:
        if not messages:
            raise ValueError("Danh sách messages không được rỗng.")
        # Retry ở đây xử lý lỗi kết nối. Sửa JSON sai schema thuộc từng bước nghiệp vụ.
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                return await asyncio.to_thread(self._send, messages)
            except LLMConnectionError as exc:
                if not exc.retryable or attempt == self.settings.llm_max_retries:
                    raise
                # Hạn mức model cần thời gian hồi phục dài hơn lỗi mạng thông thường.
                delay = max(exc.retry_after, (5 if exc.status == 429 else 1) * 2 ** attempt)
                if delay > self.settings.llm_timeout_seconds:
                    raise
                trace_event("llm.retry", retry=attempt + 1, delay_seconds=delay)
                await asyncio.sleep(delay)
        raise AssertionError("Unreachable retry state")

    def _send(self, messages: list[ChatMessage]) -> str:
        payload = {
            "model": self.settings.llm_model,
            "messages": [asdict(message) for message in messages],
            "stream": False,
        }
        # Chỉ bật nếu endpoint/model được chọn hỗ trợ JSON mode.
        if self.settings.llm_json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        request = Request(
            self.settings.llm_endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        trace = current_trace.get()
        if trace is not None:
            trace.llm_attempts += 1
        trace_event("llm.send", attempt=trace.llm_attempts if trace else None,
                    model=self.settings.llm_model, request_bytes=len(request.data or b""))
        try:
            with build_opener(_NoRedirect()).open(
                request, timeout=self.settings.llm_timeout_seconds
            ) as response:
                raw = response.read(2_000_001)
            trace_event("llm.received", response_bytes=len(raw))
        except HTTPError as exc:
            status = exc.code
            trace_event("llm.http_error", status=status)
            retry_after = _retry_after((exc.headers or {}).get("Retry-After"))
            exc.close()
            raise LLMConnectionError(
                f"LLM trả HTTP {status}.",
                retryable=status in {408, 429, 500, 502, 503, 504}, status=status, retry_after=retry_after,
            ) from None
        except (URLError, TimeoutError, socket.timeout, OSError, HTTPProtocolError) as exc:
            trace_event("llm.transport_error", error=type(exc).__name__)
            # Không đưa API key, URL hoặc response body vào thông báo lỗi.
            raise LLMConnectionError("Không thể kết nối LLM hoặc đã hết thời gian chờ.", retryable=True) from None
        if len(raw) > 2_000_000:
            raise LLMResponseError("Phản hồi LLM vượt giới hạn kích thước.")
        try:
            data = json.loads(raw)
            choice = data["choices"][0]
            message = choice["message"]
        except (ValueError, TypeError, KeyError, IndexError, RecursionError):
            raise LLMResponseError("Response không đúng giao thức chat_completions.") from None
        if not isinstance(choice, dict) or not isinstance(message, dict):
            raise LLMResponseError("Response không đúng giao thức chat_completions.")
        content = message.get("content")
        if message.get("refusal"):
            raise LLMResponseError("LLM từ chối phân tích yêu cầu.")
        if choice.get("finish_reason") in {"length", "content_filter"}:
            raise LLMResponseError("LLM chưa trả nội dung hoàn chỉnh.")
        if not isinstance(content, str) or not content.strip():
            raise LLMResponseError("LLM không trả nội dung văn bản hợp lệ.")
        trace_event("llm.content", chars=len(content))
        return content


def create_llm_client(settings: Settings | None = None) -> LLMClient:
    """Không tự chọn model hoặc gửi request đến một nhà cung cấp mặc định."""
    return ChatCompletionsClient(settings or Settings.from_env())
