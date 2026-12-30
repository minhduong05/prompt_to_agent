"""Nhật ký theo lượt xử lý, dùng chung cho HTTP, pipeline và client LLM."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

logger = logging.getLogger("pta.trace")


@dataclass
class RequestTrace:
    id: str
    llm_attempts: int = 0


# asyncio.to_thread sao chép context. Cùng đối tượng trace đếm các lần gọi LLM
# trong một request mà không chia sẻ bộ đếm với request chạy đồng thời.
current_trace: ContextVar[RequestTrace | None] = ContextVar("request_trace", default=None)
current_stage: ContextVar[str] = ContextVar("pipeline_stage", default="request")


def trace_event(event: str, **details: object) -> None:
    """Chỉ truyền metadata chẩn đoán. Không đưa prompt, dữ liệu phản hồi hay khóa vào details."""
    trace = current_trace.get()
    fields = " ".join(f"{key}={value!r}" for key, value in details.items())
    logger.info("trace=%s stage=%s %s %s",
                trace.id if trace else "-", current_stage.get(), event, fields)


@contextmanager
def traced_stage(name: str):
    token = current_stage.set(name)
    start = perf_counter()
    trace_event("start")
    try:
        yield
    except Exception as exc:
        trace_event("error", error=type(exc).__name__, ms=round((perf_counter() - start) * 1000))
        raise
    else:
        trace_event("done", ms=round((perf_counter() - start) * 1000))
    finally:
        current_stage.reset(token)
