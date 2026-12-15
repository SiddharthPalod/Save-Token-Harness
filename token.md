Here is a phase-wise implementation plan to build an open-core **Token Minimization Harness** targeting **Claude Code**, **Antigravity**, **Codex**, and **Cursor**, while keeping your commercial licensing clean and proving real billed-cost savings.

---

### Phase 0: Repository Skeleton, License Hygiene & Target Adapters

Set up a single modular CLI/harness repository (for example, `tokenguard` or `leanharness`) designed from day one to stay open-source-friendly while allowing a paid team/enterprise layer later.

* **Enforce permissive core licensing:** License your base harness under **Apache-2.0**. Keep default integrations strictly to OSI-permissive components (`rtk-oss` under Apache-2.0, Headroom under Apache-2.0, Caveman's Apache-2.0/MIT layers, MIT `SolidLSP` or `ai-codeindex`), and treat any BUSL-1.1, non-commercial, or GPL tools strictly as optional external adapters that users invoke themselves rather than vendored binaries.
* **Define a unified harness manifest (`harness.toml`):** Normalize settings across all four target tools so a user configures profiles (`minimal`, `balanced`, `aggressive`) once and compiles target-specific configs:
* **Claude Code:** Global/project `CLAUDE.md` lean rules, hooks, MCP config, and lazy/on-demand skills.
* **Antigravity:** Core invariants in `AGENTS.md` / `GEMINI.md`, scoped `.agents/rules/*.md` (using `glob`, `model_decision`, and `manual` triggers) within rule/skill size budgets, and `.agents/skills/<name>/SKILL.md` progressive disclosure.
* **Codex:** Lean repository/user instructions, sandbox/command filtering, and MCP/tool wiring.
* **Cursor:** Scoped `.cursor/rules/*.mdc` (always-apply kept minimal; `globs` and agent-requested rules separated), MCP servers, and terminal/command filters.


* **Implement `doctor` and `init` commands:** Build a CLI check that detects installed runtimes, validates rule/skill line counts and trigger frontmatter, and verifies active hooks before running tasks.

---

### Phase 1: Cache-Safe Compression & Scoped Skill/Rule Wiring

Most token tools fail in production because they either **bust prompt KV caches** (via aggressive history rewriting) or **truncate context so hard that the agent burns extra retry turns**. Build Phase 1 around cache preservation and lazy loading.

* **Wire CLI output filtering (`rtk-oss`):** Route noisy shell commands (`git`, test runners, linters, builds) through `rtk-oss` so verbose stack traces and build logs are condensed before entering context, while preserving error lines needed to avoid extra agent turns.
* **Configure Headroom in cache-preserving mode:** Deploy Headroom as a local proxy/MCP layer with **KV-cache preservation enabled by default**. Compress large JSON payloads, tool outputs, and oversized blobs out-of-band without mutating earlier prefix messages that hold warm cache discounts.
* **Prevent skill & rule bloat:** Do **not** preload `Caveman`, `Ponytail`, `token-efficiency`, and full skill docs globally on every turn.
* Keep global base instructions compact (under ~50 lines) with non-negotiable rules: no conversational filler, prefer targeted symbol/line reads over full-file dumps, and avoid re-reading already-inspected files.
* Expose **Caveman**, **Ponytail**, and **token-efficiency** as explicit slash commands, on-demand skills, or scoped rules rather than always-on context tax.
* Add a `cache-safe` mode flag that disables any transformation that alters prefix tokens when cache-hit ratios are high.



---

### Phase 2: AST / Symbol Indexing & Turn-Reduction Layer

Compacting prose and shell logs only addresses a slice of agent spend; multi-turn file exploration and re-reading large files drive a large share of turns and reasoning tokens.

* **Integrate AST / LSP symbol retrieval:** Wire a Tree-sitter or LSP-backed code index (`SolidLSP`, `ai-codeindex`, or user-configured MCP) so the agent can look up exact function/class definitions, references, and signatures instead of reading entire files or running broad grep loops.
* **Add explicit tool-selection nudges & context caps:** In your harness instructions for Claude Code, Antigravity, Codex, and Cursor, specify when symbol lookup beats whole-file reads, and cap graph/symbol result payloads so late-session context does not balloon.
* **Support reasoning-effort profiles:** Map `minimal`, `balanced`, and `aggressive` profiles to sensible thinking/reasoning defaults per task complexity so trivial edits do not trigger deep multi-step reasoning loops.

---

### Phase 3: Reproducible Benchmark Suite (`bench`) & Market Proof

Build an automated `bench` runner inside your repo so anyone can verify your claims—and so you can compare your harness against stock agents and single-layer tools.

* **Standardize paired A/B task sets:** Run pinned tasks from established benchmarks (such as **SWE-bench Verified / Lite**, **Terminal-Bench 4.0**, and **SkillsBench** software engineering tasks) against unmodified baselines on **Claude Code**, **Antigravity**, **Codex**, and **Cursor** under identical models and reasoning settings.
* **Run multi-trial repeats ($K \ge 4$ to $K = 20$):** Avoid single-run ($K=1$) comparisons due to high agent trajectory variance. Execute multiple trials per task and compute means, confidence intervals, and statistical significance.
* **Track five core metrics in a JSON/Markdown ledger:**
1. **Success-adjusted billed cost** (real API dollars per **solved/resolved** task, accounting for uncached input, cache writes, cache reads, output, and thinking tokens).
2. **Task pass / resolution rate** (confirming zero quality regression).
3. **KV-cache hit ratio** (verifying cache stability across turns).
4. **Mean turns per task** (proving exploration/retry turns actually drop).
5. **Wall-clock latency & time to resolve**.



---

### Phase 4: Open-Source Launch & Paid Team / Enterprise Tier

Once the open-source harness shows repeatable savings per solved task on real benchmarks, package the distribution and carve out high-value commercial features.

* **Ship the open-source release:** Publish `npx` / binary / pip / brew install instructions, a clean README with before/after benchmark ledgers, and ready-to-use configs for Claude Code, Antigravity, Codex, and Cursor.
* **Build the paid Team / Enterprise control plane:** Keep the core harness free and open-source, and monetize organizational needs that individual hobbyists do not pay for:
* **Pre-prompt Secret & PII Redaction (Shield):** Strip API keys, tokens, credentials, and sensitive customer/internal data locally before payloads hit LLM APIs or proxies.
* **Team Spend & Cache Observability:** Aggregate per-developer, per-repo, and per-agent cost, cache-hit rate, and savings-per-PR/task across teams.
* **Org Policy & Skill Governance:** Enforce approved MCP servers, command blocklists, and versioned shared skills/rules across repos with audit logs and SSO/RBAC.
* **Hosted / Team Runners & Routing:** Optional managed gateways, eval-gated model routing, or cloud execution environments for teams wanting zero local maintenance.



---

### Recommended Build Order (First 2 Weeks)

| Window | Deliverable | Exit Criteria |
| --- | --- | --- |
| **Days 1–3** | Repo layout, Apache-2.0 license, `harness.toml`, and adapters for Claude Code, Antigravity, Codex, and Cursor | `harness init` and `harness doctor` generate valid configs for all four targets |
| **Days 4–7** | `rtk-oss` integration + cache-preserving Headroom proxy + lazy/scoped Caveman, Ponytail, and token-efficiency rules | End-to-end session runs with zero prefix-cache busting and configurable profiles |
| **Days 8–10** | AST/LSP symbol lookup integration + turn/context guardrails | Agent resolves targeted symbol/edit tasks in fewer turns than stock baseline |
| **Days 11–14** | Multi-trial `bench` runner + ledger report across target agents | Reproducible report showing cost per solved task, pass rate, cache hit rate, and turn count |

Here are the exact GitHub repositories mapped to each phase for **Claude Code**, **Antigravity**, **Codex**, and **Cursor**, along with which ones are safe for an open-source / commercial core versus optional external plugins.

---

### Phase 0: Repo Skeleton & Target Adapters

* **Your Own Harness Repo (e.g., `tokenguard` or `leanharness`):** Your wrapper CLI (`init`, `doctor`, `bench`) that compiles a single `harness.toml` into:
* **Claude Code:** Lean `CLAUDE.md`, hooks, MCP config, and lazy skills.
* **Antigravity:** Core invariants in `AGENTS.md` / `GEMINI.md`, scoped `.agents/rules/*.md` (`glob`, `model_decision`, `manual`), and `.agents/skills/<name>/SKILL.md`.
* **Codex:** Concise repository/user instructions, command/sandbox wiring, and MCP config.
* **Cursor:** Minimal always-on rules, scoped `.cursor/rules/*.mdc`, and MCP/command setup.


* **`nadimtuhin/claude-token-optimizer`:** MIT CLI (`cto`) for auditing startup instruction tokens, pruning bloated rule/doc files, and moving reference docs to on-demand files.

---

### Phase 1: Cache-Safe Compression & Scoped Skill/Rule Wiring

* **`rtk-ai/rtk` (`rtk-oss` / CLI filter):** Compresses noisy shell outputs (`git`, test runners, linters, builds) before they hit context. Keep default commercial bundling on the OSI-permissive `rtk-oss` / Apache-2.0 path, and treat non-permissive/BUSL-1.1 components as optional user-installed tools rather than vendored inside a paid product.
* **`headroomlabs-ai/headroom`:** Run locally as a proxy or MCP server in **cache-preserving mode** to compress heavy JSON, tool outputs, and context without breaking prompt KV caches.
* **`juliusbrussee/caveman`:** Low-filler / concise output mode—expose as an on-demand skill or slash command rather than preloading full docs into every turn.
* **`drona23/claude-token-efficient`:** Concise instruction rules to cut conversational filler, restatements, and over-engineering without bloating global system prompts.

---

### Phase 2: AST / Symbol Indexing & Turn-Reduction Layer

* **`jgravelle/jcodemunch-mcp`:** AST/symbol-indexed code retrieval MCP so agents pull targeted symbols and line ranges instead of reading huge files. Check its commercial license terms before bundling into any paid tier.
* **`oraios/serena`:** Semantic code retrieval and editing MCP/tooling (note its GPL-3.0 license—keep it as an optional external integration rather than statically linking it into a proprietary commercial offering).
* **LSP / Tree-sitter Alternatives (`SolidLSP` / `ai-codeindex` style indexers):** Use MIT-licensed LSP/AST symbol indexers when you want a strictly permissive dependency path for symbol lookups across all four agents.

---

### Phase 3: Reproducible Benchmark Suite (`bench`)

* **External Benchmark Suites to Wire Into Your `bench` Runner:**
* **SWE-bench** (e.g., `SWE-bench/SWE-bench` — Verified / Lite splits) for real-repo issue resolution and patch pass rates.
* **Terminal-Bench** (e.g., `laude-institute/terminal-bench`) for CLI/terminal workflow tasks and cost/turn tracking.
* **SkillsBench** for skill-guided task completion and multi-trial ($K \ge 4$) variance testing.


* **Reference Comparison Tools in Your Harness Matrix:** Run identical multi-trial A/B tests comparing stock **Claude Code**, **Antigravity**, **Codex**, and **Cursor** against individual layers (`rtk-ai/rtk`, `headroomlabs-ai/headroom`, `juliusbrussee/caveman`, symbol MCPs) and your full harness on **cost per solved task**, **cache hit ratio**, and **turn count**.

---

### Phase 4: Open-Source Core + Paid Team / Enterprise Layer

* **Open-Source Core (`Apache-2.0`):** `harness init`, `harness doctor`, `harness bench`, target config generators for Claude Code / Antigravity / Codex / Cursor, and wiring for permissive plugins.
* **Paid Team / Enterprise Layer (Your Commercial Add-On):** Secret/PII scrubbing before LLM calls, org-wide rule/MCP enforcement, team-level cost & cache-hit dashboards, and shared/audited team skill packs—built cleanly on top of your own permissive harness code without redistributing restricted/GPL code.