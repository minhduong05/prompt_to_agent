"""Kiểm tra API Builder qua ASGI, SQLite tạm, không cần cài HTTP client ngoài."""

import asyncio
import base64
import json
import sqlite3
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from fastapi import FastAPI

from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.schemas.requests import ConversationTurnRequest
from app.services.profile_creation import ProfileCreationService
from app.services.resource_retriever import ResourceRetriever
from examples.builder_payload_demo import PROMPT
from examples.fake_builder import AgentStore, builder_router
from examples.run_chat_lab import LabDemoLLM


async def call(app, path="/api/agents", method="GET", data=None, owner="demo-session", **headers):
    raw = json.dumps(data).encode()
    messages = []
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            await asyncio.Event().wait()
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        messages.append(message)

    head = {"content-type": "application/json", **headers}
    if owner:
        head["x-lab-session"] = owner
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "path": path, "raw_path": path.encode(),
        "scheme": "http", "query_string": b"", "root_path": "",
        "headers": [(k.lower().encode(), str(v).encode()) for k, v in head.items()],
        "client": ("127.0.0.1", 1), "server": ("test", 80),
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=10)
    body = b"".join(m.get("body", b"") for m in messages)
    return messages[0]["status"], json.loads(body) if body else None


def setup_lab(path, **options):
    settings = Settings(conversation_db_path=path / "conversations.db", **options)
    app = FastAPI()
    app.include_router(builder_router(settings, path / "agents.db", mock=True))
    service = ProfileCreationService(ResourceRetriever(*create_mock_catalogs()), LabDemoLLM(), settings)
    return app, service


async def generate(service, message, cid="demo"):
    return await service.create_from_turn(ConversationTurnRequest(conversation_id=cid, message=message))


class BuilderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.app, self.service = setup_lab(self.path)
        self.first = await generate(self.service, PROMPT)
        self.ready = await generate(self.service, "CRM nội bộ")
        self.payload = self.ready.builder_payload.model_dump(mode="json")

    async def create(self, payload=None, **headers):
        return await call(self.app, method="POST", data=self.payload if payload is None else payload, **headers)

    async def test_catalog_is_the_same_as_the_service_fixture(self):
        code, data = await call(self.app, "/api/lab/catalog")
        self.assertEqual(code, 200)
        self.assertTrue(data["mock"])
        self.assertFalse(data["native"])
        self.assertEqual((len(data["tools"]), len(data["skills"])), (42, 28))
        self.assertFalse(any("key" in field or "endpoint" in field for field in data))
        actual = await self.service.retriever.retrieve()
        self.assertEqual(data["tools"], actual.model_dump(exclude_none=True)["tools"])

    async def test_valid_payload_roundtrip_survives_reopen(self):
        code, created = await self.create()
        self.assertEqual(code, 201)
        self.assertEqual(created["payload"], self.payload)
        self.assertEqual(created["version"], 1)
        reopened, _ = setup_lab(self.path)
        self.assertEqual(await call(reopened, "/api/agents/" + created["id"]), (200, created))
        self.assertEqual(await call(reopened), (200, [created]))

    async def test_no_agent_for_blocked_or_wrapped_response(self):
        result = await generate(self.service, "Gửi Zalo OA", "zalo")
        self.assertEqual(result.status, "unsupported")
        self.assertIsNone(self.first.builder_payload)
        self.assertIsNone(result.builder_payload)
        for data in (None, self.first.model_dump(), self.ready.model_dump(), result.model_dump()):
            self.assertEqual((await call(self.app, method="POST", data=data))[0], 422)
        self.assertEqual(await call(self.app), (200, []))

    async def test_invalid_contract_or_unknown_resources_never_persist(self):
        for change in (
            {"name": "   "}, {"description": "\n"}, {"instructions": " "},
            {"provider": "unknown"}, {"model": "invalid"}, {"skills": []},
            {"model_parameters": {"temperature": 0.5}}, {"role": "admin"},
            {"tools": ["read_crm_revenue", "read_crm_revenue"]}, {"tools": ["not_a_tool"]},
            {"conversation_starters": []}, {"conversation_starters": ["Test", "Test"]},
            {"conversation_starters": ["a", "b", "c", "d", "e"]},
        ):
            with self.subTest(change=change):
                self.assertEqual((await self.create({**self.payload, **change}))[0], 422)
        self.assertEqual(await call(self.app), (200, []))

    async def test_session_required_and_agents_partitioned(self):
        self.assertEqual((await call(self.app, owner=None))[0], 422)
        _, item = await self.create()
        route = "/api/agents/" + item["id"]
        other = {"owner": "other-session", "If-Match": 1}
        self.assertEqual(await call(self.app, owner="other-session"), (200, []))
        for path, method, data in ((route, "GET", None), (route, "PUT", self.payload),
                                   (route, "DELETE", None), (route + "/runs", "POST", {"message": "demo"})):
            self.assertEqual((await call(self.app, path, method, data, **other))[0], 404)
        self.assertEqual(await call(self.app, route), (200, item))

    async def test_concurrent_replay_creates_exactly_one_agent(self):
        headers = {"Idempotency-Key": "turn-123"}
        results = await asyncio.gather(*(self.create(**headers) for _ in range(10)))
        self.assertEqual(sorted(code for code, _ in results), [200]*9 + [201])
        self.assertEqual(len({data["id"] for _, data in results}), 1)
        self.assertEqual((await self.create({**self.payload, "name": "Khác"}, **headers))[0], 409)
        self.assertEqual(len((await call(self.app))[1]), 1)

    async def test_two_editors_use_optimistic_lock_then_delete(self):
        _, item = await self.create()
        route = "/api/agents/" + item["id"]
        async def edit(name):
            return await call(self.app, route, "PUT", {**self.payload, "name": name}, **{"If-Match": 1})
        self.assertEqual((await call(self.app, route, "PUT", self.payload))[0], 422)
        result = await asyncio.gather(edit("Agent A"), edit("Agent B"))
        self.assertEqual(sorted(code for code, _ in result), [200, 409])
        saved = next(value for code, value in result if code == 200)
        self.assertEqual(saved["version"], 2)
        self.assertEqual(await call(self.app, route), (200, saved))
        self.assertEqual((await call(self.app, route, "DELETE", **{"If-Match": 1}))[0], 409)
        self.assertEqual(await call(self.app, route, "DELETE", **{"If-Match": 2}), (204, None))
        self.assertEqual((await call(self.app, route))[0], 404)

    async def test_crm_trial_returns_valid_workbook_with_only_fixed_data(self):
        _, item = await self.create()
        code, run = await call(self.app, "/api/agents/" + item["id"] + "/runs", "POST", {"message": "Dữ liệu A"})
        self.assertEqual(code, 200)
        self.assertTrue(run["simulated"])
        self.assertEqual(run["status"], "ok")
        self.assertEqual([step["name"] for step in run["steps"]], self.payload["tools"])
        with ZipFile(BytesIO(base64.b64decode(run["xlsx"]))) as book:
            for filename in book.namelist():
                ElementTree.fromstring(book.read(filename))
            root = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(sum(int(cell.text) for cell in root.iterfind(".//{*}v")), 369000000)

    async def test_fault_stops_at_selected_tool_without_artifact(self):
        _, item = await self.create()
        route = "/api/agents/" + item["id"] + "/runs"
        for i, name in enumerate(self.payload["tools"]):
            code, result = await call(self.app, route, "POST", {"message": "Test", "fail_tool": name})
            self.assertEqual(code, 200)
            self.assertEqual(result["status"], "error")
            self.assertEqual(len(result["steps"]), i+1)
            self.assertNotIn("xlsx", result)
        for bad in ({"message": " "}, {"message": "a"*2001}, {"message": "demo", "fail_tool": "email"}):
            self.assertEqual((await call(self.app, route, "POST", bad))[0], 422)

    async def test_native_skill_mapping_and_mock_email(self):
        app, service = setup_lab(self.path, builder_skills_mode="native")
        result = await generate(service, "Gửi email nội bộ", "mail")
        payload = result.builder_payload.model_dump()
        self.assertEqual(payload["skills"], ["email-usage"])
        for skills in (["unknown"], ["email-usage"]*2):
            self.assertEqual((await call(app, method="POST", data={**payload, "skills": skills}))[0], 422)
        self.assertEqual((await call(app, method="POST", data=self.payload))[0], 422)
        code, item = await call(app, method="POST", data=payload)
        self.assertEqual(code, 201)
        code, run = await call(app, "/api/agents/" + item["id"] + "/runs", "POST", {"message": "Thử"})
        self.assertEqual([step["type"] for step in run["steps"]], ["skill", "tool"])
        self.assertIn("Không có email", run["steps"][1]["detail"])

    async def test_model_only_trial_never_calls_external_services(self):
        result = await generate(self.service, "Tạo trợ lý hỏi đáp tiếng Việt", "qa")
        _, item = await self.create(result.builder_payload.model_dump())
        with patch("app.clients.llm.ChatCompletionsClient._send", side_effect=AssertionError):
            _, run = await call(self.app, "/api/agents/" + item["id"] + "/runs", "POST", {"message": "Thử"})
        self.assertEqual([step["type"] for step in run["steps"]], ["model"])
        self.assertNotIn("xlsx", run)

    async def test_revalidate_model_and_tool_at_run_time(self):
        _, item = await self.create()
        route = "/api/agents/" + item["id"] + "/runs"
        restricted, _ = setup_lab(self.path, catalog_profile="mygenie")
        self.assertEqual((await call(restricted, route, "POST", {"message": "test"}))[0], 422)
        with closing(sqlite3.connect(self.path/"agents.db")) as db, db:
            db.execute("UPDATE agents SET body='{}'")
        self.assertEqual((await call(self.app, route, "POST", {"message": "test"}))[0], 422)

    async def test_unavailable_store_gives_controlled_error(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as error:
            AgentStore(self.path).list_agents("owner")
        self.assertEqual(error.exception.status_code, 503)
