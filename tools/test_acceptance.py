import unittest

from acceptance import CASES, gate, report
from stress_probe import settled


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

    def test_report_requires_every_check(self):
        cases = {name: [] for name in CASES}
        gates = dict.fromkeys(CASES, "passed")
        gates.update(go="passed", storage="passed", race="incomplete")
        output = report(dict(run="test", cases=cases, gates=gates, go=[], status="incomplete"))
        self.assertIn("Fixtures, identity, size boundaries, verified bytes before delivery | api, go, race | incomplete", output)

    def test_cleanup_needs_all_gauges(self):
        rows = {host: {'artifactrelay_active{work="request"}': 0} for host in ("origin", "gateway-a", "gateway-b")}
        for host in ("gateway-a", "gateway-b"):
            rows[host].update({'artifactrelay_active{work="shared"}': 0, 'artifactrelay_active{work="origin"}': 0})
        self.assertTrue(settled(rows))
        rows["gateway-a"]['artifactrelay_active{work="shared"}'] = 1
        self.assertFalse(settled(rows))
        rows["gateway-a"].clear()
        with self.assertRaises(KeyError):
            settled(rows)
