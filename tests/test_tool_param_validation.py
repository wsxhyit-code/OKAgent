"""Tests for parameter validation across all 9 tools."""

import asyncio

import pytest

from okagent.tools.calculator import Calculator
from okagent.tools.edit_file import EditFile
from okagent.tools.execute_command import ExecuteCommand
from okagent.tools.find_files import FindFiles
from okagent.tools.read_docs import ReadDocs
from okagent.tools.read_file import ReadFile
from okagent.tools.search import Search
from okagent.tools.search_code import SearchCode
from okagent.tools.write_file import WriteFile


def run(tool, **kwargs):
    return asyncio.run(tool.execute(**kwargs))


# ── Empty required params ──

class TestEmptyRequiredParams:
    def test_read_file_empty_path(self):
        r = run(ReadFile(), file_path="")
        assert r.success is False
        assert "file_path" in r.error.lower()

    def test_write_file_empty_path(self):
        r = run(WriteFile(), file_path="", content="x")
        assert r.success is False
        assert "file_path" in r.error.lower()

    def test_edit_file_empty_path(self):
        r = run(EditFile(), file_path="", old_string="x", new_string="y")
        assert r.success is False
        assert "file_path" in r.error.lower()

    def test_edit_file_empty_old_string(self):
        r = run(EditFile(), file_path="f", old_string="", new_string="y")
        assert r.success is False
        assert "old_string" in r.error.lower()

    def test_execute_command_empty(self):
        r = run(ExecuteCommand(), command="")
        assert r.success is False
        assert "command" in r.error.lower()

    def test_find_files_empty_pattern(self):
        r = run(FindFiles(), pattern="")
        assert r.success is False
        assert "pattern" in r.error.lower()

    def test_search_code_empty_pattern(self):
        r = run(SearchCode(), pattern="")
        assert r.success is False
        assert "pattern" in r.error.lower()

    def test_calculator_empty_expression(self):
        r = run(Calculator(), expression="")
        assert r.success is False

    def test_search_empty_query(self):
        r = run(Search(), query="")
        assert r.success is False

    def test_read_docs_empty_path(self):
        r = run(ReadDocs(), file_path="")
        assert r.success is False


# ── Null byte injection ──

class TestNullByte:
    def test_read_file_null_byte(self):
        r = run(ReadFile(), file_path="test\x00.py")
        assert r.success is False
        assert "null" in r.error.lower()

    def test_write_file_null_byte(self):
        r = run(WriteFile(), file_path="test\x00.py", content="x")
        assert r.success is False
        assert "null" in r.error.lower()

    def test_edit_file_null_byte(self):
        r = run(EditFile(), file_path="test\x00.py", old_string="x", new_string="y")
        assert r.success is False
        assert "null" in r.error.lower()

    def test_execute_command_null_byte(self):
        r = run(ExecuteCommand(), command="ls\x00rm")
        assert r.success is False
        assert "null" in r.error.lower()

    def test_read_docs_null_byte(self):
        r = run(ReadDocs(), file_path="test\x00.py")
        assert r.success is False
        assert "null" in r.error.lower()


# ── Out-of-range params ──

class TestOutOfRangeParams:
    def test_read_file_negative_offset(self):
        r = run(ReadFile(), file_path="test.py", offset=-1)
        assert r.success is False
        assert "offset" in r.error.lower()

    def test_execute_command_negative_timeout(self):
        r = run(ExecuteCommand(), command="echo x", timeout=-1)
        assert r.success is False
        assert "timeout" in r.error.lower()

    def test_search_code_negative_context_lines(self):
        r = run(SearchCode(), pattern="x", context_lines=-1)
        assert r.success is False
        assert "context_lines" in r.error.lower()


# ── Path traversal ──

class TestPathTraversal:
    def test_read_file_parent_ref(self):
        r = run(ReadFile(), file_path="../etc/passwd")
        assert r.success is False
        assert "traversal" in r.error.lower()

    def test_write_file_parent_ref(self):
        r = run(WriteFile(), file_path="../malicious.txt", content="x")
        assert r.success is False
        assert "traversal" in r.error.lower()

    def test_edit_file_parent_ref(self):
        r = run(EditFile(), file_path="../file.txt", old_string="a", new_string="b")
        assert r.success is False
        assert "traversal" in r.error.lower()

    def test_read_docs_parent_ref(self):
        r = run(ReadDocs(), file_path="../secret.txt")
        assert r.success is False
        assert "traversal" in r.error.lower()

    def test_find_files_parent_ref(self):
        r = run(FindFiles(), pattern="*", path="../escape")
        assert r.success is False

    def test_search_code_parent_ref(self):
        r = run(SearchCode(), pattern=".*", path="../escape")
        assert r.success is False

    def test_execute_command_parent_ref(self):
        r = run(ExecuteCommand(), command="echo x", working_dir="../escape")
        assert r.success is False
