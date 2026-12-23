"""Explicit faulty wire responses through the existing private gateway harness."""
import http.client
import json
import socket
import sys
import time

HELLO_DIGEST = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
HEAD = "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n"
# Each part is [delay before send in seconds, exact wire text].
SCENARIOS = {
    "absent": {"parts": [[0, "HTTP/1.1 404 Missing\r\nContent-Length: 1000000\r\n\r\n"]], "stall": True, "status": 404, "code": "artifact_not_found"},
    "failure": {"parts": [[0, "HTTP/1.1 500 Fault\r\nContent-Length: 1000000\r\n\r\n"]], "stall": True, "status": 502, "code": "origin_failure"},
    "redirect": {"parts": [[0, "HTTP/1.1 302 Found\r\nLocation: http://origin:8080/must-not-follow\r\nContent-Length: 0\r\n\r\n"]], "status": 502, "code": "origin_failure"},
    "delayed_headers": {"parts": [[2.3, HEAD + "hello"]], "status": 504, "code": "retrieval_timeout"},
    "stalled_body": {"parts": [[0, HEAD + "hell"]], "stall": True, "status": 504, "code": "retrieval_timeout"},
    "slow_body": {"parts": [[0, HEAD], *[[0.5, b] for b in "hello"]], "status": 504, "code": "retrieval_timeout"},
    "cumulative_budget": {"parts": [[0.9, HEAD + "hell"], [1.3, "o"]], "status": 504, "code": "retrieval_timeout"},
    "premature_close": {"parts": [[0, HEAD + "hell"]], "status": 502, "code": "origin_failure"},
    "corruption": {"parts": [[0, HEAD + "jello"]], "status": 502, "code": "origin_invalid_artifact"},
    "declared_oversize": {"parts": [[0, "HTTP/1.1 200 OK\r\nContent-Length: 1048577\r\n\r\n"]], "stall": True, "status": 502, "code": "origin_invalid_artifact"},
    "actual_oversize": {"parts": [[0, "HTTP/1.1 200 OK\r\n\r\n"]], "actual_bytes": (1 << 20) + 1, "status": 502, "code": "origin_invalid_artifact"},
    "refused": {"parts": [], "status": 502, "code": "origin_failure"},
}


def serve(scenario):
    config = SCENARIOS[scenario]
    if scenario == "refused":
        while True:
            time.sleep(60)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("0.0.0.0", 8080))
        listener.listen(4)
        while True:
            connection, peer = listener.accept()
            with connection:
                connection.settimeout(4)
                request = b""
                try:
                    while b"\r\n\r\n" not in request and len(request) < 4096:
                        data = connection.recv(4096 - len(request))
                        if not data:
                            break
                        request += data
                    if not request:
                        continue  # Readiness connection, not an origin attempt.
                    print(json.dumps({"event": "attempt", "scenario": scenario, "peer": str(peer), "request": request.decode("ascii"),
                                      "started_monotonic": time.monotonic()}), flush=True)
                    if not request.startswith(("GET /artifacts/" + HELLO_DIGEST + " HTTP/1.1\r\n").encode()):
                        connection.sendall(b"HTTP/1.1 404 Missing\r\nContent-Length: 0\r\n\r\n")
                        continue
                    for delay, wire in config["parts"]:
                        time.sleep(delay)
                        connection.sendall(wire.encode("ascii"))
                    if "actual_bytes" in config:
                        connection.sendall(b"x" * config["actual_bytes"])
                    if config.get("stall"):
                        assert connection.recv(1) == b"", "gateway sent extra origin bytes"
                except OSError as error:
                    print(str(error), file=sys.stderr, flush=True)
                finally:
                    if request:
                        print(json.dumps({"event": "closed", "peer": str(peer), "closed_monotonic": time.monotonic()}), flush=True)


def probe(scenario):
    config = SCENARIOS[scenario]
    deadline = time.monotonic() + 30
    for service in (["gateway"] if scenario == "refused" else ["origin", "gateway"]):
        while True:
            try:
                with socket.create_connection((service, 8080), timeout=1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
    attempts = []
    passed = False
    try:
        for _ in range(3):
            connection = http.client.HTTPConnection("gateway", 8080, timeout=4)
            start = time.monotonic()
            try:
                connection.request("GET", "/artifacts/" + HELLO_DIGEST)
                response = connection.getresponse()
                body = response.read(1024)
                elapsed = time.monotonic() - start
                attempts.append({"status": response.status, "body": body.decode("ascii"), "elapsed_seconds": elapsed})
                assert response.status == config["status"], attempts[-1]
                assert body == ('{"error":"' + config["code"] + '"}\n').encode(), attempts[-1]
                assert response.getheader("Cache-Control") == "no-store"
                assert response.getheader("Content-Type") == "application/json"
                if config["status"] == 504:
                    assert 1.8 <= elapsed <= 2.2, attempts[-1]
                else:
                    assert elapsed < 1, attempts[-1]
            finally:
                connection.close()
            # Let the single late sender settle before the next independent request.
            time.sleep(0.6)
        time.sleep(1)
        passed = True
    finally:
        print(json.dumps({"scenario": scenario, "attempts": attempts, "passed": passed}), flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in {"serve", "probe"} and sys.argv[2] in SCENARIOS:
        {"serve": serve, "probe": probe}[sys.argv[1]](sys.argv[2])
    elif not sys.argv[1:]:
        from gateway_demo import demo
        for _ in range(3):
            for name in SCENARIOS:
                demo(name)
    else:
        raise SystemExit("usage: python tools/origin_faults.py [serve|probe SCENARIO]")
