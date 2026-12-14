from __future__ import annotations

import json

from mcp_sonar.checks.builtin import (
    check_contains_text,
    check_error_prefix,
    check_expect_error,
    check_json_path_contains,
    check_json_path_equals,
)
from mcp_sonar.core.types import ToolOutcome


def test_contains_text() -> None:
    outcome = ToolOutcome("t", {}, False, "hello world", 5)
    assert check_contains_text(outcome, text="world")[0]


def test_contains_text_fails_when_tool_errors() -> None:
    outcome = ToolOutcome("t", {}, True, "invalid message sonar-accuracy-probe", 20)
    passed, _message = check_contains_text(outcome, text="sonar-accuracy-probe")
    assert not passed


def test_expect_error_on_flag() -> None:
    outcome = ToolOutcome("t", {}, True, "bad", 3)
    assert check_expect_error(outcome)[0]


def test_expect_error_ignores_success_text() -> None:
    outcome = ToolOutcome("t", {}, False, "syntax highlighting is enabled", 20)
    assert not check_expect_error(outcome)[0]


def test_error_prefix_matches_mcp_wrapped_code() -> None:
    outcome = ToolOutcome(
        "t",
        {},
        True,
        "Error calling tool create_graph: ALREADY_EXISTS: graph already exists",
        64,
    )
    assert check_error_prefix(outcome, prefix="ALREADY_EXISTS")[0]
    assert not check_error_prefix(outcome, prefix="NOT_FOUND")[0]


def test_error_prefix_fails_for_successful_tool_outcome() -> None:
    outcome = ToolOutcome("t", {}, False, "NOT_FOUND: not an error result", 25)
    assert check_error_prefix(outcome, prefix="NOT_FOUND")[0] is False


def test_json_path_uses_structured_payload() -> None:
    from mcp_sonar.checks.builtin import check_json_path_exists

    outcome = ToolOutcome("t", {}, False, "ok", 2, structured={"id": 1})
    assert check_json_path_exists(outcome, path="id")[0]


def test_json_path_equals_matches_text_response() -> None:
    outcome = ToolOutcome("t", {}, False, '{"name":"episodic-ci"}', 24)
    assert check_json_path_equals(outcome, path="name", value="episodic-ci")[0]


def test_json_path_equals_reports_mismatch_and_missing_path() -> None:
    outcome = ToolOutcome("t", {}, False, '{"name":"other"}', 16)
    assert not check_json_path_equals(outcome, path="name", value="episodic-ci")[0]
    assert not check_json_path_equals(outcome, path="missing", value="episodic-ci")[0]


def test_json_path_equals_fails_on_invalid_json() -> None:
    outcome = ToolOutcome("t", {}, False, "not json", 8)
    passed, message = check_json_path_equals(outcome, path="name", value="graph")
    assert not passed
    assert message == "response is not JSON"


def test_json_path_contains_matches_array_values() -> None:
    outcome = ToolOutcome("t", {}, False, '{"graphs":["episodic-ci","other"]}', 38)
    assert check_json_path_contains(outcome, path="graphs", value="episodic-ci")[0]
    assert not check_json_path_contains(outcome, path="graphs", value="missing")[0]


def test_json_path_contains_requires_array_at_path() -> None:
    outcome = ToolOutcome("t", {}, False, '{"name":"episodic-ci"}', 24)
    passed, message = check_json_path_contains(outcome, path="name", value="episodic-ci")
    assert not passed
    assert message == "path is not an array: name"


def test_json_path_checks_fail_when_tool_errors() -> None:
    outcome = ToolOutcome("t", {}, True, '{"name":"episodic-ci"}', 24, error_message="tool failed")
    assert check_json_path_equals(outcome, path="name", value="episodic-ci") == (False, "tool failed")
