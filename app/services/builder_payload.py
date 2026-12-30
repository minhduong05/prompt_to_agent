"""Chuyển profile thành body JSON của Builder; không gọi mạng."""

import json
import re

from app.clients.llm import LLMError
from app.config import Settings
from app.schemas.builder import BuilderAgentPayload, NativeSkillsBuilderPayload
from app.schemas.profile import PLACEHOLDER_PATTERN, AgentProfile
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreationFeedback
from app.services.builder_model_catalog import BuilderModelCatalog
from app.services.intent_checks import check_instructions


class BuilderPayloadError(LLMError):
    pass


def build_builder_payload(
    profile: AgentProfile, requirements: ParsedRequirements,
    feedback: CreationFeedback, settings: Settings, *, catalog_names: set[str] | None = None,
) -> NativeSkillsBuilderPayload | BuilderAgentPayload | None:
    """Chỉ xuất payload khi đủ điều kiện, với đúng các trường của Builder."""
    feedback = CreationFeedback.model_validate(feedback.model_dump(), strict=True)
    if not feedback.can_build:
        return None
    try:
        profile = AgentProfile.model_validate(profile.model_dump(), strict=True, extra="forbid")
        BuilderModelCatalog.load().validate_choice(
            profile.provider, profile.model,
            mode=settings.builder_model_mode, settings=settings,
        )
        if settings.builder_skills_mode == "none" and profile.skills:
            raise ValueError("Chưa bật tích hợp skill; không được gửi profile dựa vào skill.")

        def substitute(match: re.Match) -> str:
            variable = profile.variables.get(match.group(1))
            if variable is None or variable.value is None:
                raise ValueError("Không được xuất placeholder chưa có giá trị sang Builder.")
            if isinstance(variable.value, str):
                return variable.value
            return json.dumps(variable.value, ensure_ascii=False, allow_nan=False)

        # Kiểm tra lại sau khi thay biến vì giá trị được chèn có thể chứa tên tool.
        instructions = PLACEHOLDER_PATTERN.sub(substitute, profile.instructions)
        if catalog_names:
            check_instructions(instructions, profile.tools, catalog_names)
        sections = [instructions, "ĐẦU VÀO KHI CHẠY\n" + profile.agent_input.description]
        if requirements.runtime_inputs:
            sections.append("\n".join(
                f"- {item.key}: {item.description} "
                f"({'bắt buộc; hỏi người dùng nếu chưa có' if item.required else 'tùy chọn'})."
                for item in requirements.runtime_inputs
            ))
        if profile.variables:
            sections.append("CẤU HÌNH NGHIỆP VỤ\n" + "\n".join(
                f"- {name}: {variable.description}. " + (
                    "Chưa có giá trị; hỏi người dùng khi chạy nếu cần, không tự suy đoán."
                    if variable.value is None else
                    "Giá trị đã xác định: " + json.dumps(variable.value, ensure_ascii=False, allow_nan=False) + "."
                ) for name, variable in profile.variables.items()
            ))
        if requirements.constraints:
            sections.append("RÀNG BUỘC\n" + "\n".join(f"- {item}" for item in requirements.constraints))
        sections.append(
            "KẾT QUẢ CẦN TRẢ\n" + profile.agent_output.description
            + "\nYêu cầu nghiệp vụ: " + requirements.expected_output
        )
        compiled = "\n\n".join(sections)
        if PLACEHOLDER_PATTERN.search(compiled):
            raise ValueError("Chỉ dẫn cuối cùng còn placeholder chưa xác định.")
        data = {
            "name": profile.name, "description": profile.description,
            "instructions": compiled,
            # Builder dùng tham số mặc định (giao diện MyGenie để Model Parameters mặc định).
            "provider": profile.provider, "model": profile.model, "model_parameters": {},
            "tools": list(profile.tools),
            "conversation_starters": profile.conversation_starters or ["Hãy hướng dẫn tôi bắt đầu."],
        }
        if settings.builder_skills_mode == "native":
            return NativeSkillsBuilderPayload.model_validate({
                **data, "skills": list(profile.skills or []),
            }, strict=True)
        return BuilderAgentPayload.model_validate(data, strict=True)
    except ValueError:
        raise BuilderPayloadError("Profile chưa đáp ứng hợp đồng xuất payload Builder.") from None
