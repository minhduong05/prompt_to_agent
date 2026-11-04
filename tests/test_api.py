"""Kiểm tra endpoint mẫu hiện tại qua ASGI, không mở cổng mạng."""

import asyncio
import json
import unittest

from app.schemas.responses import CreateProfileResponse
from main import app


async def call_api(body, query=b""):
    messages = []

    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/v1/agent-profiles", "raw_path": b"/v1/agent-profiles",
        "query_string": query, "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "server": ("test", 80), "client": ("127.0.0.1", 1234),
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=3)
    status = next(message["status"] for message in messages if message["type"] == "http.response.start")
    data = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return status, json.loads(data)


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_demo_cases_return_profile_and_consistent_feedback(self):
        for case, expected in [("ready", "ready"), ("needs_clarification", "needs_clarification"),
                               ("unsupported", "unsupported"), ("both", "needs_clarification")]:
            with self.subTest(case=case):
                status, data = await call_api({"prompt": "Demo"}, f"demo_case={case}".encode())
                self.assertEqual(status, 200)
                result = CreateProfileResponse.model_validate(data)
                self.assertEqual(result.status, expected)
                self.assertEqual(result.creation_feedback.can_build, case == "ready")
                self.assertIsInstance(data["profile"]["tools"], list)
                if case == "both":
                    self.assertTrue(result.creation_feedback.missing_information)
                    self.assertTrue(result.creation_feedback.missing_capabilities)

    async def test_bad_input_is_rejected_before_processing(self):
        for body, query in [({}, b""), ({"prompt": "   "}, b""), ({"prompt": "Demo"}, b"demo_case=invalid")]:
            with self.subTest(body=body, query=query):
                status, _ = await call_api(body, query)
                self.assertEqual(status, 422)

    def test_openapi_documents_the_response_contract(self):
        response = app.openapi()["paths"]["/v1/agent-profiles"]["post"]["responses"]["200"]
        self.assertTrue(response["content"]["application/json"]["schema"]["$ref"].endswith("CreateProfileResponse"))
