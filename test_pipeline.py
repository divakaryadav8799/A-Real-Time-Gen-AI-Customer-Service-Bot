"""Exercise scheduled updates using isolated temporary files."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pipeline_worker as worker
import knowledge_base_manager as kb

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        for module, name, value in [
            (kb, "ACTIVE_FILE", root / "active.csv"),
            (kb, "VERSIONS_FOLDER", root / "versions"),
            (kb, "QUARANTINE_FOLDER", root / "quarantine"),
            (worker, "ROOT", root), (worker, "STATE", root / "state.json"),
            (worker, "METRICS", root / "metrics.jsonl"),
        ]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.root = root
        self.config = worker.settings()
        self.config["candidate_file"] = "candidate.csv"
        self.now = datetime(2026, 12, 19, 2, 5, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.time = patch.object(worker, "now_local", side_effect=lambda _: self.now)
        self.time.start()
        self.addCleanup(self.time.stop)
        self.cfg = patch.object(worker, "settings", return_value=self.config)
        self.cfg.start()
        self.addCleanup(self.cfg.stop)
        self.ticket = patch("ticket_helper.get_recent_tickets", return_value=[])
        self.ticket.start()
        self.addCleanup(self.ticket.stop)

    def test_activation_and_rollback(self):
        original = (Path(__file__).parent / "data" / "knowledge_base.csv").read_bytes()
        kb.ACTIVE_FILE.write_bytes(original)
        (self.root / "candidate.csv").write_bytes(original + b"\n")
        with patch("document_importer.prepare", return_value=0):
            worker.run_once()
            self.assertIn("health_check", worker.read_state())
            kb.ACTIVE_FILE.write_text("invalid", encoding="utf-8")
            self.now += timedelta(minutes=1)
            worker.run_once()
        self.assertEqual(kb.ACTIVE_FILE.read_bytes(), original)
        self.assertIn("rejected_digest", worker.read_state())

    def test_failed_candidate_retries(self):
        (self.root / "candidate.csv").write_text("invalid", encoding="utf-8")
        with patch("document_importer.prepare", return_value=0):
            worker.run_once()
            state = worker.read_state()
            self.assertEqual(state["retry"]["attempts"], 1)
            self.assertEqual(datetime.fromisoformat(state["retry"]["next_at"]) - self.now, timedelta(minutes=15))
            worker.run_once()
            self.assertEqual(worker.read_state()["retry"]["attempts"], 1)
            self.now += timedelta(minutes=15)
            worker.run_once()
            self.assertEqual(worker.read_state()["retry"]["attempts"], 2)

if __name__ == "__main__":
    unittest.main()
