import json
from pathlib import Path

from .base import TargetAdapter
from .instructions import core_instructions
from ..artifacts import Artifact, GENERATED_MARKER
from ..config import HarnessConfig


_MCP_CONFIG = json.dumps(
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


class ClaudeCodeAdapter(TargetAdapter):
    def generate(self, config: HarnessConfig) -> list[Artifact]:
        return [
            Artifact(Path("CLAUDE.md"), core_instructions(config)),
            Artifact(Path(".mcp.json"), _MCP_CONFIG),
            Artifact(
                Path(".claude/skills/caveman/SKILL.md"),
                f"""---
name: caveman
description: Ultra-concise response mode that cuts conversational filler on demand.
---
{GENERATED_MARKER}

- Respond with direct facts, file paths, commands, and diffs only.
- Omit greetings, restatements, and filler.
""",
            ),
        ]
