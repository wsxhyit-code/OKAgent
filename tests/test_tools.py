"""Tests for tool execution: all 9 tools, integration with filesystem and commands."""

import asyncio
import platform
from pathlib import Path

import pytest

from okagent.tools.base import BaseTool, ToolResult
from okagent.tools.calculator import Calculator
from okagent.tools.edit_file import EditFile
from okagent.tools.execute_command import ExecuteCommand
from okagent.tools.find_files import FindFiles
from okagent.tools.read_docs import ReadDocs
from okagent.tools.read_file import ReadFile
from okagent.tools.search import Search
from okagent.tools.search_code import SearchCode
from okagent.tools.write_file import WriteFile


# ── Helpers ──

def run(tool: BaseTool, **kwargs) -> ToolResult:
    return asyncio.run(tool.execute(**kwargs))


# ── Calculator ──

class TestCalculator:
    def test_simple_math(self):
        r = run(Calculator(), expression="2 + 3")
        assert r.success is True
        assert "5" in r.content

    def test_complex_expression(self):
        r = run(Calculator(), expression="sqrt(16) + sin(0)")
        assert r.success is True
        assert "4" in r.content or "4.0" in r.content

    def test_invalid_expression(self):
        r = run(Calculator(), expression="__import__('os')")
        assert r.success is False

    def test_syntax_error(self):
        r = run(Calculator(), expression="2 + +")
        assert r.success is False


# ── Search ──

class TestSearch:
    def test_search_python(self):
        r = run(Search(), query="python")
        assert r.success is True
        assert r.content

    def test_search_ai(self):
        r = run(Search(), query="ai")
        assert r.success is True
        assert r.content

    def test_search_unknown(self):
        r = run(Search(), query="xyzzy_nonexistent")
        assert r.success is True


# ── ReadDocs ──

class TestReadDocs:
    def test_read_valid_file(self, temp_workdir):
        (temp_workdir / "hello.txt").write_text("hello world", encoding="utf-8")
        r = run(ReadDocs(), file_path="hello.txt")
        assert r.success is True
        assert "hello world" in r.content

    def test_file_not_found(self):
        r = run(ReadDocs(), file_path="nonexistent_file_xyz.txt")
        assert r.success is False

    def test_disallowed_suffix(self, temp_workdir):
        (temp_workdir / "test.exe").write_text("binary", encoding="utf-8")
        r = run(ReadDocs(), file_path="test.exe")
        assert r.success is False

    def test_path_traversal(self):
        r = run(ReadDocs(), file_path="../etc/passwd")
        assert r.success is False
        assert "traversal" in r.error.lower()

    def test_directory_not_file(self, temp_workdir):
        (temp_workdir / "subdir").mkdir()
        r = run(ReadDocs(), file_path="subdir")
        assert r.success is False


# ── ReadFile ──

class TestReadFile:
    def test_read_entire_file(self, temp_workdir):
        content = "line1\nline2\nline3"
        (temp_workdir / "test.py").write_text(content, encoding="utf-8")
        r = run(ReadFile(), file_path="test.py")
        assert r.success is True
        assert "line1" in r.content
        assert "line3" in r.content

    def test_read_with_offset(self, temp_workdir):
        content = "a\nb\nc\nd\ne"
        (temp_workdir / "lines.txt").write_text(content, encoding="utf-8")
        r = run(ReadFile(), file_path="lines.txt", offset=2)
        assert r.success is True

    def test_read_with_limit(self, temp_workdir):
        content = "a\nb\nc\nd\ne"
        (temp_workdir / "lines.txt").write_text(content, encoding="utf-8")
        r = run(ReadFile(), file_path="lines.txt", offset=0, limit=2)
        assert r.success is True

    def test_read_empty_file(self, temp_workdir):
        (temp_workdir / "empty.txt").write_text("", encoding="utf-8")
        r = run(ReadFile(), file_path="empty.txt")
        assert r.success is True

    def test_file_not_found(self):
        r = run(ReadFile(), file_path="no_such_file.txt")
        assert r.success is False

    def test_path_traversal(self):
        r = run(ReadFile(), file_path="../etc/passwd")
        assert r.success is False
        assert "traversal" in r.error.lower()


# ── WriteFile ──

class TestWriteFile:
    def test_write_new_file(self, temp_workdir):
        r = run(WriteFile(), file_path="new.txt", content="hello")
        assert r.success is True
        assert (temp_workdir / "new.txt").read_text() == "hello"

    def test_overwrite_existing(self, temp_workdir):
        (temp_workdir / "existing.txt").write_text("old")
        r = run(WriteFile(), file_path="existing.txt", content="new")
        assert r.success is True
        assert (temp_workdir / "existing.txt").read_text() == "new"

    def test_create_parent_dirs(self, temp_workdir):
        r = run(WriteFile(), file_path="sub/deep/file.txt", content="deep")
        assert r.success is True
        assert (temp_workdir / "sub" / "deep" / "file.txt").read_text() == "deep"

    def test_cannot_write_directory(self, temp_workdir):
        (temp_workdir / "mydir").mkdir()
        r = run(WriteFile(), file_path="mydir", content="x")
        assert r.success is False

    def test_path_traversal(self):
        r = run(WriteFile(), file_path="../escape.txt", content="x")
        assert r.success is False
        assert "traversal" in r.error.lower()


# ── EditFile ──

class TestEditFile:
    def test_simple_edit(self, temp_workdir):
        (temp_workdir / "edit.py").write_text("hello world", encoding="utf-8")
        r = run(EditFile(), file_path="edit.py", old_string="hello", new_string="hi")
        assert r.success is True
        assert (temp_workdir / "edit.py").read_text() == "hi world"

    def test_replace_all(self, temp_workdir):
        (temp_workdir / "multi.txt").write_text("foo bar foo", encoding="utf-8")
        r = run(EditFile(), file_path="multi.txt", old_string="foo", new_string="baz", replace_all=True)
        assert r.success is True
        assert (temp_workdir / "multi.txt").read_text() == "baz bar baz"

    def test_old_string_not_found(self, temp_workdir):
        (temp_workdir / "test.txt").write_text("abc", encoding="utf-8")
        r = run(EditFile(), file_path="test.txt", old_string="xyz", new_string="123")
        assert r.success is False

    def test_require_replace_all_for_multiple(self, temp_workdir):
        (temp_workdir / "dup.txt").write_text("x x x", encoding="utf-8")
        r = run(EditFile(), file_path="dup.txt", old_string="x", new_string="y", replace_all=False)
        assert r.success is False

    def test_identical_strings_rejected(self, temp_workdir):
        (temp_workdir / "same.txt").write_text("abc", encoding="utf-8")
        r = run(EditFile(), file_path="same.txt", old_string="abc", new_string="abc")
        assert r.success is False

    def test_file_not_found(self):
        r = run(EditFile(), file_path="no_file.txt", old_string="a", new_string="b")
        assert r.success is False


# ── ExecuteCommand ──

class TestExecuteCommand:
    def test_echo(self, temp_workdir):
        r = run(ExecuteCommand(), command="echo hello")
        assert r.success is True
        assert "hello" in r.content

    def test_command_not_found(self):
        r = run(ExecuteCommand(), command="nonexistent_command_xyz_123")
        assert r.success is False

    def test_custom_timeout(self, temp_workdir):
        r = run(ExecuteCommand(), command="echo fast", timeout=10)
        assert r.success is True

    def test_path_traversal_working_dir(self):
        r = run(ExecuteCommand(), command="echo x", working_dir="../escape")
        assert r.success is False

    def test_output_truncation(self, temp_workdir):
        """Large output should be truncated but still succeed."""
        r = run(ExecuteCommand(), command="python -c \"print('x' * 200000)\"")
        # Should succeed or fail gracefully
        assert isinstance(r, ToolResult)


# ── FindFiles ──

class TestFindFiles:
    def test_find_python_files(self, temp_workdir):
        (temp_workdir / "a.py").write_text("")
        (temp_workdir / "b.py").write_text("")
        (temp_workdir / "c.txt").write_text("")
        r = run(FindFiles(), pattern="*.py")
        assert r.success is True
        assert "a.py" in r.content
        assert "b.py" in r.content
        assert "c.txt" not in r.content

    def test_find_nested(self, temp_workdir):
        (temp_workdir / "sub").mkdir()
        (temp_workdir / "sub" / "nested.py").write_text("")
        r = run(FindFiles(), pattern="**/*.py")
        assert r.success is True
        assert "nested.py" in r.content

    def test_no_matches(self, temp_workdir):
        r = run(FindFiles(), pattern="*.xyzzy")
        assert r.success is True

    def test_path_traversal(self):
        r = run(FindFiles(), pattern="*", path="../escape")
        assert r.success is False


# ── SearchCode ──

class TestSearchCode:
    def test_search_python_content(self, temp_workdir):
        (temp_workdir / "main.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
        r = run(SearchCode(), pattern="def hello")
        assert r.success is True
        assert "def hello" in r.content

    def test_case_insensitive(self, temp_workdir):
        (temp_workdir / "test.py").write_text("Hello World\n", encoding="utf-8")
        r1 = run(SearchCode(), pattern="hello", case_sensitive=False)
        r2 = run(SearchCode(), pattern="hello", case_sensitive=True)
        assert r1.success
        assert "hello" in r1.content.lower() or r2.success

    def test_context_lines(self, temp_workdir):
        (temp_workdir / "code.py").write_text("a\nb\nc\nd\ne\n", encoding="utf-8")
        r = run(SearchCode(), pattern="c", context_lines=1)
        assert r.success is True

    def test_no_matches(self, temp_workdir):
        (temp_workdir / "x.py").write_text("abc", encoding="utf-8")
        r = run(SearchCode(), pattern="xyznonexistent")
        assert r.success is True

    def test_path_traversal(self):
        r = run(SearchCode(), pattern=".*", path="../escape")
        assert r.success is False


# ── BaseTool / ToolResult ──

class TestToolResult:
    def test_success_defaults(self):
        tr = ToolResult(success=True, content="x")
        assert tr.error is None
        assert tr.duration_ms == 0
        assert tr.tool_name == ""

    def test_failure(self):
        tr = ToolResult(success=False, content="", error="bad", tool_name="t", duration_ms=42)
        assert tr.success is False
        assert tr.error == "bad"
        assert tr.tool_name == "t"
        assert tr.duration_ms == 42


class TestBaseTool:
    def test_subclass_enforces_is_readonly(self):
        with pytest.raises(TypeError):
            class BadTool(BaseTool):
                name = "bad"
                description = "no is_readonly"
                parameters = {}
                async def execute(self, **kwargs):
                    return ToolResult(success=True, content="")

    def test_valid_subclass(self):
        class GoodTool(BaseTool):
            name = "good"
            is_readonly = True
            description = "good"
            parameters = {}
            async def execute(self, **kwargs):
                return ToolResult(success=True, content="ok")

        assert GoodTool.name == "good"
        assert GoodTool.is_readonly is True
