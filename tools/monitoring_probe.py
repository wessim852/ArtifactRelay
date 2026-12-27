"""Run inside the private, disposable harness. Only bounded summaries leave it."""
from concurrent.futures import ThreadPoolExecutor
import re
import json
from pathlib import Path
import sys
import time

from proxy_checks import assert_response, emit, request, scrape, wait_for

TARGETS = ("gateway-a", "gateway-b", "origin")


def checked_samples(target):
    samples = scrape(target)
    data = "\n".join(samples)
    assert "process_resident_memory_bytes" in data and "go_goroutines" in data
    assert "secret" not in data and not re.search(r"[a-fA-F0-9]{64}", data)
    for line in samples:
        if line.startswith("artifactrelay_"):
            assert "/" not in line and len(line) <= 512, line
    return samples


def fetch(item):
    response = request("proxy", "/artifacts/" + item["sha256"])
    assert_response(response, 200, artifact=item)
    return response["size"]


def ready(gateways=TARGETS[:2]):
    try:
        return all(request(host, "/readyz")["status"] == 200 for host in gateways) and all(
            request(host, "/metrics")["status"] == 200 for host in (*gateways, "origin"))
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
    samples = {host: checked_samples(host) for host in TARGETS}
    return {"successes": count, "bytes": total, "seconds": time.monotonic() - start,
            "samples": {host: len(data) for host, data in samples.items()},
            "signals": {host: [s for s in data if s.startswith("artifactrelay_")] for host, data in samples.items()}}


def stopped():
    # Verify cold and warm retrieval during the monitoring outage.
    item = artifacts[12]
    total = fetch(item) + fetch(item)
    return {"successes": 2, "bytes": total, "samples": {host: len(checked_samples(host)) for host in TARGETS}}


def run(mode):
    global artifacts
    artifacts = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"]
    emit({"workload": workload, "stopped": stopped}[mode]())


if __name__ == "__main__":
    run(sys.argv[1])
