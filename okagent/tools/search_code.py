import logging
import re
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

MAX_MATCHES = 100
MAX_FILE_SIZE = 200 * 1024  # 200 KB per file

TEXT_SUFFIXES = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt",
    ".c", ".cpp", ".h", ".hpp", ".cc", ".cs", ".rb", ".php", ".swift",
    ".txt", ".md", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini",
    ".xml", ".html", ".css", ".scss", ".sass", ".less", ".sql", ".sh",
    ".bash", ".zsh", ".ps1", ".bat", ".cmake", ".dockerfile", ".env",
    ".log", ".csv", ".rst", ".vue", ".svelte", ".lua", ".r", ".pl",
    ".scala", ".clj", ".ex", ".exs", ".erl", ".hrl", ".hs", ".elm",
    ".zig", ".nim", ".tf", ".proto", ".graphql",
}


class SearchCode(BaseTool):
    name = "search_code"
    is_readonly = True
    description = (
        "Search file contents using regular expressions. "
        "Searches within the current working directory. "
        "Supports full regex syntax, case-insensitive mode, "
        "and filtering by glob pattern or file type. "
        "Returns matching lines with file paths and line numbers."
    )
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Regular expression pattern to search for, e.g. 'def handle_' or 'import.*from'.",
            },
            "path": {
                "type": "string",
                "description": "Subdirectory or file to search in. Defaults to the working directory root.",
            },
            "glob": {
                "type": "string",
                "description": "Glob pattern to filter files, e.g. '*.py' or 'src/**/*.ts'.",
            },
            "case_sensitive": {
                "type": "boolean",
                "description": "Whether the search is case-sensitive. Defaults to false.",
            },
            "context_lines": {
                "type": "integer",
                "description": "Number of context lines to show around each match. Defaults to 0.",
            },
        },
        "required": ["pattern"],
    }

    async def execute(
        self, pattern: str = "", path: str = "", glob: str = "",
        case_sensitive: bool = False, context_lines: int = 0, **kwargs
    ) -> ToolResult:
        if not pattern.strip():
            return ToolResult(success=False, content="", error="Required parameter 'pattern' is empty", tool_name=self.name)
        if context_lines < 0:
            return ToolResult(success=False, content="", error="Parameter 'context_lines' must be >= 0", tool_name=self.name)
        t0 = time.perf_counter()
        cwd = Path.cwd().resolve()

        search_root = cwd
        if path:
            try:
                search_root = (cwd / path).resolve()
            except (ValueError, OSError) as e:
                return ToolResult(
                    success=False, content="",
                    error=f"Invalid path: {e}", tool_name=self.name,
                )
            try:
                search_root.relative_to(cwd)
            except ValueError:
                return ToolResult(
                    success=False, content="",
                    error=f"Path traversal denied: {path!r} is outside the working directory",
                    tool_name=self.name,
                )
            if not search_root.exists():
                duration_ms = int((time.perf_counter() - t0) * 1000)
                return ToolResult(
                    success=False, content="",
                    error=f"Path not found: {path!r}",
                    tool_name=self.name, duration_ms=duration_ms,
                )

        try:
            flags = 0 if case_sensitive else re.IGNORECASE
            compiled = re.compile(pattern, flags)
        except re.error as e:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Invalid regex pattern=%s: %s", pattern, e)
            return ToolResult(
                success=False, content="",
                error=f"Invalid regex pattern: {e}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        results: list[str] = []
        match_count = 0

        if search_root.is_file():
            files = [search_root]
        else:
            glob_pattern = glob if glob else "**/*"
            files = sorted(search_root.glob(glob_pattern))

        for f in files:
            if not f.is_file():
                continue
            if f.suffix.lower() not in TEXT_SUFFIXES:
                continue

            try:
                if f.stat().st_size > MAX_FILE_SIZE:
                    continue
            except OSError:
                continue

            try:
                lines = f.read_text(encoding="utf-8", errors="replace").split("\n")
            except (PermissionError, OSError):
                continue

            for i, line in enumerate(lines):
                if compiled.search(line):
                    match_count += 1
                    if match_count > MAX_MATCHES:
                        break

                    try:
                        rel_path = str(f.relative_to(cwd))
                    except ValueError:
                        rel_path = str(f)

                    if context_lines > 0:
                        ctx_start = max(0, i - context_lines)
                        ctx_end = min(len(lines), i + context_lines + 1)
                        ctx_lines = []
                        for j in range(ctx_start, ctx_end):
                            marker = ">" if j == i else " "
                            ctx_lines.append(f"  {marker} L{j}: {lines[j]}")
                        results.append(f"\n{rel_path}:\n" + "\n".join(ctx_lines))
                    else:
                        results.append(f"{rel_path}:{i + 1}: {line}")

            if match_count > MAX_MATCHES:
                results.append(f"\n... search stopped after {MAX_MATCHES} matches.")
                break

        duration_ms = int((time.perf_counter() - t0) * 1000)
        if not results:
            logger.info("No matches for pattern=%s", pattern)
            return ToolResult(
                success=True,
                content=f"No matches found for pattern: {pattern!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        logger.info("Found %d match(es) for pattern=%s duration_ms=%d", match_count, pattern, duration_ms)
        return ToolResult(
            success=True,
            content=f"Found {match_count} match(es) for '{pattern}':\n" + "\n".join(results),
            tool_name=self.name, duration_ms=duration_ms,
        )
