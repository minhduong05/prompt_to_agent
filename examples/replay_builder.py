"""Phát lại các response LLM đã lưu qua HTTP vào Builder tạm, không gọi LLM."""

import argparse
import json
import socket
import tempfile
import threading
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from app.config import Settings
from app.schemas.responses import ConversationProfileResponse
from examples.evaluate_profiles import CASES, HARD_CASES
from examples.fake_builder import builder_router


@contextmanager
def local_builder():
    with tempfile.TemporaryDirectory() as directory, socket.socket() as sock:
        app = FastAPI()
        for mode in ("default", "native", "catalog"):
            settings = Settings(builder_model_mode="catalog" if mode == "catalog" else "default",
                                builder_skills_mode="native" if mode == "native" else "none")
            app.include_router(builder_router(settings, Path(directory) / f"{mode}.db", mock=True),
                               prefix="/" + mode)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.025)
            else:
                raise RuntimeError("Không mở được Builder thử nghiệm.")
            yield port
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def request(port, method, path, expected, data=None, headers=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=json.dumps(data).encode() if data is not None else None,
                     headers={"X-Lab-Session": "test-replay", "Content-Type": "application/json", **(headers or {})})
        response = conn.getresponse()
        body = response.read()
        if response.status != expected:
            raise AssertionError(f"{method} {path} trả {response.status}, dự kiến {expected}")
        return json.loads(body) if body else None
    finally:
        conn.close()


def replay(port, mode, response):
    path = "/" + mode + "/api/agents"
    if response.status != "ready":
        if response.builder_payload is not None:
            raise AssertionError("Có payload khi chưa ready")
        request(port, "POST", path, 422, response.model_dump(mode="json"))
        return "blocked"
    body = response.builder_payload.model_dump(mode="json")
    key = {"Idempotency-Key": response.request_id}
    created = request(port, "POST", path, 201, body, key)
    obj = path + "/" + created["id"]
    duplicate = request(port, "POST", path, 200, body, key)
    if created != duplicate or request(port, "GET", obj, 200)["payload"] != body:
        raise AssertionError("Sai nội dung lưu hoặc tạo trùng")
    trial = request(port, "POST", obj + "/runs", 200, {"message": "Thử nghiệm cục bộ"})
    if not trial["simulated"] or trial["status"] != "ok":
        raise AssertionError("Không chạy được với catalog giả")
    if body["tools"]:
        fault = request(port, "POST", obj + "/runs", 200, {"message": "Thử lỗi", "fail_tool": body["tools"][0]})
        if fault["status"] != "error" or "xlsx" in fault:
            raise AssertionError("Không dừng khi tool lỗi")
    request(port, "DELETE", obj, 204, headers={"If-Match": "1"})
    request(port, "GET", obj, 404)
    return "created"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directories", type=Path, nargs="+")
    args = cli.parse_args()
    totals = {"created": 0, "blocked": 0, "error": 0}
    with local_builder() as port:
        for folder in args.directories:
            rows = [json.loads(line) for line in (folder / "summary.jsonl").read_text(encoding="utf8").splitlines()]
            by_name = {c.name: c for c in CASES + HARD_CASES}
            for row in rows:
                case = by_name[row["case"]]
                if row["status"] == "error":
                    totals["error"] += 1
                    continue
                response = ConversationProfileResponse.model_validate_json((folder / (case.name + ".json")).read_bytes())
                totals[replay(port, case.mode, response)] += 1
            print(folder.name, len(rows), "lượt đã ghi nhận")
    print(json.dumps(totals))


if __name__ == "__main__":
    main()
