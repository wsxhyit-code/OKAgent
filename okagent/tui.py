import asyncio
import json

from prompt_toolkit import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import (
    HSplit,
    Layout,
    VSplit,
    Window,
    WindowAlign,
)
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.styles import Style

from okagent.agent import AgentLoop, StopReason
from okagent.chat import ChatManager

WELCOME = r"""
  ╔══════════════════════════════════════╗
  ║           OKAgent v0.1.0             ║
  ║    Terminal AI Chat Assistant        ║
  ╚══════════════════════════════════════╝

  Type your message and press Enter to send.
  /exit — quit     /new — new session
  Ctrl+J — insert newline    PgUp/PgDn — scroll
"""

STYLE = Style.from_dict({
    "output-area": "fg:white",
    "thinking.collapsed": "fg:ansicyan italic",
    "thinking.expanded": "fg:ansimagenta",
    "error": "fg:ansired bold",
    "command": "fg:ansiyellow",
    "welcome": "fg:ansigreen",
    "separator": "fg:ansiyellow",
    "status": "fg:ansibrightblack",
    "prompt": "fg:ansiyellow bold",
    "section-label": "fg:ansicyan bold",
    "tool_name": "fg:ansicyan bold",
    "tool_result": "fg:ansigreen",
    "tool_error": "fg:ansired",
})


class ChatOutput:
    def __init__(self):
        self.buffer = Buffer(read_only=False)
        self._lines: list[str] = [WELCOME]
        self._rebuild()

    def append(self, text: str):
        self._lines.append(text)
        self._rebuild()

    def replace_last(self, text: str):
        if self._lines:
            self._lines[-1] = text
        self._rebuild()

    def _rebuild(self):
        self.buffer.text = "".join(self._lines)
        # Auto-scroll: put cursor at end
        self.buffer.cursor_position = len(self.buffer.text)

    def clear(self):
        self._lines = [WELCOME]
        self._rebuild()


class ThinkingPanel:
    def __init__(self):
        self.lines: list[str] = []
        self.visible = False

    def append(self, text: str):
        self.lines.append(text)

    def toggle(self):
        self.visible = not self.visible

    def clear(self):
        self.lines.clear()
        self.visible = False

    def render(self) -> str:
        if not self.lines:
            return ""
        content = "".join(self.lines)
        token_est = len(content.split())
        if self.visible:
            return f"── Thinking (~{token_est} tokens) ──\n{content}\n── End ──"
        return f"[Thinking: ~{token_est} tokens, Tab to expand]"


class TUIController:
    def __init__(self, chat_manager: ChatManager, agent_loop: AgentLoop | None = None):
        self.chat = chat_manager
        self.agent = agent_loop
        self.output = ChatOutput()
        self.thinking_panel = ThinkingPanel()
        self.sending = False
        self._app: Application | None = None

    def set_app(self, app: Application):
        self._app = app

    def exit(self):
        if self._app:
            self._app.exit()

    def invalidate(self):
        if self._app:
            self._app.invalidate()

    async def send_message(self, text: str):
        if self.sending:
            return
        if self.agent is None:
            await self._send_legacy(text)
            return

        self.sending = True
        self.output.append(f"\nYou: {text}\n")
        self.output.append("")
        self.thinking_panel.clear()

        current_text = ""
        placeholder_idx = len(self.output._lines) - 1

        try:
            async for event in self.agent.run(text):
                if event.type == "text_delta":
                    current_text += event.content
                    self.output._lines[placeholder_idx] = current_text
                    self.output._rebuild()
                    self.invalidate()
                elif event.type == "thinking_delta":
                    self.thinking_panel.append(event.content)
                    self.invalidate()
                elif event.type == "loop_iteration":
                    try:
                        info = json.loads(event.content)
                        self.output.append(
                            f"\n[Iteration {info.get('iteration', '?')}/{self.agent.config.max_iterations}]"
                        )
                    except json.JSONDecodeError:
                        pass
                    self.invalidate()
                elif event.type == "token_usage":
                    try:
                        info = json.loads(event.content)
                        self.output.append(
                            f"\n[Tokens: {info.get('input_tokens', '?')} in "
                            f"/ {info.get('output_tokens', '?')} out]"
                        )
                    except json.JSONDecodeError:
                        pass
                    self.invalidate()
                elif event.type == "context_compressed":
                    try:
                        info = json.loads(event.content)
                        self.output.append(
                            f"\n[Context: {info.get('summary', '?')}]\n"
                        )
                    except json.JSONDecodeError:
                        pass
                    self.invalidate()
                elif event.type == "user_cancelled":
                    self.output.append("\n[Cancelled]\n")
                    self.invalidate()
                elif event.type == "error":
                    self.output.append(f"\n[Error] {event.content}\n")
                    self.invalidate()
                elif event.type == "done":
                    reason = event.content
                    if reason == StopReason.MAX_ITERATIONS.value:
                        self.output.append("\n[Stopped: reached max iterations]\n")
                    elif reason == StopReason.UNKNOWN_TOOLS.value:
                        self.output.append("\n[Stopped: consecutive unknown tools]\n")
                    self.invalidate()
        except Exception as exc:
            self.output.append(f"\n[Error] {exc}\n")
            self.invalidate()
        finally:
            self.sending = False
            self.invalidate()

    async def _send_legacy(self, text: str):
        """Fallback: use ChatManager.handle_input when no AgentLoop."""
        self.sending = True
        self.output.append(f"\nYou: {text}\n")
        self.output.append("")
        self.thinking_panel.clear()

        current_text = ""
        placeholder_idx = len(self.output._lines) - 1

        try:
            async for event in self.chat.handle_input(text):
                if event.type == "text_delta":
                    current_text += event.content
                    self.output._lines[placeholder_idx] = current_text
                    self.output._rebuild()
                    self.invalidate()
                elif event.type == "thinking_delta":
                    self.thinking_panel.append(event.content)
                    self.invalidate()
                elif event.type == "context_compressed":
                    try:
                        info = json.loads(event.content)
                        self.output.append(
                            f"\n[Context: {info.get('summary', '?')}]\n"
                        )
                    except json.JSONDecodeError:
                        pass
                    self.invalidate()
                elif event.type == "progress":
                    self.output.append(f"\n[{event.content}]\n")
                    self.invalidate()
                elif event.type == "error":
                    self.output.append(f"\n[Error] {event.content}\n")
                    self.invalidate()
        except Exception as exc:
            self.output.append(f"\n[Error] {exc}\n")
            self.invalidate()
        finally:
            self.sending = False
            self.invalidate()

    def new_session(self):
        self.chat.session_manager.save_current()
        self.chat.session_manager.create_session()
        self.output.clear()
        self.thinking_panel.clear()
        self.invalidate()


async def _handle_compress(controller):
    controller.output.append("\n[Compressing...]\n")
    controller.invalidate()
    try:
        result = await controller.chat.ctx.compress_manual()
        controller.output.append(f"\n{result.summary}\n")
    except Exception as exc:
        controller.output.append(f"\n[Compress error: {exc}]\n")
    controller.invalidate()


def run_tui(chat_manager: ChatManager, agent_loop: AgentLoop | None = None) -> None:
    controller = TUIController(chat_manager, agent_loop)

    kb = KeyBindings()

    def _input_buf(app):
        return app.layout.get_buffer_by_name("input")

    @kb.add("enter", filter=Condition(lambda: not controller.sending))
    def _(event):
        buf = _input_buf(event.app)
        if buf is None:
            return
        text = buf.text.strip()
        if not text:
            return
        buf.text = ""

        if text == "/exit":
            controller.exit()
            return
        if text == "/new":
            controller.new_session()
            return
        if text == "/plan":
            if controller.agent:
                controller.agent.plan_mode = True
            controller.output.append("\n[Mode: Plan (read-only tools)]\n")
            controller.invalidate()
            return
        if text == "/do":
            if controller.agent:
                controller.agent.plan_mode = False
            controller.output.append("\n[Mode: Do (all tools)]\n")
            controller.invalidate()
            return
        if text == "/compress":
            try:
                _ = controller.chat.ctx
                loop = asyncio.get_event_loop()
                loop.create_task(_handle_compress(controller))
            except RuntimeError:
                controller.output.append("\n[No active session]\n")
                controller.invalidate()
            return

        if text == "/sessions":
            sessions = controller.chat.session_manager.list_sessions()
            lines = ["\n── Sessions ──"]
            for s in sessions:
                active_mark = "  ← ACTIVE" if s.get("is_active") else ""
                preview = s.get("preview", "(empty)")[:50]
                lines.append(
                    f"  {s['id'][:12]}  {s['message_count']} msgs  "
                    f"\"{preview}\"{active_mark}"
                )
            lines.append("  Use /switch <id>  |  /destroy <id>")
            controller.output.append("\n".join(lines) + "\n")
            controller.invalidate()
            return

        if text.startswith("/switch "):
            sid = text[8:].strip()
            success = controller.chat.session_manager.switch_session(sid)
            if success:
                controller.output.clear()
                controller.thinking_panel.clear()
                controller.output.append(f"\nSwitched to session {sid[:12]}\n")
            else:
                controller.output.append(f"\nSession not found: {sid[:12]}\n")
            controller.invalidate()
            return

        if text.startswith("/destroy "):
            sid = text[9:].strip()
            if sid == controller.chat.session_manager.active_id:
                controller.output.append("\nCannot destroy active session. Use /new first.\n")
            else:
                success = controller.chat.session_manager.destroy_session(sid)
                if success:
                    controller.output.append(f"\nDestroyed session {sid[:12]}\n")
                else:
                    controller.output.append(f"\nSession not found: {sid[:12]}\n")
            controller.invalidate()
            return

        if text == "/sessions cleanup":
            count = controller.chat.session_manager.destroy_idle_sessions()
            controller.output.append(f"\nCleaned up {count} idle session(s)\n")
            controller.invalidate()
            return

        loop = asyncio.get_event_loop()
        loop.create_task(controller.send_message(text))

    @kb.add("c-d")
    def _(event):
        controller.exit()

    @kb.add("c-c")
    def _(event):
        if controller.sending and controller.agent:
            controller.agent.cancel()
        else:
            controller.exit()

    @kb.add("tab")
    def _(event):
        controller.thinking_panel.toggle()

    @kb.add("c-j")
    def _(event):
        buf = _input_buf(event.app)
        if buf:
            buf.insert_text("\n")

    def _scroll_up(buf, lines=1):
        for _ in range(lines):
            if buf.cursor_position > 0:
                prev = buf.text.rfind("\n", 0, buf.cursor_position)
                if prev == -1:
                    buf.cursor_position = 0
                    break
                prev2 = buf.text.rfind("\n", 0, prev)
                buf.cursor_position = prev2 + 1 if prev2 >= 0 else 0

    def _scroll_down(buf, lines=1):
        for _ in range(lines):
            nl = buf.text.find("\n", buf.cursor_position)
            if nl == -1:
                buf.cursor_position = len(buf.text)
                break
            buf.cursor_position = nl + 1

    @kb.add("pageup")
    def _(event):
        _scroll_up(controller.output.buffer, 10)
        event.app.invalidate()

    @kb.add("pagedown")
    def _(event):
        _scroll_down(controller.output.buffer, 10)
        event.app.invalidate()

    @kb.add("up")
    def _(event):
        _scroll_up(controller.output.buffer, 1)
        event.app.invalidate()

    @kb.add("down")
    def _(event):
        _scroll_down(controller.output.buffer, 1)
        event.app.invalidate()

    # ── Layout ──
    output_window = Window(
        content=BufferControl(
            buffer=controller.output.buffer,
            focusable=False,
        ),
        wrap_lines=True,
        always_hide_cursor=True,
        height=Dimension(min=1),
        dont_extend_height=False,
    )
    # Store ref for scroll focus
    controller._last_output_window = output_window

    thinking_window = Window(
        content=FormattedTextControl(
            text=lambda: controller.thinking_panel.render(),
            style="class:thinking.collapsed",
        ),
        wrap_lines=True,
        always_hide_cursor=True,
        height=Dimension(preferred=0, max=10),
    )

    input_buffer = Buffer(name="input", multiline=False)
    input_window = Window(
        content=BufferControl(buffer=input_buffer),
        height=3,
        wrap_lines=True,
    )

    def _status_text():
        parts = [
            ("class:status",
             f" OKAgent | {chat_manager.config.protocol}/{chat_manager.config.model}"
             f" | Mode: {'Plan' if (controller.agent and controller.agent.plan_mode) else 'Run'}"),
        ]
        try:
            ctx = controller.chat.ctx
            stats = ctx.get_stats()
            breaker = " [CB OPEN]" if stats.circuit_breaker_open else ""
            parts.append((
                "class:status",
                f" | T:{stats.total_turns} | Tok:~{stats.estimated_tokens}/{stats.max_tokens}{breaker}"
            ))
        except RuntimeError:
            pass
        parts.append((
            "class:status",
            f" | Sess: {controller.chat.session_manager.active_id[:8] if controller.chat.session_manager.active_id else '?'}"
            f" ({controller.chat.session_manager.get_active_count()} in mem)"
            f" | /plan /do /compress /sessions /new | Enter: send | Ctrl+C: cancel",
        ))
        return parts

    status_bar = FormattedTextControl(text=_status_text)

    root_container = HSplit([
        output_window,
        thinking_window,
        Window(height=1, char=" "),
        Window(
            content=FormattedTextControl(
                [("class:section-label", "─── Input ───────────────────────────────────────")]
            ),
            height=1,
            align=WindowAlign.LEFT,
        ),
        Window(height=1, char="─", style="class:separator"),
        Window(
            content=FormattedTextControl([("class:prompt", " > ")]),
            height=1,
            align=WindowAlign.LEFT,
        ),
        input_window,
        Window(content=status_bar, height=1, align=WindowAlign.LEFT),
    ])

    layout = Layout(root_container, focused_element=input_window)

    app = Application(
        layout=layout,
        key_bindings=kb,
        style=STYLE,
        full_screen=True,
        mouse_support=False,
    )

    controller.set_app(app)
    app.run()
