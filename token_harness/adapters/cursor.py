import json
from pathlib import Path

from .base import TargetAdapter
from .instructions import core_instructions
from ..artifacts import Artifact, GENERATED_MARKER
from ..config import HarnessConfig


_CURSOR_MCP_CONFIG = json.dumps(
    {
        "mcpServers": {
            "token-harness": {
                "command": "python",
                "args": ["-m", "token_harness", "mcp"],
            }
        }
    },
    indent=2,
) + "\n"


class CursorAdapter(TargetAdapter):
    def generate(self, config: HarnessConfig) -> list[Artifact]:
        return [
            Artifact(Path(".cursor/mcp.json"), _CURSOR_MCP_CONFIG),
            Artifact(
                Path(".cursor/rules/token-minimization.mdc"),
                f"""---
description: Token-efficient repository exploration and edits.
alwaysApply: true
---
{core_instructions(config)}""",
            ),
            Artifact(
                Path(".cursor/rules/token-minimization-review.mdc"),
                f"""---
description: Use for review and audit tasks.
alwaysApply: false
---
{GENERATED_MARKER}

- Inspect relevant changes and their direct call sites.
- Report actionable findings with precise file and line references.
""",
            ),
            Artifact(
                Path(".cursor/rules/caveman.mdc"),
                f"""---
description: Opt-in terse output style to minimize response tokens.
alwaysApply: false
---
{GENERATED_MARKER}

- Answer with direct facts, file paths, and diffs; omit conversational filler.
""",
            ),
        ]
