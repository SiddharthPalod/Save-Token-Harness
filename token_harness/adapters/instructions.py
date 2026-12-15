from ..artifacts import GENERATED_MARKER
from ..config import HarnessConfig


_PROFILE_GUIDANCE = {
    "minimal": (
        "For routine, bounded work, prefer a direct edit and concise verification. "
        "Escalate investigation only when evidence requires it."
    ),
    "balanced": (
        "Match investigation and verification effort to task risk. Prefer focused "
        "symbol or line-range reads over broad file dumps."
    ),
    "aggressive": (
        "For complex or high-risk work, trace dependencies and validate edge cases. "
        "Keep retrieval scoped and avoid repeating already completed exploration."
    ),
}


def core_instructions(config: HarnessConfig) -> str:
    cache_note = (
        "Preserve existing conversation prefixes; this harness does not rewrite "
        "agent history."
        if config.cache_safe
        else "No cache-preservation guarantee is configured."
    )
    output_filter = config.integrations.get("output_filter", "builtin")
    symbol_indexer = config.integrations.get("symbol_indexer", "builtin")
    return (
        f"{GENERATED_MARKER}\n"
        "# Token-efficient project work\n\n"
        "- Prefer targeted symbol lookups and line ranges to reading whole files.\n"
        "- Reuse information already gathered; avoid repeated searches and reads.\n"
        "- Keep always-on instructions short; load specialized workflows only when needed.\n"
        "- Automatically use `token-harness` MCP tools (passing the absolute workspace path): "
        "`get_tiered_context` / `lookup_symbol` before reading files, `filter_command` for verbose "
        "builds/tests, and `verify_symbols` / `scan_secrets` before finishing edits.\n"
        f"- Fall back to `token-harness lookup` ({symbol_indexer}) and `token-harness filter` "
        f"({output_filter}) if MCP is unavailable.\n"
        f"- {_PROFILE_GUIDANCE[config.profile]}\n"
        f"- {cache_note}\n"
    )
