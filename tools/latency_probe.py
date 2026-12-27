"""Sequential paired retrieval inside the private harness."""
from collections import Counter
import json
import math
from pathlib import Path
import resource
import time

from monitoring_probe import ready
from proxy_checks import assert_response, emit, request, scrape, wait_for, work_counters


def counters(gateways=None):
    totals = Counter()
    for gateway in (gateways or work_counters()).values():
        for key, value in gateway.items():
            if key.startswith("artifactrelay_cache_total"):
                outcome = key.split('result="')[1].split('"')[0]
                totals[outcome] += value
            elif key == "artifactrelay_origin_attempts_total":
                totals["attempts"] += value
            elif key == "artifactrelay_coalesced_total":
                totals["joins"] += value
    origin = dict(line.rsplit(" ", 1) for line in scrape("origin"))
    totals["origin"] = sum(int(value) for key, value in origin.items()
                           if key.startswith('artifactrelay_requests_total{route="artifact",'))
    assert totals["origin"] == int(origin['artifactrelay_requests_total{route="artifact",status="200"}'])
    totals["peak"] = int(origin["artifactrelay_origin_peak"])
    return totals


def measure(items, rows, read=None):
    read = read or counters
    previous = read()
    assert not any(previous.values()), previous
    for item in items:
        for phase in ("cold", "warm"):
            row = {"sha256": item["sha256"], "phase": phase, "status": "failed"}
            rows.append(row)
            result = request("proxy", "/artifacts/" + item["sha256"])
            row.update(seconds=result["seconds"], bytes=result["size"], http=result["status"])
            assert_response(result, 200, artifact=item)
            # The origin can finish its accounting just after the last body byte.
            def observed():
                snapshot = read()
                if snapshot["origin"] >= previous.get("origin", 0) + (phase == "cold"):
                    return snapshot

            current = wait_for(observed)
            delta = {key: value - previous.get(key, 0) for key, value in current.items()
                     if key != "peak" and value != previous.get(key, 0)}
            row["delta"] = delta
            expected = {"miss": 1, "stored": 1, "attempts": 1, "origin": 1} if phase == "cold" else {"hit": 1}
            assert delta == expected, (phase, delta)
            row["status"] = "passed"
            previous = current
    return previous["peak"]


def summarize(rows):
    seconds = sorted(row["seconds"] for row in rows)
    total = sum(seconds)
    size = sum(row["bytes"] for row in rows)
    return {"successes": len(rows), "bytes": size,
            "requests_per_second": len(rows) / total, "bytes_per_second": size / total,
            **{f"p{p}_ms": seconds[math.ceil(p * len(rows) / 100) - 1] * 1000 for p in (50, 95, 99)}}


def run():
    report = {"observations": []}
    try:
        wait_for(ready, 30)
        items = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"][:256]
        assert len({item["sha256"] for item in items}) == 256
        assert all(item["size"] == 1 << 20 for item in items)
        rows = report["observations"]
        start = time.monotonic()
        report["origin_peak"] = measure(items, rows)
        report["elapsed_seconds"] = time.monotonic() - start
        assert report["origin_peak"] == 1
    finally:
        report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        report["cpu_stat"] = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
        report["failures"] = sum(row["status"] == "failed" for row in report["observations"])
        report["summary"] = {}
        for phase in ("cold", "warm"):
            selected = [row for row in report["observations"] if row["phase"] == phase]
            passed = [row for row in selected if row["status"] == "passed"]
            if passed:
                report["summary"][phase] = {**summarize(passed), "failures": len(selected) - len(passed)}
        emit(report)
