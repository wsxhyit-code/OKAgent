import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from okagent.types import Message, Session

HISTORY_DIR = Path("okagent_history")

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _session_path(session_id: str) -> Path:
    return HISTORY_DIR / f"{session_id}.json"


def list_sessions(user_id: str | None = None) -> list[dict]:
    if not HISTORY_DIR.exists():
        return []
    sessions = []
    for f in sorted(HISTORY_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if f.name.startswith("."):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError):
            logger.warning("Skipping unreadable session file: %s", f)
            continue

        file_user_id = data.get("user_id", "default")
        if user_id is not None and file_user_id != user_id:
            continue

        preview = ""
        messages = data.get("messages", [])
        for m in messages:
            if m.get("role") == "user":
                preview = m.get("content", "")[:60]
                break
        sessions.append({
            "id": data["id"],
            "created_at": data.get("created_at", ""),
            "updated_at": data.get("updated_at", ""),
            "preview": preview,
            "message_count": len(messages),
            "user_id": file_user_id,
        })
    return sessions


def load_session(session_id: str | None = None, user_id: str = "default") -> Session:
    if session_id is None:
        sessions = list_sessions(user_id=user_id)
        if not sessions:
            sid = uuid.uuid4().hex[:12]
            return Session(id=sid, created_at=_now(), updated_at=_now(), user_id=user_id)
        session_id = sessions[0]["id"]

    path = _session_path(session_id)
    if not path.exists():
        sid = uuid.uuid4().hex[:12]
        return Session(id=sid, created_at=_now(), updated_at=_now(), user_id=user_id)

    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    messages = [
        Message(
            role=m["role"],
            content=m["content"],
            thinking=m.get("thinking"),
            msg_type=m.get("msg_type"),
            turn=m.get("turn"),
        )
        for m in data.get("messages", [])
    ]

    return Session(
        id=data["id"],
        created_at=data.get("created_at", _now()),
        updated_at=data.get("updated_at", _now()),
        user_id=data.get("user_id", "default"),
        messages=messages,
    )


def save_session(session: Session) -> None:
    session.updated_at = _now()
    HISTORY_DIR.mkdir(exist_ok=True)

    data = {
        "id": session.id,
        "created_at": session.created_at,
        "updated_at": session.updated_at,
        "user_id": session.user_id,
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                **({"thinking": m.thinking} if m.thinking else {}),
                **({"msg_type": m.msg_type} if m.msg_type else {}),
                **({"turn": m.turn} if m.turn is not None else {}),
            }
            for m in session.messages
        ],
    }

    path = _session_path(session.id)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def delete_session(session_id: str) -> bool:
    path = _session_path(session_id)
    if path.exists():
        path.unlink()
        return True
    return False


def migrate_existing_sessions() -> int:
    """Add user_id='default' to any session files missing it. Returns count migrated."""
    if not HISTORY_DIR.exists():
        return 0
    migrated = 0
    for path in HISTORY_DIR.glob("*.json"):
        if path.name.startswith("."):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if "user_id" not in data:
                data["user_id"] = "default"
                path.write_text(
                    json.dumps(data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                migrated += 1
        except (json.JSONDecodeError, OSError):
            logger.warning("Could not read session file: %s", path)
    if migrated:
        logger.info("Migrated %d session file(s): added user_id='default'", migrated)
    return migrated
