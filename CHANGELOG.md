# Changelog

All notable changes to **mcp-sonar** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-11-04

First public release of **mcp-sonar**: benchmark, compare, and interact with Model Context Protocol (MCP) servers from the CLI (`sonar`).

### Added

- **Core benchmarking** — Run YAML-defined suites against named targets; compare two servers side by side; warmup and iteration controls; markdown/JSON reports.
- **Targets** — `config/targets.yaml` with **stdio** and **streamable HTTP** transports, optional bearer auth via env vars, and explicit transport labeling in CLI output.
- **Built-in suites** — `mcp-smoke`; `mcp-context` (static token estimates and optional LLM review); `mcp-load` (parallel connection stress); `tool-accuracy` (YAML); optional `mcp-lens` (static/LLM catalog evaluation); `agentic-mcp` (Agentic Eval Flow / MCPChecker against HTTP targets).
- **Interactor (no LLM)** — List, describe, and call tools; server info; resources/prompts; one-off latency benchmark; YAML argument templates, invoke, and batch calls.
- **LLM agent** — `sonar agent run` and `sonar agent batch` with step tracing; tool-loop agent wired to MCP sessions.
- **LLM configuration** — `llm.json` multi-provider registry (`anthropic`, `openai`, `vertexai`, `anthropic-vertex`, `maas`); `sonar llm list` / `sonar llm models`; optional client-side rate limiting for OpenAI-compatible endpoints.
- **Local bootstrap** — Optional loading of `local/.env` and TLS-related env for corporate/MaaS setups.
- **Extensibility** — Custom suites under `config/suites/*.yaml`; Python suites via `src/mcp_sonar/suite/` and registry hooks.
- **Documentation** — README, `AGENT.md`, example online targets, and `CREDITS.md` for integrated third-party eval tools.

### Changed

- Project packaged as **mcp-sonar** with the **`sonar`** CLI entry point (renamed from earlier MCP benchmarker naming).

### Fixed

- Async LLM evaluation paths in suite runners.
- MaaS/CLI TLS and env loading for local development.
