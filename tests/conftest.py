import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from okagent import session as session_module
from okagent.types import AppConfig, Message, Session
from okagent.context import ContextConfig, ContextManager
from okagent.tools.base import ToolResult


@pytest.fixture
def isolated_history_dir(monkeypatch):
    """Redirect session HISTORY_DIR to a temp dir for test isolation.

    Patches both okagent.session and okagent.session_manager since the latter
    imports HISTORY_DIR at module load time and keeps its own reference.
    """
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setattr(session_module, "HISTORY_DIR", tmp, raising=False)
    monkeypatch.setattr("okagent.session_manager.HISTORY_DIR", tmp, raising=False)
    yield tmp
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture
def app_config():
    return AppConfig(
        protocol="anthropic",
        model="claude-sonnet-4-6",
        base_url="https://api.anthropic.com",
        api_key="sk-test-key",
        thinking_enabled=True,
        thinking_budget=4000,
        context_max_tokens=64000,
        context_keep_recent_tokens=32000,
        context_max_failures=3,
    )


@pytest.fixture
def context_config():
    return ContextConfig(
        max_tokens=64000,
        keep_recent_tokens=32000,
        max_compress_failures=3,
    )


@pytest.fixture
def sample_messages():
    return [
        Message(role="system", content="You are a helpful assistant.", turn=0, msg_type="system_marker"),
        Message(role="user", content="Hello!", turn=1, msg_type="user_input"),
        Message(role="assistant", content="Hi! How can I help?", turn=1, msg_type="assistant_text"),
    ]


@pytest.fixture
def ctx_manager(sample_messages):
    msgs = list(sample_messages)
    return ContextManager(msgs)


@pytest.fixture
def session():
    return Session(
        id="test-session-001",
        created_at="2026-06-27T00:00:00Z",
        updated_at="2026-06-27T00:00:00Z",
        user_id="default",
        messages=[],
    )


@pytest.fixture
def tool_result_success():
    return ToolResult(success=True, content="Done", tool_name="test", duration_ms=10)


@pytest.fixture
def tool_result_failure():
    return ToolResult(success=False, content="", error="Something went wrong", tool_name="test", duration_ms=5)


@pytest.fixture
def temp_workdir():
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        yield Path(tmp)
        os.chdir(old)


@pytest.fixture
def mock_provider_stream():
    """Returns an AsyncMock that yields stream events."""
    from okagent.types import StreamEvent

    async def stream_chat(messages, config, tools=None):
        yield StreamEvent(type="text_delta", content="Hello")
        yield StreamEvent(type="text_delta", content=" world")
        yield StreamEvent(type="done", content="")

    return AsyncMock(side_effect=stream_chat)
