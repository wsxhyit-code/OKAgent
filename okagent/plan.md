# OKAgent 异常处理与工具调用链路追踪 Plan

## 架构概览

新增 2 个模块，修改 7 个现有文件：

```
okagent/
├── errors.py          ← 新增：分层异常类（AppError + 5 子类）
├── trace.py           ← 新增：TraceRecord、TraceStore、trace_id 上下文
├── main.py            ← 修改：配置 logging handler，初始化 TraceStore
├── chat.py            ← 修改：_execute_tool 接入 trace 和结构化异常
├── agent.py           ← 修改：loop 中接入 trace，异常包装
├── session_manager.py ← 修改：操作日志 + 友好错误提示
├── tools/*.py         ← 修改：参数校验 up-front，异常用 ToolError 包装
├── provider/*.py      ← 修改：网络异常用 ProviderError 包装，emit token_usage
├── context.py         ← 修改：压缩异常用 ContextError 包装
```

会话模块（session.py）不加日志——它只是数据访问层，上层 session_manager 负责日志。

## 核心数据结构

### AppError 系列 (errors.py)

```
AppError(Exception)
  ├── code: str              # e.g. "TOOL_TIMEOUT", "SESSION_NOT_FOUND"
  ├── message: str           # 人类可读描述
  ├── details: dict          # 结构化上下文，如 {"tool_name": "read_file", "timeout_s": 30}
  └── cause: Exception|None  # 原始异常引用

SessionError(AppError)       # code 前缀 "SESSION_"
ContextError(AppError)       # code 前缀 "CTX_"
ProviderError(AppError)      # code 前缀 "PROVIDER_"
ToolError(AppError)          # code 前缀 "TOOL_"
ConfigError(AppError)        # code 前缀 "CONFIG_"
```

每个子类仅继承，不添加字段。区分靠 code 前缀。

### TraceRecord (trace.py)

```
TraceRecord:
  trace_id: str              # uuid hex 12
  session_id: str
  user_id: str
  timestamp: str             # ISO 8601
  tool_name: str
  params: dict               # 工具入参
  context_msg_count: int     # 调用前上下文消息数
  duration_ms: int
  success: bool
  result_summary: str        # 前 200 字符
  error_code: str | None
  error_message: str | None
```

### TraceStore (trace.py)

```
TraceStore:
  _records: list[TraceRecord]         # 内存缓冲
  _log_path: Path                     # okagent_history/trace.jsonl
  _lock: threading.Lock

  record(record: TraceRecord) -> None    # 追加到内存 + JSONL 文件
  get_by_session(session_id) -> list[TraceRecord]
  get_by_trace(trace_id) -> TraceRecord | None
  get_recent(n=50) -> list[TraceRecord]
```

## 模块设计

### 模块 A: errors.py

**职责：** 定义分层异常类，提供 `to_tool_result(error: AppError) -> ToolResult` 工具函数，将结构化异常转为 LLM 可见的 tool_result

**对外接口：**
- 5 个异常类
- `format_for_llm(error: AppError) -> str` — 生成给 LLM 看的错误描述（不含堆栈）
- `to_tool_result(error: AppError, tool_name: str) -> ToolResult`

**依赖：** 仅 `tools/base.py`（ToolResult）

### 模块 B: trace.py

**职责：** 管理工具调用追踪记录，提供 trace_id 上下文注入，持久化到 JSONL 文件

**对外接口：**
- `TraceStore` 类
- `get_current_trace_id() -> str | None` — 从 context var 读取当前 trace_id
- `set_current_trace_id(trace_id: str) -> None` — 注入当前 trace_id
- `with_trace_context(trace_id: str)` — 上下文管理器

**依赖：** `session.py`（HISTORY_DIR）

### 模块 C: 日志配置（main.py）

**职责：** 在 main.py 启动时配置 `logging.basicConfig()`，设置 RotatingFileHandler + StreamHandler，注入 trace_id 到日志格式

**日志格式：**
```
2026-06-27 14:30:01 | INFO  | abc123def456 | okagent.tools.read_file | file=test.txt size=1024 duration_ms=5
```

**实现方式：** 自定义 `logging.Filter` 从 `contextvars.ContextVar` 读取 trace_id 注入 LogRecord

**依赖：** trace.py（trace_id context var）

## 模块交互

```
main.py 启动
  ├── 配置 logging（RotatingFileHandler + StreamHandler）
  ├── 创建 TraceStore 实例
  └── 注入 TraceStore 到 ChatManager

AgentLoop.run()
  └── ChatManager._execute_tool()
        ├── set_current_trace_id(new_trace_id)
        ├── logger.info("tool call start", tool_name, params, msg_count)
        ├── 参数校验 up-front（非法→ToolError→to_tool_result，不执行）
        ├── tool.execute(**params)
        ├── 成功：logger.info("tool call done", duration_ms, result_summary)
        ├── 失败：包装为 ToolError/ProviderError，logger.error(...)
        ├── trace_store.record(TraceRecord(...))
        ├── 如果是 ToolError：写入上下文（tool_result 含错误信息给 LLM）
        └── clear_current_trace_id()

Provider.stream_chat()
  ├── 网络异常：ProviderError 包装 → logger.error → StreamEvent(type="error")
  └── message_stop：emit token_usage StreamEvent

SessionManager.switch_session()
  ├── 会话不存在：SessionError → logger.warning → TUI 展示
  └── 正常切换：logger.info("switched to session {id}")

ContextManager.compress()
  ├── 压缩失败：ContextError → logger.warning → 熔断计数
  └── 熔断触发：logger.warning("circuit breaker open")
```

## 文件组织

```
okagent/
├── errors.py          ← 新建：AppError + 5 子类 + format_for_llm + to_tool_result
├── trace.py           ← 新建：TraceRecord、TraceStore、trace context var
├── main.py            ← 修改：logging 配置、TraceStore 初始化、注入 ChatManager
├── chat.py            ← 修改：_execute_tool 接入 trace + 异常包装
├── agent.py           ← 修改：token_usage 事件处理
├── session_manager.py ← 修改：操作日志 + SessionError
├── provider/
│   ├── anthropic.py   ← 修改：emit token_usage、ProviderError 包装
│   └── openai.py      ← 修改：emit token_usage、ProviderError 包装
└── tools/
    ├── read_file.py   ← 修改：参数校验 up-front、ToolError 包装、日志
    ├── write_file.py  ← 修改：同上
    ├── edit_file.py   ← 修改：同上
    ├── execute_command.py ← 修改：同上
    ├── find_files.py  ← 修改：同上
    ├── search_code.py ← 修改：同上
    ├── calculator.py  ← 修改：同上
    ├── search.py      ← 修改：同上
    └── read_docs.py   ← 修改：同上
```

## 技术决策

| 决策点 | 选择 | 理由 |
|--------|------|------|
| trace_id 传递方式 | `contextvars.ContextVar` | 异步安全，不污染函数签名，全链路自动传播 |
| trace 存储格式 | JSONL 文件（每行一条 JSON） | 追加高效，可 grep，无需引入数据库 |
| 日志 trace_id 注入 | 自定义 `logging.Filter` 读 ContextVar | 无需每个 logger 手动传参，全局生效 |
| 参数校验位置 | 工具 execute() 入口处 up-front | 校验失败不产生 trace 噪音（未执行=不计入追踪） |
| 异常是否传播 | 不传播，全在边界捕获 | 保持现有"异常→ToolResult"模式，不改变调用链行为 |
| Token usage 数据 | Provider message_stop 中解析 usage 字段并 emit | Anthropic/OpenAI 均返回 usage，数据结构兼容 |
| 日志轮转 | RotatingFileHandler(10MB, backupCount=7) | 简单够用，不引入外部依赖 |

## 对 spec 需求的覆盖

| 需求 | 实现位置 |
|------|---------|
| F1: 分层异常体系 | `errors.py` |
| F2: 工具调用失败写入上下文 | `chat.py:_execute_tool` + `errors.format_for_llm` |
| F3: 会话操作友好提示 | `session_manager.py` → SessionError → TUI |
| F4: 参数合法性校验 | 各工具 `execute()` 入口处 up-front 校验 |
| F5: 全链路工具调用追踪 | `trace.py` TraceStore + `chat.py` 接入点 |
| F6: 全局执行日志 | `main.py` logging 配置 + 所有模块 logger 调用 |
| F7: 日志与对话上下文隔离 | `errors.format_for_llm` 仅含错误描述，不含堆栈；日志不入消息列表 |
