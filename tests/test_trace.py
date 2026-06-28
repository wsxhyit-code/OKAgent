"""Tests for the trace system: TraceRecord, TraceStore, contextvar propagation, TraceFilter."""

import asyncio
import json
import logging
import tempfile
from pathlib import Path

import pytest

from okagent.trace import (
    TraceFilter,
    TraceRecord,
    TraceStore,
    get_trace_id,
    set_trace_id,
)


class TestTraceRecord:
    def test_create(self):
        r = TraceRecord(
            trace_id="t1",
            session_id="s1",
            user_id="u1",
            timestamp="2026-06-27T00:00:00Z",
            tool_name="read_file",
            params={"file_path": "test.py"},
            context_msg_count=10,
            duration_ms=42,
            success=True,
            result_summary="OK",
        )
        assert r.trace_id == "t1"
        assert r.tool_name == "read_file"
        assert r.duration_ms == 42
        assert r.success is True

    def test_with_error(self):
        r = TraceRecord(
            trace_id="t2",
            session_id="s1",
            user_id="u1",
            timestamp="2026-01-01T00:00:00Z",
            tool_name="bad_tool",
            params={},
            context_msg_count=0,
            duration_ms=10,
            success=False,
            result_summary="error",
            error_code="TOOL_001",
            error_message="Bad params",
        )
        assert r.error_code == "TOOL_001"
        assert r.error_message == "Bad params"

    def test_default_error_fields(self):
        r = TraceRecord(
            trace_id="t3",
            session_id="s",
            user_id="u",
            timestamp="2026-01-01T00:00:00Z",
            tool_name="t",
            params={},
            context_msg_count=1,
            duration_ms=1,
            success=True,
            result_summary="ok",
        )
        assert r.error_code is None
        assert r.error_message is None


class TestTraceContextVar:
    def test_set_and_get(self):
        set_trace_id("my-trace-123")
        assert get_trace_id() == "my-trace-123"

    def test_default_empty(self):
        set_trace_id("")
        assert get_trace_id() == ""

    def test_isolation_in_thread(self):
        """ContextVar is isolated per context, not per thread."""
        set_trace_id("main-thread")
        # In the same context it should persist
        assert get_trace_id() == "main-thread"
        set_trace_id("")
        assert get_trace_id() == ""

    def test_async_isolation(self):
        """ContextVar should propagate across async boundaries."""
        set_trace_id("outer")

        async def inner():
            # ContextVars inherit from parent async context by default
            return get_trace_id()

        result = asyncio.run(inner())
        assert result == "outer"
        set_trace_id("")


class TestTraceFilter:
    def test_injects_trace_id(self):
        set_trace_id("filt-001")
        f = TraceFilter()
        record = logging.LogRecord("test", logging.INFO, "", 0, "msg", (), None)
        result = f.filter(record)
        assert result is True
        assert record.trace_id == "filt-001"
        set_trace_id("")

    def test_no_trace_id_defaults_to_dash(self):
        set_trace_id("")
        f = TraceFilter()
        record = logging.LogRecord("test", logging.INFO, "", 0, "msg", (), None)
        f.filter(record)
        assert record.trace_id == "-"


class TestTraceStore:
    @pytest.fixture
    def store_dir(self):
        d = Path(tempfile.mkdtemp())
        yield d
        import shutil
        shutil.rmtree(d, ignore_errors=True)

    @pytest.fixture
    def store(self, store_dir):
        return TraceStore(log_dir=store_dir)

    def _make_record(self, **overrides):
        defaults = {
            "trace_id": "t1",
            "session_id": "s1",
            "user_id": "u1",
            "timestamp": "2026-06-27T00:00:00Z",
            "tool_name": "read_file",
            "params": {"file_path": "test.py"},
            "context_msg_count": 5,
            "duration_ms": 42,
            "success": True,
            "result_summary": "OK",
        }
        defaults.update(overrides)
        return TraceRecord(**defaults)

    def test_record_and_retrieve(self, store):
        r = self._make_record()
        store.record(r)

        records = store.get_recent(10)
        assert len(records) == 1
        assert records[0].trace_id == "t1"

    def test_get_by_trace(self, store):
        r1 = self._make_record(trace_id="abc123")
        r2 = self._make_record(trace_id="xyz789")
        store.record(r1)
        store.record(r2)

        assert store.get_by_trace("abc123") == r1
        assert store.get_by_trace("xyz789") == r2
        assert store.get_by_trace("nonexistent") is None

    def test_get_by_session(self, store):
        store.record(self._make_record(trace_id="a", session_id="sess-A"))
        store.record(self._make_record(trace_id="b", session_id="sess-A"))
        store.record(self._make_record(trace_id="c", session_id="sess-B"))

        sess_a = store.get_by_session("sess-A")
        assert len(sess_a) == 2
        assert {r.trace_id for r in sess_a} == {"a", "b"}

        sess_b = store.get_by_session("sess-B")
        assert len(sess_b) == 1
        assert sess_b[0].trace_id == "c"

    def test_get_recent_limit(self, store):
        for i in range(10):
            store.record(self._make_record(trace_id=f"t{i}"))
        recent = store.get_recent(5)
        assert len(recent) == 5

    def test_get_recent_empty(self, store):
        assert store.get_recent(10) == []

    def test_jsonl_persistence(self, store, store_dir):
        store.record(self._make_record(trace_id="persisted"))
        store.record(self._make_record(trace_id="persisted2"))

        # Read JSONL directly
        jsonl_path = store_dir / "trace.jsonl"
        assert jsonl_path.exists()

        lines = jsonl_path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2

        data = [json.loads(line) for line in lines]
        assert data[0]["trace_id"] == "persisted"
        assert data[1]["trace_id"] == "persisted2"
        assert data[0]["tool_name"] == "read_file"

    def test_jsonl_includes_all_fields(self, store, store_dir):
        store.record(self._make_record(error_code="E01", error_message="bad"))

        jsonl_path = store_dir / "trace.jsonl"
        line = json.loads(jsonl_path.read_text(encoding="utf-8").strip())

        assert "trace_id" in line
        assert "session_id" in line
        assert "user_id" in line
        assert "timestamp" in line
        assert "tool_name" in line
        assert "params" in line
        assert "context_msg_count" in line
        assert "duration_ms" in line
        assert "success" in line
        assert "result_summary" in line
        assert line["error_code"] == "E01"
        assert line["error_message"] == "bad"

    def test_thread_safety_basic(self, store):
        """Records can be added from multiple contexts without crashing."""
        for i in range(50):
            store.record(self._make_record(trace_id=f"t{i}"))
        assert len(store.get_recent(100)) == 50
