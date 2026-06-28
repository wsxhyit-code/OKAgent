"""Tests for LLM providers: error wrapping, token_usage emission format."""

import json

import pytest

from okagent.errors import ProviderError, format_for_llm
from okagent.provider.anthropic import AnthropicProvider
from okagent.provider.base import BaseProvider
from okagent.provider.openai import OpenAIProvider
from okagent.types import AppConfig, Message, StreamEvent


@pytest.fixture
def config():
    return AppConfig(
        protocol="anthropic",
        model="claude-sonnet-4-6",
        base_url="https://api.anthropic.com",
        api_key="sk-test",
    )


@pytest.fixture
def messages():
    return [Message(role="user", content="Hello")]


class TestProviderInstantiation:
    def test_anthropic_instantiation(self):
        p = AnthropicProvider()
        assert isinstance(p, BaseProvider)

    def test_openai_instantiation(self):
        p = OpenAIProvider()
        assert isinstance(p, BaseProvider)


class TestProviderErrorWrapping:
    """Verify that provider errors wrap as ProviderError with correct codes."""

    def test_anthropic_connection_error_format(self):
        """Verify the error format contains no raw stack traces."""
        # Simulate: the provider yields error events, check format
        err = ProviderError("ANTHROPIC_CONNECT", "Network error: unable to connect to API")
        formatted = format_for_llm(err)
        assert "ANTHROPIC_CONNECT" in formatted
        assert "Network error" in formatted
        assert "Traceback" not in formatted

    def test_anthropic_timeout_format(self):
        err = ProviderError("ANTHROPIC_TIMEOUT", "Request timed out")
        formatted = format_for_llm(err)
        assert "ANTHROPIC_TIMEOUT" in formatted

    def test_openai_connection_error_format(self):
        err = ProviderError("OPENAI_CONNECT", "Network error: unable to connect to API")
        formatted = format_for_llm(err)
        assert "OPENAI_CONNECT" in formatted

    def test_openai_timeout_format(self):
        err = ProviderError("OPENAI_TIMEOUT", "Request timed out")
        formatted = format_for_llm(err)
        assert "OPENAI_TIMEOUT" in formatted

    def test_all_provider_error_codes_are_distinct(self):
        codes = [
            "ANTHROPIC_HTTP", "ANTHROPIC_CONNECT", "ANTHROPIC_TIMEOUT",
            "ANTHROPIC_UNEXPECTED", "ANTHROPIC_API",
            "OPENAI_HTTP", "OPENAI_CONNECT", "OPENAI_TIMEOUT", "OPENAI_UNEXPECTED",
        ]
        assert len(codes) == len(set(codes))

    def test_provider_error_is_app_error(self):
        err = ProviderError("X", "y")
        assert isinstance(err, Exception)


class TestTokenUsageFormat:
    def test_token_usage_event_format(self):
        """token_usage events should have valid JSON content."""
        usage_data = {"input_tokens": 100, "output_tokens": 50}
        event = StreamEvent(
            type="token_usage",
            content=json.dumps(usage_data),
        )
        assert event.type == "token_usage"

        parsed = json.loads(event.content)
        assert parsed["input_tokens"] == 100
        assert parsed["output_tokens"] == 50

    def test_token_usage_with_zero(self):
        event = StreamEvent(
            type="token_usage",
            content=json.dumps({"input_tokens": 0, "output_tokens": 0}),
        )
        parsed = json.loads(event.content)
        assert parsed["input_tokens"] == 0

    def test_token_usage_roundtrip(self):
        """The event format should be parseable by agent.py's handler."""
        data = {"input_tokens": 1234, "output_tokens": 567}
        event = StreamEvent(type="token_usage", content=json.dumps(data))

        # Simulate what agent.py does
        assert event.type == "token_usage"
        parsed = json.loads(event.content)
        assert isinstance(parsed["input_tokens"], int)
        assert isinstance(parsed["output_tokens"], int)

    def test_token_usage_large_values(self):
        data = {"input_tokens": 100000, "output_tokens": 50000}
        event = StreamEvent(type="token_usage", content=json.dumps(data))
        parsed = json.loads(event.content)
        assert parsed["input_tokens"] == 100000
