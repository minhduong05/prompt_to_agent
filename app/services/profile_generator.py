"""Sinh profile bằng LLM; tập tài nguyên và cặp model mặc định do server quyết định."""

import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.profile import PLACEHOLDER_PATTERN, AgentProfile, AgentVariable
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreationFeedback
from app.schemas.selection import SelectionResult
from app.services.builder_model_catalog import BuilderModelCatalog
from app.services.structured_output import load_json_object
from app.services.intent_checks import check_instructions
from app.trace import trace_event


class ProfileGenerationError(LLMError):
    """Không sinh được profile hợp lệ; không phải kết luận thiếu năng lực."""


def normalize_placeholders(instructions: str, variables: dict[str, AgentVariable]) -> tuple[str, int]:
    """Giữ {bien} khi biến có giá trị; còn lại (runtime input, biến null, tên lạ) bỏ ngoặc.

    Placeholder chưa có giá trị không thể thay khi xuất Builder; bỏ ngoặc giữ
    nguyên ý nghĩa câu chữ thay vì bắt LLM sửa lại cả profile.
    """
    unwrapped = 0

    def replace(match) -> str:
        nonlocal unwrapped
        variable = variables.get(match.group(1))
        if variable is not None and variable.value is not None:
            return match.group(0)
        unwrapped += 1
        return match.group(1)

    return PLACEHOLDER_PATTERN.sub(replace, instructions), unwrapped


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
        result: SelectionResult, feedback: CreationFeedback, *, catalog_names: set[str] | None = None,
    ) -> AgentProfile:
        # Snapshot độc lập cho toàn bộ các lượt sửa, không sửa dữ liệu đầu vào.
        requirements = ParsedRequirements.model_validate(requirements.model_dump(), strict=True)
        result = SelectionResult.model_validate(result.model_dump(), strict=True)
        feedback = CreationFeedback.model_validate(feedback.model_dump(), strict=True)
        native_skills = self.settings.builder_skills_mode == "native"
        if not native_skills and result.skills:
            raise ProfileGenerationError("Không được dùng skill khi Builder đang ở chế độ skills=none.")
        payload = json.dumps({
            "message": message,
            "requirements": requirements.model_dump(mode="json"),
            "selected_resources": {
                "tools": [item.model_dump(mode="json", exclude_none=True) for item in result.tools],
                "skills": [item.model_dump(mode="json", exclude_none=True) for item in result.skills]
                if native_skills else None,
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
                        data = load_json_object(content)
                        if self.settings.builder_model_mode == "default":
                            # Chế độ default chỉ có một cặp hợp lệ: server tự gắn, không bắt LLM sửa.
                            data["provider"], data["model"] = self.model_catalog.resolve_default(self.settings)
                        profile = AgentProfile.model_validate(data, strict=True, extra="forbid")
                        self.model_catalog.validate_choice(
                            profile.provider, profile.model,
                            mode=self.settings.builder_model_mode, settings=self.settings,
                        )
                        if feedback.can_build and catalog_names:
                            check_instructions(profile.instructions, [t.name for t in result.tools], catalog_names)
                        return self._verify(profile, requirements, result, feedback, self.settings.builder_skills_mode)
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
    def _verify(profile, requirements, result, feedback, skills_mode="none") -> AgentProfile:
        expected_tools = [item.name for item in result.tools]
        expected_skills = [item.name for item in result.skills]
        checks = [("tools", profile.tools, expected_tools)]
        if skills_mode == "native":
            checks.append(("skills", profile.skills or [], expected_skills))
        for field, actual, expected in checks:
            if len(actual) != len(set(actual)) or set(actual) != set(expected):
                if feedback.status == "unsupported":
                    # Catalog đã xác nhận thiếu năng lực. Giữ kết luận và bỏ chỉ dẫn
                    # mâu thuẫn trong bản dự thảo, không cấp tài nguyên do model tự thêm.
                    profile.instructions = "Chỉ xem trước. Cần điều chỉnh yêu cầu trước khi tạo agent."
                    profile.conversation_starters = []
                    trace_event("profile.draft_resources_discarded", field=field)
                    continue
                raise ValueError(
                    f"{field} phải là đúng danh sách tên server đã chọn, không thêm/bớt/trùng: {expected}."
                )
        # Thứ tự và tập tài nguyên luôn lấy theo server.
        profile.tools = expected_tools
        profile.skills = expected_skills if skills_mode == "native" else None
        profile.instructions, unwrapped = normalize_placeholders(profile.instructions, profile.variables)
        if unwrapped:
            trace_event("profile.placeholder_unwrapped", count=unwrapped)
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
