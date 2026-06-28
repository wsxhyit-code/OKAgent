import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import Enum

from okagent.chat import ChatManager
from okagent.tools import default_registry
from okagent.tools.base import ToolResult
from okagent.tools.registry import ToolRegistry
from okagent.types import Message, StreamEvent

logger = logging.getLogger(__name__)


class StopReason(Enum):
    TASK_COMPLETE = "task_complete"
    MAX_ITERATIONS = "max_iterations"
    USER_CANCELLED = "user_cancelled"
    UNKNOWN_TOOLS = "unknown_tools"
    STREAM_ERROR = "stream_error"


@dataclass
class AgentLoopConfig:
    max_iterations: int = 5
    max_consecutive_unknown: int = 2
    tool_timeout: int = 30
    plan_mode: bool = False


class StreamCollector:
    def __init__(self):
        self._full_text: list[str] = []

    def feed(self, event: StreamEvent) -> StreamEvent:
        if event.type == "text_delta":
            self._full_text.append(event.content)
        return event

    @property
    def full_text(self) -> str:
        return "".join(self._full_text)

    def reset(self) -> None:
        self._full_text.clear()


def _make_assistant(ctx, content: str, thinking: str | None) -> Message:
    if ctx:
        return ctx.make_message("assistant", content, "assistant_text", thinking=thinking)
    return Message(role="assistant", content=content, thinking=thinking if thinking else None)


class AgentLoop:
    def __init__(self, chat_manager: ChatManager, config: AgentLoopConfig | None = None):
        self._chat = chat_manager
        self.config = config or AgentLoopConfig()
        self._cancelled = False
        self._cancel_event = asyncio.Event()
        self._unknown_streak = 0
        self._collector = StreamCollector()

    @property
    def plan_mode(self) -> bool:
        return self.config.plan_mode

    @plan_mode.setter
    def plan_mode(self, value: bool) -> None:
        self.config.plan_mode = value

    def cancel(self) -> None:
        self._cancelled = True
        self._cancel_event.set()

    @property
    def registry(self) -> ToolRegistry:
        return self._chat.registry

    def _get_tools(self) -> list[dict]:
        all_tools = self._chat.registry.export_for_llm()
        if not self.config.plan_mode:
            return all_tools
        return [
            t for t in all_tools
            if self._chat.registry.get(
                self._tool_name_from_export(t)
            ).is_readonly
        ]

    @staticmethod
    def _tool_name_from_export(tool_def: dict) -> str:
        return tool_def["name"]

    def _check_unknown_tools(self, tool_calls: list[dict]) -> bool:
        all_unknown = True
        for tc in tool_calls:
            try:
                self._chat.registry.get(tc["name"])
                all_unknown = False
            except KeyError:
                pass
        if all_unknown:
            self._unknown_streak += 1
        else:
            self._unknown_streak = 0
        return self._unknown_streak >= self.config.max_consecutive_unknown

    async def _execute_one_tool(self, tc: dict) -> dict:
        try:
            params = json.loads(tc["input_json"]) if tc["input_json"] else {}
        except json.JSONDecodeError:
            params = {}
        result = await self._chat._execute_tool(tc["name"], params)
        return {
            "name": tc["name"],
            "id": tc["id"],
            "params": params,
            "success": result.success,
            "content": result.content,
            "error": result.error,
        }

    async def _execute_batch(self, tool_calls: list[dict]) -> AsyncIterator[StreamEvent]:
        readonly_calls = []
        side_effect_calls = []
        for tc in tool_calls:
            try:
                tool = self._chat.registry.get(tc["name"])
            except KeyError:
                side_effect_calls.append(tc)
                continue
            if tool.is_readonly:
                readonly_calls.append(tc)
            else:
                side_effect_calls.append(tc)

        results: list[dict] = []

        # Concurrent for readonly
        if readonly_calls:
            readonly_results = await asyncio.gather(
                *[self._execute_one_tool(tc) for tc in readonly_calls],
                return_exceptions=True,
            )
            for i, r in enumerate(readonly_results):
                if isinstance(r, Exception):
                    results.append({
                        "name": readonly_calls[i]["name"],
                        "id": readonly_calls[i]["id"],
                        "params": {},
                        "success": False,
                        "content": "",
                        "error": f"Tool execution failed: {r}",
                    })
                else:
                    results.append(r)

        # Sequential for side-effect tools
        for tc in side_effect_calls:
            r = await self._execute_one_tool(tc)
            results.append(r)

        for r in results:
            yield StreamEvent(
                type="tool_use_done",
                content=json.dumps(r, ensure_ascii=False),
            )

    async def run(self, task: str) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(
            type="loop_start",
            content=json.dumps({
                "task": task,
                "max_iterations": self.config.max_iterations,
            }),
        )

        ctx = self._chat.ctx
        if ctx:
            ctx.next_turn()
            user_msg = ctx.make_message("user", task, "user_input")
            ctx.messages.append(user_msg)

            if ctx.needs_compression:
                yield StreamEvent(type="progress", content="Compressing context...")
                result = await ctx.compress()
                yield StreamEvent(
                    type="context_compressed",
                    content=json.dumps({
                        "success": result.success,
                        "summary": result.summary,
                        "compressed_turns": result.compressed_turns,
                        "original_count": result.original_count,
                        "compressed_count": result.compressed_count,
                    }),
                )
        else:
            user_msg = Message(role="user", content=task)
            self._chat.session.messages.append(user_msg)

        tools = self._get_tools()
        iteration = 0
        self._unknown_streak = 0
        self._cancelled = False
        self._cancel_event = asyncio.Event()

        while iteration < self.config.max_iterations:
            if self._cancelled:
                yield StreamEvent(type="user_cancelled", content="Task cancelled by user.")
                return

            iteration += 1
            assistant_content = ""
            thinking_content = ""
            tool_calls: list[dict] = []
            _current_name: str | None = None
            _current_id: str | None = None
            self._collector.reset()

            yield StreamEvent(
                type="loop_iteration",
                content=json.dumps({
                    "iteration": iteration,
                    "summary": f"Iteration {iteration}/{self.config.max_iterations}",
                }),
            )

            try:
                messages = ctx.messages if ctx else self._chat.session.messages
                async for event in self._chat.provider.stream_chat(
                    messages, self._chat.config, tools=tools
                ):
                    if self._cancelled:
                        yield StreamEvent(type="user_cancelled", content="Task cancelled by user.")
                        return

                    if event.type == "tool_use_done":
                        if _current_name is not None:
                            tool_calls.append({
                                "name": _current_name,
                                "id": _current_id,
                                "input_json": event.content,
                            })
                            _current_name = None
                            _current_id = None
                        continue

                    if event.type == "error":
                        yield StreamEvent(
                            type="done",
                            content=StopReason.STREAM_ERROR.value,
                        )
                        return

                    if event.type == "done":
                        if not tool_calls:
                            assistant_msg = _make_assistant(
                                ctx, assistant_content, thinking_content)
                            target = ctx.messages if ctx else self._chat.session.messages
                            target.append(assistant_msg)
                            yield StreamEvent(
                                type="done",
                                content=StopReason.TASK_COMPLETE.value,
                            )
                            return

                        if self._check_unknown_tools(tool_calls):
                            assistant_msg = _make_assistant(
                                ctx, assistant_content, thinking_content)
                            target = ctx.messages if ctx else self._chat.session.messages
                            target.append(assistant_msg)
                            yield StreamEvent(
                                type="done",
                                content=StopReason.UNKNOWN_TOOLS.value,
                            )
                            return

                        assistant_msg = _make_assistant(
                            ctx, assistant_content, thinking_content)
                        target = ctx.messages if ctx else self._chat.session.messages
                        target.append(assistant_msg)

                        async for ev in self._execute_batch(tool_calls):
                            data = json.loads(ev.content)
                            tr = ToolResult(
                                success=data["success"],
                                content=data["content"],
                                error=data["error"],
                                tool_name=data.get("name", ""),
                            )
                            tool_result_content = self._chat._format_tool_result(
                                data["id"], data.get("name", ""), tr,
                            )
                            tool_msg = (
                                ctx.make_message(
                                    "user", tool_result_content, "tool_result")
                                if ctx
                                else Message(role="user", content=tool_result_content)
                            )
                            target = ctx.messages if ctx else self._chat.session.messages
                            target.append(tool_msg)
                            yield ev

                        break  # Exit inner loop, continue outer loop

                    if event.type == "token_usage":
                        logger.debug("Token usage: %s", event.content)
                        yield event
                        continue

                    self._collector.feed(event)
                    yield event

                    if event.type == "text_delta":
                        assistant_content += event.content
                    elif event.type == "thinking_delta":
                        thinking_content += event.content
                    elif event.type == "tool_use_start":
                        start_data = json.loads(event.content)
                        _current_name = start_data["tool_name"]
                        _current_id = start_data["tool_id"]

            except Exception as exc:
                logger.error("AgentLoop iteration %d failed: %s", iteration, exc)
                yield StreamEvent(
                    type="error",
                    content=f"Iteration {iteration} failed: {exc}",
                )

        yield StreamEvent(
            type="done",
            content=StopReason.MAX_ITERATIONS.value,
        )
