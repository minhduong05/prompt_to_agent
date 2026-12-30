"""Luồng prompt -> yêu cầu -> lựa chọn -> feedback -> profile."""

import asyncio
from uuid import uuid4

from app.clients.llm import LLMClient, create_llm_client
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import AssistantMessage, ConversationProfileResponse, CreateProfileResponse, CreationFeedback
from app.services.builder_payload import build_builder_payload
from app.services.conversation_store import ConversationState, ConversationStore
from app.services.creation_feedback import build_creation_feedback
from app.services.profile_generator import ProfileGenerator
from app.services.requirement_parser import RequirementParser
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector
from app.trace import trace_event, traced_stage


class ProfileCreationService:
    def __init__(
        self, retriever: ResourceRetriever,
        client: LLMClient | None = None, settings: Settings | None = None,
    ):
        self.settings = settings or Settings.from_env()
        self.client = client if client is not None else create_llm_client(self.settings)
        self.retriever = retriever
        self.conversations = ConversationStore(self.settings.conversation_db_path)
        self.parser = RequirementParser(self.client, self.settings)
        self.selector = ResourceSelector(self.client, self.settings)
        self.generator = ProfileGenerator(self.client, self.settings)

    async def create_from_turn(
        self, request: ConversationTurnRequest, *, request_key: str | None = None,
    ) -> ConversationProfileResponse:
        """Xử lý một lượt và chỉ lưu khi toàn bộ phản hồi đã hợp lệ.

        request_key nhận diện lần gửi lại của client. owner là mã nội bộ của
        lần xử lý hiện tại, để lượt cũ không thể giải phóng chỗ của lượt mới.
        """
        owner = uuid4().hex
        cfg = self.settings
        ttl = cfg.parser_timeout_seconds + cfg.selector_timeout_seconds + cfg.profile_timeout_seconds + 60
        reservation = asyncio.create_task(asyncio.to_thread(
            self.conversations.reserve, request.conversation_id, owner, ttl, request.message, request_key,
        ))
        try:
            cached = await asyncio.shield(reservation)
        except asyncio.CancelledError:
            # to_thread có thể vẫn đặt chỗ sau khi client hủy request.
            try:
                await reservation
            finally:
                await asyncio.to_thread(self.conversations.release, request.conversation_id, owner)
            raise
        if cached is not None:
            trace_event("turn.replayed", revision=cached.revision)
            return cached
        try:
            return await self._process_turn(request, owner, request_key)
        except BaseException:
            await asyncio.shield(asyncio.to_thread(self.conversations.release, request.conversation_id, owner))
            raise

    async def _process_turn(
        self, request: ConversationTurnRequest, owner: str, request_key: str | None,
    ) -> ConversationProfileResponse:
        trace_event("turn.received", conversation_id=request.conversation_id, message_chars=len(request.message))
        with traced_stage("conversation.load"):
            previous = await asyncio.to_thread(
                self.conversations.load, request.conversation_id,
                max_history_chars=self.settings.parser_max_input_chars,
            )
            trace_event("snapshot", revision=previous.revision if previous else 0,
                        history_messages=len(previous.history) if previous else 0)
        with traced_stage("requirements.parse"):
            requirements = await self.parser.parse_turn(
                request.message,
                previous.requirements if previous else None,
                previous.assistant_message if previous else None,
                history=previous.history if previous else (),
                history_truncated=previous.history_truncated if previous else False,
            )
            trace_event("requirements", tasks=len(requirements.tasks),
                        missing_information=len(requirements.missing_information))
        revision = previous.revision + 1 if previous else 1
        # Hỏi ngay khi thiếu lựa chọn thiết kế. Dữ liệu runtime sẽ do agent hỏi sau.
        if requirements.missing_information:
            trace_event("turn.ask_clarification")
            question = requirements.missing_information[0].question
            response = ConversationProfileResponse(
                conversation_id=request.conversation_id, revision=revision,
                request_id=uuid4().hex, status="needs_clarification", profile=None,
                assistant_message=AssistantMessage(content=question),
                creation_feedback=CreationFeedback(
                    can_build=False, missing_information=requirements.missing_information,
                    user_message=question,
                ),
            )
        else:
            result = await self._build(requirements, request.message)
            feedback = result.creation_feedback
            response = ConversationProfileResponse(
                **result.model_dump(), conversation_id=request.conversation_id, revision=revision,
                assistant_message=None if feedback.can_build else AssistantMessage(content=feedback.user_message),
            )
        with traced_stage("conversation.save"):
            reply = response.assistant_message.content if response.assistant_message else None
            await asyncio.to_thread(
                self.conversations.save, request.conversation_id, ConversationState(revision, requirements, reply),
                user_message=request.message, assistant_reply=reply, owner=owner,
                request_key=request_key, response=response,
            )
        trace_event("turn.result", revision=revision, request_id=response.request_id, status=response.status,
                    profile=response.profile is not None, payload=response.builder_payload is not None)
        return response

    async def _build(self, requirements: ParsedRequirements, message: str) -> CreateProfileResponse:
        with traced_stage("catalog.retrieve"):
            if self.settings.builder_skills_mode == "native":
                catalog = await self.retriever.retrieve(include_skills=True)
            else:
                catalog = await self.retriever.retrieve(include_skills=False)
            trace_event("catalog", tools=len(catalog.tools), skills=len(catalog.skills))
        with traced_stage("resources.select"):
            result = await self.selector.select(requirements, catalog)
            trace_event("selection", tools=len(result.tools), skills=len(result.skills),
                        unknown=sum(row.status == "unknown" for row in result.selection.task_coverage))
        # Tính can_build từ bằng chứng của selector trước khi yêu cầu LLM viết profile.
        # Nhánh bị chặn vẫn có thể có bản nháp để giải thích cho người dùng.
        with traced_stage("feedback.build"):
            feedback = build_creation_feedback(requirements, result, catalog)
            trace_event("feedback", status=feedback.status, can_build=feedback.can_build,
                        missing_capabilities=len(feedback.missing_capabilities))
        catalog_names = {tool.name for tool in catalog.tools}
        with traced_stage("profile.generate"):
            profile = await self.generator.generate(
                message, requirements, result, feedback, catalog_names=catalog_names,
            )
            trace_event("profile", provider=profile.provider, model=profile.model)
        with traced_stage("payload.build"):
            payload = build_builder_payload(
                profile, requirements, feedback, self.settings, catalog_names=catalog_names,
            )
            trace_event("payload", available=payload is not None)
        return CreateProfileResponse(
            request_id=uuid4().hex, status=feedback.status,
            profile=profile, creation_feedback=feedback,
            builder_payload=payload,
        )
