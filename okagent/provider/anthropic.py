import json
import logging
from collections.abc import AsyncIterator

import httpx

from okagent.errors import ProviderError, format_for_llm
from okagent.provider.base import BaseProvider
from okagent.types import AppConfig, Message, StreamEvent

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider(BaseProvider):
    def __init__(self):
        self._tool_name: str | None = None
        self._tool_id: str | None = None
        self._tool_input_json: str = ""

    async def stream_chat(
        self,
        messages: list[Message],
        config: AppConfig,
        tools: list[dict] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        # Reset tool state
        self._tool_name = None
        self._tool_id = None
        self._tool_input_json = ""

        body: dict = {
            "model": config.model,
            "max_tokens": 4096,
            "messages": [
                {"role": m.role, "content": m.content} for m in messages
            ],
            "stream": True,
        }

        if tools:
            body["tools"] = tools

        if config.thinking_enabled:
            body["thinking"] = {
                "type": "enabled",
                "budget_tokens": config.thinking_budget,
            }
            body["max_tokens"] = max(body["max_tokens"], config.thinking_budget + 1024)

        url = f"{config.base_url}/v1/messages"
        headers = {
            "x-api-key": config.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120)) as client:
                async with client.stream("POST", url, json=body, headers=headers) as resp:
                    if resp.status_code != 200:
                        error_text = await resp.aread()
                        error_msg = f"API error ({resp.status_code}): {error_text.decode()[:500]}"
                        logger.error("Anthropic API error: %s", error_msg)
                        err = ProviderError("ANTHROPIC_HTTP", error_msg, details={"status_code": resp.status_code})
                        yield StreamEvent(type="error", content=format_for_llm(err))
                        return

                    current_event = None
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        if line.startswith("event:"):
                            current_event = line.split(":", 1)[1].strip()
                        elif line.startswith("data:"):
                            data_str = line.split(":", 1)[1].strip()
                            if not data_str:
                                continue
                            try:
                                data = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue

                            for ev in self._dispatch(current_event, data):
                                yield ev

        except httpx.ConnectError as exc:
            logger.error("Anthropic connection error: %s", exc)
            err = ProviderError("ANTHROPIC_CONNECT", "Network error: unable to connect to API", cause=exc)
            yield StreamEvent(type="error", content=format_for_llm(err))
        except httpx.TimeoutException as exc:
            logger.error("Anthropic timeout: %s", exc)
            err = ProviderError("ANTHROPIC_TIMEOUT", "Request timed out", cause=exc)
            yield StreamEvent(type="error", content=format_for_llm(err))
        except Exception as exc:
            logger.error("Anthropic unexpected error: %s", exc)
            err = ProviderError("ANTHROPIC_UNEXPECTED", f"Unexpected error: {exc}", cause=exc)
            yield StreamEvent(type="error", content=format_for_llm(err))

    def _dispatch(self, event_type, data):
        if event_type == "content_block_start":
            content_block = data.get("content_block", {})
            if content_block.get("type") == "tool_use":
                self._tool_name = content_block.get("name", "")
                self._tool_id = content_block.get("id", "")
                self._tool_input_json = ""
                yield StreamEvent(
                    type="tool_use_start",
                    content=json.dumps({
                        "tool_name": self._tool_name,
                        "tool_id": self._tool_id,
                    }),
                )

        elif event_type == "content_block_delta":
            delta = data.get("delta", {})
            delta_type = delta.get("type")
            if delta_type == "thinking_delta":
                yield StreamEvent(
                    type="thinking_delta",
                    content=delta.get("thinking", ""),
                )
            elif delta_type == "text_delta":
                yield StreamEvent(
                    type="text_delta",
                    content=delta.get("text", ""),
                )
            elif delta_type == "input_json_delta":
                partial = delta.get("partial_json", "")
                self._tool_input_json += partial
                yield StreamEvent(
                    type="tool_input_delta",
                    content=partial,
                )

        elif event_type == "content_block_stop":
            # If the block that just ended was a tool_use, emit the complete JSON
            if self._tool_name is not None:
                yield StreamEvent(
                    type="tool_use_done",
                    content=self._tool_input_json,
                )

        elif event_type == "message_stop":
            yield StreamEvent(type="done", content="")

        elif event_type == "message_delta":
            usage = data.get("usage", {})
            if usage:
                yield StreamEvent(
                    type="token_usage",
                    content=json.dumps({
                        "input_tokens": usage.get("input_tokens", 0),
                        "output_tokens": usage.get("output_tokens", 0),
                    }),
                )
            yield StreamEvent(type="done", content="")

        elif event_type == "error":
            error = data.get("error", {})
            err = ProviderError("ANTHROPIC_API", error.get("message", str(data)), details={"api_error": error})
            logger.error("Anthropic API error event: %s", format_for_llm(err))
            yield StreamEvent(type="error", content=format_for_llm(err))
