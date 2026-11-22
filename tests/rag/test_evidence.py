"""Tests of src/rag/evidence.py."""
import unittest

from src.rag.evidence import EVIDENCE_THRESHOLD, has_evidence


class EvidenceTest(unittest.TestCase):
    def test_no_event_score_is_not_evidence(self):
        self.assertFalse(has_evidence(None))

    def test_a_score_at_or_above_the_threshold_is_evidence(self):
        self.assertTrue(has_evidence(EVIDENCE_THRESHOLD))
        self.assertTrue(has_evidence(0.9))

    def test_a_score_below_the_threshold_is_not_evidence(self):
        self.assertFalse(has_evidence(EVIDENCE_THRESHOLD - 0.01))
        self.assertFalse(has_evidence(0.0))

    def test_the_threshold_can_be_overridden(self):
        self.assertTrue(has_evidence(0.3, threshold=0.25))
        self.assertFalse(has_evidence(0.6, threshold=0.7))


if __name__ == "__main__":
    unittest.main()
