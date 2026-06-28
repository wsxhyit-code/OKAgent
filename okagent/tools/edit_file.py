import logging
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


class EditFile(BaseTool):
    name = "edit_file"
    is_readonly = False
    description = (
        "Edit a file by replacing an exact string with a new string. "
        "The file path must be relative to the current working directory. "
        "Only replaces the first occurrence of the old string. "
        "The old string must match exactly (including whitespace and indentation). "
        "Use this for precise, targeted edits to existing files."
    )
    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path to the file to edit, e.g. 'src/main.py'.",
            },
            "old_string": {
                "type": "string",
                "description": "The exact text to find and replace. Must match exactly once in the file.",
            },
            "new_string": {
                "type": "string",
                "description": "The text to replace it with.",
            },
            "replace_all": {
                "type": "boolean",
                "description": "Replace all occurrences of old_string. Defaults to false (only first occurrence).",
            },
        },
        "required": ["file_path", "old_string", "new_string"],
    }

    async def execute(
        self, file_path: str = "", old_string: str = "",
        new_string: str = "", replace_all: bool = False, **kwargs
    ) -> ToolResult:
        if not file_path.strip():
            return ToolResult(success=False, content="", error="Required parameter 'file_path' is empty", tool_name=self.name)
        if "\x00" in file_path:
            return ToolResult(success=False, content="", error="Parameter 'file_path' contains null byte", tool_name=self.name)
        if not old_string:
            return ToolResult(success=False, content="", error="Required parameter 'old_string' is empty", tool_name=self.name)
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

        if not target.exists():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error=f"File not found: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        if not target.is_file():
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error=f"Not a file: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        if old_string == new_string:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error="old_string and new_string are identical",
                tool_name=self.name, duration_ms=duration_ms,
            )

        try:
            original = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error=f"Cannot read as UTF-8 text: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )
        except PermissionError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return ToolResult(
                success=False, content="",
                error=f"Permission denied reading: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )

        count = original.count(old_string)
        if count == 0:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Edit failed: old_string not found in %s", file_path)
            return ToolResult(
                success=False, content="",
                error="old_string not found in file. Check exact whitespace and indentation.",
                tool_name=self.name, duration_ms=duration_ms,
            )

        if not replace_all and count > 1:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Edit failed: old_string appears %d times in %s", count, file_path)
            return ToolResult(
                success=False, content="",
                error=(
                    f"old_string appears {count} times in the file. "
                    "Use a larger string with more surrounding context to make it unique, "
                    "or set replace_all=true to replace all occurrences."
                ),
                tool_name=self.name, duration_ms=duration_ms,
            )

        try:
            new_content = original.replace(old_string, new_string) if replace_all else original.replace(old_string, new_string, 1)
            target.write_text(new_content, encoding="utf-8")
            duration_ms = int((time.perf_counter() - t0) * 1000)

            replaced = count if replace_all else 1
            logger.info("file=%s occurrences=%d duration_ms=%d", file_path, replaced, duration_ms)
            return ToolResult(
                success=True,
                content=f"Edited {file_path}: {replaced} occurrence(s) replaced",
                tool_name=self.name, duration_ms=duration_ms,
            )
        except PermissionError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Permission denied writing: %s", file_path)
            return ToolResult(
                success=False, content="",
                error=f"Permission denied writing: {file_path!r}",
                tool_name=self.name, duration_ms=duration_ms,
            )
