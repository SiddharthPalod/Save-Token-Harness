from pathlib import Path

from .base import TargetAdapter
from .instructions import core_instructions
from ..artifacts import Artifact
from ..config import HarnessConfig


class CodexAdapter(TargetAdapter):
    def generate(self, config: HarnessConfig) -> list[Artifact]:
        return [Artifact(Path("AGENTS.md"), core_instructions(config))]
