"""Calculate a ticket priority from editable training rules."""

import json
from pathlib import Path

RULES_FILE = Path(__file__).resolve().parent / "priority_rules.json"


def calculate_priority(severity="moderate", urgency="normal", impact="single", waiting_minutes=0, sentiment="neutral"):
    """Return a priority and the points that contributed to it."""
    rules = json.loads(RULES_FILE.read_text(encoding="utf-8"))
    parts = {
        "severity": rules["severity"][severity],
        "urgency": rules["urgency"][urgency],
        "impact": rules["impact"][impact],
        "waiting": max((row["points"] for row in rules["waiting_minutes"]
                        if waiting_minutes >= row["min"]), default=0),
    }
    parts["sentiment"] = rules.get("sentiment", {}).get(sentiment, 0)
    total = sum(parts.values())
    for label in ("Urgent", "High", "Normal", "Low"):
        if total >= rules["thresholds"][label]:
            return label, total, parts
    return "Low", total, parts
