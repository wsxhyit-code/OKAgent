import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone

from okagent.errors import ToolError, to_tool_result
from okagent.provider import get_provider
from okagent.provider.base import BaseProvider
from okagent.tools import default_registry
from okagent.tools.registry import ToolRegistry
from okagent.trace import TraceRecord, set_trace_id
from okagent.types import Message, Session, StreamEvent

logger = logging.getLogger(__name__)

TOOL_EXECUTION_TIMEOUT = 30  # seconds
MAX_TOOL_ROUNDS = 5


class ChatManager:
    def __init__(self, config, session_manager, trace_store=None):
        self.config = config
        self.session_manager = session_manager
        self.trace_store = trace_store
        self.provider: BaseProvider = get_provider(config.protocol)
        self.registry: ToolRegistry = default_registry

    @property
    def session(self):
        return self.session_manager.active_session

    @property
    def ctx(self):
        return self.session_manager.active_ctx

    async def handle_input(self, text: str) -> AsyncIterator[StreamEvent]:
        if self.ctx:
            user_msg = self.ctx.make_message("user", text, "user_input")
        else:
            user_msg = Message(role="user", content=text)
        self.ctx.messages.append(user_msg)

        tools = self.registry.export_for_llm()
        tool_round = 0

        while tool_round < MAX_TOOL_ROUNDS:
            tool_round += 1
            assistant_content = ""
            thinking_content = ""
            tool_calls: list[dict] = []
            _current_name: str | None = None
            _current_id: str | None = None

            async for event in self.provider.stream_chat(
                self.ctx.messages, self.config, tools=tools
            ):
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

                yield event

                if event.type == "text_delta":
                    assistant_content += event.content
                elif event.type == "thinking_delta":
                    thinking_content += event.content
                elif event.type == "tool_use_start":
                    start_data = json.loads(event.content)
                    _current_name = start_data["tool_name"]
                    _current_id = start_data["tool_id"]
                elif event.type == "done":
                    if tool_calls:
                        assistant_msg = (
                            self.ctx.make_message("assistant", assistant_content, "assistant_text",
                                                  thinking=thinking_content if thinking_content else None)
                            if self.ctx
                            else Message(role="assistant", content=assistant_content,
                                         thinking=thinking_content if thinking_content else None)
                        )
                        self.ctx.messages.append(assistant_msg)

                        for tc in tool_calls:
                            try:
                                tool_params = json.loads(tc["input_json"]) if tc["input_json"] else {}
                            except json.JSONDecodeError:
                                tool_params = {}

                            result = await self._execute_tool(tc["name"], tool_params)
                            tool_result_content = self._format_tool_result(tc["id"], tc["name"], result)
                            tool_msg = (
                                self.ctx.make_message("user", tool_result_content, "tool_result")
                                if self.ctx
                                else Message(role="user", content=tool_result_content)
                            )
                            self.ctx.messages.append(tool_msg)

                            yield StreamEvent(
                                type="tool_use_done",
                                content=json.dumps({
                                    "tool_name": tc["name"],
                                    "params": tool_params,
                                    "success": result.success,
                                    "content": result.content,
                                    "error": result.error,
                                }),
                            )

                        self.session_manager.save_current()
                        break  # Continue outer loop — let model process tool results
                    else:
                        assistant_msg = (
                            self.ctx.make_message("assistant", assistant_content, "assistant_text",
                                                  thinking=thinking_content if thinking_content else None)
                            if self.ctx
                            else Message(role="assistant", content=assistant_content,
                                         thinking=thinking_content if thinking_content else None)
                        )
                        self.ctx.messages.append(assistant_msg)
                        self.session_manager.save_current()
                        return
                elif event.type == "error":
                    pass

    async def _execute_tool(self, name, params):
        trace_id = uuid.uuid4().hex[:12]
        set_trace_id(trace_id)

        try:
            tool = self.registry.get(name)
        except KeyError:
            logger.warning("Tool not found: %s", name)
            tr = ToolResult(
                success=False, content="",
                error=f"Tool not found: {name!r}",
                tool_name=name,
            )
            self._record_trace(trace_id, name, params, 0, tr)
            return tr

        logger.info("Tool call start: %s params=%s", name, json.dumps(params, ensure_ascii=False, default=str))

        ctx_msg_count = len(self.ctx.messages) if self.ctx else 0
        t0 = time.perf_counter()

        try:
            result = await asyncio.wait_for(
                tool.execute(**params),
                timeout=TOOL_EXECUTION_TIMEOUT,
            )
        except asyncio.TimeoutError:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            error = ToolError(
                "TOOL_TIMEOUT",
                f"Tool '{name}' timed out after {TOOL_EXECUTION_TIMEOUT}s",
                {"tool_name": name, "timeout_s": TOOL_EXECUTION_TIMEOUT},
            )
            logger.error("Tool timeout: %s after %dms", name, duration_ms)
            tr = to_tool_result(error, name, duration_ms)
            self._record_trace(trace_id, name, params, duration_ms, tr, error)
            return tr
        except Exception as exc:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            error = ToolError(
                "TOOL_RUNTIME",
                f"Tool '{name}' failed: {exc}",
                {"tool_name": name, "error_type": type(exc).__name__},
                cause=exc,
            )
            logger.error("Tool runtime error: %s — %s", name, exc)
            tr = to_tool_result(error, name, duration_ms)
            self._record_trace(trace_id, name, params, duration_ms, tr, error)
            return tr

        duration_ms = int((time.perf_counter() - t0) * 1000)
        if result.success:
            summary = result.content[:200] if result.content else ""
            logger.info("Tool call done: %s duration_ms=%d result_ok", name, duration_ms)
        else:
            logger.error("Tool call failed: %s duration_ms=%d error=%s", name, duration_ms, result.error)
        self._record_trace(trace_id, name, params, duration_ms, result, context_msg_count=ctx_msg_count)
        return result

    def _record_trace(self, trace_id, name, params, duration_ms, result, error=None, context_msg_count=0):
        if self.trace_store is None:
            return
        try:
            record = TraceRecord(
                trace_id=trace_id,
                session_id=self.session_manager.active_id or "",
                user_id=self.session_manager.active_session.user_id if self.session_manager.active_id else "default",
                timestamp=datetime.now(timezone.utc).isoformat(),
                tool_name=name,
                params=params,
                context_msg_count=context_msg_count,
                duration_ms=duration_ms,
                success=result.success,
                result_summary=(result.content or result.error or "")[:200],
                error_code=error.code if error else (None if result.success else "UNKNOWN"),
                error_message=error.message if error else result.error,
            )
            self.trace_store.record(record)
        except Exception:
            pass  # tracing must never break the main flow

    @staticmethod
    def _format_tool_result(tool_use_id, tool_name, result):
        """Format as Anthropic-compatible tool_result content block."""
        return json.dumps({
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "tool_name": tool_name,
            "success": result.success,
            "content": result.content,
            "error": result.error,
        }, ensure_ascii=False)
