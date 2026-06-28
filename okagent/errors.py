"""Structured exception hierarchy for OKAgent."""

from okagent.tools.base import ToolResult


class AppError(Exception):
    """Base error with structured fields for programmatic handling."""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict | None = None,
        cause: Exception | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.cause = cause

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


class SessionError(AppError):
    """Session load/not-found/limit errors."""
    pass


class ContextError(AppError):
    """Context compression failure / circuit breaker triggered."""
    pass


class ProviderError(AppError):
    """LLM API call failure / timeout."""
    pass


class ToolError(AppError):
    """Tool param validation / execution timeout / runtime error."""
    pass


class ConfigError(AppError):
    """Invalid config field / missing required field."""
    pass


def format_for_llm(error: AppError) -> str:
    """Human-readable error description for LLM context (no stack traces)."""
    parts = [f"Error [{error.code}]: {error.message}"]
    if error.details:
        for k, v in error.details.items():
            parts.append(f"  {k}: {v}")
    return "\n".join(parts)


def to_tool_result(error: AppError, tool_name: str, duration_ms: int = 0) -> ToolResult:
    """Convert a structured AppError into a ToolResult for the LLM."""
    return ToolResult(
        success=False,
        content="",
        error=format_for_llm(error),
        tool_name=tool_name,
        duration_ms=duration_ms,
    )
