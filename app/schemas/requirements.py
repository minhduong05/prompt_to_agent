"""Kết quả phân tích prompt, dùng trước bước tìm tool và skill."""

from pydantic import BaseModel, Field, model_validator

from app.schemas.responses import MissingInformation


class TaskRequirement(BaseModel):
    """Một nhiệm vụ mà agent cần thực hiện trong yêu cầu người dùng."""

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    required: bool = True
    requires_external_resources: bool = True
    required_capabilities: list[str] = Field(min_length=1)


class RuntimeInput(BaseModel):
    """Dữ liệu được cung cấp khi chạy agent, không phải lúc tạo profile."""

    key: str = Field(min_length=1)
    description: str = Field(min_length=1)
    required: bool = True


class ParsedRequirements(BaseModel):
    """Yêu cầu đã được LLM phân tích, chưa xác minh tài nguyên trong catalog."""

    goal: str = Field(min_length=1)
    tasks: list[TaskRequirement] = Field(default_factory=list)
    runtime_inputs: list[RuntimeInput] = Field(default_factory=list)
    expected_output: str = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    missing_information: list[MissingInformation] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_references(self) -> "ParsedRequirements":
        task_ids = [task.id for task in self.tasks]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("ID của các nhiệm vụ không được trùng nhau.")

        input_keys = [item.key for item in self.runtime_inputs]
        if len(input_keys) != len(set(input_keys)):
            raise ValueError("Tên các input khi chạy agent không được trùng nhau.")

        if not self.tasks and not self.missing_information:
            raise ValueError(
                "Phải có ít nhất một nhiệm vụ hoặc thông tin cần làm rõ."
            )

        for item in self.missing_information:
            if item.task_id is not None and item.task_id not in task_ids:
                raise ValueError(
                    f"Thông tin còn thiếu tham chiếu nhiệm vụ không tồn tại: {item.task_id}."
                )

        return self
