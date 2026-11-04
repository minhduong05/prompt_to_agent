"""Đọc JSON từ LLM; dùng chung cho parser và selector."""

import json


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON có key bị lặp.")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError("JSON không được chứa NaN hoặc Infinity.")


def _validate_strings(value) -> None:
    if isinstance(value, str) and not value.strip():
        raise ValueError("Không được dùng chuỗi rỗng hoặc chỉ chứa khoảng trắng.")
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_strings(key)
            _validate_strings(item)
    elif isinstance(value, list):
        for item in value:
            _validate_strings(item)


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
    _validate_strings(data)
    return data
