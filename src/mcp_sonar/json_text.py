from __future__ import annotations

import json
from typing import Any


def parse_json_value(text: str, structured: Any = None) -> tuple[bool, Any]:
    """Parse a JSON response, preferring MCP's structured payload when present."""
    if isinstance(structured, (dict, list)):
        return True, structured
    try:
        return True, json.loads(text)
    except json.JSONDecodeError:
        return False, None


def json_path_value(data: Any, path: str) -> tuple[bool, Any]:
    """Resolve dot-separated object keys and numeric list indexes."""
    if not path:
        return False, None
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdecimal():
            index = int(part)
            if index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def last_json_object(text: str) -> dict[str, Any]:
    """Return the last valid JSON object in text.

    Log lines and model replies often contain an earlier brace. The object
    that finishes the payload is the one callers want.
    """
    decoder = json.JSONDecoder()
    found: dict[str, Any] | None = None
    found_end = -1
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        # Prefer the object that finishes latest. That is the last top-level
        # object, not a nested one inside it.
        if isinstance(value, dict) and end > found_end:
            found = value
            found_end = end
    if found is None:
        raise ValueError("text did not contain a JSON object")
    return found
