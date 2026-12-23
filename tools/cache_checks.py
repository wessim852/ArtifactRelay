"""Run ticket04 integration/race checks and the full suite against owned Redis."""
import json
import os
from pathlib import Path
import subprocess
import uuid

from cache_demo import REDIS_IMAGE
from origin_demo import GO_IMAGE


def main():
    root = Path(__file__).resolve().parents[1]
    name = "artifactrelay-cache-checks-" + uuid.uuid4().hex[:12]
    output = root / "artifacts/ticket04" / name
    output.mkdir(parents=True)
    commands = []

    def docker(*args):
        command = ["rtk", "proxy", "docker", *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True)
        commands.append({"command": command, "exit": result.returncode,
                         "stdout": result.stdout, "stderr": result.stderr})
        (output / "commands.json").write_text(json.dumps(commands, indent=2) + "\n")
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return result.stdout

    created = []
    try:
        docker("network", "create", "--internal", "--label", "com.artifactrelay.purpose=ticket04", name)
        created.append(("network", "rm", name))
        docker("create", "--name", name + "-redis", "--network", name, "--network-alias", "redis",
               "--read-only", "--memory", "256m", "--memory-swap", "256m", "--cpus", "0.5",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
               "--mount", f"type=bind,src={root}/config/redis.conf,dst=/redis.conf,readonly",
               REDIS_IMAGE, "redis-server", "/redis.conf")
        created.append(("rm", "-f", name + "-redis"))
        docker("start", name + "-redis")
        compiler = Path("/run/current-system/sw/bin/gcc").resolve(strict=True)
        runner = ["run", "--rm", "--network", name, "--read-only", "--memory", "1g", "--cpus", "2",
                  "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128",
                  "--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m",
                  "--workdir", "/src", "--mount", f"type=bind,src={root},dst=/src,readonly",
                  "--mount", f"type=bind,src={root}/.cache/go-build,dst=/cache/build",
                  "--mount", f"type=bind,src={root}/.cache/go-mod,dst=/cache/mod,readonly",
                  "--mount", "type=bind,src=/nix/store,dst=/nix/store,readonly",
                  "--env", "GOCACHE=/cache/build", "--env", "GOMODCACHE=/cache/mod",
                  "--env", "GOTOOLCHAIN=local", "--env", "CGO_ENABLED=1", "--env", f"CC={compiler}",
                  "--env", "ARTIFACTRELAY_REDIS_ADDR=redis:6379", GO_IMAGE]
        for label, args in [
            ("focused", ["go", "test", "-mod=readonly", "-race", "-json", "./cmd/gateway", "-run",
                         "TestGatewayCache|TestCacheConfiguration", "-count=3", "-timeout=40s"]),
            ("vet", ["go", "vet", "-mod=readonly", "./..."]),
            ("full-suite", ["go", "test", "-mod=readonly", "-race", "-p=1", "-json", "./...", "-count=1", "-timeout=90s"]),
        ]:
            log = docker(*runner, *args)
            (output / (label + ".jsonl")).write_text(log)
            print("PASS: " + label, flush=True)
    finally:
        cleanup_errors = []
        for args in reversed(created):
            try:
                docker(*args)
            except Exception as error:
                cleanup_errors.append(str(error))
        print(output, flush=True)
        if cleanup_errors:
            raise RuntimeError("cleanup failed: " + "; ".join(cleanup_errors))


if __name__ == "__main__":
    main()
