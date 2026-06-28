"""Tool call tracing with JSONL persistence and trace_id propagation."""

import json
import logging
import threading
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from okagent.session import HISTORY_DIR


_trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")


def set_trace_id(trace_id: str) -> None:
    _trace_id_var.set(trace_id)


def get_trace_id() -> str:
    return _trace_id_var.get()


class TraceFilter(logging.Filter):
    """Inject trace_id from ContextVar into LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        tid = get_trace_id()
        record.trace_id = tid if tid else "-"
        return True


@dataclass
class TraceRecord:
    trace_id: str
    session_id: str
    user_id: str
    timestamp: str
    tool_name: str
    params: dict
    context_msg_count: int
    duration_ms: int
    success: bool
    result_summary: str
    error_code: str | None = None
    error_message: str | None = None


class TraceStore:
    """Thread-safe trace record collector with JSONL persistence."""

    def __init__(self, log_dir: Path | None = None):
        self._records: list[TraceRecord] = []
        self._lock = threading.Lock()
        self._log_path = (log_dir or HISTORY_DIR) / "trace.jsonl"

    def _ensure_dir(self) -> None:
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, record: TraceRecord) -> None:
        with self._lock:
            self._records.append(record)
            self._ensure_dir()
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(_trace_to_dict(record), ensure_ascii=False) + "\n")
                f.flush()

    def get_by_session(self, session_id: str) -> list[TraceRecord]:
        with self._lock:
            return [r for r in self._records if r.session_id == session_id]

    def get_by_trace(self, trace_id: str) -> TraceRecord | None:
        with self._lock:
            for r in self._records:
                if r.trace_id == trace_id:
                    return r
            return None

    def get_recent(self, n: int = 50) -> list[TraceRecord]:
        with self._lock:
            return list(self._records[-n:])


def _trace_to_dict(r: TraceRecord) -> dict:
    d = {
        "trace_id": r.trace_id,
        "session_id": r.session_id,
        "user_id": r.user_id,
        "timestamp": r.timestamp,
        "tool_name": r.tool_name,
        "params": r.params,
        "context_msg_count": r.context_msg_count,
        "duration_ms": r.duration_ms,
        "success": r.success,
        "result_summary": r.result_summary,
    }
    if r.error_code:
        d["error_code"] = r.error_code
    if r.error_message:
        d["error_message"] = r.error_message
    return d
