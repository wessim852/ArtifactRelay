"""Ticket 15. Run from the repository root with python3 tools/throughput.py."""
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
import tempfile
import time
import uuid

from acceptance import Case, Monitored
from failure_checks import ARTIFACTS, CORPUS, NODES, ROOT, build, digest, snapshot, source_digests
from monitoring_checks import PROFILES
from routing_checks import placement


LEVELS = (1, 8, 32, 64)
STRESS = ARTIFACTS / "ticket13/accepted-9231b1d/evidence.json"


def configure(case, count):
    case.profiles = PROFILES.copy()
    override = json.loads(case.override.read_text())
    if count == 1:
        del case.profiles["gateway-b"]
        del override["services"]["gateway-b"]
        for service, filename, peer in (
                ("proxy", "nginx.conf", "        server gateway-b:8080 resolve max_conns=32 max_fails=1 fail_timeout=2s;\n"),
                ("prometheus", "prometheus.yml", ', "gateway-b:8080"')):
            original = (ROOT / "config" / filename).read_text()
            assert original.count(peer) == 1
            path = case.output / filename
            path.write_text(original.replace(peer, ""))
            target = "nginx" if service == "proxy" else service
            override["services"][service] = {"volumes": [f"{path}:/etc/{target}/{filename}:ro"]}
            case.record.setdefault("config", {})[filename] = digest(path)
    case.override.write_text(json.dumps(override))
    case.record.update(override=override, profiles=case.profiles)


def resources(record, phase):
    start = phase["started"]
    end = start + phase["elapsed_seconds"]
    samples = [(t, cpu, services) for (t, cpu), (_, services) in zip(record["controller"], record["timeline"])
               if start <= t <= end]
    assert len(samples) >= 2
    first, last = samples[0], samples[-1]
    elapsed = last[0] - first[0]
    values = {"controller cores": (last[1] - first[1]) / elapsed,
              "host load 1m": max(row[0] for row in record["host_load"]),
              "harness cores": phase["cpu"]["usage_usec"] / 1e6 / phase["elapsed_seconds"],
              "harness throttled": phase["cpu"]["nr_throttled"],
              "harness peak bytes": int(record["throughput"]["harness_resources"]["memory.peak"])}
    for service, data in record["service_resources"].items():
        before, after = first[2][service], last[2][service]
        values[service + " cores"] = (after[1] - before[1]) / 1e6 / elapsed
        values[service + " throttled"] = after[2] - before[2]
        values[service + " peak bytes"] = data["peak_bytes"]
    return values


def run_case(parent, binaries, count, clients, repeat):
    name = f"{count}gw-{clients}clients-{repeat}"
    output = parent.output / name
    output.mkdir()
    case = Monitored(output, binaries)
    case.docker_root = parent.docker_root
    result = {"name": name, "gateways": count, "clients": clients, "repeat": repeat, "status": "incomplete"}
    parent.record["runs"].append(result)
    case.record.update(result)
    try:
        configure(case, count)
        case.run_stack(throughput=(count, clients))
        probe = case.record["throughput"]
        phase = probe["phases"]["measured"]
        assert len(probe["prewarm"]) == 64 and probe["socket_peaks"]["load"] == clients
        metrics = {key: value for key, value in phase.items() if key != "started" and isinstance(value, (int, float))}
        metrics.update({key: phase["rejections"].get(key, 0) for key in ("overloaded", "proxy_unavailable")})
        metrics.update({key: phase["delta"].get(key, 0) for key in ("hit", "miss", "stored", "attempts", "origin", "joins")})
        metrics["origin peak"] = phase["counters"]["peak"]
        metrics.update(resources(case.record, phase))
        result.update(metrics=metrics, status="passed")
    except Exception as error:
        status = "incomplete" if case.record["status"] == "incomplete" else "failed"
        result.update(status=status, error=repr(error)[:1024])
        case.record.update(result)
        raise
    finally:
        case.save()
        parent.save()
    print(name, round(metrics["requests_per_second"], 1), "verified/s", metrics["failed"], "rejected", flush=True)


def aggregate(runs):
    summary = {}
    for count in (1, 2):
        for clients in LEVELS:
            group = [r for r in runs if (r["gateways"], r["clients"]) == (count, clients)]
            assert sorted(r["repeat"] for r in group) == [1, 2, 3] and all(r["status"] == "passed" for r in group)
            rows = [r["metrics"] for r in group]
            assert all(row.keys() == rows[0].keys() for row in rows)
            summary[f"{count}gw-{clients}clients"] = {}
            for key in rows[0]:
                values = [row[key] for row in rows]
                summary[f"{count}gw-{clients}clients"][key] = [median(values), min(values), max(values)]
    return summary


def report(record):
    lines = ["# Gateway scaling", "", f"**{record['status'].upper()}** · {record['run']}", "",
             "One to two gateways doubles CPU (1 to 2 cores), admission (32 to 64) and origin slots (4 to 8).",
             "NGINX shares 0.25 cores across the deployment. Three Redis nodes and monitoring stay enabled.",
             "Rates use verified deliveries over elapsed wall time including drain. Latency covers successful requests.",
             "Origin peak covers prewarming and load. Attempts and cache outcomes cover measured load only.", "",
             "## Runs", ""]
    for run in record["runs"]:
        name = run["name"]
        lines.append(f"- [{name}]({name}/evidence.json.gz) • {run['status']}")
        if "metrics" in run:
            lines.append("  " + " · ".join(f"{key} {value:.5g}" for key, value in run["metrics"].items()))
    for name, metrics in record.get("aggregate", {}).items():
        lines.extend(["", f"## {name}", "", "| Metric | Median | Min | Max |", "| --- | ---: | ---: | ---: |"])
        for key, values in metrics.items():
            lines.append("| " + key + " | " + " | ".join(f"{v:.6g}" for v in values) + " |")
    lines.extend(["", "## Separate stress evidence", "",
                  "The [accepted stress runs](../../ticket13/accepted-9231b1d/report.md) exercised 128 clients",
                  "for at least 60 seconds three times with slow readers, churn and rejections. All three settled",
                  "without OOM or generator throttling. These runs test resilience under pressure."])
    if "error" in record:
        lines.extend(["", record["error"]])
    return "\n".join(lines) + "\n"


def main():
    if not __debug__ or len(sys.argv) != 1:
        raise SystemExit("Run with assertions enabled and no arguments")
    lockfile = ARTIFACTS / "ticket10/campaign.lock"
    lockfile.parent.mkdir(exist_ok=True)
    with lockfile.open("a") as lock, tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output = ARTIFACTS / "ticket15" / uuid.uuid4().hex
        output.mkdir(parents=True)
        print(output, flush=True)
        binaries = Path(tmp)
        parent = Case(output, binaries)
        record = parent.record
        record.update(run=output.name, status="incomplete", runs=[], started=time.time(),
                      command=["rtk", "proxy", "python3", "tools/throughput.py"], platform=platform.platform(),
                      python=sys.version, cpu_count=os.cpu_count(), harness=[512, 2], seed=1000,
                      warmup=5, measured=30, guard_seconds=10, retries=0, monitoring=True,
                      order="manifest indices 0–31, cold then warm, client i starts at i and cycles")
        try:
            parent.storage(24, monitoring=True)
            record["docker"] = parent.docker("info", "--format", "{{.ServerVersion}} {{.CgroupVersion}} {{.MemTotal}}")
            assert record["docker"].split()[1] == "2"
            record["compose"] = parent.docker("compose", "version")
            record["commit"] = parent.command("git", "rev-parse", "HEAD").strip()
            record["inputs"] = source_digests()
            record["corpus"] = snapshot()
            items = record["items"] = json.loads((CORPUS / "manifest.json").read_text())["artifacts"][:32]
            owner = placement(json.loads((ROOT / "config/gateway.json").read_text()))
            record["owners"] = Counter(owner(item["sha256"]) for item in items)
            assert len(record["owners"]) == len(NODES)
            record["stress"] = json.loads(STRESS.read_text())
            assert record["stress"]["status"] == "passed"
            build(ROOT, binaries, parent.docker, "-tags=campaign")
            parent.storage(24, built=True, monitoring=True)
            record["binaries"] = {p.name: digest(p) for p in binaries.iterdir()}
            for clients in LEVELS:
                for repeat in range(1, 4):
                    for count in (1, 2):
                        parent.reserve()
                        run_case(parent, binaries, count, clients, repeat)
            parent.storage(0, built=True, monitoring=True)
            if record["inputs"] != source_digests() or record["corpus"] != snapshot():
                record["status"] = "invalid"
                raise RuntimeError("inputs changed during campaign")
            record["aggregate"] = aggregate(record["runs"])
            record["status"] = "passed"
        except Exception as error:
            record["error"] = repr(error)[:1024]
            if record["runs"] and record["runs"][-1]["status"] == "failed":
                record["status"] = "failed"
            raise
        finally:
            record["finished"] = time.time()
            parent.save()
            (output / "report.md").write_text(report(record))
            print("Gate:", record["status"], flush=True)


if __name__ == "__main__":
    main()
