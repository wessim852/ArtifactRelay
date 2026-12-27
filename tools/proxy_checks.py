"""Ticket08: public proxy/direct HTTP checks against an owned Compose stack."""
import os
import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import uuid

from origin_demo import GO_IMAGE
from origin_demo import CLIENT_IMAGE

PROXY_PROFILE = (64, .25)


class Sockets:
    def __init__(self, limit):
        self.limit = limit
        self.lock = threading.Lock()
        self.active = self.peak = 0

    @contextmanager
    def reserve(self, count=1):
        with self.lock:
            if self.active + count > self.limit:
                raise RuntimeError("harness socket capacity exhausted")
            self.active += count
            self.peak = max(self.peak, self.active)
        try:
            yield
        finally:
            with self.lock:
                self.active -= count


load_client = Sockets(128)
diagnostic_client = Sockets(8)


def emit(observations):
    limits = {name: Path("/sys/fs/cgroup", name).read_text().strip()
              for name in ["memory.max", "memory.peak", "memory.events", "cpu.max"]}
    events = dict(line.split() for line in limits["memory.events"].splitlines())
    quota, period = map(int, limits["cpu.max"].split())
    observations["harness_resources"] = limits
    observations["socket_peaks"] = {"load": load_client.peak, "diagnostic": diagnostic_client.peak}
    print(json.dumps(observations), flush=True)
    if (int(limits["memory.max"]) != 512 << 20 or int(limits["memory.peak"]) > (512 << 20) + os.sysconf("SC_PAGE_SIZE")
            or events["oom"] != "0" or events["oom_kill"] != "0" or quota / period != 2):
        raise RuntimeError(f"invalid harness resources: {limits}")
    if load_client.active or diagnostic_client.active:
        raise RuntimeError("harness socket leak")


class UnbufferedSocket:
    def __init__(self, transport):
        self.transport = transport

    def makefile(self, *_):
        # Keep HTTPResponse from reading the next pipelined response ahead.
        return self.transport.makefile("rb", buffering=0)


def wire_response(transport):
    response = http.client.HTTPResponse(UnbufferedSocket(transport))
    response.begin()
    prefix, size = b"", 0
    while True:
        try:
            chunk = response.read(32768)
        except ConnectionResetError:
            break
        if not chunk:
            break
        size += len(chunk)
        assert size < 32768
        prefix = (prefix + chunk)[:128]
    return {"status": response.status, "prefix": prefix.decode(errors="replace")}


@load_client.reserve()
def request(host, path, method="GET", headers=None, wire=None, port=8080, guard=10):
    started = time.monotonic()
    connection = http.client.HTTPConnection(host, port, timeout=guard)
    connection.connect()
    transport = connection.sock

    def expire():
        try:
            transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    timer = threading.Timer(max(0, guard - (time.monotonic() - started)), expire)
    timer.daemon = True
    timer.start()
    try:
        if wire is None:
            connection.request(method, path, headers=headers or {})
        else:
            transport.sendall(wire)
        if wire is None:
            response = connection.getresponse()
        else:
            response = http.client.HTTPResponse(transport, method=method)
            response.begin()
        digest = hashlib.sha256()
        size, prefix = 0, b""
        while True:
            try:
                chunk = response.read1(32768)
            except ConnectionResetError:
                if wire is None:
                    raise
                break
            if not chunk:
                break
            size += len(chunk)
            assert size <= (1 << 20) + 1, "unbounded response"
            digest.update(chunk)
            prefix = (prefix + chunk)[:128]
        return {"status": response.status, "headers": dict(response.getheaders()),
                "size": size, "sha256": digest.hexdigest(), "prefix": prefix.decode("utf-8", errors="replace"),
                "seconds": time.monotonic() - started}
    finally:
        timer.cancel()
        connection.close()


def assert_response(result, status, code=None, artifact=None):
    assert result["status"] == status, result
    headers = {k.lower(): v for k, v in result["headers"].items()}
    assert headers.get("cache-control") == "no-store", result
    if code:
        assert json.loads(result["prefix"]) == {"error": code}, result
        assert headers.get("content-type") == "application/json", result
    if artifact:
        assert result["sha256"] == artifact["sha256"] and result["size"] == artifact["size"], result
        assert headers.get("content-length") == str(artifact["size"]), result
        assert headers.get("content-type") == "application/octet-stream", result
        assert "content-encoding" not in headers and "etag" not in headers, result


def assert_head(result, status):
    assert_response(result, status)
    headers = {k.lower(): v for k, v in result["headers"].items()}
    assert result["size"] == 0 and "content-length" not in headers, result
    assert headers.get("content-type") == "application/json", result


def probe():
    def listening(host):
        try:
            with socket.create_connection((host, 8080), timeout=1):
                return True
        except OSError:
            return False

    for host in ["origin", "gateway-a", "gateway-b", "proxy"]:
        wait_for(lambda: listening(host), 30)
    manifest = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"]
    sample = manifest[0]
    path = "/artifacts/" + sample["sha256"]
    observations = {}
    for host in ["gateway-a", "gateway-b", "proxy"]:
        for artifact in manifest:
            assert_response(request(host, "/artifacts/" + artifact["sha256"]), 200, artifact=artifact)
        cases = [
            ("GET", "/artifacts/" + "0" * 64, {}, 404, "artifact_not_found"),
            ("GET", "/artifacts", {}, 404, "route_not_found"),
            ("GET", "/__control", {}, 404, "route_not_found"),
            ("GET", "/artifacts/", {}, 400, "invalid_digest"),
            ("GET", "/artifacts/bad", {}, 400, "invalid_digest"),
            ("GET", "/artifacts/" + "A" * 64, {}, 400, "invalid_digest"),
            ("POST", path, {}, 405, "method_not_allowed"),
            ("GET", path, {"Content-Length": "0"}, 200, None),
            ("GET", path, {"Content-Length": "00"}, 200, None),
            ("GET", path, {"Accept-Encoding": "gzip"}, 200, None),
        ]
        for target in [path + "?", path + "?x=1", path + "/", path + "/extra",
                       "/artifacts//" + sample["sha256"], "/artifacts/./" + sample["sha256"],
                       "/other/../artifacts/" + sample["sha256"], "/%61rtifacts/" + sample["sha256"],
                       "http://example.test" + path]:
            cases.append(("GET", target, {}, 400, "invalid_request_target"))
        for header in ["Range", "If-Range", "If-Match", "If-None-Match", "If-Modified-Since", "If-Unmodified-Since"]:
            cases.append(("GET", path, {header: "bytes=0-0"}, 400, "unsupported_request_feature"))
        metrics = request(host, "/metrics")
        if host == "proxy":
            assert_response(metrics, 404, "route_not_found")
        else:
            assert metrics["status"] == 200 and "artifactrelay_active" in metrics["prefix"]
        results = [{"method": "GET", "target": "/metrics", **metrics}]
        for target in ["/livez", "/readyz"]:
            result = request(host, target)
            if host == "proxy":
                assert_response(result, 404, "route_not_found")
            else:
                assert_response(result, 200)
                assert result["prefix"] == "ok\n", result
            results.append({"method": "GET", "target": target, **result})
        before = work_counters()
        for method, target, headers, status, code in cases:
            if status == 200 or code == "artifact_not_found":
                continue
            result = request(host, target, method, headers)
            assert_response(result, status, code, sample if status == 200 else None)
            if status == 405:
                assert result["headers"].get("Allow") == "GET", result
            results.append({"method": method, "target": target, **result})
        result = request(host, path, "HEAD")
        assert_head(result, 405)
        assert result["headers"].get("Allow") == "GET", result
        head_results = []
        for target, headers, status in [
            (path + "?", {}, 400),
            ("/other/../artifacts/" + sample["sha256"], {}, 400),
            ("/%61rtifacts/" + sample["sha256"], {}, 400),
            ("/unknown", {}, 404),
            ("/artifacts", {}, 404),
            ("/livez", {}, 404),
            (path + "?", {"Content-Length": "1"}, 413),
            (path, {"Transfer-Encoding": "chunked"}, 413),
        ]:
            result = request(host, target, "HEAD", headers)
            assert_head(result, status)
            head_results.append({"target": target, "request_headers": headers, **result})
        for body_header in ["Content-Length: 9", "Transfer-Encoding: chunked"]:
            wire = f"GET {path}?bad HTTP/1.1\r\nHost: test\r\n{body_header}\r\n\r\n".encode()
            result = request(host, path, wire=wire)
            assert_response(result, 413, "request_body_not_allowed")
            assert result["seconds"] < .5, result
            assert result["headers"].get("Connection", "").lower() == "close", result
        after = work_counters()
        assert before == after, (host, before, after)
        for method, target, headers, status, code in cases:
            if status == 200 or code == "artifact_not_found":
                result = request(host, target, method, headers)
                assert_response(result, status, code, sample if status == 200 else None)
                results.append({"method": method, "target": target, **result})
        observations[host] = {"verified_artifacts": len(manifest), "edge_cases": results,
                              "invalid_input_work": {"before": before, "after": after},
                              "head_cases": head_results}
    emit(observations)


@diagnostic_client.reserve()
def control(host, config=None):
    connection = http.client.HTTPConnection(host, 8081, timeout=2)
    try:
        body = json.dumps(config).encode() if config is not None else None
        connection.request("POST" if config is not None else "GET", "/", body=body)
        response = connection.getresponse()
        data = response.read(1 << 20)
        assert response.status in [200, 204], (response.status, data)
        return json.loads(data) if data else None
    finally:
        connection.close()


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        assert time.monotonic() < deadline, "observation deadline expired"
        time.sleep(.01)


@diagnostic_client.reserve()
def scrape(host):
    connection = http.client.HTTPConnection(host, 8080, timeout=2)
    try:
        connection.request("GET", "/metrics")
        response = connection.getresponse()
        data = response.read(512 * 1024)
        assert response.status == 200 and len(data) < 512 * 1024
        lines = [line for line in data.decode().splitlines() if line and not line.startswith("#")]
        assert 0 < len(lines) <= 2000
        return lines
    finally:
        connection.close()


def work_counters():
    return {host: {key: int(value) for line in scrape(host) for key, value in [line.rsplit(" ", 1)]
                   if key.startswith(("artifactrelay_cache_total", "artifactrelay_origin_attempts_total",
                                      "artifactrelay_coalesced_total"))}
            for host in ("gateway-a", "gateway-b")}


def overlap_metrics(host):
    values = dict(line.rsplit(" ", 1) for line in scrape(host))
    return {"admitted": int(values['artifactrelay_active{work="request"}']),
            "shared": int(values['artifactrelay_active{work="shared"}']),
            "joins": int(values["artifactrelay_coalesced_total"])}


def faults():
    artifacts = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"]
    sample = next(item for item in artifacts if item["size"] == 1024)
    path = "/artifacts/" + sample["sha256"]
    observations = {}
    for mode, status, code in [("app500", 502, "origin_failure"), ("absent", 404, "artifact_not_found"),
                               ("corrupt", 502, "origin_invalid_artifact"), ("oversized", 502, "origin_invalid_artifact"),
                               ("truncated", 502, "origin_failure"), ("delayed", 504, "retrieval_timeout")]:
        wait_for(lambda: control("origin")["active"] == 0)
        control("origin", {"reset": True, "mode": mode})
        results = []
        for host in ["gateway-a", "gateway-b", "proxy"]:
            result = request(host, path)
            assert_response(result, status, code)
            results.append(result)
        wait_for(lambda: control("origin")["active"] == 0)
        stats = control("origin")
        assert len(stats["attempts"]) == 3, stats
        observations[mode] = {"expected": [status, code], "responses": results, "origin": stats}
    control("origin", {"reset": True, "mode": "normal", "hold": True})
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending = [pool.submit(request, host, "/artifacts/" + item["sha256"])
                   for host in ["gateway-a", "gateway-b"] for item in artifacts[:4]]
        held = wait_for(lambda: stats if (stats := control("origin"))["active"] == 8 else None, 1.5)
        result = request("proxy", "/artifacts/" + "f" * 64)
        assert_response(result, 503, "overloaded")
        assert len(control("origin")["attempts"]) == 8
        control("origin", {"hold": False})
        responses = [future.result(timeout=5) for future in pending]
        for i, response in enumerate(responses):
            assert_response(response, 200, artifact=artifacts[i % 4])
    observations["held_fetches"] = {"origin": held, "responses": responses}
    observations["gateway_503_preserved"] = result
    control("origin", {"reset": True, "mode": "normal", "hold": True})
    started = threading.Barrier(33)
    hosts = ("gateway-a", "gateway-b")
    baseline = {host: overlap_metrics(host) for host in hosts}
    assert all(v["admitted"] == v["shared"] == 0 for v in baseline.values()), baseline

    def joined():
        current = {host: overlap_metrics(host) for host in hosts}
        if all(v["admitted"] == 16 and v["shared"] == 1 and
               v["joins"] == baseline[host]["joins"] + 15 for host, v in current.items()):
            return current

    def cold(host):
        started.wait(timeout=5)
        return request(host, path)

    with ThreadPoolExecutor(max_workers=32) as pool:
        pending = [pool.submit(cold, host) for host in ["gateway-a", "gateway-b"] for _ in range(16)]
        started.wait(timeout=5)
        before = wait_for(lambda: (stats if len((stats := control("origin"))["attempts"]) == 2 else None), 1.5)
        assert before["active"] == 2 and len({a["peer"] for a in before["attempts"]}) == 2, before
        overlap = wait_for(joined, 1)
        control("origin", {"hold": False})
        responses = [future.result(timeout=5) for future in pending]
        for response in responses:
            assert_response(response, 200, artifact=sample)
    after = control("origin")
    assert len(after["attempts"]) == 2, after
    warm = request("proxy", path)
    assert_response(warm, 200, artifact=sample)
    assert len(control("origin")["attempts"]) == 2
    observations["cross_gateway_cold_misses"] = {"callers_per_gateway": 16, "before_publication": before,
                                                "baseline": baseline, "overlap": overlap,
                                                "after_completion": after, "responses": responses, "warm": warm}
    emit(observations)


def native():
    before = work_counters()
    observations = {}
    for host in ["gateway-a", "proxy"]:
        results = []
        for size in [8192, 12288, 16384]:
            prefix = b"GET /artifacts/bad HTTP/1.1\r\nHost: test\r\n"
            suffix = b"\r\n"
            fields = b"".join(b"X-" + str(i).encode() + b": " + b"a" * 500 + b"\r\n" for i in range((size - 100) // 510))
            remaining = size - len(prefix + fields + suffix) - len(b"X-Pad: \r\n")
            assert remaining >= 0
            wire = prefix + fields + b"X-Pad: " + b"a" * remaining + b"\r\n" + suffix
            assert len(wire) == size
            result = request(host, "", wire=wire)
            expected = 431 if host == "gateway-a" and size == 16384 else 400
            assert result["status"] == expected, (host, size, result)
            accepted = size <= (12288 if host == "gateway-a" else 8192)
            if accepted:
                assert_response(result, 400, "invalid_digest")
            else:
                assert "invalid_digest" not in result["prefix"], result
            results.append({"mixed_head_bytes": size, **result})
            with socket.create_connection((host, 8080), timeout=10) as transport:
                transport.sendall(b"GET /artifacts/bad HTTP/1.1\r\nHost: test\r\n\r\n" + wire)
                first = wire_response(transport)
                assert first["status"] == 400 and "invalid_digest" in first["prefix"], first
                second = wire_response(transport)
                assert second["status"] == expected, (host, size, second)
                assert ("invalid_digest" in second["prefix"]) == accepted, second
                results.append({"pipelined_head_bytes": size, **second})
        for length in [8000, 9000]:
            wire = b"GET /artifacts/bad HTTP/1.1\r\nHost: test\r\nX-Large: " + b"a" * length + b"\r\n\r\n"
            result = request(host, "", wire=wire)
            assert result["status"] == 400, result
            assert ("invalid_digest" in result["prefix"]) == (host == "gateway-a" or length == 8000)
            results.append({"single_field_value_bytes": length, **result})
        for length in [8000, 9000]:
            wire = b"GET /artifacts/" + b"a" * length + b" HTTP/1.1\r\nHost: test\r\n\r\n"
            result = request(host, "", wire=wire)
            assert result["status"] == (414 if host == "proxy" and length == 9000 else 400), result
            results.append({"digest_segment_bytes": length, **result})
        malformed = [b"Content-Length: -1\r\n", b"Content-Length: 1\r\nContent-Length: 2\r\n",
                     b"Content-Length: 0\r\nTransfer-Encoding: chunked\r\n"]
        for framing in malformed:
            wire = b"GET /artifacts/bad HTTP/1.1\r\nHost: test\r\n" + framing + b"\r\n"
            result = request(host, "", wire=wire)
            assert result["status"] in [400, 413], result
            results.append({"framing": framing.decode(), **result})
        observations[host] = results
    with socket.create_connection(("proxy", 8080), timeout=3) as transport:
        started = time.monotonic()
        transport.sendall(b"GET /artifacts/bad HTTP/1.1\r\nHost: test\r\nX-Pending: ")
        assert transport.recv(128) == b"", "native incomplete-head timeout must close"
        elapsed = time.monotonic() - started
        assert .9 <= elapsed <= 1.1, elapsed
        observations["header_timeout_seconds"] = elapsed
    with socket.create_connection(("proxy", 8080), timeout=6) as transport:
        transport.sendall(b"GET /artifacts/bad HTTP/1.1\r\nHost: test\r\n\r\n")
        assert wire_response(transport)["status"] == 400
        started = time.monotonic()
        assert transport.recv(1) == b""
        elapsed = time.monotonic() - started
        assert 4.75 <= elapsed <= 5.25, elapsed
        observations["idle_timeout_seconds"] = elapsed
    observations["invalid_input_work"] = {"before": before, "after": work_counters()}
    assert before == observations["invalid_input_work"]["after"]
    emit(observations)


def recovery(new_ip):
    control("origin", {"reset": True, "mode": "normal"})
    artifacts = json.loads(Path("/corpus/manifest.json").read_text())["artifacts"]
    observations = []
    started = time.monotonic()
    for artifact in artifacts[10:100]:
        result = request("proxy", "/artifacts/" + artifact["sha256"])
        if result["status"] == 200:
            assert_response(result, 200, artifact=artifact)
        else:
            assert_response(result, 503, "proxy_unavailable")
        observations.append(result)
        stats = control("origin")
        if any(attempt["peer"] == new_ip for attempt in stats["attempts"]):
            emit({"seconds": time.monotonic() - started, "responses": observations, "origin": stats})
            return
        assert time.monotonic() - started < 15, "new gateway was never observed through proxy"
        time.sleep(.1)
    raise AssertionError("new gateway was never observed through proxy")


def peers():
    path = "/artifacts/" + "1" * 64
    hosts = ["gateway-a", "gateway-b"]
    observations = {}

    def reset():
        for host in hosts:
            wait_for(lambda: control(host)["active"] == 0)
            control(host, {"reset": True, "hold": False, "mode": "normal"})

    def stats():
        return {host: control(host) for host in hosts}

    seen = set()

    def ready():
        result = request("proxy", path)
        if result["status"] == 200:
            seen.add(result["headers"].get("X-Probe-Backend"))
        return len(seen - {None}) == 2

    wait_for(ready, 15)
    for status in [200, 502, 503, 504]:
        reset()
        results = [request("proxy", path, headers={"X-Probe-Mode": "normal" if status == 200 else "app" + str(status)})
                   for _ in range(6)]
        for result in results:
            assert_response(result, status, "fixture_" + str(status) if status != 200 else None)
        counts = stats()
        assert sorted(len(s["attempts"]) for s in counts.values()) == [3, 3], counts
        assert len({r["headers"]["X-Probe-Backend"] for r in results}) == 2, results
        observations["round_robin_" + str(status)] = {"responses": results, "peers": counts}
    for mode, method in [("drop", "GET"), ("protocol", "GET"), ("drop", "HEAD"), ("protocol", "HEAD")]:
        reset()
        result = request("proxy", path, method, headers={"X-Probe-Mode": mode})
        if method == "HEAD":
            assert_head(result, 503)
        else:
            assert_response(result, 503, "proxy_unavailable")
        failed = stats()
        assert sum(len(s["attempts"]) for s in failed.values()) == 1, failed
        victim = next(host for host, s in failed.items() if s["attempts"])
        for _ in range(4):
            assert_response(request("proxy", path), 200)
        excluded = stats()
        assert len(excluded[victim]["attempts"]) == 1, excluded
        wait_for(lambda: (request("proxy", path)["status"] == 200 and
                          len(control(victim)["attempts"]) > 1), 5)
        key = mode if method == "GET" else "head_" + mode
        observations[key] = {"response": result, "single_attempt": failed, "during_exclusion": excluded,
                             "after_recovery": stats()}
    for method in ["GET", "HEAD"]:
        reset()
        result = request("proxy", path, method, headers={"X-Probe-Mode": "timeout"})
        if method == "HEAD":
            assert_head(result, 504)
        else:
            assert_response(result, 504, "proxy_timeout")
        assert 5.75 <= result["seconds"] <= 6.25, result
        counts = stats()
        assert sum(len(s["attempts"]) for s in counts.values()) == 1, counts
        key = "timeout" if method == "GET" else "head_timeout"
        observations[key] = {"response": result, "peers": counts}
    reset()
    result = request("proxy", path, headers={"X-Probe-Mode": "committed"})
    assert result["status"] == 200 and result["size"] == 3 and result["prefix"] == "abc", result
    observations["after_commit"] = result
    seen.clear()
    wait_for(ready, 5)
    reset()
    for host in hosts:
        control(host, {"hold": True})
    def all_held():
        current = stats()
        return current if all(s["active"] == 32 for s in current.values()) else None

    with ThreadPoolExecutor(max_workers=64) as pool:
        pending = [pool.submit(request, "proxy", path) for _ in range(64)]
        before = wait_for(all_held)
        assert [s["active"] for s in before.values()] == [32, 32], before
        result = request("proxy", path)
        assert_response(result, 503, "proxy_unavailable")
        assert result["seconds"] < .25, result
        head_excess = request("proxy", path, "HEAD")
        assert_head(head_excess, 503)
        assert head_excess["seconds"] < .25, head_excess
        assert sum(len(s["attempts"]) for s in stats().values()) == 64
        for host in hosts:
            control(host, {"hold": False})
        for future in pending:
            assert_response(future.result(timeout=3), 200)
    observations["64_request_bound"] = {"while_held": before, "excess": result, "head_excess": head_excess}
    idle = wait_for(lambda: (s if sum(x["established"] for x in s.values()) == 4 else None)
                    if (s := stats()) else None)
    observations["idle_upstream_sockets"] = idle
    reset()
    result = request("proxy", path, headers={"X-Probe-Mode": "drop"})
    assert_response(result, 503, "proxy_unavailable")
    failed = stats()
    survivor = next(host for host, s in failed.items() if not s["attempts"])
    control(survivor, {"hold": True})
    with ThreadPoolExecutor(max_workers=32) as pool:
        pending = [pool.submit(request, "proxy", path) for _ in range(32)]
        before = wait_for(lambda: control(survivor)["active"] == 32, 1.5)
        result = request("proxy", path)
        assert_response(result, 503, "proxy_unavailable")
        assert result["seconds"] < .25, result
        head_excess = request("proxy", path, "HEAD")
        assert_head(head_excess, 503)
        assert head_excess["seconds"] < .25, head_excess
        assert len(control(survivor)["attempts"]) == 32
        control(survivor, {"hold": False})
        for future in pending:
            assert_response(future.result(timeout=3), 200)
    observations["32_upstream_bound"] = {"excess": result, "head_excess": head_excess, "peers": stats()}
    reset()
    try:
        request("proxy", path, headers={"X-Probe-Mode": "legacy-status"})
    except http.client.BadStatusLine as error:
        assert str(error).strip() == "HTTP/1.1 broken", str(error)
        observations["approved_legacy_status_exception"] = str(error)
    else:
        raise AssertionError("stock NGINX malformed-status fallback changed; reassess approved exception")
    counts = stats()
    assert sum(len(s["attempts"]) for s in counts.values()) == 1, counts
    emit(observations)


def build(root, output, run, *flags):
    output.mkdir(parents=True, exist_ok=True)
    run("run", "--rm", "--network", "none", "--read-only", "--memory", "1g", "--cpus", "2",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128",
        "--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m",
        "--workdir", "/src", "--mount", f"type=bind,src={root},dst=/src,readonly",
        "--mount", f"type=bind,src={output},dst=/out",
        "--mount", f"type=bind,src={root}/.cache/go-build,dst=/cache/build",
        "--mount", f"type=bind,src={root}/.cache/go-mod,dst=/cache/mod,readonly",
        "--env", "GOCACHE=/cache/build", "--env", "GOMODCACHE=/cache/mod",
        "--env", "GOTOOLCHAIN=local", "--env", "CGO_ENABLED=0", GO_IMAGE,
        "go", "build", "-mod=readonly", *flags, "-o", "/out/", "./cmd/fixtures", "./cmd/gateway")


def replace_gateway(name, docker, compose, check):
    old = json.loads(docker("inspect", compose("ps", "-q", "gateway-a").strip()))[0]
    old_ip = old["NetworkSettings"]["Networks"][name + "_private"]["IPAddress"]
    unchanged = {service: json.loads(docker("inspect", compose("ps", "-q", service).strip()))[0]
                 for service in ["proxy", "gateway-b"]}
    compose("stop", "--timeout", "1", "gateway-a")
    compose("rm", "-f", "gateway-a")
    holder = name + "-address-holder"
    try:
        compose("run", "-d", "--no-deps", "--name", holder, "--entrypoint", "sleep", "harness", "60")
        held = json.loads(docker("inspect", holder))[0]
        assert held["NetworkSettings"]["Networks"][name + "_private"]["IPAddress"] == old_ip
        compose("up", "-d", "--no-deps", "--pull", "never", "gateway-a")
    finally:
        docker("rm", "-f", holder)
    new = json.loads(docker("inspect", compose("ps", "-q", "gateway-a").strip()))[0]
    new_ip = new["NetworkSettings"]["Networks"][name + "_private"]["IPAddress"]
    assert new_ip != old_ip, (old_ip, new_ip)
    result = check("recovery", new_ip)
    for service, before in unchanged.items():
        after = json.loads(docker("inspect", compose("ps", "-q", service).strip()))[0]
        assert (before["Id"], before["State"]["StartedAt"]) == (after["Id"], after["State"]["StartedAt"]), service
    return {"old_ip": old_ip, "new_ip": new_ip, "probe": result}


def main():
    root = Path(__file__).resolve().parents[1]
    name = "artifactrelay-ticket08-" + uuid.uuid4().hex[:12]
    output = root / "artifacts/ticket08" / name
    output.mkdir(parents=True)
    evidence = {"run": name, "commands": [], "passed": False}
    inputs = ["compose.yaml", "config/nginx.conf", "config/gateway.json", "config/redis.conf",
              "tools/proxy_checks.py", "tools/proxy_fixtures.py"]
    inputs.extend(str(p.relative_to(root)) for p in (root / "internal").rglob("*.go"))
    evidence["inputs"] = {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in inputs}
    evidence["base_commit"] = subprocess.check_output(["rtk", "git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    checks_passed = False
    overrides = []
    env = dict(os.environ, ARTIFACTRELAY_BIN_DIR=str(root / "artifacts/bin"), ARTIFACTRELAY_API_PORT="0",
               ARTIFACTRELAY_UID=str(os.getuid()), ARTIFACTRELAY_GID=str(os.getgid()))

    def docker(*args):
        command = ["rtk", "proxy", "docker", *map(str, args)]
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=600)
        evidence["commands"].append({"command": command, "exit": result.returncode,
                                     "stdout": result.stdout, "stderr": result.stderr})
        (output / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return result.stdout

    def compose(*args):
        return docker("compose", "-p", name, "-f", root / "compose.yaml", *overrides, *args)

    def check(mode, *args):
        result = json.loads(compose("run", "--rm", "--no-deps", "harness", mode, *args))
        print("PASS: " + mode, flush=True)
        return result

    def snapshot():
        corpus = root / "artifacts/fixtures/corpus"
        result = {}
        for path in corpus.iterdir():
            assert path.is_file() and not path.is_symlink(), path
            with path.open("rb") as source:
                result[path.name] = {"size": path.stat().st_size,
                                     "sha256": hashlib.file_digest(source, "sha256").hexdigest()}
        assert len(result) == 263 and sum(x["size"] for x in result.values()) < 320 << 20
        return result

    def resources():
        profiles = {"origin": (128, .25), "gateway-a": (256, 1), "gateway-b": (256, 1),
                    "redis-a": (256, .5), "redis-b": (256, .5), "redis-c": (256, .5), "proxy": PROXY_PROFILE}
        result = {}
        for service, (memory, cpu) in profiles.items():
            cid = compose("ps", "-q", service).strip()
            config = json.loads(docker("inspect", cid))[0]
            hc = config["HostConfig"]
            assert hc["Memory"] == hc["MemorySwap"] == memory << 20, service
            assert hc["NanoCpus"] == int(cpu * 1e9), service
            assert hc["ReadonlyRootfs"] and all(not m["RW"] for m in config["Mounts"]), service
            assert config["State"]["Running"] and not config["State"]["OOMKilled"], service
            ports = config["NetworkSettings"]["Ports"] or {}
            if service == "proxy":
                assert ports["8080/tcp"][0]["HostIp"] == "127.0.0.1", ports
                assert len(config["NetworkSettings"]["Networks"]) == 2
            else:
                assert not any(ports.values()), ports
                assert len(config["NetworkSettings"]["Networks"]) == 1
            peak = int(compose("exec", "-T", service, "cat", "/sys/fs/cgroup/memory.peak"))
            assert peak < memory << 20, (service, peak)
            assert int(compose("exec", "-T", service, "cat", "/sys/fs/cgroup/memory.max")) == memory << 20
            quota = compose("exec", "-T", service, "cat", "/sys/fs/cgroup/cpu.max").split()
            assert int(quota[0]) / int(quota[1]) == cpu, (service, quota)
            events = dict(line.split() for line in compose("exec", "-T", service, "cat", "/sys/fs/cgroup/memory.events").splitlines())
            assert events["oom"] == events["oom_kill"] == "0", (service, events)
            result[service] = {"configuration": config, "memory_peak": peak, "cpu_max": quota, "memory_events": events}
        workers = compose("exec", "-T", "proxy", "cat", "/proc/1/task/1/children").split()
        assert len(workers) == 1, workers
        worker = workers[0]
        limits = compose("exec", "-T", "proxy", "cat", f"/proc/{worker}/limits")
        assert any(line.split()[3:5] == ["1024", "1024"] for line in limits.splitlines() if line.startswith("Max open files")), limits
        result["worker_limits"] = limits
        result["nginx_config"] = compose("exec", "-T", "proxy", "nginx", "-T")
        network = json.loads(docker("network", "inspect", name + "_private"))[0]
        assert network["Internal"], network
        result["private_network"] = network
        return result

    try:
        evidence["before"] = snapshot()
        build(root, root / "artifacts/bin", docker)
        evidence["binaries"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in (root / "artifacts/bin").iterdir()}
        compose("config", "--format", "json")
        compose("up", "-d", "--pull", "never")
        address = compose("port", "proxy", "8080").strip().split(":")
        deadline = time.monotonic() + 30
        while True:
            try:
                result = request(address[0], "/artifacts/bad", port=int(address[1]))
                assert_response(result, 400, "invalid_digest")
                break
            except (OSError, AssertionError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(.1)
        evidence["api"] = check("probe")
        evidence["native"] = check("native")
        evidence["core_resources"] = resources()
        override = output / "fixtures.json"
        fixture = {"image": CLIENT_IMAGE, "entrypoint": ["python", "/tools/proxy_fixtures.py"],
                   "command": ["origin"], "volumes": [f"{root}/tools:/tools:ro"]}
        override.write_text(json.dumps({"services": {"origin": fixture}}))
        overrides[:] = ["-f", override]
        compose("up", "-d", "--no-deps", "--force-recreate", "--pull", "never", "origin")
        for service in ["redis-a", "redis-b", "redis-c"]:
            compose("exec", "-T", service, "redis-cli", "FLUSHDB")
        evidence["faults"] = check("faults")
        evidence["dns"] = replace_gateway(name, docker, compose, check)
        evidence["real_gateway_resources"] = resources()
        peer = {**fixture, "command": ["peer"]}
        override.write_text(json.dumps({"services": {"origin": fixture, "gateway-a": peer, "gateway-b": peer}}))
        compose("up", "-d", "--no-deps", "--force-recreate", "--pull", "never", "gateway-a", "gateway-b")
        evidence["peers"] = check("peers")
        evidence["proxy_limits_log"] = compose("logs", "--no-color", "--tail", "500", "proxy")
        assert '"limit":"REJECTED"' in evidence["proxy_limits_log"], "64-request gate was masked by upstream socket limits"
        evidence["peer_resources"] = resources()
        checks_passed = True
    finally:
        errors = []
        try:
            evidence["logs"] = compose("logs", "--no-color", "--tail", "100")
        except Exception as error:
            errors.append("log capture: " + str(error))
        try:
            compose("down", "--timeout", "1")
        except Exception as error:
            errors.append("owned-project cleanup: " + str(error))
        try:
            evidence["after"] = snapshot()
            assert evidence["before"] == evidence["after"], "baseline fixtures changed"
            assert evidence["inputs"] == {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in inputs}, "source changed during campaign"
        except Exception as error:
            errors.append("input preservation: " + str(error))
        evidence["cleanup_errors"] = errors
        evidence["passed"] = checks_passed and not errors
        (output / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        print(output, flush=True)
        if errors:
            raise RuntimeError("campaign finalization: " + "; ".join(errors))
    print("PASS: two-gateway Compose API", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["probe"]:
        probe()
    elif sys.argv[1:] == ["faults"]:
        faults()
    elif sys.argv[1:] == ["native"]:
        native()
    elif sys.argv[1:] == ["peers"]:
        peers()
    elif len(sys.argv) == 3 and sys.argv[1] == "recovery":
        recovery(sys.argv[2])
    elif sys.argv[1:] == ["build"]:
        root = Path(__file__).resolve().parents[1]
        build(root, root / "artifacts/bin", lambda *args: subprocess.run(
            ["rtk", "proxy", "docker", *map(str, args)], check=True))
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("usage: python tools/proxy_checks.py [build|probe]")
