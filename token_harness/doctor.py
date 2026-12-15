from dataclasses import dataclass
from pathlib import Path
import shutil

from .adapters.registry import get_adapters
from .config import ConfigError, HarnessConfig


@dataclass(frozen=True)
class Check:
    level: str
    message: str


def inspect_project(root: Path) -> tuple[list[Check], int]:
    manifest = root / "harness.toml"
    if not manifest.is_file():
        return [Check("FAIL", "harness.toml is missing; run token-harness init")], 1
    try:
        config = HarnessConfig.load(manifest)
    except ConfigError as exc:
        return [Check("FAIL", str(exc))], 1

    checks = [Check("OK", f"Manifest valid; profile={config.profile}")]
    failed = False
    for target in config.targets:
        adapter = get_adapters()[target]
        for artifact in adapter.generate(config):
            path = root / artifact.path
            if not path.is_file():
                checks.append(Check("FAIL", f"Missing generated file: {artifact.path}"))
                failed = True
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                checks.append(Check("FAIL", f"Cannot read {artifact.path}: {exc}"))
                failed = True
                continue
            line_count = len(content.splitlines())
            if line_count > config.instruction_line_limit:
                checks.append(
                    Check(
                        "FAIL",
                        f"{artifact.path} has {line_count} lines "
                        f"(limit {config.instruction_line_limit})",
                    )
                )
                failed = True
                continue
            if not _valid_frontmatter(artifact.path, content):
                checks.append(Check("FAIL", f"Invalid or missing frontmatter: {artifact.path}"))
                failed = True
                continue
            checks.append(Check("OK", f"Found {artifact.path}"))

    command_names = {
        "claude-code": ("claude",),
        "antigravity": ("agy", "antigravity"),
        "codex": ("codex",),
        "cursor": ("cursor",),
    }
    for target in config.targets:
        if any(shutil.which(command) for command in command_names[target]):
            checks.append(Check("OK", f"{target} command detected"))
        else:
            checks.append(
                Check("WARN", f"{target} command not found on PATH; generated files remain usable")
            )
    return checks, int(failed)


def _valid_frontmatter(path: Path, content: str) -> bool:
    if path.suffix not in {".md", ".mdc"}:
        return True
    if path.parts[0] not in {".agents", ".cursor", ".claude"}:
        return True
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    try:
        end = lines.index("---", 1)
    except ValueError:
        return False
    frontmatter = {}
    for line in lines[1:end]:
        if ":" not in line:
            return False
        key, value = line.split(":", 1)
        frontmatter[key.strip()] = value.strip()
    if path.parts[0] == ".agents" and "rules" in path.parts:
        return (
            frontmatter.get("trigger")
            in {"glob", "model_decision", "manual", "always_on"}
            and bool(frontmatter.get("description"))
        )
    if path.parts[0] in {".agents", ".claude"} and "skills" in path.parts:
        return bool(frontmatter.get("name")) and bool(frontmatter.get("description"))
    if path.suffix == ".mdc":
        return bool(frontmatter.get("description")) and frontmatter.get("alwaysApply") in {
            "true",
            "false",
        }
    return True
