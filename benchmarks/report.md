# Token Minimization Harness — Benchmark Report

- **Generated:** `2026-12-30T11:52:04.639200+00:00`
- **Profile:** `balanced` (`cache_safe=True`)
- **Trials per task:** `5`
- **Overall token reduction:** **86.88%** (55704.0 -> 7307.0 est. tokens)
- **Mean KV-cache hit ratio:** `0.884`
- **Pass / preservation rate:** `100.0%`

| Task | Baseline Tokens | Harness Tokens | Reduction | Turns (Base -> Harness) | Pass Rate | Mean Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `symbol_lookup` | 3653.0 | 390.0 | 89.32% | 2.0 -> 1.0 | 100.0% | 160.943 |
| `tiered_context_pack` | 40797.0 | 2504.0 | 93.86% | 25.0 -> 1.0 | 100.0% | 179.51 |
| `cli_output_filter` | 1167.0 | 172.0 | 85.26% | 1.0 -> 1.0 | 100.0% | 3.04 |
| `payload_compression` | 2383.0 | 212.0 | 91.1% | 1.0 -> 1.0 | 100.0% | 3.675 |
| `instruction_budget` | 7704.0 | 4029.0 | 47.7% | 6.0 -> 6.0 | 100.0% | 0.001 |
