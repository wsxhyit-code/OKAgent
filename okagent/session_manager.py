"""Session isolation management with per-session ContextManager."""

import logging
import time
import uuid
from dataclasses import dataclass, field

from okagent.context import ContextConfig, ContextManager
from okagent.session import (
    delete_session as _delete_session_file,
    list_sessions as _list_session_files,
    load_session as _load_session_file,
    migrate_existing_sessions,
    save_session as _save_session_file,
    _now as _session_now,
    HISTORY_DIR,
)
from okagent.types import AppConfig, Session

logger = logging.getLogger(__name__)


@dataclass
class SessionRecord:
    session: Session
    ctx: "ContextManager"
    user_id: str
    created_at: float
    last_used_at: float


class SessionManager:
    """Manages session lifecycle: create, switch, destroy, persist, resource cleanup."""

    def __init__(self, config: AppConfig, user_id: str = "default"):
        self._user_id = user_id
        self._records: dict[str, SessionRecord] = {}
        self._active_id: str | None = None
        self._ctx_config = ContextConfig(
            max_tokens=config.context_max_tokens,
            keep_recent_tokens=config.context_keep_recent_tokens,
            max_compress_failures=config.context_max_failures,
        )
        migrate_existing_sessions()

    # ── Active session accessors ──

    @property
    def active_session(self) -> Session:
        if self._active_id is None:
            raise RuntimeError("No active session")
        return self._records[self._active_id].session

    @property
    def active_ctx(self) -> ContextManager:
        if self._active_id is None:
            raise RuntimeError("No active session")
        return self._records[self._active_id].ctx

    @property
    def active_id(self) -> str | None:
        return self._active_id

    # ── Lifecycle ──

    def create_session(self, user_id: str | None = None) -> str:
        uid = user_id or self._user_id
        now_ts = _session_now()
        session = Session(
            id=uuid.uuid4().hex[:12],
            created_at=now_ts,
            updated_at=now_ts,
            user_id=uid,
        )
        ctx = ContextManager(list(session.messages), self._ctx_config)
        now = time.time()
        record = SessionRecord(
            session=session, ctx=ctx, user_id=uid,
            created_at=now, last_used_at=now,
        )
        self._active_id = session.id
        self._records[session.id] = record
        _save_session_file(session)
        logger.info("Created session %s", session.id[:12])
        return session.id

    def switch_session(self, session_id: str) -> bool:
        if session_id == self._active_id:
            return True

        self.save_current()

        if session_id in self._records:
            self._active_id = session_id
            self._records[session_id].last_used_at = time.time()
            return True

        path = HISTORY_DIR / f"{session_id}.json"
        if not path.exists():
            logger.warning("Session not found: %s", session_id[:12])
            return False

        session = _load_session_file(session_id)
        ctx = ContextManager(list(session.messages), self._ctx_config)
        now = time.time()
        self._records[session_id] = SessionRecord(
            session=session, ctx=ctx, user_id=session.user_id,
            created_at=now, last_used_at=now,
        )
        self._active_id = session_id
        return True

    def destroy_session(self, session_id: str) -> bool:
        if session_id not in self._records or session_id == self._active_id:
            return False
        record = self._records[session_id]
        record.session.messages = list(record.ctx.messages)
        _save_session_file(record.session)
        _delete_session_file(session_id)
        del self._records[session_id]
        logger.info("Destroyed session %s", session_id[:12])
        return True

    # ── Persistence ──

    def save_current(self) -> None:
        if self._active_id is None:
            return
        record = self._records[self._active_id]
        record.session.messages = list(record.ctx.messages)
        _save_session_file(record.session)
        record.last_used_at = time.time()

    def list_sessions(self, user_id: str | None = None) -> list[dict]:
        uid = user_id or self._user_id
        disk_sessions = _list_session_files(user_id=uid)
        for s in disk_sessions:
            sid = s["id"]
            s["is_active"] = (sid == self._active_id)
            if sid in self._records:
                s["message_count"] = len(self._records[sid].ctx.messages)
        return disk_sessions

    # ── Resource management ──

    def destroy_idle_sessions(self, max_idle_seconds: int = 3600) -> int:
        now = time.time()
        destroyed = 0
        for sid, record in list(self._records.items()):
            if sid == self._active_id:
                continue
            if now - record.last_used_at > max_idle_seconds:
                record.session.messages = list(record.ctx.messages)
                _save_session_file(record.session)
                del self._records[sid]
                destroyed += 1
        if destroyed:
            logger.info("Destroyed %d idle session(s)", destroyed)
        return destroyed

    def get_active_count(self) -> int:
        return len(self._records)

    # ── Startup helper ──

    def load_initial_session(self, session_id: str | None = None) -> str:
        if session_id:
            if self.switch_session(session_id):
                return session_id
        sessions = _list_session_files(user_id=self._user_id)
        if sessions:
            self.switch_session(sessions[0]["id"])
            return self._active_id or ""
        return self.create_session(self._user_id)
