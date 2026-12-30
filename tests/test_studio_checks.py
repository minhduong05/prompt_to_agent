"""Kiểm tra liên kết giữa phần đánh giá, adapter Builder và dữ liệu mẫu."""

import asyncio
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from pydantic import ValidationError

from app.clients.catalog import CatalogError
from app.clients.llm import ChatCompletionsClient, ChatMessage, LLMConfigurationError, LLMConnectionError
from app.clients.mock_catalog import MockSkillhub, MockToolCatalog, create_mock_catalogs
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.schemas.responses import ConversationProfileResponse
from app.schemas.selection import ResourceSelection
from app.services.conversation_store import ConversationStore, ConversationStoreError
from app.services.requirement_parser import RequirementParser, RequirementParsingError
from app.services.resource_retriever import ResourceRetriever
from examples.builder_payload_demo import DemoLLM, PROMPT
from examples.evaluate_profiles import Case, assess, evaluate
from examples.replay_builder import local_builder, replay
from examples.selection_demo import main as selection_demo
from examples.stress_studio import stress


class StudioChecks(unittest.IsolatedAsyncioTestCase):
    def test_stress_never_posts_when_mock_native_is_unconfirmed(self):
        for config in ({"mock": False, "native": True}, {"mock": True, "native": False},
                       {"mock": "false", "native": True}, {}):
            with self.subTest(config=config), patch("examples.stress_studio.request", return_value=config) as call:
                with self.assertRaises(RuntimeError):
                    stress(8765, sessions=1, workers=1)
                call.assert_called_once_with(8765, "GET", "/api/lab/catalog", 200)

    async def test_evaluate_offline_and_replay_through_local_http(self):
        cases = [Case("ask", PROMPT, status="needs_clarification", conversation="demo"),
                 Case("confirm", "CRM nội bộ", "crm.revenue.read report.export.xlsx", conversation="demo")]
        with (
            TemporaryDirectory() as temp,
            patch("examples.evaluate_profiles.Settings.from_env", return_value=Settings()),
            patch("examples.evaluate_profiles.MeteredClient", return_value=DemoLLM()) as client,
            redirect_stdout(io.StringIO()),
        ):
            client.return_value.used = 0
            out = Path(temp) / "result"
            self.assertTrue(await evaluate(cases, out, 10, pause=0.001))
            replies = [ConversationProfileResponse.model_validate_json((out / (case.name + ".json")).read_bytes())
                       for case in cases]
            def check_http():
                with local_builder() as port:
                    return [replay(port, "default", response) for response in replies]
            self.assertEqual(await asyncio.to_thread(check_http), ["blocked", "created"])
            snapshot = await ResourceRetriever(*create_mock_catalogs()).retrieve()
            bad = Case("wrong", "Thử", "email.send")
            self.assertCountEqual(assess(bad, replies[1], snapshot),
                                  ["missing:email.send", "extra:read_crm_revenue", "extra:export_excel"])
            self.assertIn("status", assess(bad, replies[0], snapshot))
            self.assertIn("payload", assess(bad, replies[0], snapshot))
            self.assertIn("skill", assess(Case("native", "Thử"), replies[1], snapshot))
            self.assertIn("optional-warning", assess(Case("optional", "Thử"), replies[1], snapshot))

    async def test_selection_demo_offline(self):
        with redirect_stdout(io.StringIO()) as output:
            await selection_demo()
        selection = json.loads(output.getvalue())["result"]["selection"]
        self.assertEqual(selection["selected_tools"], ["read_crm_revenue", "export_excel"])
        self.assertEqual(selection["selected_skills"], ["monthly_revenue_analysis"])

    def test_invalid_settings_are_rejected(self):
        for key, value in [
            ("builder_model_mode", "any"), ("llm_api_style", "unknown"), ("selector_max_repairs", 10),
            ("selector_max_input_chars", 999), ("profile_max_repairs", 9), ("profile_max_input_chars", 1),
            ("llm_max_retries", 9), ("builder_default_model", "no-provider"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                Settings(**{key: value})
        with patch.dict(os.environ, {"PTA_LLM_JSON_MODE": "maybe"}, clear=True), patch("app.config.load_dotenv"):
            with self.assertRaises(ValueError):
                Settings.from_env()

    def test_unrecognized_catalog_and_damaged_store(self):
        with self.assertRaises(CatalogError):
            create_mock_catalogs("bad")
        with TemporaryDirectory() as tmp, self.assertRaises(ConversationStoreError):
            ConversationStore(Path(tmp)).load("demo")

    async def test_invalid_mock_metadata_rejected_for_both_sources(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text('[{"name":"abc","availability":"broken"}]', encoding="utf8")
            for loader in (MockToolCatalog(path).list_tools, MockSkillhub(path).list_skills):
                with self.assertRaises(CatalogError):
                    await loader()

    def test_duplicate_names_and_wrong_skill_refs(self):
        row = dict(task_id="one", reason="Test", status="covered")
        for changes in (
            {"selected_tools": ["duplicate"]*2}, {"selected_skills": ["duplicate"]*2},
            {"task_coverage": [row, row]}, {"task_coverage": [{**row, "skill_names": ["missing"]}]},
        ):
            with self.assertRaises(ValidationError):
                ResourceSelection.model_validate({"selected_tools": [], "selected_skills": [],
                                                  "task_coverage": [row], **changes})

    def test_empty_or_duplicate_requirements_do_not_pass(self):
        task = {"id": "a", "description": "Thử", "required_capabilities": ["text.qa"]}
        for fields in ({"tasks": []}, {"tasks": [task, task]},
                       {"tasks": [task], "runtime_inputs": [{"key": "x", "description": "Thử"}]*2}):
            with self.assertRaises(ValidationError):
                ParsedRequirements.model_validate({"goal": "Thử", "expected_output": "Văn bản", **fields})

    async def test_parser_overlong_output_must_be_repaired(self):
        class Client:
            async def generate(self, messages):
                return json.dumps({"goal": "x"*17000, "expected_output": "OK",
                                   "tasks": [{"id": "a", "description": "Thử", "required_capabilities": ["text.qa"]}]})
        with self.assertRaises(RequirementParsingError):
            await RequirementParser(Client(), Settings(parser_max_repairs=1)).parse_turn("Thử")

    async def test_transport_error_is_technical_and_no_secrets_are_exposed(self):
        with self.assertRaises(LLMConfigurationError):
            ChatCompletionsClient(Settings(llm_api_style="chat_completions"))
        client = ChatCompletionsClient(Settings(llm_api_style="chat_completions", llm_endpoint="http://localhost/test",
                                              llm_api_key="fake_key", llm_model="fake", llm_json_mode=True,
                                              llm_max_retries=0))
        with self.assertRaises(ValueError):
            await client.generate([])
        with patch("app.clients.llm.build_opener") as opener:
            opener.return_value.open.side_effect = URLError("fake_key")
            with self.assertRaises(LLMConnectionError) as error:
                await client.generate([ChatMessage("user", "Thử")])
            self.assertTrue(error.exception.retryable)
            self.assertNotIn("fake_key", str(error.exception))
            sent = json.loads(opener.return_value.open.call_args.args[0].data)
            self.assertEqual(sent["response_format"], {"type": "json_object"})
