"""Kiểm tra đồng thời trên Studio cục bộ ở chế độ --mock --native."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from time import perf_counter
from uuid import uuid4

from examples.builder_payload_demo import PROMPT
from examples.replay_builder import request


def scenario(port, index):
    start = perf_counter()
    owner = "load-" + uuid4().hex
    count = 0

    def send(path, expected, body=None, method="POST", **headers):
        nonlocal count
        count += 1
        return request(port, method, path, expected, body, {"X-Lab-Session": owner, **headers})

    prompts = (
        [PROMPT, "CRM nội bộ VietinBank"],
        ["Tạo trợ lý hỏi đáp tiếng Việt"],
        ["Gửi email nội bộ"],
        ["Gửi Zalo OA"],
    )[index % 4]
    for revision, prompt in enumerate(prompts, 1):
        turn = send("/v1/agent-profiles", 200, {"conversation_id": owner, "message": prompt})
        expected = "needs_clarification" if revision < len(prompts) else (
            "unsupported" if index % 4 == 3 else "ready"
        )
        if (turn["status"], turn["conversation_id"], turn["revision"]) != (expected, owner, revision):
            raise AssertionError(f"Sai trạng thái hoặc lẫn hội thoại {owner} ở lượt {revision}")
        if (turn["builder_payload"] is not None) != (expected == "ready"):
            raise AssertionError("Payload không khớp trạng thái")

    if turn["status"] == "unsupported":
        send("/api/agents", 422, turn)
    else:
        payload = turn["builder_payload"]
        tools = (["read_crm_revenue", "export_excel"], [], ["send_email"])[index % 4]
        if payload["tools"] != tools or (index % 4 == 2 and payload["skills"] != ["email-usage"]):
            raise AssertionError(f"Chọn sai tài nguyên cho phiên {owner}")
        key = {"Idempotency-Key": owner}
        agent = send("/api/agents", 201, payload, **key)
        path = "/api/agents/" + agent["id"]
        try:
            duplicate = send("/api/agents", 200, payload, **key)
            if duplicate != agent or send(path, 200, method="GET")["payload"] != payload:
                raise AssertionError("Bản ghi bị trùng hoặc thay đổi")
            trial = send(path + "/runs", 200, {"message": "Chạy thử"})
            if trial["status"] != "ok" or not trial["simulated"] or bool(trial.get("xlsx")) != (index % 4 == 0):
                raise AssertionError("Kết quả chạy thử không đúng kịch bản")
        finally:
            send(path, 204, method="DELETE", **{"If-Match": "1"})
        send(path, 404, method="GET")
    return count, perf_counter() - start


def stress(port, sessions, workers):
    config = request(port, "GET", "/api/lab/catalog", 200)
    if config.get("mock") is not True or config.get("native") is not True:
        raise RuntimeError("Chỉ chạy trên Studio --mock --native.")
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda index: scenario(port, index), range(sessions)))
    counts, durations = zip(*results)
    return {
        "sessions": sessions, "http_requests": sum(counts), "workers": workers,
        "elapsed": round(perf_counter() - start, 3), "median_session_s": round(median(durations), 3),
        "max_session_s": round(max(durations), 3),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=8766)
    cli.add_argument("--sessions", type=int, default=48)
    cli.add_argument("--workers", type=int, default=8)
    args = cli.parse_args()
    if args.sessions < 1 or args.workers < 1:
        cli.error("Số phiên và số luồng phải lớn hơn 0.")
    print(json.dumps(stress(args.port, args.sessions, args.workers), indent=2))
