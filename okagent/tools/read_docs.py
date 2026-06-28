import logging
import os
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

ALLOWED_SUFFIXES = {
    ".txt", ".md", ".py", ".yaml", ".yml",
    ".json", ".toml", ".cfg", ".ini", ".env",
    ".log", ".csv", ".rst", ".xml", ".html",
}

MAX_SIZE_BYTES = 100 * 1024  # 100 KB


class ReadDocs(BaseTool):
    name = "read_docs"
    is_readonly = True
    description = (
        "Read the contents of a local text file. "
        "The file path must be relative to the current working directory. "
        "Only text files (txt, md, py, yaml, json, toml, cfg, ini, env, log, csv, etc.) "
        "are allowed. Binary files will be rejected. "
        "Return the file content as a string."
    )
    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": (
                    "Relative path to the file to read, "
                    "e.g. 'README.md' or 'src/main.py'. "
                    "Must be within the current working directory."
                ),
            }
        },
        "required": ["file_path"],
    }

    async def execute(self, file_path: str = "", **kwargs) -> ToolResult:
        if not file_path.strip():
            return ToolResult(
                success=False, content="",
                error="Required parameter 'file_path' is empty",
                tool_name=self.name,
            )
        if "\x00" in file_path:
            return ToolResult(
                success=False, content="",
                error="Parameter 'file_path' contains null byte",
                tool_name=self.name,
            )
        t0 = time.perf_counter()
        cwd = Path.cwd().resolve()

        try:
            target = (cwd / file_path).resolve()
        except (ValueError, OSError) as e:
            logger.warning("Invalid path: %s — %s", file_path, e)
            return ToolResult(
                success=False, content="",
                error=f"Invalid path: {e}",
                tool_name=self.name,
            )

        # Security check: must be within CWD subtree
        try:
            target.relative_to(cwd)
        except ValueError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Path traversal denied: %s", file_path)
            return ToolResult(
                success=False,
                content="",
                error=f"Path traversal denied: {file_path!r} is outside the working directory",
                tool_name=self.name,
                duration_ms=duration_ms,
            )

        if not target.exists():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False,
                content="",
                error=f"File not found: {file_path!r}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )

        if not target.is_file():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False,
                content="",
                error=f"Not a file: {file_path!r}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )

        suffix = target.suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False,
                content="",
                error=f"File type not allowed: {suffix}. Allowed types: {', '.join(sorted(ALLOWED_SUFFIXES))}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )

        try:
            file_size = target.stat().st_size
            content = target.read_text(encoding="utf-8")
            if len(content) > MAX_SIZE_BYTES:
                content = content[:MAX_SIZE_BYTES] + "\n\n[... File truncated at 100 KB ...]"

            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.info("file=%s size=%d duration_ms=%d", file_path, file_size, duration_ms)
            return ToolResult(
                success=True,
                content=(
                    f"File: {file_path}\n"
                    f"Size: {file_size:,} bytes\n"
                    f"---\n"
                    f"{content}"
                ),
                tool_name=self.name,
                duration_ms=duration_ms,
            )
        except UnicodeDecodeError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Unicode decode error: %s", file_path)
            return ToolResult(
                success=False,
                content="",
                error=f"Cannot read as UTF-8 text: {file_path!r}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )
        except PermissionError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Permission denied: %s", file_path)
            return ToolResult(
                success=False,
                content="",
                error=f"Permission denied: {file_path!r}",
                tool_name=self.name,
                duration_ms=duration_ms,
            )
