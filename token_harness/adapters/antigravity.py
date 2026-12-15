from pathlib import Path

from .base import TargetAdapter
from .instructions import core_instructions
from ..artifacts import Artifact, GENERATED_MARKER
from ..config import HarnessConfig


class AntigravityAdapter(TargetAdapter):
    def generate(self, config: HarnessConfig) -> list[Artifact]:
        return [
            Artifact(Path("GEMINI.md"), core_instructions(config)),
            Artifact(
                Path(".agents/rules/token-minimization.md"),
                f"""---
trigger: model_decision
description: Use for token-efficient code exploration and focused edits.
---
{GENERATED_MARKER}

- Prefer `token-harness` MCP (`get_tiered_context` tier 1/3/4, `lookup_symbol`) with the absolute workspace path over full-file `read_file` calls.
- Run `verify_symbols` and `scan_secrets` via `token-harness` MCP before finalizing code edits.
- Avoid repeating searches or loading specialized guidance unless relevant.
""",
            ),
            Artifact(
                Path(".agents/skills/token-efficiency/SKILL.md"),
                f"""---
name: token-efficiency
description: Reduce unnecessary code exploration and context usage on demand.
---
{GENERATED_MARKER}

1. Locate the relevant symbol before opening a file (`token-harness lookup <symbol>`).
2. Read only the definition and nearby context needed for the task.
3. Verify the change with the smallest relevant check via `token-harness filter`.
""",
            ),
            Artifact(
                Path(".agents/skills/caveman/SKILL.md"),
                f"""---
name: caveman
description: Ultra-concise response mode that cuts conversational filler on demand.
---
{GENERATED_MARKER}

- Respond with direct facts, file links, commands, and diffs only.
- Omit greetings, apologies, restatements, and speculative commentary.
- Keep explanations to one sentence unless asked for detail.
""",
            ),
        ]
