import json
import logging
from collections.abc import AsyncIterator

import httpx

from okagent.errors import ProviderError, format_for_llm
from okagent.provider.base import BaseProvider
from okagent.types import AppConfig, Message, StreamEvent

logger = logging.getLogger(__name__)


class OpenAIProvider(BaseProvider):
    async def stream_chat(
        self,
        messages: list[Message],
        config: AppConfig,
        tools: list[dict] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        body: dict = {
            "model": config.model,
            "messages": [
                {"role": m.role, "content": m.content} for m in messages
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        url = f"{config.base_url}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {config.api_key}",
            "content-type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120)) as client:
                async with client.stream("POST", url, json=body, headers=headers) as resp:
                    if resp.status_code != 200:
                        error_text = await resp.aread()
                        error_msg = f"API error ({resp.status_code}): {error_text.decode()[:500]}"
                        logger.error("OpenAI API error: %s", error_msg)
                        err = ProviderError("OPENAI_HTTP", error_msg, details={"status_code": resp.status_code})
                        yield StreamEvent(type="error", content=format_for_llm(err))
                        return

                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data_str = line.split(":", 1)[1].strip()
                        if data_str == "[DONE]":
                            yield StreamEvent(type="done", content="")
                            continue
                        try:
                            data = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        choices = data.get("choices", [])
                        usage = data.get("usage")
                        if usage:
                            yield StreamEvent(
                                type="token_usage",
                                content=json.dumps({
                                    "input_tokens": usage.get("prompt_tokens", 0),
                                    "output_tokens": usage.get("completion_tokens", 0),
                                }),
                            )
                        if choices:
                            choice = choices[0]
                            delta = choice.get("delta", {})
                            content = delta.get("content", "")
                            if content:
                                yield StreamEvent(type="text_delta", content=content)
                            finish_reason = choice.get("finish_reason")
                            if finish_reason and finish_reason != "null":
                                yield StreamEvent(type="done", content="")

        except httpx.ConnectError as exc:
            logger.error("OpenAI connection error: %s", exc)
            err = ProviderError("OPENAI_CONNECT", "Network error: unable to connect to API", cause=exc)
            yield StreamEvent(type="error", content=format_for_llm(err))
        except httpx.TimeoutException as exc:
            logger.error("OpenAI timeout: %s", exc)
            err = ProviderError("OPENAI_TIMEOUT", "Request timed out", cause=exc)
            yield StreamEvent(type="error", content=format_for_llm(err))
        except Exception as exc:
            logger.error("OpenAI unexpected error: %s", exc)
            err = ProviderError("OPENAI_UNEXPECTED", f"Unexpected error: {exc}", cause=exc)
            yield StreamEvent(type="error", content=format_for_llm(err))
