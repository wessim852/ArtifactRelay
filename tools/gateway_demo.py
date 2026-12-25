"""Build and independently probe one private, capped gateway and fixture origin."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import uuid

from origin_demo import GO_IMAGE, CLIENT_IMAGE


def probe():
    corpus = Path("/corpus")
    manifest = json.loads((corpus / "manifest.json").read_text())
    deadline = time.monotonic() + 30
    for service in ["origin", "gateway"]:
        while True:
            try:
                with socket.create_connection((service, 8080), timeout=1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
    attempts = []

    def request(path, status, expected=None):
        connection = http.client.HTTPConnection("gateway", 8080, timeout=6)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            body = response.read((1 << 20) + 1)
            attempts.append({"path": path, "status": response.status, "bytes": len(body)})
            assert response.status == status, attempts[-1]
            assert response.getheader("Cache-Control") == "no-store"
            if expected is not None:
                assert body == expected
                assert response.getheader("Content-Type") == "application/octet-stream"
                assert response.getheader("Content-Length") == str(len(body))
                assert hashlib.sha256(body).hexdigest() == path.rsplit("/", 1)[1]
            else:
                assert response.getheader("Content-Type") == "application/json"
                json.loads(body)
        finally:
            connection.close()

    for entry in manifest["artifacts"]:
        digest = entry["sha256"]
        request("/artifacts/" + digest, 200, (corpus / digest).read_bytes())
    request("/artifacts/" + "0" * 64, 404)
    request("/artifacts/bad", 400)
    request("/artifacts/" + manifest["artifacts"][0]["sha256"] + "?", 400)
    request("/artifacts", 404)
    print(json.dumps({"verified_artifacts": len(manifest["artifacts"]), "http_attempts": attempts}))


def demo(scenario=None, cache=False, overload=False):
    root = Path(__file__).resolve().parents[1]
    corpus = root / "artifacts/fixtures/corpus"
    name = "artifactrelay-gateway-" + uuid.uuid4().hex[:12]
    ticket = "ticket07" if overload else "ticket04" if cache else "ticket03" if scenario is not None else "ticket02"
    evidence_dir = root / "artifacts" / ticket
    evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = evidence_dir / (name + ".json")
    evidence = {"name": name, "commands": [], "passed": False}
    if scenario is not None:
        from origin_faults import SCENARIOS
        evidence["fault"] = {"scenario": scenario, **SCENARIOS[scenario]}
    created = []

    def docker(*args):
        command = ["rtk", "proxy", "docker", *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True)
        evidence["commands"].append({"command": command, "exit": result.returncode,
                                     "stdout": result.stdout, "stderr": result.stderr})
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return result.stdout

    def snapshot():
        files = {}
        for path in sorted(corpus.iterdir()):
            assert path.is_file() and not path.is_symlink(), path
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            files[path.name] = {"bytes": path.stat().st_size, "sha256": digest}
        assert len(files) == 263
        return files

    try:
        evidence["before"] = snapshot()
        with tempfile.TemporaryDirectory(prefix=name + "-") as output:
            os.chmod(output, 0o755)
            configuration = json.loads((root / "config/gateway.json").read_text())
            configuration["members"] = [{"id": "cache", "endpoint": "redis:6379" if cache else "127.0.0.1:1"}]
            (Path(output) / "gateway.json").write_text(json.dumps(configuration) + "\n")
            docker("run", "--rm", "--network", "none", "--read-only", "--memory", "1g", "--cpus", "2",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128",
                   "--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m",
                   "--workdir", "/src", "--mount", f"type=bind,src={root},dst=/src,readonly",
                   "--mount", f"type=bind,src={output},dst=/out",
                   "--mount", f"type=bind,src={root}/.cache/go-build,dst=/cache/build",
                   "--mount", f"type=bind,src={root}/.cache/go-mod,dst=/cache/mod,readonly",
                   "--env", "GOCACHE=/cache/build", "--env", "GOMODCACHE=/cache/mod",
                   "--env", "GOTOOLCHAIN=local", "--env", "CGO_ENABLED=0",
                   GO_IMAGE, "go", "build", "-mod=readonly", "-o", "/out/", "./cmd/fixtures", "./cmd/gateway")
            docker("network", "create", "--internal", "--label", "com.artifactrelay.purpose=" + ticket, name)
            created.append(("network", "rm", name))
            if cache:
                from cache_demo import REDIS_IMAGE
                docker("create", "--name", name + "-redis", "--network", name, "--network-alias", "redis",
                       "--read-only", "--memory", "256m", "--memory-swap", "256m", "--cpus", "0.5",
                       "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                       "--label", "com.artifactrelay.purpose=" + ticket,
                       "--mount", f"type=bind,src={root}/config/redis.conf,dst=/redis.conf,readonly",
                       REDIS_IMAGE, "redis-server", "/redis.conf")
                created.append(("rm", "-f", name + "-redis"))
                docker("start", name + "-redis")
            for service, memory, cpu, command in [
                ("origin", "128m", "0.25", ["serve", "/corpus"]),
                ("gateway", "256m", "1", ["/gateway.json"]),
            ]:
                binary = "fixtures" if service == "origin" else "gateway"
                container = name + "-" + service
                mounts = ["--mount", f"type=bind,src={output}/{binary},dst=/app,readonly"]
                if service == "gateway":
                    mounts += ["--mount", f"type=bind,src={output}/gateway.json,dst=/gateway.json,readonly"]
                if service == "origin":
                    mounts += ["--mount", f"type=bind,src={corpus},dst=/corpus,readonly"]
                image, entrypoint = GO_IMAGE, "/app"
                if service == "origin" and (scenario is not None or cache or overload):
                    image, entrypoint = CLIENT_IMAGE, "python"
                    mounts += ["--mount", f"type=bind,src={Path(__file__).parent.resolve()},dst=/tools,readonly"]
                    command = ["/tools/overload_checks.py", "serve"] if overload else ["/tools/cache_demo.py", "serve"] if cache else ["/tools/origin_faults.py", "serve", scenario]
                docker("create", "--name", container, "--network", name, "--network-alias", service,
                       "--read-only", "--memory", memory, "--memory-swap", memory, "--cpus", cpu,
                       "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                       "--user", f"{os.getuid()}:{os.getgid()}", "--env", "GOMAXPROCS=1",
                       "--env", "GOMEMLIMIT=" + ("96MiB" if service == "origin" else "192MiB"),
                       "--label", "com.artifactrelay.purpose=" + ticket, *mounts,
                       "--entrypoint", entrypoint, image, *command)
                created.append(("rm", "-f", container))
                docker("start", container)
            evidence["probe"] = json.loads(docker(
                "run", "--rm", "--network", name, "--read-only", "--memory", "128m", "--cpus", "1",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                "--user", f"{os.getuid()}:{os.getgid()}",
                "--mount", f"type=bind,src={Path(__file__).parent.resolve()},dst=/tools,readonly",
                "--mount", f"type=bind,src={corpus},dst=/corpus,readonly",
                CLIENT_IMAGE, "python", "/tools/overload_checks.py" if overload else "/tools/cache_demo.py" if cache else "/tools/origin_faults.py" if scenario is not None else "/tools/gateway_demo.py",
                "probe", *([scenario] if scenario is not None else [])))
            if cache:
                evidence["origin_events"] = [json.loads(line) for line in docker("logs", name + "-origin").splitlines()]
                assert len(evidence["origin_events"]) == 1, evidence["origin_events"]
                evidence["redis_commands"] = docker("exec", name + "-redis", "redis-cli", "INFO", "commandstats")
                assert "cmdstat_eval:calls=2," in evidence["redis_commands"], evidence["redis_commands"]
                assert "cmdstat_set:calls=1," in evidence["redis_commands"], evidence["redis_commands"]
                from cache_demo import HELLO_DIGEST
                assert docker("exec", name + "-redis", "redis-cli", "--raw", "GET", HELLO_DIGEST).strip() == "hello"
                evidence["redis_configuration"] = docker("exec", name + "-redis", "redis-cli", "CONFIG", "GET", "*")
            if scenario is not None:
                logs = docker("logs", name + "-origin")
                evidence["origin_events"] = [json.loads(line) for line in logs.splitlines()]
                attempts = [entry for entry in evidence["origin_events"] if entry["event"] == "attempt"]
                closed = [entry for entry in evidence["origin_events"] if entry["event"] == "closed"]
                expected = 0 if scenario == "refused" else 3
                assert len(attempts) == expected, attempts
                assert len({entry["peer"] for entry in attempts}) == expected, "origin connection reused"
                assert len(closed) == expected, "fault origin has unfinished connections"
                assert all(entry["request"].startswith("GET /artifacts/") for entry in attempts), "unexpected redirect/replay"
            if overload:
                evidence["gateway_process"] = docker("exec", name + "-gateway", "cat", "/proc/1/status")
                evidence["gateway_memory_current"] = int(docker("exec", name + "-gateway", "cat", "/sys/fs/cgroup/memory.current"))
            evidence["containers"] = {}
            profiles = [("origin", 128 << 20, 250000000), ("gateway", 256 << 20, 1000000000)]
            if cache:
                profiles.append(("redis", 256 << 20, 500000000))
            for service, limit, cpu in profiles:
                container = name + "-" + service
                config = json.loads(docker("inspect", container))[0]
                assert config["HostConfig"]["Memory"] == limit
                assert config["HostConfig"]["MemorySwap"] == limit
                assert config["HostConfig"]["NanoCpus"] == cpu
                assert config["HostConfig"]["ReadonlyRootfs"] and not config["HostConfig"]["PortBindings"]
                assert all(not mount["RW"] for mount in config["Mounts"])
                assert config["State"]["Running"] and not config["State"]["OOMKilled"]
                peak = int(docker("exec", container, "cat", "/sys/fs/cgroup/memory.peak"))
                assert peak < limit
                evidence["containers"][service] = {"configuration": config, "memory_peak_bytes": peak}
            assert json.loads(docker("network", "inspect", name))[0]["Internal"]
            evidence["passed"] = True
    finally:
        errors = []
        if (scenario is not None or cache) and "origin_events" not in evidence and ("rm", "-f", name + "-origin") in created:
            try:
                evidence["origin_events"] = [json.loads(line) for line in docker("logs", name + "-origin").splitlines()]
            except Exception as error:
                errors.append("fault log capture failed: " + str(error))
        if "before" in evidence:
            try:
                evidence["after"] = snapshot()
                if evidence["before"] != evidence["after"]:
                    errors.append("baseline fixtures changed")
            except Exception as error:
                errors.append("fixture snapshot failed: " + str(error))
        for args in reversed(created):
            try:
                docker(*args)
            except RuntimeError as error:
                errors.append(str(error))
        evidence["cleanup_errors"] = errors
        if errors:
            evidence["passed"] = False
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n")
        print(evidence_path)
        if errors:
            raise RuntimeError("scenario finalization failed: " + "; ".join(errors))
    print("PASS: " + ("bounded failure campaign" if overload else "cold retrieval and verified Redis hit" if cache else "fault " + scenario if scenario is not None else "262 verified artifacts") +
          "; private resource caps, unchanged fixtures and cleanup checked")


if __name__ == "__main__":
    if sys.argv[1:] == ["probe"]:
        probe()
    elif not sys.argv[1:]:
        demo()
    else:
        raise SystemExit("usage: python tools/gateway_demo.py [probe]")
