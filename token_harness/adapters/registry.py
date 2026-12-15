from .antigravity import AntigravityAdapter
from .base import TargetAdapter
from .claude_code import ClaudeCodeAdapter
from .codex import CodexAdapter
from .cursor import CursorAdapter


def get_adapters() -> dict[str, TargetAdapter]:
    return {
        "claude-code": ClaudeCodeAdapter(),
        "antigravity": AntigravityAdapter(),
        "codex": CodexAdapter(),
        "cursor": CursorAdapter(),
    }
