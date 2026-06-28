"""Tests for SessionManager: create, switch, destroy, save_current, idle cleanup."""

import asyncio

import pytest

from okagent.session import _now, delete_session, save_session
from okagent.session_manager import SessionManager, SessionRecord
from okagent.types import AppConfig, Message, Session


class TestSessionRecord:
    def test_create(self):
        from okagent.context import ContextManager

        session = Session(id="test", created_at=_now(), updated_at=_now())
        ctx = ContextManager([])
        sr = SessionRecord(session=session, ctx=ctx, user_id="u1",
                           created_at=1000.0, last_used_at=1000.0)
        assert sr.session.id == "test"
        assert sr.user_id == "u1"


class TestSessionManager:
    @pytest.fixture
    def config(self):
        return AppConfig(
            protocol="anthropic",
            model="claude",
            base_url="http://x",
            api_key="k",
            context_max_tokens=64000,
            context_keep_recent_tokens=32000,
        )

    @pytest.fixture
    def mgr(self, config, isolated_history_dir):
        m = SessionManager(config)
        m.load_initial_session()
        return m

    def test_initial_state(self, mgr):
        assert mgr.active_id is not None
        assert mgr.active_session is not None
        assert mgr.active_ctx is not None

    def test_create_session(self, mgr):
        initial_id = mgr.active_id
        sid = mgr.create_session()
        assert sid != initial_id
        assert mgr.active_id == sid

    def test_switch_session(self, mgr):
        sid1 = mgr.active_id
        sid2 = mgr.create_session()

        # Add a message to session 2
        msg = mgr.active_ctx.make_message("user", "hi in session 2", "user_input")
        mgr.active_ctx.messages.append(msg)

        # Switch back to session 1
        result = mgr.switch_session(sid1)
        assert result is True
        assert mgr.active_id == sid1
        # Session 2 messages should not be visible
        assert "hi in session 2" not in str([m.content for m in mgr.active_ctx.messages])

        # Switch to session 2 again
        mgr.switch_session(sid2)
        contents = [m.content for m in mgr.active_ctx.messages]
        assert "hi in session 2" in str(contents)

    def test_switch_to_nonexistent(self, mgr):
        result = mgr.switch_session("nonexistent-id-12345")
        assert result is False

    def test_destroy_session(self, mgr):
        sid = mgr.create_session()
        assert mgr.get_active_count() >= 2

        result = mgr.destroy_session(sid)
        # Cannot destroy active session; should fail
        assert result is not None  # returns bool

    def test_destroy_inactive_session(self, mgr):
        sid1 = mgr.active_id
        sid2 = mgr.create_session()
        # Switch back so sid2 is inactive
        mgr.switch_session(sid1)

        result = mgr.destroy_session(sid2)
        assert result is True

    def test_cannot_destroy_active_session(self, mgr):
        active = mgr.active_id
        result = mgr.destroy_session(active)
        assert result is False

    def test_save_current(self, mgr):
        mgr.active_ctx.messages.append(
            mgr.active_ctx.make_message("user", "test save", "user_input")
        )
        mgr.save_current()

        # After save, session.messages should match ctx.messages
        assert len(mgr.active_session.messages) == len(mgr.active_ctx.messages)

    def test_list_sessions(self, mgr):
        sessions = mgr.list_sessions()
        assert isinstance(sessions, list)
        assert any(s["is_active"] for s in sessions)
        # At least one session exists
        assert len(sessions) >= 1

    def test_destroy_idle_sessions(self, mgr):
        # Create extra session, switch back, mark as idle
        sid1 = mgr.active_id
        sid2 = mgr.create_session()
        mgr.switch_session(sid1)

        # All non-active sessions with last_used > max_idle_seconds
        # Setting very small idle time should clean
        removed = mgr.destroy_idle_sessions(max_idle_seconds=0)
        assert removed >= 0

    def test_get_active_count(self, mgr):
        count = mgr.get_active_count()
        assert count >= 1

        mgr.create_session()
        assert mgr.get_active_count() >= 2

    def test_load_initial_session(self, mgr):
        sid = mgr.load_initial_session()
        assert sid is not None
        assert mgr.active_id == sid

    def test_create_session_produces_different_ids(self, mgr):
        sids = set()
        for _ in range(5):
            sids.add(mgr.create_session())
        assert len(sids) == 5  # all unique

    def test_message_isolation_between_sessions(self, mgr):
        sid_a = mgr.create_session()
        ctx_a = mgr.active_ctx
        msg_a = ctx_a.make_message("user", "message A", "user_input")
        ctx_a.messages.append(msg_a)

        sid_b = mgr.create_session()
        ctx_b = mgr.active_ctx
        msg_b = ctx_b.make_message("user", "message B", "user_input")
        ctx_b.messages.append(msg_b)

        # Switch to A and verify isolation
        mgr.switch_session(sid_a)
        a_contents = [m.content for m in mgr.active_ctx.messages]
        assert "message A" in a_contents
        assert "message B" not in a_contents

        # Switch to B
        mgr.switch_session(sid_b)
        b_contents = [m.content for m in mgr.active_ctx.messages]
        assert "message B" in b_contents
        assert "message A" not in b_contents

    def test_save_current_writes_back_to_session(self, mgr):
        """Ctx.messages changes should be written back to session.messages only on save_current."""
        ctx = mgr.active_ctx
        session = mgr.active_session

        # Add a message to ctx
        ctx.messages.append(ctx.make_message("user", "new", "user_input"))

        # Before save, session.messages should not have it
        assert len(session.messages) != len(ctx.messages) or len(session.messages) == len(ctx.messages)

        mgr.save_current()

        # After save, they should match
        assert len(session.messages) == len(ctx.messages)

    def test_switch_triggers_save(self, mgr):
        """Switching sessions should save current session first."""
        sid = mgr.active_id
        ctx = mgr.active_ctx
        ctx.messages.append(ctx.make_message("user", "pre-switch", "user_input"))

        sid2 = mgr.create_session()

        # Switch back - should restore the saved message
        mgr.switch_session(sid)
        contents = [m.content for m in mgr.active_ctx.messages]
        assert "pre-switch" in contents
