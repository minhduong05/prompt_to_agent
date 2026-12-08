"""Sinh profile bằng LLM; tập tài nguyên và metadata do server quyết định."""

import asyncio
import json
import re
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.profile import AgentProfile, SkillReference, ToolReference
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreationFeedback
from app.schemas.selection import SelectionResult
from app.services.structured_output import load_json_object
from app.trace import trace_event
from app.services.builder_model_catalog import BuilderModelCatalog


class ProfileGenerationError(LLMError):
    """Không sinh được profile hợp lệ; không phải kết luận thiếu năng lực."""


class ProfileGenerator:
    def __init__(self, client: LLMClient | None = None, settings: Settings | None = None):
        self.settings = settings or Settings.from_env()
        self.client = client if client is not None else create_llm_client(self.settings)
        self.model_catalog = BuilderModelCatalog.load()
        directory = Path(__file__).resolve().parents[1] / "prompts"
        common = (directory / "system.md").read_text(encoding="utf-8")
        template = (directory / "profile_generation.md").read_text(encoding="utf-8")
        if template.count("{{schema}}") != 1:
            raise ValueError("Prompt profile phải có đúng một vị trí chèn {{schema}}.")
        self.system_prompt = common + "\n\n" + template.replace(
            "{{schema}}", json.dumps(AgentProfile.model_json_schema(), ensure_ascii=False, indent=2)
        )

    async def generate(
        self, message: str, requirements: ParsedRequirements,
        result: SelectionResult, feedback: CreationFeedback,
    ) -> AgentProfile:
        # Snapshot độc lập cho toàn bộ các lượt sửa, không sửa dữ liệu đầu vào.
        requirements = ParsedRequirements.model_validate(requirements.model_dump(), strict=True)
        result = SelectionResult.model_validate(result.model_dump(), strict=True)
        feedback = CreationFeedback.model_validate(feedback.model_dump(), strict=True)
        if self.settings.builder_skills_mode == "none" and result.skills:
            raise ProfileGenerationError("Không được dùng skill khi Builder đang ở chế độ skills=none.")
        tools = [ToolReference.model_validate(item.model_dump(include=set(ToolReference.model_fields)))
                 for item in result.tools]
        skills = [SkillReference.model_validate(item.model_dump(include=set(SkillReference.model_fields)))
                  for item in result.skills]
        payload = json.dumps({
            "message": message,
            "requirements": requirements.model_dump(mode="json"),
            "selected_resources": {
                "tools": [item.model_dump(mode="json") for item in tools],
                "skills": [item.model_dump(mode="json") for item in skills]
                if self.settings.builder_skills_mode == "native" else None,
            },
            "resource_metadata": {
                "tools": [item.model_dump(mode="json") for item in result.tools],
                "skills": [item.model_dump(mode="json") for item in result.skills],
            },
            "task_coverage": result.selection.model_dump(mode="json")["task_coverage"],
            "creation_feedback": feedback.model_dump(mode="json"),
            "model_catalog": self.model_catalog.selection_context(
                mode=self.settings.builder_model_mode, settings=self.settings,
            ),
            "builder_model_mode": self.settings.builder_model_mode,
            "builder_skills_mode": self.settings.builder_skills_mode,
        }, ensure_ascii=False)
        messages = [ChatMessage("system", self.system_prompt), ChatMessage("user", payload)]
        try:
            async with asyncio.timeout(self.settings.profile_timeout_seconds):
                for attempt in range(self.settings.profile_max_repairs + 1):
                    if sum(len(message.content) for message in messages) > self.settings.profile_max_input_chars:
                        raise ProfileGenerationError("Ngữ cảnh sinh/sửa profile vượt giới hạn đầu vào.")
                    content = await self.client.generate(messages)
                    if not isinstance(content, str):
                        raise LLMResponseError("LLM client phải trả nội dung văn bản.")
                    try:
                        profile = AgentProfile.model_validate(
                            load_json_object(content), strict=True, extra="forbid"
                        )
                        self.model_catalog.validate_choice(
                            profile.provider, profile.model,
                            mode=self.settings.builder_model_mode, settings=self.settings,
                        )
                        return self._verify(
                            profile, tools, skills, requirements, result, feedback,
                            self.settings.builder_skills_mode,
                        )
                    except (ValueError, RecursionError) as exc:
                        trace_event("llm.output_rejected", attempt=attempt + 1, error=type(exc).__name__)
                        if attempt == self.settings.profile_max_repairs:
                            raise ProfileGenerationError("Profile chưa hợp lệ sau các lượt sửa.") from None
                        if isinstance(exc, ValidationError):
                            # Chỉ gửi vị trí và loại lỗi, không lặp lại giá trị đầu vào.
                            errors = [{"path": list(item["loc"]), "type": item["type"]}
                                      for item in exc.errors(include_input=False, include_url=False)]
                        else:
                            errors = [{"message": str(exc) if not isinstance(exc, RecursionError)
                                       else "JSON lồng quá sâu."}]
                        messages.extend([
                            ChatMessage("assistant", content[:80_000]),
                            ChatMessage("user", "Sửa profile theo schema và ngữ cảnh gốc. Chỉ trả JSON. Lỗi: "
                                        + json.dumps(errors, ensure_ascii=False)),
                        ])
        except TimeoutError:
            raise ProfileGenerationError("Đã hết thời gian sinh profile.") from None
        raise AssertionError("Unreachable profile generator state")

    @staticmethod
    def _verify(profile, tools, skills, requirements, result, feedback, skills_mode="none") -> AgentProfile:
        for actual, expected in ((profile.tools, tools), (profile.skills or [], skills)):
            keys = [(item.source, item.name) for item in actual]
            if len(keys) != len(set(keys)) or set(keys) != {(item.source, item.name) for item in expected}:
                raise ValueError("Danh sách tool/skill phải khớp chính xác tập tài nguyên server đã chọn.")
        for name in re.findall(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})", profile.instructions):
            if name not in profile.variables or profile.variables[name].value is None:
                raise ValueError("Placeholder phải tham chiếu biến đã khai báo và có giá trị.")
        # Không tin description/version/binding do model tự sinh.
        profile.tools = [item.model_copy(deep=True) for item in tools]
        profile.skills = [item.model_copy(deep=True) for item in skills] if skills_mode == "native" else None
        if not feedback.can_build:
            profile.description = "Bản dự thảo, chưa đủ điều kiện tạo agent. " + profile.description
            profile.instructions = (
                "BẢN DỰ THẢO — chưa được kích hoạt. Chỉ hoàn thiện cấu hình sau khi xử lý "
                "creation_feedback; không thực thi nghiệp vụ khi còn điểm chặn.\n"
                + feedback.user_message + "\n\n" + profile.instructions
            )
        blocked_tasks = {row.task_id for row in result.selection.task_coverage if row.status != "covered"}
        if blocked_tasks:
            descriptions = [task.description for task in requirements.tasks if task.id in blocked_tasks]
            profile.instructions = (
                "Các nhiệm vụ chưa được xác nhận hỗ trợ, không được thực thi hoặc tuyên bố đã hoàn thành: "
                + "; ".join(descriptions) + ".\n\n" + profile.instructions
            )
        return AgentProfile.model_validate(profile.model_dump(), strict=True, extra="forbid")
