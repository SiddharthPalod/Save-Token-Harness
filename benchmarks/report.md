# Token Minimization Harness — Benchmark Report

- **Generated:** `2026-12-14T16:51:08.668365+00:00`
- **Profile:** `balanced` (`cache_safe=True`)
- **Trials per task:** `5`
- **Overall token reduction:** **84.14%** (41889.0 -> 6645.0 est. tokens)
- **Mean KV-cache hit ratio:** `0.884`
- **Pass / preservation rate:** `100.0%`

| Task | Baseline Tokens | Harness Tokens | Reduction | Turns (Base -> Harness) | Pass Rate | Mean Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `symbol_lookup` | 668.0 | 542.0 | 18.86% | 2.0 -> 1.0 | 100.0% | 168.933 |
| `tiered_context_pack` | 31395.0 | 2618.0 | 91.66% | 22.0 -> 1.0 | 100.0% | 106.856 |
| `cli_output_filter` | 1167.0 | 172.0 | 85.26% | 1.0 -> 1.0 | 100.0% | 1.641 |
| `payload_compression` | 2383.0 | 212.0 | 91.1% | 1.0 -> 1.0 | 100.0% | 2.977 |
| `instruction_budget` | 6276.0 | 3101.0 | 50.59% | 6.0 -> 6.0 | 100.0% | 0.001 |
