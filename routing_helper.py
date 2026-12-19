from datetime import datetime, time


# Edit agent skills and availability in agent_skills.json.
import json
from pathlib import Path

AGENTS = json.loads((Path(__file__).resolve().parent / "agent_skills.json").read_text(encoding="utf-8"))


def find_required_skill(issue):
    """Identify the required demo skill from the issue text."""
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
        return "account_security"

    if any(term in text for term in payment_terms):
        return "payments"

    if any(term in text for term in order_terms):
        return "orders"

    return "general"


def is_business_hours(moment):
    """Return whether the time falls within Monday-Friday, 9 AM-5 PM."""
    start = time(9, 0)
    end = time(17, 0)

    return moment.weekday() < 5 and start <= moment.time() < end


def assign_agent(issue, priority, workloads=None, now=None):
    """Choose an agent based on skill, availability, workload, and demo hours."""
    if workloads is None:
        workloads = {}

    if now is None:
        now = datetime.now()

    # Route urgent tickets to an on-call agent outside business hours.
    if priority == "Urgent" and not is_business_hours(now):
        on_call_agents = [
            agent
            for agent in AGENTS
            if agent["available"] and agent["on_call"]
        ]

        if on_call_agents:
            chosen = min(
                on_call_agents,
                key=lambda agent: workloads.get(agent["name"], 0),
            )
            return chosen["name"]

    required_skill = find_required_skill(issue)

    matching_agents = [
        agent
        for agent in AGENTS
        if agent["available"]
        and not agent["on_call"]
        and (
            required_skill in agent["skills"]
            or "all" in agent["skills"]
        )
    ]

    if not matching_agents:
        return "Unassigned queue"

    chosen = min(
        matching_agents,
        key=lambda agent: workloads.get(agent["name"], 0),
    )

    return chosen["name"]
