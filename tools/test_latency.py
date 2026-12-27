import unittest
from unittest.mock import patch

from latency import aggregate
from latency_probe import measure, summarize


class PairedRetrieval(unittest.TestCase):
    def setUp(self):
        self.item = {"sha256": "a" * 64, "size": 1 << 20}
        self.response = {**self.item, "status": 200, "seconds": .02,
                         "headers": {"Content-Type": "application/octet-stream",
                                     "Content-Length": str(1 << 20), "Cache-Control": "no-store"}}
        self.cold = {"miss": 1, "stored": 1, "attempts": 1, "origin": 1, "peak": 1}
        self.warm = {**self.cold, "hit": 1}

    def run_pair(self, after):
        with patch("latency_probe.counters", side_effect=[{}, self.cold, after]), \
                patch("latency_probe.request", return_value=self.response) as get:
            measure([self.item], self.rows)
            self.assertEqual(get.call_count, 2)

    def test_verified_pair(self):
        self.rows = []
        self.run_pair(self.warm)
        self.assertEqual([r["phase"] for r in self.rows], ["cold", "warm"])
        self.assertEqual(sum(r["bytes"] for r in self.rows), 2 << 20)

    def test_origin_count_alone_cannot_prove_hit(self):
        self.rows = []
        with self.assertRaises(AssertionError):
            self.run_pair(self.cold)
        self.assertEqual(self.rows[-1]["status"], "failed")

    def test_nearest_rank(self):
        rows = [{"seconds": i / 1000, "bytes": 1 << 20} for i in range(1, 257)]
        result = summarize(rows)
        self.assertEqual([result[k] for k in ("p50_ms", "p95_ms", "p99_ms")], [128, 244, 254])
        self.assertEqual(result["successes"], 256)
        self.assertEqual(result["bytes"], 256 << 20)

    def test_repetitions_are_separate_by_delay(self):
        runs = [{"status": "passed", "delay_ms": delay, "summary": {"cold": {"p99_ms": delay + n}},
                 "counts": {}, "peak_bytes": {}, "origin_peak": 1, "elapsed_seconds": 1,
                 "harness_rss_kib": 1, "harness_cpu_usec": 1, "harness_throttled": 0, "max_load_1m": 1,
                 "sockets": {"load": 1, "diagnostic": 1}}
                for delay in (0, 100) for n in (3, 1, 2)]
        result = aggregate(runs)
        self.assertEqual(result[0]["cold p99_ms"], [2, 1, 3])
        self.assertEqual(result[100]["cold p99_ms"], [102, 101, 103])
        with self.assertRaises(AssertionError):
            aggregate(runs[:-1])
