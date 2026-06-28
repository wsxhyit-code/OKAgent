# OKAgent 异常处理与工具调用链路追踪 Checklist

> 每一项通过运行代码或观察行为来验证，聚焦系统行为。

## 编译与导入

- [ ] CHK1: 项目整体编译通过（验证：`python -c "from okagent.main import main; print('OK')"`）
- [ ] CHK2: errors 模块可导入（验证：`python -c "from okagent.errors import AppError, SessionError, ContextError, ProviderError, ToolError, ConfigError, format_for_llm, to_tool_result; print('OK')"`）
- [ ] CHK3: trace 模块可导入（验证：`python -c "from okagent.trace import TraceRecord, TraceStore, set_trace_id, get_trace_id, TraceFilter; print('OK')"`）

## 异常体系

- [ ] CHK4: 5 个子类 code 前缀正确（验证：`SessionError("S1","m",{})` 的 code 为 `"S1"`；`ToolError("T1","m",{})` 的 code 为 `"T1"`）
- [ ] CHK5: format_for_llm 不含堆栈（验证：给一个带 cause=ValueError("boom") 的 ToolError，`format_for_llm()` 输出不含 `Traceback`、`File "..."`）
- [ ] CHK6: to_tool_result 生成合法 ToolResult（验证：`to_tool_result(e, "my_tool", 100)` 返回 success=False、tool_name="my_tool"、duration_ms=100）

## 参数校验

- [ ] CHK7: 必填参数为空时被拦截（验证：`ReadFile().execute(file_path="")` 返回 `success=False`，error 含具体原因）
- [ ] CHK8: 数值参数非法时被拦截（验证：`ReadFile().execute(file_path="x", offset=-1)` 返回 `success=False`）
- [ ] CHK9: 路径含 null byte 被拦截（验证：`ReadFile().execute(file_path="\x00bad")` 返回 `success=False`）

## 工具调用追踪

- [ ] CHK10: 每次工具调用生成唯一 traceId（验证：启动后发两条需工具调用的消息，日志文件中每条 trace 记录的 trace_id 互不相同）
- [ ] CHK11: trace 记录含完整字段（验证：读取 `okagent_history/trace.jsonl` 最新一条，含 trace_id、session_id、user_id、timestamp、tool_name、params、duration_ms、success）
- [ ] CHK12: 按 session 检索 trace（验证：`TraceStore.get_by_session(session_id)` 返回该 session 的所有记录）
- [ ] CHK13: 按 trace_id 检索 trace（验证：`TraceStore.get_by_trace(trace_id)` 返回单条记录）

## 执行日志

- [ ] CHK14: 日志文件存在且含内容（验证：启动 okagent 发一条消息，`okagent_history/okagent.log` 存在，行数 > 0）
- [ ] CHK15: 日志格式符合规范（验证：`head -1 okagent_history/okagent.log`，格式为 `时间 | LEVEL | trace_id | module | message`）
- [ ] CHK16: 日志含 token usage 记录（验证：`grep "token_usage" okagent_history/okagent.log` 或 grep "input_tokens" 有匹配）
- [ ] CHK17: 工具成功调用记 INFO（验证：`grep "INFO.*okagent.tools" okagent_history/okagent.log` 有匹配）
- [ ] CHK18: 工具失败调用记 ERROR（验证：强制执行一次失败的工具调用，`grep "ERROR" okagent_history/okagent.log` 有匹配）

## 会话操作

- [ ] CHK19: 不存在的会话切换不崩溃（验证：在 TUI 中 `/switch nonexistent123`，显示 `Session not found`，不退出）
- [ ] CHK20: 创建/销毁会话记日志（验证：`/new` 后 `/destroy <id>`，日志文件含 create 和 destroy 条目）

## 异常隔离

- [ ] CHK21: LLM 对话上下文不含堆栈（验证：发一条触发工具调用失败的消息，检查 `okagent_history/*.json` 中对应 session 的 tool_result，content 含错误描述但不含 Traceback）
- [ ] CHK22: 工具失败后流程继续（验证：第一个工具调用失败后，LLM 可重试或继续回答，不中断 TUI）

## 端到端

- [ ] E1: 全链路追踪串联（验证：启动 okagent → 发消息 → 发第二条消息触发工具调用 → 检查 `trace.jsonl` 中至少 1 条记录，session_id 一致，可通过 trace_id 串联）
- [ ] E2: 熔断保护（验证：连续 3 次 `/compress` 触发熔断，日志含 `Circuit breaker open`，第 4 次跳过压缩）
- [ ] E3: 跨会话隔离（验证：`/new` 创建新 session → 发消息触发工具调用 → `/sessions` 查看 → 两个 session 的日志和 trace 记录归属正确的 session_id，无交叉污染）
- [ ] E4: 启动友好提示（验证：故意把 `okagent.yaml` 的 protocol 写成非法值 `"invalid"` → 启动时报 ConfigError，清楚指出哪个字段非法，不输出裸堆栈）
