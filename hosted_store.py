"""Hosted demo session and request queue storage."""
import base64
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

STORE = Path(__file__).resolve().parent / "data" / "hosted_sessions.sqlite3"


def _connection():
    STORE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(STORE)
    connection.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, updated TEXT, content TEXT)")
    connection.execute("CREATE TABLE IF NOT EXISTS inbox (id INTEGER PRIMARY KEY AUTOINCREMENT, source_key TEXT UNIQUE NOT NULL, content TEXT NOT NULL)")
    return connection


def _encode(value):
    if isinstance(value, bytes):
        return {"__bytes__": base64.b64encode(value).decode("ascii")}
    raise TypeError("Unsupported session value")


def _decode(value):
    if set(value) == {"__bytes__"}:
        return base64.b64decode(value["__bytes__"])
    return value


def load_session(session_id, hours=24):
    with _connection() as connection:
        cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
        connection.execute("DELETE FROM sessions WHERE updated < ?", (cutoff,))
        row = connection.execute("SELECT updated, content FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        return None
    return datetime.fromisoformat(row[0]), json.loads(row[1], object_hook=_decode)


def save_session(session_id, content, updated):
    with _connection() as connection:
        connection.execute("INSERT OR REPLACE INTO sessions (id, updated, content) VALUES (?, ?, ?)", (session_id, updated.isoformat(), json.dumps(content, default=_encode)))


def delete_session(session_id):
    with _connection() as connection:
        connection.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def queue_ticket(session_id, ticket):
    """Queue a workflow summary once per request."""
    source_key = f"{session_id}:{ticket['id']}"
    summary = {key: ticket.get(key) for key in ("priority", "status", "due", "created_at", "agent")}
    with _connection() as connection:
        connection.execute("INSERT OR IGNORE INTO inbox (source_key, content) VALUES (?, ?)", (source_key, json.dumps(summary)))
        row = connection.execute("SELECT id FROM inbox WHERE source_key = ?", (source_key,)).fetchone()
    return row[0]


def inbox_tickets():
    with _connection() as connection:
        rows = connection.execute("SELECT id, content FROM inbox ORDER BY id DESC").fetchall()
    return [dict(json.loads(content), id=ticket_id) for ticket_id, content in rows]


def update_inbox_ticket(ticket):
    with _connection() as connection:
        connection.execute("UPDATE inbox SET content = ? WHERE id = ?", (json.dumps(ticket), ticket["id"]))
"""Session-scoped persistence for the hosted demonstration."""
import base64
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
STORE = Path(__file__).resolve().parent / "data" / "hosted_sessions.sqlite3"
def _connection():
    STORE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(STORE)
    connection.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, updated TEXT, content TEXT)")
    return connection
def _encode(value):
    if isinstance(value, bytes):
        return {"__bytes__": base64.b64encode(value).decode("ascii")}
    raise TypeError("Unsupported session value")
def _decode(value):
    if set(value) == {"__bytes__"}:
        return base64.b64decode(value["__bytes__"])
    return value
def load_session(session_id, hours=24):
    with _connection() as connection:
        cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
        connection.execute("DELETE FROM sessions WHERE updated < ?", (cutoff,))
        row = connection.execute("SELECT updated, content FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        return None
    return datetime.fromisoformat(row[0]), json.loads(row[1], object_hook=_decode)
def save_session(session_id, content, updated):
    with _connection() as connection:
        connection.execute("INSERT OR REPLACE INTO sessions (id, updated, content) VALUES (?, ?, ?)", (session_id, updated.isoformat(), json.dumps(content, default=_encode)))
def delete_session(session_id):
    with _connection() as connection:
        connection.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def queue_ticket(session_id, ticket):
    source_key = f"{session_id}:{ticket['id']}"
    summary = {key: ticket.get(key) for key in ("priority", "status", "due", "created_at", "agent")}
    with _connection() as connection:
        connection.execute("INSERT OR IGNORE INTO inbox (source_key, content) VALUES (?, ?)", (source_key, json.dumps(summary)))
        row = connection.execute("SELECT id FROM inbox WHERE source_key = ?", (source_key,)).fetchone()
    return row[0]


def inbox_tickets():
    with _connection() as connection:
        rows = connection.execute("SELECT id, content FROM inbox ORDER BY id DESC").fetchall()
    return [dict(json.loads(content), id=ticket_id) for ticket_id, content in rows]


def update_inbox_ticket(ticket):
    with _connection() as connection:
        connection.execute("UPDATE inbox SET content = ? WHERE id = ?", (json.dumps(ticket), ticket["id"]))
