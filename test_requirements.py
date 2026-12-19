"""Functional examples for the six-module workflow."""
import unittest
from datetime import datetime, timedelta
from triage_helper import analyze_message, detect_intent_details, is_resolved_text
from session_helper import session_phase, DEFAULT_CONFIG
from langchain_helper import detect_policy_id, validate_generated_answer, contextualize_question
from sla_helper import add_business_hours, get_sla_status
from priority_helper import calculate_priority

class RequirementExamples(unittest.TestCase):
    def test_sentiment_and_risk(self):
        for text, expected in [
            ("Thank you, excellent service", "positive"),
            ("Where is my order?", "neutral"),
            ("My product is not working", "negative"),
            ("I am frustrated", "frustrated"),
            ("Please resolve immediately", "urgent"),
            ("Wow! Amazing service, my order is not delivered", "sarcastic"),
        ]:
            with self.subTest(text=text):
                result = analyze_message(text)
                self.assertEqual(result["sentiment"], expected)
                self.assertTrue(0 <= result["confidence_score"] <= 1)
        for text in ("I was charged twice", "My account was hacked", "I will sue"):
            self.assertTrue(analyze_message(text)["needs_human"])

    def test_repeated_negative(self):
        history = [{"role": "user", "content": "I am frustrated"}] * 2
        self.assertTrue(analyze_message("I am frustrated", history)["needs_human"])
        history.append({"role": "user", "content": "issue resolved"})
        self.assertFalse(analyze_message("I am frustrated", history)["needs_human"])

    def test_language_and_topics(self):
        cases = [
            ("मेरा ऑर्डर अभी तक नहीं आया", "Hindi", "SHP-002"),
            ("mera ordar nahi aaya", "Hinglish", "SHP-002"),
            ("¿Cómo puedo devolver mi pedido?", "Spanish", "RET-001"),
            ("Comment suivre mon colis ?", "French", "SHP-002"),
        ]
        for text, language, policy in cases:
            with self.subTest(text=text):
                self.assertEqual(analyze_message(text)["language"], language)
                self.assertEqual(detect_policy_id(text), policy)
        self.assertTrue(detect_intent_details("return and cancel")["ambiguous"])

    def test_resolution_negation(self):
        for message in ("My issue is still not resolved. I need help.",
                        "It is not fixed", "My problem is not yet resolved",
                        "mera issue solve nahi hua"):
            with self.subTest(message=message):
                self.assertFalse(is_resolved_text(message))
        for message in ("My issue is resolved", "Problem solved", "fixed now"):
            with self.subTest(message=message):
                self.assertTrue(is_resolved_text(message))

    def test_unrelated_question_after_history(self):
        history = ["What was the return policy on 2025-06-01?"]
        self.assertEqual(contextualize_question("What is tomorrow's weather?", history),
                         "What is tomorrow's weather?")
        self.assertIn("return policy", contextualize_question("Tell me more", history))

    def test_multilingual_follow_up(self):
        history = ["¿Cómo puedo devolver mi pedido ORD12345?"]
        question = "¿Cuántos días tengo?"
        combined = contextualize_question(question, history)
        self.assertIn("ORD12345", combined)
        self.assertEqual(detect_policy_id(combined), "RET-001")
        self.assertEqual(contextualize_question("What is tomorrow's weather?", history),
                         "What is tomorrow's weather?")

    def test_session_boundaries(self):
        now = datetime(2026, 12, 19, 12)
        for minutes, phase in [(29, "active"), (30, "resume"), (1440, "expired")]:
            self.assertEqual(session_phase(now-timedelta(minutes=minutes), now, DEFAULT_CONFIG), phase)

    def test_policy_and_sla(self):
        self.assertIsNone(detect_policy_id("What is tomorrow's weather?"))
        source = [{"policy_id":"RET-001", "policy_text":"Return within 30 days."}]
        self.assertFalse(validate_generated_answer("Return within 90 days (RET-001)", source))
        self.assertTrue(validate_generated_answer("Return within 30 days (RET-001)", source))
        start = datetime(2026, 12, 11, 16)
        self.assertEqual(add_business_hours(start, 2), datetime(2026, 12, 14, 10))
        self.assertEqual(get_sla_status("Urgent", start, datetime(2026, 12, 14, 9, 30)), "WARNING")
        self.assertEqual(get_sla_status("Urgent", start, datetime(2026, 12, 14, 10)), "BREACHED")
        self.assertEqual(calculate_priority("critical","high","single",0,"urgent")[0], "Urgent")

if __name__ == "__main__":
    unittest.main()
