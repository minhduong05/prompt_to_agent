"""Agent Builder cục bộ, chỉ được gắn khi chạy Chat Lab. Không thực thi mã hay gọi dịch vụ ngoài."""

import base64
import hashlib
import json
import sqlite3
from asyncio import to_thread
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.services.intent_checks import check_instructions
from app.schemas.builder import BuilderAgentPayload, NativeSkillsBuilderPayload
from app.services.builder_model_catalog import BuilderModelCatalog
from app.services.resource_retriever import ResourceRetriever


Session = Annotated[str, Header(alias="X-Lab-Session", min_length=8, max_length=100)]
Payload = NativeSkillsBuilderPayload | BuilderAgentPayload
SAMPLE_SALES = [("2026-01", 125000000), ("2026-02", 98000000), ("2026-03", 146000000)]


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000)
    fail_tool: str | None = None


def sample_report() -> bytes:
    """Workbook chỉ chứa số liệu cố định của CRM giả, không nhúng tin nhắn người dùng."""
    data = BytesIO()
    ns = "http://schemas.openxmlformats.org"
    rel = ns + "/officeDocument/2006/relationships"
    sheet = ns + "/spreadsheetml/2006/main"
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml"

    def link(kind, target):
        return (f'<Relationships xmlns="{ns}/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{rel}/{kind}" Target="{target}"/></Relationships>')

    with ZipFile(data, "w", ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", f'<Types xmlns="{ns}/package/2006/content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>'
                      f'<Override PartName="/xl/workbook.xml" ContentType="{mime}.sheet.main+xml"/>'
                      f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{mime}.worksheet+xml"/></Types>')
        book.writestr("_rels/.rels", link("officeDocument", "xl/workbook.xml"))
        book.writestr("xl/_rels/workbook.xml.rels", link("worksheet", "worksheets/sheet1.xml"))
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{sheet}" xmlns:r="{rel}"><sheets>'
                      '<sheet name="CRM demo" sheetId="1" r:id="rId1"/></sheets></workbook>')
        rows = ['<row><c t="inlineStr"><is><t>Tháng</t></is></c><c t="inlineStr"><is><t>Doanh thu mẫu (VND)</t></is></c></row>']
        for month, amount in SAMPLE_SALES:
            rows.append(f'<row><c t="inlineStr"><is><t>{month}</t></is></c><c><v>{amount}</v></c></row>')
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{sheet}"><cols>'
                      '<col min="1" max="2" width="26" customWidth="1"/></cols><sheetData>'
                      + "".join(rows) + "</sheetData></worksheet>")
    return data.getvalue()


def simulate(payload: Payload, trial: Trial) -> dict:
    """Chạy kiểm tra kết nối giả theo danh sách tên, không diễn giải system prompt."""
    if trial.fail_tool is not None and trial.fail_tool not in payload.tools:
        raise HTTPException(422, "Tool gây lỗi phải nằm trong cấu hình agent.")
    result = {"simulated": True, "input": trial.message, "steps": [], "status": "ok", "output": ""}
    for skill in getattr(payload, "skills", []):
        result["steps"].append({"name": skill, "type": "skill", "status": "ok", "detail": "Đã tìm thấy skill mẫu."})
    if not payload.tools:
        result["steps"].append({"name": payload.model, "type": "model", "status": "ok",
                                "detail": "Kiểm tra cấu hình model, không gửi tin tới LLM."})
    for name in payload.tools:
        failed = name == trial.fail_tool
        detail = {
            "read_crm_revenue": "Đọc 3 dòng doanh thu mẫu trong quý I/2026.",
            "export_excel": "Kiểm tra đầu ra Excel.",
            "send_email": "Mô phỏng gửi thư. Không có email được gửi.",
            "email": "Kiểm tra dịch vụ thư giả lập.",
        }.get(name, "Tool có trong catalog mẫu. Chỉ kiểm tra liên kết.")
        result["steps"].append({"name": name, "type": "tool", "status": "error" if failed else "ok",
                                "detail": "Lỗi kết nối giả lập." if failed else detail})
        if failed:
            result.update(status="error", output=f"Dừng thử nghiệm tại {name}.")
            return result
    if "read_crm_revenue" in payload.tools and "export_excel" in payload.tools:
        result.update(output="Báo cáo mẫu quý I/2026 gồm 3 dòng, tổng 369.000.000 VND.",
                      xlsx=base64.b64encode(sample_report()).decode("ascii"))
    else:
        result["output"] = "Đã kiểm tra các thành phần cấu hình. Không thực hiện nghiệp vụ bên ngoài."
    return result


class AgentStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("""CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL, digest TEXT NOT NULL,
                    version INTEGER NOT NULL, body TEXT NOT NULL, UNIQUE(owner, request_key))""")
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "Không truy cập được kho agent mẫu.") from exc

    @staticmethod
    def decode(row):
        if row is None:
            raise HTTPException(404, "Không tìm thấy agent trong phiên này.")
        return {"id": row["id"], "version": row["version"], "payload": json.loads(row["body"])}

    def create(self, owner, key, payload):
        body = payload.model_dump_json()
        digest = hashlib.sha256(body.encode()).hexdigest()
        with self.connection() as db:
            created = db.execute(
                "INSERT INTO agents VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(owner, request_key) DO NOTHING",
                (uuid4().hex, owner, key, digest, body),
            ).rowcount
            row = db.execute("SELECT * FROM agents WHERE owner=? AND request_key=?", (owner, key)).fetchone()
            if row["digest"] != digest:
                raise HTTPException(409, "Mã yêu cầu đã được dùng cho cấu hình khác.")
            return self.decode(row), bool(created)

    def list_agents(self, owner):
        with self.connection() as db:
            return [self.decode(row) for row in db.execute(
                "SELECT * FROM agents WHERE owner=? ORDER BY rowid DESC", (owner,))]

    def get(self, owner, agent_id):
        with self.connection() as db:
            return self.decode(db.execute("SELECT * FROM agents WHERE owner=? AND id=?", (owner, agent_id)).fetchone())

    def change(self, owner, agent_id, version, payload=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.decode(db.execute("SELECT * FROM agents WHERE owner=? AND id=?", (owner, agent_id)).fetchone())
            if row["version"] != version:
                raise HTTPException(409, "Agent đã thay đổi. Hãy tải lại danh sách.")
            if payload is None:
                db.execute("DELETE FROM agents WHERE owner=? AND id=?", (owner, agent_id))
                return
            db.execute("UPDATE agents SET body=?,version=version+1 WHERE owner=? AND id=?",
                       (payload.model_dump_json(), owner, agent_id))
            return {"id": agent_id, "version": version + 1, "payload": payload.model_dump()}


def builder_router(settings: Settings, database: Path, *, mock: bool) -> APIRouter:
    router = APIRouter(tags=["Builder giả lập"])
    store = AgentStore(database)
    catalog = ResourceRetriever(*create_mock_catalogs(settings.catalog_profile))
    native = settings.builder_skills_mode == "native"

    async def validate(payload: Payload):
        if isinstance(payload, NativeSkillsBuilderPayload) != native:
            raise HTTPException(422, "Trường skills không phù hợp chế độ Builder.")
        if any(not text.strip() for text in [payload.name, payload.description, payload.instructions]):
            raise HTTPException(422, "Tên, mô tả và hướng dẫn phải có nội dung.")
        try:
            BuilderModelCatalog.load().validate_choice(payload.provider, payload.model,
                                                       mode=settings.builder_model_mode, settings=settings)
        except ValueError:
            raise HTTPException(422, "Provider hoặc model không hợp lệ.") from None
        snapshot = await catalog.retrieve(include_skills=native)
        try:
            check_instructions(payload.instructions, payload.tools, {tool.name for tool in snapshot.tools})
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        for field in ("tools", "skills"):
            names = getattr(payload, field, [])
            allowed = {item.name for item in getattr(snapshot, field) if item.availability == "available"}
            if len(names) != len(set(names)) or not set(names) <= allowed:
                raise HTTPException(422, f"Danh sách {field} bị trùng hoặc có tài nguyên không khả dụng.")

    @router.get("/api/lab/catalog")
    async def resources():
        snapshot = await catalog.retrieve(include_skills=True)
        return {"mock": mock, "profile": settings.catalog_profile, "native": native,
                "model": "Mô phỏng" if mock else settings.llm_model, **snapshot.model_dump(exclude_none=True)}

    @router.post("/api/agents", status_code=201)
    async def create(payload: Payload, owner: Session, response: Response,
                     key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)] = None):
        await validate(payload)
        agent, created = await to_thread(store.create, owner, key or uuid4().hex, payload)
        if not created:
            response.status_code = 200
        return agent

    @router.get("/api/agents")
    def library(owner: Session):
        return store.list_agents(owner)

    @router.get("/api/agents/{agent_id}")
    def get(agent_id: str, owner: Session):
        return store.get(owner, agent_id)

    @router.put("/api/agents/{agent_id}")
    async def update(agent_id: str, owner: Session, payload: Payload, version: Annotated[int, Header(alias="If-Match", ge=1)]):
        await validate(payload)
        return await to_thread(store.change, owner, agent_id, version, payload)

    @router.delete("/api/agents/{agent_id}", status_code=204)
    def remove(agent_id: str, owner: Session, version: Annotated[int, Header(alias="If-Match", ge=1)]):
        store.change(owner, agent_id, version)
        return Response(status_code=204)

    @router.post("/api/agents/{agent_id}/runs")
    async def run(agent_id: str, owner: Session, trial: Trial):
        row = await to_thread(store.get, owner, agent_id)
        try:
            payload = (NativeSkillsBuilderPayload if native else BuilderAgentPayload).model_validate(row["payload"])
        except ValidationError:
            raise HTTPException(422, "Cấu hình agent đã lưu không còn tương thích.") from None
        await validate(payload)
        return {"id": agent_id, "version": row["version"], **simulate(payload, trial)}

    return router
