Make a Token Minimization harness

Encorporating skills like Caveman, Ponytail,token-efficiency,Headroom & RTK

Google Antigravity·https://antigravity.google
Google Antigravity
Experience liftoff with the next-gen agent platform. Open web appDownload. Download on Desktop. Available on macOS, Windows, Linux, and Googlebook. Send link to desktop. Open web app. 0:00 / 0:00. Pla
DownloadDownload the Antigravity desktop client, command line interface, IDE extensions, standalone IDE, or Python SDK.
Antigravity IDEGoogle Antigravity's Editor view offers tab autocompletion, natural language code commands, and a configurable, and context-aware configurable agent.
In Google Antigravity (App, CLI, or IDE), cut token usage by using scoped rule triggers instead of always-on files, leaning on progressive-disclosure skills, and compacting sessions early. [1] (https://antigravity.google/docs/rules/), [2] (https://antigravity.google/docs/skills/)

1. Stop Paying for always_on Rules Every Turn

Antigravity combines global and workspace rules cumulatively, and files like AGENTS.md or GEMINI.md stay active (always_on) on every turn—with a 24,000-byte per-file cap and a 20,000-token aggregate rule budget before large rules get demoted to pointers. [1] (https://antigravity.google/docs/rules/)
• Move domain rules out of AGENTS.md / GEMINI.md: Keep only core project invariants there. Put specialized instructions in .agents/rules/*.md (workspace) or ~/.gemini/config/rules/*.md (global). [1] (https://antigravity.google/docs/rules/)
• Use glob and model_decision triggers: In .agents/rules/*.md, include YAML frontmatter with trigger: glob (for file patterns like "*.ts, *.tsx") or trigger: model_decision (progressive disclosure—only the description is indexed upfront until matched). [1] (https://antigravity.google/docs/rules/)
• Use manual for checklists/audits: Set trigger: manual for heavy review or release checklists so they load only when explicitly @-mentioned. [1] (https://antigravity.google/docs/rules/)
• Watch frontmatter syntax: Rules in rules/*.md require valid YAML frontmatter (always_on, model_decision, glob, or manual); missing or invalid triggers cause Antigravity to discard the rule. [1] (https://antigravity.google/docs/rules/)

2. Use Skills & Subagents for Heavy Work

Antigravity skills (.agents/skills/<name>/SKILL.md or ~/.gemini/config/skills/<name>/SKILL.md) use progressive disclosure so full instructions load only when triggered or called via /<skill-name>. [1] (https://antigravity.google/docs/skills/)
• Keep SKILL.md lean: Put multi-step workflows in skills and keep helper logic in scripts/ so the model doesn't reason through verbose boilerplate in context. [1] (https://antigravity.google/docs/rules/), [2] (https://antigravity.google/docs/skills/)
• Offload search & exploration: Use subagents / teamwork workflows or /plan before broad edits so noisy file discovery stays isolated from your main thread. [1] (https://antigravity.google/docs/skills/)

3. Manage Context & Session Growth

• Compact & reset proactively: Run /compact when context grows heavy, and start fresh sessions for separate tasks (note that Gemini API / AI Studio Antigravity agents also perform automatic context compaction around ~135k tokens, though manual resets keep signal cleaner).
• Trim MCP & tool overhead: Disable unused MCP servers and extra tools so their schemas aren't injected into every turn, and filter noisy shell/test outputs before they enter context. [1] (https://aistudio.google.com/docs/antigravity-agent), [2] (https://antigravity.google/docs/skills/)
Are you using the Antigravity App, Antigravity CLI (agy), or Antigravity IDE? I can give you exact rule/skill templates or CLI flags for your setup.

Build a two-tier global harness: pair an AST/LSP-based codebase indexer (to eliminate exploration and thinking tokens) with a lightweight proxy/hook layer (RTK + Headroom), and avoid preloading too many skills globally.
Auto-compaction only trims old history—it does not stop the agent from burning thousands of "thinking" and tool-loop tokens every time it uses grep or reads full files to figure out where a function lives. Furthermore, preloading 5+ skills into your global prompt increases your baseline token tax on every single turn (and Google Antigravity caps preloaded skill bodies at 24 KB with a 20,000-token aggregate customization budget). [1] (https://antigravity.google/docs/skills/)

1. Fix the "Thinking & Exploration" Leak (The Smart Crawler)

Your intuition about a "smart crawler" is spot-on. Agents waste the most reasoning tokens when they have to read entire files or run blind searches to map dependencies. Instead of building a custom crawler, plug an AST/symbol-index MCP server into your harness:
• AST / Symbol Indexers (jCodeMunch / Tree-sitter / LSP MCPs): Instead of reading a 600-line file, the agent queries a pre-built symbol graph and pulls only the exact 25-line function signature and callers. [1] (https://github.com/topics/antigravity-tools), [2] (https://github.com/toonight/get-shit-done-for-antigravity/blob/main/docs/token-optimization-guide.md)
• Repo Map (CLAUDE.md / GEMINI.md): Keep a static, <100-line architecture map at the repo root listing entry points, test commands, and folder responsibilities. When the agent knows the exact file path immediately, it skips 3–5 exploratory tool loops. [1] (https://www.reddit.com/r/google_antigravity/comments/1tt73mu/best_practices_to_minimize_token_usage/), [2] (https://www.fullstack.com/blog/seven-ways-to-spend-fewer-tokens), [3] (https://thespark.fr/en/journal/reducing-coding-agent-token-usage)
• Hard Cap Reasoning Effort: For simple tasks, set Claude Code's effort level to low or medium (or set MAX_THINKING_TOKENS in your environment) so it doesn't run deep chain-of-thought on trivial edits. [1] (https://dev.to/harivenkatakrishnakotha/rtk-model-routing-and-the-community-tools-that-actually-work-with-claude-code-3pmh), [2] (https://www.youtube.com/watch?v=t9PPh3-RoQ4&t=79)

2. Avoid Skill Bloat in Your Global Harness

Loading caveman, Ponytail, token-efficiency, Headroom, and RTK all at once creates overlapping instructions and adds heavy system-prompt overhead to simple tasks. Separate CLI/proxy tools (zero prompt tokens) from on-demand skills:

Layer	Tool / Skill	How to Deploy in Your Harness	What It Saves
CLI Filter	RTK (Rust Token Killer)	Install globally (rtk init -g) as a shell hook/proxy	Strips 60–90% of noisy git, test, and build logs before the LLM reads them (0 prompt overhead)
Context Proxy	Headroom	Run as a wrapper (headroom wrap claude) or MCP server (headroom_compress)	Compresses repetitive JSON, tool outputs, and RAG chunks locally with reversible retrieval
Output Style	Caveman	Trigger via slash command (/caveman) or keep a 5-line brevity rule in global CLAUDE.md/GEMINI.md	Cuts output chatter by ~45–65% without loading full skill docs on every turn
Code Indexing	AST / LSP MCP	Connect via MCP (stdio) across both Claude Code and Antigravity	Replaces multi-file grep + full-file reads with surgical symbol lookups


3. Recommended Harness Architecture

1. Keep Global System Instructions Tiny (<50 lines): Put only universal rules in ~/.claude/CLAUDE.md and Antigravity's global GEMINI.md: "No conversational filler. Never read full files when a symbol lookup or line range works. Never re-read already-inspected files." [1] (https://github.com/toonight/get-shit-done-for-antigravity/blob/main/docs/token-optimization-guide.md), [2] (https://www.reddit.com/r/google_antigravity/comments/1tt73mu/best_practices_to_minimize_token_usage/)
2. Push Compression to Out-of-Band Proxies: Let RTK handle terminal output and Headroom (or Antigravity's Context Mode plugin) handle large tool payloads outside the LLM's context window. [1] (https://github.com/headroomlabs-ai/headroom), [2] (https://dev.to/harivenkatakrishnakotha/rtk-model-routing-and-the-community-tools-that-actually-work-with-claude-code-3pmh), [3] (https://github.com/topics/antigravity-tools)
3. Load Heavy Skills Lazily: Keep specialized skills (Ponytail, token-efficiency, caveman full suite) unregistered from auto-preload so they only inject tokens when explicitly invoked via /skill-name. [1] (https://github.com/juliusbrussee/caveman), [2] (https://antigravity.google/docs/skills/)
4. Route Simple Tasks to Smaller Models: In Claude Code, configure subagents or default routing so searches and simple edits use Haiku/Sonnet (or Flash in Antigravity) while reserving Opus/Pro strictly for your separate heavy code-generation steps. [1] (https://dev.to/harivenkatakrishnakotha/rtk-model-routing-and-the-community-tools-that-actually-work-with-claude-code-3pmh)
If you want, share:
• Your primary programming language(s) (TypeScript, Python, Go, Rust, etc.)
• Your OS (macOS, Linux, Windows)
I can recommend the exact AST/LSP MCP server and give you a unified config layout for both Claude Code and Antigravity.
