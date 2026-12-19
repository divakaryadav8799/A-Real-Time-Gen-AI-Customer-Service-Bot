"""Operator commands for the local support ticket lifecycle."""
import argparse
import sqlite3
from datetime import datetime

import ticket_helper as tickets
from sla_helper import business_now

TRANSITIONS = {
    "Scheduled": {"Open", "Cancelled"},
    "Open": {"In progress", "Escalated", "Resolved", "Cancelled"},
    "In progress": {"Escalated", "Resolved", "Open"},
    "Escalated": {"In progress", "Resolved"},
    "Resolved": {"Open"},
    "Cancelled": set(),
}


def initialize():
    tickets.initialize_database()
    with sqlite3.connect(tickets.DATABASE_FILE) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS ticket_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            previous_status TEXT NOT NULL,
            new_status TEXT NOT NULL,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")


def change_status(ticket_id, status, note):
    initialize()
    if not note.strip():
        raise ValueError("A short reason is required.")
    with sqlite3.connect(tickets.DATABASE_FILE) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT status FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        if not row:
            raise ValueError("Ticket not found.")
        if status not in TRANSITIONS.get(row[0], set()):
            raise ValueError(f"Cannot move from {row[0]} to {status}.")
        connection.execute("UPDATE tickets SET status = ? WHERE ticket_id = ?", (status, ticket_id))
        connection.execute(
            "INSERT INTO ticket_events(ticket_id, previous_status, new_status, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (ticket_id, row[0], status, note.strip()[:500], business_now().isoformat(sep=" ")),
        )



def ticket_history(ticket_id):
    initialize()
    with sqlite3.connect(tickets.DATABASE_FILE) as connection:
        return connection.execute(
            "SELECT previous_status, new_status, note, created_at FROM ticket_events WHERE ticket_id = ? ORDER BY event_id",
            (ticket_id,),
        ).fetchall()

def main():
    parser = argparse.ArgumentParser(description="Manage local support tickets")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    update = commands.add_parser("status")
    update.add_argument("ticket_id", type=int)
    update.add_argument("status", choices=sorted(TRANSITIONS))
    update.add_argument("--note", required=True)
    args = parser.parse_args()
    try:
        if args.command == "list":
            for ticket in tickets.get_recent_tickets(limit=100):
                print(ticket["ticket_id"], ticket["status"], ticket["priority"], ticket["assigned_agent"])
        else:
            change_status(args.ticket_id, args.status, args.note)
            print("Ticket status updated.")
    except ValueError as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
