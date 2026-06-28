import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from okagent.errors import ContextError
from okagent.types import Message

logger = logging.getLogger(__name__)


@dataclass
class ContextConfig:
    max_tokens: int = 64000
    keep_recent_tokens: int = 32000
    max_compress_failures: int = 3


@dataclass
class CompressResult:
    success: bool
    original_count: int
    compressed_count: int
    compressed_turns: int
    summary: str
    error: str | None = None


@dataclass
class ContextStats:
    total_messages: int
    total_turns: int
    estimated_tokens: int
    circuit_breaker_open: bool
    max_tokens: int


class CircuitBreaker:
    def __init__(self, max_failures: int = 3):
        self.max_failures = max_failures
        self.failure_count = 0
        self.is_open = False

    def record_failure(self) -> None:
        self.failure_count += 1
        if self.failure_count >= self.max_failures:
            self.is_open = True
            logger.warning("Circuit breaker opened after %d failures", self.failure_count)

    def record_success(self) -> None:
        if self.failure_count > 0 or self.is_open:
            logger.info("Circuit breaker reset after success")
        self.failure_count = 0
        self.is_open = False

    def reset(self) -> None:
        self.failure_count = 0
        self.is_open = False


# ── Token estimation ──

def estimate_tokens(text: str) -> int:
    total = 0.0
    for ch in text:
        cp = ord(ch)
        if cp < 128:
            total += 0.25
        elif (
            (0x4E00 <= cp <= 0x9FFF)
            or (0x3400 <= cp <= 0x4DBF)
        ):
            total += 1.0 / 1.5
        else:
            total += 1.0 / 3.0
    return int(total)


def estimate_messages_tokens(messages: list[Message]) -> int:
    total = 0.0
    for m in messages:
        total += estimate_tokens(m.content)
        if m.thinking:
            total += estimate_tokens(m.thinking)
    return int(total * 1.2)


# ── Compression algorithm ──

def _find_token_boundary(messages: list[Message], keep_recent_tokens: int) -> int:
    if not messages:
        return 0
    accumulated = 0.0
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        accumulated += estimate_tokens(m.content)
        if m.thinking:
            accumulated += estimate_tokens(m.thinking)
        if accumulated * 1.2 >= keep_recent_tokens:
            return i
    return 0


_COMPRESS_REPLACE_CONTENT: set[str | None] = {"thinking", "tool_result"}


def compress_messages(
    messages: list[Message],
    keep_recent_tokens: int,
) -> tuple[list[Message], int]:
    boundary = _find_token_boundary(messages, keep_recent_tokens)
    if boundary == 0:
        return list(messages), 0

    copy: list[Message] = []
    compressed_turns: set[int] = set()

    for i, m in enumerate(messages):
        if i < boundary:
            if m.msg_type in _COMPRESS_REPLACE_CONTENT:
                compressed_turns.add(m.turn)
                copy.append(Message(
                    role=m.role,
                    content="[compressed]",
                    msg_type=m.msg_type,
                    turn=m.turn,
                ))
            elif m.msg_type == "assistant_text" and m.thinking:
                compressed_turns.add(m.turn)
                copy.append(Message(
                    role=m.role,
                    content=m.content,
                    thinking="[compressed]",
                    msg_type=m.msg_type,
                    turn=m.turn,
                ))
            else:
                # user_input, tool_call, system_marker, unannotated: keep as-is
                copy.append(m)
        else:
            copy.append(m)

    # Insert boundary marker
    boundary_turn = messages[boundary].turn
    marker_content = json.dumps({
        "marker": "context_compressed",
        "compressed_at": datetime.now(timezone.utc).isoformat(),
        "compressed_turns": len(compressed_turns),
        "original_message_count": len(messages),
    }, ensure_ascii=False)
    marker = Message(
        role="system",
        content=marker_content,
        msg_type="system_marker",
        turn=boundary_turn,
    )
    copy.insert(boundary, marker)

    return copy, len(compressed_turns)


# ── Context manager ──

class ContextManager:
    def __init__(
        self,
        messages: list[Message],
        config: ContextConfig | None = None,
    ):
        self.messages = messages
        self.config = config or ContextConfig()
        existing_turns = [m.turn for m in messages if m.turn is not None]
        self.current_turn = max(existing_turns) if existing_turns else 0
        self.breaker = CircuitBreaker(self.config.max_compress_failures)
        self._lock = asyncio.Lock()

    # ── Turn tracking ──

    def next_turn(self) -> int:
        self.current_turn += 1
        return self.current_turn

    def _count_turns(self) -> int:
        turns = {m.turn for m in self.messages if m.turn is not None}
        return len(turns)

    # ── Message factory ──

    def make_message(
        self,
        role: str,
        content: str,
        msg_type: str | None = None,
        thinking: str | None = None,
    ) -> Message:
        return Message(
            role=role,
            content=content,
            thinking=thinking,
            msg_type=msg_type,
            turn=self.current_turn,
        )

    # ── Compression ──

    @property
    def needs_compression(self) -> bool:
        return (
            estimate_messages_tokens(self.messages) > self.config.max_tokens
            and not self.breaker.is_open
        )

    @property
    def is_circuit_open(self) -> bool:
        return self.breaker.is_open

    async def compress(self) -> CompressResult:
        async with self._lock:
            original_count = len(self.messages)
            try:
                new_messages, compressed_turns = compress_messages(
                    self.messages,
                    self.config.keep_recent_tokens,
                )
                self.messages[:] = new_messages
                self.breaker.record_success()
                compressed_count = len(new_messages)
                summary = (
                    f"Compressed {compressed_turns} turns "
                    f"({original_count} -> {compressed_count} messages)"
                )
                logger.info(summary)
                return CompressResult(
                    success=True,
                    original_count=original_count,
                    compressed_count=compressed_count,
                    compressed_turns=compressed_turns,
                    summary=summary,
                )
            except Exception as exc:
                self.breaker.record_failure()
                ctx_err = ContextError("COMPRESS_FAILED", f"Compression failed: {exc}", cause=exc)
                error_msg = str(ctx_err)
                logger.error(error_msg)
                return CompressResult(
                    success=False,
                    original_count=original_count,
                    compressed_count=original_count,
                    compressed_turns=0,
                    summary="Compression failed",
                    error=error_msg,
                )

    async def compress_manual(self) -> CompressResult:
        self.breaker.reset()
        return await self.compress()

    # ── Stats ──

    def get_stats(self) -> ContextStats:
        return ContextStats(
            total_messages=len(self.messages),
            total_turns=self._count_turns(),
            estimated_tokens=estimate_messages_tokens(self.messages),
            circuit_breaker_open=self.breaker.is_open,
            max_tokens=self.config.max_tokens,
        )

    def set_messages(self, messages: list[Message]) -> None:
        """Replace messages list and reset turn counter (used during session restore)."""
        self.messages = messages
        existing_turns = [m.turn for m in messages if m.turn is not None]
        self.current_turn = max(existing_turns) if existing_turns else 0

    def estimate_tokens(self) -> int:
        return estimate_messages_tokens(self.messages)
