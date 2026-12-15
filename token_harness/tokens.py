from __future__ import annotations

import math

try:
    import tiktoken as _tiktoken  # type: ignore[import-not-found]
except ImportError:
    _tiktoken = None

_ENCODING = None
_ENCODING_CHECKED = False


def _get_encoding():
    global _ENCODING, _ENCODING_CHECKED
    if _ENCODING_CHECKED:
        return _ENCODING
    _ENCODING_CHECKED = True
    if _tiktoken is None:
        return None
    for name in ("o200k_base", "cl100k_base"):
        try:
            _ENCODING = _tiktoken.get_encoding(name)
            return _ENCODING
        except Exception:  # noqa: BLE001
            continue
    return None


def tokenizer_backend() -> str:
    """Return the active token counting backend."""
    return "tiktoken" if _get_encoding() is not None else "heuristic_chars_per_4"


def estimate_tokens(text: str) -> int:
    """Count tokens using tiktoken if cached/available, otherwise ~4 chars/token heuristic."""
    if not text:
        return 0
    enc = _get_encoding()
    if enc is not None:
        return max(1, len(enc.encode(text)))
    return max(1, math.ceil(len(text) / 4))
