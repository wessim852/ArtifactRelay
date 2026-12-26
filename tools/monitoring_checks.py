"""Ticket 11. Run from the repo root with python3 tools/monitoring_checks.py."""
import http.client
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import time
import uuid
from urllib.parse import urlencode

from monitoring_logs import logs
from failure_checks import (ARTIFACTS, GATEWAYS, MIB, NODES, ROOT, Campaign,
                            build, digest, placement, snapshot, verify_trace)


PROFILES = {"proxy": (32, .25), "origin": (128, .25), "prometheus": (256, .5),
            "grafana": (256, .25), **dict.fromkeys(GATEWAYS, (256, 1)),
            **dict.fromkeys(NODES, (256, .5))}


class Monitoring(Campaign):
    def __init__(self, output, binaries):
        super().__init__(output, binaries)
        self.name = "artifactrelay-ticket11-" + uuid.uuid4().hex[:12]
        self.env.update(COMPOSE_PROFILES="monitoring", ARTIFACTRELAY_GRAFANA_PORT="0")
        self.record["name"] = self.name
        self.override.write_text(json.dumps({"services": dict.fromkeys(GATEWAYS, {
            "tmpfs": ["/events:rw,noexec,nosuid,nodev,size=1m,mode=1777"]})}))

    def inspect_stack(self):
        self.record["owned"] = self.inventory()
        assert len(self.record["owned"]["container"]) == 9
        assert len(self.record["owned"]["volume"]) == 2
        assert len(self.record["owned"]["network"]) == 2
        assert self.docker("network", "inspect", self.name + "_private", "--format", "{{.Internal}}").strip() == "true"
        for service, (memory, cpu) in PROFILES.items():
            fmt = "{{json .HostConfig}}\n{{json .Mounts}}\n{{.Image}}\n{{json .Config.Labels}}"
            config, mounts, image, labels = self.docker("inspect", "--format", fmt, self.name + "-" + service + "-1").splitlines()
            config, mounts, labels = map(json.loads, (config, mounts, labels))
            assert labels["com.docker.compose.project"] == self.name
            assert labels["com.docker.compose.service"] == service
            assert config["ReadonlyRootfs"] and not config["Privileged"] and not config["PublishAllPorts"]
            assert config["Memory"] == config["MemorySwap"] == memory * MIB and config["NanoCpus"] == cpu * 1e9
            assert config["CapDrop"] == ["ALL"] and "no-new-privileges:true" in config["SecurityOpt"]
            assert config["LogConfig"] == {"Type": "json-file", "Config": {
                "max-size": "5m", "max-file": "2", "mode": "non-blocking", "max-buffer-size": "1m"}}
            port = {"proxy": "8080/tcp", "grafana": "3000/tcp"}.get(service)
            if port:
                assert list(config["PortBindings"]) == [port]
                assert config["PortBindings"][port][0]["HostIp"] == "127.0.0.1"
            else:
                assert not config["PortBindings"] and config["NetworkMode"] == self.name + "_private"
            writable = {"prometheus": "/prometheus", "grafana": "/var/lib/grafana"}.get(service)
            assert [m["Destination"] for m in mounts if m["RW"]] == ([writable] if writable else [])
            assert all(m["Type"] == "volume" and m["Name"].startswith(self.name + "_") if m["RW"]
                       else m["Type"] == "bind" and Path(m["Source"]).is_relative_to(ROOT) for m in mounts)

    def resources(self):
        for service, (memory, cpu) in PROFILES.items():
            limit, peak, quota, *events = self.compose("exec", "-T", service, "cat",
                "/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.peak",
                "/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/memory.events").splitlines()
            assert int(limit) == memory * MIB and int(peak) <= int(limit) + os.sysconf("SC_PAGE_SIZE")
            q, period = map(int, quota.split())
            assert q / period == cpu
            counters = dict(line.split() for line in events)
            assert counters["oom"] == counters["oom_kill"] == "0", (service, counters)
        for service, path, budget in (("prometheus", "/prometheus", 1024), ("grafana", "/var/lib/grafana", 64)):
            data = self.compose("exec", "-T", service, "du", "-ak", path)
            assert int(data.splitlines()[-1].split()[0]) <= budget * 1024
        self.reserve()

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
        return json.loads(self.compose("run", "--rm", "-T", "--no-deps", "--pull", "never",
                          "--entrypoint", "python", "harness", "/tools/monitoring_probe.py", mode))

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
        files = [ROOT / "compose.yaml", ROOT / "go.mod", ROOT / "go.sum"]
        for directory in ("cmd", "internal", "config", "tools"):
            files.extend(p for p in (ROOT / directory).rglob("*") if p.is_file() and p.suffix in (".py", ".go", ".json", ".yml", ".conf"))
        self.record["inputs"] = {str(p.relative_to(ROOT)): digest(p) for p in files}
        self.record["corpus"] = snapshot()
        build(ROOT, Path(self.env["ARTIFACTRELAY_BIN_DIR"]), self.docker, "-tags=campaign")
        self.storage(1, built=True, monitoring=True)
        self.record["binaries"] = {p.name: digest(p) for p in Path(self.env["ARTIFACTRELAY_BIN_DIR"]).iterdir()}
        self.reserve()
        assert not any(self.inventory().values())
        try:
            self.compose("create", "--pull", "never")
            self.inspect_stack()
            self.seed_retention()
            self.compose("start")
            self.port = int(self.compose("port", "grafana", "3000").split(":")[1])
            with ThreadPoolExecutor(max_workers=1) as pool:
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
            self.record["status"] = "passed"
        finally:
            self.cleaning = True
            try:
                self.compose("ps", "-a")
                self.compose("logs", "--no-color", "--tail", "20", "grafana", "prometheus")
                self.compose("down", "--volumes", "--remove-orphans")
                self.record["remaining"] = self.inventory()
                assert not any(self.record["remaining"].values())
            finally:
                self.save()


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
