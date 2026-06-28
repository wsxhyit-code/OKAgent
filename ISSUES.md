# 问题解决记录

基于 OKAgent 项目开发过程中提出的问题及解决方案。

---

## 1. 压缩阈值：从轮次改为 Token

**问题：** 上下文压缩触发条件原来是 10 轮，无法反映真实 token 消耗。

**解决：** `ContextConfig` 从 `max_turns` + `keep_recent_turns` 改为 `max_tokens=64000` + `keep_recent_tokens=32000`。压缩边界查找函数 `_find_boundary` 重写为 `_find_token_boundary`，从消息列表尾部向前累加 token 估算值确定切分点。

**涉及文件：** `context.py`, `config.py`, `types.py`, `tui.py`

---

## 2. TUI 崩溃：AttributeError on stats.max_turns

**问题：** 压缩阈值改造后，`tui.py` 里 `_status_text()` 仍引用已删除的 `stats.max_turns`，启动即崩溃。

**解决：** `tui.py:400` 的 `stats.max_turns` → `stats.max_tokens`。

**教训：** 重命名字段时需全文搜索引用点。

---

## 3. TUI 状态栏 Tok 行重复显示

**问题：** 状态栏显示两条 Tok 信息。

**解决：** `tui.py` 中相邻两行都打印了 Tok 统计，删除重复的一行。

---

## 4. 会话隔离：共享引用导致消息互相污染

**问题：** `ContextManager` 和 `ChatManager.session.messages` 共享同一个 list 引用，`compress()` 的 `self.messages[:] = new` 直接修改了 `Session.messages`，导致多个会话间消息互串。

**解决：** 
- `ContextManager` 构造时接收 `list(session.messages)` 副本，不再是共享引用
- `SessionManager.save_current()` 是唯一将 ctx 消息写回 session 的路径：`session.messages = list(ctx.messages)`
- 新增 `SessionManager` 作为会话唯一所有者

**涉及文件：** `session_manager.py`（新文件）, `session.py`, `context.py`, `chat.py`, `agent.py`, `tui.py`

---

## 5. Session 创建报错：缺少 created_at / updated_at

**问题：** `SessionManager.create_session()` 中 `Session(id=..., user_id=...)` 缺少必填的 `created_at` 和 `updated_at` 字段。

**解决：** 从 `session.py` 导入 `_now` 函数，创建时填充时间戳。

---

## 6. Exception / Trace / Logging 体系缺失

**问题：** 项目没有结构化异常处理、工具调用链路追踪、全局日志系统。

**解决：**
- `errors.py` — 5 层异常体系（AppError → SessionError / ContextError / ProviderError / ToolError / ConfigError），`format_for_llm()` 剥离调用栈后给 LLM
- `trace.py` — `TraceStore`（内存 + JSONL 持久化）、`TraceFilter`（ContextVar → LogRecord）、`TraceRecord` 数据类
- `main.py` — `RotatingFileHandler`（10MB × 7 备份）+ `TraceFilter` 注入
- 9 个工具全部补上参数校验（空值 / null 字节 / 负值 / 路径穿越）+ logger 调用
- Provider 层错误全部包 `ProviderError`
- Context 压缩失败包 `ContextError`

**涉及文件：** `errors.py`（新）, `trace.py`（新）, `main.py`, `chat.py`, `agent.py`, `context.py`, `tools/*.py`, `provider/*.py`

---

## 7. TUI：日志输出窜入对话框

**问题：** 每发一条消息，终端就出现类似 `2026-06-28 09:29:06 | INFO | - | httpx | HTTP Request: POST ...` 的日志行，混在 TUI 界面里。

**根因：** `main.py` 的 `_setup_logging()` 配置了 `StreamHandler(sys.stderr)`，`httpx` 库的 INFO 日志通过 stderr 直接打印到终端。

**解决：** 移除 stderr handler，日志只写文件 `okagent_history/okagent.log`。

**涉及文件：** `main.py`

---

## 8. TUI：对话框与输入框视觉混在一起

**问题：** 聊天输出区和输入框之间只有一条灰暗细线分隔，长文本换行后视觉上跟输入区连成一片，数据看起来窜进了对话框。

**解决：**
- 在聊天区和输入区之间加空白行 + `─── Input ──` 青色标签行 + 黄色分隔线
- 输出窗口改为 `focusable=False`，防止焦点意外跳转

**涉及文件：** `tui.py`

---

## 9. 测试残留污染会话目录

**问题：** 运行测试后 `okagent_history/` 出现 38 个空消息会话（UUID hex ID），启动时列表爆炸。

**根因：** `test_session.py` 和 `test_session_manager.py` 直接往真实 `okagent_history/` 写 session JSON 文件，没有用临时目录隔离。

**解决：**
- 手动清理 38 个测试残留会话
- `conftest.py` 新增 `isolated_history_dir` fixture，用 `monkeypatch` 将 `HISTORY_DIR` 重定向到临时目录，测试结束自动删除
- `test_session.py` 和 `test_session_manager.py` 全部测试类注入该 fixture

**涉及文件：** `tests/conftest.py`, `tests/test_session.py`, `tests/test_session_manager.py`

---

## 10. Edit 工具 Logger 注入失败

**问题：** 给 `edit_file.py` 添加 logger 调用时，edit 操作的 old_string 未能精确匹配文件内容，替换失败。

**解决：** 重新读取文件，逐段精确匹配后再执行替换。最终 4 处路径（not-found / multi-match / success / PermissionError）全部注入 logger。

---

## 11. 测试套件从零构建

**问题：** 项目没有测试基础设施。

**解决：**
- `pyproject.toml` 添加 `pytest` + `pytest-asyncio` 依赖和 `[tool.pytest.ini_options]`
- 新建 `tests/` 目录，9 个测试文件 `test_*.py` + `conftest.py`
- 206 项测试覆盖：types / errors / trace / context / tools / param validation / session / session manager / providers

---

## 汇总

| # | 问题 | 类别 | 严重程度 |
|---|------|------|----------|
| 1 | 压缩阈值轮次 → Token | 设计改进 | 中 |
| 2 | TUI 崩溃 max_turns 引用 | Bug | 高 |
| 3 | 状态栏 Tok 行重复 | Bug | 低 |
| 4 | 会话消息共享引用污染 | 架构缺陷 | 高 |
| 5 | Session 创建缺少必填字段 | Bug | 高 |
| 6 | 异常 / Trace / Logging 体系缺失 | 基础设施缺失 | 高 |
| 7 | 日志窜入 TUI 界面 | Bug | 中 |
| 8 | 对话框输入框视觉混淆 | 体验 | 低 |
| 9 | 测试残留污染会话目录 | 测试缺陷 | 中 |
| 10 | Edit 工具字符串匹配失败 | 操作失误 | 低 |
| 11 | 零测试 | 基础设施缺失 | 高 |
