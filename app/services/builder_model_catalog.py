"""Danh sách cặp provider/model của Agent Builder và cặp mặc định.

Hai chế độ chọn model đích cho agent (PTA_BUILDER_MODEL_MODE):
- default (mặc định): luôn dùng cặp mặc định của Builder API (mặc định
  provider="MyOpenAI", model="gpt-4.1-mini"; có thể đổi qua env).
- catalog: LLM chọn trong danh sách provider/model của MyGenie Agent Builder
  khai báo trong app/catalogs/builder_models.json (hiện chỉ có 1 provider
  "VietinBank AI" với các model chat hợp lệ, loại trừ model embedding).
"""

from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.clients.llm import LLMConfigurationError
from app.services.structured_output import load_json_object

if TYPE_CHECKING:
    from app.config import Settings

CATALOG_PATH = Path(__file__).resolve().parents[1] / "catalogs" / "builder_models.json"


class DefaultModelChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_nonblank(self) -> "DefaultModelChoice":
        if not self.provider.strip() or not self.model.strip():
            raise ValueError("Cặp provider/model mặc định không được để trống.")
        return self


class BuilderModelCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_model: DefaultModelChoice = Field(
        default_factory=lambda: DefaultModelChoice(provider="MyOpenAI", model="gpt-4.1-mini"),
    )
    providers: dict[str, list[str]] = Field(min_length=1)
    excluded_agent_models: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_catalog(self) -> "BuilderModelCatalog":
        for provider, models in self.providers.items():
            if not provider.strip() or not models or len(models) != len(set(models)):
                raise ValueError("Provider phải có danh sách model không rỗng, không trùng tên.")
            if any(not model.strip() for model in models):
                raise ValueError("Tên model không được để trống.")
        known = {model for models in self.providers.values() for model in models}
        if not self.excluded_agent_models.keys() <= known:
            raise ValueError("Model bị loại phải thuộc catalog.")
        if not any(model not in self.excluded_agent_models for model in known):
            raise ValueError("Catalog cần ít nhất một model ứng viên cho agent.")
        return self

    @classmethod
    def load(cls, path: Path = CATALOG_PATH) -> "BuilderModelCatalog":
        try:
            return cls.model_validate(load_json_object(path.read_text(encoding="utf-8")), strict=True)
        except (OSError, ValueError, RecursionError):
            raise LLMConfigurationError("Catalog provider/model của Builder không hợp lệ.") from None

    def resolve_default(self, settings: "Settings | None" = None) -> tuple[str, str]:
        if settings and settings.builder_default_provider and settings.builder_default_model:
            return settings.builder_default_provider, settings.builder_default_model
        return self.default_model.provider, self.default_model.model

    def validate_choice(
        self, provider: str, model: str, *, mode: str = "catalog", settings: "Settings | None" = None,
    ) -> None:
        if mode == "default":
            expected_provider, expected_model = self.resolve_default(settings)
            if (provider, model) != (expected_provider, expected_model):
                raise ValueError(
                    f"Chế độ default yêu cầu đúng cặp provider='{expected_provider}', model='{expected_model}'."
                )
            return
        if model not in self.providers.get(provider, []):
            raise ValueError("Cặp provider/model không thuộc catalog Builder; không ghép model từ provider khác.")
        if model in self.excluded_agent_models:
            raise ValueError("Model này không được chọn làm model điều khiển agent trong cấu hình hiện tại.")

    def selection_context(self, *, mode: str = "catalog", settings: "Settings | None" = None) -> dict:
        if mode == "default":
            default_provider, default_model = self.resolve_default(settings)
            return {
                "mode": "default",
                "candidates": {default_provider: [default_model]},
                "excluded_agent_models": {},
                "metadata_limitations": (
                    "Đang ở chế độ default của Builder; bắt buộc chọn đúng cặp provider/model mặc định "
                    "do server quy định để tương thích API POST /api/agents."
                ),
            }
        return {
            "mode": "catalog",
            "candidates": {
                provider: [model for model in models if model not in self.excluded_agent_models]
                for provider, models in self.providers.items()
                if any(model not in self.excluded_agent_models for model in models)
            },
            "excluded_agent_models": dict(self.excluded_agent_models),
            "metadata_limitations": (
                "Danh sách đối chiếu từ giao diện MyGenie Agent Builder (1 provider VietinBank AI); "
                "chưa có benchmark, giá, độ trễ, quyền truy cập hoặc ánh xạ deployment thật. "
                "Nhãn loại trừ dựa trên tên model (embedding), chưa kiểm chứng deployment."
            ),
        }
