from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.clients.catalog import CatalogError
from app.clients.llm import LLMConfigurationError, LLMError
from app.clients.mock_catalog import MockSkillhub, MockToolCatalog
from app.config import Settings
from app.schemas.requests import CreateProfileRequest
from app.schemas.responses import CreateProfileResponse
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever

app = FastAPI(
    title="Prompt-to-Agent",
    description=(
        "Phân tích prompt, nhận câu trả lời bổ sung và sinh profile/payload Builder. "
        "Hiện dùng catalog mẫu; chưa kết nối Tool Market/Skillhub thật và không thực thi agent."
    ),
)


def get_profile_service() -> ProfileCreationService:
    """Điểm thay catalog mẫu bằng các client thật khi có kết nối."""
    try:
        settings = Settings.from_env()
    except ValueError:
        raise HTTPException(status_code=503, detail="Cấu hình service chưa hợp lệ.") from None
    return ProfileCreationService(
        retriever=ResourceRetriever(MockToolCatalog(), MockSkillhub()), settings=settings,
    )


@app.exception_handler(LLMConfigurationError)
async def configuration_error(request: Request, exc: LLMConfigurationError):
    return JSONResponse(status_code=503, content={"detail": "Chưa cấu hình kết nối LLM hợp lệ."})


@app.exception_handler(CatalogError)
async def catalog_error(request: Request, exc: CatalogError):
    return JSONResponse(status_code=503, content={"detail": "Không lấy được catalog tài nguyên hợp lệ."})


@app.exception_handler(LLMError)
async def llm_error(request: Request, exc: LLMError):
    return JSONResponse(status_code=502, content={
        "detail": "Không hoàn thành được quá trình phân tích hoặc sinh profile. Vui lòng thử lại."
    })


@app.post(
    "/v1/agent-profiles",
    response_model=CreateProfileResponse,
    summary="Sinh profile và JSON Builder; hỏi bổ sung khi chưa đủ thông tin",
    responses={
        502: {"description": "LLM/kết quả sinh không hợp lệ; không phải kết luận unsupported."},
        503: {"description": "Chưa cấu hình LLM hoặc catalog không khả dụng."},
    },
)
async def create_agent_profile(
    request: CreateProfileRequest,
    service: ProfileCreationService = Depends(get_profile_service),
) -> CreateProfileResponse:
    return await service.create(request.prompt, request.clarifications)
