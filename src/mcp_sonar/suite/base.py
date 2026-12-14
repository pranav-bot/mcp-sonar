from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from mcp_sonar.core.types import ToolOutcome
from mcp_sonar.json_text import json_path_value, parse_json_value

FunctionalCheck = Callable[[ToolOutcome], tuple[bool, str]]
BindingFactory = Callable[[], tuple[str, dict[str, Any]]]


@dataclass(frozen=True)
class ScenarioStep:
    id: str
    description: str
    bindings: dict[str, BindingFactory]
    check: FunctionalCheck
    skip_for_bindings: frozenset[str] = frozenset()


@dataclass(frozen=True)
class OutputReference:
    scenario_id: str
    path: str


@dataclass
class Suite(ABC):
    @property
    @abstractmethod
    def id(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def description(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def steps(self) -> list[ScenarioStep]:
        raise NotImplementedError

    def supported_bindings(self) -> set[str]:
        bindings: set[str] = set()
        for step in self.steps():
            bindings.update(step.bindings)
        return bindings


@dataclass
class ResolvedStep:
    step: ScenarioStep
    tool_name: str
    arguments: dict[str, Any]
    skipped: bool = False
    skip_reason: str | None = None


def resolve_step(step: ScenarioStep, binding: str) -> ResolvedStep:
    if binding in step.skip_for_bindings:
        return ResolvedStep(
            step=step,
            tool_name="",
            arguments={},
            skipped=True,
            skip_reason=f"not applicable for binding {binding}",
        )
    if binding not in step.bindings:
        return ResolvedStep(
            step=step,
            tool_name="",
            arguments={},
            skipped=True,
            skip_reason=f"no binding '{binding}' in scenario",
        )
    tool_name, arguments = step.bindings[binding]()
    return ResolvedStep(step=step, tool_name=tool_name, arguments=arguments)


def resolve_output_references(
    value: Any,
    outcomes: dict[str, ToolOutcome],
) -> Any:
    if isinstance(value, OutputReference):
        outcome = outcomes.get(value.scenario_id)
        if outcome is None:
            raise ValueError(f"scenario output is unavailable: {value.scenario_id}")
        if outcome.is_error:
            raise ValueError(f"referenced scenario failed: {value.scenario_id}")
        parsed, data = parse_json_value(outcome.text, outcome.structured)
        if not parsed:
            raise ValueError(f"referenced scenario did not return JSON: {value.scenario_id}")
        found, resolved = json_path_value(data, value.path)
        if not found:
            raise ValueError(
                f"referenced JSON path not found: {value.scenario_id}.{value.path}"
            )
        return resolved
    if isinstance(value, dict):
        return {key: resolve_output_references(item, outcomes) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_output_references(item, outcomes) for item in value]
    return value
