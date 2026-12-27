"""Private clients for ticket 10. Docker is controlled exclusively by the host."""
import json
from contextlib import ExitStack
import select
import socket
import sys

from proxy_checks import (assert_response, control, diagnostic_client, emit, faults, native,
                          peers, probe, recovery, request, wait_for)


def ready(peers=False):
    def listening():
        try:
            for host in ("gateway-a", "gateway-b"):
                if peers:
                    control(host)
                elif request(host, "/readyz")["status"] != 200:
                    return False
            control("origin")
            return request("proxy", "/artifacts/bad")["status"] == (200 if peers else 400)
        except OSError:
            return False

    wait_for(listening, 15)
    return {"ready": True}


def retrieve(sample, status, code, attempts, host="proxy"):
    path = "/artifacts/" + sample["sha256"]
    before = control("origin") if attempts is not None else None
    result = request(host, path)
    actual = {"response": result, "before": before}
    if attempts is not None:
        after = wait_for(lambda: stats if (stats := control("origin"))["active"] == 0 else None, 6)
        actual["after"] = after
        observed = after["attempts"][len(before["attempts"]):]
        assert len(observed) == attempts and all(a["path"] == path for a in observed), actual
    if status == "offline":
        status = result["status"]
        code = {503: "proxy_unavailable", 504: "proxy_timeout"}[status]
    elif status == "survivor":
        status = result["status"]
        code = "proxy_unavailable" if status == 503 else None
        assert status in (200, 503), actual
    assert_response(result, status, code, sample if status == 200 else None)
    if code:
        assert result["size"] == len(result["prefix"].encode()), actual
    assert result["seconds"] <= 5.25, actual
    return actual


@diagnostic_client.reserve()
def pressure(node, key):
    # A single MGET exceeds the configured normal-client output limit.
    parts = ["MGET"] + [key] * 8
    command = f"*{len(parts)}\r\n" + "".join(f"${len(p)}\r\n{p}\r\n" for p in parts)
    with socket.create_connection((node, 6379), timeout=2) as client:
        client.sendall(command.encode())
        received = 0
        try:
            while data := client.recv(32768):
                received += len(data)
                assert received < 8 << 20, "Redis sent the entire oversized response"
        except ConnectionResetError:
            pass
    return {"diagnostic_sockets": 1, "requested_bytes": 8 << 20, "received_bytes": received}


@diagnostic_client.reserve(8)
def aggregate(node):
    # Keep four incomplete 1 MiB values per client below the individual query limit.
    piece = b"$1\r\nk\r\n$1048576\r\n" + b"x" * (1 << 20) + b"\r\n"
    payload = b"*9\r\n$4\r\nMSET\r\n" + piece * 3 + piece[:-3]
    with ExitStack() as closing:
        clients = [closing.enter_context(socket.create_connection((node, 6379), timeout=2)) for _ in range(8)]
        for client in clients:
            client.sendall(payload)
        readable, _, _ = select.select(clients, [], [], 3)
        assert readable, "no aggregate-pressure disconnect"
        assert all(client.recv(1) == b"" for client in readable)
        return {"diagnostic_sockets": len(clients), "bytes_per_client": len(payload), "disconnected": len(readable)}


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    if mode in ("ready", "ready-peers"):
        emit(ready(mode == "ready-peers"))
    elif mode == "retrieve":
        emit(retrieve(**json.loads(args[0])))
    elif mode == "pressure":
        emit(pressure(*args))
    elif mode == "aggregate":
        emit(aggregate(*args))
    elif mode == "faults":
        faults()
    elif mode == "protocol":
        peers()
    elif mode == "api":
        probe()
    elif mode == "native":
        native()
    elif mode == "recovery":
        recovery(*args)
    elif mode == "monitoring":
        from monitoring_probe import run
        run(args[0])
    elif mode == "stress":
        from stress_probe import run
        run()
    elif mode == "latency":
        from latency_probe import run
        run()
    elif mode == "throughput":
        from throughput_probe import run
        run(*map(int, args))
    else:
        raise SystemExit("unknown probe")
