# OKAgent Tool Calling Checklist

> 每一项通过运行代码或观察行为来验证，聚焦系统行为。

## 实现完整性

- [ ] T1: StreamEvent 支持新 type（验证：`StreamEvent(type="tool_use_start", content="{}")` 无报错）
- [ ] T2: BaseTool 不可实例化（验证：`BaseTool()` 抛 TypeError）
- [ ] T3: Calculator 安全求值（验证：`3+5*2`→13, `sqrt(16)`→4, `import os`→error, `__import__('os')`→error）
- [ ] T4: Search 模拟搜索（验证：`search("Python")`→预设结果, `search("xyzabc")`→空结果）
- [ ] T5: ReadDocs 路径安全 + 后缀白名单（验证：正常文件→内容, `../etc/passwd`→拒绝, .exe→拒绝）
- [ ] T6: ToolRegistry 注册/查找/导出（验证：`default_registry.get("calculator")`, `export_for_llm()` 返回 3 条含 name/description/input_schema）
- [ ] T7: Provider 接口签名扩展（验证：导入 BaseProvider/OpenAIProvider，新签名兼容）
- [ ] T8: Anthropic SSE tool_use 解析（验证：mock 含 tool_use 的 SSE 流 → 正确 yield tool_use_start/input_delta/done）
- [ ] T9: ChatManager tool_use 编排（验证：mock tool_use → 执行工具 → session 含 assistant+tool_result 消息）
- [ ] T10: TUI 工具调用渲染（验证：触发工具 → 屏上显示 `[调用工具: xxx]` → `[结果: xxx]`，颜色正确）

## spec 验收标准覆盖

- [ ] AC1: 新工具只需继承 BaseTool（验证：写一个最小工具，4 个成员 + 1 行注册，统计改动文件数 ≤ 2）
- [ ] AC2: calculator 集成（验证：真实 API，问「12345 × 67890」，模型调 calculator，结果 838102050）
- [ ] AC3: read_docs 集成（验证：真实 API，问「读 okagent.yaml」，模型调 read_docs，返回文件内容）
- [ ] AC4: export_for_llm 格式（验证：输出列表符合 Anthropic tool_use 规范——name/description/input_schema 三字段）
- [ ] AC5: 混合输出分离（验证：mock 含 text_delta + tool_use 的 SSE → text 正常流式显示，tool_use 参数独立收集不混入文本）
- [ ] AC6: calculator 防注入（验证：`import os`/`__import__('os')`/`open('/etc/passwd')` → 全部返回 error）
- [ ] AC7: read_docs 路径越界（验证：`../../../etc/passwd` → 拒绝，错误信息含"越界"或"不在允许范围"）
- [ ] AC8: 30s 超时（验证：mock 工具 sleep 35s → 30s 后返回超时 ToolResult.error）
- [ ] AC9: tool_result 回写 history（验证：模型调工具后 session.messages 末尾为 assistant(tool_calls) + user(tool_result)）
- [ ] AC10: 多 tool_use 只取第一个（验证：mock 两个 tool_use block → 只执行第一个，第二个有 warning）
- [ ] AC11: TUI 工具调用展示（验证：工具名青蓝、参数灰、结果绿、错误红）
- [ ] AC12: TUI 不卡死（验证：工具 sleep 5 秒期间，按 Tab 可切换 thinking 面板）
- [ ] AC13: 向后兼容（验证：tools=[] 或不传 → 纯对话行为不变，已有测试通过）
- [ ] AC14: 网络错误不崩溃（验证：工具内抛异常 → ToolResult.error，不崩溃）

## 集成

- [ ] ChatManager → ToolRegistry 正确路由（验证：mock tool_use name="calculator" → ChatManager 调 registry.get("calculator")）
- [ ] Anthropic API 请求体含 tools 字段（验证：抓包或 mock 确认 POST body 含 `"tools": [...]`）
- [ ] tool_result 消息格式符合 Anthropic 规范（验证：下次 API 请求中 history 含正确的 tool_result content block）
- [ ] TUI 事件循环与工具异步执行不冲突（验证：工具 sleep 期间 UI 可操作）

## 编译与测试

- [ ] `python -c "import okagent"` 无错误
- [ ] 所有 mock 测试通过（Calculator AST、ReadDocs 路径、SSE 解析、ChatManager 编排）
- [ ] 原有纯对话功能回归通过

## 端到端场景

- [ ] 场景 1：计算器工具全流程
  1. 启动 OKAgent（anthropic 协议，thinking 关闭）
  2. 输入「请帮我计算 12345 × 67890 + 100」
  3. TUI 显示 `[调用工具: calculator]`（青蓝色）
  4. TUI 显示参数摘要
  5. TUI 显示 `[结果: 838102150]`（绿色）
  6. 本轮结束，输入提示符重新出现
  7. 下一轮输入「这个结果除以 2」
  8. 模型能引用上一轮的计算结果

- [ ] 场景 2：read_docs 全流程
  1. 在 CWD 放一个 test_doc.md
  2. 输入「帮我读一下 test_doc.md 的内容」
  3. 模型调 read_docs
  4. TUI 展示文件内容（或摘要）
  5. 输入「尝试读 ../outside.txt」
  6. 模型调 read_docs → 路径越界 → TUI 显示红色错误
  7. 模型在回复中提及读取失败的原因

- [ ] 场景 3：纯文本绕过工具
  1. 输入「你好，请介绍一下你自己」
  2. 模型不调任何工具，直接流式返回文本
  3. 行为与加 tool calling 之前完全一致

- [ ] 场景 4：工具执行异常恢复
  1. Calculator 传非法表达式「abc + 123」
  2. 返回 ToolResult.error
  3. TUI 红色显示错误
  4. 下一轮用户说「换个合法表达式试试 1+1」
  5. 正常执行，显示结果
