"""Kiểm tra parser và HTTP adapter bằng giả lập; không gọi LLM thật."""

import asyncio
import io
import json
import os
import re
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from app.clients.llm import (
    ChatCompletionsClient,
    ChatMessage,
    LLMConfigurationError,
    LLMConnectionError,
    LLMResponseError,
    create_llm_client,
)
from app.config import Settings
from app.services.requirement_parser import RequirementParser, RequirementParsingError


def setUpModule():
    # Không nạp key hoặc cấu hình cá nhân khi chạy unit test.
    dotenv_patch = patch("app.config.load_dotenv", return_value=False)
    dotenv_patch.start()
    unittest.addModuleCleanup(dotenv_patch.stop)
    clean_environment = {name: value for name, value in os.environ.items() if not name.startswith("PTA_")}
    env_patch = patch.dict(os.environ, clean_environment, clear=True)
    env_patch.start()
    unittest.addModuleCleanup(env_patch.stop)


def requirements_data():
    return {
        "goal": "Lập báo cáo doanh thu",
        "tasks": [{"id": "read", "description": "Đọc doanh thu CRM", "required": True,
                   "required_capabilities": ["crm.revenue.read"]}],
        "runtime_inputs": [{"key": "period", "description": "Khoảng thời gian báo cáo", "required": True}],
        "expected_output": "Báo cáo doanh thu",
        "constraints": ["Không sửa dữ liệu CRM"],
        "missing_information": [{"task_id": "read", "field": "crm_system",
                                 "reason": "Chưa xác định CRM", "question": "Bạn muốn dùng CRM nào?"}],
    }


class FakeClient:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    async def generate(self, messages):
        self.calls.append(list(messages))
        return next(self.responses)


class ParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_excel_capability_aliases_match_catalog_without_duplicates(self):
        data = requirements_data()
        data["tasks"][0]["required_capabilities"] = [
            "file.excel.export", "report.export.xlsx", "file.export.excel", "crm.revenue.read",
        ]
        client = FakeClient(json.dumps(data))
        result = await RequirementParser(client=client).parse_turn("Xuất Excel")
        self.assertEqual(result.tasks[0].required_capabilities, ["report.export.xlsx", "crm.revenue.read"])

    def test_external_capability_overrides_false_flag_but_text_tasks_stay_local(self):
        for cap, external in (("communication.zalo_oa.send", True), ("mail.send", True),
                              ("text.qa", False), ("text.summarize", False),
                              ("revenue.monthly.aggregate", False)):
            with self.subTest(cap=cap):
                data = requirements_data()
                data["tasks"][0].update(required_capabilities=[cap], requires_external_resources=False)
                req = RequirementParser._parse_content(json.dumps(data))
                self.assertEqual(req.tasks[0].requires_external_resources, external)

    async def test_valid_response_preserves_runtime_inputs_and_clarification(self):
        client = FakeClient(json.dumps(requirements_data()))
        result = await RequirementParser(client=client).parse_turn("Tạo agent báo cáo")
        self.assertEqual(result.runtime_inputs[0].key, "period")
        self.assertEqual(result.missing_information[0].field, "crm_system")
        self.assertNotIn("missing_capabilities", result.model_dump())
        self.assertNotIn("{{schema}}", client.calls[0][0].content)

    async def test_shared_system_and_stage_prompt_are_sent_as_system_message(self):
        prompt = "Yêu cầu gốc cần được giữ riêng"
        client = FakeClient(json.dumps(requirements_data()))
        await RequirementParser(client=client).parse_turn(prompt)
        messages = client.calls[0]
        self.assertEqual(messages[0].role, "system")
        self.assertIn("Listing 9", messages[0].content)
        self.assertIn("GIAI ĐOẠN: PHÂN TÍCH YÊU CẦU", messages[0].content)
        self.assertIn('"ParsedRequirements"', messages[0].content)
        self.assertEqual(messages[1].role, "user")
        self.assertEqual(json.loads(messages[1].content), {
            "message": prompt, "history": [], "previous_requirements": None,
            "previous_assistant_message": None,
        })

    def test_requirement_prompt_examples_match_current_schema(self):
        path = Path(__file__).resolve().parents[1] / "app" / "prompts" / "requirements.md"
        examples = re.findall(r"```json\n(.*?)\n```", path.read_text(encoding="utf-8"), flags=re.S)
        self.assertEqual(len(examples), 2)
        parsed = [RequirementParser._parse_content(example) for example in examples]
        self.assertTrue(parsed[0].missing_information)
        self.assertFalse(parsed[1].missing_information)
        self.assertTrue(parsed[1].runtime_inputs)

    async def test_invalid_json_is_repaired_with_original_request(self):
        client = FakeClient("not JSON", json.dumps(requirements_data()))
        await RequirementParser(client=client).parse_turn("Original request")
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(client.calls[1][1], client.calls[0][1])
        self.assertEqual(client.calls[1][-2].role, "assistant")

    async def test_semantic_validation_error_triggers_repair(self):
        invalid = requirements_data()
        invalid["missing_information"][0]["task_id"] = "unknown"
        client = FakeClient(json.dumps(invalid), json.dumps(requirements_data()))
        await RequirementParser(client=client).parse_turn("Demo")
        errors = json.loads(client.calls[1][-1].content.split("Lỗi: ", 1)[1])
        self.assertIn("unknown", errors[0]["message"])

    async def test_history_budget_accounts_for_escaping_whole_turns_and_repairs(self):
        req = RequirementParser._parse_content(json.dumps(requirements_data()))
        history = tuple(
            item for i in range(12)
            for item in (ChatMessage("user", str(i) + '"' * 2000), ChatMessage("assistant", "CRM nào?"))
        )
        client = FakeClient("!" * 6000, req.model_dump_json())
        parser = RequirementParser(client, Settings(parser_max_input_chars=30000))
        await parser.parse_turn("dùng CRM A", req, "CRM nào?", history=history)
        self.assertEqual(len(client.calls), 2)
        for messages in client.calls:
            self.assertLessEqual(sum(len(m.content) for m in messages), 30000)
            payload = json.loads(messages[1].content)
            self.assertTrue(payload["history_truncated"])
            self.assertEqual(payload["previous_requirements"], req.model_dump())
            self.assertEqual(payload["previous_assistant_message"], "CRM nào?")
            self.assertEqual(payload["message"], "dùng CRM A")
            kept = payload["history"]
            self.assertTrue(kept)
            self.assertEqual(len(kept) % 2, 0)
            self.assertEqual([x["content"] for x in kept], [m.content for m in history[-len(kept):]])

    async def test_current_request_is_never_silently_clipped(self):
        client = FakeClient()
        parser = RequirementParser(client, Settings(parser_max_input_chars=1000))
        with self.assertRaises(RequirementParsingError):
            await parser.parse_turn("a" * 12000)
        self.assertFalse(client.calls)

    async def test_oversized_repair_never_exceeds_input_limit(self):
        client = FakeClient("!" * 80000, json.dumps(requirements_data()))
        parser = RequirementParser(client, Settings(parser_max_input_chars=30000))
        await parser.parse_turn("Đọc CRM")
        self.assertEqual(len(client.calls), 2)
        self.assertLessEqual(sum(len(m.content) for m in client.calls[1]), 30000)
        self.assertIn("Đọc CRM", client.calls[1][1].content)

    async def test_repair_budget_is_bounded(self):
        client = FakeClient("bad", "bad", "bad")
        with self.assertRaises(RequirementParsingError):
            await RequirementParser(client=client).parse_turn("Demo")
        self.assertEqual(len(client.calls), 3)

    async def test_network_failure_is_not_a_business_result_or_repair(self):
        class BrokenClient:
            async def generate(self, messages):
                raise LLMConnectionError("Unavailable")

        with self.assertRaises(LLMConnectionError):
            await RequirementParser(client=BrokenClient()).parse_turn("Demo")

    async def test_total_timeout(self):
        class SlowClient:
            async def generate(self, messages):
                await asyncio.Event().wait()

        with self.assertRaises(RequirementParsingError):
            await RequirementParser(client=SlowClient(), settings=Settings(parser_timeout_seconds=0.01)).parse_turn("Demo")

    def test_forbidden_fields_and_wrong_types_are_rejected(self):
        for change in [
            {"missing_capabilities": []},
            {"goal": "   "},
            {"tasks": [{**requirements_data()["tasks"][0], "required": "true"}]},
            {"tasks": [{**requirements_data()["tasks"][0], "tool_id": "invented"}]},
            {"tasks": [{**requirements_data()["tasks"][0], "required_capabilities": [""]}]},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                RequirementParser._parse_content(json.dumps({**requirements_data(), **change}))

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaises(ValueError):
            RequirementParser._parse_content('{"goal":"a","goal":"b"}')

    def test_code_fence_is_accepted_but_extra_prose_is_rejected(self):
        content = json.dumps(requirements_data())
        RequirementParser._parse_content(f"```json\n{content}\n```")
        with self.assertRaises(ValueError):
            RequirementParser._parse_content("Explanation: " + content)


class ClientTests(unittest.IsolatedAsyncioTestCase):
    def settings(self):
        return Settings(llm_api_style="chat_completions", llm_endpoint="http://localhost:9000/chat",
                        llm_model="chosen-later", llm_api_key="test-secret", llm_max_retries=0)

    def test_unconfigured_client_does_not_choose_provider(self):
        with self.assertRaises(LLMConfigurationError):
            create_llm_client(Settings())
        self.assertNotIn("test-secret", repr(self.settings()))

    async def test_http_payload_and_content_extraction(self):
        raw = json.dumps({"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}).encode()
        client = ChatCompletionsClient(self.settings())
        with patch("app.clients.llm.build_opener") as factory:
            factory.return_value.open.return_value.__enter__.return_value.read.return_value = raw
            result = await client.generate([ChatMessage("user", "Hello")])
            request = factory.return_value.open.call_args.args[0]
            payload = json.loads(request.data)
            self.assertEqual(payload["model"], "chosen-later")
            self.assertEqual(payload["messages"][0]["content"], "Hello")
            self.assertNotIn("response_format", payload)
            self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
            self.assertEqual(result, "{}")

    async def test_auth_error_is_not_retried_or_leaked(self):
        client = ChatCompletionsClient(replace(self.settings(), llm_max_retries=1))
        error = HTTPError("http://localhost", 401, "test-secret", {}, io.BytesIO(b"test-secret"))
        with patch("app.clients.llm.build_opener") as factory:
            factory.return_value.open.side_effect = error
            with self.assertRaises(LLMConnectionError) as caught:
                await client.generate([ChatMessage("user", "Hello")])
            self.assertFalse(caught.exception.retryable)
            self.assertNotIn("test-secret", str(caught.exception))
            self.assertEqual(factory.return_value.open.call_count, 1)

    async def test_retryable_error_then_success(self):
        client = ChatCompletionsClient(replace(self.settings(), llm_max_retries=1))
        with patch.object(client, "_send", side_effect=[LLMConnectionError("retry", retryable=True), "{}"]), patch("app.clients.llm.asyncio.sleep"):
            self.assertEqual(await client.generate([ChatMessage("user", "Hello")]), "{}")

    async def test_repeated_503_stops_at_retry_limit(self):
        client = ChatCompletionsClient(replace(self.settings(), llm_max_retries=2))
        error = HTTPError("http://localhost", 503, "unavailable", {}, io.BytesIO(b"unavailable"))
        with patch("app.clients.llm.build_opener") as factory, patch("app.clients.llm.asyncio.sleep") as sleep:
            factory.return_value.open.side_effect = error
            with self.assertRaises(LLMConnectionError):
                await client.generate([ChatMessage("user", "Hello")])
            self.assertEqual(factory.return_value.open.call_count, 3)
            self.assertEqual(sleep.await_count, 2)

    async def test_incomplete_or_malformed_provider_response(self):
        for data in [{"choices": [{"message": "invalid"}]},
                     {"choices": [{"message": {"content": "partial"}, "finish_reason": "length"}]},
                     {"choices": []}]:
            with self.subTest(data=data), patch("app.clients.llm.build_opener") as factory:
                factory.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(data).encode()
                with self.assertRaises(LLMResponseError):
                    await ChatCompletionsClient(self.settings()).generate([ChatMessage("user", "Hello")])


class ConfigTests(unittest.TestCase):
    def test_resource_counts_are_unlimited_by_default(self):
        self.assertIsNone(Settings().max_tools)
        self.assertIsNone(Settings().max_skills)
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(Settings.from_env().max_tools)
            self.assertIsNone(Settings.from_env().max_skills)

    def test_optional_resource_limits_from_environment(self):
        for value in ("", "none", "unlimited"):
            with self.subTest(value=value), patch.dict(
                "os.environ", {"PTA_MAX_TOOLS": value, "PTA_MAX_SKILLS": value}, clear=True
            ):
                self.assertIsNone(Settings.from_env().max_tools)
                self.assertIsNone(Settings.from_env().max_skills)
        with patch.dict("os.environ", {"PTA_MAX_TOOLS": "0", "PTA_MAX_SKILLS": "25"}, clear=True):
            self.assertEqual(Settings.from_env().max_tools, 0)
            self.assertEqual(Settings.from_env().max_skills, 25)

    def test_parser_budget_from_env(self):
        with patch.dict("os.environ", {"PTA_PARSER_MAX_INPUT_CHARS": "75000"}, clear=True):
            self.assertEqual(Settings.from_env().parser_max_input_chars, 75000)
        for limit in (999, 1000001):
            with self.assertRaises(ValueError):
                Settings(parser_max_input_chars=limit)

    def test_environment_config(self):
        with patch.dict("os.environ", {"PTA_LLM_API_STYLE": "chat_completions", "PTA_LLM_MODEL": "my-model", "PTA_LLM_JSON_MODE": "true"}, clear=True):
            settings = Settings.from_env()
            self.assertEqual(settings.llm_model, "my-model")
            self.assertTrue(settings.llm_json_mode)

    def test_invalid_settings(self):
        for values in [{"llm_timeout_seconds": float("nan")}, {"parser_max_repairs": 4},
                       {"max_tools": -1}, {"llm_endpoint": "https://user:secret@host/chat"}]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                Settings(**values)
