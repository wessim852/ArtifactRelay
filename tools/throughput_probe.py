"""Closed-loop load in the private harness."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import resource
import threading
import time

from latency_probe import counters, measure
from monitoring_probe import ready, TARGETS
from proxy_checks import assert_response, emit, request, scrape, wait_for


def check_phase(phase, delta):
    if delta.get("read_error") or delta.get("write_error"):
        raise AssertionError(f"Unexpected Redis cache errors: {delta}")
    joins = delta.get("joins", 0)
    attempts = delta.get("attempts", 0)
    # The gateway counts an attempt before acquiring the outbound socket.
    socket_rejections = delta.get("origin_socket", 0)
    fallback = attempts - socket_rejections
    exhausted = delta.get("pool_exhausted", 0)
    skipped = delta.get("write_pool_exhausted", 0)
    expected = {"hit": phase["successes"] - joins - fallback, "joins": joins,
                "attempts": attempts, "origin_socket": socket_rejections,
                "origin": fallback, "stored": fallback - skipped,
                "write_pool_exhausted": skipped,
                "pool_exhausted": exhausted,
                "overloaded": phase["rejections"].get("overloaded", 0)}
    assert 0 <= joins < phase["successes"]
    assert 0 <= socket_rejections <= expected["overloaded"]
    assert attempts <= exhausted <= fallback + expected["overloaded"]
    assert 0 <= skipped <= fallback
    assert expected["hit"] >= 0
    assert delta == {key: value for key, value in expected.items() if value}, (delta, expected)


def summarize(seconds, rejections, elapsed):
    successes = len(seconds)
    failed = sum(rejections.values())
    size = successes << 20
    result = {"total": successes + failed, "successes": successes, "failed": failed,
              "bytes": size, "requests_per_second": successes / elapsed,
              "bytes_per_second": size / elapsed, "elapsed_seconds": elapsed}
    if successes:
        ordered = sorted(seconds)
        result["latency_ms_counts"] = dict(Counter(int(s * 1000) for s in ordered))
        for p in (50, 95, 99):
            result[f"p{p}_ms"] = ordered[math.ceil(p * successes / 100) - 1] * 1000
    return result


def snapshot(gateways, detail=None):
    metrics = {host: dict(line.rsplit(" ", 1) for line in scrape(host)) for host in gateways}
    totals = counters({host: {key: int(value) for key, value in lines.items()
                             if key.startswith(("artifactrelay_cache_total", "artifactrelay_origin_attempts_total",
                                                "artifactrelay_coalesced_total"))}
                       for host, lines in metrics.items()})
    totals["write_pool_exhausted"] = 0
    for host, lines in metrics.items():
        errors = {}
        for key, value in lines.items():
            if not key.startswith("artifactrelay_cache_total") or not int(value):
                continue
            if 'operation="write"' in key and 'result="pool_exhausted"' in key:
                totals["write_pool_exhausted"] += int(value)
            if 'result="error"' in key:
                operation = key.split('operation="')[1].split('"')[0]
                node = key.split('node="')[1].split('"')[0]
                totals[operation + "_error"] += int(value)
                errors[f"{node} {operation}"] = int(value)
        if detail is not None:
            stages = {key.split('stage="')[1].split('"')[0]: int(value) for key, value in lines.items()
                      if key.startswith("artifactrelay_rejections_total{") and int(value)}
            detail[host] = {"cache_errors": errors, "rejections_by_stage": stages}
    assert totals.pop("error", 0) == totals["read_error"] + totals["write_error"]
    totals["pool_exhausted"] -= totals["write_pool_exhausted"]
    if detail is not None:
        successful_origins = 0
        for host, lines in metrics.items():
            counts = {status: int(lines[f'artifactrelay_requests_total{{route="artifact",status="{status}"}}'])
                      for status in ("200", "503")}
            detail[host].update(counts)
            totals["overloaded"] += counts["503"]
            socket_rejections = detail[host]["rejections_by_stage"].get("origin_socket", 0)
            ok = int(lines['artifactrelay_origin_results_total{outcome="ok"}'])
            overloaded = int(lines['artifactrelay_origin_results_total{outcome="overloaded"}'])
            assert socket_rejections == overloaded <= counts["503"], (host, socket_rejections, overloaded)
            assert int(lines["artifactrelay_origin_attempts_total"]) == ok + overloaded
            detail[host]["origin_results"] = {"ok": ok, "overloaded": overloaded}
            totals["origin_socket"] += socket_rejections
            successful_origins += ok
            for stage in ("request", "shared", "origin"):
                assert int(lines[f'artifactrelay_active{{work="{stage}"}}']) == 0, (host, stage)
        assert successful_origins == totals["origin"]
    return totals


def observe_phase(gateways, previous, phase, report=None):
    current = snapshot(gateways, phase.setdefault("gateways", {}))
    phase["counters"] = current
    delta = phase["delta"] = {key: value - previous[key] for key, value in current.items()
                              if key != "peak" and value != previous[key]}
    if report is not None:
        origin = dict(line.rsplit(" ", 1) for line in scrape("origin"))
        report["origin_active"] = int(origin['artifactrelay_active{work="request"}'])
        assert report["origin_active"] == 0
    # Preserve the original cache failure even if a caller joined rejected work.
    check_phase(phase, delta)
    delivered = sum(row["200"] for row in phase["gateways"].values())
    assert delivered == current["hit"] + current["origin"] + current["joins"], (delivered, current)
    return current


def cpu():
    return {key: int(value) for key, value in
            (line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())}


def load(items, clients, duration, phase):
    start = 0
    stop = threading.Event()
    seconds = [[] for _ in range(clients)]
    rejected = [Counter() for _ in seconds]
    failures = phase["errors"] = []

    def begin():
        nonlocal start
        start = time.monotonic()

    barrier = threading.Barrier(clients, action=begin, timeout=10)

    def client(index):
        cursor = index
        barrier.wait()
        while not stop.is_set() and time.monotonic() < start + duration:
            item = items[cursor % len(items)]
            cursor += 1
            try:
                result = request("proxy", "/artifacts/" + item["sha256"])
                if result["status"] == 200:
                    result.pop("prefix")
                if result["status"] == 503:
                    code = json.loads(result["prefix"])["error"]
                    assert code in ("overloaded", "proxy_unavailable"), result
                    assert_response(result, 503, code)
                    rejected[index][code] += 1
                else:
                    assert_response(result, 200, artifact=item)
                    seconds[index].append(result["seconds"])
                assert len(seconds[index]) + sum(rejected[index].values()) <= 1000000 // clients
            except Exception as error:
                failures.append({"client": index, "sha256": item["sha256"], "error": repr(error)[:512]})
                stop.set()

    before = cpu()
    with ThreadPoolExecutor(max_workers=clients) as pool:
        list(pool.map(client, range(clients)))
    phase["stop"] = time.monotonic()
    elapsed = phase["stop"] - start
    after = cpu()
    phase["cpu"] = {key: after[key] - before[key] for key in after}
    phase["started"] = start
    phase["rejections"] = dict(sum(rejected, Counter()))
    phase.update(summarize([s for samples in seconds for s in samples], phase["rejections"], elapsed))
    phase["total"] += len(failures)
    phase["failed"] += len(failures)
    assert not failures and phase["successes"] and duration <= elapsed <= duration + 10, (
        len(failures), phase["successes"], elapsed)


def run(count, clients):
    report = {"prewarm": [], "phases": {}}
    try:
        gateways = TARGETS[:count]
        wait_for(lambda: ready(gateways), 30)
        items = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"][:32]
        assert len({item["sha256"] for item in items}) == 32
        assert all(item["size"] == 1 << 20 for item in items)
        measure(items, report["prewarm"], lambda: snapshot(gateways))
        previous = snapshot(gateways, report.setdefault("gateways", {}))
        report["baseline"] = previous
        assert previous["peak"] == 1 and previous["origin"] == previous["attempts"] == 32
        assert sum(row["200"] for row in report["gateways"].values()) == 64
        for name, duration in (("warmup", 5), ("measured", 30)):
            phase = report["phases"][name] = {}
            load(items, clients, duration, phase)
            previous = observe_phase(gateways, previous, phase, report if name == "measured" else None)
    finally:
        report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        emit(report)
