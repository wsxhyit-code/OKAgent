import logging
import logging.handlers
import sys
from pathlib import Path

from okagent.agent import AgentLoop, AgentLoopConfig
from okagent.config import load_config
from okagent.chat import ChatManager
from okagent.session_manager import SessionManager
from okagent.session import HISTORY_DIR
from okagent.trace import TraceStore, TraceFilter
from okagent.tui import run_tui


def _setup_logging() -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    log_path = HISTORY_DIR / "okagent.log"

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-5s | %(trace_id)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        str(log_path), maxBytes=10 * 1024 * 1024, backupCount=7, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    file_handler.addFilter(TraceFilter())

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(file_handler)


def main() -> None:
    _setup_logging()
    config = load_config()
    session_manager = SessionManager(config)
    trace_store = TraceStore()
    chat_manager = ChatManager(config, session_manager, trace_store)
    agent_loop = AgentLoop(chat_manager, AgentLoopConfig())

    sessions = session_manager.list_sessions()

    if sessions:
        print("Previous sessions found:")
        print("  [0] Start a new session")
        for i, s in enumerate(sessions, 1):
            active_mark = " ← ACTIVE" if s.get("is_active") else ""
            preview = s["preview"][:60] if s["preview"] else "(empty)"
            print(f"  [{i}] {s['id'][:8]} — {s['message_count']} msgs — {preview}{active_mark}")

        while True:
            try:
                choice = input("\nChoose a session (or Enter for new): ").strip()
                if not choice or choice == "0":
                    session_manager.create_session()
                    break
                idx = int(choice)
                if 1 <= idx <= len(sessions):
                    session_manager.load_initial_session(sessions[idx - 1]["id"])
                    print(f"Resumed session {sessions[idx - 1]['id'][:8]}")
                    break
                print(f"Enter 0–{len(sessions)}")
            except ValueError:
                print("Enter a number or press Enter")
            except KeyboardInterrupt:
                print()
                sys.exit(0)
    else:
        session_manager.create_session()
        print("No previous sessions. Starting a new one.")

    try:
        run_tui(chat_manager, agent_loop)
    finally:
        session_manager.save_current()


if __name__ == "__main__":
    main()
