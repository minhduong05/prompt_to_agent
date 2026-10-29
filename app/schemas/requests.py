from pydantic import BaseModel, Field, field_validator


class CreateProfileRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Prompt không được để trống")

        return value