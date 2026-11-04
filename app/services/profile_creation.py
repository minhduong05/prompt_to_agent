"""Luồng prompt -> yêu cầu -> lựa chọn -> feedback -> profile."""

from uuid import uuid4

from app.clients.llm import LLMClient, create_llm_client
from app.config import Settings
from app.schemas.requests import CreateProfileRequest
from app.schemas.responses import CreateProfileResponse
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

    async def create(self, prompt: str) -> CreateProfileResponse:
        request = CreateProfileRequest(prompt=prompt)
        requirements = await self.parser.parse(request.prompt)
        catalog = await self.retriever.retrieve()
        result = await self.selector.select(requirements, catalog)
        feedback = build_creation_feedback(requirements, result, catalog)
        profile = await self.generator.generate(request.prompt, requirements, result, feedback)
        return CreateProfileResponse(
            request_id=uuid4().hex, status=feedback.status,
            profile=profile, creation_feedback=feedback,
        )
