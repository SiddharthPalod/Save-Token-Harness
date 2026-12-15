from abc import ABC, abstractmethod

from ..artifacts import Artifact
from ..config import HarnessConfig


class TargetAdapter(ABC):
    @abstractmethod
    def generate(self, config: HarnessConfig) -> list[Artifact]:
        """Return files for this target, relative to the project root."""
