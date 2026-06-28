import asyncio
import logging
import time
from pathlib import Path

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 120  # 2 minutes
MAX_TIMEOUT = 600  # 10 minutes
MAX_OUTPUT_BYTES = 100 * 1024  # 100 KB


class ExecuteCommand(BaseTool):
    name = "execute_command"
    is_readonly = False
    description = (
        "Execute a shell command in the current working directory. "
        "Returns stdout and stderr output. "
        "The command runs with a configurable timeout (default 120s, max 600s). "
        "Output is truncated at 100 KB. "
        "Use this to run build tools, tests, git commands, and other CLI operations."
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to execute, e.g. 'python --version' or 'ls -la'.",
            },
            "timeout": {
                "type": "integer",
                "description": "Timeout in seconds. Defaults to 120, max 600.",
            },
            "working_dir": {
                "type": "string",
                "description": "Working directory for the command, relative to CWD. Defaults to CWD.",
            },
        },
        "required": ["command"],
    }

    async def execute(
        self, command: str = "", timeout: int = 0, working_dir: str = "", **kwargs
    ) -> ToolResult:
        t0 = time.perf_counter()
        cwd = Path.cwd().resolve()

        if not command.strip():
            return ToolResult(
                success=False, content="",
                error="No command provided", tool_name=self.name,
            )
        if "\x00" in command:
            return ToolResult(
                success=False, content="",
                error="Parameter 'command' contains null byte", tool_name=self.name,
            )
        if timeout is not None and timeout < 0:
            return ToolResult(
                success=False, content="",
                error="Parameter 'timeout' must be >= 0", tool_name=self.name,
            )

        run_dir = cwd
        if working_dir:
            try:
                run_dir = (cwd / working_dir).resolve()
            except (ValueError, OSError) as e:
                return ToolResult(
                    success=False, content="",
                    error=f"Invalid working directory: {e}", tool_name=self.name,
                )
            try:
                run_dir.relative_to(cwd)
            except ValueError:
                return ToolResult(
                    success=False, content="",
                    error=f"Path traversal denied: {working_dir!r} is outside the working directory",
                    tool_name=self.name,
                )
            if not run_dir.exists() or not run_dir.is_dir():
                return ToolResult(
                    success=False, content="",
                    error=f"Directory not found: {working_dir!r}",
                    tool_name=self.name,
                )

        actual_timeout = DEFAULT_TIMEOUT
        if timeout is not None and timeout > 0:
            actual_timeout = min(timeout, MAX_TIMEOUT)

        logger.info("cmd=%s timeout=%d cwd=%s", command[:100], actual_timeout, str(run_dir))

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(run_dir),
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(), timeout=actual_timeout
                )
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                duration_ms = int((time.perf_counter() - t0) * 1000)
                logger.warning("Command timed out after %ds: %s", actual_timeout, command[:80])
                return ToolResult(
                    success=False, content="",
                    error=f"Command timed out after {actual_timeout}s: {command[:80]}",
                    tool_name=self.name, duration_ms=duration_ms,
                )

            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")

            output_parts = []
            if stdout:
                if len(stdout) > MAX_OUTPUT_BYTES:
                    stdout = stdout[:MAX_OUTPUT_BYTES] + "\n\n[... stdout truncated at 100 KB ...]"
                output_parts.append(stdout)
            if stderr:
                if len(stderr) > MAX_OUTPUT_BYTES:
                    stderr = stderr[:MAX_OUTPUT_BYTES] + "\n\n[... stderr truncated at 100 KB ...]"
                output_parts.append(f"[stderr]\n{stderr}")

            output = "\n".join(output_parts) if output_parts else "(no output)"
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.info("cmd=%s exit=%d duration_ms=%d", command[:100], proc.returncode, duration_ms)

            return ToolResult(
                success=proc.returncode == 0,
                content=(
                    f"Exit code: {proc.returncode}\n"
                    f"Duration: {duration_ms}ms\n"
                    f"---\n"
                    f"{output}"
                ),
                tool_name=self.name, duration_ms=duration_ms,
            )

        except FileNotFoundError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("Command not found: %s", command[:80])
            return ToolResult(
                success=False, content="",
                error=f"Command not found: {command.split()[0] if command.split() else command}",
                tool_name=self.name, duration_ms=duration_ms,
            )
        except Exception as e:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.error("Command execution failed: %s — %s", command[:80], e)
            return ToolResult(
                success=False, content="",
                error=f"Command execution failed: {e}",
                tool_name=self.name, duration_ms=duration_ms,
            )
