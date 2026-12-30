"""Hạn mức thử nghiệm và cách xử lý lỗi tạm thời. Không kết nối LLM thật."""

import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from app.clients.llm import ChatCompletionsClient, ChatMessage, LLMConnectionError, LLMResponseError, _NoRedirect, _retry_after
from app.config import Settings
from app.trace import RequestTrace, current_trace
from examples.evaluate_profiles import CASES, Case, evaluate


def settings():
    return Settings(llm_api_style="chat_completions", llm_model="fixture",
                    llm_endpoint="http://localhost/chat", llm_max_retries=2)


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_response_or_refusal_does_not_retry(self):
        client = ChatCompletionsClient(settings())
        refused = b'{"choices":[{"message":{"refusal":"declined","content":"ignored"}}]}'
        trace = RequestTrace(id="test")
        token = current_trace.set(trace)
        self.addCleanup(current_trace.reset, token)
        with patch("app.clients.llm.build_opener") as factory:
            for raw in (refused, b"[" * 5000 + b"]" * 5000):
                factory.return_value.open.return_value.__enter__.return_value.read.return_value = raw
                with self.assertRaises(LLMResponseError):
                    await client.generate([ChatMessage("user", "Test")])
            self.assertEqual(trace.llm_attempts, 2)

    def test_redirect_is_refused(self):
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 307, "", {}, "http://localhost/other"))

    async def test_429_uses_longer_delay_and_retry_after_header(self):
        client = ChatCompletionsClient(settings())
        errors = [HTTPError("http://localhost", 429, "limit", headers, io.BytesIO())
                  for headers in ({}, {"Retry-After": "13"})]
        raw = json.dumps({"choices": [{"message": {"content": "valid"}}]}).encode()
        with patch("app.clients.llm.build_opener") as factory, patch("app.clients.llm.asyncio.sleep") as sleep:
            success = factory.return_value.open.return_value
            success.__enter__.return_value.read.return_value = raw
            factory.return_value.open.side_effect = [*errors, success]
            result = await client.generate([ChatMessage("user", "Test")])
        self.assertEqual(result, "valid")
        self.assertEqual([c.args[0] for c in sleep.await_args_list], [5, 13])

    async def test_does_not_retry_early_when_retry_after_exceeds_timeout(self):
        client = ChatCompletionsClient(settings())
        error = HTTPError("http://localhost", 503, "busy", {"Retry-After": "180"}, io.BytesIO())
        with patch("app.clients.llm.build_opener") as factory, patch("app.clients.llm.asyncio.sleep") as sleep:
            factory.return_value.open.side_effect = error
            with self.assertRaises(LLMConnectionError) as caught:
                await client.generate([ChatMessage("user", "Test")])
            self.assertEqual(caught.exception.status, 503)
            self.assertEqual(factory.return_value.open.call_count, 1)
            sleep.assert_not_awaited()

    def test_retry_dates_and_malformed_headers(self):
        future = datetime.now(timezone.utc) + timedelta(seconds=120)
        self.assertAlmostEqual(_retry_after(format_datetime(future, usegmt=True)), 120, delta=2)
        for invalid in (None, "", "-5", "not-a-date", "Mon, 01 Jan 2001 10:00:00 GMT"):
            self.assertEqual(_retry_after(invalid), 0)

    async def test_http_transport_limit_and_malformed_json(self):
        from app.clients.llm import LLMResponseError
        client = ChatCompletionsClient(settings())
        with patch("app.clients.llm.build_opener") as factory:
            for raw in (b"x"*2000001, b"{", b'{"choices":[{"message":{"content":" "}}]}'):
                factory.return_value.open.return_value.__enter__.return_value.read.return_value = raw
                with self.assertRaises(LLMResponseError):
                    await client.generate([ChatMessage("user", "test")])

    async def test_eval_budget_includes_retries(self):
        with (
            TemporaryDirectory() as directory,
            patch("examples.evaluate_profiles.Settings.from_env", return_value=settings()),
            patch("app.clients.llm.ChatCompletionsClient._send",
                  side_effect=LLMConnectionError("busy", retryable=True, status=429)) as send,
            patch("app.clients.llm.asyncio.sleep"),
            redirect_stdout(io.StringIO()),
        ):
            out = Path(directory) / "reports"
            ok = await evaluate(CASES[:3], out, 2)
            self.assertFalse(ok)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(len((out / "summary.jsonl").read_text(encoding="utf8").splitlines()), 1)

    async def test_eval_stops_after_three_connection_failures(self):
        with (
            TemporaryDirectory() as directory,
            patch("examples.evaluate_profiles.Settings.from_env", return_value=settings()),
            patch("app.clients.llm.ChatCompletionsClient._send",
                  side_effect=LLMConnectionError("sensitive-upstream", status=503)) as send,
            redirect_stdout(io.StringIO()),
        ):
            out = Path(directory) / "reports"
            self.assertFalse(await evaluate(CASES[:5], out, 20))
            self.assertEqual(send.call_count, 3)
            log = (out / "summary.jsonl").read_text(encoding="utf8")
            self.assertNotIn("sensitive-upstream", log)
            self.assertEqual([json.loads(line)["upstream"] for line in log.splitlines()], [503]*3)

    def test_cases_have_unique_names_and_modes(self):
        self.assertEqual(len(set(item.name for item in CASES)), len(CASES))
        self.assertEqual(set(item.mode for item in CASES), {"default", "native", "catalog"})
        self.assertTrue(all(isinstance(item, Case) and item.prompt.strip() for item in CASES))
