from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from .filters import filter_text
from .tokens import estimate_tokens


@dataclass(frozen=True)
class CompressionResult:
    raw_text: str
    compressed_text: str
    raw_tokens: int
    compressed_tokens: int
    cache_safe: bool
    backend: str

    @property
    def saved_tokens(self) -> int:
        return max(0, self.raw_tokens - self.compressed_tokens)

    @property
    def reduction_pct(self) -> float:
        if self.raw_tokens == 0:
            return 0.0
        return round((self.saved_tokens / self.raw_tokens) * 100.0, 2)


def _summarize_json(value: Any, max_items: int, max_str: int, depth: int = 0) -> Any:
    if depth >= 4:
        return "..."
    if isinstance(value, str):
        if len(value) <= max_str:
            return value
        return f"{value[:max_str]}... (+{len(value) - max_str} chars)"
    if isinstance(value, list):
        if len(value) <= max_items:
            return [_summarize_json(v, max_items, max_str, depth + 1) for v in value]
        head = [_summarize_json(v, max_items, max_str, depth + 1) for v in value[:max_items]]
        head.append(f"... (+{len(value) - max_items} more item(s))")
        return head
    if isinstance(value, dict):
        items = list(value.items())
        out: dict[str, Any] = {}
        for k, v in items[: max_items * 4]:
            out[str(k)] = _summarize_json(v, max_items, max_str, depth + 1)
        if len(items) > max_items * 4:
            out["__omitted_keys__"] = len(items) - (max_items * 4)
        return out
    return value


def compress_payload(
    text: str,
    *,
    cache_safe: bool = True,
    max_items: int = 3,
    max_str: int = 120,
    max_lines: int = 50,
    backend: str = "builtin",
) -> CompressionResult:
    """Compress oversized JSON or tool payloads out-of-band without mutating prior history."""
    raw_tokens = estimate_tokens(text)
    stripped = text.strip()
    if not stripped:
        return CompressionResult(text, "", 0, 0, cache_safe, backend)

    if stripped[0] in "{[":
        try:
            parsed = json.loads(stripped)
            summarized = _summarize_json(parsed, max_items=max_items, max_str=max_str)
            compressed = json.dumps(summarized, indent=2, ensure_ascii=False)
            if len(compressed) >= len(text):
                compressed = text
            return CompressionResult(
                raw_text=text,
                compressed_text=compressed,
                raw_tokens=raw_tokens,
                compressed_tokens=estimate_tokens(compressed),
                cache_safe=cache_safe,
                backend=backend,
            )
        except json.JSONDecodeError:
            pass

    filtered = filter_text(text, max_lines=max_lines, backend=backend)
    return CompressionResult(
        raw_text=text,
        compressed_text=filtered.filtered_text,
        raw_tokens=raw_tokens,
        compressed_tokens=filtered.filtered_tokens,
        cache_safe=cache_safe,
        backend=backend,
    )
