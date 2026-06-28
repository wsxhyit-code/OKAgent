import logging
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


class FindFiles(BaseTool):
    name = "find_files"
    is_readonly = True
    description = (
        "Find files matching a glob pattern. "
        "Searches within the current working directory. "
        "Supports standard glob patterns like '**/*.py', 'src/**/*.ts', '*.md'. "
        "Returns matching file paths sorted by modification time (newest first)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern to match files, e.g. '**/*.py' or 'src/**/*.tsx'.",
            },
            "path": {
                "type": "string",
                "description": "Subdirectory to search in. Defaults to the working directory root.",
            },
        },
        "required": ["pattern"],
    }

    async def execute(self, pattern: str = "", path: str = "", **kwargs) -> ToolResult:
        if not pattern.strip():
            return ToolResult(success=False, content="", error="Required parameter 'pattern' is empty", tool_name=self.name)
        t0 = time.perf_counter()
        cwd = Path.cwd().resolve()

        search_root = cwd
        if path:
            try:
                search_root = (cwd / path).resolve()
            except (ValueError, OSError) as e:
                return ToolResult(
                    success=False, content="",
                    error=f"Invalid path: {e}",
                    tool_name=self.name,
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
                    error=f"Directory not found: {path!r}",
                    tool_name=self.name, duration_ms=duration_ms,
                )

        try:
            matches = sorted(
                search_root.glob(pattern),
                key=lambda p: p.stat().st_mtime if p.exists() else 0,
                reverse=True,
            )
        except Exception as e:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Glob error for pattern=%s: %s", pattern, e)
            return ToolResult(
                success=False, content="",
                error=f"Glob error: {e}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        # Filter to files only, relative paths
        file_paths = []
        for m in matches:
            if m.is_file():
                try:
                    rel = m.relative_to(cwd)
                    file_paths.append(str(rel))
                except ValueError:
                    file_paths.append(str(m))

        duration_ms = int((time.perf_counter() - t0) * 1000)
        if not file_paths:
            logger.info("No files matched pattern=%s", pattern)
            return ToolResult(
                success=True,
                content=f"No files matched pattern: {pattern}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        logger.info("Found %d file(s) matching pattern=%s", len(file_paths), pattern)
        content = f"Found {len(file_paths)} file(s) matching '{pattern}':\n"
        for fp in file_paths[:200]:
            content += f"  {fp}\n"
        if len(file_paths) > 200:
            content += f"  ... and {len(file_paths) - 200} more\n"

        return ToolResult(
            success=True, content=content,
            tool_name=self.name, duration_ms=duration_ms,
        )
