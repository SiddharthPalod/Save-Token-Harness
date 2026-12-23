# SaveTokens (`save-token-harness`)

[![PyPI version](https://img.shields.io/badge/pypi-v0.2.5-blue.svg)](https://pypi.org/project/save-token-harness/)
[![npm version](https://img.shields.io/badge/npm-v0.2.5-cb3837.svg)](https://www.npmjs.com/package/save-token-harness)
[![License](https://img.shields.io/badge/license-Apache--2.0-green.svg)](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/pyproject.toml)
[![Live Gemini Reduction](https://img.shields.io/badge/live%20Gemini%20tokens--59.89%25-brightgreen.svg)](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/benchmarks/live_gemini_report.md)
[![AST Context Reduction](https://img.shields.io/badge/AST%20context--93.69%25-brightgreen.svg)](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/benchmarks/report.md)

**Deterministic AST context compression, cache-safe LLM proxy, stdio MCP server, and pre-flight security harness for AI coding agents.**

`save-token-harness` eliminates context bloat across **Google Antigravity**, **Claude Code**, **Cursor**, and **Codex** without sacrificing patch or diagnostic accuracy (**100.0% pass rate** on paired live Gemini API trials).

---

## Why `save-token-harness`?

| Capability | What It Solves | How It Works |
| --- | --- | --- |
| **4-Tier AST Context (`T1`â€“`T4`)** | Agents dumping entire files into context | Serves overview (`T1`), skeleton (`T2`), signature+docstring stubs (`T3`), or surgical target implementation + surrounding stubs (`T4`) across Python, JS/TS, Go, and Rust with an `mtime`-keyed cache. |
| **Cache-Safe HTTP/SSE Proxy** | KV-cache busting & bloated tool payloads | Compresses only trailing `tool` / `tool_result` turns (`cache_safe=true`), streams SSE responses pass-through, and captures real `usage` / `usageMetadata` into JSONL telemetry. |
| **Zero-Leak Secret Scanner & Redactor** | Accidental API key / credential leaks | Scans workspaces (`scan`) and scrubs OpenAI, Anthropic, GitHub, AWS, Stripe, Bearer, and high-entropy secrets in transit (`--redact-secrets`). |
| **Pre-Flight Reality-Lock (`verify`)** | Hallucinated functions & ghost symbols | Verifies referenced symbols against the cached workspace index and suggests close matches before edits land. |
| **CLI Output Condenser (`filter`)** | Verbose test/build logs eating context | Strips ANSI, progress bars, passing test noise, and repeated boilerplate while preserving 100% of `FAIL` / `Error` / `AssertionError` diagnostics. |
| **Lazy Multi-Agent Configs (`init`)** | Always-on prompt tax across agents | Compiles lean `GEMINI.md`, `CLAUDE.md`, `AGENTS.md`, `.cursor/rules/*.mdc`, `.mcp.json`, and on-demand `caveman` / `token-efficiency` skills from one `harness.toml`. |

---

## Architecture

```mermaid
flowchart LR
    Agent["Coding Agent (Antigravity / Cursor / Claude Code / Codex)"]
    MCP["Stdio MCP Server (7 Tools)"]
    Proxy["Cache-Safe Proxy (HTTP + SSE)"]
    Sec["Security & Reality-Lock (scan / verify)"]
    LLM["OpenAI / Anthropic / Gemini API"]
    Tel["Telemetry & Audit (report.md / audit_report.md)"]

    Agent -->|context / lookup / filter / verify / scan| MCP
    Agent -->|POST /v1 or /v1beta| Proxy
    Proxy --> Sec
    Proxy -->|compressed + redacted| LLM
    LLM -->|usage / usageMetadata| Proxy
    Proxy --> Tel
```

---

## Quickstart

Install via **npm** (`npx`), **uvx**, or **pipx**:

```powershell
# npm (zero-install or global `sth` alias)
npx -y save-token-harness init
npm install -g save-token-harness

# Python / uvx / pipx
uvx --from save-token-harness sth init
pipx install save-token-harness
```

Initialize a repository and validate all generated targets:

```powershell
sth init
sth doctor
```

---

## Empirical Benchmarks

### 1. Live Gemini API Paired A/B Benchmark (`gemini-3.5-flash-lite`)

Measured end-to-end through `token-harness proxy` (`http://127.0.0.1:8787`) across **3 paired trials per task** ([`benchmarks/live_gemini_report.md`](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/benchmarks/live_gemini_report.md)):

* **Overall Google-billed token reduction:** **59.89%** (`14,505.0` â†’ `5,817.7` tokens)
* **Task pass rate:** **100.0%** across both arms on all 4 tasks
* **Live proxy audit (`65` requests):** `161,155` input tokens (`61,657` cached, **KV-hit ratio `0.3826`**), `3,274` output tokens

| Task | Baseline In/Out | Harness In/Out | Billed Reduction | Pass Rate | Latency (Base â†’ Harness) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ast_bug_localization` | 7976 / 67.33 | 4070 / 26 | **49.08%** | 100.0% | 1606.94ms â†’ 956.66ms |
| `test_failure_diagnosis` | 1617 / 48 | 213 / 28.67 | **85.49%** | 100.0% | 1264.21ms â†’ 890.29ms |
| `json_payload_triage` | 2634 / 51 | 257 / 16 | **89.83%** | 100.0% | 912.05ms â†’ 786.40ms |
| `adapter_caveman_check` | 1933 / 178.67 | 1184 / 23 | **42.84%** | 100.0% | 1692.20ms â†’ 1180.20ms |

### 2. Offline Structural A/B Suite (`--trials 5`)

Measured on this repository via `token-harness bench . --trials 5` ([`benchmarks/report.md`](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/benchmarks/report.md), `balanced` profile, `cache_safe=True`):

* **Overall token reduction:** **86.71%** (`55,378.0` â†’ `7,357.0` est. tokens)
* **Mean KV-cache hit ratio:** `0.884` | **Preservation rate:** `100.0%`

| Task | Baseline Tokens | Harness Tokens | Reduction | Turns |
| --- | ---: | ---: | ---: | ---: |
| `tiered_context_pack` | 40471.0 | 2554.0 | **93.69%** | 25.0 â†’ 1.0 |
| `payload_compression` | 2383.0 | 212.0 | **91.10%** | 1.0 â†’ 1.0 |
| `symbol_lookup` | 3653.0 | 390.0 | **89.32%** | 2.0 â†’ 1.0 |
| `cli_output_filter` | 1167.0 | 172.0 | **85.26%** | 1.0 â†’ 1.0 |
| `instruction_budget` | 7704.0 | 4029.0 | **47.70%** | 6.0 â†’ 6.0 |

---

## IDE & MCP Integration

`token-harness init` automatically generates `.mcp.json` (Claude Code) and `.cursor/mcp.json` (Cursor). For **Google Antigravity**, add to `~/.gemini/antigravity/mcp_config.json`:

```json
{
  "mcpServers": {
    "token-harness": {
      "command": "token-harness",
      "args": ["mcp"]
    }
  }
}
```

### Exposed MCP Tools (7)
* `get_tiered_context` â€” Render `T1` overview, `T2` skeleton, `T3` interface stubs, or `T4` target implementation + `T3` surroundings.
* `lookup_symbol` â€” Retrieve exact symbol line ranges and source slices (Python, JS/TS, Go, Rust).
* `repo_map` â€” Compact AST symbol map.
* `verify_symbols` â€” Pre-flight reality-lock check for hallucinated symbols.
* `filter_command` â€” Execute and condense noisy test/build output while keeping error diagnostics.
* `compress_payload` â€” Cache-safe JSON/tool payload summarization.
* `scan_secrets` â€” Local credential & Shannon-entropy secret scanner.

---

## CLI Reference

```powershell
# Workspace setup & validation
token-harness init [path] [--force]
token-harness doctor [path]

# AST indexing, tiered context & verification
token-harness index [path] [--json]
token-harness lookup <symbol> [path] [--source] [--json]
token-harness context [path] --tier 1|2|3|4 [--target <symbol_or_file>]
token-harness verify <symbol...> [--path <dir>]
token-harness scan [path] [--json]

# Output filtering, compression & gateway
token-harness filter [--stats] [--backend rtk|builtin|none] -- <command...>
token-harness compress [file] [--stats]
token-harness mcp [path]
token-harness proxy --port 8787 --upstream https://generativelanguage.googleapis.com --redact-secrets

# Benchmarking & live telemetry audit
token-harness bench [path] [--trials 5] [--suite tasks.jsonl] [--live --agent-cmd "..."]
token-harness audit [--telemetry-file .token_harness_telemetry.jsonl]
```

---

## Manifest (`harness.toml`)

```toml
schema_version = 1
profile = "balanced" # minimal, balanced, aggressive
targets = ["claude-code", "antigravity", "codex", "cursor"]
cache_safe = true
instruction_line_limit = 50

[integrations]
output_filter = "rtk"
context_proxy = "headroom"
symbol_indexer = "user-configured"
```

---

## Development & Verification

```powershell
python -m unittest discover -s tests -v
```

Licensed under the **Apache-2.0** License ([`LICENSE`](https://github.com/SiddharthPalod/Save-Token-Harness/blob/main/LICENSE)).
