# OKAgent

Terminal AI agent — 在本地执行文件读写、代码搜索、Shell 命令等操作。

## 运行

```bash
# 安装依赖
pip install pyyaml prompt-toolkit httpx

# 配置 API
cp okagent.yaml.example okagent.yaml
# 编辑 okagent.yaml，填入 api_key / base_url / model

# 启动
python -m okagent.main
# 或
okagent
```

## 目录文件
ARCHITECTURE  架构设计作答
ISSUES 出现的问题和解决记录
由于篇幅限制
视频与AI Prompt存入了网盘 https://www.alipan.com/s/VauLTAFthth
## 系统设计

```
┌─────────────────────────────────────────────────────────┐
│  main.py         入口：日志 → 配置 → SessionManager     │
│                   → ChatManager → AgentLoop → TUI       │
└──────────────┬──────────────────────────────────────────┘
               │
     ┌─────────┼─────────┐
     ▼         ▼         ▼
┌────────┐ ┌──────┐ ┌──────────┐
│ Agent  │ │Chat  │ │Session   │
│ Loop   │ │Mgr   │ │Manager   │
│ (run)  │ │      │ │          │
└───┬────┘ └──┬───┘ └────┬─────┘
    │         │           │
    │   ┌─────┼─────┐     │
    │   ▼     ▼     ▼     ▼
    │ Provider  Tools  Context
    │ (LLM)     (9个)  Manager
    │                 (压缩)
    ▼
  TUI (prompt_toolkit)
```

### 核心模块

| 模块 | 文件 | 职责 |
|------|------|------|
| **AgentLoop** | `agent.py` | 运行时主循环：收任务 → 调 LLM → 收集工具调用 → 执行 → 循环 |
| **ChatManager** | `chat.py` | 工具执行编排：trace_id 注入、超时控制、TraceStore 记录 |
| **SessionManager** | `session_manager.py` | 多会话生命周期：创建 / 切换 / 销毁 / 持久化 / 空闲回收 |
| **ContextManager** | `context.py` | Token 估算、上下文压缩、熔断器保护 |
| **Provider** | `provider/` | LLM API 适配（Anthropic、OpenAI 兼容） |
| **Tools** | `tools/` | 9 个本地工具（见下方） |
| **TUI** | `tui.py` | 终端交互界面，支持流式输出、思考面板、会话命令 |
| **Trace** | `trace.py` | 工具调用全链路追踪，JSONL 持久化，ContextVar 传播 |
| **Errors** | `errors.py` | 5 类分层异常（Session / Context / Provider / Tool / Config） |

### 9 个工具

| 工具 | 类型 | 功能 |
|------|------|------|
| `read_file` | 只读 | 读文件，支持 offset/limit，上限 500KB |
| `write_file` | 读写 | 写文件，自动创建父目录 |
| `edit_file` | 读写 | 字符串替换编辑，支持 replace_all |
| `execute_command` | 读写 | 执行 Shell 命令，可配超时（最多 600s） |
| `find_files` | 只读 | Glob 模式搜文件 |
| `search_code` | 只读 | 正则搜代码内容，支持上下文行 |
| `read_docs` | 只读 | 受限后缀文件读取（.py/.md/.json 等） |
| `calculator` | 只读 | 安全 AST 数学求值 |
| `search` | 只读 | 模拟搜索（内置数据） |

### 并发控制

- **只读工具**（read_file、search_code 等）→ 并发执行
- **副作用工具**（write_file、execute_command 等）→ 串行执行

### 路径安全

所有文件操作工具强制路径约束：目标路径必须位于当前工作目录内，拒绝 `../` 路径穿越。

---

## Memory：召回时机与放置方式

当前 Agent 记忆的实现方式是将全量会话历史作为 LLM 上下文窗口的一部分。

### 召回时机

| 时机 | 行为 |
|------|------|
| **每次 LLM 调用** | `ctx.messages`（当前会话**全部历史消息**）完整发送给 LLM |
| **会话启动** | `SessionManager.load_initial_session()` 从 `okagent_history/<id>.json` 加载完整消息列表到内存 |
| **会话切换** (`/switch <id>`) | 保存当前会话 → 从内存/磁盘加载目标会话全部消息 |
| **工具结果返回** | 工具执行结果追加到消息列表，下轮 LLM 调用自动可见 |

```
User: "写一个函数"
    │
    ▼ 追加到 ctx.messages
[..., {role: "user", content: "写一个函数", turn: 3}]
    │
    ▼ 全量发给 LLM
LLM → "需要先读文件"
    │
    ▼ 执行 read_file，结果追加
[..., {role: "user", content: "<tool_result>...</tool_result>", turn: 3}]
    │
    ▼ 全量发给 LLM（包含工具结果）
LLM → "已完成"
```

### 放置方式

消息以**线性列表**形式追加到 `ctx.messages`，包含以下类型：

```
ctx.messages = [
    Message(role="user",      content="任务描述",     msg_type="user_input"),      # 用户输入
    Message(role="assistant", content="回复文本",     msg_type="assistant_text"),   # LLM 文本回复
    Message(role="assistant", content="回复",         thinking="思考过程"),         # 带思考链的回复
    Message(role="user",      content="<tool_result>", msg_type="tool_result"),     # 工具执行结果
    Message(role="system",    content="压缩标记",     msg_type="system_marker"),    # 上下文压缩标记
]
```

### 压缩策略（Token 超限时）

配置（`okagent.yaml`）：
```yaml
context:
  max_tokens: 64000          # 总 token 阈值
  keep_recent_tokens: 32000  # 保留最近多少 token 不动
  max_compress_failures: 3   # 熔断器：连续失败 3 次后停止压缩
```

当 `ctx.messages` 估算 token 数超过 `max_tokens` 时触发压缩：

```
压缩前（超出阈值）
┌──────────────────────────────────┬──────────────────────────────┐
│ 旧轮次（边界之前）               │ 保留区（近 32000 token）     │
│                                  │                              │
│ think / tool_result →            │ user_input    → 保留原样     │
│   "[compressed]"   ← 内容替换    │ assistant_text → 保留原文    │
│                                  │ tool_call     → 保留原样     │
└──────────────────────────────────┴──────────────────────────────┘

压缩后插入 system_marker 标记，LLM 看到 [compressed] 占位但不知道原文。
```

### 落盘

| 触发时机 | 操作 |
|----------|------|
| 创建新会话 | `SessionManager.create_session()` → `save_session()` |
| 切换会话 | `SessionManager.switch_session()` → `save_current()` |
| 销毁会话 | `SessionManager.destroy_session()` → `save_session()` |
| 退出程序 | `main.py` finally 块 → `session_manager.save_current()` |

存储格式（`okagent_history/<session_id>.json`）：
```json
{
  "id": "f383122751cb",
  "created_at": "2026-06-28T01:00:00Z",
  "updated_at": "2026-06-28T01:15:00Z",
  "user_id": "default",
  "messages": [
    {
      "role": "user",
      "content": "在当前目录下写一个文件",
      "msg_type": "user_input",
      "turn": 1
    }
  ]
}
```

### 记忆能力总结

| 能力 | 状态 |
|------|------|
| 会话内全量历史 | 有（全量上下文窗口） |
| Token 超限压缩 | 有（旧内容 → `[compressed]` 占位） |
| 磁盘持久化 | 有（JSON 文件落盘） |

---

## 会话命令

| 命令 | 功能 |
|------|------|
| `/new` | 保存当前会话，创建新会话 |
| `/sessions` | 列出所有会话（标记活跃会话） |
| `/switch <id>` | 切换到指定会话 |
| `/destroy <id>` | 销毁非活跃会话 |
| `/sessions cleanup` | 清理空闲超 1 小时的内存会话 |
| `/plan` | 切换到 Plan 模式（仅暴露只读工具） |
| `/do` | 切换到 Do 模式（全部工具可用） |
| `/compress` | 手动触发上下文压缩 |
| `/exit` | 保存并退出 |

## 日志与追踪

- **运行日志**: `okagent_history/okagent.log`（RotatingFileHandler, 10MB × 7）
- **工具调用追踪**: `okagent_history/trace.jsonl`（每条记录包含 trace_id、参数、耗时、结果）
- 日志格式: `%(asctime)s | %(levelname)-5s | %(trace_id)s | %(name)s | %(message)s`

## 配置参考

```yaml
# okagent.yaml
protocol: "anthropic"             # 或 "openai"
model: "claude-sonnet-4-6"
base_url: "https://api.anthropic.com"
api_key: "your-api-key"
thinking_enabled: true
thinking_budget: 4000

context:
  max_tokens: 64000
  keep_recent_tokens: 32000
  max_compress_failures: 3
```

## 测试

```bash
pip install pytest pytest-asyncio
pytest tests/ -v        # 206 项测试
pytest tests/ -q        # 安静模式
```
