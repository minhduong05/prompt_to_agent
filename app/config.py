"""Cấu hình server. Đọc biến môi trường, không tự nạp file .env.

Để trống PTA_LLM_API_STYLE, PTA_LLM_ENDPOINT và PTA_LLM_MODEL cho đến khi
chọn LLM. Adapter hiện có hỗ trợ giao thức chat_completions; có thể thay
adapter cho giao thức khác mà không đổi requirement parser.

Các biến cần đặt sau khi chọn endpoint:
    PTA_LLM_API_STYLE=chat_completions
    PTA_LLM_ENDPOINT=<URL đầy đủ của endpoint chat>
    PTA_LLM_MODEL=<tên model>
    PTA_LLM_API_KEY=<API key, có thể bỏ với endpoint nội bộ không cần key>
    PTA_LLM_JSON_MODE=false (chỉ bật nếu endpoint hỗ trợ)

Settings.from_env() đọc môi trường hệ điều hành; không ghi API key vào code.
"""

import math
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    max_tools: int = 10
    max_skills: int = 10
    llm_api_style: str = ""
    llm_endpoint: str = ""
    llm_model: str = ""
    llm_api_key: str = field(default="", repr=False)
    llm_timeout_seconds: float = 30.0
    parser_timeout_seconds: float = 120.0
    llm_max_retries: int = 1
    parser_max_repairs: int = 2
    llm_json_mode: bool = False

    def __post_init__(self) -> None:
        if self.max_tools < 0 or self.max_skills < 0:
            raise ValueError("Giới hạn tool/skill không được âm.")
        if self.llm_api_style not in {"", "chat_completions"}:
            raise ValueError("LLM API style chưa được hỗ trợ; cần viết adapter tương ứng.")
        for value in (self.llm_timeout_seconds, self.parser_timeout_seconds):
            if not math.isfinite(value) or not 0 < value <= 600:
                raise ValueError("Timeout phải lớn hơn 0 và không quá 600 giây.")
        if not 0 <= self.llm_max_retries <= 3:
            raise ValueError("Số lần retry kết nối phải trong khoảng 0 đến 3.")
        if not 0 <= self.parser_max_repairs <= 3:
            raise ValueError("Số vòng sửa JSON phải trong khoảng 0 đến 3.")
        if self.llm_endpoint:
            endpoint = urlsplit(self.llm_endpoint)
            if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname
                    or endpoint.username is not None or endpoint.password is not None
                    or endpoint.fragment or endpoint.query):
                raise ValueError("Endpoint phải là URL HTTP(S), không chứa credential, query hoặc fragment.")

    @classmethod
    def from_env(cls) -> "Settings":
        json_mode = os.getenv("PTA_LLM_JSON_MODE", "false").strip().lower()
        if json_mode not in {"true", "false"}:
            raise ValueError("PTA_LLM_JSON_MODE phải là true hoặc false.")
        return cls(
            max_tools=int(os.getenv("PTA_MAX_TOOLS", "10")),
            max_skills=int(os.getenv("PTA_MAX_SKILLS", "10")),
            llm_api_style=os.getenv("PTA_LLM_API_STYLE", "").strip(),
            llm_endpoint=os.getenv("PTA_LLM_ENDPOINT", "").strip(),
            llm_model=os.getenv("PTA_LLM_MODEL", "").strip(),
            llm_api_key=os.getenv("PTA_LLM_API_KEY", "").strip(),
            llm_timeout_seconds=float(os.getenv("PTA_LLM_TIMEOUT_SECONDS", "30")),
            parser_timeout_seconds=float(os.getenv("PTA_PARSER_TIMEOUT_SECONDS", "120")),
            llm_max_retries=int(os.getenv("PTA_LLM_MAX_RETRIES", "1")),
            parser_max_repairs=int(os.getenv("PTA_PARSER_MAX_REPAIRS", "2")),
            llm_json_mode=json_mode == "true",
        )
