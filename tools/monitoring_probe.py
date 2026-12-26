"""Run inside the private, disposable harness. Only bounded summaries leave it."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import sys
import time

from proxy_checks import assert_response, emit, request, wait_for

TARGETS = ("gateway-a", "gateway-b", "origin")


def scrape(target):
    conn = http.client.HTTPConnection(target, 8080, timeout=2)
    try:
        conn.request("GET", "/metrics")
        response = conn.getresponse()
        data = response.read(512 * 1024).decode()
        assert response.status == 200 and len(data) < 512 * 1024
        samples = [line for line in data.splitlines() if line and not line.startswith("#")]
        assert 0 < len(samples) <= 2000
        assert "process_resident_memory_bytes" in data and "go_goroutines" in data
        assert "secret" not in data and all(item["sha256"] not in data for item in artifacts)
        return samples
    finally:
        conn.close()


def fetch(item):
    response = request("proxy", "/artifacts/" + item["sha256"])
    assert_response(response, 200, artifact=item)
    return response["size"]


def ready():
    try:
        return all(request(host, "/readyz")["status"] == 200 for host in TARGETS[:2]) and all(
            request(host, "/metrics")["status"] == 200 for host in TARGETS)
    except OSError:
        return False


def workload():
    wait_for(ready, 30)
    assert_response(request("proxy", "/metrics"), 404, "route_not_found")
    assert_response(request("proxy", "/artifacts/secret?token=secret"), 400, "invalid_request_target")
    assert_response(request("proxy", "/artifacts/" + "0" * 64), 404, "artifact_not_found")
    count = total = 0
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        while time.monotonic() - start < 60:
            total += sum(pool.map(fetch, artifacts[:8]))
            count += 8
            time.sleep(.5)
    samples = {host: scrape(host) for host in TARGETS}
    return {"successes": count, "bytes": total, "seconds": time.monotonic() - start,
            "samples": {host: len(data) for host, data in samples.items()},
            "signals": {host: [s for s in data if s.startswith("artifactrelay_")] for host, data in samples.items()}}


def stopped():
    # Verify cold and warm retrieval during the monitoring outage.
    item = artifacts[12]
    total = fetch(item) + fetch(item)
    return {"successes": 2, "bytes": total, "samples": {host: len(scrape(host)) for host in TARGETS}}


if __name__ == "__main__":
    artifacts = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"]
    emit({"workload": workload, "stopped": stopped}[sys.argv[1]]())
