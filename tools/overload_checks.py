"""Ticket07: fresh-baseline race probes and a private, capped failure campaign."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
import socket
import sys
import threading
import time


def serve():
    lock = threading.Lock()
    state = {"status": 500, "attempts": 0, "active": 0, "peak": 0}

    class Origin(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path.startswith("/control/"):
                with lock:
                    state["status"] = int(self.path.rsplit("/", 1)[1])
                body, status = b"", 200
            elif self.path == "/stats":
                with lock:
                    body = json.dumps(state).encode()
                status = 200
            else:
                with lock:
                    state["attempts"] += 1
                    state["active"] += 1
                    state["peak"] = max(state["peak"], state["active"])
                    status = state["status"]
                body = b""
            try:
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
            finally:
                if self.path.startswith("/artifacts/"):
                    with lock:
                        state["active"] -= 1
                self.close_connection = True

    ThreadingHTTPServer(("0.0.0.0", 8080), Origin).serve_forever()


def probe():
    deadline = time.monotonic() + 30
    for service in ("origin", "gateway"):
        while True:
            try:
                with socket.create_connection((service, 8080), timeout=1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)

    def request(service, path):
        connection = http.client.HTTPConnection(service, 8080, timeout=10)
        start = time.monotonic()
        try:
            connection.request("GET", path, headers={"Connection": "close"})
            response = connection.getresponse()
            body = response.read(101)
            assert len(body) <= 100 or service == "origin", (response.status, body)
            return response.status, body, time.monotonic() - start
        finally:
            connection.close()

    rounds = []
    for index, failure in enumerate((500, 404, 500)):
        request("origin", "/control/" + str(failure))
        before = json.loads(request("origin", "/stats")[1])
        expected_status = 404 if failure == 404 else 502
        expected_body = b'{"error":"artifact_not_found"}\n' if failure == 404 else b'{"error":"origin_failure"}\n'
        for _ in range(16):
            status, body, _ = request("gateway", "/artifacts/" + "0" * 64)
            assert (status, body) == (expected_status, expected_body), (status, body)
        after_serial = json.loads(request("origin", "/stats")[1])
        assert after_serial["attempts"] - before["attempts"] == 16, after_serial
        with ThreadPoolExecutor(max_workers=32) as clients:
            results = list(clients.map(lambda i: request("gateway", "/artifacts/" + f"{index * 128 + i:064x}"), range(128)))
        for status, body, _ in results:
            assert (status, body) in ((expected_status, expected_body), (503, b'{"error":"overloaded"}\n')), (status, body)
        stop = time.monotonic()
        while True:
            stats = json.loads(request("origin", "/stats")[1])
            if stats["active"] == 0:
                break
            assert time.monotonic() - stop < 6, stats
            time.sleep(0.01)
        assert stats["attempts"] - after_serial["attempts"] <= 128, stats
        assert stats["peak"] <= 4, stats
        rounds.append({"failure": failure, "stats": stats, "cleanup_seconds": time.monotonic() - stop,
                       "responses": {str(code): sum(r[0] == code for r in results) for code in (404, 502, 503)},
                       "max_latency_seconds": max(r[2] for r in results)})
    print(json.dumps({"rounds": rounds, "clients": 32, "requests": 432}))


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        serve()
    elif sys.argv[1:] == ["probe"]:
        probe()
    elif not sys.argv[1:]:
        from cache_checks import main
        from gateway_demo import demo
        for repetition in range(3):
            main(routing=True, full=repetition == 2, overload=True)
            demo(overload=True)
    else:
        raise SystemExit("usage: python tools/overload_checks.py [serve|probe]")
