import sqlite3
from datetime import datetime, time, timedelta
import os
import uuid
from pathlib import Path
import re
import unicodedata

from sla_helper import (
    business_now,
    calculate_due_time,
    get_sla_status,
    load_calendar_settings,
)


PROJECT_FOLDER = Path(__file__).parent
DATABASE_FILE = PROJECT_FOLDER / "data" / "demo_tickets.db"
ATTACHMENT_FOLDER = DATABASE_FILE.parent / "ticket_attachments"


def attachment_retention_days():
    """Preview retention is configurable; default is 30 days."""
    try:
        return max(1, int(os.getenv("ATTACHMENT_RETENTION_DAYS", "30")))
    except ValueError:
        return 30


def _attachment_file_path(filename):
    if not filename or Path(filename).name != filename:
        return None
    return ATTACHMENT_FOLDER / filename


def _delete_attachment_file(filename):
    path = _attachment_file_path(filename)
    if path and path.exists():
        path.unlink()


def _cleanup_expired_attachment_previews(connection):
    cutoff = datetime.now() - timedelta(days=attachment_retention_days())
    rows = connection.execute(
        "SELECT ticket_id, attachment_path, created_at FROM tickets "
        "WHERE attachment_path IS NOT NULL"
    ).fetchall()
    for ticket_id, filename, created_at in rows:
        path = _attachment_file_path(filename)
        if path and path.is_file():
            expired = datetime.fromtimestamp(path.stat().st_mtime) < cutoff
        else:
            expired = True
        if expired:
            _delete_attachment_file(filename)
            connection.execute(
                "UPDATE tickets SET attachment_path = NULL WHERE ticket_id = ?",
                (ticket_id,),
            )

# Edit agent skills and availability in agent_skills.json.
import json
from pathlib import Path

AGENTS = json.loads((Path(__file__).resolve().parent / "agent_skills.json").read_text(encoding="utf-8"))


def initialize_database():
    """Initialize or migrate the ticket database and its columns."""
    DATABASE_FILE.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DATABASE_FILE) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                order_id TEXT NOT NULL,
                product TEXT,
                issue TEXT NOT NULL,
                evidence TEXT,
                contact_details TEXT,
                priority TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                due_at TEXT,
                assigned_agent TEXT,
                escalation_reason TEXT,
                issue_group TEXT,
                attachment_type TEXT,
                attachment_path TEXT,
                scheduled_at TEXT
            )
            """
        )

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(tickets)"
            ).fetchall()
        }

        if "due_at" not in columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN due_at TEXT")

        if "assigned_agent" not in columns:
            connection.execute(
                "ALTER TABLE tickets ADD COLUMN assigned_agent TEXT"
            )

        if "escalation_reason" not in columns:
            connection.execute(
                "ALTER TABLE tickets ADD COLUMN escalation_reason TEXT"
            )

        if "issue_group" not in columns:
            connection.execute(
                "ALTER TABLE tickets ADD COLUMN issue_group TEXT"
            )

        if "product" not in columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN product TEXT")

        if "evidence" not in columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN evidence TEXT")

        if "contact_details" not in columns:
            connection.execute(
                "ALTER TABLE tickets ADD COLUMN contact_details TEXT"
            )

        if "attachment_type" not in columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN attachment_type TEXT")

        if "attachment_path" not in columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN attachment_path TEXT")

        if "scheduled_at" not in columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN scheduled_at TEXT")

        _cleanup_expired_attachment_previews(connection)
        connection.commit()


def _find_skill(issue):
    """Determine the demo support skill from the issue text."""
    text = issue.casefold()

    account_terms = [
        "account",
        "hacked",
        "hack",
        "compromised",
        "unauthorized",
        "password",
        "login",
    ]
    payment_terms = [
        "payment",
        "charged",
        "charge",
        "refund",
        "card",
        "billing",
    ]
    order_terms = [
        "order",
        "delivery",
        "tracking",
        "shipping",
        "return",
        "warranty",
        "cancel",
    ]

    if any(term in text for term in account_terms):
        return "account_access"

    if any(term in text for term in payment_terms):
        return "payments"

    if any(term in text for term in order_terms):
        return "orders"

    return "general"


def _is_business_hours(moment):
    """Check the configured demo hours and holidays."""
    settings = load_calendar_settings()
    start = time(settings["business_start_hour"], 0)
    end = time(settings["business_end_hour"], 0)

    return (
        moment.weekday() in settings["weekdays"]
        and moment.date().isoformat() not in settings["holidays"]
        and start <= moment.time() < end
    )


def _choose_agent(issue, priority, workloads, created_at):
    """Assign an agent based on skill, availability, workload, and demo hours."""
    if priority == "Urgent" and not _is_business_hours(created_at):
        on_call_agents = [
            agent
            for agent in AGENTS
            if agent["available"] and agent["on_call"]
        ]

        if on_call_agents:
            selected = min(
                on_call_agents,
                key=lambda agent: workloads.get(agent["name"], 0),
            )
            return selected["name"]

    needed_skill = _find_skill(issue)

    candidates = [
        agent
        for agent in AGENTS
        if agent["available"]
        and not agent["on_call"]
        and (
            needed_skill in agent["skills"]
            or "all" in agent["skills"]
        )
    ]

    if not candidates:
        return "Unassigned queue"

    selected = min(
        candidates,
        key=lambda agent: workloads.get(agent["name"], 0),
    )
    return selected["name"]


def create_ticket(
    customer_name,
    order_id,
    issue,
    priority,
    product="N/A",
    evidence="",
    contact_details="",
    issue_group=None,
    attachment_type="",
):
    """Save a ticket and assign it to a demo agent."""
    initialize_database()

    created_at = business_now().replace(microsecond=0)
    from sla_helper import move_to_business_time
    next_work_time = move_to_business_time(created_at)
    scheduled_at = next_work_time if priority != "Urgent" and next_work_time > created_at else None
    initial_status = "Scheduled" if scheduled_at else "Open"
    due_at = calculate_due_time(priority, created_at)
    issue_group = issue_group or _find_issue_topic(issue)

    with sqlite3.connect(DATABASE_FILE) as connection:
        rows = connection.execute(
            """
            SELECT assigned_agent, COUNT(*)
            FROM tickets
            WHERE status IN ('Open', 'In progress', 'Escalated', 'Scheduled')
              AND assigned_agent IS NOT NULL
              AND assigned_agent != 'Unassigned queue'
            GROUP BY assigned_agent
            """
        ).fetchall()

        workloads = {
            agent_name: count
            for agent_name, count in rows
        }

        assigned_agent = _choose_agent(
            issue=issue,
            priority=priority,
            workloads=workloads,
            created_at=created_at,
        )

        cursor = connection.execute(
            """
            INSERT INTO tickets (
                customer_name,
                order_id,
                product,
                issue,
                evidence,
                contact_details,
                issue_group,
                attachment_type,
                priority,
                status,
                created_at,
                due_at,
                assigned_agent,
                scheduled_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_name,
                order_id,
                product,
                issue,
                evidence,
                contact_details,
                issue_group,
                attachment_type,
                priority,
                initial_status,
                created_at.isoformat(sep=" "),
                due_at.isoformat(sep=" "),
                assigned_agent,
                scheduled_at.isoformat(sep=" ") if scheduled_at else None,
            ),
        )

        connection.commit()
        return cursor.lastrowid


def _auto_escalate_breached_tickets():
    """Automatically escalate breached open tickets to the on-call queue."""
    now = business_now()

    with sqlite3.connect(DATABASE_FILE) as connection:
        connection.execute(
            "UPDATE tickets SET status = 'Open' WHERE status = 'Scheduled' AND scheduled_at <= ?",
            (now.isoformat(sep=" "),),
        )
        rows = connection.execute(
            """
            SELECT ticket_id, priority, created_at
            FROM tickets
            WHERE status IN ('Open', 'In progress')
            """
        ).fetchall()

        for ticket_id, priority, created_at_text in rows:
            created_at = datetime.fromisoformat(created_at_text)

            if get_sla_status(priority, created_at, now=now) == "BREACHED":
                connection.execute(
                    """
                    UPDATE tickets
                    SET status = 'Escalated',
                        assigned_agent = 'On-call Demo',
                        escalation_reason = 'SLA target breached'
                    WHERE ticket_id = ? AND status IN ('Open', 'In progress')
                    """,
                    (ticket_id,),
                )

        connection.commit()




def save_ticket_attachment_preview(ticket_id, preview_bytes):
    """Save only a redacted PNG preview; never save the original uploaded file."""
    if not preview_bytes or not preview_bytes.startswith(bytes.fromhex("89504e470d0a1a0a")):
        return None
    ATTACHMENT_FOLDER.mkdir(parents=True, exist_ok=True)
    filename = f"ticket_{ticket_id}_{uuid.uuid4().hex[:10]}.png"
    (ATTACHMENT_FOLDER / filename).write_bytes(preview_bytes)
    return filename


def add_ticket_attachment(ticket_id, evidence, attachment_type="", preview_bytes=None):
    """Add masked OCR evidence and a redacted preview to an existing open ticket."""
    initialize_database()
    with sqlite3.connect(DATABASE_FILE) as connection:
        row = connection.execute(
            "SELECT evidence, attachment_path FROM tickets WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
        if not row:
            return False

        old_evidence, old_path = row
        evidence_parts = [part for part in (old_evidence or "", evidence or "") if part]
        if evidence and evidence in (old_evidence or ""):
            evidence_parts = [old_evidence] if old_evidence else []
        new_evidence = "\n".join(evidence_parts)
        new_path = save_ticket_attachment_preview(ticket_id, preview_bytes)
        connection.execute(
            """
            UPDATE tickets
            SET evidence = ?,
                attachment_type = COALESCE(NULLIF(?, ''), attachment_type),
                attachment_path = COALESCE(?, attachment_path)
            WHERE ticket_id = ?
            """,
            (new_evidence, attachment_type or "", new_path, ticket_id),
        )
        connection.commit()

    if new_path and old_path:
        _delete_attachment_file(old_path)
    return True


def get_ticket_attachment_path(filename):
    """Return an existing preview path after checking the filename is local/safe."""
    path = _attachment_file_path(filename)
    return path if path and path.is_file() else None


def get_recent_tickets(limit=5):
    """Return recent tickets and assign older unassigned tickets."""
    initialize_database()
    _auto_escalate_breached_tickets()

    with sqlite3.connect(DATABASE_FILE) as connection:
        connection.row_factory = sqlite3.Row

        tickets = [
            dict(row)
            for row in connection.execute(
                """
                SELECT
                    ticket_id,
                    customer_name,
                    order_id,
                    product,
                    issue,
                    evidence,
                    contact_details,
                    issue_group,
                    priority,
                    status,
                    created_at,
                    due_at,
                    assigned_agent,
                    escalation_reason,
                    attachment_type,
                    attachment_path
                FROM tickets
                ORDER BY ticket_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        ]

        workload_rows = connection.execute(
            """
            SELECT assigned_agent, COUNT(*)
            FROM tickets
            WHERE status IN ('Open', 'In progress', 'Escalated', 'Scheduled')
              AND assigned_agent IS NOT NULL
              AND assigned_agent != 'Unassigned queue'
            GROUP BY assigned_agent
            """
        ).fetchall()

    workloads = {
        agent_name: count
        for agent_name, count in workload_rows
    }

    for ticket in tickets:
        created_at = datetime.fromisoformat(ticket["created_at"])

        if not ticket.get("issue_group"):
            ticket["issue_group"] = _find_issue_topic(ticket["issue"])

            with sqlite3.connect(DATABASE_FILE) as connection:
                connection.execute(
                    "UPDATE tickets SET issue_group = ? WHERE ticket_id = ?",
                    (ticket["issue_group"], ticket["ticket_id"]),
                )
                connection.commit()

        if not ticket["assigned_agent"]:
            ticket["assigned_agent"] = _choose_agent(
                issue=ticket["issue"],
                priority=ticket["priority"],
                workloads=workloads,
                created_at=created_at,
            )

            if (
                ticket["status"] == "Open"
                and ticket["assigned_agent"] != "Unassigned queue"
            ):
                agent_name = ticket["assigned_agent"]
                workloads[agent_name] = workloads.get(agent_name, 0) + 1

            with sqlite3.connect(DATABASE_FILE) as connection:
                connection.execute(
                    """
                    UPDATE tickets
                    SET assigned_agent = ?
                    WHERE ticket_id = ?
                    """,
                    (ticket["assigned_agent"], ticket["ticket_id"]),
                )
                connection.commit()

        if not ticket["due_at"]:
            due_at = calculate_due_time(
                ticket["priority"],
                created_at,
            )
            ticket["due_at"] = due_at.isoformat(sep=" ")

            with sqlite3.connect(DATABASE_FILE) as connection:
                connection.execute(
                    "UPDATE tickets SET due_at = ? WHERE ticket_id = ?",
                    (ticket["due_at"], ticket["ticket_id"]),
                )
                connection.commit()

        ticket["sla_status"] = get_sla_status(
            ticket["priority"],
            created_at,
        )

    return tickets


def clear_demo_tickets():
    """Clear all ticket records from the local demo database."""
    initialize_database()

    with sqlite3.connect(DATABASE_FILE) as connection:
        attachments = connection.execute(
            "SELECT attachment_path FROM tickets WHERE attachment_path IS NOT NULL"
        ).fetchall()
        for (filename,) in attachments:
            _delete_attachment_file(filename)
        cursor = connection.execute("DELETE FROM tickets")
        deleted_count = cursor.rowcount
        connection.execute(
            "DELETE FROM sqlite_sequence WHERE name = ?",
            ("tickets",),
        )
        connection.commit()

    return deleted_count
ISSUE_TOPICS = {
    "account_compromise": [
        "account hacked",
        "hacked",
        "hack",
        "compromised",
        "unauthorized access",
        "cuenta hackeada",
        "acceso no autorizado",
        "compte piraté",
        "accès non autorisé",
    ],
    "duplicate_payment": [
        "charged twice",
        "double charged",
        "duplicate payment",
        "duplicate charge",
        "do baar charge",
        "payment do baar",
        "cobrado dos veces",
        "pago duplicado",
        "facture deux fois",
        "double paiement",
    ],
    "returns": [
        "return",
        "refund",
        "waps",
        "wapas",
        "devolucion",
        "reembolso",
        "retour",
        "remboursement",
    ],
    "cancellation": [
        "cancel",
        "cancellation",
        "cancelar",
        "annuler",
    ],
    "warranty": [
        "warranty",
        "guarantee",
        "garantia",
        "garantie",
    ],
    "delivery": [
        "tracking",
        "delivery",
        "shipping",
        "parcel",
        "paquete",
        "entrega",
        "seguimiento",
        "colis",
        "livraison",
        "suivi",
    ],
    "payments": [
        "payment",
        "billing",
        "charge",
        "pago",
        "cobro",
        "paiement",
        "facture",
    ],
    "account_access": [
        "password",
        "login",
        "reset password",
        "contrasena",
        "iniciar sesion",
        "mot de passe",
        "connexion",
    ],
}


def _normalize_text(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    return " ".join(value.split())


def _find_issue_topic(issue):
    normalized_issue = f" {_normalize_text(issue)} "

    for topic, phrases in ISSUE_TOPICS.items():
        for phrase in phrases:
            normalized_phrase = f" {_normalize_text(phrase)} "

            if normalized_phrase in normalized_issue:
                return topic

    # Treat unknown topics as duplicates only when their issue text also matches.
    return normalized_issue.strip()


def classify_issue_group(issue):
    """User-facing stable issue category; unknown topics are grouped as other."""
    topic = _find_issue_topic(issue)
    return topic if topic in ISSUE_TOPICS else "other"


def find_open_duplicate(customer_name, order_id, issue):
    """Find an open ticket for the same customer/order and issue topic."""
    initialize_database()

    normalized_customer = _normalize_text(customer_name)
    normalized_order = _normalize_text(order_id)
    new_topic = _find_issue_topic(issue)

    no_order_values = {
        "",
        "na",
        "n a",
        "n/a",
        "not available",
        "unknown",
    }
    has_order_id = normalized_order not in no_order_values

    with sqlite3.connect(DATABASE_FILE) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT ticket_id, customer_name, order_id, issue, priority
            FROM tickets
            WHERE status IN ('Open', 'In progress', 'Escalated', 'Scheduled')
            ORDER BY ticket_id DESC
            """
        ).fetchall()

    for row in rows:
        existing_order = _normalize_text(row["order_id"])
        existing_customer = _normalize_text(row["customer_name"])
        existing_topic = _find_issue_topic(row["issue"])

        if has_order_id:
            same_customer_or_order = existing_order == normalized_order
        else:
            same_customer_or_order = (
                existing_customer == normalized_customer
                and existing_order in no_order_values
            )

        if same_customer_or_order and existing_topic == new_topic:
            return dict(row)

    return None
