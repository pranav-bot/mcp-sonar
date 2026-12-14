from __future__ import annotations

from typing import Any

from mcp_sonar.core.types import ToolOutcome
from mcp_sonar.json_text import json_path_value, parse_json_value


def check_not_error(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.text[:200]
    return True, "ok"


def check_expect_error(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    if outcome.is_error:
        return True, "error as expected"
    return False, "expected failure but call succeeded"


def check_error_prefix(
    outcome: ToolOutcome,
    *,
    prefix: str,
    **_kwargs: Any,
) -> tuple[bool, str]:
    if not outcome.is_error:
        return False, "expected tool error"
    expected = prefix.rstrip(":") + ":"
    message = (outcome.error_message or outcome.text).strip()
    if message.startswith(expected) or f": {expected}" in message:
        return True, f"error starts with {expected}"
    return False, f"expected error prefix {expected!r}: {message[:200]}"


def check_list_tools_nonempty(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.text[:200]
    lines = [line.strip() for line in outcome.text.splitlines() if line.strip()]
    if lines:
        return True, f"{len(lines)} tools"
    return False, "empty tool list"


def check_contains_text(outcome: ToolOutcome, *, text: str, **_kwargs: Any) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.text[:200] or "tool error"
    if text.lower() in outcome.text.lower():
        return True, f"found '{text}'"
    return False, f"'{text}' not in response"


def _check_structured_gate(outcome: ToolOutcome) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.error_message or outcome.text[:200]
    structured = outcome.structured if isinstance(outcome.structured, dict) else None
    if structured and "summary" in structured:
        return bool(structured.get("gate_passed")), str(structured["summary"])
    if structured and "gate_passed" in structured:
        score = structured.get("overall_score", 0)
        passed = bool(structured["gate_passed"])
        return passed, f"score {score:.1f} gate {'pass' if passed else 'FAIL'}"
    return check_not_error(outcome)


def check_lens_gate(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    return _check_structured_gate(outcome)


def check_eval_flow_gate(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    return _check_structured_gate(outcome)


def check_load_gate(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    return _check_structured_gate(outcome)


def check_context_gate(outcome: ToolOutcome, **_kwargs: Any) -> tuple[bool, str]:
    return _check_structured_gate(outcome)


def check_json_path_exists(outcome: ToolOutcome, *, path: str, **_kwargs: Any) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.error_message or outcome.text[:200] or "tool error"
    parsed, data = parse_json_value(outcome.text, outcome.structured)
    if not parsed:
        return False, "response is not JSON"
    exists, _value = json_path_value(data, path)
    return (True, f"path ok: {path}") if exists else (False, f"path missing: {path}")


def check_json_path_equals(
    outcome: ToolOutcome,
    *,
    path: str,
    value: Any,
    **_kwargs: Any,
) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.error_message or outcome.text[:200] or "tool error"
    parsed, data = parse_json_value(outcome.text, outcome.structured)
    if not parsed:
        return False, "response is not JSON"
    exists, actual = json_path_value(data, path)
    if not exists:
        return False, f"path missing: {path}"
    if actual != value:
        return False, f"value at {path} was {actual!r}, expected {value!r}"
    return True, f"value at {path} matched"


def check_json_path_contains(
    outcome: ToolOutcome,
    *,
    path: str,
    value: Any,
    **_kwargs: Any,
) -> tuple[bool, str]:
    if outcome.is_error:
        return False, outcome.error_message or outcome.text[:200] or "tool error"
    parsed, data = parse_json_value(outcome.text, outcome.structured)
    if not parsed:
        return False, "response is not JSON"
    exists, values = json_path_value(data, path)
    if not exists:
        return False, f"path missing: {path}"
    if not isinstance(values, list):
        return False, f"path is not an array: {path}"
    if value not in values:
        return False, f"{value!r} not in array at {path}"
    return True, f"value found in array at {path}"


CHECKS: dict[str, Any] = {
    "not_error": check_not_error,
    "expect_error": check_expect_error,
    "error_prefix": check_error_prefix,
    "list_tools_nonempty": check_list_tools_nonempty,
    "contains_text": check_contains_text,
    "json_path_exists": check_json_path_exists,
    "json_path_equals": check_json_path_equals,
    "json_path_contains": check_json_path_contains,
}


def get_check(name: str) -> Any:
    if name not in CHECKS:
        known = ", ".join(sorted(CHECKS))
        raise KeyError(f"Unknown check '{name}'. Known: {known}")
    return CHECKS[name]
