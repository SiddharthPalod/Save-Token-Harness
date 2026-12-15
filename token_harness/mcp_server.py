from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, TextIO

from .compressor import compress_payload
from .filters import filter_text, run_filtered_command
from .indexer import (
    build_index,
    format_repo_map,
    lookup_symbol,
    render_tiered_context,
    verify_symbols,
)
from .security import scan_workspace

_PROTOCOL_VERSION = "2024-11-05"

_TOOLS = [
    {
        "name": "repo_map",
        "description": "Return a compact AST symbol map of Python files in the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory to index (defaults to workspace root)."},
                "max_entries": {"type": "integer", "default": 120},
            },
        },
    },
    {
        "name": "lookup_symbol",
        "description": "Look up a symbol by name/qualname and return its exact line range and optional source slice.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Symbol name or Class.method qualname."},
                "path": {"type": "string", "description": "Directory to search (defaults to workspace root)."},
                "include_source": {"type": "boolean", "default": True},
                "max_results": {"type": "integer", "default": 5},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "filter_command",
        "description": "Run a CLI command (or filter raw text) while condensing noisy logs and preserving errors.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Command tokens to execute (e.g. ['python', '-m', 'unittest']).",
                },
                "text": {"type": "string", "description": "Raw output text to filter if no command is given."},
                "backend": {"type": "string", "default": "rtk", "enum": ["rtk", "builtin", "none"]},
                "max_lines": {"type": "integer", "default": 60},
            },
        },
    },
    {
        "name": "compress_payload",
        "description": "Compress oversized JSON or tool payloads out-of-band without mutating prior history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Payload text or JSON to compress."},
                "cache_safe": {"type": "boolean", "default": True},
                "max_lines": {"type": "integer", "default": 50},
            },
            "required": ["text"],
        },
    },
    {
        "name": "get_tiered_context",
        "description": "Return hierarchical AST context (T1 overview, T2 skeleton, T3 stubs, T4 full target + T3).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory to index (defaults to workspace root)."},
                "tier": {"type": "integer", "default": 3, "enum": [1, 2, 3, 4]},
                "target": {"type": "string", "description": "Target symbol or file for Tier 4."},
            },
        },
    },
    {
        "name": "verify_symbols",
        "description": "Pre-flight reality-lock: verify referenced symbols exist in the workspace index.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbols": {"type": "array", "items": {"type": "string"}},
                "path": {"type": "string"},
            },
            "required": ["symbols"],
        },
    },
    {
        "name": "scan_secrets",
        "description": "Scan workspace files locally for leaked credentials and high-entropy secrets.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
        },
    },
]


def _resolve_root(base_root: Path, raw_path: str | None) -> Path:
    if not raw_path:
        return base_root
    candidate = Path(raw_path)
    return candidate if candidate.is_absolute() else (base_root / candidate)


def handle_tool_call(base_root: Path, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "repo_map":
        target = _resolve_root(base_root, arguments.get("path"))
        entries = build_index(target)
        text = format_repo_map(entries, max_entries=int(arguments.get("max_entries", 120)))
        return {"content": [{"type": "text", "text": text or "(no Python symbols found)"}]}

    if name == "lookup_symbol":
        symbol = str(arguments["symbol"])
        target = _resolve_root(base_root, arguments.get("path"))
        hits = lookup_symbol(
            target,
            symbol,
            include_source=bool(arguments.get("include_source", True)),
            max_results=int(arguments.get("max_results", 5)),
        )
        return {"content": [{"type": "text", "text": json.dumps(hits, indent=2)}]}

    if name == "filter_command":
        cmd = arguments.get("command")
        backend = str(arguments.get("backend", "rtk"))
        max_lines = int(arguments.get("max_lines", 60))
        if cmd:
            res = run_filtered_command([str(c) for c in cmd], preferred_filter=backend, max_lines=max_lines)
        else:
            res = filter_text(str(arguments.get("text", "")), max_lines=max_lines, backend=backend)
        payload = {
            "backend": res.backend,
            "exit_code": res.exit_code,
            "raw_tokens": res.raw_tokens,
            "filtered_tokens": res.filtered_tokens,
            "reduction_pct": res.reduction_pct,
            "output": res.filtered_text,
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    if name == "compress_payload":
        res = compress_payload(
            str(arguments.get("text", "")),
            cache_safe=bool(arguments.get("cache_safe", True)),
            max_lines=int(arguments.get("max_lines", 50)),
        )
        payload = {
            "cache_safe": res.cache_safe,
            "raw_tokens": res.raw_tokens,
            "compressed_tokens": res.compressed_tokens,
            "reduction_pct": res.reduction_pct,
            "compressed_text": res.compressed_text,
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    if name == "get_tiered_context":
        target_root = _resolve_root(base_root, arguments.get("path"))
        text = render_tiered_context(
            target_root,
            tier=int(arguments.get("tier", 3)),
            target=arguments.get("target"),
        )
        return {"content": [{"type": "text", "text": text}]}

    if name == "verify_symbols":
        target_root = _resolve_root(base_root, arguments.get("path"))
        res = verify_symbols(target_root, [str(s) for s in arguments.get("symbols", [])])
        return {"content": [{"type": "text", "text": json.dumps(res, indent=2)}]}

    if name == "scan_secrets":
        target_root = _resolve_root(base_root, arguments.get("path"))
        findings = [f.to_dict() for f in scan_workspace(target_root)]
        return {"content": [{"type": "text", "text": json.dumps(findings, indent=2)}]}

    raise ValueError(f"Unknown tool: {name}")


def process_mcp_message(base_root: Path, message: dict[str, Any]) -> dict[str, Any] | None:
    """Handle a single JSON-RPC 2.0 MCP request; return None for notifications."""
    msg_id = message.get("id")
    method = message.get("method", "")
    params = message.get("params") or {}

    if msg_id is None:
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "token-harness-mcp", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _TOOLS}
        elif method == "tools/call":
            tool_name = str(params.get("name", ""))
            arguments = params.get("arguments") or {}
            result = handle_tool_call(base_root, tool_name, arguments)
        else:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    except Exception as exc:  # noqa: BLE001
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32603, "message": str(exc)},
        }


def serve_stdio(
    base_root: Path,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> int:
    """Run a newline-delimited JSON-RPC 2.0 MCP server over stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    resolved_root = base_root.resolve()

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            out_stream.write(json.dumps(err) + "\n")
            out_stream.flush()
            continue

        response = process_mcp_message(resolved_root, message)
        if response is not None:
            out_stream.write(json.dumps(response) + "\n")
            out_stream.flush()
    return 0
