import logging
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

MAX_SIZE_BYTES = 500 * 1024  # 500 KB


class ReadFile(BaseTool):
    name = "read_file"
    is_readonly = True
    description = (
        "Read the contents of a local file. "
        "The file path must be relative to the current working directory. "
        "Works with any text file. Binary files will be rejected. "
        "Supports offset and limit for reading specific portions of large files. "
        "Returns file metadata and content."
    )
    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path to the file to read, e.g. 'README.md' or 'src/main.py'.",
            },
            "offset": {
                "type": "integer",
                "description": "Line number to start reading from (0-indexed). Defaults to 0.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of lines to read. Omit to read all lines.",
            },
        },
        "required": ["file_path"],
    }

    async def execute(self, file_path: str = "", offset: int = 0, limit: int = 0, **kwargs) -> ToolResult:
        if not file_path.strip():
            return ToolResult(success=False, content="", error="Required parameter 'file_path' is empty", tool_name=self.name)
        if "\x00" in file_path:
            return ToolResult(success=False, content="", error="Parameter 'file_path' contains null byte", tool_name=self.name)
        if offset < 0:
            return ToolResult(success=False, content="", error="Parameter 'offset' must be >= 0", tool_name=self.name)
        t0 = time.perf_counter()
        cwd = Path.cwd().resolve()

        try:
            target = (cwd / file_path).resolve()
        except (ValueError, OSError) as e:
            return ToolResult(
                success=False, content="",
                error=f"Invalid path: {e}",
                tool_name=self.name,
            )

        try:
            target.relative_to(cwd)
        except ValueError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Path traversal denied: %s", file_path)
            return ToolResult(
                success=False, content="",
                error=f"Path traversal denied: {file_path!r} is outside the working directory",
                tool_name=self.name, duration_ms=duration_ms,
            )

        if not target.exists():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("File not found: %s", file_path)
            return ToolResult(
                success=False, content="",
                error=f"File not found: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        if not target.is_file():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Not a file: %s", file_path)
            return ToolResult(
                success=False, content="",
                error=f"Not a file: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        try:
            file_size = target.stat().st_size
            raw = target.read_text(encoding="utf-8")
            lines = raw.split("\n")

            if limit is None or limit <= 0:
                limit = len(lines)

            start = max(0, offset)
            end = min(len(lines), start + limit)
            selected = lines[start:end]
            content = "\n".join(selected)

            if len(raw) > MAX_SIZE_BYTES and limit >= len(lines):
                content = content[:MAX_SIZE_BYTES] + "\n\n[... File truncated at 500 KB ...]"

            header = f"File: {file_path}\nSize: {file_size:,} bytes\nLines: {len(lines)}\n"
            if offset > 0 or (limit is not None and limit > 0 and limit < len(lines)):
                header += f"Showing: L{start}-L{end - 1}\n"
            header += "---\n"

            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.info("file=%s size=%d lines=%d offset=%d limit=%d duration_ms=%d", file_path, file_size, len(lines), offset, limit, duration_ms)
            return ToolResult(
                success=True,
                content=header + content,
                tool_name=self.name, duration_ms=duration_ms,
            )
        except UnicodeDecodeError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Unicode decode error: %s", file_path)
            return ToolResult(
                success=False, content="",
                error=f"Cannot read as UTF-8 text: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )
        except PermissionError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Permission denied: %s", file_path)
            return ToolResult(
                success=False, content="",
                error=f"Permission denied: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )
