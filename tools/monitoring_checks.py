"""Ticket 11. Run from the repo root with python3 tools/monitoring_checks.py."""
import http.client
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid
from urllib.parse import urlencode

from monitoring_logs import logs
from proxy_checks import PROXY_PROFILE
from stress_probe import check_growth
from failure_checks import (ARTIFACTS, GATEWAYS, MIB, NODES, ROOT, Campaign,
                            build, digest, placement, snapshot, source_digests, verify_trace)


PROFILES = {"proxy": PROXY_PROFILE, "origin": (128, .25), "prometheus": (256, .5),
            "grafana": (256, .25), **dict.fromkeys(GATEWAYS, (256, 1)),
            **dict.fromkeys(NODES, (256, .5))}


class Monitoring(Campaign):
    profiles = PROFILES

    def __init__(self, output, binaries):
        super().__init__(output, binaries)
        self.name = "artifactrelay-ticket11-" + uuid.uuid4().hex[:12]
        self.env.update(COMPOSE_PROFILES="monitoring", ARTIFACTRELAY_GRAFANA_PORT="0")
        self.record["name"] = self.name
        self.override.write_text(json.dumps({"services": dict.fromkeys(GATEWAYS, {
            "tmpfs": ["/events:rw,noexec,nosuid,nodev,size=1m,mode=1777"]})}))

    def inspect_stack(self):
        self.record["owned"] = self.inventory()
        assert len(self.record["owned"]["container"]) == len(self.profiles)
        assert len(self.record["owned"]["volume"]) == 2
        assert len(self.record["owned"]["network"]) == 2
        assert self.docker("network", "inspect", self.name + "_private", "--format", "{{.Internal}}").strip() == "true"
        self.containers = {}
        for service, (memory, cpu) in self.profiles.items():
            cid, config, mounts = self.container(self.name + "-" + service + "-1", service, memory, cpu)
            self.containers[service] = cid
            port = {"proxy": "8080/tcp", "grafana": "3000/tcp"}.get(service)
            if port:
                assert list(config["PortBindings"]) == [port]
                binding, = config["PortBindings"][port]
                assert binding["HostIp"] == "127.0.0.1"
            else:
                assert not config["PortBindings"] and config["NetworkMode"] == self.name + "_private"
            writable = {"prometheus": "/prometheus", "grafana": "/var/lib/grafana"}.get(service)
            assert [m["Destination"] for m in mounts if m["RW"]] == ([writable] if writable else [])
            assert all(m["Type"] == "volume" and m["Name"].startswith(self.name + "_") if m["RW"]
                       else m["Type"] == "bind" and Path(m["Source"]).is_relative_to(ROOT) for m in mounts)

    def descriptors(self):
        for service in self.profiles:
            limits = self.compose("exec", "-T", service, "cat", "/proc/1/limits")
            files = next(line.split()[3:5] for line in limits.splitlines() if line.startswith("Max open files"))
            if service == "proxy":
                assert files == ["1024", "1024"], files
            else:
                assert files[0] == "unlimited" or int(files[0]) >= 64, (service, files)
        for node in NODES:
            settings = self.redis(node, "CONFIG", "GET", "maxclients", "maxmemory", "maxmemory-policy",
                                  "maxmemory-clients", "client-query-buffer-limit", "proto-max-bulk-len",
                                  "client-output-buffer-limit", "appendonly", "save").splitlines()
            values = dict(zip(settings[::2], settings[1::2]))
            assert values["maxclients"] == "64" and values["maxmemory"] == str(64 * MIB)
            assert values["maxmemory-policy"] == "allkeys-lru" and values["appendonly"] == "no"
            assert values["maxmemory-clients"] == str(32 * MIB)
            assert values["client-query-buffer-limit"] == str(4 * MIB)
            assert values["proto-max-bulk-len"] == str(MIB)
            assert "normal 4194304 0 0" in values["client-output-buffer-limit"]

    @contextmanager
    def timeline(self, host_load=False):
        # Sample only the cgroups of the inspected project, without starting
        # additional processes inside the measured containers.
        paths = {service: Path("/sys/fs/cgroup/system.slice") / ("docker-" + cid + ".scope")
                 for service, cid in self.containers.items()}
        stop = threading.Event()
        start = time.monotonic()
        rows = self.record["timeline"] = []

        def capture():
            while not stop.is_set():
                current = {}
                for name, path in paths.items():
                    cpu = dict(line.split() for line in (path / "cpu.stat").read_text().splitlines())
                    current[name] = [int((path / "memory.current").read_text()),
                                     int(cpu["usage_usec"]), int(cpu["nr_throttled"])]
                rows.append([time.monotonic() - start, current])
                if host_load:
                    self.record.setdefault("host_load", []).append(os.getloadavg())
                    self.record.setdefault("controller", []).append([time.monotonic(), time.process_time()])
                stop.wait(1)

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(capture)
            try:
                yield
            finally:
                stop.set()
                future.result()
        assert len(rows) >= 2

    def resources(self):
        self.log_usage()
        for service, (memory, cpu) in self.profiles.items():
            limit, peak, quota, *events = self.compose("exec", "-T", service, "cat",
                "/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.peak",
                "/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/memory.events").splitlines()
            cpu_used = self.compose("exec", "-T", service, "cat", "/sys/fs/cgroup/cpu.stat")
            assert int(cpu_used.splitlines()[0].split()[1]) > 0
            assert int(limit) == memory * MIB and int(peak) <= int(limit) + os.sysconf("SC_PAGE_SIZE"), (
                service, "memory.peak", int(peak), "memory.max", int(limit))
            q, period = map(int, quota.split())
            assert q / period == cpu
            counters = dict(line.split() for line in events)
            self.record.setdefault("service_resources", {})[service] = {
                "peak_bytes": int(peak), "limit_bytes": int(limit), "cpu_max": quota,
                "cpu_stat": dict(line.split() for line in cpu_used.splitlines()), "events": counters}
            assert counters["oom"] == counters["oom_kill"] == "0", (service, counters)
        for service, path, budget in (("prometheus", "/prometheus", 1024), ("grafana", "/var/lib/grafana", 64)):
            data = self.compose("exec", "-T", service, "du", "-ak", path)
            used = int(data.splitlines()[-1].split()[0])
            self.record.setdefault("volume_kib", {})[service] = used
            assert used <= budget * 1024
        self.reserve()

    def verify_cleanup(self, stop):
        state = self.record["cleanup_state"] = {}
        for host in GATEWAYS:
            if host not in self.profiles:
                continue
            snapshot = json.loads(self.compose("exec", "-T", host, "cat", "/events/state"))
            elapsed = time.monotonic() - stop
            state[host] = {"elapsed": elapsed, **snapshot}
            assert 0 <= elapsed <= 6, (host, elapsed)
            assert snapshot["registry"] == snapshot["requests"] == snapshot["origin"] == 0, state
            assert set(snapshot["pools"]) == {"cache-a", "cache-b", "cache-c"}
            assert all(0 <= active == idle <= 8 for active, idle in snapshot["pools"].values()), state
        self.record["redis_clients"] = {n: int(self.counters(n)["connected_clients"]) - 1 for n in NODES}
        assert all(0 <= count <= 16 for count in self.record["redis_clients"].values())

    def post_gc(self, host, final):
        # Observe natural GC after the six-second cleanup gate has passed.
        samples = self.record.setdefault("post_gc", {}).setdefault(host, [])
        cycles = "go_gc_duration_seconds_count"
        for _ in range(10):
            time.sleep(2)
            self.reserve()
            data = self.compose("exec", "-T", "prometheus", "wget", "-qO-", f"http://{host}:8080/metrics")
            values = {key: float(value) for key, value in (line.rsplit(" ", 1) for line in data.splitlines()
                      if line.startswith(("go_memstats_heap_", "go_goroutines ", "process_open_fds ",
                                          "process_resident_memory_bytes ", cycles + " ")))}
            samples.append({"elapsed": time.monotonic() - self.record["stress"]["stop"], **values})
            if values[cycles] > final[cycles]:
                break
        return samples[-1]

    def prom(self, path):
        data = self.compose("exec", "-T", "prometheus", "wget", "-qO-", "http://127.0.0.1:9090/api/v1/" + path)
        response = json.loads(data)
        assert response["status"] == "success"
        return response["data"]

    def grafana(self, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request("POST" if body else "GET", path, json.dumps(body) if body else None,
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            raw = response.read(512 * 1024)
            assert response.status == 200 and len(raw) < 512 * 1024, (path, response.status, raw[:300])
            return json.loads(raw)
        finally:
            connection.close()

    def seed_retention(self):
        # Two real, closed blocks on the new volume. Only the older is outside the six-hour window.
        now = int(time.time())
        seed = self.output / "retention.om"
        seed.write_text(f"retention_probe 1 {now - 8 * 3600}\nretention_probe 2 {now - 3600}\n# EOF\n")
        self.compose("run", "--rm", "-T", "--no-deps", "--pull", "never", "--entrypoint", "/bin/promtool",
                     "-v", f"{seed}:/seed:ro", "prometheus", "tsdb", "create-blocks-from", "openmetrics",
                     "/seed", "/prometheus")
        self.record["seeded"] = self.compose("run", "--rm", "-T", "--no-deps", "--pull", "never",
                    "--entrypoint", "/bin/promtool", "prometheus", "tsdb", "list", "/prometheus")

    def dashboard(self):
        targets = self.prom("targets")["activeTargets"]
        assert len(targets) == 3
        assert all(t["health"] == "up" and t["scrapeInterval"] == "5s" and t["scrapeTimeout"] == "1s" for t in targets)
        samples = self.prom("query?" + urlencode({"query": "scrape_samples_scraped"}))["result"]
        assert len(samples) == 3 and all(0 < int(s["value"][1]) <= 2000 for s in samples)
        status = self.prom("status/runtimeinfo")
        assert "6h" in status["storageRetention"] and "128" in status["storageRetention"]
        retained = self.prom("query?" + urlencode({"query": "retention_probe[12h]"}))["result"]
        self.record["retained"] = retained
        assert len(retained) == 1 and [value for _, value in retained[0]["values"]] == ["2"], retained
        self.record["grafana_health"] = self.grafana("/api/health")
        assert self.record["grafana_health"]["database"] == "ok"
        dash = self.grafana("/api/dashboards/uid/retrieval")["dashboard"]
        self.record["queries"] = []
        assert len(dash["panels"]) == 12
        for panel in dash["panels"]:
            now = int(time.time() * 1000)
            queries = [dict(q, datasource=panel["datasource"], intervalMs=5000, maxDataPoints=100)
                       for q in panel["targets"]]
            results = self.grafana("/api/ds/query", {"queries": queries, "from": str(now - 60000), "to": str(now)})["results"]
            for query in queries:
                result = results[query["refId"]]
                assert not result.get("error") and any(any(v is not None for v in f["data"]["values"][1]) for f in result["frames"]), (panel["title"], result.get("error"))
                self.record["queries"].append({"expr": query["expr"], "frames": result["frames"]})

    def probe_metrics(self, mode):
        return self.probe("monitoring", mode)

    def verify_work(self):
        owner = placement(json.loads((ROOT / "config/gateway.json").read_text()))
        reads = {}
        self.record["peaks"] = {}
        for host in GATEWAYS:
            counts, peaks, observed = verify_trace(self.trace(host), owner)
            self.record["peaks"][host] = {"counts": counts, "peak": peaks}
            assert peaks["origin"] <= 4
            for node, count in observed.items():
                reads[node] = reads.get(node, 0) + count
        assert self.observer() == {node: reads.get(node.replace("redis-", "cache-"), 0) for node in NODES}

    def run_monitoring(self):
        self.storage(1, monitoring=True)
        self.record["commit"] = self.command("git", "rev-parse", "HEAD").strip()
        self.record["inputs"] = source_digests()
        self.record["corpus"] = snapshot()
        build(ROOT, Path(self.env["ARTIFACTRELAY_BIN_DIR"]), self.docker, "-tags=campaign")
        self.storage(1, built=True, monitoring=True)
        self.record["binaries"] = {p.name: digest(p) for p in Path(self.env["ARTIFACTRELAY_BIN_DIR"]).iterdir()}
        self.run_stack()

    def run_stack(self, stress=False, latency=False, throughput=()):
        self.reserve()
        assert not any(self.inventory().values())
        try:
            if throughput:
                self.compose("up", "--no-deps", "--no-start", "--pull", "never", *self.profiles)
            else:
                self.compose("create", "--pull", "never")
            self.inspect_stack()
            if not stress and not latency and not throughput:
                self.seed_retention()
            self.compose("start", *(self.profiles if throughput else ()))
            self.port = int(self.compose("port", "grafana", "3000").split(":")[1])
            self.record["status"] = "product-failed"
            self.descriptors()
            if latency or throughput:
                self.record["initial_keys"] = {node: int(self.redis(node, "DBSIZE")) for node in NODES}
                assert not any(self.record["initial_keys"].values())
                try:
                    with self.timeline(host_load=True):
                        if throughput:
                            try:
                                self.probe("throughput", *throughput)
                            finally:
                                phases = self.record.get("throughput", {}).get("phases", {})
                                measured = phases.get("measured", {})
                                if "counters" in measured:
                                    self.verify_cleanup(measured["stop"])
                                if any(g["cache_errors"] for phase in phases.values()
                                       for g in phase.get("gateways", {}).values()):
                                    self.record["redis_errorstats"] = {
                                        node: self.redis(node, "INFO", "errorstats") for node in NODES}
                        else:
                            self.probe("latency")
                finally:
                    if throughput:
                        states = self.record["service_states"] = {
                            name: json.loads(self.docker("inspect", "--format", "{{json .State}}", cid))
                            for name, cid in self.containers.items()}
                        failed = {name: state for name, state in states.items()
                                  if not state["Running"] or state["OOMKilled"]}
                        assert not failed, failed
                    self.resources()
                self.record["status"] = "passed"
                return
            if stress:
                with self.timeline():
                    self.record["stress"] = self.probe("stress")
                self.verify_cleanup(self.record["stress"]["stop"])
                self.resources()
                stress_report = self.record["stress"]
                final = stress_report["cleanup"][-1]["services"]
                for host in final:
                    check_growth(host, [row["services"][host] for row in stress_report["rounds"]], final[host],
                                 followup=lambda: self.post_gc(host, final[host]))
                self.record["status"] = "passed"
                return
            with self.timeline(), ThreadPoolExecutor(max_workers=1) as pool:
                workload = pool.submit(self.probe_metrics, "workload")
                time.sleep(40)
                self.resources()
                self.dashboard()
                assert not workload.done(), "dashboard must run during retrieval"
                self.record["workload"] = workload.result()
            self.resources()
            self.save()
            self.compose("stop", "grafana", "prometheus")
            self.record["stopped"] = self.probe_metrics("stopped")
            self.verify_work()
            for service in (*GATEWAYS, "origin", "proxy"):
                lines = self.compose("logs", "--no-color", "--no-log-prefix", "--tail", "30", service)
                assert "secret" not in lines and all(len(s.encode()) <= 2048 for s in lines.splitlines())
                assert all(key not in lines for key in self.record["corpus"])
                for line in lines.splitlines():
                    json.loads(line)
            rotation = logs(self, 6800, .01)
            assert rotation["first"] > 0 and not rotation["lost_inside"] and not rotation["lost_tail"]
            burst = logs(self, 4000, 0)
            assert burst["first"] == 0 and burst["lost_inside"] + burst["lost_tail"] > 0
            assert self.record["corpus"] == snapshot()
            assert self.record["inputs"] == source_digests()
        finally:
            self.cleaning = True
            try:
                try:
                    self.compose("ps", "-a")
                    gateways = [host for host in GATEWAYS if host in self.profiles]
                    self.compose("logs", "--no-color", "--tail", "20", "grafana", "prometheus", *gateways, "proxy")
                    if latency or throughput:
                        self.compose("logs", "--no-color", "--tail", "20", "origin", *NODES)
                finally:
                    self.compose("down", "--volumes", "--remove-orphans")
                self.record["remaining"] = self.inventory()
                assert not any(self.record["remaining"].values())
            finally:
                self.save()
        self.record["status"] = "passed"


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    output = ARTIFACTS / "ticket11" / uuid.uuid4().hex
    output.mkdir(parents=True)
    print(output, flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        campaign = Monitoring(output, Path(tmp))
        try:
            campaign.run_monitoring()
        finally:
            campaign.save()
