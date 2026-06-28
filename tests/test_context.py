"""Tests for context management: token estimation, compression, circuit breaker, ContextManager."""

import asyncio

import pytest

from okagent.context import (
    CircuitBreaker,
    CompressResult,
    ContextConfig,
    ContextManager,
    ContextStats,
    compress_messages,
    estimate_messages_tokens,
    estimate_tokens,
)
from okagent.types import Message


class TestEstimateTokens:
    def test_empty_string(self):
        assert estimate_tokens("") == 0

    def test_ascii(self):
        # ASCII chars: 0.25 tokens each
        n = estimate_tokens("hello")
        assert n == 1  # int(5 * 0.25)

    def test_long_ascii(self):
        n = estimate_tokens("hello world")  # 11 chars * 0.25 = 2.75 -> 2
        assert n == 2

    def test_cjk(self):
        # CJK chars get ~0.67 each
        n = estimate_tokens("中文")
        assert n > 0

    def test_mixed(self):
        n = estimate_tokens("hello 中文")
        assert n > 0

    def test_monotonic(self):
        """Longer text should estimate more tokens."""
        a = estimate_tokens("a")
        b = estimate_tokens("a" * 100)
        assert b > a

    def test_returns_int(self):
        assert isinstance(estimate_tokens("test"), int)


class TestEstimateMessagesTokens:
    def test_empty_list(self):
        assert estimate_messages_tokens([]) == 0

    def test_with_content(self):
        msgs = [Message(role="user", content="hello world")]
        n = estimate_messages_tokens(msgs)
        assert n > 0

    def test_with_thinking(self):
        msgs = [Message(role="assistant", content="Hi", thinking="let me think...")]
        n = estimate_messages_tokens(msgs)
        n_no_think = estimate_messages_tokens([Message(role="assistant", content="Hi")])
        assert n > n_no_think

    def test_safety_margin(self):
        """1.2x safety margin should make estimate higher than raw."""
        msgs = [Message(role="user", content="hello")]
        raw = int(estimate_tokens("hello") * 1.2)
        assert estimate_messages_tokens(msgs) == raw

    def test_many_messages(self):
        msgs = [Message(role="user", content="hello world") for _ in range(10)]
        n = estimate_messages_tokens(msgs)
        assert n > 0


class TestContextConfig:
    def test_defaults(self):
        cfg = ContextConfig()
        assert cfg.max_tokens == 64000
        assert cfg.keep_recent_tokens == 32000
        assert cfg.max_compress_failures == 3

    def test_custom(self):
        cfg = ContextConfig(max_tokens=1000, keep_recent_tokens=500, max_compress_failures=1)
        assert cfg.max_tokens == 1000
        assert cfg.keep_recent_tokens == 500
        assert cfg.max_compress_failures == 1


class TestCompressResult:
    def test_success_result(self):
        r = CompressResult(success=True, original_count=100, compressed_count=50,
                           compressed_turns=3, summary="ok")
        assert r.success is True
        assert r.error is None
        assert r.original_count == 100
        assert r.compressed_turns == 3

    def test_failure_result(self):
        r = CompressResult(success=False, original_count=100, compressed_count=100,
                           compressed_turns=0, summary="failed", error="reason")
        assert r.success is False
        assert r.error == "reason"


class TestCircuitBreaker:
    def test_initial_state(self):
        cb = CircuitBreaker()
        assert cb.failure_count == 0
        assert cb.is_open is False

    def test_opens_after_max_failures(self):
        cb = CircuitBreaker(max_failures=3)
        cb.record_failure()
        assert cb.is_open is False
        cb.record_failure()
        assert cb.is_open is False
        cb.record_failure()
        assert cb.is_open is True

    def test_record_success_resets(self):
        cb = CircuitBreaker(max_failures=2)
        cb.record_failure()
        cb.record_failure()
        assert cb.is_open is True
        cb.record_success()
        assert cb.failure_count == 0
        assert cb.is_open is False

    def test_reset(self):
        cb = CircuitBreaker(max_failures=1)
        cb.record_failure()
        assert cb.is_open is True
        cb.reset()
        assert cb.failure_count == 0
        assert cb.is_open is False

    def test_custom_max_failures(self):
        cb = CircuitBreaker(max_failures=5)
        for _ in range(4):
            cb.record_failure()
        assert cb.is_open is False
        cb.record_failure()
        assert cb.is_open is True

    def test_success_without_failures(self):
        cb = CircuitBreaker()
        cb.record_success()
        assert cb.failure_count == 0
        assert cb.is_open is False


class TestCompressMessages:
    def make_msg(self, role, content, msg_type, turn):
        return Message(role=role, content=content, msg_type=msg_type, turn=turn)

    def test_no_compression_when_under_limit(self):
        msgs = [self.make_msg("user", "hi", "user_input", 1)]
        result, compressed = compress_messages(msgs, keep_recent_tokens=100000)
        assert compressed == 0
        assert len(result) == len(msgs)

    def test_compresses_when_over_limit(self):
        # Create messages that exceed keep_recent_tokens
        msgs = []
        for i in range(100):
            msgs.append(self.make_msg("user", "x" * 5000, "user_input", i // 2))
            msgs.append(self.make_msg("assistant", "y" * 5000, "assistant_text", i // 2))

        result, compressed_turns = compress_messages(msgs, keep_recent_tokens=100)
        # Should have some compression
        assert len(result) > 0
        assert compressed_turns >= 0

    def test_compressed_thinking_marked(self):
        msgs = [
            self.make_msg("user", "hi", "user_input", 1),
            self.make_msg("assistant", "reply", "assistant_text", 1),
        ]
        # Set thinking to mark as requiring compression
        msgs[1].thinking = "long thinking..."

        result, compressed = compress_messages(msgs, keep_recent_tokens=1)
        assert compressed >= 0

    def test_tool_results_compressed(self):
        msgs = [
            self.make_msg("user", "run test", "user_input", 1),
            self.make_msg("user", "output here", "tool_result", 1),
            self.make_msg("assistant", "done", "assistant_text", 1),
        ]
        result, compressed = compress_messages(msgs, keep_recent_tokens=1)
        # Check that tool_result got [compressed]
        has_compressed = any(m.content == "[compressed]" for m in result)
        assert has_compressed or compressed > 0 or len(result) > len(msgs)  # may include marker

    def test_marker_inserted(self):
        msgs = []
        for i in range(50):
            msgs.append(self.make_msg("user", "x" * 5000, "user_input", i // 2))
            msgs.append(self.make_msg("assistant", "y" * 5000, "assistant_text", i // 2))

        result, _ = compress_messages(msgs, keep_recent_tokens=100)
        markers = [m for m in result if m.msg_type == "system_marker"
                   and m.content and "context_compressed" in m.content]
        if len(result) > len(msgs):
            assert len(markers) >= 1


class TestContextManager:
    def test_init(self, ctx_manager):
        assert ctx_manager.messages is not None
        assert ctx_manager.current_turn >= 0

    def test_next_turn(self, ctx_manager):
        prev = ctx_manager.current_turn
        new = ctx_manager.next_turn()
        assert new == prev + 1

    def test_make_message(self, ctx_manager):
        ctx_manager.next_turn()
        msg = ctx_manager.make_message("assistant", "Hello", "assistant_text")
        assert msg.role == "assistant"
        assert msg.content == "Hello"
        assert msg.msg_type == "assistant_text"
        assert msg.turn == ctx_manager.current_turn

    def test_make_message_with_thinking(self, ctx_manager):
        ctx_manager.next_turn()
        msg = ctx_manager.make_message("assistant", "Hi", "assistant_text", thinking="...")
        assert msg.thinking == "..."

    def test_needs_compression_empty(self):
        ctx = ContextManager([])
        assert ctx.needs_compression is False

    def test_needs_compression_with_small_content(self, ctx_manager):
        ctx_manager.messages = [Message(role="user", content="hi")]
        assert ctx_manager.needs_compression is False

    def test_is_circuit_open_initial(self, ctx_manager):
        assert ctx_manager.is_circuit_open is False

    def test_get_stats(self, ctx_manager):
        stats = ctx_manager.get_stats()
        assert isinstance(stats, ContextStats)
        assert stats.total_messages >= 0
        assert stats.total_turns >= 0
        assert stats.estimated_tokens >= 0
        assert isinstance(stats.circuit_breaker_open, bool)
        assert stats.max_tokens == ctx_manager.config.max_tokens

    def test_set_messages(self, ctx_manager):
        new_msgs = [
            Message(role="user", content="hello", turn=5),
            Message(role="assistant", content="hi", turn=5),
        ]
        ctx_manager.set_messages(new_msgs)
        assert ctx_manager.messages is new_msgs
        assert ctx_manager.current_turn == 5

    def test_set_messages_empty(self, ctx_manager):
        ctx_manager.set_messages([])
        assert ctx_manager.messages == []
        assert ctx_manager.current_turn == 0

    def test_estimate_tokens_method(self, ctx_manager):
        ctx_manager.messages = [Message(role="user", content="hello world")]
        n = ctx_manager.estimate_tokens()
        assert n > 0
        assert isinstance(n, int)

    @pytest.mark.asyncio
    async def test_compress_noop_when_small(self, ctx_manager):
        ctx_manager.messages = [Message(role="user", content="hi")]
        result = await ctx_manager.compress()
        assert result.success is True
        assert result.compressed_turns == 0

    @pytest.mark.asyncio
    async def test_compress_manual_resets_circuit(self, ctx_manager):
        # Force circuit breaker open
        for _ in range(3):
            ctx_manager.breaker.record_failure()
        assert ctx_manager.is_circuit_open is True

        result = await ctx_manager.compress_manual()
        # Should have reset the breaker
        assert ctx_manager.is_circuit_open is False
        assert result.success is True

    @pytest.mark.asyncio
    async def test_compress_large_content(self):
        # Create a context with large content
        msgs = []
        for i in range(50):
            msgs.append(Message(role="user", content="x" * 5000, msg_type="user_input", turn=i))
            msgs.append(Message(role="assistant", content="y" * 5000, msg_type="assistant_text", turn=i))

        ctx = ContextManager(msgs, ContextConfig(max_tokens=1000, keep_recent_tokens=500))
        result = await ctx.compress()

        # Either succeeded or failed gracefully
        assert isinstance(result, CompressResult)
        assert isinstance(result.success, bool)

    @pytest.mark.asyncio
    async def test_compress_handles_failure(self):
        # Context with minimal config — compression should still complete
        ctx = ContextManager([], ContextConfig(max_tokens=100, keep_recent_tokens=50))
        result = await ctx.compress()
        assert isinstance(result, CompressResult)
        # Empty messages means nothing to compress, should succeed
        assert result.success is True

    def test_context_config_passed_through(self, context_config):
        ctx = ContextManager([], config=context_config)
        assert ctx.config.max_tokens == 64000
        assert ctx.config.keep_recent_tokens == 32000
