from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
import difflib
import json
import os
from pathlib import Path
import re
from typing import Any, Callable, Iterable, Protocol

_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    ".next",
    "target",
    ".agents",
    ".claude",
    ".cursor",
}

_LANG_PATTERNS: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "js": (
        ("class", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)")),
        ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_$][\w$]*)")),
        ("function", re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(")),
        ("function", re.compile(r"^\s*(?:export\s+)?(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\([^)]*\)\s*(?::\s*[^=]+)?=>\s*\{")),
    ),
    "go": (
        ("type", re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+(?:struct|interface)\b")),
        ("function", re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*)\s*\(")),
    ),
    "rs": (
        ("struct", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)")),
        ("impl", re.compile(r"^\s*impl(?:<[^>]+>)?\s+(?:[A-Za-z_][\w:<>]*\s+for\s+)?([A-Za-z_]\w*)")),
        ("function", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)")),
    ),
}


@dataclass(frozen=True)
class SymbolEntry:
    name: str
    qualname: str
    kind: str
    path: str
    start_line: int
    end_line: int
    signature: str
    doc: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class SymbolExtractor(Protocol):
    """Strategy interface for extracting symbols from a single source file."""

    def extract(self, root: Path, file_path: Path) -> list[SymbolEntry]: ...


def _safe_read_text(file_path: Path) -> str | None:
    try:
        return file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _format_args(args: ast.arguments) -> str:
    names: list[str] = [arg.arg for arg in args.posonlyargs]
    if args.posonlyargs:
        names.append("/")
    names.extend(arg.arg for arg in args.args)
    if args.vararg:
        names.append(f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        names.append("*")
    names.extend(arg.arg for arg in args.kwonlyargs)
    if args.kwarg:
        names.append(f"**{args.kwarg.arg}")
    return ", ".join(names)


def _first_doc_line(node: ast.AST) -> str:
    doc = ast.get_docstring(node) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else None
    return doc.splitlines()[0][:100] if doc else ""


def _fn_entry(
    rel_path: str,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    qualname: str,
    kind: str,
) -> SymbolEntry:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return SymbolEntry(
        name=node.name,
        qualname=qualname,
        kind=kind,
        path=rel_path,
        start_line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        signature=f"{prefix} {node.name}({_format_args(node.args)})",
        doc=_first_doc_line(node),
    )


class PythonAstExtractor:
    """Extracts Python classes, functions, and methods using the stdlib AST."""

    def extract(self, root: Path, file_path: Path) -> list[SymbolEntry]:
        source = _safe_read_text(file_path)
        if source is None:
            return []
        try:
            tree = ast.parse(source, filename=str(file_path))
        except SyntaxError:
            return []

        rel_path = file_path.relative_to(root).as_posix()
        entries: list[SymbolEntry] = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                entries.append(_fn_entry(rel_path, node, qualname=node.name, kind="function"))
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases) if hasattr(ast, "unparse") else ""
                sig = f"class {node.name}({bases})" if bases else f"class {node.name}"
                entries.append(
                    SymbolEntry(
                        name=node.name,
                        qualname=node.name,
                        kind="class",
                        path=rel_path,
                        start_line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        signature=sig,
                        doc=_first_doc_line(node),
                    )
                )
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        entries.append(
                            _fn_entry(
                                rel_path,
                                child,
                                qualname=f"{node.name}.{child.name}",
                                kind="method",
                            )
                        )
        return entries


def _find_brace_block_end(lines: list[str], start_idx: int) -> int:
    depth = 0
    seen_open = False
    for idx in range(start_idx, len(lines)):
        for ch in lines[idx]:
            if ch == "{":
                depth += 1
                seen_open = True
            elif ch == "}" and seen_open:
                depth -= 1
                if depth == 0:
                    return idx + 1
    return min(len(lines), start_idx + 1)


class BraceLanguageExtractor:
    """Extracts top-level declarations for brace-delimited languages (JS/TS, Go, Rust)."""

    def __init__(self, lang: str) -> None:
        self._patterns = _LANG_PATTERNS[lang]

    def extract(self, root: Path, file_path: Path) -> list[SymbolEntry]:
        text = _safe_read_text(file_path)
        if text is None:
            return []
        lines = text.splitlines()
        rel_path = file_path.relative_to(root).as_posix()
        entries: list[SymbolEntry] = []

        for idx, line in enumerate(lines):
            for kind, pattern in self._patterns:
                match = pattern.match(line)
                if not match:
                    continue
                entries.append(
                    SymbolEntry(
                        name=match.group(1),
                        qualname=match.group(1),
                        kind=kind,
                        path=rel_path,
                        start_line=idx + 1,
                        end_line=_find_brace_block_end(lines, idx),
                        signature=line.strip().rstrip("{").strip()[:120],
                    )
                )
                break
        return entries


_JS_EXTRACTOR = BraceLanguageExtractor("js")
_EXTRACTOR_REGISTRY: dict[str, SymbolExtractor] = {
    ".py": PythonAstExtractor(),
    ".js": _JS_EXTRACTOR,
    ".jsx": _JS_EXTRACTOR,
    ".ts": _JS_EXTRACTOR,
    ".tsx": _JS_EXTRACTOR,
    ".mjs": _JS_EXTRACTOR,
    ".go": BraceLanguageExtractor("go"),
    ".rs": BraceLanguageExtractor("rs"),
}


def _iter_source_files(root: Path, max_files: int) -> Iterable[Path]:
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix not in _EXTRACTOR_REGISTRY:
                continue
            yield path
            count += 1
            if count >= max_files:
                return


_INDEX_CACHE_FILE = ".token_harness_index.json"
_CACHE_VERSION = 1


class _IndexCache:
    """Persistent mtime- and size-keyed symbol cache to avoid reparsing unchanged files."""

    def __init__(self, cache_path: Path) -> None:
        self._path = cache_path
        self._files: dict[str, dict[str, Any]] = self._load()
        self._dirty = False

    def _load(self) -> dict[str, dict[str, Any]]:
        raw = _safe_read_text(self._path)
        if raw is None:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict) or data.get("version") != _CACHE_VERSION:
            return {}
        files = data.get("files")
        return files if isinstance(files, dict) else {}

    def get_if_fresh(self, rel_path: str, mtime_ns: int, size: int) -> list[SymbolEntry] | None:
        record = self._files.get(rel_path)
        if not isinstance(record, dict):
            return None
        if record.get("mtime_ns") != mtime_ns or record.get("size") != size:
            return None
        raw_entries = record.get("entries")
        if not isinstance(raw_entries, list):
            return None
        return [SymbolEntry(**item) for item in raw_entries if isinstance(item, dict)]

    def put(self, rel_path: str, mtime_ns: int, size: int, entries: list[SymbolEntry]) -> None:
        self._files[rel_path] = {
            "mtime_ns": mtime_ns,
            "size": size,
            "entries": [e.to_dict() for e in entries],
        }
        self._dirty = True

    def prune_missing(self, active_paths: set[str]) -> None:
        stale = [key for key in self._files if key not in active_paths]
        if stale:
            for key in stale:
                del self._files[key]
            self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        try:
            self._path.write_text(
                json.dumps({"version": _CACHE_VERSION, "files": self._files}),
                encoding="utf-8",
                newline="\n",
            )
            self._dirty = False
        except OSError:
            pass


def build_index(root: Path, max_files: int = 500, *, use_cache: bool = True) -> list[SymbolEntry]:
    """Build a symbol index across supported languages in `root` using an mtime cache."""
    resolved = root.resolve()
    cache = _IndexCache(resolved / _INDEX_CACHE_FILE) if use_cache else None
    entries: list[SymbolEntry] = []
    active_paths: set[str] = set()

    for src_file in _iter_source_files(resolved, max_files=max_files):
        rel_path = src_file.relative_to(resolved).as_posix()
        active_paths.add(rel_path)
        stat = src_file.stat()
        cached = cache.get_if_fresh(rel_path, stat.st_mtime_ns, stat.st_size) if cache else None
        if cached is not None:
            entries.extend(cached)
            continue
        extracted = _EXTRACTOR_REGISTRY[src_file.suffix].extract(resolved, src_file)
        entries.extend(extracted)
        if cache is not None:
            cache.put(rel_path, stat.st_mtime_ns, stat.st_size, extracted)

    if cache is not None:
        cache.prune_missing(active_paths)
        cache.save()
    return entries


def format_repo_map(entries: list[SymbolEntry], max_entries: int = 120) -> str:
    """Format symbol entries into a compact repository map."""
    lines: list[str] = []
    current_file: str | None = None
    for entry in entries[:max_entries]:
        if entry.path != current_file:
            current_file = entry.path
            lines.append(f"{current_file}:")
        lines.append(f"  L{entry.start_line}-{entry.end_line} {entry.signature}")
    if len(entries) > max_entries:
        lines.append(f"... ({len(entries) - max_entries} more symbol(s) omitted)")
    return "\n".join(lines)


def read_symbol_slice(root: Path, entry: SymbolEntry) -> str:
    """Read only the exact line range for a symbol entry."""
    lines = (root / entry.path).read_text(encoding="utf-8").splitlines()
    start = max(0, entry.start_line - 1)
    end = min(len(lines), entry.end_line)
    return "\n".join(lines[start:end])


def lookup_symbol(
    root: Path,
    query: str,
    *,
    include_source: bool = False,
    max_results: int = 10,
) -> list[dict[str, object]]:
    """Find symbols matching `query` and optionally include only their exact source slice."""
    entries = build_index(root)
    q = query.lower()
    exact = [e for e in entries if e.name.lower() == q or e.qualname.lower() == q]
    partial = [
        e for e in entries if e not in exact and (q in e.name.lower() or q in e.qualname.lower())
    ]
    results: list[dict[str, object]] = []
    for entry in (exact + partial)[:max_results]:
        item = entry.to_dict()
        if include_source:
            item["source"] = read_symbol_slice(root, entry)
        results.append(item)
    return results


def _render_tier1_overview(entries: list[SymbolEntry], max_entries: int) -> str:
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry.path] = counts.get(entry.path, 0) + 1
    lines = [f"{path} ({count} symbol(s))" for path, count in list(counts.items())[:max_entries]]
    if len(counts) > max_entries:
        lines.append(f"... ({len(counts) - max_entries} more file(s) omitted)")
    return "\n".join(lines)


def _render_tier2_skeleton(entries: list[SymbolEntry], max_entries: int) -> str:
    lines: list[str] = []
    current_file: str | None = None
    for entry in entries[:max_entries]:
        if entry.path != current_file:
            current_file = entry.path
            lines.append(f"{current_file}:")
        lines.append(f"  L{entry.start_line}-{entry.end_line} {entry.kind} {entry.qualname}")
    return "\n".join(lines)


def _render_tier3_stubs(entries: list[SymbolEntry], max_entries: int) -> str:
    lines: list[str] = []
    current_file: str | None = None
    for entry in entries[:max_entries]:
        if entry.path != current_file:
            current_file = entry.path
            lines.append(f"# {current_file}")
        doc_part = f'  """{entry.doc}"""' if entry.doc else ""
        lines.append(f"{entry.signature}:  # L{entry.start_line}-{entry.end_line}")
        if doc_part:
            lines.append(doc_part)
        lines.append("    ...")
    return "\n".join(lines)


_TIER_RENDERERS: dict[int, Callable[[list[SymbolEntry], int], str]] = {
    1: _render_tier1_overview,
    2: _render_tier2_skeleton,
    3: _render_tier3_stubs,
}


def render_tiered_context(
    root: Path,
    *,
    tier: int = 3,
    target: str | None = None,
    max_entries: int = 120,
) -> str:
    """Render hierarchical AST context (T1 overview, T2 skeleton, T3 stubs, T4 full target + T3)."""
    if tier not in {1, 2, 3, 4}:
        raise ValueError("tier must be 1, 2, 3, or 4")
    resolved = root.resolve()
    entries = build_index(resolved)
    if not entries:
        return "(no supported source symbols found)"

    if tier in _TIER_RENDERERS:
        return _TIER_RENDERERS[tier](entries, max_entries)

    # Tier 4: full target implementation + Tier-3 stubs for surrounding files.
    if not target:
        return _render_tier3_stubs(entries, max_entries)

    target_norm = target.replace("\\", "/").lower()
    target_entries = [
        e for e in entries
        if target_norm in e.path.lower() or e.name.lower() == target_norm or e.qualname.lower() == target_norm
    ]
    other_entries = [e for e in entries if e not in target_entries]
    sections: list[str] = []
    if target_entries:
        sections.append("## Target Implementation (T4)")
        for entry in target_entries[:5]:
            sections.append(f"### {entry.path}:L{entry.start_line}-{entry.end_line} {entry.signature}")
            sections.append(read_symbol_slice(resolved, entry))
    if other_entries:
        sections.append("## Surrounding Interface Stubs (T3)")
        sections.append(_render_tier3_stubs(other_entries, max_entries))
    return "\n".join(sections)


def verify_symbols(root: Path, symbols: Iterable[str]) -> dict[str, object]:
    """Pre-flight reality-lock: verify referenced symbols exist in the workspace index."""
    entries = build_index(root)
    known = {e.name for e in entries} | {e.qualname for e in entries}
    known_list = sorted(known)
    verified: list[str] = []
    missing: list[str] = []
    suggestions: dict[str, list[str]] = {}

    for sym in symbols:
        if sym in known:
            verified.append(sym)
        else:
            missing.append(sym)
            matches = difflib.get_close_matches(sym, known_list, n=3, cutoff=0.5)
            if matches:
                suggestions[sym] = matches

    return {
        "ok": len(missing) == 0,
        "verified": verified,
        "missing": missing,
        "suggestions": suggestions,
    }
