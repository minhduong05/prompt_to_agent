"""Danh sách cặp provider/model do phía Builder cung cấp, không phải bảng xếp hạng."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.clients.llm import LLMConfigurationError
from app.services.structured_output import load_json_object

CATALOG_PATH = Path(__file__).resolve().parents[1] / "catalogs" / "builder_models.json"


class BuilderModelCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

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

    def validate_choice(self, provider: str, model: str) -> None:
        if model not in self.providers.get(provider, []):
            raise ValueError("Cặp provider/model không thuộc catalog Builder; không ghép model từ provider khác.")
        if model in self.excluded_agent_models:
            raise ValueError("Model này không được chọn làm model điều khiển agent trong cấu hình hiện tại.")

    def selection_context(self) -> dict:
        return {
            "candidates": {
                provider: [model for model in models if model not in self.excluded_agent_models]
                for provider, models in self.providers.items()
                if any(model not in self.excluded_agent_models for model in models)
            },
            "excluded_agent_models": dict(self.excluded_agent_models),
            "metadata_limitations": (
                "Danh sách do người dùng cung cấp; chưa có benchmark, giá, độ trễ, quyền truy cập, "
                "khả năng gọi tool hoặc ánh xạ deployment thật. Nhãn loại trừ dựa trên tên model, "
                "chưa kiểm chứng deployment. Tên provider/model chỉ là gợi ý, không chứng minh năng lực."
            ),
        }
