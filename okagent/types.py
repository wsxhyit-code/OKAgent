from dataclasses import dataclass, field
from typing import Literal

MsgType = Literal[
    "user_input",
    "assistant_text",
    "thinking",
    "tool_call",
    "tool_result",
    "system_marker",
]


@dataclass
class Message:
    role: Literal["user", "assistant", "system"]
    content: str
    thinking: str | None = None
    msg_type: MsgType | None = None
    turn: int | None = None


@dataclass
class StreamEvent:
    type: Literal[
        "text_delta", "thinking_delta", "done", "error",
        "tool_use_start", "tool_input_delta", "tool_use_done",
        "loop_start", "loop_iteration", "token_usage",
        "progress", "user_cancelled", "context_compressed",
    ]
    content: str
    metadata: dict | None = None


@dataclass
class AppConfig:
    protocol: str  # "anthropic" | "openai"
    model: str
    base_url: str
    api_key: str
    thinking_enabled: bool = False
    thinking_budget: int = 4000
    context_max_tokens: int = 64000
    context_keep_recent_tokens: int = 32000
    context_max_failures: int = 3


@dataclass
class Session:
    id: str
    created_at: str
    updated_at: str
    user_id: str = "default"
    messages: list[Message] = field(default_factory=list)
