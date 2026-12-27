import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from acceptance import CASES, gate, report
from cache_checks import check_test_events
from stress_probe import check_growth, settled
from monitoring_checks import Monitoring


class GateTest(unittest.TestCase):
    def test_peak_read_stays_outside_the_container(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            for name, value in {"memory.max": "268435456", "memory.peak": "268443648",
                                "cpu.max": "25000 100000", "cpu.stat": "usage_usec 100",
                                "memory.events": "oom 0\noom_kill 0"}.items():
                (path / name).write_text(value)
            case = Mock(spec=Monitoring)
            case.record = {}
            case.profiles = {"grafana": (256, .25)}
            case.cgroups = {"grafana": path}
            with self.assertRaisesRegex(AssertionError, "268443648"):
                Monitoring.resources(case)
            case.compose.assert_not_called()
            self.assertEqual(case.record["service_resources"]["grafana"]["peak_bytes"], 268443648)

    def test_rss_followup_requires_collection_and_settled_heap(self):
        def sample(rss, heap, gc):
            return {"process_resident_memory_bytes": rss, "go_memstats_heap_alloc_bytes": heap,
                    "go_gc_duration_seconds_count": gc, "go_memstats_heap_idle_bytes": 0,
                    "go_memstats_heap_released_bytes": 0, "go_goroutines": 10, "process_open_fds": 12}

        rows = [sample(10, 2, 1), sample(12, 4, 2), sample(14, 2, 3),
                sample(16, 5, 4), sample(18, 2, 5), sample(22, 6, 6)]
        final = sample(21, 7, 6)
        check_growth("gateway-b", rows, final, followup=lambda: sample(18, 2, 7))
        for later in (sample(18, 2, 6), sample(18, 7, 7), sample(23, 2, 7)):
            with self.assertRaises(AssertionError):
                check_growth("gateway-b", rows, final, followup=lambda: later)

    def test_package_without_tests_is_distinct_from_skipped_test(self):
        events = [{"Action": "skip", "Package": "internal/httpserver"},
                  {"Action": "pass", "Package": "cmd/gateway", "Test": "TestGateway"}]
        check_test_events(events, "race")
        with self.assertRaises(AssertionError):
            check_test_events(events + [{"Action": "skip", "Test": "TestRequired"}], "race")
        with self.assertRaises(AssertionError):
            check_test_events(events[:1], "race")

    def test_growth_requires_memory_accounting(self):
        def sample(rss, idle, allocated):
            return {"process_resident_memory_bytes": rss, "go_memstats_heap_idle_bytes": idle,
                    "go_memstats_heap_released_bytes": 0, "go_memstats_heap_alloc_bytes": allocated,
                    "go_goroutines": 10, "process_open_fds": 12}

        rows = [sample(10, 2, 4), sample(11, 3, 4), sample(12, 4, 4)]
        check_growth("gateway-b", rows, sample(13, 5, 4))
        with self.assertRaises(AssertionError):
            check_growth("gateway-b", rows, sample(13, 4, 4))
        with self.assertRaises(AssertionError):
            check_growth("gateway-b", rows, sample(13, 5, 6))

    def test_final_sample_within_repeated_gc_cycles(self):
        def sample(rss, allocated, cycles):
            return {"process_resident_memory_bytes": rss, "go_memstats_heap_alloc_bytes": allocated,
                    "go_gc_duration_seconds_count": cycles, "go_memstats_heap_idle_bytes": 0,
                    "go_memstats_heap_released_bytes": 0, "go_goroutines": 10, "process_open_fds": 12}

        rows = [sample(10, 2, 1), sample(18, 7, 2), sample(12, 3, 3),
                sample(18, 6, 4), sample(14, 1, 5), sample(18, 7, 6)]
        check_growth("gateway-a", rows, sample(18, 6, 6))
        with self.assertRaises(AssertionError):
            check_growth("gateway-a", rows, sample(19, 6, 6))
        with self.assertRaises(AssertionError):
            check_growth("gateway-a", rows, sample(18, 8, 6))
        for row in rows:
            row["go_gc_duration_seconds_count"] = 1
        with self.assertRaises(AssertionError):
            check_growth("gateway-a", rows, sample(18, 6, 1))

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
