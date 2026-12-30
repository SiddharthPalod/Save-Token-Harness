from __future__ import annotations

from dataclasses import dataclass
import re
import shutil
import subprocess
from typing import Protocol, Sequence

from .tokens import estimate_tokens

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_PROGRESS_RE = re.compile(r"^\s*(?:\[?[#=\->.]+\]?\s*\d+%|\d+/\d+\s+\[.*\]|Downloading|Resolving|Fetching)\b")
_PASSING_TEST_RE = re.compile(r"^(?:test_[\w.]+.*?\.\.\.\s*ok|PASS\s+|✓\s+|\s*ok\s+\d+\s+)")
_BOILERPLATE_PREFIX_RE = re.compile(r"^(Created|Updated|OK:\s+Found|Initialized)\s+")
_SEPARATOR_RE = re.compile(r"^[-=_*]{4,}(?:\s+[-=_*]{4,})*$")
_MULTI_SPACE_RE = re.compile(r"(?<=\S) {3,}")
_IMPORTANT_RE = re.compile(
    r"(?i)(?:[a-z_]*(?:error|exception)\b"
    r"|\b(?:fail(?:ed|ure)?|traceback|warn(?:ing)?|fatal|panic|assert|critical"
    r"|denied|refused|timed?\s*out|segfault|killed|not\s+found|invalid|unexpected|mismatch)\b"
    r"|^\s*E\s+|File\s+\".*?\",\s+line\s+\d+)"
)


@dataclass(frozen=True)
class FilterResult:
    raw_text: str
    filtered_text: str
    raw_tokens: int
    filtered_tokens: int
    backend: str
    exit_code: int = 0

    @property
    def saved_tokens(self) -> int:
        return max(0, self.raw_tokens - self.filtered_tokens)

    @property
    def reduction_pct(self) -> float:
        if self.raw_tokens == 0:
            return 0.0
        return round((self.saved_tokens / self.raw_tokens) * 100.0, 2)


class CommandFilterBackend(Protocol):
    """Strategy interface for running and optionally condensing a CLI command."""

    def execute(self, command: Sequence[str], max_lines: int) -> FilterResult: ...


def _run_subprocess(command: Sequence[str]) -> tuple[str, int]:
    proc = subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    return combined, proc.returncode


class _PassthroughBackend:
    def __init__(self, name: str) -> None:
        self._name = name

    def execute(self, command: Sequence[str], max_lines: int) -> FilterResult:
        raw, code = _run_subprocess(command)
        tokens = estimate_tokens(raw)
        return FilterResult(raw, raw, tokens, tokens, self._name, exit_code=code)


class _RtkBackend:
    def execute(self, command: Sequence[str], max_lines: int) -> FilterResult:
        if not shutil.which("rtk"):
            return _BuiltinBackend().execute(command, max_lines)
        return _PassthroughBackend("rtk").execute(["rtk", *command], max_lines)


class _BuiltinBackend:
    def execute(self, command: Sequence[str], max_lines: int) -> FilterResult:
        raw, code = _run_subprocess(command)
        res = filter_text(raw, max_lines=max_lines, backend="builtin")
        if code != 0 and not res.filtered_text.strip():
            tokens = estimate_tokens(raw)
            return FilterResult(raw, raw, tokens, tokens, "builtin", exit_code=code)
        return FilterResult(
            raw_text=res.raw_text,
            filtered_text=res.filtered_text,
            raw_tokens=res.raw_tokens,
            filtered_tokens=res.filtered_tokens,
            backend=res.backend,
            exit_code=code,
        )


_FILTER_BACKENDS: dict[str, CommandFilterBackend] = {
    "rtk": _RtkBackend(),
    "builtin": _BuiltinBackend(),
    "none": _PassthroughBackend("none"),
}


def filter_text(text: str, max_lines: int = 60, backend: str = "builtin") -> FilterResult:
    """Condense noisy CLI/test/build output while preserving errors, warnings, and summaries."""
    cleaned = _ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = cleaned.splitlines()
    if not lines:
        return FilterResult(text, "", 0, 0, backend)

    kept: list[str] = []
    omitted_progress = 0
    omitted_passing = 0
    repeated_count = 0
    prev_key: str | None = None

    for line in lines:
        stripped = line.strip()
        if not stripped or _SEPARATOR_RE.match(stripped):
            continue
        if _PROGRESS_RE.match(stripped):
            omitted_progress += 1
            continue
        if _PASSING_TEST_RE.match(stripped) and not _IMPORTANT_RE.search(stripped):
            omitted_passing += 1
            continue

        compact_line = _MULTI_SPACE_RE.sub("  ", line.rstrip())
        bp_match = _BOILERPLATE_PREFIX_RE.match(stripped)
        line_key = (
            f"__bp__:{bp_match.group(1)}"
            if bp_match and not _IMPORTANT_RE.search(stripped)
            else stripped
        )
        if line_key == prev_key:
            repeated_count += 1
            continue
        if repeated_count > 0:
            kept.append(f"... ({repeated_count} similar/identical line(s) omitted)")
            repeated_count = 0
        kept.append(compact_line)
        prev_key = line_key

    if repeated_count > 0:
        kept.append(f"... ({repeated_count} similar/identical line(s) omitted)")

    important_indices = {i for i, line in enumerate(kept) if _IMPORTANT_RE.search(line)}
    effective_limit = max_lines if important_indices else min(max_lines, 24)
    if len(kept) > effective_limit:
        head_count = max(4, effective_limit // 3)
        tail_count = max(6, effective_limit // 2)
        selected = set(range(head_count)) | set(range(len(kept) - tail_count, len(kept)))
        for idx in important_indices:
            selected.update(range(max(0, idx - 3), min(len(kept), idx + 4)))

        condensed: list[str] = []
        last_idx = -1
        for idx in sorted(selected):
            if last_idx != -1 and idx > last_idx + 1:
                condensed.append(f"... ({idx - last_idx - 1} line(s) omitted)")
            condensed.append(kept[idx])
            last_idx = idx
        kept = condensed

    notices: list[str] = []
    if omitted_passing:
        notices.append(f"{omitted_passing} passing test line(s)")
    if omitted_progress:
        notices.append(f"{omitted_progress} progress line(s)")
    if notices:
        kept.append(f"[token-harness filter: omitted {', '.join(notices)}]")

    filtered = "\n".join(kept)
    return FilterResult(
        raw_text=text,
        filtered_text=filtered,
        raw_tokens=estimate_tokens(text),
        filtered_tokens=estimate_tokens(filtered),
        backend=backend,
    )


def run_filtered_command(
    command: Sequence[str],
    preferred_filter: str = "rtk",
    max_lines: int = 60,
) -> FilterResult:
    """Execute a command using the configured filter backend strategy."""
    if not command:
        raise ValueError("command must not be empty")
    backend = _FILTER_BACKENDS.get(preferred_filter, _FILTER_BACKENDS["builtin"])
    return backend.execute(command, max_lines)
