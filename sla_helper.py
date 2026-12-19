from datetime import datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo


PROJECT_FOLDER = Path(__file__).resolve().parent
CALENDAR_FILE = PROJECT_FOLDER / "support_calendar.json"

DEFAULT_CALENDAR = {
    "business_start_hour": 9,
    "business_end_hour": 17,
    "holidays": [],
    "timezone": "Asia/Kolkata",
    "weekdays": [0, 1, 2, 3, 4],
    "sla_hours": {"Urgent": 2, "High": 8, "Normal": 24, "Low": 40},
}

# Fictional demo targets, measured in business hours.
SLA_TARGET_HOURS = {
    "Urgent": 2,
    "High": 8,
    "Normal": 24,
    "Low": 40,
}


def load_calendar_settings():
    """Load business hours and holidays from the project JSON configuration."""
    if not CALENDAR_FILE.exists():
        settings = DEFAULT_CALENDAR.copy()
    else:
        with CALENDAR_FILE.open("r", encoding="utf-8") as file:
            settings = json.load(file)


    start_hour = int(
        settings.get("business_start_hour", DEFAULT_CALENDAR["business_start_hour"])
    )
    end_hour = int(
        settings.get("business_end_hour", DEFAULT_CALENDAR["business_end_hour"])
    )

    if not 0 <= start_hour < end_hour <= 23:
        raise ValueError(
            "Business hours in support_calendar.json are invalid."
        )

    weekdays = settings.get("weekdays", DEFAULT_CALENDAR["weekdays"])
    if not weekdays or any(day not in range(7) for day in weekdays):
        raise ValueError("Weekdays must contain values from 0 to 6.")
    ZoneInfo(settings.get("timezone", DEFAULT_CALENDAR["timezone"]))
    holidays = settings.get("holidays", [])
    for holiday in holidays:
        # Raise a clear error when a holiday date is invalid.
        datetime.strptime(holiday, "%Y-%m-%d")

    return {
        "business_start_hour": start_hour,
        "business_end_hour": end_hour,
        "holidays": set(holidays),
        "timezone": ZoneInfo(settings.get("timezone", DEFAULT_CALENDAR["timezone"])),
        "weekdays": set(settings.get("weekdays", DEFAULT_CALENDAR["weekdays"])),
        "sla_hours": settings.get("sla_hours", DEFAULT_CALENDAR["sla_hours"]),
    }


def _is_working_day(moment, holidays):
    return moment.weekday() in load_calendar_settings()["weekdays"] and moment.date().isoformat() not in holidays


def move_to_business_time(moment):
    """Move a time into the next available business-hours window."""
    settings = load_calendar_settings()
    start_hour = settings["business_start_hour"]
    end_hour = settings["business_end_hour"]
    holidays = settings["holidays"]

    while True:
        if not _is_working_day(moment, holidays):
            moment = (moment + timedelta(days=1)).replace(
                hour=start_hour,
                minute=0,
                second=0,
                microsecond=0,
            )
            continue

        work_start = moment.replace(
            hour=start_hour,
            minute=0,
            second=0,
            microsecond=0,
        )
        work_end = moment.replace(
            hour=end_hour,
            minute=0,
            second=0,
            microsecond=0,
        )

        if moment < work_start:
            return work_start

        if moment >= work_end:
            moment = (moment + timedelta(days=1)).replace(
                hour=start_hour,
                minute=0,
                second=0,
                microsecond=0,
            )
            continue

        return moment


def add_business_hours(start_time, hours):
    """Add hours while excluding weekends and time outside business hours."""
    settings = load_calendar_settings()
    end_hour = settings["business_end_hour"]
    current = move_to_business_time(start_time)
    remaining_hours = float(hours)

    while remaining_hours > 0:
        work_end = current.replace(
            hour=end_hour,
            minute=0,
            second=0,
            microsecond=0,
        )

        available_hours = (work_end - current).total_seconds() / 3600

        if remaining_hours <= available_hours:
            return current + timedelta(hours=remaining_hours)

        remaining_hours -= available_hours
        current = move_to_business_time(work_end)

    return current


def calculate_due_time(priority, start_time):
    """Calculate the due time using the demo SLA for the priority."""
    targets = load_calendar_settings()["sla_hours"]
    target_hours = targets.get(priority, targets.get("Normal", 24))
    return add_business_hours(start_time, target_hours)


def get_sla_status(priority, created_at, now=None):
    """Return whether the SLA is on track, at warning, or breached."""
    if now is None:
        now = business_now()

    targets = load_calendar_settings()["sla_hours"]
    target_hours = targets.get(priority, targets.get("Normal", 24))
    warning_time = add_business_hours(created_at, target_hours * 0.75)
    due_time = add_business_hours(created_at, target_hours)

    if now >= due_time:
        return "BREACHED"

    if now >= warning_time:
        return "WARNING"

    return "ON TRACK"


def business_now():
    """Return local calendar time as a naive value for existing SQLite records."""
    return datetime.now(load_calendar_settings()["timezone"]).replace(tzinfo=None)


def sla_details(priority, created_at):
    """Describe the calendar and target used for a ticket."""
    settings = load_calendar_settings()
    targets = settings["sla_hours"]
    hours = targets.get(priority, targets.get("Normal", 24))
    return {
        "target_hours": hours,
        "timezone": str(settings["timezone"]),
        "created_at": created_at,
        "due_at": calculate_due_time(priority, created_at),
    }
