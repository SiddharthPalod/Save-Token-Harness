from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from token_harness.compressor import compress_payload
from token_harness.filters import filter_text
from token_harness.indexer import lookup_symbol, render_tiered_context


@dataclass(frozen=True)
class LiveTaskResult:
    task_id: str
    trials: int
    baseline_input_tokens: float
    harness_input_tokens: float
    baseline_output_tokens: float
    harness_output_tokens: float
    total_reduction_pct: float
    baseline_pass_rate_pct: float
    harness_pass_rate_pct: float
    baseline_latency_ms: float
    harness_latency_ms: float


def _call_gemini(
    base_url: str,
    model: str,
    api_key: str,
    prompt: str,
    *,
    max_retries: int = 3,
) -> tuple[str, int, int, int, float]:
    url = f"{base_url.rstrip('/')}/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    encoded = json.dumps(payload).encode("utf-8")

    for attempt in range(max_retries + 1):
        req = Request(
            url,
            data=encoded,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code == 429 and attempt < max_retries:
                wait_s = 50.0
                print(f"[rate-limit 429] sleeping {wait_s:.0f}s before retry...", file=sys.stderr)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"Gemini HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"Request failed ({url}): {exc.reason}") from exc

    latency_ms = (time.perf_counter() - t0) * 1000.0
    meta = data.get("usageMetadata") or {}
    in_tok = int(meta.get("promptTokenCount") or 0)
    cached_tok = int(meta.get("cachedContentTokenCount") or 0)
    out_tok = int(meta.get("candidatesTokenCount") or 0)
    parts = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])
    )
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
    return text, in_tok, cached_tok, out_tok, latency_ms


def _build_tasks(repo_root: Path) -> list[dict[str, object]]:
    adapters_dir = repo_root / "token_harness" / "adapters"
    all_adapters = "\n".join(
        f"# {p.name}\n{p.read_text(encoding='utf-8')}"
        for p in sorted(adapters_dir.glob("*.py"))
    )
    full_core = "\n".join(
        f"# {name}\n{(repo_root / 'token_harness' / name).read_text(encoding='utf-8')}"
        for name in ("filters.py", "compressor.py", "proxy.py")
    )
    noisy_log = (
        "\n".join(f"[=====>] {p}% Downloading pkg_{p}" for p in range(10, 100, 10))
        + "\n"
        + "\n".join(f"test_case_{i:03d} (tests.test_suite) ... ok" for i in range(1, 85))
        + "\nFAIL: test_cache_prefix_preserved (tests.test_suite)\n"
        + "AssertionError: Expected prefix hash abc123 to remain unchanged\n"
        + "Ran 85 tests in 2.412s\nFAILED (failures=1)\n"
    )
    large_json = json.dumps(
        {
            "status": "ok",
            "count": 40,
            "results": [
                {
                    "id": i,
                    "file": f"src/module_{i % 5}.py",
                    "status": "ok",
                    "message": "Symbol indexed cleanly with full AST metadata " * 3,
                }
                for i in range(40)
            ],
        },
        indent=2,
    )

    return [
        {
            "id": "ast_bug_localization",
            "base_prompt": (
                "Where are passing test lines filtered out in this code? "
                "Name the file and symbol.\n\n" + full_core
            ),
            "harness_prompt": (
                "Answer in 1 concise sentence: where are passing test lines filtered out? "
                "Name the file and symbol.\n\n"
                + render_tiered_context(repo_root, tier=4, target="filter_text")
            ),
            "check": lambda ans: "filter_text" in ans and ("filters" in ans.lower() or "passing" in ans.lower()),
        },
        {
            "id": "test_failure_diagnosis",
            "base_prompt": (
                "Which test failed and what was the assertion error?\n\n" + noisy_log
            ),
            "harness_prompt": (
                "Answer in 1 concise sentence: which test failed and what was the assertion error?\n\n"
                + filter_text(noisy_log).filtered_text
            ),
            "check": lambda ans: "test_cache_prefix_preserved" in ans
            and ("assertion" in ans.lower() or "abc123" in ans.lower()),
        },
        {
            "id": "json_payload_triage",
            "base_prompt": (
                "What is the overall status and total item count in this JSON payload?\n\n" + large_json
            ),
            "harness_prompt": (
                "Answer in 1 concise sentence: what is the overall status and total item count?\n\n"
                + compress_payload(large_json, cache_safe=True).compressed_text
            ),
            "check": lambda ans: "ok" in ans.lower() and "40" in ans,
        },
        {
            "id": "adapter_caveman_check",
            "base_prompt": (
                "Which adapter classes generate a caveman SKILL.md file?\n\n" + all_adapters
            ),
            "harness_prompt": (
                "Answer in 1 concise sentence: which adapter classes generate a caveman SKILL.md?\n\n"
                + render_tiered_context(adapters_dir, tier=4, target="generate")
            ),
            "check": lambda ans: "antigravity" in ans.lower() and "claude" in ans.lower(),
        },
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Paired A/B live benchmark using Gemini API.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8787")
    parser.add_argument("--model", default="gemini-3.5-flash-lite")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--delay", type=float, default=4.5, help="seconds between requests (free tier 15 RPM)")
    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("Error: GEMINI_API_KEY environment variable is not set.", file=sys.stderr)
        return 2

    tasks = _build_tasks(ROOT)
    results: list[LiveTaskResult] = []

    for task in tasks:
        b_in, h_in, b_out, h_out, b_lat, h_lat = [], [], [], [], [], []
        b_pass, h_pass = 0, 0
        check = task["check"]

        for _ in range(args.trials):
            ans_b, in_b, _, out_b, lat_b = _call_gemini(
                args.base_url, args.model, api_key, str(task["base_prompt"])
            )
            if args.delay > 0:
                time.sleep(args.delay)
            ans_h, in_h, _, out_h, lat_h = _call_gemini(
                args.base_url, args.model, api_key, str(task["harness_prompt"])
            )
            if args.delay > 0:
                time.sleep(args.delay)
            b_in.append(in_b)
            h_in.append(in_h)
            b_out.append(out_b)
            h_out.append(out_h)
            b_lat.append(lat_b)
            h_lat.append(lat_h)
            b_pass += int(bool(check(ans_b)))
            h_pass += int(bool(check(ans_h)))

        mean_b_tot = statistics.mean(b_in) + statistics.mean(b_out)
        mean_h_tot = statistics.mean(h_in) + statistics.mean(h_out)
        red = round(((mean_b_tot - mean_h_tot) / mean_b_tot) * 100.0, 2) if mean_b_tot else 0.0
        results.append(
            LiveTaskResult(
                task_id=str(task["id"]),
                trials=args.trials,
                baseline_input_tokens=round(statistics.mean(b_in), 2),
                harness_input_tokens=round(statistics.mean(h_in), 2),
                baseline_output_tokens=round(statistics.mean(b_out), 2),
                harness_output_tokens=round(statistics.mean(h_out), 2),
                total_reduction_pct=red,
                baseline_pass_rate_pct=round((b_pass / args.trials) * 100.0, 2),
                harness_pass_rate_pct=round((h_pass / args.trials) * 100.0, 2),
                baseline_latency_ms=round(statistics.mean(b_lat), 2),
                harness_latency_ms=round(statistics.mean(h_lat), 2),
            )
        )

    tot_b = sum(r.baseline_input_tokens + r.baseline_output_tokens for r in results)
    tot_h = sum(r.harness_input_tokens + r.harness_output_tokens for r in results)
    overall_red = round(((tot_b - tot_h) / tot_b) * 100.0, 2) if tot_b else 0.0

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": args.model,
        "base_url": args.base_url,
        "trials_per_task": args.trials,
        "overall_total_token_reduction_pct": overall_red,
        "total_baseline_tokens": round(tot_b, 2),
        "total_harness_tokens": round(tot_h, 2),
        "tasks": [asdict(r) for r in results],
    }

    bench_dir = ROOT / "benchmarks"
    bench_dir.mkdir(parents=True, exist_ok=True)
    (bench_dir / "live_gemini_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8", newline="\n"
    )

    lines = [
        "# Live Empirical Benchmark Report (Gemini API)",
        "",
        f"- **Generated:** `{report['generated_at']}`",
        f"- **Model:** `{args.model}` via `{args.base_url}`",
        f"- **Trials per task:** `{args.trials}`",
        f"- **Overall billed token reduction:** **{overall_red}%** ({tot_b:.1f} -> {tot_h:.1f} tokens)",
        "",
        "| Task | Base In/Out | Harness In/Out | Reduction | Base Pass | Harness Pass | Latency (Base -> Harness ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        lines.append(
            f"| `{r.task_id}` | {r.baseline_input_tokens}/{r.baseline_output_tokens} | "
            f"{r.harness_input_tokens}/{r.harness_output_tokens} | **{r.total_reduction_pct}%** | "
            f"{r.baseline_pass_rate_pct}% | {r.harness_pass_rate_pct}% | "
            f"{r.baseline_latency_ms} -> {r.harness_latency_ms} |"
        )
    md = "\n".join(lines) + "\n"
    (bench_dir / "live_gemini_report.md").write_text(md, encoding="utf-8", newline="\n")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
