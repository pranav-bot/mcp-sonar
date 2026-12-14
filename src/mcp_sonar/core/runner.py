from __future__ import annotations

import json
import time
from typing import Any

from mcp_sonar.core.stats import timing_stats_ms
from mcp_sonar.core.types import (
    CompareReport,
    CompareScenarioRow,
    ScenarioRunResult,
    SingleTargetReport,
    ToolOutcome,
)
from mcp_sonar.suite.base import ResolvedStep, resolve_output_references, resolve_step
from mcp_sonar.interactor.format import tool_definition_to_dict
from mcp_sonar.core.load_test import run_parallel_load
from mcp_sonar.suite.agentic_eval_flow import AGENTIC_MCPCHECKER_TOOL
from mcp_sonar.suite.load_context import (
    get_load_arguments,
    get_load_concurrency,
    get_load_min_success_rate,
    get_load_tool,
)
from mcp_sonar.suite.mcp_load import MCP_LOAD_PARALLEL_TOOL
from mcp_sonar.suite.mcp_context import CONTEXT_LLM_TOOL, CONTEXT_STATIC_TOOL
from mcp_sonar.suite.mcp_context_context import get_min_llm_score, get_token_budget
from mcp_sonar.suite.mcp_lens import LENS_LLM_TOOL, LENS_STATIC_TOOL
from mcp_sonar.suite.agentic_eval_context import get_eval_pack, get_eval_threshold, get_mcpchecker_bin
from mcp_sonar.suite.registry import Suite
from mcp_sonar.target import ConnectedTarget
from mcp_sonar.tool_result import outcome_from_exception

_lens_tool_cache: dict[str, list[dict]] = {}

_ONE_SHOT_SUITES = frozenset({"mcp-lens", "mcp-context", "agentic-mcp"})
_ONE_SHOT_TOOLS = frozenset(
    {
        AGENTIC_MCPCHECKER_TOOL,
        CONTEXT_STATIC_TOOL,
        CONTEXT_LLM_TOOL,
        LENS_STATIC_TOOL,
        LENS_LLM_TOOL,
    }
)


def _repeat_counts(suite_id: str, warmup: int, iterations: int) -> tuple[int, int]:
    """Lens, context, and agentic evals are one result, not a latency sample."""
    if suite_id in _ONE_SHOT_SUITES:
        return 0, 1
    if iterations < 1:
        raise ValueError("iterations must be at least 1")
    if warmup < 0:
        raise ValueError("warmup must be non-negative")
    return warmup, iterations


def _scenario_detail(outcome: Any, *, include_all_responses: bool) -> str | None:
    if outcome is None:
        return None
    text = (getattr(outcome, "text", None) or "").strip()
    if not text:
        return None
    tool_name = getattr(outcome, "tool_name", "")
    if (
        str(tool_name).startswith("__mcp_lens_")
        or str(tool_name).startswith("__mcp_context_")
        or tool_name in (AGENTIC_MCPCHECKER_TOOL, MCP_LOAD_PARALLEL_TOOL)
    ):
        return text
    if include_all_responses:
        return text
    return None


def clear_lens_tool_cache() -> None:
    _lens_tool_cache.clear()


async def _lens_tools_for_target(target: ConnectedTarget) -> list[dict]:
    from mcp_sonar.integrations.mcp_lens import tools_to_lens_dicts  # noqa: PLC0415

    if target.name not in _lens_tool_cache:
        definitions = await target.list_tool_definitions()
        _lens_tool_cache[target.name] = tools_to_lens_dicts(definitions)
    return _lens_tool_cache[target.name]


async def _invoke_agentic_eval(target: ConnectedTarget) -> Any:
    from mcp_sonar.core.types import ToolOutcome  # noqa: PLC0415
    from mcp_sonar.integrations.agentic_eval_flow.evaluate import evaluate_target  # noqa: PLC0415
    from mcp_sonar.integrations.agentic_eval_flow.runner import MCPCheckerNotFoundError  # noqa: PLC0415

    try:
        result = evaluate_target(
            target,
            eval_pack=get_eval_pack(),
            mcpchecker_bin=get_mcpchecker_bin(),
            threshold=get_eval_threshold(),
        )
    except MCPCheckerNotFoundError as exc:
        message = str(exc)
        return ToolOutcome(
            tool_name=AGENTIC_MCPCHECKER_TOOL,
            arguments={"engine": "mcpchecker"},
            is_error=True,
            text=message,
            payload_bytes=len(message.encode()),
            error_message=message,
        )

    return ToolOutcome(
        tool_name=AGENTIC_MCPCHECKER_TOOL,
        arguments={"engine": "mcpchecker"},
        is_error=not result.gate_passed,
        text=result.report_text,
        payload_bytes=len(result.report_text.encode()),
        structured={
            "gate_passed": result.gate_passed,
            "overall_score": result.overall_score,
            "summary": result.summary,
            "engine": "mcpchecker",
        },
        error_message=result.summary if not result.gate_passed else None,
    )


async def _invoke_mcp_lens(target: ConnectedTarget, mode: str) -> Any:
    from mcp_sonar.core.types import ToolOutcome  # noqa: PLC0415
    from mcp_sonar.integrations.mcp_lens.evaluate import LensNotInstalledError, evaluate_tools_async  # noqa: PLC0415

    try:
        tools = await _lens_tools_for_target(target)
        result = await evaluate_tools_async(tools, server_name=target.name, mode=mode)  # type: ignore[arg-type]
    except (LensNotInstalledError, RuntimeError) as exc:
        message = str(exc)
        return ToolOutcome(
            tool_name=f"__mcp_lens_{mode}__",
            arguments={"mode": mode},
            is_error=True,
            text=message,
            payload_bytes=len(message.encode()),
            error_message=message,
        )

    return ToolOutcome(
        tool_name=f"__mcp_lens_{mode}__",
        arguments={"mode": mode},
        is_error=not result.gate_passed,
        text=result.report_text,
        payload_bytes=len(result.report_text.encode()),
        structured={
            "gate_passed": result.gate_passed,
            "overall_score": result.overall_score,
            "summary": result.summary,
            "lens_mode": result.mode,
        },
        error_message=result.summary if not result.gate_passed else None,
    )


def _transport_fields(target: ConnectedTarget) -> dict[str, str]:
    return {
        "transport_kind": target.transport.kind,
        "transport_endpoint": target.transport.endpoint,
        "transport_label": target.transport.summary(),
    }


async def _invoke_mcp_context(target: ConnectedTarget, mode: str) -> Any:
    from mcp_sonar.core.types import ToolOutcome  # noqa: PLC0415
    from mcp_sonar.integrations.context_usage.evaluate import (  # noqa: PLC0415
        evaluate_llm_step,
        evaluate_static_step,
    )

    try:
        if mode == "static":
            result = await evaluate_static_step(target, token_budget=get_token_budget())
        else:
            result = await evaluate_llm_step(
                target,
                token_budget=get_token_budget(),
                min_llm_score=get_min_llm_score(),
            )
    except RuntimeError as exc:
        message = str(exc)
        return ToolOutcome(
            tool_name=f"__mcp_context_{mode}__",
            arguments={"mode": mode},
            is_error=True,
            text=message,
            payload_bytes=len(message.encode()),
            error_message=message,
        )

    return ToolOutcome(
        tool_name=f"__mcp_context_{mode}__",
        arguments={"mode": mode},
        is_error=not result.gate_passed,
        text=result.report_text,
        payload_bytes=len(result.report_text.encode()),
        structured={
            "gate_passed": result.gate_passed,
            "overall_score": result.overall_score,
            "summary": result.summary,
            "context_mode": result.mode,
        },
        error_message=result.summary if not result.gate_passed else None,
    )


async def _invoke_load_parallel(target: ConnectedTarget) -> Any:
    return await run_parallel_load(
        target.name,
        target.config,
        tool_name=get_load_tool(),
        arguments=get_load_arguments(),
        concurrency=get_load_concurrency(),
        min_success_rate=get_load_min_success_rate(),
    )


async def _invoke_resolved(target: ConnectedTarget, resolved: ResolvedStep) -> Any:
    if resolved.tool_name == MCP_LOAD_PARALLEL_TOOL:
        return await _invoke_load_parallel(target)
    if resolved.tool_name == AGENTIC_MCPCHECKER_TOOL:
        return await _invoke_agentic_eval(target)
    if resolved.tool_name == CONTEXT_STATIC_TOOL:
        return await _invoke_mcp_context(target, "static")
    if resolved.tool_name == CONTEXT_LLM_TOOL:
        return await _invoke_mcp_context(target, "llm")
    if resolved.tool_name == LENS_STATIC_TOOL:
        return await _invoke_mcp_lens(target, "static")
    if resolved.tool_name == LENS_LLM_TOOL:
        return await _invoke_mcp_lens(target, "llm")
    if resolved.tool_name == "__list_tool_definitions__":
        try:
            definitions = await target.list_tool_definitions()
        except Exception as exc:  # noqa: BLE001 — record discovery failures in the report
            return outcome_from_exception(resolved.tool_name, {}, exc)
        tool_definitions = {
            definition["name"]: definition
            for definition in (tool_definition_to_dict(tool) for tool in definitions)
        }
        payload = {
            "tools": sorted(tool_definitions),
            "definitions": tool_definitions,
        }
        text = json.dumps(payload, indent=2)
        return ToolOutcome(
            tool_name=resolved.tool_name,
            arguments={},
            is_error=False,
            text=text,
            payload_bytes=len(text.encode("utf-8")),
            structured=payload,
        )
    if resolved.tool_name == "__list_tools__":
        try:
            names = await target.list_tools()
        except Exception as exc:  # noqa: BLE001 — same as call_tool: record the failure
            return outcome_from_exception("__list_tools__", {}, exc)
        text = "\n".join(names)
        return ToolOutcome(
            tool_name="__list_tools__",
            arguments={},
            is_error=False,
            text=text,
            payload_bytes=len(text.encode("utf-8")),
        )
    return await target.call_tool(resolved.tool_name, resolved.arguments)


async def run_scenario_on_target(
    target: ConnectedTarget,
    suite: Suite,
    step_id: str,
    *,
    warmup: int,
    iterations: int,
    skip_functional: bool,
    include_all_responses: bool = False,
    prior_outcomes: dict[str, ToolOutcome] | None = None,
) -> ScenarioRunResult:
    step = next((s for s in suite.steps() if s.id == step_id), None)
    if step is None:
        raise KeyError(f"Unknown scenario {step_id} in suite {suite.id}")

    resolved = resolve_step(step, target.binding)
    if resolved.skipped:
        return ScenarioRunResult(
            scenario_id=step_id,
            target_name=target.name,
            binding=target.binding,
            **_transport_fields(target),
            functional_pass=True,
            functional_message=resolved.skip_reason or "skipped",
            timing=timing_stats_ms([]),
            success_rate=1.0,
            skipped=True,
            skip_reason=resolved.skip_reason,
        )

    if resolved.tool_name in _ONE_SHOT_TOOLS:
        warmup, iterations = 0, 1
    elif iterations < 1:
        raise ValueError("iterations must be at least 1")
    elif warmup < 0:
        raise ValueError("warmup must be non-negative")

    durations: list[float] = []
    successes = 0
    last_outcome = None

    resolution_error: ValueError | None = None
    try:
        resolved.arguments = resolve_output_references(
            resolved.arguments,
            prior_outcomes or {},
        )
    except ValueError as exc:
        resolution_error = exc

    total_runs = warmup + iterations
    for index in range(total_runs):
        start = time.perf_counter()
        if resolution_error is None:
            outcome = await _invoke_resolved(target, resolved)
        else:
            outcome = outcome_from_exception(resolved.tool_name, {}, resolution_error)
        elapsed = time.perf_counter() - start
        if index >= warmup:
            durations.append(elapsed)
            if not outcome.is_error:
                successes += 1
        last_outcome = outcome

    functional_pass = True
    functional_message = "skipped (perf only)"
    if not skip_functional and last_outcome is not None:
        functional_pass, functional_message = step.check(last_outcome)

    if prior_outcomes is not None and last_outcome is not None:
        prior_outcomes[step_id] = last_outcome

    measured = iterations
    return ScenarioRunResult(
        scenario_id=step_id,
        target_name=target.name,
        binding=target.binding,
        **_transport_fields(target),
        functional_pass=functional_pass,
        functional_message=functional_message,
        timing=timing_stats_ms(durations),
        success_rate=successes / measured,
        detail=_scenario_detail(last_outcome, include_all_responses=include_all_responses),
    )


async def run_suite_on_target(
    target: ConnectedTarget,
    suite: Suite,
    *,
    warmup: int,
    iterations: int,
    skip_functional: bool,
    include_all_responses: bool = False,
) -> SingleTargetReport:
    if suite.id == "mcp-lens":
        clear_lens_tool_cache()
    warmup, iterations = _repeat_counts(suite.id, warmup, iterations)
    report = SingleTargetReport(
        suite_id=suite.id,
        target_name=target.name,
        target_label=target.label,
        binding=target.binding,
        transport_kind=target.transport.kind,
        transport_endpoint=target.transport.endpoint,
        warmup=warmup,
        iterations=iterations,
    )
    outcomes: dict[str, ToolOutcome] = {}
    for step in suite.steps():
        result = await run_scenario_on_target(
            target,
            suite,
            step.id,
            warmup=warmup,
            iterations=iterations,
            skip_functional=skip_functional,
            include_all_responses=include_all_responses,
            prior_outcomes=outcomes,
        )
        report.scenarios.append(result)
    return report


async def compare_targets(
    left: ConnectedTarget,
    right: ConnectedTarget,
    suite: Suite,
    *,
    warmup: int,
    iterations: int,
    skip_functional: bool,
    include_all_responses: bool = False,
) -> CompareReport:
    if suite.id == "mcp-lens":
        clear_lens_tool_cache()
    warmup, iterations = _repeat_counts(suite.id, warmup, iterations)
    report = CompareReport(
        suite_id=suite.id,
        left_target=left.name,
        left_label=left.label,
        left_transport_kind=left.transport.kind,
        left_transport_endpoint=left.transport.endpoint,
        right_target=right.name,
        right_label=right.label,
        right_transport_kind=right.transport.kind,
        right_transport_endpoint=right.transport.endpoint,
        warmup=warmup,
        iterations=iterations,
    )
    left_outcomes: dict[str, ToolOutcome] = {}
    right_outcomes: dict[str, ToolOutcome] = {}
    for step in suite.steps():
        left_result = await run_scenario_on_target(
            left,
            suite,
            step.id,
            warmup=warmup,
            iterations=iterations,
            skip_functional=skip_functional,
            include_all_responses=include_all_responses,
            prior_outcomes=left_outcomes,
        )
        right_result = await run_scenario_on_target(
            right,
            suite,
            step.id,
            warmup=warmup,
            iterations=iterations,
            skip_functional=skip_functional,
            include_all_responses=include_all_responses,
            prior_outcomes=right_outcomes,
        )
        report.rows.append(CompareScenarioRow(scenario_id=step.id, left=left_result, right=right_result))
    return report
