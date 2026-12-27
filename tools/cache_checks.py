"""Run cache, routing or overload race checks against owned Redis."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from cache_demo import REDIS_IMAGE
from origin_demo import GO_IMAGE


class GoFailure(RuntimeError):
    pass


def check_test_events(results, label):
    # go test -json emits package skips for packages with no test files.
    skipped = [row["Test"] for row in results if row["Action"] == "skip" and "Test" in row]
    assert not skipped, skipped
    assert any(row["Action"] == "pass" and "Test" in row for row in results), label


def main(routing=False, full=True, overload=False, lifecycle=False, acceptance=None, reserve=None):
    root = Path(__file__).resolve().parents[1]
    ticket = "ticket09" if lifecycle else "ticket07" if overload else "ticket05" if routing else "ticket04"
    name = "artifactrelay-" + ticket + "-" + uuid.uuid4().hex[:12]
    output = acceptance or root / "artifacts" / ticket / name
    output.mkdir(parents=True)
    commands = []

    def docker(*args):
        command = ["rtk", "proxy", "docker", *map(str, args)]
        if acceptance:
            from failure_checks import execute, MIB
            reserve()
            code, stdout, stderr = execute(command, os.environ, 2 * MIB)
        else:
            result = subprocess.run(command, capture_output=True, text=True)
            code, stdout, stderr = result.returncode, result.stdout, result.stderr
        commands.append({"command": command, "exit": code, "stdout": stdout, "stderr": stderr})
        if acceptance:
            data = gzip.compress(json.dumps(commands).encode())
            if len(data) > 2 * MIB:
                raise RuntimeError("Go evidence budget exhausted")
            (output / "commands.json.gz").write_bytes(data)
        else:
            (output / "commands.json").write_text(json.dumps(commands, indent=2) + "\n")
        if code:
            if acceptance and ('"Action":"fail"' in stdout or 'WARNING: DATA RACE' in stderr):
                raise GoFailure("Go test failed. See " + str(output / "commands.json.gz"))
            raise RuntimeError(stderr or stdout[-500:])
        return stdout

    created = []
    try:
        docker("network", "create", "--internal", "--label", "com.artifactrelay.purpose=" + ticket, name)
        created.append(("network", "rm", name))
        nodes = ["redis-a", "redis-b", "redis-c"] if routing else ["redis"]
        for node in nodes:
            docker("create", "--name", name + "-" + node, "--network", name, "--network-alias", node,
                   "--read-only", "--memory", "256m", "--memory-swap", "256m", "--cpus", "0.5",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                   "--mount", f"type=bind,src={root}/config/redis.conf,dst=/redis.conf,readonly",
                   REDIS_IMAGE, "redis-server", "/redis.conf")
            created.append(("rm", "-f", name + "-" + node))
            docker("start", name + "-" + node)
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
                  "--env", "ARTIFACTRELAY_REDIS_ADDR=" + nodes[0] + ":6379"]
        if routing:
            runner += ["--env", "ARTIFACTRELAY_ROUTING_ADDRS=redis-a:6379,redis-b:6379,redis-c:6379",
                       "--env", "ARTIFACTRELAY_GATEWAY_BIN=/tmp/gateway"]
        runner += [GO_IMAGE]
        checks = [
            ("focused", ["go", "test", "-mod=readonly", "-race", "-json", "-p=1", "./cmd/gateway",
                         *(["./tools/feasibility"] if overload else []), "-run",
                         "TestGatewayOrigin|TestGatewayNative|TestGatewayRequestAdmission|TestGatewaySlowClient|TestGatewayOverload|TestGatewayCache|TestSharedRetrieval|TestGatewayShared|TestRedis|TestNative|TestDeclared" if overload else
                         "TestGatewayLifecycle|TestGatewayHealth|TestGatewayShared|TestGatewayNativeSocket|TestRoutingBinaryStartup" if lifecycle else
                         "TestRing|TestConfiguration|TestRouting|TestGatewayCache|TestCacheConfiguration" if routing else
                         "TestGatewayCache|TestCacheConfiguration", "-count=1" if overload else "-count=3",
                         "-timeout=120s" if overload or lifecycle else "-timeout=40s"]),
            ("vet", ["go", "vet", "-mod=readonly", "./..."]),
        ]
        if acceptance:
            timing = ("TestGatewayCacheStallBudget|TestGatewayOriginDeadline|TestGatewayOriginBudget"
                      "|TestGatewayRejectsVerifiedCandidateAfterOriginDeadline|TestGatewayOverloadIncomingTimeouts"
                      "|TestGatewayOverloadSlowDeliveryCleanup|TestSharedRetrievalDeadlineAndCompletionRaces")
            stateful = ("TestGatewayShared|TestSharedRetrievalAbandoned|TestGatewayOriginCapacity"
                        "|TestGatewayRequestAdmission|TestGatewayNativeSocket|TestGatewayCache"
                        "|TestGatewayOverload|TestGatewayLifecycle|TestGatewaySlowClient"
                        "|TestGatewayUnexpectedFailure|TestGatewayRefusedOrigin|TestGatewayDoesNotDeliver"
                        "|TestRetrievalDuringSaturatedScrape|TestRoutingColdWarm|TestRoutingUnavailableOwner"
                        "|TestGatewayFreshAttempts|TestGatewayHealth|TestRoutingBinaryStartup")
            checks = [(label, ["go", "test", "-mod=readonly", "-json", "-p=1", "./cmd/gateway",
                               "-count=1", "-timeout=120s", *flags])
                      for label, flags in (("timing", ["-run", timing]),
                                           ("stateful", ["-run", stateful, "-skip", timing]))]
            if full:
                checks = [("vet", ["go", "vet", "-mod=readonly", "./..."]),
                          ("full-suite", ["go", "test", "-mod=readonly", "-race", "-p=1", "-json",
                                          "./...", "-count=1", "-timeout=120s"])]
        elif full:
            checks += [("full-suite", ["go", "test", "-mod=readonly", "-race", "-p=1", "-json", "./...", "-count=1", "-timeout=90s"])]
        for label, args in checks:
            if routing and not lifecycle and label == "vet" and not acceptance:
                docker("stop", "--time", "1", name + "-redis-b")
                stopped = runner[:-1] + ["--env", "ARTIFACTRELAY_OWNER_STOPPED=1", GO_IMAGE]
                log = docker(*stopped, "go", "test", "-mod=readonly", "-race", "-json", "./cmd/gateway", "-run",
                             "^TestRoutingUnavailableOwner$", "-count=3", "-timeout=30s")
                (output / "stopped-owner.jsonl").write_text(log)
                docker("start", name + "-redis-b")
                print("PASS: stopped-owner", flush=True)
            if routing and label != "vet":
                args = ["sh", "-c", 'go build -mod=readonly -o /tmp/gateway ./cmd/gateway && exec "$@"', "checks", *args]
            log = docker(*runner, *args)
            if acceptance:
                results = [json.loads(line) for line in log.splitlines() if line.startswith("{")]
                if label != "vet":
                    check_test_events(results, label)
            else:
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
    if sys.argv[1:] == ["--lifecycle"]:
        main(routing=True, lifecycle=True)
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("usage: python tools/cache_checks.py [--lifecycle]")
