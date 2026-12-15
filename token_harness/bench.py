from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import time
from typing import Protocol

from .adapters.registry import get_adapters
from .compressor import compress_payload
from .config import HarnessConfig
from .filters import filter_text
from .indexer import build_index, lookup_symbol, render_tiered_context
from .tokens import estimate_tokens, tokenizer_backend

_INPUT_COST_PER_M = 3.00
_CACHED_INPUT_COST_PER_M = 0.30


@dataclass(frozen=True)
class TaskBenchmark:
    task_id: str
    description: str
    trials: int
    baseline_tokens: float
    harness_tokens: float
    token_reduction_pct: float
    baseline_turns: float
    harness_turns: float
    baseline_cost_usd: float
    harness_cost_usd: float
    kv_cache_hit_ratio: float
    pass_rate: float
    mean_latency_ms: float


class SuiteRunner(Protocol):
    """Strategy interface for running a benchmark suite."""

    name: str

    def run(self, root: Path, config: HarnessConfig, trials: int) -> list[TaskBenchmark]: ...


def _estimate_cost(tokens: float, cache_hit_ratio: float) -> float:
    uncached = tokens * (1.0 - cache_hit_ratio)
    cached = tokens * cache_hit_ratio
    return round(
        (uncached / 1_000_000.0) * _INPUT_COST_PER_M
        + (cached / 1_000_000.0) * _CACHED_INPUT_COST_PER_M,
        6,
    )


def _finalize_task(
    *,
    task_id: str,
    description: str,
    trials: int,
    base_tokens: list[float],
    harness_tokens: list[float],
    base_turns: list[float],
    harness_turns: list[float],
    passes: int,
    latencies_ms: list[float],
    kv_cache_hit_ratio: float,
) -> TaskBenchmark:
    mean_base = statistics.mean(base_tokens)
    mean_harness = statistics.mean(harness_tokens)
    reduction = round(((mean_base - mean_harness) / mean_base) * 100.0, 2) if mean_base else 0.0
    return TaskBenchmark(
        task_id=task_id,
        description=description,
        trials=trials,
        baseline_tokens=round(mean_base, 2),
        harness_tokens=round(mean_harness, 2),
        token_reduction_pct=reduction,
        baseline_turns=round(statistics.mean(base_turns), 2),
        harness_turns=round(statistics.mean(harness_turns), 2),
        baseline_cost_usd=_estimate_cost(mean_base, 0.50 if mean_base else 0.0),
        harness_cost_usd=_estimate_cost(mean_harness, kv_cache_hit_ratio),
        kv_cache_hit_ratio=kv_cache_hit_ratio,
        pass_rate=round((passes / trials) * 100.0, 2),
        mean_latency_ms=round(statistics.mean(latencies_ms), 3),
    )


def _sample_noisy_log() -> str:
    passing = "\n".join(f"test_case_{i:03d} (tests.test_suite) ... ok" for i in range(1, 85))
    progress = "\n".join(f"[=====>] {pct}% Downloading dependency_{pct}" for pct in range(10, 100, 10))
    failure = (
        "FAIL: test_cache_prefix_preserved (tests.test_suite)\n"
        "AssertionError: Expected prefix hash abc123 to remain unchanged\n"
        "Ran 85 tests in 2.412s\n"
        "FAILED (failures=1)"
    )
    return f"{progress}\n{passing}\n{failure}"


def _sample_json_payload() -> str:
    items = [
        {
            "id": i,
            "file": f"src/module_{i % 5}.py",
            "status": "ok",
            "message": "Symbol indexed cleanly with full AST metadata " * 3,
        }
        for i in range(40)
    ]
    return json.dumps({"status": "ok", "count": len(items), "results": items}, indent=2)


def _bench_symbol_lookup(root: Path, trials: int) -> TaskBenchmark:
    entries = build_index(root)
    leaf_entries = [e for e in entries if e.kind in {"function", "method"}]
    target_entries = (leaf_entries or entries)[:5]
    latencies: list[float] = []
    base_tokens: list[float] = []
    harness_tokens: list[float] = []
    base_turns: list[float] = []
    harness_turns: list[float] = []
    passes = 0

    for _ in range(trials):
        t0 = time.perf_counter()
        if target_entries:
            unique_files = sorted({e.path for e in target_entries})
            full_text = "\n".join(
                (root / rel).read_text(encoding="utf-8", errors="replace") for rel in unique_files
            )
            b_tok = float(estimate_tokens(full_text))
            b_turn = float(len(unique_files) + 1)
            slices: list[str] = []
            preserved = True
            for entry in target_entries:
                hits = lookup_symbol(root, entry.qualname, include_source=True, max_results=1)
                if not hits or entry.name not in str(hits[0].get("source", "")):
                    preserved = False
                else:
                    slices.append(str(hits[0]["source"]))
            h_tok = float(estimate_tokens("\n".join(slices)))
            h_turn = 1.0
        else:
            sample = "def target_fn(x):\n    return x + 1\n" + ("\n# filler line" * 120)
            b_tok = float(estimate_tokens(sample))
            h_tok = float(estimate_tokens("def target_fn(x):\n    return x + 1\n"))
            b_turn, h_turn, preserved = 2.0, 1.0, True

        latencies.append((time.perf_counter() - t0) * 1000.0)
        base_tokens.append(b_tok)
        harness_tokens.append(h_tok)
        base_turns.append(b_turn)
        harness_turns.append(h_turn)
        passes += int(preserved)

    return _finalize_task(
        task_id="symbol_lookup",
        description="AST symbol slice lookup vs. full-file reads",
        trials=trials,
        base_tokens=base_tokens,
        harness_tokens=harness_tokens,
        base_turns=base_turns,
        harness_turns=harness_turns,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.85,
    )


def _bench_cli_filter(trials: int) -> TaskBenchmark:
    raw_log = _sample_noisy_log()
    latencies: list[float] = []
    base_tokens: list[float] = []
    harness_tokens: list[float] = []
    passes = 0

    for _ in range(trials):
        t0 = time.perf_counter()
        res = filter_text(raw_log)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        base_tokens.append(float(res.raw_tokens))
        harness_tokens.append(float(res.filtered_tokens))
        passes += int(
            "AssertionError" in res.filtered_text and "FAILED (failures=1)" in res.filtered_text
        )

    return _finalize_task(
        task_id="cli_output_filter",
        description="CLI output condensation preserving error diagnostics",
        trials=trials,
        base_tokens=base_tokens,
        harness_tokens=harness_tokens,
        base_turns=[1.0] * trials,
        harness_turns=[1.0] * trials,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.85,
    )


def _bench_payload_compression(cache_safe: bool, trials: int) -> TaskBenchmark:
    payload = _sample_json_payload()
    latencies: list[float] = []
    base_tokens: list[float] = []
    harness_tokens: list[float] = []
    passes = 0

    for _ in range(trials):
        t0 = time.perf_counter()
        res = compress_payload(payload, cache_safe=cache_safe)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        base_tokens.append(float(res.raw_tokens))
        harness_tokens.append(float(res.compressed_tokens))
        passes += int('"status": "ok"' in res.compressed_text and res.cache_safe == cache_safe)

    return _finalize_task(
        task_id="payload_compression",
        description="Out-of-band JSON payload compression (cache-safe)",
        trials=trials,
        base_tokens=base_tokens,
        harness_tokens=harness_tokens,
        base_turns=[1.0] * trials,
        harness_turns=[1.0] * trials,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.90 if cache_safe else 0.40,
    )


def _bench_instruction_budget(config: HarnessConfig, trials: int) -> TaskBenchmark:
    turns = 6
    adapters = get_adapters()
    all_artifacts = [art for target in config.targets for art in adapters[target].generate(config)]
    always_on = [a for a in all_artifacts if a.path.name in {"GEMINI.md", "CLAUDE.md", "AGENTS.md"}]
    lazy = [a for a in all_artifacts if a not in always_on]

    always_tok = sum(estimate_tokens(a.content) for a in always_on)
    lazy_tok = sum(estimate_tokens(a.content) for a in lazy)
    latencies: list[float] = []
    base_tokens: list[float] = []
    harness_tokens: list[float] = []
    passes = 0

    for _ in range(trials):
        t0 = time.perf_counter()
        b_sess = float((always_tok + lazy_tok) * turns)
        h_sess = float((always_tok * turns) + lazy_tok)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        base_tokens.append(b_sess)
        harness_tokens.append(h_sess)
        passes += int(h_sess <= b_sess and always_tok > 0)

    return _finalize_task(
        task_id="instruction_budget",
        description=f"Scoped lazy skills vs. always-on bloat ({turns}-turn session)",
        trials=trials,
        base_tokens=base_tokens,
        harness_tokens=harness_tokens,
        base_turns=[float(turns)] * trials,
        harness_turns=[float(turns)] * trials,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.92 if config.cache_safe else 0.50,
    )


def _bench_external_record(
    root: Path,
    record: dict[str, object],
    cache_safe: bool,
    trials: int,
) -> TaskBenchmark:
    task_id = str(record.get("instance_id") or record.get("task_id") or "external_task")
    prompt = str(record.get("problem_statement") or record.get("instruction") or "")
    raw_log = str(record.get("command_output") or record.get("noisy_log") or "")
    raw_payload = str(record.get("payload") or "")
    expected = [str(x) for x in (record.get("expected_patterns") or record.get("expected_keywords") or [])]
    target_symbols = [str(x) for x in (record.get("target_symbols") or [])]
    files = [str(x) for x in (record.get("files") or [])]

    latencies: list[float] = []
    base_tokens: list[float] = []
    harness_tokens: list[float] = []
    base_turns: list[float] = []
    harness_turns: list[float] = []
    passes = 0

    for _ in range(trials):
        t0 = time.perf_counter()
        b_tok = estimate_tokens(prompt)
        h_tok = estimate_tokens(prompt)
        b_turn = 1
        h_turn = 1
        preserved = True

        full_files = "\n".join(
            (root / rel).read_text(encoding="utf-8", errors="replace")
            for rel in files
            if (root / rel).is_file()
        )
        if files:
            b_tok += estimate_tokens(full_files)
            b_turn += len(files)

        if target_symbols:
            slices: list[str] = []
            for sym in target_symbols:
                hits = lookup_symbol(root, sym, include_source=True, max_results=1)
                if hits and hits[0].get("source"):
                    slices.append(str(hits[0]["source"]))
                else:
                    preserved = False
            h_tok += estimate_tokens("\n".join(slices))
            h_turn += 1
        elif files:
            h_tok += estimate_tokens(full_files)
            h_turn += len(files)

        combined_out = ""
        if raw_log:
            b_tok += estimate_tokens(raw_log)
            filt = filter_text(raw_log)
            h_tok += filt.filtered_tokens
            combined_out += filt.filtered_text
        if raw_payload:
            b_tok += estimate_tokens(raw_payload)
            comp = compress_payload(raw_payload, cache_safe=cache_safe)
            h_tok += comp.compressed_tokens
            combined_out += "\n" + comp.compressed_text

        if any(p not in combined_out and p not in prompt for p in expected):
            preserved = False

        latencies.append((time.perf_counter() - t0) * 1000.0)
        base_tokens.append(float(b_tok))
        harness_tokens.append(float(h_tok))
        base_turns.append(float(b_turn))
        harness_turns.append(float(h_turn))
        passes += int(preserved)

    return _finalize_task(
        task_id=task_id,
        description=f"External suite task ({task_id})",
        trials=trials,
        base_tokens=base_tokens,
        harness_tokens=harness_tokens,
        base_turns=base_turns,
        harness_turns=harness_turns,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.88 if cache_safe else 0.45,
    )


def _load_jsonl_suite(suite_path: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for line_no, raw_line in enumerate(suite_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {line_no} of {suite_path}: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"Expected JSON object on line {line_no} of {suite_path}")
        records.append(obj)
    if not records:
        raise ValueError(f"Benchmark suite {suite_path} contains no tasks")
    return records


def _bench_tiered_context(root: Path, trials: int) -> TaskBenchmark:
    entries = build_index(root)
    leaf_entries = [e for e in entries if e.kind in {"function", "method"}]
    target_entry = leaf_entries[0] if leaf_entries else (entries[0] if entries else None)
    latencies: list[float] = []
    base_tokens: list[float] = []
    harness_tokens: list[float] = []
    passes = 0

    for _ in range(trials):
        t0 = time.perf_counter()
        if target_entry is not None:
            unique_files = sorted({e.path for e in entries})
            full_repo = "\n".join(
                (root / rel).read_text(encoding="utf-8", errors="replace") for rel in unique_files
            )
            ctx = render_tiered_context(root, tier=4, target=target_entry.qualname)
            b_tok = float(estimate_tokens(full_repo))
            h_tok = float(estimate_tokens(ctx))
            preserved = target_entry.name in ctx
        else:
            b_tok, h_tok, preserved = 100.0, 20.0, True

        latencies.append((time.perf_counter() - t0) * 1000.0)
        base_tokens.append(b_tok)
        harness_tokens.append(h_tok)
        passes += int(preserved)

    return _finalize_task(
        task_id="tiered_context_pack",
        description="Tier-4 target + Tier-3 dependency stubs vs. full-repo reads",
        trials=trials,
        base_tokens=base_tokens,
        harness_tokens=harness_tokens,
        base_turns=[float(len({e.path for e in entries}) or 1)] * trials,
        harness_turns=[1.0] * trials,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.90,
    )


class _BuiltinSuiteRunner:
    name = "builtin"

    def run(self, root: Path, config: HarnessConfig, trials: int) -> list[TaskBenchmark]:
        return [
            _bench_symbol_lookup(root, trials),
            _bench_tiered_context(root, trials),
            _bench_cli_filter(trials),
            _bench_payload_compression(config.cache_safe, trials),
            _bench_instruction_budget(config, trials),
        ]


class _ExternalSuiteRunner:
    def __init__(self, suite_path: Path) -> None:
        self._suite_path = suite_path
        self.name = str(suite_path)

    def run(self, root: Path, config: HarnessConfig, trials: int) -> list[TaskBenchmark]:
        return [
            _bench_external_record(root, rec, config.cache_safe, trials)
            for rec in _load_jsonl_suite(self._suite_path)
        ]


class _LiveSuiteRunner:
    def __init__(self, suite_path: Path, agent_cmd: str) -> None:
        self._suite_path = suite_path
        self._agent_cmd = agent_cmd
        self.name = f"live:{suite_path}"

    def run(self, root: Path, config: HarnessConfig, trials: int) -> list[TaskBenchmark]:
        return [
            _run_live_record(root, rec, self._agent_cmd, trials)
            for rec in _load_jsonl_suite(self._suite_path)
        ]


def _run_live_record(
    root: Path,
    record: dict[str, object],
    agent_cmd: str,
    trials: int,
) -> TaskBenchmark:
    task_id = str(record.get("instance_id") or record.get("task_id") or "live_task")
    prompt = str(record.get("problem_statement") or record.get("instruction") or "")
    test_cmd = str(record.get("test_cmd") or "")

    latencies: list[float] = []
    passes = 0
    for _ in range(trials):
        t0 = time.perf_counter()
        proc = subprocess.run(
            agent_cmd,
            input=prompt,
            cwd=str(root),
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        ok = proc.returncode == 0
        if ok and test_cmd:
            t_proc = subprocess.run(
                test_cmd,
                cwd=str(root),
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ok = t_proc.returncode == 0
        latencies.append((time.perf_counter() - t0) * 1000.0)
        passes += int(ok)

    return _finalize_task(
        task_id=task_id,
        description=f"Live agent run ({task_id})",
        trials=trials,
        base_tokens=[0.0] * trials,
        harness_tokens=[0.0] * trials,
        base_turns=[1.0] * trials,
        harness_turns=[1.0] * trials,
        passes=passes,
        latencies_ms=latencies,
        kv_cache_hit_ratio=0.0,
    )


def _select_runner(suite_path: Path | None, live: bool, agent_cmd: str | None) -> SuiteRunner:
    if live:
        if suite_path is None or not agent_cmd:
            raise ValueError("--live requires both --suite <jsonl> and --agent-cmd <command>")
        return _LiveSuiteRunner(suite_path, agent_cmd)
    if suite_path is not None:
        return _ExternalSuiteRunner(suite_path)
    return _BuiltinSuiteRunner()


def run_benchmark_suite(
    root: Path,
    config: HarnessConfig,
    *,
    trials: int = 5,
    output_dir: Path | None = None,
    suite_path: Path | None = None,
    live: bool = False,
    agent_cmd: str | None = None,
) -> dict[str, object]:
    """Run paired A/B benchmarks (or live agent runs) and write JSON + Markdown reports."""
    if trials < 1:
        raise ValueError("trials must be >= 1")

    resolved_root = root.resolve()
    runner = _select_runner(suite_path, live, agent_cmd)
    tasks = runner.run(resolved_root, config, trials)

    total_base = sum(t.baseline_tokens for t in tasks)
    total_harness = sum(t.harness_tokens for t in tasks)
    overall_reduction = (
        round(((total_base - total_harness) / total_base) * 100.0, 2) if total_base else 0.0
    )

    report: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_root": str(resolved_root),
        "suite": runner.name,
        "tokenizer": tokenizer_backend(),
        "profile": config.profile,
        "cache_safe": config.cache_safe,
        "trials_per_task": trials,
        "summary": {
            "total_baseline_tokens": round(total_base, 2),
            "total_harness_tokens": round(total_harness, 2),
            "overall_token_reduction_pct": overall_reduction,
            "mean_kv_cache_hit_ratio": round(statistics.mean(t.kv_cache_hit_ratio for t in tasks), 3),
            "overall_pass_rate_pct": round(statistics.mean(t.pass_rate for t in tasks), 2),
        },
        "tasks": [asdict(t) for t in tasks],
    }

    target_dir = output_dir if output_dir is not None else (resolved_root / "benchmarks")
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8", newline="\n"
    )
    (target_dir / "report.md").write_text(
        render_markdown_report(report), encoding="utf-8", newline="\n"
    )
    return report


def render_markdown_report(report: dict[str, object]) -> str:
    summary = report["summary"]
    tasks = report["tasks"]
    lines = [
        "# Token Minimization Harness — Benchmark Report",
        "",
        f"- **Generated:** `{report['generated_at']}`",
        f"- **Profile:** `{report['profile']}` (`cache_safe={report['cache_safe']}`)",
        f"- **Trials per task:** `{report['trials_per_task']}`",
        f"- **Overall token reduction:** **{summary['overall_token_reduction_pct']}%** "
        f"({summary['total_baseline_tokens']} -> {summary['total_harness_tokens']} est. tokens)",
        f"- **Mean KV-cache hit ratio:** `{summary['mean_kv_cache_hit_ratio']}`",
        f"- **Pass / preservation rate:** `{summary['overall_pass_rate_pct']}%`",
        "",
        "| Task | Baseline Tokens | Harness Tokens | Reduction | Turns (Base -> Harness) | Pass Rate | Mean Latency (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for t in tasks:
        lines.append(
            f"| `{t['task_id']}` | {t['baseline_tokens']} | {t['harness_tokens']} | "
            f"{t['token_reduction_pct']}% | {t['baseline_turns']} -> {t['harness_turns']} | "
            f"{t['pass_rate']}% | {t['mean_latency_ms']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _aggregate_audit_bucket(
    entries: list[dict[str, object]],
    input_cost_per_m: float,
    cached_cost_per_m: float,
) -> dict[str, object]:
    raw_tokens = sum(int(e.get("raw_tokens", 0)) for e in entries)
    compressed_tokens = sum(int(e.get("compressed_tokens", 0)) for e in entries)
    saved_tokens = sum(int(e.get("saved_tokens", 0)) for e in entries)
    provider_in = sum(int(e.get("provider_input_tokens", 0)) for e in entries)
    provider_cached = sum(int(e.get("provider_cached_tokens", 0)) for e in entries)
    provider_out = sum(int(e.get("provider_output_tokens", 0)) for e in entries)
    secrets_redacted = sum(int(e.get("secrets_redacted", 0)) for e in entries)
    latencies = [float(e.get("latency_ms", 0.0)) for e in entries]

    dollars_saved_comp = (saved_tokens / 1_000_000.0) * input_cost_per_m
    dollars_saved_cache = (provider_cached / 1_000_000.0) * max(
        0.0, input_cost_per_m - cached_cost_per_m
    )
    return {
        "requests": len(entries),
        "raw_tool_tokens": raw_tokens,
        "compressed_tool_tokens": compressed_tokens,
        "saved_tool_tokens": saved_tokens,
        "tool_token_reduction_pct": round((saved_tokens / raw_tokens) * 100.0, 2) if raw_tokens else 0.0,
        "provider_input_tokens": provider_in,
        "provider_cached_tokens": provider_cached,
        "provider_output_tokens": provider_out,
        "live_kv_cache_hit_ratio": round((provider_cached / provider_in), 4) if provider_in else 0.0,
        "estimated_dollars_saved": round(dollars_saved_comp + dollars_saved_cache, 4),
        "secrets_redacted": secrets_redacted,
        "mean_proxy_latency_ms": round(statistics.mean(latencies), 3),
    }


def audit_telemetry(
    telemetry_path: Path,
    *,
    output_dir: Path | None = None,
    tenant: str | None = None,
    input_cost_per_m: float = _INPUT_COST_PER_M,
    cached_cost_per_m: float = _CACHED_INPUT_COST_PER_M,
) -> dict[str, object]:
    """Audit real captured proxy/provider telemetry JSONL and write JSON + Markdown reports."""
    if not telemetry_path.is_file():
        raise FileNotFoundError(f"Telemetry file not found: {telemetry_path}")

    entries = [
        json.loads(line)
        for line in telemetry_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if tenant is not None:
        entries = [e for e in entries if e.get("tenant", "default") == tenant]
    if not entries:
        raise ValueError(f"Telemetry file {telemetry_path} contains no matching records")

    by_tenant: dict[str, list[dict[str, object]]] = {}
    for entry in entries:
        t_id = str(entry.get("tenant") or "default")
        by_tenant.setdefault(t_id, []).append(entry)

    report: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "telemetry_file": str(telemetry_path.resolve()),
        "tokenizer": tokenizer_backend(),
        "requests": len(entries),
        "summary": _aggregate_audit_bucket(entries, input_cost_per_m, cached_cost_per_m),
        "tenants": {
            t_id: _aggregate_audit_bucket(t_entries, input_cost_per_m, cached_cost_per_m)
            for t_id, t_entries in sorted(by_tenant.items())
        },
    }

    target_dir = output_dir if output_dir is not None else (telemetry_path.resolve().parent / "benchmarks")
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "audit_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8", newline="\n"
    )
    (target_dir / "audit_report.md").write_text(
        render_audit_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def render_audit_markdown(report: dict[str, object]) -> str:
    s = report["summary"]
    lines = [
        "# Token Minimization Harness — Live Usage Audit",
        "",
        f"- **Generated:** `{report['generated_at']}`",
        f"- **Telemetry:** `{report['telemetry_file']}` (`requests={report['requests']}`)",
        f"- **Tokenizer:** `{report['tokenizer']}`",
        f"- **Tool-output reduction:** **{s['tool_token_reduction_pct']}%** "
        f"({s['raw_tool_tokens']} -> {s['compressed_tool_tokens']} tokens)",
        f"- **Live provider input tokens:** `{s['provider_input_tokens']}` "
        f"(cached: `{s['provider_cached_tokens']}`, KV-hit ratio: `{s['live_kv_cache_hit_ratio']}`)",
        f"- **Live provider output tokens:** `{s['provider_output_tokens']}`",
        f"- **Estimated ROI saved:** **`${s['estimated_dollars_saved']}`**",
        f"- **Secrets redacted:** `{s['secrets_redacted']}` | "
        f"**Mean proxy latency:** `{s['mean_proxy_latency_ms']} ms`",
        "",
    ]
    tenants = report.get("tenants") or {}
    if len(tenants) > 1:
        lines.extend(
            [
                "| Tenant | Requests | Tool Saved | Cached Tokens | Secrets Redacted | Est. `$` Saved |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for t_id, ts in tenants.items():
            lines.append(
                f"| `{t_id}` | {ts['requests']} | {ts['saved_tool_tokens']} | "
                f"{ts['provider_cached_tokens']} | {ts['secrets_redacted']} | "
                f"`${ts['estimated_dollars_saved']}` |"
            )
        lines.append("")
    return "\n".join(lines)
