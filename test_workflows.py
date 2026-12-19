"""Repeatable functional tests using temporary local databases."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import ticket_helper
import ticket_operations
from priority_helper import calculate_priority
from sla_helper import add_business_hours
from triage_helper import analyze_message
from attachment_helper import _extract_evidence_fields
from langchain_helper import validate_generated_answer


class SupportWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database = Path(self.temp.name) / "tickets.db"
        self.patch = patch.object(ticket_helper, "DATABASE_FILE", self.database)
        self.patch.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.patch.stop)

    def test_sentiment_examples(self):
        cases = {
            "Thank you, your service is excellent.": "positive",
            "Where is my order?": "neutral",
            "My product is not working.": "negative",
            "I am frustrated with this.": "frustrated",
            "Please resolve this immediately.": "urgent",
            "Wow! What an amazing service, my order is still not delivered!": "sarcastic",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(analyze_message(message)["sentiment"], expected)

    def test_ticket_lifecycle_and_duplicates(self):
        ticket = ticket_helper.create_ticket("Example", "ORD123", "Charged twice", "Urgent")
        self.assertEqual(ticket_helper.find_open_duplicate("Example", "ORD123", "Charged twice")["ticket_id"], ticket)
        ticket_operations.change_status(ticket, "In progress", "Review started")
        ticket_operations.change_status(ticket, "Resolved", "Customer confirmed")
        self.assertIsNone(ticket_helper.find_open_duplicate("Example", "ORD123", "Charged twice"))
        with self.assertRaises(ValueError):
            ticket_operations.change_status(ticket, "Cancelled", "Invalid transition")

    def test_business_hours(self):
        self.assertEqual(add_business_hours(datetime(2026, 12, 11, 16), 2),
                         datetime(2026, 12, 14, 10))

    def test_priority_and_extraction(self):
        self.assertEqual(calculate_priority("critical", "high", "single", 0, "urgent")[0], "Urgent")
        fields = _extract_evidence_fields("Order ID: ORD12345 Transaction ID: TXN98765 Amount: INR 2500")
        self.assertEqual(fields["transaction_id"], "TXN98765")
        self.assertEqual(fields["order_id"], "ORD12345")

    def test_generated_answer_check(self):
        sources = [{"policy_id": "RET-001", "policy_text": "Returns within 30 days."}]
        self.assertTrue(validate_generated_answer("Return within 30 days (RET-001).", sources))
        self.assertFalse(validate_generated_answer("Return within 90 days (RET-001).", sources))


if __name__ == "__main__":
    unittest.main()
