import io
import json
import tempfile
import unittest
from pathlib import Path

from token_harness.cli import main
from token_harness.indexer import build_index, lookup_symbol, render_tiered_context, verify_symbols
from token_harness.mcp_server import serve_stdio
from token_harness.proxy import (
    ProxyConfig,
    handle_proxy_post,
    handle_proxy_stream,
    transform_request_payload,
)
from token_harness.security import load_custom_patterns, scan_workspace


class EnterpriseTests(unittest.TestCase):
    def test_mcp_stdio_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "app.py").write_text(
                "def calculate_total(items):\n    return sum(items)\n",
                encoding="utf-8",
            )
            requests = "\n".join(
                [
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {
                                "name": "lookup_symbol",
                                "arguments": {"symbol": "calculate_total", "include_source": True},
                            },
                        }
                    ),
                ]
            ) + "\n"
            out = io.StringIO()
            self.assertEqual(serve_stdio(root, stdin=io.StringIO(requests), stdout=out), 0)
            responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
            self.assertEqual(len(responses), 3)
            self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "token-harness-mcp")
            tool_names = {t["name"] for t in responses[1]["result"]["tools"]}
            self.assertEqual(
                tool_names,
                {
                    "repo_map",
                    "lookup_symbol",
                    "filter_command",
                    "compress_payload",
                    "get_tiered_context",
                    "verify_symbols",
                    "scan_secrets",
                },
            )
            self.assertIn("return sum(items)", responses[2]["result"]["content"][0]["text"])

    def test_init_generates_mcp_configs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(main(["init", directory]), 0)
            self.assertTrue((root / ".mcp.json").is_file())
            self.assertTrue((root / ".cursor/mcp.json").is_file())
            self.assertEqual(main(["doctor", directory]), 0)

    def test_external_jsonl_suite_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "mod.py").write_text(
                "def solve(x):\n    return x + 1\n" + ("\n# filler" * 80),
                encoding="utf-8",
            )
            suite = root / "suite.jsonl"
            noisy = "\n".join(f"test_{i} ... ok" for i in range(40)) + "\nAssertionError: bad\n"
            suite.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "instance_id": "swe__demo-1",
                                "problem_statement": "Fix solve() return value",
                                "files": ["mod.py"],
                                "target_symbols": ["solve"],
                                "command_output": noisy,
                                "expected_patterns": ["AssertionError: bad"],
                            }
                        ),
                        json.dumps(
                            {
                                "task_id": "tbench__demo-2",
                                "instruction": "Inspect missing pattern",
                                "command_output": "all ok\n",
                                "expected_patterns": ["NONEXISTENT_DIAGNOSTIC"],
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            out_dir = root / "reports"
            self.assertEqual(
                main(
                    [
                        "bench",
                        directory,
                        "--suite",
                        str(suite),
                        "--trials",
                        "4",
                        "--output-dir",
                        str(out_dir),
                    ]
                ),
                0,
            )
            report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(report["tasks"]), 2)
            self.assertEqual(report["tasks"][0]["pass_rate"], 100.0)
            self.assertEqual(report["tasks"][1]["pass_rate"], 0.0)
            self.assertEqual(report["summary"]["overall_pass_rate_pct"], 50.0)

    def test_proxy_cache_safe_redaction_and_forwarding(self):
        early_tool = "\n".join(f"test_old_{i} ... ok" for i in range(40))
        latest_tool = "\n".join(f"test_new_{i} ... ok" for i in range(40)) + "\nFAIL: x\n"
        payload = {
            "model": "gpt-4o",
            "messages": [
                {"role": "tool", "content": early_tool},
                {"role": "user", "content": "Use key sk-abcdefghijklmnopqrstuvwxyz123456"},
                {"role": "tool", "content": latest_tool},
            ],
        }
        transformed, stats = transform_request_payload(
            payload, cache_safe=True, redact_secrets=True
        )
        # Prefix message stays untouched in cache_safe mode; trailing tool message is compressed.
        self.assertEqual(transformed["messages"][0]["content"], early_tool)
        self.assertLess(len(transformed["messages"][2]["content"]), len(latest_tool))
        self.assertIn("[REDACTED]", transformed["messages"][1]["content"])
        self.assertEqual(stats["secrets_redacted"], 1)

        def fake_upstream(target_url, encoded_body, forward_headers):
            body = json.loads(encoded_body.decode("utf-8"))
            self.assertTrue(target_url.endswith("/v1/chat/completions"))
            self.assertEqual(forward_headers["Authorization"], "Bearer test-token")
            resp = json.dumps(
                {"echo_url": target_url, "msg_count": len(body["messages"])}
            ).encode("utf-8")
            return 200, "application/json", resp

        with tempfile.TemporaryDirectory() as directory:
            telemetry_file = Path(directory) / "telemetry.jsonl"
            cfg = ProxyConfig(
                upstream_url="https://api.example.com",
                cache_safe=True,
                redact_secrets=True,
                telemetry_path=telemetry_file,
            )
            status, content_type, resp_body = handle_proxy_post(
                cfg,
                "/v1/chat/completions",
                {"Authorization": "Bearer test-token"},
                json.dumps(payload).encode("utf-8"),
                upstream_sender=fake_upstream,
            )
            self.assertEqual(status, 200)
            self.assertEqual(content_type, "application/json")
            data = json.loads(resp_body.decode("utf-8"))
            self.assertEqual(data["msg_count"], 3)
            self.assertTrue(telemetry_file.is_file())
            logged = json.loads(telemetry_file.read_text(encoding="utf-8").splitlines()[0])
            self.assertGreater(logged["saved_tokens"], 0)
            self.assertEqual(logged["secrets_redacted"], 1)

    def test_provider_usage_capture_and_audit(self):
        payload = {"messages": [{"role": "tool", "content": "x\n" * 120}]}

        def gemini_upstream(target_url, encoded_body, forward_headers):
            resp = json.dumps(
                {
                    "usageMetadata": {
                        "promptTokenCount": 1000,
                        "cachedContentTokenCount": 800,
                        "candidatesTokenCount": 120,
                    }
                }
            ).encode("utf-8")
            return 200, "application/json", resp

        with tempfile.TemporaryDirectory() as directory:
            telemetry_file = Path(directory) / "telemetry.jsonl"
            cfg = ProxyConfig(
                upstream_url="https://generativelanguage.googleapis.com",
                cache_safe=True,
                telemetry_path=telemetry_file,
            )
            status, _, _ = handle_proxy_post(
                cfg,
                "/v1beta/models/gemini:generateContent",
                {},
                json.dumps(payload).encode("utf-8"),
                upstream_sender=gemini_upstream,
            )
            self.assertEqual(status, 200)
            out_dir = Path(directory) / "benchmarks"
            self.assertEqual(
                main(["audit", "--telemetry-file", str(telemetry_file), "--output-dir", str(out_dir)]),
                0,
            )
            audit = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
            self.assertEqual(audit["summary"]["provider_input_tokens"], 1000)
            self.assertEqual(audit["summary"]["provider_cached_tokens"], 800)
            self.assertEqual(audit["summary"]["live_kv_cache_hit_ratio"], 0.8)

    def test_multilang_symbol_indexing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "app.ts").write_text(
                "export class Service {\n  run() {}\n}\nexport function compute(x: number) {\n  return x + 1;\n}\n",
                encoding="utf-8",
            )
            (root / "main.go").write_text(
                "package main\nfunc HandleRequest(id int) int {\n  return id\n}\n",
                encoding="utf-8",
            )
            (root / "lib.rs").write_text(
                "pub struct Engine {\n  val: i32,\n}\npub fn start_engine() {\n  println!(\"ok\");\n}\n",
                encoding="utf-8",
            )
            names = {e.name for e in build_index(root)}
            self.assertTrue({"Service", "compute", "HandleRequest", "Engine", "start_engine"} <= names)
            hits = lookup_symbol(root, "HandleRequest", include_source=True)
            self.assertEqual(len(hits), 1)
            self.assertIn("return id", hits[0]["source"])

    def test_live_bench_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            suite = root / "live.jsonl"
            suite.write_text(
                json.dumps(
                    {
                        "task_id": "live-1",
                        "instruction": "echo ok",
                        "test_cmd": "python -c \"assert 1 + 1 == 2\"",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            out_dir = root / "benchmarks"
            self.assertEqual(
                main(
                    [
                        "bench",
                        directory,
                        "--suite",
                        str(suite),
                        "--live",
                        "--agent-cmd",
                        "python -c \"import sys; sys.stdin.read()\"",
                        "--trials",
                        "2",
                        "--output-dir",
                        str(out_dir),
                    ]
                ),
                0,
            )
            report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["tasks"][0]["pass_rate"], 100.0)

    def test_index_cache_persists_and_invalidates_on_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "mod.py"
            target.write_text("def first_fn():\n    return 1\n", encoding="utf-8")

            first = build_index(root)
            self.assertEqual([e.name for e in first], ["first_fn"])
            self.assertTrue((root / ".token_harness_index.json").is_file())

            # Second call hits cache cleanly
            second = build_index(root)
            self.assertEqual([e.name for e in second], ["first_fn"])

            # Modifying file invalidates that entry
            target.write_text(
                "def first_fn():\n    return 1\n\ndef second_fn():\n    return 2\n",
                encoding="utf-8",
            )
            third = build_index(root)
            self.assertEqual([e.name for e in third], ["first_fn", "second_fn"])

    def test_proxy_sse_streaming_and_usage_capture(self):
        payload = {"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
        sse_chunks = [
            b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n',
            b'data: {"usage":{"prompt_tokens":500,"completion_tokens":20,"prompt_tokens_details":{"cached_tokens":400}}}\n\n',
            b"data: [DONE]\n\n",
        ]

        def fake_stream(target_url, encoded_body, forward_headers):
            return 200, "text/event-stream", iter(sse_chunks)

        with tempfile.TemporaryDirectory() as directory:
            telemetry_file = Path(directory) / "telemetry.jsonl"
            cfg = ProxyConfig(
                upstream_url="https://api.openai.com",
                cache_safe=True,
                telemetry_path=telemetry_file,
            )
            status, ctype, chunks = handle_proxy_stream(
                cfg,
                "/v1/chat/completions",
                {},
                json.dumps(payload).encode("utf-8"),
                chunk_source=fake_stream,
            )
            collected = list(chunks)
            self.assertEqual(status, 200)
            self.assertEqual(ctype, "text/event-stream")
            self.assertEqual(collected, sse_chunks)
            logged = json.loads(telemetry_file.read_text(encoding="utf-8").splitlines()[0])
            self.assertTrue(logged["stream"])
            self.assertEqual(logged["provider_input_tokens"], 500)
            self.assertEqual(logged["provider_cached_tokens"], 400)
            self.assertEqual(logged["provider_output_tokens"], 20)

    def test_tiered_context_reality_lock_and_secret_scan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "core.py").write_text(
                'def process_order(order_id: int) -> str:\n    """Process an order."""\n    return f"ok:{order_id}"\n',
                encoding="utf-8",
            )
            (root / "config.py").write_text(
                'API_KEY = "sk-live-secretvalue1234567890abcdef"\n'
                "def load_cfg():\n    return True\n",
                encoding="utf-8",
            )
            t1 = render_tiered_context(root, tier=1)
            t3 = render_tiered_context(root, tier=3)
            t4 = render_tiered_context(root, tier=4, target="process_order")
            self.assertIn("core.py (1 symbol(s))", t1)
            self.assertIn("def process_order(order_id):", t3)
            self.assertNotIn('return f"ok:{order_id}"', t3)
            self.assertIn('return f"ok:{order_id}"', t4)

            check = verify_symbols(root, ["process_order", "proces_ordr"])
            self.assertFalse(check["ok"])
            self.assertEqual(check["verified"], ["process_order"])
            self.assertEqual(check["missing"], ["proces_ordr"])
            self.assertIn("process_order", check["suggestions"]["proces_ordr"])

            findings = scan_workspace(root)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0].path, "config.py")
            self.assertEqual(main(["scan", directory]), 1)

    def test_tenant_auth_route_model_custom_secrets_and_roi_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rules_file = root / "rules.json"
            rules_file.write_text(
                json.dumps({"acme_token": r"ACME_SEC_[A-Z0-9]{10}"}),
                encoding="utf-8",
            )
            custom_patterns = load_custom_patterns(rules_file)
            telemetry_file = root / "telemetry.jsonl"

            def openrouter_upstream(target_url, encoded_body, forward_headers):
                req_json = json.loads(encoded_body.decode("utf-8"))
                self.assertEqual(req_json["model"], "openrouter/auto-code")
                self.assertIn("[REDACTED]", req_json["messages"][0]["content"])
                resp = json.dumps(
                    {
                        "model": "google/gemini-2.5-flash",
                        "usage": {
                            "prompt_tokens": 10000,
                            "completion_tokens": 200,
                            "prompt_tokens_details": {"cached_tokens": 8000},
                        },
                    }
                ).encode("utf-8")
                return 200, "application/json", resp

            cfg = ProxyConfig(
                upstream_url="https://openrouter.ai/api",
                cache_safe=True,
                redact_secrets=True,
                telemetry_path=telemetry_file,
                tenant_keys={"sth_acme": "acme", "sth_beta": "beta"},
                route_model="openrouter/auto-code",
                extra_secret_patterns=custom_patterns,
            )
            body = json.dumps(
                {
                    "model": "gpt-4o",
                    "messages": [{"role": "user", "content": "token ACME_SEC_ABCDEF1234"}],
                }
            ).encode("utf-8")

            # Missing key -> 401
            st_unauth, _, _ = handle_proxy_post(cfg, "/v1/chat/completions", {}, body)
            self.assertEqual(st_unauth, 401)

            # Valid tenant keys -> 200 and separate tenant telemetry
            st1, _, _ = handle_proxy_post(
                cfg,
                "/v1/chat/completions",
                {"X-Harness-Key": "sth_acme"},
                body,
                upstream_sender=openrouter_upstream,
            )
            st2, _, _ = handle_proxy_post(
                cfg,
                "/v1/chat/completions",
                {"X-Harness-Key": "sth_beta"},
                body,
                upstream_sender=openrouter_upstream,
            )
            self.assertEqual(st1, 200)
            self.assertEqual(st2, 200)

            out_dir = root / "benchmarks"
            self.assertEqual(
                main(["audit", "--telemetry-file", str(telemetry_file), "--output-dir", str(out_dir)]),
                0,
            )
            audit = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
            self.assertGreater(audit["summary"]["estimated_dollars_saved"], 0.0)
            self.assertIn("acme", audit["tenants"])
            self.assertIn("beta", audit["tenants"])
            self.assertEqual(audit["tenants"]["acme"]["secrets_redacted"], 1)


if __name__ == "__main__":
    unittest.main()
