import unittest
from unittest.mock import patch

from throughput import remaining_cases, retry_case
from throughput_probe import check_phase, observe_phase, snapshot, summarize
from failure_checks import cache_error_event, record_cache_failure


class Throughput(unittest.TestCase):
    def test_failed_phase_preserves_counters_before_delivery_check(self):
        phase = {"successes": 1, "rejections": {"overloaded": 2}, "gateways": {"a": {"200": 1}}}
        current = {"hit": 1, "origin": 0, "joins": 1, "read_error": 1, "overloaded": 2}
        previous = dict.fromkeys(current, 0)
        with patch("throughput_probe.snapshot", return_value=current):
            with self.assertRaisesRegex(AssertionError, "Unexpected Redis cache errors"):
                observe_phase(("a",), previous, phase)
        self.assertEqual(phase["counters"], current)
        self.assertEqual(phase["delta"]["read_error"], 1)
        self.assertEqual(phase["delta"]["joins"], 1)
        report = {}
        with patch("throughput_probe.snapshot", return_value=current), patch("throughput_probe.scrape",
                return_value=['artifactrelay_active{work="request"} 0']):
            with self.assertRaisesRegex(AssertionError, "Unexpected Redis cache errors"):
                observe_phase(("a",), previous, phase, report)
        self.assertEqual(report["origin_active"], 0)

    def test_continue_after_single_case(self):
        run = {"gateways": 1, "clients": 32, "repeat": 1, "status": "passed"}
        previous = {"status": "passed", "runs": [run]}
        self.assertEqual(remaining_cases(previous), [
            (2, 32, 1), (1, 32, 2), (2, 32, 2), (1, 32, 3), (2, 32, 3),
            (1, 64, 1), (2, 64, 1), (1, 64, 2), (2, 64, 2), (1, 64, 3), (2, 64, 3)])
        run["status"] = "failed"
        with self.assertRaises(ValueError):
            remaining_cases(previous)

    def test_retains_only_bounded_cache_diagnostics(self):
        line = (b'gateway-b-1 | {"msg":"cache","operation":"read","node":"cache-b","outcome":"error",'
                b'"reason":"timeout","shared_id":12,"detail":"private text"}')
        self.assertEqual(cache_error_event(line), {"gateway": "gateway-b-1", "operation": "read",
                         "node": "cache-b", "reason": "timeout", "shared_id": 12})
        self.assertIsNone(cache_error_event(line.replace(b"timeout", b"private text")))
        self.assertIsNone(cache_error_event(line.replace(b"error", b"hit")))
        failures = []
        record_cache_failure(failures, line)
        verified = b'gateway-b-1 | {"msg":"origin_fetch","shared_id":12,"outcome":"ok"}'
        record_cache_failure(failures, verified.replace(b"gateway-b", b"gateway-a"))
        record_cache_failure(failures, verified.replace(b'12', b'13'))
        record_cache_failure(failures, verified.replace(b'"ok"', b'"overloaded"'))
        self.assertNotIn("origin_verified", failures[0])
        record_cache_failure(failures, verified)
        self.assertTrue(failures[0]["origin_verified"])

    def test_retry_selects_only_the_failed_repetition(self):
        runs = [{"gateways": 2, "clients": 64, "repeat": n, "status": "passed"} for n in range(1, 4)]
        runs[-1]["status"] = "failed"
        self.assertEqual(retry_case({"status": "failed", "runs": runs}), (2, 64, 3))
        runs[0]["status"] = "failed"
        with self.assertRaises(ValueError):
            retry_case({"status": "failed", "runs": runs})

    def test_cache_errors_keep_gateway_node_and_operation(self):
        lines = ['artifactrelay_requests_total{route="artifact",status="200"} 0',
                 'artifactrelay_requests_total{route="artifact",status="503"} 0',
                 'artifactrelay_origin_attempts_total 0',
                 'artifactrelay_origin_results_total{outcome="ok"} 0',
                 'artifactrelay_origin_results_total{outcome="overloaded"} 0']
        lines.extend(f'artifactrelay_active{{work="{stage}"}} 0' for stage in ("request", "shared", "origin"))
        lines.extend(['artifactrelay_cache_total{node="cache-a",operation="read",result="error"} 1',
                      'artifactrelay_cache_total{node="cache-b",operation="write",result="error"} 2',
                      'artifactrelay_rejections_total{stage="origin"} 1'])
        detail = {}
        with patch("throughput_probe.scrape", return_value=lines), patch("latency_probe.scrape", return_value=[
                'artifactrelay_requests_total{route="artifact",status="200"} 0', 'artifactrelay_origin_peak 0']):
            totals = snapshot(("gateway-a",), detail)
        self.assertEqual((totals["read_error"], totals["write_error"]), (1, 2))
        self.assertEqual(detail["gateway-a"]["cache_errors"], {"cache-a read": 1, "cache-b write": 2})
        self.assertEqual(detail["gateway-a"]["rejections_by_stage"], {"origin": 1})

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

    def test_origin_socket_rejection_before_http_delivery(self):
        phase = {"successes": 10397, "rejections": {"overloaded": 4}}
        delta = {"hit": 8291, "pool_exhausted": 130, "stored": 111, "joins": 1980,
                 "attempts": 127, "origin": 126, "write_pool_exhausted": 15,
                 "overloaded": 4, "origin_socket": 1}
        check_phase(phase, delta)
        for key in ("origin_socket", "origin", "stored", "attempts", "overloaded"):
            with self.assertRaises(AssertionError):
                check_phase(phase, {**delta, key: delta[key] - 1})

    def test_socket_rejection_requires_matching_origin_outcome(self):
        lines = ['artifactrelay_requests_total{route="artifact",status="200"} 0',
                 'artifactrelay_requests_total{route="artifact",status="503"} 1',
                 'artifactrelay_origin_attempts_total 1',
                 'artifactrelay_origin_results_total{outcome="ok"} 0',
                 'artifactrelay_origin_results_total{outcome="overloaded"} 1',
                 'artifactrelay_rejections_total{stage="origin_socket"} 1']
        lines.extend(f'artifactrelay_active{{work="{stage}"}} 0' for stage in ("request", "shared", "origin"))
        with patch("throughput_probe.scrape", return_value=lines), patch("latency_probe.scrape", return_value=[
                'artifactrelay_requests_total{route="artifact",status="200"} 0', 'artifactrelay_origin_peak 0']):
            self.assertEqual(snapshot(("gateway-a",), {})["origin_socket"], 1)
            lines[4] = 'artifactrelay_origin_results_total{outcome="overloaded"} 0'
            with self.assertRaises(AssertionError):
                snapshot(("gateway-a",), {})
