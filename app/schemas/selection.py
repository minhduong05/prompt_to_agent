"""Danh sách catalog và kết quả LLM chọn tài nguyên theo tên."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.resources import SkillResource, ToolResource


class CatalogSnapshot(BaseModel):
    """Toàn bộ tài nguyên lấy từ hai nguồn trong một lần lựa chọn."""

    tools: list[ToolResource] = Field(default_factory=list)
    skills: list[SkillResource] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_names(self) -> "CatalogSnapshot":
        for resources in (self.tools, self.skills):
            names = [item.name for item in resources]
            if any(not name.strip() for name in names) or len(names) != len(set(names)):
                raise ValueError("Tên tài nguyên phải có nội dung và duy nhất trong từng nguồn.")
        return self


class TaskCoverage(BaseModel):
    """Mức đáp ứng một nhiệm vụ theo đánh giá lựa chọn, chưa phải kết quả chạy."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1)
    status: Literal["covered", "uncovered", "unknown"]
    tool_names: list[str] = Field(default_factory=list)
    skill_names: list[str] = Field(default_factory=list)
    capability_matches: dict[str, str] = Field(default_factory=dict, description=(
        "Chỉ dùng cho dòng covered khi nhãn năng lực của nhiệm vụ khác chữ với nhãn "
        "tài nguyên công bố nhưng cùng nghĩa: {nhãn của nhiệm vụ: nhãn capability "
        "mà tài nguyên đã chọn công bố}. Nhãn trùng khớp chính xác thì không cần khai báo."
    ))
    reason: str = Field(min_length=1)


class ResourceSelection(BaseModel):
    """Object LLM phải trả, không tự sinh metadata hoặc tên tài nguyên mới."""

    model_config = ConfigDict(extra="forbid")

    selected_tools: list[str]
    selected_skills: list[str]
    task_coverage: list[TaskCoverage]

    @property
    def uncovered_task_ids(self) -> list[str]:
        """Suy ra từ task_coverage; không bắt LLM lặp lại danh sách này."""
        return [row.task_id for row in self.task_coverage if row.status == "uncovered"]

    @model_validator(mode="after")
    def consistent_lists(self) -> "ResourceSelection":
        for names in (self.selected_tools, self.selected_skills):
            if any(not name.strip() for name in names) or len(names) != len(set(names)):
                raise ValueError("Danh sách tên không được rỗng tên hoặc có phần tử trùng.")
        ids = [item.task_id for item in self.task_coverage]
        if len(ids) != len(set(ids)):
            raise ValueError("Mỗi nhiệm vụ chỉ được có một dòng task_coverage.")
        for coverage in self.task_coverage:
            if not set(coverage.tool_names) <= set(self.selected_tools):
                raise ValueError("Task tham chiếu tool chưa được chọn.")
            if not set(coverage.skill_names) <= set(self.selected_skills):
                raise ValueError("Task tham chiếu skill chưa được chọn.")
        return self


class SelectionResult(BaseModel):
    """Lựa chọn sau kiểm tra code, kèm tài nguyên thật lấy từ snapshot."""

    selection: ResourceSelection
    tools: list[ToolResource]
    skills: list[SkillResource]
