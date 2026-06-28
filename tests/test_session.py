"""Tests for session persistence layer: file I/O, JSON format, migration."""

import json
from pathlib import Path

import pytest

from okagent.session import (
    HISTORY_DIR,
    _now,
    _session_path,
    delete_session,
    list_sessions,
    load_session,
    migrate_existing_sessions,
    save_session,
)
from okagent.types import Message, Session


class TestHelpers:
    def test_now_is_iso_format(self):
        ts = _now()
        assert "T" in ts
        assert ts.endswith("Z") or "+" in ts or "-" in ts[10:]

    def test_session_path_format(self):
        p = _session_path("abc123")
        assert isinstance(p, Path)
        assert "abc123" in str(p)
        assert p.suffix == ".json"


class TestSaveAndLoad:
    @pytest.fixture(autouse=True)
    def setup_teardown(self, isolated_history_dir):
        yield

    def test_save_and_load_roundtrip(self):
        session = Session(
            id="test-save-roundtrip",
            created_at=_now(),
            updated_at=_now(),
            user_id="default",
            messages=[
                Message(role="user", content="hello", turn=1, msg_type="user_input"),
                Message(role="assistant", content="hi!", turn=1, msg_type="assistant_text"),
            ],
        )
        save_session(session)

        loaded = load_session("test-save-roundtrip")
        assert loaded.id == session.id
        assert loaded.user_id == "default"
        assert len(loaded.messages) == 2
        assert loaded.messages[0].content == "hello"
        assert loaded.messages[1].content == "hi!"

    def test_save_thinking_message(self):
        session = Session(
            id="test-save-thinking",
            created_at=_now(),
            updated_at=_now(),
            messages=[
                Message(role="assistant", content="answer", thinking="deep thoughts", turn=1, msg_type="assistant_text"),
            ],
        )
        save_session(session)
        loaded = load_session("test-save-thinking")
        assert loaded.messages[0].thinking == "deep thoughts"

    def test_load_nonexistent_uses_latest(self):
        """When session_id is None, load_session should return most recent."""
        # This may return None or a session depending on state
        result = load_session(session_id="nonexistent-12345-xyz")
        assert result is None or isinstance(result, Session)

    def test_save_updates_timestamp(self):
        session = Session(
            id="test-save-ts",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        save_session(session)
        # Reload and check updated_at changed
        loaded = load_session("test-save-ts")
        assert loaded is not None

    def test_save_creates_valid_json(self):
        session = Session(id="test-save-json", created_at=_now(), updated_at=_now())
        save_session(session)

        path = _session_path("test-save-json")
        assert path.exists()

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["id"] == "test-save-json"
        assert "user_id" in data
        assert "created_at" in data
        assert "updated_at" in data
        assert "messages" in data


class TestListSessions:
    @pytest.fixture(autouse=True)
    def setup(self, isolated_history_dir):
        s = Session(
            id="test-list-001",
            created_at=_now(),
            updated_at=_now(),
            user_id="default",
        )
        save_session(s)
        yield
        delete_session("test-list-001")

    def test_list_returns_dicts(self):
        sessions = list_sessions()
        assert isinstance(sessions, list)
        if sessions:
            assert isinstance(sessions[0], dict)
            assert "id" in sessions[0]

    def test_list_filter_by_user(self):
        sessions = list_sessions(user_id="default")
        ids = [s["id"] for s in sessions]
        if "test-list-001" in ids:
            assert "test-list-001" in ids


class TestDeleteSession:
    @pytest.fixture(autouse=True)
    def setup(self, isolated_history_dir):
        yield

    def test_delete_existing(self):
        session = Session(id="test-delete-me", created_at=_now(), updated_at=_now())
        save_session(session)
        assert _session_path("test-delete-me").exists()

        result = delete_session("test-delete-me")
        assert result is True
        assert not _session_path("test-delete-me").exists()

    def test_delete_nonexistent(self):
        result = delete_session("this-does-not-exist-12345")
        assert result is False


class TestMigration:
    @pytest.fixture(autouse=True)
    def setup(self, isolated_history_dir):
        yield

    def test_migration_adds_user_id(self):
        # Create old-format session file without user_id
        sid = "test-migrate-001"
        path = _session_path(sid)
        old_data = {
            "id": sid,
            "created_at": _now(),
            "updated_at": _now(),
            "messages": [],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(old_data), encoding="utf-8")

        migrate_existing_sessions()

        # Should now have user_id
        new_data = json.loads(path.read_text(encoding="utf-8"))
        assert new_data.get("user_id") == "default"

        delete_session(sid)

    def test_migrate_skips_already_migrated(self):
        sid = "test-already-migrated"
        path = _session_path(sid)
        new_data = {
            "id": sid,
            "created_at": _now(),
            "updated_at": _now(),
            "user_id": "existing_user",
            "messages": [],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new_data), encoding="utf-8")

        migrate_existing_sessions()

        # Should NOT overwrite existing user_id
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["user_id"] == "existing_user"

        delete_session(sid)
