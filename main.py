"""Entrypoint ASGI của module. Router Builder giả chỉ đăng ký trong examples."""

import asyncio
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.clients.catalog import CatalogError
from app.clients.llm import LLMConfigurationError, LLMError
from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.schemas.responses import ConversationProfileResponse
from app.services.conversation_store import ConversationConflictError, ConversationStoreError
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever
from app.trace import RequestTrace, current_trace, trace_event

app = FastAPI(
    title="Prompt-to-Agent",
    description=(
        "Phân tích prompt, nhận câu trả lời bổ sung và sinh profile/payload Builder. "
        "Hiện dùng catalog mẫu; chưa kết nối Tool Market/Skillhub thật và không thực thi agent."
    ),
)

CHAT_LAB = Path(__file__).resolve().parent / "app" / "chat_lab"
app.mount("/chat-lab/assets", StaticFiles(directory=CHAT_LAB), name="chat-lab-assets")


@app.get("/", include_in_schema=False)
async def root_redirect() -> RedirectResponse:
    return RedirectResponse(url="/chat-lab")


@app.get("/chat-lab", include_in_schema=False)
async def chat_lab() -> FileResponse:
    return FileResponse(CHAT_LAB / "index.html", headers={"Cache-Control": "no-store"})


@app.middleware("http")
async def trace_profile_request(request: Request, call_next):
    if request.method != "POST" or request.url.path != "/v1/agent-profiles":
        return await call_next(request)
    # Trace theo lần gọi HTTP. Một lần gửi lại có thể dùng response cũ nhưng cần trace mới.
    trace = RequestTrace(id=uuid4().hex)
    token = current_trace.set(trace)
    start = perf_counter()
    status = 500
    trace_event("http.in", method=request.method, path=request.url.path)
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Trace-ID"] = trace.id
        response.headers["X-LLM-Attempts"] = str(trace.llm_attempts)
        return response
    finally:
        trace_event("http.out", status=status, llm_attempts=trace.llm_attempts,
                    ms=round((perf_counter() - start) * 1000))
        current_trace.reset(token)


def get_profile_service() -> ProfileCreationService:
    """Điểm thay catalog mẫu bằng các client thật khi có kết nối."""
    try:
        settings = Settings.from_env()
    except ValueError:
        raise HTTPException(status_code=503, detail="Cấu hình service chưa hợp lệ.") from None
    tools_client, skills_client = create_mock_catalogs(settings.catalog_profile)
    return ProfileCreationService(
        retriever=ResourceRetriever(tools_client, skills_client), settings=settings,
    )


@app.exception_handler(LLMConfigurationError)
async def configuration_error(request: Request, exc: LLMConfigurationError):
    return JSONResponse(status_code=503, content={"detail": "Chưa cấu hình kết nối LLM hợp lệ."})


@app.exception_handler(CatalogError)
async def catalog_error(request: Request, exc: CatalogError):
    return JSONResponse(status_code=503, content={"detail": "Không lấy được catalog tài nguyên hợp lệ."})


@app.exception_handler(LLMError)
async def llm_error(request: Request, exc: LLMError):
    trace_event("llm.error", error=type(exc).__name__)
    return JSONResponse(status_code=502, content={
        "detail": "Không hoàn thành được quá trình phân tích hoặc sinh profile. Vui lòng thử lại."
    })


@app.exception_handler(ConversationConflictError)
async def conversation_conflict(request: Request, exc: ConversationConflictError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(ConversationStoreError)
async def conversation_store_error(request: Request, exc: ConversationStoreError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health", include_in_schema=False)
async def health():
    return {"status": "ok"}


@app.get("/ready", include_in_schema=False)
async def ready(service: ProfileCreationService = Depends(get_profile_service)):
    """Kiểm tra cấu hình và dữ liệu tại chỗ. Không gửi tin hay gọi LLM."""
    await service.retriever.retrieve(include_skills=service.settings.builder_skills_mode == "native")
    await asyncio.to_thread(service.conversations.check_ready)
    return {"status": "ready"}


@app.post(
    "/v1/agent-profiles",
    response_model=ConversationProfileResponse,
    summary="Sinh profile và JSON Builder; hỏi bổ sung khi chưa đủ thông tin",
    responses={
        409: {"description": "Hội thoại bận, xung đột phiên bản hoặc dùng lại Idempotency-Key với nội dung khác."},
        502: {"description": "LLM/kết quả sinh không hợp lệ; không phải kết luận unsupported."},
        503: {"description": "Lỗi cấu hình, catalog hoặc kho dữ liệu hội thoại."},
    },
)
async def create_agent_profile(
    request: ConversationTurnRequest,
    service: ProfileCreationService = Depends(get_profile_service),
    request_key: str | None = Header(None, alias="Idempotency-Key", min_length=1, max_length=128,
                                     pattern=r"^[A-Za-z0-9._:-]+$"),
) -> ConversationProfileResponse:
    if request_key is not None:
        return await service.create_from_turn(request, request_key=request_key)
    return await service.create_from_turn(request)
