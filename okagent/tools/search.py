import asyncio
import logging
import time

from okagent.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

_MOCK_DATA: dict[str, list[str]] = {
    "python": [
        "Python 3.13 发布，新增 JIT 编译器实验性支持",
        "Python 是 GitHub 上 2026 年最活跃的编程语言之一",
        "PyCon 2026 将在中国上海举办",
        "FastAPI 超越 Django 成为最受欢迎的 Python Web 框架",
        "uv 成为 Python 官方推荐的包管理工具",
    ],
    "ai": [
        "Anthropic 发布 Claude Opus 4.7，在 SWE-bench 上达到新纪录",
        "Google 发布 Gemini Ultra 3，多模态能力大幅提升",
        "OpenAI 推出 GPT-6 预览版，支持百万 token 上下文",
        "欧盟通过 AI 法案修正案，加强生成式 AI 监管",
    ],
    "default": [
        "相关搜索结果 #1: 该主题正在快速发展中",
        "相关搜索结果 #2: 社区活跃度持续增长",
        "相关搜索结果 #3: 多家企业加大投入",
        "相关搜索结果 #4: 开源生态不断完善",
    ],
}


class Search(BaseTool):
    name = "search"
    is_readonly = True
    description = (
        "Search the web for information on a given query. "
        "Returns a list of relevant search results with titles and snippets. "
        "Use this when the user asks about current events, recent news, "
        "or information that may not be in your training data."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The search query or keywords, e.g. 'latest Python release'",
            }
        },
        "required": ["query"],
    }

    async def execute(self, query: str = "", **kwargs) -> ToolResult:
        if not query.strip():
            return ToolResult(
                success=False, content="",
                error="Required parameter 'query' is empty",
                tool_name=self.name,
            )
        t0 = time.perf_counter()
        await asyncio.sleep(0.3)

        query_lower = query.lower()
        for keyword, results in _MOCK_DATA.items():
            if keyword != "default" and keyword in query_lower:
                duration_ms = int((time.perf_counter() - t0) * 1000)
                logger.info("query=%s matched=%s duration_ms=%d", query[:80], keyword, duration_ms)
                return ToolResult(
                    success=True,
                    content="\n".join(f"- {r}" for r in results),
                    tool_name=self.name,
                    duration_ms=duration_ms,
                )

        duration_ms = int((time.perf_counter() - t0) * 1000)
        default_results = _MOCK_DATA["default"]
        logger.info("query=%s matched=default duration_ms=%d", query[:80], duration_ms)
        return ToolResult(
            success=True,
            content="\n".join(f"- {r}" for r in default_results),
            tool_name=self.name,
            duration_ms=duration_ms,
        )
