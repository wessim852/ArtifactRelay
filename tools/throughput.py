"""Ticket 15. Run from the repository root with python3 tools/throughput.py."""
import argparse
from collections import Counter
import fcntl
import gzip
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


def case_name(count, clients, repeat):
    return f"{count}gw-{clients}clients-{repeat}"


PLAN = [(count, clients, repeat) for clients in LEVELS for repeat in range(1, 4) for count in (1, 2)]


def remaining_cases(previous):
    if previous["status"] != "passed" or len(previous["runs"]) != 1:
        raise ValueError("Expected a passing single-case run")
    run, = previous["runs"]
    case = (run["gateways"], run["clients"], run["repeat"])
    if run["status"] != "passed" or case not in PLAN or case == PLAN[-1]:
        raise ValueError("Expected a passing case with repetitions remaining")
    return PLAN[PLAN.index(case) + 1:]


def retry_case(previous):
    failed = [run for run in previous["runs"] if run["status"] == "failed"]
    if previous["status"] != "failed" or len(failed) != 1:
        raise ValueError("Expected a campaign with exactly one failed repetition")
    run = failed[0]
    return run["gateways"], run["clients"], run["repeat"]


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
    name = case_name(count, clients, repeat)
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
        for key in ("hit", "miss", "stored", "attempts", "origin", "origin_socket", "joins",
                    "pool_exhausted", "write_pool_exhausted"):
            metrics[key] = phase["delta"].get(key, 0)
        metrics["origin peak"] = phase["counters"]["peak"]
        metrics["cleanup seconds"] = max(s["elapsed"] for s in case.record["cleanup_state"].values())
        metrics["harness RSS KiB"] = probe["peak_rss_kib"]
        metrics["load sockets"] = probe["socket_peaks"]["load"]
        metrics["diagnostic sockets"] = probe["socket_peaks"]["diagnostic"]
        metrics.update(resources(case.record, phase))
        result.update(metrics=metrics, status="passed")
    except Exception as error:
        status = "incomplete" if case.record["status"] == "incomplete" else "failed"
        result.update(status=status, error=repr(error)[:1024])
        if "throughput" in case.record:
            phase = case.record["throughput"]["phases"].get("measured", {})
            result["partial"] = {k: phase[k] for k in ("total", "failed", "successes", "rejections",
                                                       "elapsed_seconds") if k in phase}
            for name, phase in case.record["throughput"]["phases"].items():
                for host, details in phase.get("gateways", {}).items():
                    if details["cache_errors"]:
                        result.setdefault("cache_errors", {})[f"{name} {host}"] = details["cache_errors"]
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


def interpretation(summary):
    lines = ["", "## Observed scaling", ""]
    for clients in LEVELS:
        one, two = (summary[f"{n}gw-{clients}clients"] for n in (1, 2))
        a, b = (row["requests_per_second"][0] for row in (one, two))
        lines.append(f"- {clients} clients · median verified requests/s {a:.1f} → {b:.1f} "
                     f"({b / a:.2f}×). Median p99 {one['p99_ms'][0]:.1f} → {two['p99_ms'][0]:.1f} ms. "
                     f"Median rejections {one['failed'][0]} → {two['failed'][0]}.")
        for count, row in enumerate((one, two), 1):
            _, low, high = row["requests_per_second"]
            proxy = row["proxy cores"][0] / .25
            harness = row["harness cores"][0] / 2
            lines.append(f"  {count} gateway(s) · rates ranged from {low:.1f} to {high:.1f}/s. "
                         f"NGINX used {proxy:.0%} of quota with {row['proxy throttled'][0]} throttled periods. "
                         f"The harness used {harness:.0%} with {row['harness throttled'][0]} throttled periods.")
            if proxy >= .9 and row["proxy throttled"][0]:
                lines.append("  The shared proxy spent most of its CPU budget and was throttled. "
                             "This can limit delivery and increase waiting time as clients compete for it.")
            if harness >= .9 or row["harness throttled"][0]:
                lines.append("  Generator CPU pressure can limit the offered load.")
            if row["proxy_unavailable"][0]:
                lines.append("  Fast proxy rejections let clients start another request sooner. "
                             "Only successful deliveries contribute to the reported rate.")
    lines.extend(["", "The ranges describe three repetitions. CPU and throttling indicate pressure, "
                  "but cannot isolate the cause of every latency spike. A busy generator thread can "
                  "limit throughput even without quota throttling."])
    return lines


def report(record):
    lines = ["# Gateway scaling", "", f"**{record['status'].upper()}** · {record['run']}", "",
             "One to two gateways doubles CPU (1 to 2 cores), admission (32 to 64) and origin slots (4 to 8).",
             "NGINX shares 0.25 cores across the deployment. Three Redis nodes and monitoring stay enabled.",
             "Each GET uses a fresh HTTP/1.1 connection without retries. Clients wait for each response.",
             "Each run starts with empty caches, verifies 32 cold/warm pairs, then warms up for 5 s and measures for 30 s.",
             "Rates use verified deliveries over elapsed wall time including drain. Latency covers successful requests.",
             "Origin peak covers prewarming and load. Attempts and cache outcomes cover measured load only.",
             "A warm read can fall back to the origin when a Redis pool is exhausted. "
             "The harness checks deliveries against hits, joins and verified origin responses.", "",
             "## Runs", ""]
    for run in record["runs"]:
        name = run["name"]
        lines.append(f"- [{name}]({name}/evidence.json.gz) • {run['status']}")
        if "metrics" in run:
            lines.append("  " + " · ".join(f"{key} {value:.5g}" for key, value in run["metrics"].items()))
        if "partial" in run:
            lines.append("  " + str(run["partial"]))
        if "cache_errors" in run:
            lines.append("  Redis errors by phase, gateway, node and operation " + str(run["cache_errors"]))
    if "retry_of" in record:
        lines.extend(["", f"Single repetition of [the failed campaign](../{record['retry_of']}/report.md).",
                      "The gate applies to this repetition. The previous campaign retains its original result."])
    if "after" in record:
        lines.extend(["", f"Remaining cases after [the passing single case](../{record['after']}/report.md)."])
    if "case" in record or "after" in record:
        lines.extend(["", "The gate covers only the cases listed here. A full campaign requires all 24 cases."])
    if "aggregate" in record:
        lines.extend(interpretation(record["aggregate"]))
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
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--retry", type=uuid.UUID, help="rerun the single failed repetition of this campaign ID")
    selection.add_argument("--case", choices=[case_name(*case) for case in PLAN],
                           help="run one repetition with the current configuration")
    selection.add_argument("--after", type=uuid.UUID, help="run the remaining cases after a passing single-case ID")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions required")
    previous = None
    if args.retry or args.after:
        source = ARTIFACTS / "ticket15" / (args.retry or args.after).hex / "evidence.json.gz"
        with gzip.open(source) as archive:
            previous = json.load(archive)
        plan = [retry_case(previous)] if args.retry else remaining_cases(previous)
    elif args.case:
        plan = [case for case in PLAN if case_name(*case) == args.case]
    else:
        plan = PLAN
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
                      command=["rtk", "proxy", "python3", *sys.argv], platform=platform.platform(),
                      python=sys.version, cpu_count=os.cpu_count(), harness=[512, 2], seed=1000,
                      warmup=5, measured=30, guard_seconds=10, retries=0, monitoring=True,
                      order="manifest indices 0–31, cold then warm, client i starts at i and cycles")
        try:
            if args.retry:
                record["retry_of"] = args.retry.hex
            if args.after:
                record["after"] = args.after.hex
            if args.case:
                record["case"] = args.case
            parent.storage(len(plan), monitoring=True)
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
            parent.storage(len(plan), built=True, monitoring=True)
            record["binaries"] = {p.name: digest(p) for p in binaries.iterdir()}
            if previous:
                for key in ("binaries", "corpus", "docker", "compose", "seed", "warmup", "measured", "guard_seconds"):
                    if record[key] != previous[key]:
                        raise RuntimeError(f"Retry differs from original campaign in {key}")
                for path, identity in previous["inputs"].items():
                    if (args.after or not path.startswith("tools/")) and record["inputs"].get(path) != identity:
                        raise RuntimeError(f"Retry input changed: {path}")
                if args.after and record["inputs"].keys() != previous["inputs"].keys():
                    raise RuntimeError("Input files changed since the single case")
            for case in plan:
                parent.reserve()
                run_case(parent, binaries, *case)
            parent.storage(0, built=True, monitoring=True)
            if record["inputs"] != source_digests() or record["corpus"] != snapshot():
                record["status"] = "invalid"
                raise RuntimeError("inputs changed during campaign")
            if plan == PLAN:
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
