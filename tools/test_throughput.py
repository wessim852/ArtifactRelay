import unittest

from throughput_probe import check_phase, summarize


class Throughput(unittest.TestCase):
    def test_concurrent_delivery_uses_wall_time_and_excludes_rejections(self):
        result = summarize([.01, .02, .03, .04], {"proxy_unavailable": 6}, .05)
        self.assertEqual(result["total"], 10)
        self.assertEqual(result["failed"], 6)
        self.assertEqual(result["requests_per_second"], 80)
        self.assertEqual(result["bytes_per_second"], 80 * (1 << 20))
        self.assertEqual(result["p50_ms"], 20)
        self.assertEqual(result["p99_ms"], 40)
        self.assertEqual(result["latency_ms_counts"], {10: 1, 20: 1, 30: 1, 40: 1})

    def test_no_hidden_refills_or_unaccounted_rejections(self):
        phase = {"successes": 3, "rejections": {"overloaded": 1, "proxy_unavailable": 2}}
        check_phase(phase, {"hit": 3, "overloaded": 1})
        check_phase(phase, {"hit": 2, "joins": 1, "overloaded": 1})
        check_phase(phase, {"hit": 2, "overloaded": 1, "pool_exhausted": 1,
                            "origin": 1, "attempts": 1, "stored": 1})
        check_phase(phase, {"hit": 2, "overloaded": 1, "pool_exhausted": 1,
                            "origin": 1, "attempts": 1, "write_pool_exhausted": 1})
        for unexpected in ({"hit": 2}, {"origin": 1}, {"overloaded": 2}, {"attempts": 1}):
            with self.assertRaises(AssertionError):
                check_phase(phase, {"hit": 3, "overloaded": 1, **unexpected})
