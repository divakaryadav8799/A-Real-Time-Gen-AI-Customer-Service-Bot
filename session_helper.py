"""Local per-browser chat-session persistence and expiry helpers."""

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_FOLDER = Path(__file__).parent
SESSION_DATABASE = PROJECT_FOLDER / "data" / "chat_sessions.sqlite3"
CONFIG_FILE = PROJECT_FOLDER / "chat_session_config.json"
DEFAULT_CONFIG = {
    "inactivity_minutes": 30,
    "resume_hours": 24,
    "language_confidence_threshold": 0.50,
    "intent_confidence_threshold": 0.50,
    "supported_languages": ["English", "Hindi", "Spanish", "French"],
}


def load_chat_config():
    """Load configurable language thresholds and session time limits."""
    config = dict(DEFAULT_CONFIG)
    try:
        with CONFIG_FILE.open("r", encoding="utf-8") as file:
            saved = json.load(file)
        config.update(saved)
    except (OSError, json.JSONDecodeError):
        pass

    for key, minimum in (("inactivity_minutes", 1), ("resume_hours", 1)):
        try:
            config[key] = max(minimum, int(config[key]))
        except (TypeError, ValueError):
            config[key] = DEFAULT_CONFIG[key]

    for key in ("language_confidence_threshold", "intent_confidence_threshold"):
        try:
            config[key] = min(1.0, max(0.0, float(config[key])))
        except (TypeError, ValueError):
            config[key] = DEFAULT_CONFIG[key]

    languages = config.get("supported_languages")
    if not isinstance(languages, list) or not languages:
        config["supported_languages"] = list(DEFAULT_CONFIG["supported_languages"])
    else:
        config["supported_languages"] = [str(language) for language in languages]
    return config


def initialize_session_store():
    SESSION_DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(SESSION_DATABASE) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions (
                session_id TEXT PRIMARY KEY,
                updated_at TEXT NOT NULL,
                last_language TEXT,
                summary TEXT,
                messages_json TEXT NOT NULL
            )
            """
        )
        connection.commit()


def cleanup_expired_chat_sessions(max_age_hours=24):
    """Delete persisted chats older than the configured retention window."""
    try:
        max_age_hours = max(1, int(max_age_hours))
    except (TypeError, ValueError):
        max_age_hours = 24
    cutoff = datetime.now() - timedelta(hours=max_age_hours)
    initialize_session_store()
    with sqlite3.connect(SESSION_DATABASE) as connection:
        cursor = connection.execute(
            "DELETE FROM chat_sessions WHERE updated_at < ?",
            (cutoff.isoformat(timespec="seconds"),),
        )
        connection.commit()
        return cursor.rowcount


def _safe_messages(messages):
    """Persist only conversation fields needed for display and follow-up context."""
    cleaned = []
    for message in messages[-40:]:
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        item = {
            "role": role,
            "content": str(message.get("content", ""))[:5000],
            "sources": [],
        }
        for key in ("created_at", "resolved"):
            if key in message and isinstance(message[key], (str, bool)):
                item[key] = message[key]
        triage = message.get("triage")
        if isinstance(triage, dict):
            item["triage"] = {
                key: triage[key]
                for key in (
                    "sentiment", "confidence_score", "language",
                    "language_confidence", "intent", "intent_confidence",
                    "risk_level", "needs_human", "reason",
                    "negative_message_count",
                )
                if key in triage and isinstance(triage[key], (str, int, float, bool, type(None)))
            }
        for source in message.get("sources", [])[:3]:
            if not isinstance(source, dict):
                continue
            item["sources"].append({
                key: source.get(key)
                for key in ("policy_id", "title", "section", "source_name", "chunk", "policy_text", "version", "region", "effective_date", "expiry_date")
                if key in source
            })
        if message.get("contact_number"):
            item["contact_number"] = str(message["contact_number"])
        if message.get("offer_handoff"):
            item["offer_handoff"] = True
        if message.get("feedback_enabled"):
            item["feedback_enabled"] = True
        cleaned.append(item)
    return cleaned


def build_conversation_summary(messages):
    """Create a small deterministic summary from the recent chat, without an LLM."""
    user_turns = [
        str(message.get("content", "")).strip().replace("\n", " ")
        for message in messages
        if message.get("role") == "user" and str(message.get("content", "")).strip()
    ][-4:]
    if not user_turns:
        return "No earlier customer questions to restore."
    return "Recent customer questions: " + " | ".join(turn[:180] for turn in user_turns)


def session_phase(updated_at, now, config):
    """Classify a session using the configured idle and retention limits."""
    elapsed = max(timedelta(0), now - updated_at)
    if elapsed >= timedelta(hours=config["resume_hours"]):
        return "expired"
    if elapsed >= timedelta(minutes=config["inactivity_minutes"]):
        return "resume"
    return "active"


def load_chat_session(session_id):
    initialize_session_store()
    with sqlite3.connect(SESSION_DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT updated_at, last_language, summary, messages_json "
            "FROM chat_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if not row:
        return None
    try:
        messages = json.loads(row["messages_json"])
        updated_at = datetime.fromisoformat(row["updated_at"])
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return {
        "updated_at": updated_at,
        "last_language": row["last_language"],
        "summary": row["summary"] or build_conversation_summary(messages),
        "messages": messages if isinstance(messages, list) else [],
    }


def delete_chat_session(session_id):
    """Remove a cleared or expired local chat record."""
    initialize_session_store()
    with sqlite3.connect(SESSION_DATABASE) as connection:
        connection.execute(
            "DELETE FROM chat_sessions WHERE session_id = ?",
            (session_id,),
        )
        connection.commit()


def save_chat_session(session_id, messages, last_language, activity_at=None):
    initialize_session_store()
    safe_messages = _safe_messages(messages)
    if not safe_messages:
        return
    activity_at = activity_at or datetime.now()
    summary = build_conversation_summary(safe_messages)
    with sqlite3.connect(SESSION_DATABASE) as connection:
        connection.execute(
            """
            INSERT INTO chat_sessions (session_id, updated_at, last_language, summary, messages_json)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                updated_at = excluded.updated_at,
                last_language = excluded.last_language,
                summary = excluded.summary,
                messages_json = excluded.messages_json
            """,
            (
                session_id,
                activity_at.isoformat(timespec="seconds"),
                last_language or "English",
                summary,
                json.dumps(safe_messages, ensure_ascii=False),
            ),
        )
        connection.commit()
