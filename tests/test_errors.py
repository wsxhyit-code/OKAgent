"""Tests for the layered exception hierarchy in errors.py."""

import pytest

from okagent.errors import (
    AppError,
    ConfigError,
    ContextError,
    ProviderError,
    SessionError,
    ToolError,
    format_for_llm,
    to_tool_result,
)
from okagent.tools.base import ToolResult


class TestAppError:
    def test_create_basic(self):
        e = AppError("TEST_CODE", "Something went wrong")
        assert e.code == "TEST_CODE"
        assert e.message == "Something went wrong"
        assert e.details == {}
        assert e.cause is None

    def test_create_with_details(self):
        e = AppError("TEST_CODE", "msg", details={"key": "val"})
        assert e.details == {"key": "val"}

    def test_create_with_cause(self):
        cause = ValueError("root cause")
        e = AppError("TEST_CODE", "msg", cause=cause)
        assert e.cause is cause

    def test_str_format(self):
        e = AppError("E001", "Not found")
        assert str(e) == "[E001] Not found"


class TestErrorSubclasses:
    def test_session_error(self):
        e = SessionError("SESS_001", "Session not found")
        assert isinstance(e, AppError)
        assert e.code == "SESS_001"

    def test_context_error(self):
        e = ContextError("CTX_001", "Compression failed")
        assert isinstance(e, AppError)

    def test_provider_error(self):
        e = ProviderError("PROV_001", "API timeout")
        assert isinstance(e, AppError)

    def test_tool_error(self):
        e = ToolError("TOOL_001", "Tool execution failed")
        assert isinstance(e, AppError)

    def test_config_error(self):
        e = ConfigError("CFG_001", "Missing required field")
        assert isinstance(e, AppError)

    def test_subclasses_are_not_siblings(self):
        e = SessionError("X", "msg")
        assert isinstance(e, AppError)
        assert not isinstance(e, ToolError)


class TestFormatForLLM:
    def test_basic_format(self):
        e = AppError("E001", "Something broke")
        result = format_for_llm(e)
        assert "E001" in result
        assert "Something broke" in result
        assert "Traceback" not in result
        assert "stack" not in result.lower()

    def test_with_details(self):
        e = AppError("E001", "msg", details={"session_id": "abc", "retries": 3})
        result = format_for_llm(e)
        assert "session_id: abc" in result
        assert "retries: 3" in result

    def test_no_stacktrace(self):
        try:
            raise ValueError("deep")
        except ValueError as ve:
            e = ProviderError("PROV", "wrapped", cause=ve)
        result = format_for_llm(e)
        assert "Traceback" not in result
        assert "File " not in result

    def test_format_is_plain_text(self):
        e = ToolError("TOOL", "bad input", details={"param": "file_path"})
        result = format_for_llm(e)
        assert result.startswith("Error [TOOL]")


class TestToToolResult:
    def test_converts_to_tool_result(self):
        e = ToolError("TOOL_001", "failed execution")
        tr = to_tool_result(e, "my_tool", 150)
        assert isinstance(tr, ToolResult)
        assert tr.success is False
        assert tr.content == ""
        assert tr.tool_name == "my_tool"
        assert tr.duration_ms == 150

    def test_error_content_is_formatted(self):
        e = AppError("E01", "bad thing", details={"info": "x"})
        tr = to_tool_result(e, "t", 0)
        assert "E01" in tr.error
        assert "info" in tr.error
        assert "bad thing" in tr.error

    def test_defaults(self):
        e = AppError("X", "y")
        tr = to_tool_result(e, "t")
        assert tr.duration_ms == 0


class TestErrorInheritance:
    def test_catch_all_app_errors(self):
        errors = [
            SessionError("A", "a"),
            ContextError("B", "b"),
            ProviderError("C", "c"),
            ToolError("D", "d"),
            ConfigError("E", "e"),
        ]
        for err in errors:
            assert isinstance(err, AppError)

    def test_exception_compatible(self):
        """AppErrors are standard Exceptions, can be raised and caught."""
        with pytest.raises(AppError):
            raise ToolError("T001", "boom")
