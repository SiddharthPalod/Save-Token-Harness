from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import time
from typing import Any, Callable, Iterable, Iterator, Protocol, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .compressor import compress_payload
from .security import redact_text
from .tokens import estimate_tokens

_FORWARDED_HEADERS = ("Authorization", "x-api-key", "anthropic-version")


@dataclass(frozen=True)
class ProxyConfig:
    host: str = "127.0.0.1"
    port: int = 8787
    upstream_url: str | None = None
    cache_safe: bool = True
    redact_secrets: bool = False
    max_lines: int = 50
    telemetry_path: Path | None = None
    tenant_keys: dict[str, str] | None = None
    route_model: str | None = None
    extra_secret_patterns: tuple[tuple[str, re.Pattern[str]], ...] = ()


@dataclass(frozen=True)
class ProxyResponse:
    status: int
    content_type: str
    body: bytes


class UsageExtractor(Protocol):
    """Extracts provider token and KV-cache metrics from a response payload."""

    def extract(self, data: dict[str, Any]) -> dict[str, object] | None: ...


class _StandardUsageExtractor:
    """Handles OpenAI (`prompt_tokens`) and Anthropic (`input_tokens`) usage schemas."""

    def extract(self, data: dict[str, Any]) -> dict[str, object] | None:
        usage = data.get("usage")
        if not isinstance(usage, dict):
            return None
        prompt_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
        cached = int(
            usage.get("cache_read_input_tokens")
            or (details.get("cached_tokens") if isinstance(details, dict) else 0)
            or 0
        )
        cache_write = int(usage.get("cache_creation_input_tokens") or 0)
        total_in = (
            prompt_tokens
            if "prompt_tokens" in usage and prompt_tokens >= cached
            else prompt_tokens + cached + cache_write
        )
        return _usage_summary(total_in, cached, cache_write, output_tokens)


class _GeminiUsageExtractor:
    """Handles Gemini / Google Antigravity `usageMetadata` schemas."""

    def extract(self, data: dict[str, Any]) -> dict[str, object] | None:
        meta = data.get("usageMetadata")
        if not isinstance(meta, dict):
            return None
        return _usage_summary(
            int(meta.get("promptTokenCount") or 0),
            int(meta.get("cachedContentTokenCount") or 0),
            0,
            int(meta.get("candidatesTokenCount") or 0),
        )


_USAGE_EXTRACTORS: tuple[UsageExtractor, ...] = (
    _StandardUsageExtractor(),
    _GeminiUsageExtractor(),
)


def _usage_summary(
    input_tokens: int,
    cached_tokens: int,
    cache_write_tokens: int,
    output_tokens: int,
) -> dict[str, object]:
    kv_ratio = round((cached_tokens / input_tokens), 4) if input_tokens > 0 else 0.0
    return {
        "provider_input_tokens": input_tokens,
        "provider_cached_tokens": cached_tokens,
        "provider_cache_write_tokens": cache_write_tokens,
        "provider_output_tokens": output_tokens,
        "kv_cache_hit_ratio": kv_ratio,
    }


def _safe_parse_json(raw_body: bytes) -> dict[str, Any] | None:
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_provider_usage(resp_body: bytes) -> dict[str, object]:
    data = _safe_parse_json(resp_body)
    if data is None:
        return {}
    routed_model = data.get("model")
    extra: dict[str, object] = {"routed_model": str(routed_model)} if routed_model else {}
    for extractor in _USAGE_EXTRACTORS:
        extracted = extractor.extract(data)
        if extracted is not None:
            return {**extracted, **extra}
    return extra


def _extract_sse_chunk_usage(raw_line: bytes) -> dict[str, object]:
    """Extract usage fields from a single SSE `data: {...}` line (OpenAI/Anthropic/Gemini)."""
    text = raw_line.decode("utf-8", errors="replace").strip()
    if not text.startswith("data:"):
        return {}
    payload_str = text[5:].strip()
    if not payload_str or payload_str == "[DONE]":
        return {}
    data = _safe_parse_json(payload_str.encode("utf-8"))
    if data is None:
        return {}
    # Anthropic `message_start` nests `usage` under `message`.
    if isinstance(data.get("message"), dict) and "usage" in data["message"]:
        data = data["message"]
    for extractor in _USAGE_EXTRACTORS:
        extracted = extractor.extract(data)
        if extracted is not None:
            return extracted
    return {}


def stream_sse_and_collect_usage(
    chunks: Iterable[bytes],
    on_complete: Callable[[dict[str, object]], None] | None = None,
) -> Iterator[bytes]:
    """Yield SSE chunks pass-through while capturing final provider usage metrics."""
    merged_usage: dict[str, object] = {}
    for chunk in chunks:
        for line in chunk.splitlines():
            extracted = _extract_sse_chunk_usage(line)
            if extracted:
                for key, val in extracted.items():
                    if val or key not in merged_usage:
                        merged_usage[key] = val
        yield chunk
    if on_complete is not None:
        on_complete(merged_usage)


class UpstreamTransport(Protocol):
    """Abstracts how transformed requests reach an upstream provider or dry-run sink."""

    def send(
        self,
        path: str,
        transformed_payload: dict[str, Any],
        headers: dict[str, str],
        stats: dict[str, object],
        latency_ms: float,
    ) -> ProxyResponse: ...


class DryRunTransport:
    def __init__(self, telemetry_path: Path | None) -> None:
        self._telemetry_path = telemetry_path

    def send(
        self,
        path: str,
        transformed_payload: dict[str, Any],
        headers: dict[str, str],
        stats: dict[str, object],
        latency_ms: float,
    ) -> ProxyResponse:
        telemetry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "path": path,
            "latency_ms": latency_ms,
            **stats,
        }
        _record_telemetry(self._telemetry_path, telemetry)
        body = json.dumps(
            {"dry_run": True, "telemetry": telemetry, "transformed_payload": transformed_payload}
        ).encode("utf-8")
        return ProxyResponse(200, "application/json", body)


class HttpUpstreamTransport:
    def __init__(
        self,
        upstream_url: str,
        sender: Callable[[str, bytes, dict[str, str]], tuple[int, str, bytes]] | None = None,
    ) -> None:
        self._upstream_url = upstream_url.rstrip("/")
        self._sender = sender or self._urllib_send

    def send(
        self,
        path: str,
        transformed_payload: dict[str, Any],
        headers: dict[str, str],
        stats: dict[str, object],
        latency_ms: float,
    ) -> ProxyResponse:
        forward_headers = {"Content-Type": "application/json"}
        for hdr in _FORWARDED_HEADERS:
            if hdr in headers:
                forward_headers[hdr] = headers[hdr]
        status, content_type, body = self._sender(
            self._upstream_url + path,
            json.dumps(transformed_payload).encode("utf-8"),
            forward_headers,
        )
        return ProxyResponse(status, content_type, body)

    @staticmethod
    def _urllib_send(
        target_url: str,
        encoded_body: bytes,
        forward_headers: dict[str, str],
    ) -> tuple[int, str, bytes]:
        req = Request(target_url, data=encoded_body, headers=forward_headers, method="POST")
        try:
            with urlopen(req, timeout=60) as resp:
                return resp.status, resp.headers.get("Content-Type", "application/json"), resp.read()
        except HTTPError as exc:
            ctype = (
                exc.headers.get("Content-Type", "application/json")
                if exc.headers
                else "application/json"
            )
            return exc.code, ctype, exc.read()
        except URLError as exc:
            err = json.dumps({"error": f"Upstream unreachable: {exc.reason}"}).encode("utf-8")
            return 502, "application/json", err


def _process_tool_text(
    text: str,
    *,
    compress: bool,
    cache_safe: bool,
    redact_secrets: bool,
    max_lines: int,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> tuple[str, int, int, int]:
    raw_tokens = estimate_tokens(text)
    updated = text
    redacted = 0
    if redact_secrets:
        updated, redacted = redact_text(updated, extra_patterns=extra_patterns)
    if compress and len(updated) > 200:
        updated = compress_payload(updated, cache_safe=cache_safe, max_lines=max_lines).compressed_text
    return updated, raw_tokens, estimate_tokens(updated), redacted


def transform_request_payload(
    payload: dict[str, Any],
    *,
    cache_safe: bool = True,
    redact_secrets: bool = False,
    max_lines: int = 50,
    route_model: str | None = None,
    extra_secret_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> tuple[dict[str, Any], dict[str, object]]:
    """Compress trailing tool outputs, optionally route model, and scrub secrets."""
    transformed = json.loads(json.dumps(payload))
    if route_model:
        transformed["model"] = route_model
    messages = transformed.get("messages")
    if not isinstance(messages, list):
        return transformed, {
            "raw_tokens": 0,
            "compressed_tokens": 0,
            "saved_tokens": 0,
            "secrets_redacted": 0,
            "cache_safe": cache_safe,
        }

    total_raw = 0
    total_comp = 0
    total_redacted = 0
    last_idx = len(messages) - 1

    for idx, msg in enumerate(messages):
        if not isinstance(msg, dict):
            continue
        compress_turn = (not cache_safe) or (idx == last_idx)
        content = msg.get("content")

        if msg.get("role") == "tool" and isinstance(content, str):
            new_text, r_tok, c_tok, red = _process_tool_text(
                content,
                compress=compress_turn,
                cache_safe=cache_safe,
                redact_secrets=redact_secrets,
                max_lines=max_lines,
                extra_patterns=extra_secret_patterns,
            )
            msg["content"] = new_text
            total_raw += r_tok
            total_comp += c_tok
            total_redacted += red
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_result" and isinstance(block.get("content"), str):
                    new_text, r_tok, c_tok, red = _process_tool_text(
                        block["content"],
                        compress=compress_turn,
                        cache_safe=cache_safe,
                        redact_secrets=redact_secrets,
                        max_lines=max_lines,
                        extra_patterns=extra_secret_patterns,
                    )
                    block["content"] = new_text
                    total_raw += r_tok
                    total_comp += c_tok
                    total_redacted += red
                elif redact_secrets and isinstance(block.get("text"), str):
                    block["text"], red = redact_text(
                        block["text"], extra_patterns=extra_secret_patterns
                    )
                    total_redacted += red
        elif redact_secrets and isinstance(content, str):
            msg["content"], red = redact_text(content, extra_patterns=extra_secret_patterns)
            total_redacted += red

    return transformed, {
        "raw_tokens": total_raw,
        "compressed_tokens": total_comp,
        "saved_tokens": max(0, total_raw - total_comp),
        "secrets_redacted": total_redacted,
        "cache_safe": cache_safe,
    }


def _record_telemetry(path: Path | None, entry: dict[str, object]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry) + "\n")


def _authenticate_tenant(
    config: ProxyConfig,
    headers: dict[str, str],
) -> tuple[str | None, ProxyResponse | None]:
    if not config.tenant_keys:
        return "default", None
    lower_headers = {k.lower(): v for k, v in headers.items()}
    token = lower_headers.get("x-harness-key", "").strip()
    tenant = config.tenant_keys.get(token)
    if not tenant:
        err = json.dumps({"error": "Unauthorized: invalid or missing X-Harness-Key"}).encode("utf-8")
        return None, ProxyResponse(401, "application/json", err)
    return tenant, None


def handle_proxy_post(
    config: ProxyConfig,
    path: str,
    headers: dict[str, str],
    raw_body: bytes,
    *,
    upstream_sender: Callable[[str, bytes, dict[str, str]], tuple[int, str, bytes]] | None = None,
) -> tuple[int, str, bytes]:
    """Process a POST request through the configured transport and record telemetry."""
    t0 = time.perf_counter()
    tenant, auth_err = _authenticate_tenant(config, headers)
    if auth_err is not None:
        return auth_err.status, auth_err.content_type, auth_err.body

    payload = _safe_parse_json(raw_body)
    if payload is None:
        return 400, "application/json", json.dumps({"error": "Invalid JSON body"}).encode("utf-8")

    transformed, stats = transform_request_payload(
        payload,
        cache_safe=config.cache_safe,
        redact_secrets=config.redact_secrets,
        max_lines=config.max_lines,
        route_model=config.route_model,
        extra_secret_patterns=config.extra_secret_patterns,
    )
    stats = {"tenant": tenant, **stats}
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    if not config.upstream_url:
        res = DryRunTransport(config.telemetry_path).send(
            path, transformed, headers, stats, latency_ms
        )
        return res.status, res.content_type, res.body

    transport = HttpUpstreamTransport(config.upstream_url, sender=upstream_sender)
    res = transport.send(path, transformed, headers, stats, latency_ms)
    total_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    _record_telemetry(
        config.telemetry_path,
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "path": path,
            "status": res.status,
            "latency_ms": total_ms,
            **stats,
            **_extract_provider_usage(res.body),
        },
    )
    return res.status, res.content_type, res.body


def handle_proxy_stream(
    config: ProxyConfig,
    path: str,
    headers: dict[str, str],
    raw_body: bytes,
    *,
    chunk_source: Callable[[str, bytes, dict[str, str]], tuple[int, str, Iterable[bytes]]] | None = None,
) -> tuple[int, str, Iterator[bytes]]:
    """Stream an SSE response pass-through and log telemetry once the stream completes."""
    t0 = time.perf_counter()
    tenant, auth_err = _authenticate_tenant(config, headers)
    if auth_err is not None:
        return auth_err.status, auth_err.content_type, iter((auth_err.body,))

    payload = _safe_parse_json(raw_body)
    if payload is None:
        err = json.dumps({"error": "Invalid JSON body"}).encode("utf-8")
        return 400, "application/json", iter((err,))

    transformed, stats = transform_request_payload(
        payload,
        cache_safe=config.cache_safe,
        redact_secrets=config.redact_secrets,
        max_lines=config.max_lines,
        route_model=config.route_model,
        extra_secret_patterns=config.extra_secret_patterns,
    )
    stats = {"tenant": tenant, **stats}
    if not config.upstream_url:
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        res = DryRunTransport(config.telemetry_path).send(
            path, transformed, headers, stats, latency_ms
        )
        return res.status, res.content_type, iter((res.body,))

    forward_headers = {"Content-Type": "application/json"}
    for hdr in _FORWARDED_HEADERS:
        if hdr in headers:
            forward_headers[hdr] = headers[hdr]
    target_url = config.upstream_url.rstrip("/") + path
    encoded = json.dumps(transformed).encode("utf-8")

    if chunk_source is not None:
        status, content_type, raw_chunks = chunk_source(target_url, encoded, forward_headers)
    else:
        req = Request(target_url, data=encoded, headers=forward_headers, method="POST")
        try:
            resp = urlopen(req, timeout=60)
            status = resp.status
            content_type = resp.headers.get("Content-Type", "text/event-stream")
            raw_chunks = iter(resp.readline, b"")
        except HTTPError as exc:
            return exc.code, "application/json", iter((exc.read(),))
        except URLError as exc:
            err = json.dumps({"error": f"Upstream unreachable: {exc.reason}"}).encode("utf-8")
            return 502, "application/json", iter((err,))

    def _on_complete(usage: dict[str, object]) -> None:
        _record_telemetry(
            config.telemetry_path,
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "path": path,
                "status": status,
                "stream": True,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                **stats,
                **usage,
            },
        )

    return status, content_type, stream_sse_and_collect_usage(raw_chunks, on_complete=_on_complete)


def create_proxy_server(config: ProxyConfig) -> ThreadingHTTPServer:
    """Create a local HTTP proxy server for OpenAI/Anthropic/Gemini-compatible endpoints."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            hdrs = dict(self.headers.items())
            parsed = _safe_parse_json(raw_body)
            if parsed is not None and parsed.get("stream") is True and config.upstream_url:
                status, content_type, chunks = handle_proxy_stream(
                    config, self.path, hdrs, raw_body
                )
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                for chunk in chunks:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                return

            status, content_type, resp_body = handle_proxy_post(
                config, self.path, hdrs, raw_body
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(resp_body)))
            self.end_headers()
            self.wfile.write(resp_body)

    return ThreadingHTTPServer((config.host, config.port), Handler)


def run_proxy(config: ProxyConfig) -> int:
    server = create_proxy_server(config)
    mode = f"forwarding to {config.upstream_url}" if config.upstream_url else "dry-run mode"
    print(
        f"token-harness proxy listening on http://{config.host}:{server.server_port} ({mode})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
