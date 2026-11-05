"""Luồng prompt -> yêu cầu -> lựa chọn -> feedback -> profile."""

from uuid import uuid4

from app.clients.llm import LLMClient, create_llm_client
from app.config import Settings
from app.schemas.requests import ClarificationAnswer, CreateProfileRequest
from app.schemas.responses import CreateProfileResponse
from app.schemas.selection import CatalogSnapshot
from app.services.builder_payload import build_builder_payload
from app.services.creation_feedback import build_creation_feedback
from app.services.profile_generator import ProfileGenerator
from app.services.requirement_parser import RequirementParser
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector


class ProfileCreationService:
    def __init__(
        self, retriever: ResourceRetriever,
        client: LLMClient | None = None, settings: Settings | None = None,
    ):
        self.settings = settings or Settings.from_env()
        self.client = client if client is not None else create_llm_client(self.settings)
        self.retriever = retriever
        self.parser = RequirementParser(self.client, self.settings)
        self.selector = ResourceSelector(self.client, self.settings)
        self.generator = ProfileGenerator(self.client, self.settings)

    async def create(
        self, prompt: str, clarifications: list[ClarificationAnswer] | None = None,
    ) -> CreateProfileResponse:
        request = CreateProfileRequest(prompt=prompt, clarifications=clarifications or [])
        requirements = await self.parser.parse(request.prompt, request.clarifications)
        catalog = await self.retriever.retrieve(
            include_skills=self.settings.builder_skills_mode == "native",
        )
        if self.settings.builder_skills_mode == "none":
            # Skill chưa được Builder hỗ trợ: không dùng để chứng minh task covered.
            catalog = CatalogSnapshot(tools=catalog.tools, skills=[])
        result = await self.selector.select(requirements, catalog)
        feedback = build_creation_feedback(requirements, result, catalog)
        profile = await self.generator.generate(
            request.prompt, requirements, result, feedback, request.clarifications,
        )
        payload = build_builder_payload(profile, requirements, feedback, self.settings)
        return CreateProfileResponse(
            request_id=uuid4().hex, status=feedback.status,
            profile=profile, creation_feedback=feedback,
            builder_payload=payload,
        )
