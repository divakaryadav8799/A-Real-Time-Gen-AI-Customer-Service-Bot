"""Session and request queue storage for the hosted demonstration."""
import base64
import json
import re
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

STORE = Path(tempfile.gettempdir()) / "customer_support_hosted.sqlite3"


def _connection():
    connection = sqlite3.connect(STORE, timeout=15)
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
    source_key = f"{session_id}:{ticket['id']}"
    summary = {key: ticket.get(key) for key in ("priority", "status", "due", "created_at", "agent", "customer", "order", "product", "issue", "evidence")}
    summary["contact"] = display_contact(ticket.get("contact"))
    preview = ticket.get("preview")
    summary["preview"] = base64.b64encode(preview).decode("ascii") if preview else None
    with _connection() as connection:
        connection.execute("INSERT OR IGNORE INTO inbox (source_key, content) VALUES (?, ?)", (source_key, json.dumps(summary)))
        row = connection.execute("SELECT id FROM inbox WHERE source_key = ?", (source_key,)).fetchone()
    return row[0]


def refresh_ticket_details(session_id, ticket):
    """Fill missing display fields on an existing request, preserving its status."""
    ticket_id = queue_ticket(session_id, ticket)
    with _connection() as connection:
        row = connection.execute("SELECT content FROM inbox WHERE id = ?", (ticket_id,)).fetchone()
        current = json.loads(row[0])
        for key in ("customer", "contact", "order", "product", "issue", "evidence", "preview", "created_at", "agent", "due", "priority"):
            if current.get(key) in (None, "", "Not provided", "Unassigned", "Not calculated") and ticket.get(key):
                if key == "contact":
                    current[key] = display_contact(ticket[key])
                elif key == "preview":
                    current[key] = base64.b64encode(ticket[key]).decode("ascii")
                else:
                    current[key] = ticket[key]
        connection.execute("UPDATE inbox SET content = ? WHERE id = ?", (json.dumps(current), ticket_id))
    return ticket_id, current


def display_contact(value):
    """Show only a partial contact value in the shared demo workspace."""
    value = str(value or "").strip()
    if "@" in value:
        return value[:1] + "***@" + value.rsplit("@", 1)[-1]
    digits = re.sub("[^0-9]", "", value)
    return "***" + digits[-4:] if digits else "Not provided"


def inbox_tickets():
    with _connection() as connection:
        rows = connection.execute("SELECT id, source_key, content FROM inbox ORDER BY id DESC").fetchall()
        sessions = {
            session_id: json.loads(content, object_hook=_decode)
            for session_id, content in connection.execute("SELECT id, content FROM sessions")
        }

    tickets = []
    detail_keys = ("customer", "contact", "order", "product", "issue", "evidence", "preview", "created_at", "agent", "due", "priority")
    for ticket_id, source_key, content in rows:
        summary = dict(json.loads(content), id=ticket_id)
        session_id, _, request_id = source_key.rpartition(":")
        # Recover display fields from a saved chat ticket when the inbox row is incomplete.
        if session_id in sessions:
            saved_tickets = sessions[session_id].get("tickets", [])
            for saved_ticket in saved_tickets:
                if str(saved_ticket.get("id")) != request_id:
                    continue
                for key in detail_keys:
                    value = saved_ticket.get(key)
                    if value and summary.get(key) in (None, "", "Not provided", "Unassigned", "Not calculated"):
                        if key == "contact":
                            value = display_contact(value)
                        elif key == "preview":
                            value = base64.b64encode(value).decode("ascii")
                        summary[key] = value
                break
        tickets.append(summary)
    return tickets


def update_inbox_ticket(ticket):
    with _connection() as connection:
        connection.execute("UPDATE inbox SET content = ? WHERE id = ?", (json.dumps(ticket), ticket["id"]))
