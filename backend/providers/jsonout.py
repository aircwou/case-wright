"""Reading a model's reply as JSON and checking it against the schema it was given.

Covers only the schema subset the pipeline uses: object, array, string, integer, boolean.
Problem messages name schema fields only, never reply content: they may be logged.
"""
import json
import re

_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def instruction(schema: dict) -> str:
    return ("Reply with one JSON object only, with no other text, matching this JSON Schema:\n"
            + json.dumps(schema, separators=(",", ":")))


def parse(text: str):
    """The first JSON object in the reply (models sometimes add reasoning or code fences)."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text or "").strip()
    text = _FENCE.sub("", text).strip()
    try:
        return json.loads(text, strict=False)
    except (json.JSONDecodeError, RecursionError):
        start = text.find("{")
        if start < 0:
            raise ValueError("not JSON")
        try:
            return json.JSONDecoder(strict=False).raw_decode(text, start)[0]
        except (json.JSONDecodeError, RecursionError):
            raise ValueError("not JSON")


def _check(value, schema: dict, path: str, problems: list[str]):
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            problems.append(f"{path} must be an object")
            return value
        out = {}
        for name, sub in schema.get("properties", {}).items():
            if name in value:
                out[name] = _check(value[name], sub, f"{path}.{name}", problems)
            elif name in schema.get("required", []):
                problems.append(f"{path}.{name} is missing")
        return out  # fields the schema doesn't have are dropped
    if kind == "array":
        if not isinstance(value, list):
            problems.append(f"{path} must be a list")
            return value
        return [_check(v, schema.get("items", {}), f"{path}[{i}]", problems) for i, v in enumerate(value)]
    if kind == "string":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        if not isinstance(value, str):
            problems.append(f"{path} must be a string")
    elif kind == "integer":
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if not isinstance(value, int) or isinstance(value, bool):
            problems.append(f"{path} must be a whole number")
    elif kind == "boolean":
        if not isinstance(value, bool):
            problems.append(f"{path} must be true or false")
    return value


def read(text: str, schema: dict) -> tuple[dict | None, list[str]]:
    """(data, []) when the reply matches, otherwise (None, problems)."""
    try:
        value = parse(text)
    except ValueError:
        return None, ["it was not valid JSON"]
    problems: list[str] = []
    value = _check(value, schema, "reply", problems)
    return (None, problems[:8]) if problems else (value, [])
