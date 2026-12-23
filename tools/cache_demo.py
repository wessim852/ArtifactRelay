"""One private gateway/Redis owner slice, with independently logged origin work."""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import http.client
import json
import socket
import sys
import time

REDIS_IMAGE = "redis@sha256:7c001f908c1ff6b7cb87fabf75dce17abea4de0f4a4a1e26d94a43a7c2a4ddb2"
HELLO_DIGEST = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"


class Origin(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        print(json.dumps({"event": "origin_attempt", "path": self.path}), flush=True)
        assert self.path == "/artifacts/" + HELLO_DIGEST
        self.send_response(200)
        self.send_header("Content-Length", "5")
        self.end_headers()
        self.wfile.write(b"hello")

    def log_message(self, *_):
        pass


def probe():
    deadline = time.monotonic() + 30
    for service, port in [("origin", 8080), ("redis", 6379), ("gateway", 8080)]:
        while True:
            try:
                with socket.create_connection((service, port), timeout=1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
    observations = []
    for phase in ["cold", "warm"]:
        connection = http.client.HTTPConnection("gateway", 8080, timeout=5)
        try:
            start = time.monotonic()
            connection.request("GET", "/artifacts/" + HELLO_DIGEST)
            response = connection.getresponse()
            body = response.read(6)
            assert response.status == 200 and body == b"hello", (response.status, body)
            assert hashlib.sha256(body).hexdigest() == HELLO_DIGEST
            assert response.getheader("Content-Length") == "5"
            assert response.getheader("Content-Type") == "application/octet-stream"
            assert response.getheader("Cache-Control") == "no-store"
            observations.append({"phase": phase, "status": response.status,
                                 "elapsed_seconds": time.monotonic() - start})
        finally:
            connection.close()
    print(json.dumps({"synthetic_origin": "five verified bytes; no injected delay",
                      "observations": observations}))


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        HTTPServer(("0.0.0.0", 8080), Origin).serve_forever()
    elif sys.argv[1:] == ["probe"]:
        probe()
    elif not sys.argv[1:]:
        from gateway_demo import demo
        demo(cache=True)
    else:
        raise SystemExit("usage: python tools/cache_demo.py [serve|probe]")
