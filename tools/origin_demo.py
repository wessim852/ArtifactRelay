"""Build, start, independently verify and remove an isolated ticket01 origin."""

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


GO_IMAGE = "golang@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa"
CLIENT_IMAGE = "python@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34"


def probe():
    corpus = Path("/corpus")
    manifest = json.loads((corpus / "manifest.json").read_text())
    deadline = time.monotonic() + 30
    while True:
        try:
            with socket.create_connection(("origin", 8080), timeout=1):
                break
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
    attempts = []

    def request(method, path, status, expected=None, body=None, headers=None):
        connection = http.client.HTTPConnection("origin", 8080, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            data = response.read((1 << 20) + 1)
            attempts.append({"method": method, "path": path, "status": response.status})
            assert response.status == status, attempts[-1]
            assert response.getheader("Cache-Control") == "no-store"
            if method != "GET" or body is not None:
                assert response.will_close, "rejected requests must not wait to drain bodies"
            if expected is not None:
                assert data == expected, path
                assert response.getheader("Content-Length") == str(len(expected))
                assert response.getheader("Content-Type") == "application/octet-stream"
            else:
                assert response.getheader("Content-Type") == "application/json"
                assert len(data) < 128 and set(json.loads(data)) == {"error"}
            return data
        finally:
            connection.close()

    for item in manifest["artifacts"]:
        expected = (corpus / item["sha256"]).read_bytes()
        assert len(expected) == item["size"]
        assert hashlib.sha256(expected).hexdigest() == item["sha256"]
        request("GET", "/artifacts/" + item["sha256"], 200, expected)
    digest = manifest["artifacts"][0]["sha256"]
    path = "/artifacts/" + digest
    request("GET", "/artifacts/" + "0" * 64, 404)
    request("GET", "/manifest.json", 404)
    request("POST", path, 405, body=b"upload")
    request("GET", path + "?source=http://example.com", 404)
    request("GET", path, 200, (corpus / digest).read_bytes(), headers={"Range": "bytes=0-0"})
    request("GET", path, 413, body=b"body")
    request("GET", "/artifacts/%" + format(ord(digest[0]), "02x") + digest[1:], 404)
    assert len(attempts) == 269
    print(json.dumps({"verified_artifacts": 262, "http_attempts": attempts}))


def demo():
    root = Path(__file__).resolve().parents[1]
    corpus = root / "artifacts/fixtures/corpus"
    name = "artifactrelay-origin-" + uuid.uuid4().hex[:12]
    evidence_dir = root / "artifacts/ticket01"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = evidence_dir / (name + ".json")
    evidence = {"name": name, "commands": [], "passed": False}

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
            files[path.name] = {"bytes": path.stat().st_size, "sha256": digest,
                                "mode": path.stat().st_mode}
        assert len(files) == 263
        assert sum(item["bytes"] for item in files.values()) <= 320 << 20
        return files

    network_created = origin_created = False
    try:
        evidence["before"] = snapshot()
        with tempfile.TemporaryDirectory(prefix=name + "-") as output:
            # Docker's non-root builder needs to traverse this owned temporary.
            os.chmod(output, 0o755)
            docker("run", "--rm", "--network", "none", "--read-only",
                   "--memory", "1g", "--cpus", "2", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges", "--pids-limit", "128",
                   "--user", f"{os.getuid()}:{os.getgid()}",
                   "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m", "--workdir", "/src",
                   "--mount", f"type=bind,src={root},dst=/src,readonly",
                   "--mount", f"type=bind,src={output},dst=/out",
                   "--mount", f"type=bind,src={root}/.cache/go-build,dst=/cache/build",
                   "--env", "GOCACHE=/cache/build", "--env", "GOTOOLCHAIN=local",
                   "--env", "CGO_ENABLED=0", GO_IMAGE,
                   "go", "build", "-mod=readonly", "-o", "/out/fixtures", "./cmd/fixtures")
            docker("network", "create", "--internal", "--label", "com.artifactrelay.purpose=ticket01", name)
            network_created = True
            docker("create", "--name", name, "--network", name, "--network-alias", "origin",
                   "--read-only", "--memory", "128m", "--memory-swap", "128m", "--cpus", "0.25",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                   "--user", f"{os.getuid()}:{os.getgid()}", "--env", "GOMEMLIMIT=96MiB",
                   "--env", "GOMAXPROCS=1", "--label", "com.artifactrelay.purpose=ticket01",
                   "--mount", f"type=bind,src={output}/fixtures,dst=/fixtures,readonly",
                   "--mount", f"type=bind,src={corpus},dst=/corpus,readonly",
                   "--entrypoint", "/fixtures", GO_IMAGE, "serve", "/corpus")
            origin_created = True
            docker("start", name)
            evidence["probe"] = json.loads(docker(
                "run", "--rm", "--network", name, "--read-only", "--memory", "128m", "--cpus", "1",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                "--user", f"{os.getuid()}:{os.getgid()}",
                "--mount", f"type=bind,src={Path(__file__).resolve()},dst=/probe.py,readonly",
                "--mount", f"type=bind,src={corpus},dst=/corpus,readonly",
                CLIENT_IMAGE, "python", "/probe.py", "probe"))
            config = json.loads(docker("inspect", name))[0]
            assert config["HostConfig"]["Memory"] == 128 << 20
            assert config["HostConfig"]["MemorySwap"] == 128 << 20
            assert config["HostConfig"]["NanoCpus"] == 250000000
            assert config["HostConfig"]["ReadonlyRootfs"]
            assert not config["HostConfig"]["PortBindings"]
            assert all(not mount["RW"] for mount in config["Mounts"])
            assert not config["State"]["OOMKilled"] and config["State"]["Running"]
            assert json.loads(docker("network", "inspect", name))[0]["Internal"]
            evidence["container"] = config
            evidence["memory_peak_bytes"] = int(docker("exec", name, "cat", "/sys/fs/cgroup/memory.peak"))
            assert evidence["memory_peak_bytes"] < 128 << 20
            evidence["after"] = snapshot()
            assert evidence["before"] == evidence["after"], "immutable baseline changed"
            evidence["passed"] = True
    finally:
        cleanup_errors = []
        for args, created in [(("rm", "-f", name), origin_created),
                              (("network", "rm", name), network_created)]:
            if created:
                try:
                    docker(*args)
                except RuntimeError as error:
                    cleanup_errors.append(str(error))
        evidence["cleanup_errors"] = cleanup_errors
        if cleanup_errors:
            evidence["passed"] = False
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n")
        print(evidence_path)
        if cleanup_errors:
            raise RuntimeError("owned-resource cleanup failed: " + "; ".join(cleanup_errors))
    print(f"PASS: 262 artifacts, 269 HTTP attempts; charged memory peak {evidence['memory_peak_bytes']} bytes")


if __name__ == "__main__":
    if sys.argv[1:] == ["probe"]:
        probe()
    elif not sys.argv[1:]:
        demo()
    else:
        raise SystemExit("usage: python tools/origin_demo.py")
