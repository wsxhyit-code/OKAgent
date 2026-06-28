from okagent.provider.base import BaseProvider
from okagent.provider.anthropic import AnthropicProvider
from okagent.provider.openai import OpenAIProvider

_PROVIDERS: dict[str, type[BaseProvider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
}


def get_provider(protocol: str) -> BaseProvider:
    cls = _PROVIDERS.get(protocol)
    if cls is None:
        raise ValueError(
            f"Unknown protocol: {protocol!r}. "
            f"Supported: {', '.join(sorted(_PROVIDERS))}"
        )
    return cls()
