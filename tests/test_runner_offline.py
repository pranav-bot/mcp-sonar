from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from mcp_sonar.core.runner import run_scenario_on_target
from mcp_sonar.core.runner import run_suite_on_target
from mcp_sonar.core.types import ToolOutcome
from mcp_sonar.suite.registry import get_suite
from mcp_sonar.suite.yaml_suite import suite_from_yaml
from mcp_sonar.transport import TransportInfo


@dataclass
class _FakeTarget:
    name: str
    binding: str
    transport: TransportInfo
    _responses: dict[str, ToolOutcome]

    @property
    def label(self) -> str:
        return self.name

    @classmethod
    def build(cls, responses: dict[str, ToolOutcome]) -> _FakeTarget:
        return cls(
            name="fake",
            binding="default",
            transport=TransportInfo(kind="stdio", endpoint="fake-cmd"),
            _responses=responses,
        )

    async def list_tools(self) -> list[str]:
        return ["echo"]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> ToolOutcome:
        return self._responses.get(
            name,
            ToolOutcome(tool_name=name, arguments=arguments or {}, is_error=True, text="missing", payload_bytes=0),
        )


def _output_reference_suite(tmp_path):
    suite_path = tmp_path / "references.yaml"
    suite_path.write_text(
        """\
id: references
scenarios:
  - id: discover
    calls:
      default:
        tool: list_nodes
        arguments: {}
  - id: link
    calls:
      default:
        tool: link
        arguments:
          source:
            $ref: discover.nodes.0.id
          target: node-456
""",
        encoding="utf-8",
    )
    return suite_from_yaml(suite_path)


@pytest.mark.asyncio
async def test_run_mcp_smoke_list_tools() -> None:
    suite = get_suite("mcp-smoke")
    target = _FakeTarget.build(
        {
            "__list_tools__": ToolOutcome(
                tool_name="__list_tools__",
                arguments={},
                is_error=False,
                text="echo\nadd",
                payload_bytes=10,
            )
        }
    )
    result = await run_scenario_on_target(
        target,
        suite,
        "list_tools",
        warmup=0,
        iterations=2,
        skip_functional=False,
    )
    assert result.functional_pass
    assert result.timing.samples == 2


@pytest.mark.asyncio
async def test_list_tools_error_is_a_failed_sample() -> None:
    suite = get_suite("mcp-smoke")

    class _Down(_FakeTarget):
        async def list_tools(self) -> list[str]:
            raise RuntimeError("connection reset")

    target = _Down.build({})
    result = await run_scenario_on_target(
        target,
        suite,
        "list_tools",
        warmup=0,
        iterations=1,
        skip_functional=False,
    )
    assert not result.functional_pass
    assert "connection reset" in (result.functional_message or "")


@pytest.mark.asyncio
async def test_suite_can_assert_tool_definitions_and_schemas(tmp_path) -> None:
    class _SchemaTarget(_FakeTarget):
        async def list_tool_definitions(self) -> list[Any]:
            return [
                SimpleNamespace(
                    name="create_graph",
                    description="Create a graph",
                    input_schema={
                        "type": "object",
                        "properties": {"name": {"type": "string"}},
                    },
                    output_schema=None,
                )
            ]

    suite_path = tmp_path / "schema.yaml"
    suite_path.write_text(
        """\
id: schema
scenarios:
  - id: definitions
    calls:
      default:
        tool: __list_tool_definitions__
        arguments: {}
    check:
      name: json_path_equals
      args:
        path: definitions.create_graph.inputSchema.properties.name.type
        value: string
""",
        encoding="utf-8",
    )
    target = _SchemaTarget.build({})
    report = await run_suite_on_target(
        target,
        suite_from_yaml(suite_path),
        warmup=0,
        iterations=1,
        skip_functional=False,
    )

    assert report.scenarios[0].functional_pass


@pytest.mark.asyncio
async def test_tool_definition_discovery_failure_fails_scenario(tmp_path) -> None:
    class _UnavailableSchemaTarget(_FakeTarget):
        async def list_tool_definitions(self) -> list[Any]:
            raise RuntimeError("connection reset")

    suite_path = tmp_path / "schema.yaml"
    suite_path.write_text(
        """\
id: schema
scenarios:
  - id: definitions
    calls:
      default:
        tool: __list_tool_definitions__
        arguments: {}
""",
        encoding="utf-8",
    )
    report = await run_suite_on_target(
        _UnavailableSchemaTarget.build({}),
        suite_from_yaml(suite_path),
        warmup=0,
        iterations=1,
        skip_functional=False,
    )

    assert not report.scenarios[0].functional_pass
    assert "connection reset" in (report.scenarios[0].functional_message or "")


@pytest.mark.asyncio
async def test_one_shot_suite_ignores_repeat_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_sonar.core import runner as runner_module
    from mcp_sonar.core.runner import run_suite_on_target

    calls = 0

    async def _once(_target: object) -> ToolOutcome:
        nonlocal calls
        calls += 1
        return ToolOutcome("__agentic_mcpchecker__", {}, False, "ok", 2, structured={"gate_passed": True, "summary": "ok"})

    monkeypatch.setattr(runner_module, "_invoke_agentic_eval", _once)
    suite = get_suite("agentic-mcp")
    target = _FakeTarget.build({})
    report = await run_suite_on_target(target, suite, warmup=2, iterations=10, skip_functional=False)
    assert calls == 1
    assert report.iterations == 1
    assert report.warmup == 0
    assert report.scenarios[0].timing.samples == 1


@pytest.mark.asyncio
async def test_iterations_must_be_positive() -> None:
    suite = get_suite("mcp-smoke")
    target = _FakeTarget.build({})
    with pytest.raises(ValueError, match="iterations must be at least 1"):
        await run_scenario_on_target(
            target,
            suite,
            "list_tools",
            warmup=0,
            iterations=0,
            skip_functional=False,
        )


@pytest.mark.asyncio
async def test_suite_resolves_prior_json_output_in_later_tool_arguments(tmp_path) -> None:
    class _RecordingTarget(_FakeTarget):
        def __init__(self) -> None:
            super().__init__(
                name="fake",
                binding="default",
                transport=TransportInfo(kind="stdio", endpoint="fake-cmd"),
                _responses={},
            )
            self.calls: list[tuple[str, dict[str, Any]]] = []

        async def call_tool(
            self,
            name: str,
            arguments: dict[str, Any] | None = None,
        ) -> ToolOutcome:
            args = arguments or {}
            self.calls.append((name, args))
            if name == "list_nodes":
                return ToolOutcome(name, args, False, '{"nodes":[{"id":"node-123"}]}', 33)
            return ToolOutcome(name, args, False, "{}", 2)

    target = _RecordingTarget()
    report = await run_suite_on_target(
        target,
        _output_reference_suite(tmp_path),
        warmup=0,
        iterations=1,
        skip_functional=False,
    )

    assert report.scenarios[1].functional_pass
    assert target.calls[1] == ("link", {"source": "node-123", "target": "node-456"})


@pytest.mark.asyncio
async def test_failed_output_reference_marks_dependent_scenario_failed(tmp_path) -> None:
    target = _FakeTarget.build(
        {
            "list_nodes": ToolOutcome("list_nodes", {}, True, "failed", 6),
        }
    )
    report = await run_suite_on_target(
        target,
        _output_reference_suite(tmp_path),
        warmup=0,
        iterations=1,
        skip_functional=False,
    )

    assert not report.scenarios[1].functional_pass
    assert "referenced scenario failed: discover" in report.scenarios[1].functional_message


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ('{"nodes":[]}', "referenced JSON path not found: discover.nodes.0.id"),
        ("not json", "referenced scenario did not return JSON: discover"),
    ],
)
@pytest.mark.asyncio
async def test_invalid_output_reference_fails_dependent_scenario(
    tmp_path,
    response: str,
    message: str,
) -> None:
    target = _FakeTarget.build(
        {
            "list_nodes": ToolOutcome("list_nodes", {}, False, response, len(response)),
        }
    )
    report = await run_suite_on_target(
        target,
        _output_reference_suite(tmp_path),
        warmup=0,
        iterations=1,
        skip_functional=False,
    )

    assert not report.scenarios[1].functional_pass
    assert message in report.scenarios[1].functional_message
