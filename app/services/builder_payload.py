"""Chuyển profile thành body JSON của Builder; không gọi mạng."""

import json
import re

from app.clients.llm import LLMError
from app.config import Settings
from app.schemas.builder import BuilderAgentPayload, NativeSkillsBuilderPayload
from app.schemas.profile import AgentProfile
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import CreationFeedback
from app.services.builder_model_catalog import BuilderModelCatalog


class BuilderPayloadError(LLMError):
    pass


def build_builder_payload(
    profile: AgentProfile, requirements: ParsedRequirements,
    feedback: CreationFeedback, settings: Settings,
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
            return str(variable.value) if isinstance(variable.value, str) else json.dumps(variable.value, ensure_ascii=False)

        instructions = re.sub(
            r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})", substitute, profile.instructions,
        )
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
                    "Giá trị đã xác định: " + json.dumps(variable.value, ensure_ascii=False) + "."
                ) for name, variable in profile.variables.items()
            ))
        if requirements.constraints:
            sections.append("RÀNG BUỘC\n" + "\n".join(f"- {item}" for item in requirements.constraints))
        sections.append(
            "KẾT QUẢ CẦN TRẢ\n" + profile.agent_output.description
            + "\nYêu cầu nghiệp vụ: " + requirements.expected_output
        )
        data = {
            "name": profile.name, "description": profile.description,
            "instructions": "\n\n".join(sections),
            "provider": profile.provider, "model": profile.model, "model_parameters": {},
            "tools": [item.name for item in profile.tools],
            "conversation_starters": profile.conversation_starters or ["Hãy hướng dẫn tôi bắt đầu."],
        }
        if settings.builder_skills_mode == "native":
            return NativeSkillsBuilderPayload.model_validate({
                **data, "skills": [item.name for item in profile.skills or []],
            }, strict=True)
        return BuilderAgentPayload.model_validate(data, strict=True)
    except ValueError:
        raise BuilderPayloadError("Profile chưa đáp ứng hợp đồng xuất payload Builder.") from None
