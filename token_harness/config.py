from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


PROFILES = {"minimal", "balanced", "aggressive"}
TARGETS = {"claude-code", "antigravity", "codex", "cursor"}
DEFAULT_MANIFEST = """schema_version = 1
profile = "balanced"
targets = ["claude-code", "antigravity", "codex", "cursor"]
cache_safe = true
instruction_line_limit = 50

[integrations]
output_filter = "rtk"
context_proxy = "headroom"
symbol_indexer = "user-configured"
"""


class ConfigError(ValueError):
    """Raised when a harness manifest is invalid."""


@dataclass(frozen=True)
class HarnessConfig:
    profile: str
    targets: tuple[str, ...]
    cache_safe: bool
    instruction_line_limit: int
    integrations: dict[str, str]

    @classmethod
    def load(cls, path: Path) -> "HarnessConfig":
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise ConfigError(f"Cannot read {path}: {exc}") from exc
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(f"Invalid TOML in {path}: {exc}") from exc

        allowed = {
            "schema_version",
            "profile",
            "targets",
            "cache_safe",
            "instruction_line_limit",
            "integrations",
        }
        unknown = set(data) - allowed
        if unknown:
            raise ConfigError("Unknown manifest key(s): " + ", ".join(sorted(unknown)))
        if data.get("schema_version") != 1:
            raise ConfigError("schema_version must be 1")

        profile = data.get("profile")
        if profile not in PROFILES:
            raise ConfigError("profile must be one of: " + ", ".join(sorted(PROFILES)))

        targets = data.get("targets")
        if not isinstance(targets, list) or not targets:
            raise ConfigError("targets must be a non-empty array")
        if any(not isinstance(target, str) for target in targets):
            raise ConfigError("Every target must be a string")
        invalid_targets = set(targets) - TARGETS
        if invalid_targets:
            raise ConfigError(
                "Unknown target(s): " + ", ".join(sorted(invalid_targets))
            )
        if len(set(targets)) != len(targets):
            raise ConfigError("targets must not contain duplicates")

        cache_safe = data.get("cache_safe")
        if not isinstance(cache_safe, bool):
            raise ConfigError("cache_safe must be true or false")
        line_limit = data.get("instruction_line_limit")
        if not isinstance(line_limit, int) or isinstance(line_limit, bool) or line_limit < 1:
            raise ConfigError("instruction_line_limit must be a positive integer")

        integrations: Any = data.get("integrations", {})
        if not isinstance(integrations, dict):
            raise ConfigError("integrations must be a TOML table")
        allowed_integrations = {"output_filter", "context_proxy", "symbol_indexer"}
        invalid_integrations = set(integrations) - allowed_integrations
        if invalid_integrations:
            raise ConfigError(
                "Unknown integration(s): " + ", ".join(sorted(invalid_integrations))
            )
        if any(not isinstance(value, str) for value in integrations.values()):
            raise ConfigError("Integration values must be strings")

        return cls(
            profile=profile,
            targets=tuple(targets),
            cache_safe=cache_safe,
            instruction_line_limit=line_limit,
            integrations=integrations,
        )
