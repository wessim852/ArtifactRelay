"""Private ticket08 origin/stock-peer fixtures; never part of the public stack."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import threading
import time


class State:
    def __init__(self):
        self.condition = threading.Condition()
        self.mode = "normal"
        self.hold = False
        self.observed = False
        self.attempts = []
        self.active = 0


state = State()


class Control(BaseHTTPRequestHandler):
    def do_GET(self):
        with state.condition:
            established = sum(line.split()[1].endswith(":1F90") and line.split()[3] == "01"
                              for line in Path("/proc/net/tcp").read_text().splitlines()[1:])
            body = json.dumps({"attempts": state.attempts, "active": state.active,
                               "established": established, "observed": state.observed}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        assert 0 <= size <= 1024
        config = json.loads(self.rfile.read(size))
        with state.condition:
            if config.get("reset"):
                assert state.active == 0, "cannot reset an active scenario"
                state.attempts.clear()
                state.observed = False
            if config.get("observed"):
                assert state.hold and state.active == 2
                state.observed = True
            state.mode = config.get("mode", state.mode)
            state.hold = config.get("hold", state.hold)
            state.condition.notify_all()
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_):
        pass


class Fixture(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Probe-Backend", socket.gethostname())
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        assert sys.argv[1] == "peer"
        self.do_GET()

    def do_GET(self):
        with state.condition:
            assert len(state.attempts) < 4096, "fixture observation cap"
            state.attempts.append({"path": self.path, "peer": self.client_address[0], "time": time.monotonic()})
            state.active += 1
            mode = self.headers.get("X-Probe-Mode", state.mode)
            deadline = time.monotonic() + 9
            while state.hold:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                state.condition.wait(remaining)
        try:
            if mode == "drop":
                self.close_connection = True
                return
            if mode == "protocol":
                self.connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: invalid\r\n\r\n")
                self.close_connection = True
                return
            if mode == "legacy-status":
                self.connection.sendall(b"HTTP/1.1 broken\r\n\r\n")
                self.close_connection = True
                return
            if mode == "timeout":
                time.sleep(7)
                self.close_connection = True
                return
            if mode == "committed":
                self.connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\nCache-Control: no-store\r\n\r\nabc")
                self.close_connection = True
                return
            if mode.startswith("app"):
                status = int(mode[3:])
                self.reply(status, json.dumps({"error": "fixture_" + str(status)}).encode())
                return
            if sys.argv[1] == "peer":
                self.reply(200, b'{"ok":true}')
                return
            digest = self.path.removeprefix("/artifacts/")
            path = Path("/corpus") / digest
            if len(digest) != 64 or not path.is_file() or mode == "absent":
                self.reply(404, b'{"error":"absent"}')
                return
            size = path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Length", str((1 << 20) + 1 if mode == "oversized" else size))
            self.end_headers()
            if mode == "delayed":
                time.sleep(2.5)
            elif mode == "corrupt":
                self.wfile.write(b"x" * size)
            elif mode == "truncated":
                self.wfile.write(b"x")
            elif mode == "normal":
                with path.open("rb") as source:
                    while chunk := source.read(32768):
                        self.wfile.write(chunk)
            self.close_connection = True
        except (OSError, ValueError):
            self.close_connection = True
        finally:
            with state.condition:
                state.active -= 1
                state.condition.notify_all()

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    assert sys.argv[1:] in [["origin"], ["peer"]]
    controls = ThreadingHTTPServer(("0.0.0.0", 8081), Control)
    threading.Thread(target=controls.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8080), Fixture).serve_forever()
