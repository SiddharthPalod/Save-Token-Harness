from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Callable

from .adapters.registry import get_adapters
from .artifacts import Artifact
from .bench import (
    audit_telemetry,
    render_audit_markdown,
    render_markdown_report,
    run_benchmark_suite,
)
from .compressor import compress_payload
from .config import ConfigError, DEFAULT_MANIFEST, HarnessConfig
from .doctor import inspect_project
from .filters import filter_text, run_filtered_command
from .indexer import (
    build_index,
    format_repo_map,
    lookup_symbol,
    render_tiered_context,
    verify_symbols,
)
from .mcp_server import serve_stdio
from .proxy import ProxyConfig, run_proxy
from .security import load_custom_patterns, scan_workspace


def _write_artifacts(root: Path, artifacts: list[Artifact], force: bool) -> int:
    resolved_root = root.resolve()
    conflicts: list[Path] = []
    for artifact in artifacts:
        destination = root / artifact.path
        if not destination.resolve().is_relative_to(resolved_root):
            raise OSError(f"Generated path escapes the project directory: {artifact.path}")
        if destination.exists():
            current = destination.read_text(encoding="utf-8")
            if current != artifact.content and not force:
                conflicts.append(artifact.path)
    if conflicts:
        paths = ", ".join(str(path) for path in conflicts)
        raise FileExistsError(
            f"Refusing to overwrite modified files: {paths}. Re-run with --force to replace them."
        )

    written = 0
    for artifact in artifacts:
        destination = root / artifact.path
        existed = destination.exists()
        if destination.exists():
            current = destination.read_text(encoding="utf-8")
            if current == artifact.content or not force:
                continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(artifact.content, encoding="utf-8", newline="\n")
        print(f"{'Updated' if existed else 'Created'} {artifact.path}")
        written += 1
    return written


def _init(root: Path, force: bool) -> int:
    try:
        root.mkdir(parents=True, exist_ok=True)
        manifest = root / "harness.toml"
        if not manifest.exists():
            manifest.write_text(DEFAULT_MANIFEST, encoding="utf-8", newline="\n")
            print("Created harness.toml")
    except OSError as exc:
        print(f"Could not initialize {root}: {exc}", file=sys.stderr)
        return 2
    try:
        config = HarnessConfig.load(manifest)
    except ConfigError as exc:
        print(f"Invalid harness.toml: {exc}", file=sys.stderr)
        return 2

    artifacts: list[Artifact] = []
    adapters = get_adapters()
    for target in config.targets:
        artifacts.extend(adapters[target].generate(config))
    try:
        _write_artifacts(root, artifacts, force)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"Could not generate target files: {exc}", file=sys.stderr)
        return 2
    print(f"Initialized {len(config.targets)} target(s) in {root.resolve()}")
    return 0


def _doctor(root: Path) -> int:
    checks, failed = inspect_project(root)
    for check in checks:
        print(f"{check.level}: {check.message}")
    return failed


def _load_or_default_config(root: Path) -> HarnessConfig:
    manifest = root / "harness.toml"
    if manifest.is_file():
        return HarnessConfig.load(manifest)
    return HarnessConfig(
        profile="balanced",
        targets=("claude-code", "antigravity", "codex", "cursor"),
        cache_safe=True,
        instruction_line_limit=50,
        integrations={"output_filter": "rtk", "context_proxy": "headroom", "symbol_indexer": "builtin"},
    )


def _filter(args: argparse.Namespace) -> int:
    if args.command_args:
        cmd = list(args.command_args)
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
        if not cmd:
            print("No command specified after --", file=sys.stderr)
            return 2
        res = run_filtered_command(cmd, preferred_filter=args.backend, max_lines=args.max_lines)
        print(res.filtered_text)
        if args.stats:
            print(
                f"[stats] backend={res.backend} raw={res.raw_tokens} "
                f"filtered={res.filtered_tokens} saved={res.reduction_pct}%",
                file=sys.stderr,
            )
        return res.exit_code

    raw = sys.stdin.read()
    res = filter_text(raw, max_lines=args.max_lines, backend=args.backend)
    print(res.filtered_text)
    if args.stats:
        print(
            f"[stats] backend={res.backend} raw={res.raw_tokens} "
            f"filtered={res.filtered_tokens} saved={res.reduction_pct}%",
            file=sys.stderr,
        )
    return 0


def _compress(args: argparse.Namespace) -> int:
    raw = args.file.read_text(encoding="utf-8") if args.file else sys.stdin.read()
    res = compress_payload(raw, cache_safe=not args.no_cache_safe, max_lines=args.max_lines)
    print(res.compressed_text)
    if args.stats:
        print(
            f"[stats] cache_safe={res.cache_safe} raw={res.raw_tokens} "
            f"compressed={res.compressed_tokens} saved={res.reduction_pct}%",
            file=sys.stderr,
        )
    return 0


def _index(args: argparse.Namespace) -> int:
    entries = build_index(args.path)
    if args.json:
        print(json.dumps([e.to_dict() for e in entries], indent=2))
    else:
        print(format_repo_map(entries))
    return 0


def _lookup(args: argparse.Namespace) -> int:
    hits = lookup_symbol(args.path, args.symbol, include_source=args.source)
    if args.json:
        print(json.dumps(hits, indent=2))
        return 0 if hits else 1
    if not hits:
        print(f"No symbol matching '{args.symbol}' found.")
        return 1
    for hit in hits:
        print(f"{hit['path']}:L{hit['start_line']}-{hit['end_line']} {hit['signature']}")
        if args.source and "source" in hit:
            print(hit["source"])
            print("---")
    return 0


def _bench(args: argparse.Namespace) -> int:
    try:
        config = _load_or_default_config(args.path)
    except ConfigError as exc:
        print(f"Invalid harness.toml: {exc}", file=sys.stderr)
        return 2
    try:
        report = run_benchmark_suite(
            args.path,
            config,
            trials=args.trials,
            output_dir=args.output_dir,
            suite_path=args.suite,
            live=args.live,
            agent_cmd=args.agent_cmd,
        )
    except (OSError, ValueError) as exc:
        print(f"Benchmark failed: {exc}", file=sys.stderr)
        return 2
    print(render_markdown_report(report))
    return 0


def _audit(args: argparse.Namespace) -> int:
    try:
        report = audit_telemetry(
            args.telemetry_file,
            output_dir=args.output_dir,
            tenant=args.tenant,
            input_cost_per_m=args.input_cost_per_m,
            cached_cost_per_m=args.cached_cost_per_m,
        )
    except (OSError, ValueError) as exc:
        print(f"Audit failed: {exc}", file=sys.stderr)
        return 2
    print(render_audit_markdown(report))
    return 0


def _mcp(args: argparse.Namespace) -> int:
    return serve_stdio(args.path)


def _proxy(args: argparse.Namespace) -> int:
    tenant_keys = None
    if args.tenant_keys is not None:
        tenant_keys = json.loads(args.tenant_keys.read_text(encoding="utf-8"))
    extra_patterns = load_custom_patterns(args.secret_rules) if args.secret_rules else ()
    cfg = ProxyConfig(
        host=args.host,
        port=args.port,
        upstream_url=args.upstream,
        cache_safe=not args.no_cache_safe,
        redact_secrets=args.redact_secrets,
        max_lines=args.max_lines,
        telemetry_path=args.telemetry_file,
        tenant_keys=tenant_keys,
        route_model=args.route_model,
        extra_secret_patterns=extra_patterns,
    )
    return run_proxy(cfg)


def _context(args: argparse.Namespace) -> int:
    print(render_tiered_context(args.path, tier=args.tier, target=args.target))
    return 0


def _verify(args: argparse.Namespace) -> int:
    result = verify_symbols(args.path, args.symbols)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


def _scan(args: argparse.Namespace) -> int:
    extra_patterns = load_custom_patterns(args.secret_rules) if args.secret_rules else ()
    findings = scan_workspace(args.path, extra_patterns=extra_patterns)
    if args.json:
        print(json.dumps([f.to_dict() for f in findings], indent=2))
    elif not findings:
        print("OK: No hardcoded secrets detected.")
    else:
        for finding in findings:
            print(f"{finding.path}:L{finding.line} [{finding.kind}] {finding.preview}")
    return 1 if findings else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="token-harness",
        description="Generate lean, target-specific coding-agent instructions.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    init_parser = subparsers.add_parser("init", help="create the manifest and target files")
    init_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="replace modified generated files (the manifest is never overwritten)",
    )
    doctor_parser = subparsers.add_parser("doctor", help="validate the manifest and generated files")
    doctor_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())

    filter_parser = subparsers.add_parser("filter", help="condense noisy CLI output or stdin")
    filter_parser.add_argument("--backend", default="rtk", choices=["rtk", "builtin", "none"])
    filter_parser.add_argument("--max-lines", type=int, default=60)
    filter_parser.add_argument("--stats", action="store_true")
    filter_parser.add_argument("command_args", nargs=argparse.REMAINDER)

    compress_parser = subparsers.add_parser("compress", help="compress large JSON or tool payloads")
    compress_parser.add_argument("file", nargs="?", type=Path)
    compress_parser.add_argument("--max-lines", type=int, default=50)
    compress_parser.add_argument("--no-cache-safe", action="store_true")
    compress_parser.add_argument("--stats", action="store_true")

    index_parser = subparsers.add_parser("index", help="build an AST repository symbol map")
    index_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())
    index_parser.add_argument("--json", action="store_true")

    lookup_parser = subparsers.add_parser("lookup", help="look up a symbol and its line range")
    lookup_parser.add_argument("symbol")
    lookup_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())
    lookup_parser.add_argument("--source", action="store_true")
    lookup_parser.add_argument("--json", action="store_true")

    bench_parser = subparsers.add_parser("bench", help="run paired A/B token benchmarks")
    bench_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())
    bench_parser.add_argument("--trials", type=int, default=5)
    bench_parser.add_argument("--output-dir", type=Path, default=None)
    bench_parser.add_argument(
        "--suite",
        type=Path,
        default=None,
        help="path to a SWE-bench or Terminal-Bench JSONL task file",
    )
    bench_parser.add_argument("--live", action="store_true", help="run live --agent-cmd trials")
    bench_parser.add_argument("--agent-cmd", default=None, help="agent command for --live runs")

    audit_parser = subparsers.add_parser("audit", help="audit live proxy/provider telemetry JSONL")
    audit_parser.add_argument(
        "--telemetry-file",
        type=Path,
        default=Path(".token_harness_telemetry.jsonl"),
    )
    audit_parser.add_argument("--output-dir", type=Path, default=None)
    audit_parser.add_argument("--tenant", default=None, help="filter audit report to one tenant")
    audit_parser.add_argument("--input-cost-per-m", type=float, default=3.00)
    audit_parser.add_argument("--cached-cost-per-m", type=float, default=0.30)

    mcp_parser = subparsers.add_parser("mcp", help="run the stdio MCP server")
    mcp_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())

    proxy_parser = subparsers.add_parser("proxy", help="run the local OpenAI/Anthropic-compatible proxy")
    proxy_parser.add_argument("--host", default="127.0.0.1")
    proxy_parser.add_argument("--port", type=int, default=8787)
    proxy_parser.add_argument("--upstream", default=None, help="upstream base URL (omit for dry-run mode)")
    proxy_parser.add_argument("--no-cache-safe", action="store_true")
    proxy_parser.add_argument("--redact-secrets", action="store_true")
    proxy_parser.add_argument("--max-lines", type=int, default=50)
    proxy_parser.add_argument(
        "--telemetry-file",
        type=Path,
        default=Path(".token_harness_telemetry.jsonl"),
    )
    proxy_parser.add_argument("--tenant-keys", type=Path, default=None, help="JSON map of {api_key: tenant_id}")
    proxy_parser.add_argument("--route-model", default=None, help="override model (e.g. openrouter/auto-code)")
    proxy_parser.add_argument("--secret-rules", type=Path, default=None, help="custom org secret regex file")

    context_parser = subparsers.add_parser("context", help="render 4-tier hierarchical AST context")
    context_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())
    context_parser.add_argument("--tier", type=int, default=3, choices=[1, 2, 3, 4])
    context_parser.add_argument("--target", default=None, help="target symbol or file for Tier 4")

    verify_parser = subparsers.add_parser("verify", help="reality-lock check for workspace symbols")
    verify_parser.add_argument("symbols", nargs="+")
    verify_parser.add_argument("--path", type=Path, default=Path.cwd())

    scan_parser = subparsers.add_parser("scan", help="scan workspace for hardcoded secrets")
    scan_parser.add_argument("path", nargs="?", type=Path, default=Path.cwd())
    scan_parser.add_argument("--json", action="store_true")
    scan_parser.add_argument("--secret-rules", type=Path, default=None, help="custom org secret regex file")
    return parser


_COMMAND_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "init": lambda args: _init(args.path, args.force),
    "doctor": lambda args: _doctor(args.path),
    "filter": _filter,
    "compress": _compress,
    "index": _index,
    "lookup": _lookup,
    "context": _context,
    "verify": _verify,
    "scan": _scan,
    "bench": _bench,
    "audit": _audit,
    "mcp": _mcp,
    "proxy": _proxy,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = _COMMAND_HANDLERS.get(args.command)
    return handler(args) if handler is not None else 2
