# Token Minimization Harness — Benchmark Report

- **Generated:** `2026-12-22T22:21:07.986272+00:00`
- **Profile:** `balanced` (`cache_safe=True`)
- **Trials per task:** `5`
- **Overall token reduction:** **86.71%** (55378.0 -> 7357.0 est. tokens)
- **Mean KV-cache hit ratio:** `0.884`
- **Pass / preservation rate:** `100.0%`

| Task | Baseline Tokens | Harness Tokens | Reduction | Turns (Base -> Harness) | Pass Rate | Mean Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `symbol_lookup` | 3653.0 | 390.0 | 89.32% | 2.0 -> 1.0 | 100.0% | 517.414 |
| `tiered_context_pack` | 40471.0 | 2554.0 | 93.69% | 25.0 -> 1.0 | 100.0% | 165.389 |
| `cli_output_filter` | 1167.0 | 172.0 | 85.26% | 1.0 -> 1.0 | 100.0% | 1.552 |
| `payload_compression` | 2383.0 | 212.0 | 91.1% | 1.0 -> 1.0 | 100.0% | 2.947 |
| `instruction_budget` | 7704.0 | 4029.0 | 47.7% | 6.0 -> 6.0 | 100.0% | 0.008 |
