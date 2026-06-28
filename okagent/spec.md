# OKAgent 异常处理与工具调用链路追踪 Spec

## 背景

当前 OKAgent 项目存在以下问题：

- **异常处理扁平化**：所有错误统一转成字符串，无错误码、无分层、无结构化信息。调用方无法按类型分流处理。
- **工具调用无迹可查**：9 个工具每次调用产生 `ToolResult`，但无持久化记录、无 traceId、无参数日志、无延迟聚合。出问题后无法回溯"谁在什么时候调了什么工具、传了什么参数、结果如何"。
- **执行日志近乎空白**：全项目 9 处 `logging` 调用，全在 `context.py` 和 `session.py` 中。所有工具文件、provider、`chat.py`、`tui.py`、`main.py` 均为零日志。`token_usage` 事件定义了但从未 emit。
- **logger 未配置**：多处定义了 `logger = logging.getLogger(__name__)` 但从未调用 `logging.basicConfig()` 或配置 handler，INFO 级别日志默认不会输出。

## 目标

为 OKAgent 构建三层基础设施：

1. **分层异常体系**：按层级分类异常（会话层、上下文层、LLM 层、工具层），统一封装为结构化错误，支持按类型分流处理
2. **全链路工具调用追踪**：每次工具调用生成唯一 traceId，关联 sessionId + userId，记录完整调用信息（时间、参数、耗时、结果），支持按会话/工具检索
3. **全局日志系统**：配置日志 handler，覆盖所有工具、provider、chat、agent 模块，INFO/ERROR 分级，日志持久化存储，与 TUI 解耦

## 功能需求

### F1: 分层异常体系

定义结构化异常类，按模块层级分类：

- F1.1: 基类包含 `code`（错误码字符串）、`message`（人类可读描述）、`details`（结构化字典）、`cause`（可选，原始异常引用）
- F1.2: 5 个子类 —— `SessionError`（会话加载/不存在）、`ContextError`（压缩失败/熔断触发）、`ProviderError`（LLM API 调用失败/超时）、`ToolError`（工具参数校验/执行超时/运行时异常）、`ConfigError`（配置非法字段/缺失）
- F1.3: 各模块在边界捕获原生异常后包装为对应子类再向上传递

### F2: 工具调用失败写入上下文

- F2.1: 工具调用失败时，将结构化错误信息（tool_name、error_code、error_message）写入当前会话的消息列表，格式化为 tool_result
- F2.2: LLM 可根据错误信息自主决定重试（修正参数后再次调用同一工具）、换用其他工具、或告知用户无法完成
- F2.3: 不因单次工具调用失败中断 AgentLoop，流程继续

### F3: 会话操作异常友好提示

- F3.1: 切换/加载不存在的会话返回明确提示（Session not found: {id}），不崩溃
- F3.2: 连续压缩失败达阈值触发熔断保护，后续跳过压缩而非反复失败
- F3.3: 参数越界（如 offset 超过文件行数）由工具层校验拦截，返回描述性错误

### F4: 参数合法性校验

- F4.1: 工具执行前校验必填参数非空，非法值提前拦截
- F4.2: 配置加载时校验 protocol 取值、必填字段，不合法拒绝启动
- F4.3: 校验失败返回具体哪个参数、什么原因，而非笼统"参数错误"

### F5: 全链路工具调用追踪

- F5.1: 每次工具调用生成唯一 traceId（uuid 短格式），关联 sessionId、userId
- F5.2: 记录以下字段：调用时间戳、工具名称、入参（完整 JSON）、调用前上下文消息数量、执行耗时（ms）、成功/失败、返回结果摘要或异常堆栈
- F5.3: 提供按 sessionId 检索该会话全部工具调用记录的能力
- F5.4: 提供按 traceId 定位单次调用的能力

### F6: 全局执行日志

- F6.1: 配置日志系统：INFO 及以上输出到 stderr + 文件（`okagent_history/okagent.log`），ERROR 及以上额外输出到文件
- F6.2: 所有工具模块（9 个）、provider（2 个）、chat.py、agent.py、session_manager.py 均接入日志
- F6.3: 日志格式：`时间 | 级别 | traceId | 模块名 | 消息`，统一结构化
- F6.4: 日志内容覆盖：API 请求/响应（含 token usage）、工具调用的入参/结果/耗时、会话创建/切换/销毁、压缩触发/结果、异常详情

### F7: 日志与对话上下文隔离

- F7.1: 日志仅用于运维排查，不自动注入 LLM 对话上下文
- F7.2: 模型思考片段（thinking）仅记录于日志文件，不参与交互
- F7.3: 按需提供 TUI 命令查看近期日志（`/logs [session_id]`）

## 非功能需求

- N1: 日志不阻塞主流程 —— 日志写入为同步操作但轻量，单条日志写入应在 1ms 内完成
- N2: 工具追踪记录与会话生命周期一致 —— session 销毁时，该 session 的 trace 记录保留在日志文件中（不删除）
- N3: 异常体系向后兼容 —— 现有 `ToolResult(success=False, error=str)` 仍可用，新异常类作为补充
- N4: 日志按天轮转 —— 单文件最大 10MB，保留最近 7 天

## 不做的事

- 不引入第三方日志聚合/监控系统（如 Sentry、ELK）
- 不提供 Web UI 查看日志——仅 TUI 命令行查看
- 不记录 LLM API 的完整 request body（含消息历史可能过大）——仅记录消息数量和估算 token 量
- 不修改 LLM API 协议层的重试逻辑（Provider 层的重试属于后续需求）
- 不对现有工具行为做逻辑改动——仅包装异常和加日志

## 验收标准

- AC1: 任意工具调用失败时，`okagent_history/okagent.log` 中包含完整 trace 记录（时间、工具名、参数、traceId、错误信息）
- AC2: 启动后连续 3 次 `/compress` 触发熔断，第 4 次跳过压缩且日志记录 `Circuit breaker open`
- AC3: 切换到不存在的 session 时 TUI 显示 `Session not found: xxx` 而非崩溃
- AC4: 传入非法参数（如 `read_file` 的 `file_path=null`）时返回具体参数校验错误
- AC5: `okagent_history/okagent.log` 中每条日志带 traceId 字段，同一会话的 traceId 可串联
- AC6: LLM 对话上下文中不包含日志输出、堆栈跟踪等运维信息（仅 tool_result 中的结构化错误描述）
- AC7: 项目所有 .py 文件中至少 80% 的 `except` 块使用了结构化异常包装
