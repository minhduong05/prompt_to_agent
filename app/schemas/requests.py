from pydantic import BaseModel, ConfigDict, Field


class ConversationTurnRequest(BaseModel):
    """Tin nhắn mới nhất mà nền tảng chatbot gửi cho một hội thoại."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    conversation_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=12000)
