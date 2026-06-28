"""Tests for core data types: Message, StreamEvent, AppConfig, Session."""

import pytest

from okagent.types import AppConfig, Message, Session, StreamEvent


class TestMessage:
    def test_create_minimal(self):
        m = Message(role="user", content="Hello")
        assert m.role == "user"
        assert m.content == "Hello"
        assert m.thinking is None
        assert m.msg_type is None
        assert m.turn is None

    def test_create_full(self):
        m = Message(role="assistant", content="Hi", thinking="...", msg_type="assistant_text", turn=3)
        assert m.role == "assistant"
        assert m.content == "Hi"
        assert m.thinking == "..."
        assert m.msg_type == "assistant_text"
        assert m.turn == 3

    def test_equality(self):
        a = Message(role="user", content="X")
        b = Message(role="user", content="X")
        assert a == b

    def test_inequality(self):
        a = Message(role="user", content="X")
        b = Message(role="user", content="Y")
        assert a != b


class TestStreamEvent:
    def test_create_text_delta(self):
        e = StreamEvent(type="text_delta", content="Hi")
        assert e.type == "text_delta"
        assert e.content == "Hi"
        assert e.metadata is None

    def test_create_with_metadata(self):
        e = StreamEvent(type="token_usage", content='{"tokens": 100}', metadata={"raw": {}})
        assert e.type == "token_usage"
        assert e.metadata == {"raw": {}}

    def test_all_event_types(self):
        valid_types = [
            "text_delta", "thinking_delta", "done", "error",
            "tool_use_start", "tool_input_delta", "tool_use_done",
            "loop_start", "loop_iteration", "token_usage",
            "progress", "user_cancelled", "context_compressed",
        ]
        for t in valid_types:
            e = StreamEvent(type=t, content="test")
            assert e.type == t


class TestAppConfig:
    def test_defaults(self):
        cfg = AppConfig(protocol="anthropic", model="claude", base_url="http://x", api_key="k")
        assert cfg.thinking_enabled is False
        assert cfg.thinking_budget == 4000
        assert cfg.context_max_tokens == 64000
        assert cfg.context_keep_recent_tokens == 32000
        assert cfg.context_max_failures == 3

    def test_full(self):
        cfg = AppConfig(
            protocol="openai", model="gpt-4", base_url="http://y", api_key="sk",
            thinking_enabled=True, thinking_budget=8000,
            context_max_tokens=32000, context_keep_recent_tokens=16000,
            context_max_failures=5,
        )
        assert cfg.protocol == "openai"
        assert cfg.model == "gpt-4"
        assert cfg.thinking_budget == 8000
        assert cfg.context_max_tokens == 32000
        assert cfg.context_max_failures == 5


class TestSession:
    def test_create_minimal(self):
        s = Session(id="abc", created_at="t1", updated_at="t1")
        assert s.id == "abc"
        assert s.user_id == "default"
        assert s.messages == []

    def test_create_with_user(self):
        s = Session(id="abc", created_at="t1", updated_at="t1", user_id="alice")
        assert s.user_id == "alice"

    def test_messages_list_is_independent(self):
        s = Session(id="abc", created_at="t1", updated_at="t1")
        s.messages.append(Message(role="user", content="hi"))
        assert len(s.messages) == 1

    def test_field_types(self):
        """Session is a dataclass with string fields."""
        s = Session(id="x", created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z")
        assert isinstance(s.id, str)
        assert isinstance(s.created_at, str)
        assert isinstance(s.updated_at, str)
        assert isinstance(s.messages, list)
