"""Ticket 14. Six isolated cold/warm series on the monitored Compose stack."""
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
from failure_checks import ARTIFACTS, ROOT, build, digest, snapshot, source_digests
from monitoring_checks import PROFILES


def run_series(parent, binaries, delay, repeat):
    name = f"{delay}ms-{repeat}"
    output = parent.output / name
    output.mkdir()
    case = Monitored(output, binaries)
    case.docker_root = parent.docker_root
    override = json.loads(case.override.read_text())
    override["services"]["origin"] = {"environment": {"ARTIFACTRELAY_HEADER_DELAY_MS": str(delay)}}
    case.override.write_text(json.dumps(override))
    case.record.update(campaign=parent.output.name, delay_ms=delay, repetition=repeat, override=override)
    result = {"run": name, "delay_ms": delay, "status": "incomplete"}
    parent.record["runs"].append(result)
    try:
        case.run_stack(latency=True)
        probe = case.record["latency"]
        assert len(probe["observations"]) == 512 and not probe["failures"]
        counts = Counter()
        for row in probe["observations"]:
            counts.update(row["delta"])
        peaks = {service: data["peak_bytes"] for service, data in case.record["service_resources"].items()}
        peaks["harness"] = int(probe["harness_resources"]["memory.peak"])
        assert counts == {"miss": 256, "hit": 256, "stored": 256, "attempts": 256, "origin": 256}
        result.update(summary=probe["summary"], counts=dict(counts), origin_peak=probe["origin_peak"],
                      harness_rss_kib=probe["peak_rss_kib"], harness_cpu_usec=int(probe["cpu_stat"]["usage_usec"]),
                      harness_throttled=int(probe["cpu_stat"]["nr_throttled"]), sockets=probe["socket_peaks"],
                      max_load_1m=max(row[0] for row in case.record["host_load"]),
                      peak_bytes=peaks, elapsed_seconds=probe["elapsed_seconds"], status="passed")
    except Exception as error:
        rows = case.record.get("latency", {}).get("observations", [])
        status = "incomplete" if case.record["status"] == "incomplete" else "failed"
        result.update(status=status, error=repr(error)[:1024], requests=len(rows),
                      failures=sum(row["status"] == "failed" for row in rows))
        case.record.update(status=status, error=result["error"])
        raise
    finally:
        case.save()
        parent.save()
    print(name, "passed", flush=True)


def aggregate(runs):
    summary = {}
    for delay in (0, 100):
        group = [run for run in runs if run["delay_ms"] == delay]
        assert len(group) == 3 and all(run["status"] == "passed" for run in group)
        metrics = []
        for run in group:
            values = {key: run[key] for key in ("origin_peak", "elapsed_seconds", "harness_rss_kib",
                                                "harness_cpu_usec", "harness_throttled", "max_load_1m")}
            values.update({f"{key} sockets": n for key, n in run["sockets"].items()})
            values.update(run["counts"])
            values.update({f"{service} peak_bytes": peak for service, peak in run["peak_bytes"].items()})
            for phase, stats in run["summary"].items():
                values.update({f"{phase} {key}": value for key, value in stats.items()})
            metrics.append(values)
        assert metrics[0].keys() == metrics[1].keys() == metrics[2].keys()
        summary[delay] = {}
        for key in metrics[0]:
            values = [row[key] for row in metrics]
            summary[delay][key] = [median(values), min(values), max(values)]
    return summary


def report(record):
    lines = ["# Paired retrieval", "", f"**{record['status'].upper()}** · {record['run']}", "",
             "Synthetic origin header delays. Each run uses fresh empty Redis nodes, seed 1000,",
             "manifest indices 0–255 in order and an immediate repeat. Monitoring and logging stay on.",
             "Fresh connections, ten-second guard, no retries. Rates use summed client times",
             "including streaming verification, excluding counter checks between requests.",
             "Nearest-rank percentiles describe these runs. With 256 samples p99 is the third",
             "slowest request. These results establish neither statistical significance nor full corpus residency.",
             "", "Commands, identities and limits are in evidence.json.gz. Each run directory",
             "contains its observations, counter deltas, resource timeline and cleanup evidence.", ""]
    for run in record["runs"]:
        lines.extend([f"## {run['run']} · {run['status']}", ""])
        if "error" in run:
            lines.append(f"{run['requests']} requests, {run['failures']} failed. {run['error']}")
            continue
        for phase, stats in run["summary"].items():
            lines.append(f"- {phase} · " + ", ".join(f"{key} {value:.3f}" for key, value in stats.items()))
        lines.append(f"- {run['counts']} · origin peak {run['origin_peak']} · elapsed {run['elapsed_seconds']:.3f} s")
        lines.append(f"- Peak bytes {run['peak_bytes']}")
        lines.append(f"- Harness peak RSS {run['harness_rss_kib']} KiB, CPU {run['harness_cpu_usec']} µs, "
                     f"throttled periods {run['harness_throttled']}, peak sockets {run['sockets']}")
        lines.append(f"- Highest host one-minute load {run['max_load_1m']:.2f} on {record['cpu_count']} CPUs")
        lines.append("")
    for delay, metrics in record.get("aggregate", {}).items():
        lines.extend([f"## {delay} ms · three repetitions", "", "| Metric | Median | Min | Max |", "| --- | ---: | ---: | ---: |"])
        for key, values in metrics.items():
            lines.append(f"| {key} | " + " | ".join(f"{value:.3f}" for value in values) + " |")
        lines.append("")
    if "error" in record:
        lines.append(record["error"])
    return "\n".join(lines) + "\n"


def main():
    if not __debug__ or len(sys.argv) != 1:
        raise SystemExit("Run with assertions enabled and no arguments")
    lockfile = ARTIFACTS / "ticket10" / "campaign.lock"
    lockfile.parent.mkdir(exist_ok=True)
    with lockfile.open("a") as lock, tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output = ARTIFACTS / "ticket14" / uuid.uuid4().hex
        output.mkdir(parents=True)
        print(output, flush=True)
        binaries = Path(tmp)
        parent = Case(output, binaries)
        record = parent.record
        record.update(run=output.name, status="incomplete", runs=[], started=time.time(),
                      command=["rtk", "proxy", "python3", "tools/latency.py"], platform=platform.platform(),
                      python=sys.version, cpu_count=os.cpu_count(), profiles=PROFILES, harness=[512, 2],
                      seed=1000, order="manifest indices 0–255, cold then warm", guard_seconds=10,
                      retries=0, monitoring=True, logging="non-blocking json-file, 2 × 5 MiB")
        try:
            parent.storage(6, monitoring=True)
            record["docker"] = parent.docker("info", "--format", "{{.ServerVersion}} {{.CgroupVersion}} {{.MemTotal}}")
            assert record["docker"].split()[1] == "2"
            record["compose"] = parent.docker("compose", "version")
            record["commit"] = parent.command("git", "rev-parse", "HEAD").strip()
            record["inputs"] = source_digests()
            record["corpus"] = snapshot()
            build(ROOT, binaries, parent.docker, "-tags=campaign")
            parent.storage(6, built=True, monitoring=True)
            record["binaries"] = {p.name: digest(p) for p in binaries.iterdir()}
            for delay in (0, 100):
                for repeat in range(1, 4):
                    parent.reserve()
                    run_series(parent, binaries, delay, repeat)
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
