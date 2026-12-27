"""Repeated correctness and resource acceptance on disposable ArtifactRelay stacks."""
import argparse
import fcntl
import gzip
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import sys
import tempfile
import time
import uuid

import cache_checks
from failure_checks import (ARTIFACTS, CORPUS, MIB, ROOT, SCENARIOS, Campaign, build, digest,
                            placement, size, snapshot, source_digests)
from monitoring_checks import Monitoring, PROFILES


CASES = ("api", *SCENARIOS, "maintenance", "monitoring", "stress")

# Each row names the checks whose evidence must be present for that guarantee.
MATRIX = {
    "Fixtures, identity, size boundaries, verified bytes before delivery": ("api", "go", "race"),
    "HTTP targets, framing, methods, feature rejection, headers and errors": ("api", "protocol", "race"),
    "Origin protocol, missing, corrupt, oversized, truncated, late and refused": ("faults", "origin-loss", "go", "race"),
    "Strict configuration, ring properties, fingerprint and planned refill": ("race", "maintenance"),
    "Owner-only atomic cache reads, verification, fallback and write failure": (
        "go", "race", "cache-loss", "combined", "corrupt", "oversized", "wrong-type", "write-failure"),
    "Redis eviction, client pressure and socket budgets": ("eviction", "pressure", "go", "race"),
    "Local and cross-gateway overlap, cancellation and abandoned work": ("go", "faults"),
    "Admission, shared, origin, inbound, Redis and proxy capacity": ("go", "faults", "protocol"),
    "Isolated deadlines, native idle/header, proxy inactivity and partial delivery": ("go", "api", "protocol"),
    "Passive exclusion, no replay, DNS replacement and recovery": ("protocol", "faults", "gateway-loss"),
    "Readiness, shutdown, forced close, restart and dependency failures": ("go", "gateway-loss", "combined"),
    "Exposure, read-only mounts, unprivileged services and effective quotas": ("monitoring", "stress"),
    "Bounded telemetry, logs, retention, dashboard and monitoring outage": ("monitoring", "race"),
    "128 clients, 60 seconds, slow delivery, churn, rejection and cleanup": ("stress",),
    "Storage, evidence integrity and cleanup": ("storage", *CASES, "go", "race"),
}


def gate(statuses, required=3):
    if "product-failed" in statuses:
        return "failed"
    if statuses.count("passed") == required and all(s in ("passed", "invalid") for s in statuses):
        return "passed"
    return "incomplete"


def report(record):
    gates = record["gates"]
    lines = ["# ArtifactRelay acceptance", "", f"**{record['status'].upper()}** · {record['run']}", "",
             "| Guarantee | Checks | Result |", "| --- | --- | --- |"]
    for label, checks in MATRIX.items():
        states = [gates[check] for check in checks]
        result = "failed" if "failed" in states else "passed" if all(s == "passed" for s in states) else "incomplete"
        lines.append(f"| {label} | {', '.join(checks)} | {result} |")
    lines.extend(["", "## Runs", "", "| Check | Results | Gate |", "| --- | --- | --- |"])
    for name, status in gates.items():
        runs = [r["status"] for r in record["cases"].get(name, [])]
        if name == "go":
            runs = record["go"]
        lines.append(f"| {name} | {', '.join(runs) or '—'} | {status} |")
    for name, results in record["cases"].items():
        for i, result in enumerate(results, 1):
            if "error" in result:
                lines.extend(["", f"**{result['repetition']}-{name}**", "", "```", result["error"], "```"])
    if record["cases"]["stress"]:
        lines.extend(["", "## Stress", "", "| Run | Seconds | Delivered | Rejected | Churn | Cleanup (s) | Generator throttled |",
                      "| --- | --- | --- | --- | --- | --- | --- |"])
        for result in record["cases"]["stress"]:
            if "stress" in result:
                s = result["stress"]
                counts = s["results"]
                rejected = counts.get("overloaded", 0) + counts.get("proxy_unavailable", 0)
                lines.append(f"| {result['repetition']} | {s['seconds']:.2f} | {counts['slow'] + counts['fast']} | "
                             f"{rejected} | {counts['churn']} | {s['cleanup_seconds']:.3f} | {s['generator']['throttled']} |")
    if "error" in record:
        lines.extend(["", "```", record["error"], "```"])
    return "\n".join(lines) + "\n"


class Evidence:
    def reserve(self):
        free = min(shutil.disk_usage(p).free for p in (ROOT, self.docker_root))
        used = sum(size(p) for p in ARTIFACTS.glob("ticket*")) + size(ARTIFACTS / "day1")
        if free < (2048 + 100 + 1024 + 64) * MIB or used + self.limit > 256 * MIB:
            self.record["status"] = "incomplete"
            raise RuntimeError("storage reserve threatened")
        self.record["min_free"] = min(self.record.get("min_free", free), free)
        self.record["evidence_bytes"] = used

    def save(self):
        data = gzip.compress(json.dumps(self.record, separators=(",", ":")).encode())
        if len(data) > self.limit:
            raise RuntimeError("evidence budget exhausted")
        target = self.output / "evidence.json.gz"
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(data)
        temporary.replace(target)


class Case(Evidence, Campaign):
    pass


class Monitored(Evidence, Monitoring):
    pass


def run_case(parent, name, repeat, binaries, manifest, owner):
    path = parent.output / f"{repeat}-{name}"
    path.mkdir()
    monitored = name in ("monitoring", "stress")
    case = (Monitored if monitored else Case)(path, binaries)
    case.docker_root = parent.docker_root
    case.artifacts = manifest["artifacts"]
    case.owner = owner
    case.record.update(scenario=name, repetition=repeat)
    start = time.monotonic()
    try:
        if monitored:
            case.record["corpus"] = parent.record["corpus"]
            case.record["inputs"] = parent.record["inputs"]
            case.run_stack(stress=name == "stress")
        else:
            sample = next(item for item in case.artifacts if item["size"] == 1024)
            case.run(name, sample, owner(sample["sha256"]).replace("cache-", "redis-"))
    except Exception as error:
        case.record["error"] = repr(error)[:1024]
        if case.record["status"] == "passed":
            case.record["status"] = "incomplete"
    finally:
        case.record["seconds"] = time.monotonic() - start
        case.save()
    result = {k: case.record[k] for k in ("status", "seconds", "error", "repetition") if k in case.record}
    if name == "stress" and case.record["status"] == "passed":
        stress = case.record["stress"]
        result["stress"] = {k: stress[k] for k in ("seconds", "results", "bytes", "latency_seconds", "generator")}
        result["stress"]["cleanup_seconds"] = max(v["elapsed"] for v in case.record["cleanup_state"].values())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=CASES, help="diagnostic run only")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions required")
    root = ARTIFACTS / "ticket13"
    root.mkdir(exist_ok=True)
    lockfile = ARTIFACTS / "ticket10" / "campaign.lock"
    lockfile.parent.mkdir(exist_ok=True)
    with lockfile.open("a") as lock, tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output = root / uuid.uuid4().hex
        output.mkdir()
        print(output, flush=True)
        binaries = Path(tmp)
        parent = Case(output, binaries)
        record = parent.record
        record.update(status="incomplete", run=output.name, started=time.time(), platform=platform.platform(),
                      command=["rtk", "proxy", "python3", "tools/acceptance.py", *sys.argv[1:]],
                      cases={name: [] for name in CASES}, go=[], race="incomplete")
        try:
            parent.storage(0, monitoring=True)
            record["host"] = {"cpu_count": os.cpu_count(), "python": sys.version,
                              "docker": parent.docker("info", "--format", "{{.ServerVersion}} {{.CgroupVersion}} {{.MemTotal}}"),
                              "compose": parent.docker("compose", "version")}
            assert record["host"]["docker"].split()[1] == "2"
            record["commit"] = parent.command("git", "rev-parse", "HEAD").strip()
            record["inputs"] = source_digests()
            record["corpus"] = snapshot()
            manifest = json.loads((CORPUS / "manifest.json").read_text())
            record["seed"] = manifest["seed"]
            owner = placement(json.loads((ROOT / "config/gateway.json").read_text()))
            record["profiles"] = PROFILES
            assert sum(m for m, _ in PROFILES.values()) == 1984
            assert sum(c for _, c in PROFILES.values()) == 4.75
            record["campaign_caps"] = [2496, 6.75]
            if not args.scenario:
                for repeat in range(1, 4):
                    parent.reserve()
                    cache_checks.main(routing=True, full=False, acceptance=output / f"go-{repeat}",
                                      reserve=parent.reserve)
                    record["go"].append("passed")
                    parent.save()
            build(ROOT, binaries, parent.docker, "-tags=campaign")
            parent.storage(0, built=True, monitoring=True)
            record["binaries"] = {p.name: digest(p) for p in binaries.iterdir()}
            plan = [args.scenario] if args.scenario else CASES
            for repeat in range(1, 2 if args.scenario else 4):
                for name in plan:
                    parent.reserve()
                    for attempt in range(1, 4):
                        label = repeat if attempt == 1 else f"{repeat}-retry{attempt}"
                        result = run_case(parent, name, label, binaries, manifest, owner)
                        record["cases"][name].append(result)
                        print(label, name, result["status"], result.get("error", "")[-500:], flush=True)
                        parent.save()
                        if result["status"] != "invalid":
                            break
                    else:
                        return 1
                    if result["status"] in ("cleanup-failed", "setup", "incomplete"):
                        return 1
            if not args.scenario:
                parent.reserve()
                cache_checks.main(routing=True, full=True, acceptance=output / "race", reserve=parent.reserve)
                record["race"] = "passed"
            parent.storage(0, built=True, monitoring=True)
            try:
                assert record["inputs"] == source_digests() and record["corpus"] == snapshot()
            except (AssertionError, OSError, ValueError, KeyError):
                record["invalid"] = "inputs changed"
                raise
            record["verified_inputs"] = True
        except cache_checks.GoFailure as error:
            record["error"] = str(error)
            if len(record["go"]) == 3:
                record["race"] = "failed"
            else:
                record["go"].append("product-failed")
            raise
        except Exception as error:
            record["error"] = repr(error)[:1024]
            raise
        finally:
            record["gates"] = {name: gate([r["status"] for r in results])
                               for name, results in record["cases"].items()}
            record["gates"]["go"] = gate(record["go"])
            record["gates"]["race"] = record["race"]
            record["gates"]["storage"] = "passed" if record.get("verified_inputs") else "incomplete"
            if record.get("invalid"):
                record["gates"] = {name: "failed" if status == "failed" else "incomplete"
                                   for name, status in record["gates"].items()}
            record["status"] = ("failed" if "failed" in record["gates"].values() else
                                "invalid" if record.get("invalid") else
                                "passed" if record.get("verified_inputs") and
                                all(s == "passed" for s in record["gates"].values()) else "incomplete")
            record["finished"] = time.time()
            usage = resource.getrusage(resource.RUSAGE_SELF)
            record["controller"] = {"peak_rss_kib": usage.ru_maxrss, "cpu_seconds": usage.ru_utime + usage.ru_stime}
            parent.save()
            (output / "report.md").write_text(report(record))
            print("Gate:", record["status"], flush=True)
        return int(record["status"] != "passed" and
                   (not args.scenario or record["cases"][args.scenario][0]["status"] != "passed"))


if __name__ == "__main__":
    raise SystemExit(main())
