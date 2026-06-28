from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from okagent.types import AppConfig, Message, StreamEvent


class BaseProvider(ABC):
    @abstractmethod
    async def stream_chat(
        self,
        messages: list[Message],
        config: AppConfig,
        tools: list[dict] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        ...
