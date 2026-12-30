import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConversationTurnRequest(BaseModel):
    """Tin nhắn mới nhất mà nền tảng chatbot gửi cho một hội thoại."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    conversation_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=12000)

    @field_validator("conversation_id", "message")
    @classmethod
    def visible_text(cls, value: str) -> str:
        if not any(not c.isspace() and unicodedata.category(c)[0] in "LNPS" for c in value):
            raise ValueError("Cần ít nhất một ký tự hiển thị.")
        return value
