from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ToolResult:
    success: bool
    content: str
    error: str | None = None
    tool_name: str = ""
    duration_ms: int = 0


class BaseTool(ABC):
    name: str = ""
    description: str = ""
    parameters: dict = {}
    is_readonly: bool  # 子类必须显式声明

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "is_readonly" not in cls.__dict__:
            raise TypeError(
                f"{cls.__name__} must explicitly define 'is_readonly' class variable"
            )

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        ...
