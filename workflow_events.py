"""Local operational events for support workflow reporting."""

import json
from datetime import datetime
from pathlib import Path

EVENT_FILE = Path(__file__).resolve().parent / "data" / "workflow_events.jsonl"


def record_event(event, **fields):
    """Append a small workflow event using caller-supplied non-customer fields."""
    EVENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "event": event, **fields}
    with EVENT_FILE.open("a", encoding="utf-8") as output:
        output.write(json.dumps(entry, ensure_ascii=False) + "\n")
