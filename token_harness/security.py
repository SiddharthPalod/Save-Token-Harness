from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import re
from typing import Iterable, Sequence

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_or_anthropic_key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("bearer_token", re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._-]{16,}")),
)
_HIGH_ENTROPY_ASSIGN_RE = re.compile(
    r"""(?i)\b(?:api_key|secret|token|password|private_key)\b\s*[:=]\s*["']([A-Za-z0-9+/=_-]{20,})["']"""
)
_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".next"}


@dataclass(frozen=True)
class SecretFinding:
    path: str
    line: int
    kind: str
    preview: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def shannon_entropy(value: str) -> float:
    """Compute Shannon entropy (bits per character) for secret detection."""
    if not value:
        return 0.0
    length = len(value)
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def load_custom_patterns(path: Path) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Load custom org secret regex rules from a JSON dict or newline-delimited file."""
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return ()
    if raw[0] == "{":
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Custom secret rules JSON must be an object of {name: regex}")
        return tuple((str(name), re.compile(str(pat))) for name, pat in data.items())
    return tuple(
        (f"custom_rule_{idx}", re.compile(line.strip()))
        for idx, line in enumerate(raw.splitlines(), start=1)
        if line.strip() and not line.strip().startswith("#")
    )


def redact_text(
    text: str,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> tuple[str, int]:
    """Scrub known API keys, Bearer tokens, and org rules from text."""
    count = 0
    out = text
    for _, pattern in (*_SECRET_PATTERNS, *extra_patterns):
        out, n = pattern.subn(
            lambda m: (m.group(1) + "[REDACTED]") if m.lastindex else "[REDACTED]",
            out,
        )
        count += n
    return out, count


def scan_text(
    text: str,
    path: str = "<stdin>",
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> list[SecretFinding]:
    """Scan text for credential signatures, org rules, and high-entropy secret assignments."""
    findings: list[SecretFinding] = []
    all_patterns = (*_SECRET_PATTERNS, *extra_patterns)
    for line_no, line in enumerate(text.splitlines(), start=1):
        matched = False
        for kind, pattern in all_patterns:
            if pattern.search(line):
                redacted, _ = redact_text(line.strip(), extra_patterns=extra_patterns)
                findings.append(SecretFinding(path, line_no, kind, redacted[:100]))
                matched = True
                break
        if matched:
            continue
        assign = _HIGH_ENTROPY_ASSIGN_RE.search(line)
        if assign and shannon_entropy(assign.group(1)) >= 3.5:
            findings.append(SecretFinding(path, line_no, "high_entropy_secret", line.strip()[:60]))
    return findings


def _iter_scannable_files(root: Path, max_files: int) -> Iterable[Path]:
    count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix in {".pyc", ".whl", ".gz", ".png", ".jpg", ".zip"}:
            continue
        if any(part in _SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        yield path
        count += 1
        if count >= max_files:
            break


def scan_workspace(
    root: Path,
    max_files: int = 500,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> list[SecretFinding]:
    """Scan workspace files locally for leaked credentials and high-entropy secrets."""
    resolved = root.resolve()
    findings: list[SecretFinding] = []
    for file_path in _iter_scannable_files(resolved, max_files=max_files):
        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rel = file_path.relative_to(resolved).as_posix()
        findings.extend(scan_text(content, path=rel, extra_patterns=extra_patterns))
    return findings
