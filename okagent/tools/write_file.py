import logging
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


class WriteFile(BaseTool):
    name = "write_file"
    is_readonly = False
    description = (
        "Write content to a local file. "
        "The file path must be relative to the current working directory. "
        "Creates parent directories if they do not exist. "
        "Overwrites the file if it already exists. "
        "Use this to create new files or completely rewrite existing ones."
    )
    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path to the file to write, e.g. 'src/main.py' or 'README.md'.",
            },
            "content": {
                "type": "string",
                "description": "The full content to write to the file.",
            },
        },
        "required": ["file_path", "content"],
    }

    async def execute(self, file_path: str = "", content: str = "", **kwargs) -> ToolResult:
        if not file_path.strip():
            return ToolResult(success=False, content="", error="Required parameter 'file_path' is empty", tool_name=self.name)
        if "\x00" in file_path:
            return ToolResult(success=False, content="", error="Parameter 'file_path' contains null byte", tool_name=self.name)
        t0 = time.perf_counter()
        cwd = Path.cwd().resolve()

        try:
            target = (cwd / file_path).resolve()
        except (ValueError, OSError) as e:
            return ToolResult(
                success=False, content="",
                error=f"Invalid path: {e}", tool_name=self.name,
            )

        try:
            target.relative_to(cwd)
        except ValueError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error=f"Path traversal denied: {file_path!r} is outside the working directory",
                tool_name=self.name, duration_ms=duration_ms,
            )

        if target.exists() and target.is_dir():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error=f"Cannot write: {file_path!r} is a directory",
                tool_name=self.name, duration_ms=duration_ms,
            )

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            file_size = target.stat().st_size
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.info("file=%s size=%d duration_ms=%d", file_path, file_size, duration_ms)
            return ToolResult(
                success=True,
                content=f"Wrote {file_size:,} bytes to {file_path}",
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
        except OSError as e:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.error("Write failed: %s — %s", file_path, e)
            return ToolResult(
                success=False, content="",
                error=f"Write failed: {e}",
                tool_name=self.name, duration_ms=duration_ms,
            )
