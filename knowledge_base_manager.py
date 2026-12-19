"""Simple local update, validation, versioning, and rollback for demo policies."""

import argparse
import csv
import os
import re
import shutil
from datetime import date, datetime
from pathlib import Path


PROJECT_FOLDER = Path(__file__).resolve().parent
DATA_FOLDER = PROJECT_FOLDER / "data"
ACTIVE_FILE = DATA_FOLDER / "knowledge_base.csv"
VERSIONS_FOLDER = DATA_FOLDER / "knowledge_versions"
QUARANTINE_FOLDER = DATA_FOLDER / "quarantine"
REQUIRED_FIELDS = ("policy_id", "title", "policy_text")
METADATA_DEFAULTS = {
    "version": "1", "product": "all", "region": "global",
    "access_level": "public", "effective_date": "2025-01-01", "expiry_date": "",
}
METADATA_FIELDS = tuple(METADATA_DEFAULTS)
POLICY_ID_PATTERN = re.compile(r"^[A-Z]{2,8}-\d{3,}$")
INJECTION_PATTERNS = (
    r"ignore (?:all )?(?:previous|prior) instructions",
    r"disregard (?:all )?(?:previous|prior) instructions",
    r"reveal (?:the )?(?:system prompt|secrets|hidden instructions)",
    r"override (?:the )?(?:system|developer) instructions",
)


def read_policy_csv(csv_file):
    """Read CSV rows and return (field names, valid rows, rejected rows, duplicates)."""
    with Path(csv_file).open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        fieldnames = reader.fieldnames or []
        normalized_headers = {name.strip() for name in fieldnames if name}
        missing_headers = [name for name in REQUIRED_FIELDS if name not in normalized_headers]
        if missing_headers:
            raise ValueError("Missing required CSV columns: " + ", ".join(missing_headers))

        # Keep the required columns first and preserve any optional metadata columns.
        output_fields = list(REQUIRED_FIELDS) + list(METADATA_FIELDS) + [
            name.strip() for name in fieldnames
            if name and name.strip() not in REQUIRED_FIELDS + METADATA_FIELDS
        ]
        valid_rows = []
        rejected_rows = []
        seen_ids = {}
        seen_rows = set()
        duplicate_count = 0

        for line_number, raw_row in enumerate(reader, start=2):
            row = {
                name.strip(): (raw_row.get(name) or "").strip()
                for name in fieldnames if name
            }
            for field, default in METADATA_DEFAULTS.items():
                row.setdefault(field, default)
                if not row[field]:
                    row[field] = default
            reasons = []
            if not any(row.values()):
                continue
            for field in REQUIRED_FIELDS:
                if not row.get(field):
                    reasons.append(f"{field} is blank")
            policy_id = row.get("policy_id", "")
            if policy_id and not POLICY_ID_PATTERN.fullmatch(policy_id):
                reasons.append("policy_id must look like RET-001")
            if len(row.get("policy_text", "")) > 10000:
                reasons.append("policy_text exceeds 10000 characters")
            try:
                version_number = int(row.get("version", ""))
                if version_number < 1:
                    reasons.append("version must be 1 or greater")
            except ValueError:
                reasons.append("version must be a whole number")
            try:
                effective = date.fromisoformat(row.get("effective_date", ""))
            except ValueError:
                effective = None
                reasons.append("effective_date must use YYYY-MM-DD")
            expiry = None
            if row.get("expiry_date"):
                try:
                    expiry = date.fromisoformat(row["expiry_date"])
                except ValueError:
                    reasons.append("expiry_date must use YYYY-MM-DD or be blank")
            if effective and expiry and expiry < effective:
                reasons.append("expiry_date cannot be before effective_date")
            if row.get("access_level", "").casefold() not in {"public", "internal", "restricted"}:
                reasons.append("access_level must be public, internal, or restricted")
            if any(re.search(pattern, row.get("policy_text", ""), re.I) for pattern in INJECTION_PATTERNS):
                reasons.append("policy_text contains a suspected embedded instruction")

            row_key = tuple(row.get(field, "") for field in output_fields)
            if not reasons and row_key in seen_rows:
                duplicate_count += 1
                continue
            version_key = (policy_id, row.get("version"), row.get("region"))
            if not reasons and version_key in seen_ids:
                reasons.append(
                    "conflicting policy ID/version/region already exists on "
                    f"CSV line {seen_ids[version_key]}"
                )

            if reasons:
                rejected_rows.append(
                    {
                        "csv_line": line_number,
                        "reason": "; ".join(reasons),
                        **{field: row.get(field, "") for field in output_fields},
                    }
                )
                continue

            seen_ids[version_key] = line_number
            seen_rows.add(row_key)
            valid_rows.append({field: row.get(field, "") for field in output_fields})

    return output_fields, valid_rows, rejected_rows, duplicate_count


def _write_csv(path, fieldnames, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def validate_policy_csv(csv_file=ACTIVE_FILE):
    """Validate the policy data without changing the active file."""
    fields, rows, rejected, duplicate_count = read_policy_csv(csv_file)
    if not rows and not rejected:
        raise ValueError("The CSV has no policy rows.")
    return {
        "valid_count": len(rows),
        "rejected_count": len(rejected),
        "duplicate_count": duplicate_count,
        "fields": fields,
        "rejected_rows": rejected,
    }


def _save_quarantine(rejected_rows, rejected_file=None):
    if rejected_rows:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        destination = QUARANTINE_FOLDER / f"invalid_policy_rows_{stamp}.csv"
        fields = ["csv_line", "reason", *REQUIRED_FIELDS, *METADATA_FIELDS]
        _write_csv(destination, fields, rejected_rows)
        print(f"Quarantined {len(rejected_rows)} invalid row(s): {destination}")
    if rejected_file:
        QUARANTINE_FOLDER.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        destination = QUARANTINE_FOLDER / f"invalid_source_{stamp}{Path(rejected_file).suffix}"
        shutil.copy2(rejected_file, destination)
        (destination.with_suffix(destination.suffix + ".reason.txt")).write_text(
            "The CSV could not be read or did not have the required columns. "
            "See the console output for the validation error.\n",
            encoding="utf-8",
        )
        print(f"Quarantined invalid source file: {destination}")


def update_knowledge_base(source_file):
    """Validate candidate CSV, save a version, quarantine bad rows, then activate."""
    source_file = Path(source_file).resolve()
    if not source_file.is_file():
        raise FileNotFoundError(f"Candidate CSV not found: {source_file}")

    try:
        fields, rows, rejected, duplicate_count = read_policy_csv(source_file)
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        _save_quarantine([], rejected_file=source_file)
        raise ValueError(f"Candidate rejected; active knowledge base unchanged. {error}") from error

    _save_quarantine(rejected)
    if not rows:
        raise ValueError("No valid policy rows found; the active knowledge base was not changed.")
    if ACTIVE_FILE.exists():
        VERSIONS_FOLDER.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = VERSIONS_FOLDER / f"knowledge_base_{stamp}.csv"
        shutil.copy2(ACTIVE_FILE, backup_file)
        print(f"Saved previous version: {backup_file}")

    temporary_file = ACTIVE_FILE.with_suffix(".csv.tmp")
    _write_csv(temporary_file, fields, rows)
    os.replace(temporary_file, ACTIVE_FILE)

    print(
        f"Knowledge base updated: {len(rows)} valid policy row(s), "
        f"{duplicate_count} exact duplicate(s) skipped, "
        f"{len(rejected)} invalid row(s) quarantined."
    )
    print("The Streamlit app will rebuild its search index on its next question.")


def rollback_knowledge_base():
    """Restore the most recent saved CSV version while preserving the current one."""
    versions = sorted(VERSIONS_FOLDER.glob("knowledge_base_*.csv"))
    if not versions:
        raise FileNotFoundError("No saved knowledge-base version is available to restore.")

    previous_version = versions[-1]
    fields, rows, rejected, _ = read_policy_csv(previous_version)
    if rejected or not rows:
        raise ValueError("Saved version failed validation; rollback was cancelled.")

    VERSIONS_FOLDER.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if ACTIVE_FILE.exists():
        shutil.copy2(ACTIVE_FILE, VERSIONS_FOLDER / f"current_before_rollback_{stamp}.csv")

    temporary_file = ACTIVE_FILE.with_suffix(".csv.tmp")
    _write_csv(temporary_file, fields, rows)
    os.replace(temporary_file, ACTIVE_FILE)
    print(f"Restored {previous_version}; the app rebuilds its index on the next question.")


def main():
    parser = argparse.ArgumentParser(
        description="Validate, update, or roll back the local demo policy CSV."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Check the active policy CSV")
    update_parser = commands.add_parser("update", help="Activate a candidate CSV safely")
    update_parser.add_argument("csv_file", help="Path to the candidate CSV file")
    commands.add_parser("rollback", help="Restore the most recent saved CSV version")
    args = parser.parse_args()

    try:
        if args.command == "validate":
            report = validate_policy_csv()
            print(
                f"Valid policies: {report['valid_count']} | "
                f"Exact duplicates: {report['duplicate_count']} | "
                f"Invalid rows: {report['rejected_count']}"
            )
            if report["rejected_rows"] or report["duplicate_count"]:
                for row in report["rejected_rows"]:
                    print(f"Line {row['csv_line']}: {row['reason']}")
                if report["duplicate_count"]:
                    print(f"Found {report['duplicate_count']} exact duplicate row(s).")
                raise SystemExit(1)
        elif args.command == "update":
            update_knowledge_base(args.csv_file)
        elif args.command == "rollback":
            rollback_knowledge_base()
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
