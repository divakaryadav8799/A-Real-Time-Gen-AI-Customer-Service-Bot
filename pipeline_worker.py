"""Scheduled local policy updates and operational checks for the support app."""

import argparse
import csv
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import knowledge_base_manager as kb

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "pipeline_config.json"
STATE = ROOT / "data" / "pipeline_state.json"
METRICS = ROOT / "data" / "pipeline_metrics.jsonl"


def settings():
    config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    ZoneInfo(config["timezone"])
    return config


def now_local(config):
    return datetime.now(ZoneInfo(config["timezone"]))


def read_state():
    return json.loads(STATE.read_text(encoding="utf-8-sig")) if STATE.exists() else {}


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temporary, STATE)


def metric(event, **values):
    METRICS.parent.mkdir(parents=True, exist_ok=True)
    with METRICS.open("a", encoding="utf-8") as output:
        output.write(json.dumps({"at": datetime.now().isoformat(), "event": event, **values}) + "\n")


def tokens(text):
    return set(re.findall(r"\w+", text.casefold())) - {"the", "a", "my", "is", "how", "do", "i", "can", "to", "for", "of"}


def quality_check(path, config, day):
    """Check candidate structure and curated retrieval/grounding examples."""
    start = time.perf_counter()
    _, rows, rejected, duplicates = kb.read_policy_csv(path)
    if not rows or rejected or duplicates:
        raise ValueError("Candidate contains empty, invalid or duplicate policy rows.")
    active = [
        row for row in rows
        if row.get("active_status", "active") == "active"
        and row.get("access_level", "public") == "public"
        and row.get("region", "global") == "global"
        and row["effective_date"] <= day
        and (not row.get("expiry_date") or day <= row["expiry_date"])
    ]
    failures = []
    for case in config["quality_cases"]:
        query = tokens(case["question"])
        ranked = sorted(active, key=lambda row: (
            len(query & tokens(row["title"] + " " + row["policy_text"])),
            int(row["version"]),
        ), reverse=True)
        if not ranked or ranked[0]["policy_id"] != case["policy_id"]:
            failures.append(case["policy_id"])
        elif case["fact"].casefold() not in ranked[0]["policy_text"].casefold():
            failures.append(case["policy_id"] + ": fact")
    elapsed = round((time.perf_counter() - start) * 1000, 1)
    metric("quality_check", passed=not failures, failures=failures, latency_ms=elapsed)
    if failures:
        raise ValueError("Quality checks failed: " + ", ".join(failures))
    return len(rows)


def in_window(moment, config):
    return config["maintenance_start"] <= moment.strftime("%H:%M") < config["maintenance_end"]


def run_once():
    config = settings()
    now = now_local(config)
    state = read_state()
    candidate = ROOT / config["candidate_file"]
    # Monitor ticket deadlines even when no policy update is due.
    from ticket_helper import get_recent_tickets
    try:
        tickets = get_recent_tickets(limit=100000)
        metric("ticket_monitor", total=len(tickets),
               breached=sum(t["sla_status"] == "BREACHED" for t in tickets),
               escalated=sum(t["status"] == "Escalated" for t in tickets))
    except Exception as error:
        metric("service_failure", component="tickets", error_type=type(error).__name__)

    pending = state.get("health_check")
    if pending:
        try:
            quality_check(kb.ACTIVE_FILE, config, now.date().isoformat())
        except Exception as error:
            if now <= datetime.fromisoformat(pending["deadline"]):
                kb.rollback_knowledge_base()
                state["rejected_digest"] = state.get("processed_digest")
                metric("automatic_rollback", error_type=type(error).__name__)
            else:
                metric("health_failure", error_type=type(error).__name__)
            state.pop("health_check", None)
            save_state(state)
            return
        if now < datetime.fromisoformat(pending["deadline"]):
            save_state(state)
            return
        state.pop("health_check", None)

    if in_window(now, config) and now.strftime("%H:%M") >= config["scheduled_time"]:
        from document_importer import prepare
        try:
            prepare()
        except (OSError, ValueError) as error:
            metric("document_import_failed", error_type=type(error).__name__)
            return
    if not candidate.is_file() or not in_window(now, config):
        save_state(state)
        return
    scheduled = config["scheduled_time"]
    if now.strftime("%H:%M") < scheduled:
        save_state(state)
        return
    digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
    if digest in (state.get("processed_digest"), state.get("rejected_digest")):
        save_state(state)
        return
    retry = state.get("retry", {})
    if retry.get("digest") != digest:
        retry = {"digest": digest, "attempts": 0}
    if retry.get("next_at") and now < datetime.fromisoformat(retry["next_at"]):
        return
    if retry["attempts"] >= 4:
        return
    try:
        quality_check(candidate, config, now.date().isoformat())
        kb.update_knowledge_base(candidate)
        state["processed_digest"] = digest
        state["health_check"] = {"deadline": (now + timedelta(minutes=5)).isoformat()}
        state.pop("retry", None)
        metric("update_activated", digest=digest)
    except (OSError, ValueError, csv.Error) as error:
        retry["attempts"] += 1
        delays = config["retry_minutes"]
        if retry["attempts"] <= len(delays):
            retry["next_at"] = (now + timedelta(minutes=delays[retry["attempts"] - 1])).isoformat()
        state["retry"] = retry
        metric("update_failed", attempt=retry["attempts"], error_type=type(error).__name__)
    save_state(state)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    if not args.watch:
        run_once()
        return
    while True:
        try:
            run_once()
        except Exception as error:
            metric("worker_failure", error_type=type(error).__name__)
        time.sleep(max(10, settings().get("poll_seconds", 60)))


if __name__ == "__main__":
    main()
