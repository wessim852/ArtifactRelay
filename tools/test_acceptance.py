import unittest

from acceptance import gate


class GateTest(unittest.TestCase):
    def test_needs_each_repetition(self):
        self.assertEqual(gate(["passed", "passed"]), "incomplete")
        self.assertEqual(gate(["passed", "passed", "passed"]), "passed")
        self.assertEqual(gate(["passed", "invalid", "passed"]), "incomplete")
        self.assertEqual(gate(["passed", "invalid", "passed", "passed"]), "passed")

    def test_preserves_failure(self):
        self.assertEqual(gate(["product-failed", "passed", "passed", "passed"]), "failed")
        self.assertEqual(gate(["cleanup-failed", "passed", "passed", "passed"]), "incomplete")
        self.assertEqual(gate([], 1), "incomplete")
        self.assertEqual(gate(["passed"], 1), "passed")
