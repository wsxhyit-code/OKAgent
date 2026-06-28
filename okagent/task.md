# OKAgent 异常处理与工具调用链路追踪 Tasks

## 文件清单

| 操作 | 文件 | 职责 |
|------|------|------|
| 新建 | `okagent/errors.py` | AppError 基类 + 5 子类 + format_for_llm + to_tool_result |
| 新建 | `okagent/trace.py` | TraceRecord、TraceStore、ContextVar trace_id、TraceFilter |
| 修改 | `okagent/main.py` | 配置 logging handler、初始化 TraceStore、注入 ChatManager |
| 修改 | `okagent/session_manager.py` | 操作日志 + SessionError 友好提示 |
| 修改 | `okagent/chat.py` | _execute_tool 接入 trace + 结构化异常包装 |
| 修改 | `okagent/agent.py` | 处理 token_usage StreamEvent |
| 修改 | `okagent/context.py` | 压缩异常用 ContextError 包装 |
| 修改 | `okagent/provider/anthropic.py` | 网络异常 ProviderError 包装、emit token_usage |
| 修改 | `okagent/provider/openai.py` | 网络异常 ProviderError 包装、emit token_usage |
| 修改 | `okagent/tools/read_file.py` | 参数校验 up-front、ToolError 包装、日志 |
| 修改 | `okagent/tools/write_file.py` | 同上 |
| 修改 | `okagent/tools/edit_file.py` | 同上 |
| 修改 | `okagent/tools/execute_command.py` | 同上 |
| 修改 | `okagent/tools/find_files.py` | 同上 |
| 修改 | `okagent/tools/search_code.py` | 同上 |
| 修改 | `okagent/tools/calculator.py` | 同上 |
| 修改 | `okagent/tools/search.py` | 同上 |
| 修改 | `okagent/tools/read_docs.py` | 同上 |

## T1: 创建分层异常模块

**文件：** `okagent/errors.py`（新建）
**依赖：** 无
**步骤：**
1. 定义 `AppError(Exception)` — code、message、details(dict)、cause(optional)
2. 实现 `__str__` → `[{code}] {message}`
3. 定义 `SessionError`、`ContextError`、`ProviderError`、`ToolError`、`ConfigError`，每个仅继承，不添加新字段
4. 实现 `format_for_llm(error)` → 不含堆栈的人类可读错误描述字符串
5. 实现 `to_tool_result(error, tool_name, duration_ms=0)` → `ToolResult(success=False, ...)`

**验证：**
```bash
python -c "
from okagent.errors import AppError, ToolError, format_for_llm, to_tool_result
e = ToolError('TOOL_TIMEOUT', 'Command timed out', {'timeout_s': 30})
assert e.code == 'TOOL_TIMEOUT'
assert 'timed out' in str(e)
desc = format_for_llm(e)
assert '30' in desc
assert 'Traceback' not in desc
tr = to_tool_result(e, 'execute_command', 5000)
assert tr.success == False
assert tr.tool_name == 'execute_command'
print('T1 OK')
"
```

## T2: 创建追踪模块

**文件：** `okagent/trace.py`（新建）
**依赖：** T1
**步骤：**
1. 定义 `TraceRecord` dataclass：trace_id、session_id、user_id、timestamp、tool_name、params、context_msg_count、duration_ms、success、result_summary、error_code、error_message
2. 定义 `_trace_id_var: ContextVar[str]` 和辅助函数 `set_trace_id()`、`get_trace_id()`
3. 定义 `TraceFilter(logging.Filter)` — 从 ContextVar 读 trace_id 注入 LogRecord
4. 定义 `TraceStore` — `_records: list[TraceRecord]` + `_log_path: Path` + `_lock`，`record()` 追加内存 + JSONL 文件, `get_by_session()`, `get_by_trace()`, `get_recent()`
5. JSONL 写入后 `flush()` 确保落盘

**验证：**
```bash
python -c "
from okagent.trace import TraceRecord, TraceStore, set_trace_id, get_trace_id
set_trace_id('test123')
assert get_trace_id() == 'test123'
ts = TraceStore()
r = TraceRecord(
    trace_id='test123', session_id='s1', user_id='u1',
    timestamp='2026-01-01T00:00:00Z', tool_name='read_file',
    params={'file_path': 'test.txt'}, context_msg_count=5,
    duration_ms=10, success=True,
    result_summary='ok', error_code=None, error_message=None,
)
ts.record(r)
assert len(ts.get_recent(10)) == 1
assert ts.get_by_trace('test123') is not None
assert len(ts.get_by_session('s1')) == 1
print('T2 OK')
"
```

## T3: 在 main.py 中配置日志系统

**文件：** `okagent/main.py`（修改）
**依赖：** T2（TraceFilter）
**步骤：**
1. 在 `main()` 开头添加日志配置
2. 添加 `RotatingFileHandler`（`okagent_history/okagent.log`，maxBytes=10MB，backupCount=7），level=DEBUG
3. 添加 `StreamHandler(sys.stderr)`，level=INFO
4. Formatter：`%(asctime)s | %(levelname)-5s | %(trace_id)s | %(name)s | %(message)s`
5. 全局 root logger 接入 TraceFilter
6. 创建 `TraceStore` 实例
7. 将 `trace_store` 赋值给 `chat_manager.trace_store`

**验证：** 启动 okagent 发一条消息，检查 `okagent_history/okagent.log` 存在且含日志行

## T4: session_manager.py 接入日志和 SessionError

**文件：** `okagent/session_manager.py`（修改）
**依赖：** T1（SessionError）
**步骤：**
1. 在文件开头添加 `logger = logging.getLogger(__name__)`（替换现有 logger）
2. `switch_session()` session 不存在时 `logger.warning`
3. `create_session()` 记录 `logger.info`
4. `destroy_session()` 记录 `logger.info`

**验证：**
```bash
python -c "
from okagent.config import load_config
from okagent.session_manager import SessionManager
c = load_config()
sm = SessionManager(c)
sm.load_initial_session()
sm.switch_session('nonexistent12345')
print('No crash on bad switch')
"
```

## T5: chat.py — _execute_tool 接入 trace

**文件：** `okagent/chat.py`（修改）
**依赖：** T1（ToolError, to_tool_result）、T2（TraceStore, set_trace_id/get_trace_id）
**步骤：**
1. `ChatManager.__init__` 增加 `trace_store` 参数（默认 None）
2. `_execute_tool` 方法改为：
   - 生成 trace_id（uuid hex 12）
   - `set_trace_id(trace_id)`
   - logger.info 记录调用开始
   - 计时执行
   - 构建 `TraceRecord`，调用 `trace_store.record()`
   - 失败时用 `to_tool_result` 包装为 ToolError
3. `handle_input` 中的 save_session 前调用 `session_manager.save_current()`（已有）

**验证：** 编译通过 + 后续端到端测试

## T6: 修改所有 9 个工具 — 参数校验 + ToolError + 日志

**文件：** `okagent/tools/*.py`（9 个文件修改）
**依赖：** T1（ToolError）
**步骤：**
对每个工具文件：
1. 添加 `logger = logging.getLogger(__name__)`
2. 在 `execute()` 入口处添加参数校验：必填参数非空、数值参数非负、路径参数不含 null byte
3. 校验失败返回 `ToolResult(success=False, error="具体原因")`
4. 现存 except 块中加 `logger.warning` 或 `logger.error`
5. 执行成功加 `logger.info`（含工具名、耗时、结果摘要）

**验证：**
```bash
python -c "
from okagent.tools.read_file import ReadFile
import asyncio
r = asyncio.run(ReadFile().execute(file_path=''))
assert r.success == False
print('Param validation OK')
"
```

## T7: agent.py — token_usage 事件

**文件：** `okagent/agent.py`（修改）
**依赖：** 无
**步骤：**
1. 在 `run()` 的事件处理中添加 `token_usage` case
2. 将 token_usage 事件透传给 TUI

**验证：** 编译通过

## T8: 修改 providers — ProviderError + emit token_usage

**文件：** `okagent/provider/anthropic.py`、`okagent/provider/openai.py`（修改）
**依赖：** T1（ProviderError）
**步骤：**
1. 添加 `logger = logging.getLogger(__name__)`
2. 网络异常（ConnectError、TimeoutException）包装为 `ProviderError` + `logger.error`
3. 在 `message_stop` / `done` 事件中解析 API 返回的 `usage` 字段（input_tokens、output_tokens）
4. emit `StreamEvent(type="token_usage", content=...)`
5. `logger.info` 记录每次 API 调用完成（含 token usage）

**验证：** 启动 okagent 发消息，日志中可见 token usage 条目

## T9: context.py — ContextError 包装

**文件：** `okagent/context.py`（修改）
**依赖：** T1（ContextError）
**步骤：**
1. 在 `compress()` 的 except 块中用 `ContextError` 包装原始异常
2. `logger.error` 记录 ContextError 详情

**验证：** 触发压缩失败时日志中可见 ContextError 条目

## 执行顺序

```
T1 (errors) ──┬──→ T2 (trace) ──→ T3 (main.py logging)
              │
              ├──→ T4 (session_manager)
              │
              ├──→ T5 (chat.py trace)
              │
              ├──→ T6 (9 tools) ─── 与 T4-T9 可并行
              │
              ├──→ T7 (agent.py)
              │
              ├──→ T8 (2 providers)
              │
              └──→ T9 (context.py)
```

T1 是所有任务的前置依赖。T2 依赖 T1。T4-T9 在 T1 完成后可并行执行，T3 需要 T2 完成。所有任务共 9 个。
