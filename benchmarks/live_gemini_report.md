# Live Empirical Benchmark Report (Gemini API)

- **Generated:** `2026-12-15T12:29:36.873583+00:00`
- **Model:** `gemini-3.5-flash-lite` via `http://127.0.0.1:8787`
- **Trials per task:** `3`
- **Overall billed token reduction:** **59.89%** (14505.0 -> 5817.7 tokens)

| Task | Base In/Out | Harness In/Out | Reduction | Base Pass | Harness Pass | Latency (Base -> Harness ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ast_bug_localization` | 7976/67.33 | 4070/26 | **49.08%** | 100.0% | 100.0% | 1606.94 -> 956.66 |
| `test_failure_diagnosis` | 1617/48 | 213/28.67 | **85.49%** | 100.0% | 100.0% | 1264.21 -> 890.29 |
| `json_payload_triage` | 2634/51 | 257/16 | **89.83%** | 100.0% | 100.0% | 912.05 -> 786.4 |
| `adapter_caveman_check` | 1933/178.67 | 1184/23 | **42.84%** | 100.0% | 100.0% | 1692.2 -> 1180.2 |
