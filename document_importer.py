"""Prepare policy documents from a local folder for the scheduled pipeline."""
import csv
import hashlib
import json
from pathlib import Path

import knowledge_base_manager as kb

ROOT = Path(__file__).resolve().parent
INBOX = ROOT / "data" / "document_inbox"
CACHE = ROOT / "data" / "document_cache"
OUTPUT = ROOT / "data" / "incoming_policies.csv"


def read_document(path):
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as document:
            return "\n".join(page.get_text() for page in document)
    if path.suffix.lower() == ".docx":
        from zipfile import ZipFile
        from xml.etree import ElementTree
        with ZipFile(path) as document:
            root = ElementTree.fromstring(document.read("word/document.xml"))
        return " ".join(node.text or "" for node in root.iter()
                        if node.tag == "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
    raise ValueError("Unsupported document format")


def prepare():
    INBOX.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    rows = []
    seen = set()
    for path in sorted(INBOX.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".txt", ".pdf", ".docx"}:
            continue
        try:
            metadata = json.loads(path.with_suffix(path.suffix + ".json").read_text(encoding="utf-8"))
            digest = hashlib.sha256(path.read_bytes() + json.dumps(metadata, sort_keys=True).encode()).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            cached = CACHE / (digest + ".json")
            if cached.exists():
                row = json.loads(cached.read_text(encoding="utf-8"))
            else:
                row = {**metadata, "policy_text": read_document(path).strip()}
                if not row["policy_text"]:
                    raise ValueError("Document has no readable text")
                cached.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
            rows.append(row)
        except Exception as error:
            kb.QUARANTINE_FOLDER.mkdir(parents=True, exist_ok=True)
            (kb.QUARANTINE_FOLDER / (path.name + ".reason.txt")).write_text(
                type(error).__name__ + ": " + str(error), encoding="utf-8"
            )
    if not rows:
        return 0
    fields = list(dict.fromkeys([*kb.REQUIRED_FIELDS, *kb.METADATA_FIELDS,
                                 *(key for row in rows for key in row)]))
    temporary = OUTPUT.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(OUTPUT)
    return len(rows)


if __name__ == "__main__":
    print("Prepared documents:", prepare())
