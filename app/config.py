"""Cấu hình server. Nạp .env ở thư mục gốc, ưu tiên biến môi trường đã có.

Để trống PTA_LLM_API_STYLE, PTA_LLM_ENDPOINT và PTA_LLM_MODEL cho đến khi
chọn LLM. Adapter hiện có hỗ trợ giao thức chat_completions; có thể thay
adapter cho giao thức khác mà không đổi requirement parser.

Các biến cần đặt sau khi chọn endpoint:
    PTA_LLM_API_STYLE=chat_completions
    PTA_LLM_ENDPOINT=<URL đầy đủ của endpoint chat>
    PTA_LLM_MODEL=<tên model>
    PTA_LLM_API_KEY=<API key, có thể bỏ với endpoint nội bộ không cần key>
    PTA_LLM_JSON_MODE=false (chỉ bật nếu endpoint hỗ trợ)

Settings.from_env() nạp .env rồi đọc môi trường hệ điều hành; không ghi API key vào code.
PTA_MAX_TOOLS/PTA_MAX_SKILLS mặc định không giới hạn. Giá trị rỗng, none
hoặc unlimited tương ứng None; số nguyên chỉ dùng khi muốn đặt trần riêng.
"""

import math
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from pathlib import Path
from dotenv import load_dotenv


def _optional_limit(env_name: str) -> int | None:
    value = os.getenv(env_name, "").strip().lower()
    if value in {"", "none", "unlimited"}:
        return None
    return int(value)


@dataclass(frozen=True)
class Settings:
    max_tools: int | None = None
    max_skills: int | None = None
    llm_api_style: str = ""
    llm_endpoint: str = ""
    llm_model: str = ""
    llm_api_key: str = field(default="", repr=False)
    llm_timeout_seconds: float = 30.0
    parser_timeout_seconds: float = 120.0
    llm_max_retries: int = 1
    parser_max_repairs: int = 2
    parser_max_input_chars: int = 120_000
    selector_timeout_seconds: float = 120.0
    selector_max_repairs: int = 2
    selector_max_input_chars: int = 120_000
    profile_timeout_seconds: float = 120.0
    profile_max_repairs: int = 2
    profile_max_input_chars: int = 120_000
    llm_json_mode: bool = False
    builder_skills_mode: str = "none"
    builder_model_mode: str = "default"
    builder_default_provider: str = ""
    builder_default_model: str = ""
    catalog_profile: str = "all"
    conversation_db_path: Path = Path(".conversation-data/conversations.sqlite3")

    def __post_init__(self) -> None:
        if self.builder_skills_mode not in {"none", "native"}:
            raise ValueError("PTA_BUILDER_SKILLS_MODE phải là none hoặc native.")
        if self.builder_model_mode not in {"default", "catalog"}:
            raise ValueError("PTA_BUILDER_MODEL_MODE phải là default hoặc catalog.")
        if bool(self.builder_default_provider) != bool(self.builder_default_model):
            raise ValueError("PTA_BUILDER_DEFAULT_PROVIDER và PTA_BUILDER_DEFAULT_MODEL phải đặt cùng nhau hoặc cùng để trống.")
        if self.catalog_profile not in {"mock", "mygenie", "all"}:
            raise ValueError("PTA_CATALOG_PROFILE phải là mock, mygenie hoặc all.")
        for limit in (self.max_tools, self.max_skills):
            if limit is not None and (type(limit) is not int or limit < 0):
                raise ValueError("Giới hạn tool/skill phải là None hoặc số nguyên không âm.")
        if self.llm_api_style not in {"", "chat_completions"}:
            raise ValueError("LLM API style chưa được hỗ trợ; cần viết adapter tương ứng.")
        for value in (self.llm_timeout_seconds, self.parser_timeout_seconds,
                      self.selector_timeout_seconds, self.profile_timeout_seconds):
            if not math.isfinite(value) or not 0 < value <= 600:
                raise ValueError("Timeout phải lớn hơn 0 và không quá 600 giây.")
        if not 0 <= self.llm_max_retries <= 3:
            raise ValueError("Số lần retry kết nối phải trong khoảng 0 đến 3.")
        if not 0 <= self.parser_max_repairs <= 3:
            raise ValueError("Số vòng sửa JSON phải trong khoảng 0 đến 3.")
        if not 1000 <= self.parser_max_input_chars <= 1_000_000:
            raise ValueError("Giới hạn ký tự đầu vào parser phải từ 1000 đến 1000000.")
        if not 0 <= self.selector_max_repairs <= 3:
            raise ValueError("Số vòng sửa lựa chọn phải trong khoảng 0 đến 3.")
        if not 1000 <= self.selector_max_input_chars <= 1_000_000:
            raise ValueError("Giới hạn ký tự đầu vào selector phải từ 1000 đến 1000000.")
        if not 0 <= self.profile_max_repairs <= 3:
            raise ValueError("Số vòng sửa profile phải trong khoảng 0 đến 3.")
        if not 1000 <= self.profile_max_input_chars <= 1_000_000:
            raise ValueError("Giới hạn ký tự đầu vào profile phải từ 1000 đến 1000000.")
        if self.llm_endpoint:
            endpoint = urlsplit(self.llm_endpoint)
            if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname
                    or endpoint.username is not None or endpoint.password is not None
                    or endpoint.fragment or endpoint.query):
                raise ValueError("Endpoint phải là URL HTTP(S), không chứa credential, query hoặc fragment.")

    @classmethod
    def from_env(cls) -> "Settings":
        env_path = Path(__file__).resolve().parents[1] / ".env"
        load_dotenv(dotenv_path=env_path, override=False)
        json_mode = os.getenv("PTA_LLM_JSON_MODE", "false").strip().lower()
        if json_mode not in {"true", "false"}:
            raise ValueError("PTA_LLM_JSON_MODE phải là true hoặc false.")
        return cls(
            max_tools=_optional_limit("PTA_MAX_TOOLS"),
            max_skills=_optional_limit("PTA_MAX_SKILLS"),
            llm_api_style=os.getenv("PTA_LLM_API_STYLE", "").strip(),
            llm_endpoint=os.getenv("PTA_LLM_ENDPOINT", "").strip(),
            llm_model=os.getenv("PTA_LLM_MODEL", "").strip(),
            llm_api_key=os.getenv("PTA_LLM_API_KEY", "").strip(),
            llm_timeout_seconds=float(os.getenv("PTA_LLM_TIMEOUT_SECONDS", "30")),
            parser_timeout_seconds=float(os.getenv("PTA_PARSER_TIMEOUT_SECONDS", "120")),
            llm_max_retries=int(os.getenv("PTA_LLM_MAX_RETRIES", "1")),
            parser_max_repairs=int(os.getenv("PTA_PARSER_MAX_REPAIRS", "2")),
            parser_max_input_chars=int(os.getenv("PTA_PARSER_MAX_INPUT_CHARS", "120000")),
            selector_timeout_seconds=float(os.getenv("PTA_SELECTOR_TIMEOUT_SECONDS", "120")),
            selector_max_repairs=int(os.getenv("PTA_SELECTOR_MAX_REPAIRS", "2")),
            selector_max_input_chars=int(os.getenv("PTA_SELECTOR_MAX_INPUT_CHARS", "120000")),
            profile_timeout_seconds=float(os.getenv("PTA_PROFILE_TIMEOUT_SECONDS", "120")),
            profile_max_repairs=int(os.getenv("PTA_PROFILE_MAX_REPAIRS", "2")),
            profile_max_input_chars=int(os.getenv("PTA_PROFILE_MAX_INPUT_CHARS", "120000")),
            llm_json_mode=json_mode == "true",
            builder_skills_mode=os.getenv("PTA_BUILDER_SKILLS_MODE", "none").strip().lower(),
            builder_model_mode=os.getenv("PTA_BUILDER_MODEL_MODE", "default").strip().lower(),
            builder_default_provider=os.getenv("PTA_BUILDER_DEFAULT_PROVIDER", "").strip(),
            builder_default_model=os.getenv("PTA_BUILDER_DEFAULT_MODEL", "").strip(),
            catalog_profile=os.getenv("PTA_CATALOG_PROFILE", "all").strip().lower(),
            conversation_db_path=Path(os.getenv("PTA_CONVERSATION_DB_PATH", ".conversation-data/conversations.sqlite3")),
        )
