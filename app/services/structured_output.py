"""Đọc JSON từ LLM; dùng chung cho parser và selector."""

import json
import math


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON có key bị lặp.")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError("JSON không được chứa NaN hoặc Infinity.")


def _validate_values(value) -> None:
    # 1e999 là cú pháp JSON hợp lệ nhưng float của Python có thể tràn thành infinity.
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Giá trị số vượt phạm vi hữu hạn.")
    if isinstance(value, str):
        value.encode("utf-8")
        if not value.strip():
            raise ValueError("Không được dùng chuỗi rỗng hoặc chỉ chứa khoảng trắng.")
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_values(key)
            _validate_values(item)
    elif isinstance(value, list):
        for item in value:
            _validate_values(item)


def load_json_object(content: str) -> dict:
    if not isinstance(content, str) or len(content) > 80_000:
        raise ValueError("Kết quả LLM không hợp lệ hoặc quá dài.")
    text = content.strip()
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].lower() in {"```", "```json"} and lines[-1] == "```":
        text = "\n".join(lines[1:-1])
    data = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    if not isinstance(data, dict):
        raise ValueError("Kết quả phải là một JSON object.")
    _validate_values(data)
    return data
