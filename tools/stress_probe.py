"""Private 128-client stress workload. Run only inside the capped harness."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
from pathlib import Path
import socket
import statistics
import threading
import time

import monitoring_probe as metrics
from proxy_checks import emit, load_client


CLIENTS = 128
DURATION = 60


@load_client.reserve()
def client(index, barrier, artifact):
    start = time.monotonic()
    with socket.create_connection(("proxy", 8080), timeout=10) as conn:
        if index < 32:
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        barrier.wait(timeout=5)
        conn.sendall(f"GET /artifacts/{artifact['sha256']} HTTP/1.1\r\nHost: proxy\r\n"
                     "Connection: close\r\n\r\n".encode())
        barrier.wait(timeout=5)
        remaining = 10 - (time.monotonic() - start)
        assert remaining > 0, "client guard expired"
        conn.settimeout(remaining)
        if index >= 96:
            return "churn", 0, time.monotonic() - start
        response = http.client.HTTPResponse(conn)
        response.begin()
        assert response.getheader("Cache-Control") == "no-store"
        if response.status == 503:
            error = json.loads(response.read(128))["error"]
            assert error in ("overloaded", "proxy_unavailable"), error
            return error, 0, time.monotonic() - start
        assert response.status == 200 and response.length == artifact["size"], response.status
        assert response.getheader("Content-Type") == "application/octet-stream"
        digest = hashlib.sha256()
        total = 0
        while response.length:
            remaining = 10 - (time.monotonic() - start)
            assert remaining > 0, "client guard expired"
            conn.settimeout(remaining)
            data = response.read(32768)
            assert data, ("truncated body", index, total, time.monotonic() - start)
            total += len(data)
            digest.update(data)
            if index < 32:
                time.sleep(.025)
        assert total == artifact["size"] and digest.hexdigest() == artifact["sha256"]
        return ("slow" if index < 32 else "fast"), total, time.monotonic() - start


def sample():
    result = {}
    for host in metrics.TARGETS:
        rows = [line.rsplit(" ", 1) for line in metrics.checked_samples(host)]
        result[host] = {name: float(value) for name, value in rows
                        if name.startswith(("artifactrelay_active", "artifactrelay_origin_attempts_total",
                                            'artifactrelay_requests_total{route="artifact"',
                                            "artifactrelay_origin_peak", "artifactrelay_cache_total",
                                            "go_goroutines", "go_memstats_heap_alloc_bytes",
                                            "go_memstats_heap_idle_bytes", "go_memstats_heap_released_bytes",
                                            "go_gc_duration_seconds_count", "process_open_fds", "process_resident_memory_bytes",
                                            "process_cpu_seconds_total"))}
    return result


def settled(snapshot):
    for host in metrics.TARGETS:
        stages = ("request",) if host == "origin" else ("request", "shared", "origin")
        if any(snapshot[host][f'artifactrelay_active{{work="{stage}"}}'] for stage in stages):
            return False
    return True


def check_growth(host, samples, final, followup=None):
    width = len(samples) // 3
    assert width > 0, "insufficient samples for a resource trend"

    def trend(key):
        values = [row[key] for row in samples]
        return [statistics.median(values[i * width:(i + 1) * width]) for i in range(3)] + [final[key]]

    for key in ("process_open_fds", "go_goroutines", "process_resident_memory_bytes"):
        series = trend(key)
        if not series[0] < series[1] < series[2] < series[3]:
            continue
        if key == "process_resident_memory_bytes":
            # HeapAlloc includes garbage awaiting collection. A single sample
            # between collections can be high even when the heap keeps resetting.
            cycles = "go_gc_duration_seconds_count"
            heap = "go_memstats_heap_alloc_bytes"
            if cycles in final:
                windows = [samples[i * width:(i + 1) * width] for i in range(3)]
                floors = [min(row[heap] for row in window) for window in windows]
                if (all(window[-1][cycles] > window[0][cycles] for window in windows)
                        and floors[-1] <= floors[0]
                        and final[heap] <= max(row[heap] for row in windows[-1])
                        and final[key] <= max(row[key] for row in windows[-1])):
                    continue
            # Idle heap pages that Go has yet to release can remain resident.
            # Require the increase to be accounted for and live allocations to settle.
            idle = trend("go_memstats_heap_idle_bytes")
            released = trend("go_memstats_heap_released_bytes")
            allocated = trend("go_memstats_heap_alloc_bytes")
            residual = [rss - (free - returned) for rss, free, returned in zip(series, idle, released)]
            if residual[-1] <= residual[0] and allocated[-1] <= max(allocated[:3]):
                continue
            if followup and cycles in final:
                later = followup()
                if (later[cycles] > final[cycles] and later[heap] < final[heap]
                        and later[heap] <= max(row[heap] for row in windows[-1])
                        and later[key] <= max(row[key] for row in windows[-1])):
                    check_growth(host, samples, later)
                    continue
        raise AssertionError(("unexplained growth", host, key, series))


def stress(report):
    metrics.artifacts = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"]
    artifact = next(item for item in metrics.artifacts if item["size"] == 1 << 20)
    metrics.wait_for(metrics.ready, 30)
    metrics.fetch(artifact)
    report.update(artifact=artifact, baseline=sample(), rounds=[], results=Counter(), bytes=0)
    durations = {"slow": [], "fast": [], "rejected": []}
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=CLIENTS) as pool:
        while time.monotonic() - start < DURATION:
            barrier = threading.Barrier(CLIENTS)
            jobs = [pool.submit(client, i, barrier, artifact) for i in range(CLIENTS)]
            counts = Counter()
            errors = []
            for index, job in enumerate(jobs):
                if job.exception() is not None:
                    errors.append((index, repr(job.exception())[:180]))
                    continue
                outcome, size, elapsed = job.result()
                assert elapsed <= 10, (outcome, elapsed)
                if outcome != "churn":
                    durations[outcome if size else "rejected"].append(elapsed)
                counts[outcome] += 1
                report["bytes"] += size
            report["results"].update(counts)
            if errors:
                report["errors"] = errors
                report["failure_snapshot"] = sample()
                raise AssertionError(errors[0])
            current = sample()
            report["rounds"].append({"elapsed": time.monotonic() - start, "counts": counts,
                                     "cpu": Path("/sys/fs/cgroup/cpu.stat").read_text(),
                                     "memory": int(Path("/sys/fs/cgroup/memory.current").read_text()),
                                     "services": {host: {k: v for k, v in values.items()
                                                         if not k.startswith(("artifactrelay_cache_total",
                                                                              "artifactrelay_requests_total"))}
                                                  for host, values in current.items()}})
    stop = time.monotonic()
    report["stop"] = stop
    report["seconds"] = stop - start
    report["latency_seconds"] = {}
    for kind, times in durations.items():
        if times:
            ranked = sorted(times)
            report["latency_seconds"][kind] = {
                "p50": statistics.median(times), "p95": ranked[(95 * len(times) - 1) // 100],
                "p99": ranked[(99 * len(times) - 1) // 100], "max": ranked[-1]}
    report["cleanup"] = []
    while True:
        snapshot = sample()
        elapsed = time.monotonic() - stop
        report["cleanup"].append({"elapsed": elapsed, "services": snapshot})
        assert elapsed <= 6, "work did not settle within six seconds"
        if settled(snapshot):
            break
        time.sleep(.1)
    counts = report["results"]
    assert all(counts[key] for key in ("slow", "fast", "churn")), counts
    assert counts["overloaded"] + counts["proxy_unavailable"] > 0, counts
    assert load_client.peak == CLIENTS
    attempts = sum(snapshot[h]["artifactrelay_origin_attempts_total"] for h in metrics.TARGETS[:2])
    received = sum(v for k, v in snapshot["origin"].items()
                   if k.startswith('artifactrelay_requests_total{route="artifact"'))
    assert attempts == received == 1, (attempts, received)
    report["generator"] = dict(line.split() for line in report["rounds"][-1]["cpu"].splitlines())
    report["generator"]["throttled"] = int(report["generator"]["nr_throttled"]) > 0


def run():
    evidence = {}
    try:
        stress(evidence)
    finally:
        emit(evidence)


if __name__ == "__main__":
    run()
