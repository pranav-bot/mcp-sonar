from __future__ import annotations

from pathlib import Path

import pytest

from mcp_sonar.suite.base import OutputReference
from mcp_sonar.suite.yaml_suite import suite_from_yaml


def test_load_everything_smoke_suite() -> None:
    path = Path(__file__).resolve().parents[1] / "config" / "suites" / "everything-smoke.yaml"
    suite = suite_from_yaml(path)
    assert suite.id == "everything-smoke"
    assert len(suite.steps()) == 2
    assert suite.steps()[1].id == "echo_roundtrip"


def test_load_episodic_graph_creation_suite() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "config"
        / "suites"
        / "episodic-engine-graph.yaml"
    )
    suite = suite_from_yaml(path)
    assert suite.id == "episodic-engine-graph"
    assert [step.id for step in suite.steps()] == [
        "creation_profile",
        "context_graph_schema",
        "ingest_node_schema",
        "ingest_file_link_schema",
        "ingest_file_link_edge_types",
        "not_found_error",
        "path_escape_error",
        "create_empty_graph",
        "ingest_markdown",
        "list_ingested_graph",
        "duplicate_graph_error",
        "invalid_limit_error",
        "create_context_graph",
        "duplicate_context_graph_error",
        "find_folder_file",
        "ingest_file_with_link",
        "refresh_context_graph",
        "verify_context_survived_refresh",
        "verify_file_link",
        "invalid_on_exists_error",
    ]
    _tool, arguments = suite.steps()[15].bindings["default"]()
    assert arguments["links"][0]["target"] == OutputReference("find_folder_file", "nodes.0.id")
    _tool, arguments = suite.steps()[18].bindings["default"]()
    assert arguments["node"] == OutputReference("ingest_file_with_link", "document_id")


def test_yaml_suite_parses_prior_scenario_output_reference(tmp_path: Path) -> None:
    path = tmp_path / "references.yaml"
    path.write_text(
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
          type: references
""",
        encoding="utf-8",
    )

    suite = suite_from_yaml(path)
    _tool, arguments = suite.steps()[1].bindings["default"]()
    assert arguments == {
        "source": OutputReference("discover", "nodes.0.id"),
        "type": "references",
    }


@pytest.mark.parametrize("reference", ["unknown.id", "later.id"])
def test_yaml_suite_rejects_unknown_or_forward_references(
    tmp_path: Path,
    reference: str,
) -> None:
    path = tmp_path / "references.yaml"
    path.write_text(
        f"""\
id: references
scenarios:
  - id: first
    calls:
      default:
        tool: link
        arguments:
          source:
            $ref: {reference}
  - id: later
    calls:
      default:
        tool: list_nodes
        arguments: {{}}
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="must reference an earlier scenario"):
        suite_from_yaml(path)
