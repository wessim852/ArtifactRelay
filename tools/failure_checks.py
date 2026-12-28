"""Run private failure scenarios on fresh, project-owned Compose stacks."""
import argparse
from collections import Counter
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import statistics
import subprocess
import tempfile
import time
import uuid

from proxy_checks import CLIENT_IMAGE, PROXY_PROFILE, build
from routing_checks import fingerprint, placement


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
CORPUS = ARTIFACTS / "fixtures/corpus"
MIB = 1 << 20
GATEWAYS = ("gateway-a", "gateway-b")
NODES = ("redis-a", "redis-b", "redis-c")
SCENARIOS = ("cache-loss", "origin-loss", "combined", "gateway-loss", "corrupt", "oversized",
             "wrong-type", "write-failure", "eviction", "pressure", "faults", "protocol")


def verify_trace(data, owner):
    limits = {"request": (32, 5.25), "shared": (32, 3.25), "read": (8, .15),
              "write": (8, .15), "origin": (4, 2.2)}
    active = {}
    work = {}
    counts, peaks = Counter(), Counter()
    last = 0
    reads = Counter()
    for index, row in enumerate(data.splitlines(), 1):
        seq, stamp, event, key, *node = row.split()
        assert int(seq) == index and int(stamp) >= last, row
        last = int(stamp)
        kind = event.rstrip("+-")
        if kind in ("read", "write", "hit"):
            assert node == [owner(key)], row
        if event == "read+":
            reads[node[0]] += 1
        if event == "shared+":
            assert key not in work, row
            work[key] = Counter()
        if kind != "request":
            assert key in work, row
            work[key][event] += 1
        counts[event] += 1
        if event.endswith("+"):
            assert kind in limits, row
            active.setdefault((kind, key), []).append(last)
            current = sum(len(starts) for (name, _), starts in active.items() if name == kind)
            peaks[kind] = max(peaks[kind], current)
            assert current <= limits[kind][0], row
        elif event.endswith("-"):
            start = active[kind, key].pop(0)
            assert (last - start) / 1e9 <= limits[kind][1], row
        else:
            assert event in ("hit", "dial", "rejected"), row
        if event == "shared-":
            ops = work.pop(key)
            assert ops["read+"] == 1 and ops["origin+"] + ops["hit"] + ops["rejected"] == 1, ops
            assert ops["dial"] <= ops["origin+"] and ops["write+"] <= ops["origin+"], ops
            for name in ("read", "write", "origin"):
                assert ops[name + "+"] == ops[name + "-"], ops
    assert not work and not any(active.values()), active
    return counts, peaks, reads


def size(path):
    return sum(p.stat().st_blocks * 512 for p in [path, *path.rglob("*")] if not p.is_symlink())


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def source_digests():
    inputs = [ROOT / "compose.yaml", ROOT / "go.mod", ROOT / "go.sum",
              *(p for p in (ROOT / "config").rglob("*") if p.is_file()),
              *(ROOT / "cmd").rglob("*.go"), *(ROOT / "internal").rglob("*.go"), *(ROOT / "tools").glob("*.py")]
    return {str(path.relative_to(ROOT)): digest(path) for path in inputs}


def snapshot():
    files = {p.name: digest(p) for p in CORPUS.iterdir() if p.is_file() and not p.is_symlink()}
    assert len(files) == 263 and all(key == value for key, value in files.items() if key != "manifest.json")
    manifest = json.loads((CORPUS / "manifest.json").read_text())
    assert manifest["seed"] == 1000 and manifest["generator_version"] == 1
    assert len(manifest["artifacts"]) == 262
    for item in manifest["artifacts"]:
        assert item["sha256"] in files and (CORPUS / item["sha256"]).stat().st_size == item["size"]
    return files


def execute(command, env, budget, guard=None):
    """Bound both pipes and the wall time, even for a broken probe."""
    output = [bytearray(), bytearray()]
    deadline = time.monotonic() + 120
    with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            with selectors.DefaultSelector() as streams:
                streams.register(proc.stdout, selectors.EVENT_READ, 0)
                streams.register(proc.stderr, selectors.EVENT_READ, 1)
                while streams.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(command)
                    if guard:
                        guard()
                    for key, _ in streams.select(min(1, remaining) if guard else remaining):
                        chunk = os.read(key.fd, 16384)
                        if not chunk:
                            streams.unregister(key.fd)
                            continue
                        output[key.data].extend(chunk)
                        if sum(map(len, output)) > budget:
                            raise RuntimeError("capture limit exceeded")
            proc.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            if proc.poll() is None:
                proc.kill()
    return proc.returncode, *(data.decode(errors="replace") for data in output)


def cache_error_event(line):
    gateway, sep, payload = line.partition(b"|")
    gateway = gateway.strip()
    if not sep or gateway not in (b"gateway-a-1", b"gateway-b-1") or b'"msg":"cache"' not in payload:
        return None
    event = json.loads(payload)
    if (event.get("outcome") != "error" or event.get("operation") != "read"
            or event.get("node") not in ("cache-a", "cache-b", "cache-c")
            or event.get("reason") not in ("timeout", "connection", "redis", "invalid_reply", "verification_deadline")
            or not isinstance(event.get("shared_id"), int)):
        return None
    return {"gateway": gateway.decode(), **{k: event[k] for k in ("node", "operation", "reason", "shared_id")}}


def record_cache_failure(errors, line):
    if len(errors) < 16:
        event = cache_error_event(line)
        if event:
            errors.append(event)
            return
    if not errors or b'"msg":"origin_fetch"' not in line:
        return
    gateway, sep, payload = line.partition(b"|")
    if not sep or gateway.strip() not in (b"gateway-a-1", b"gateway-b-1"):
        return
    result = json.loads(payload)
    if result.get("msg") != "origin_fetch" or result.get("outcome") != "ok":
        return
    for event in errors:
        if event["gateway"] == gateway.strip().decode() and event["shared_id"] == result.get("shared_id"):
            event["origin_verified"] = True


class Campaign:
    def __init__(self, output, binaries):
        self.output = output
        self.name = "artifactrelay-ticket10-" + uuid.uuid4().hex[:12]
        self.env = dict(os.environ, ARTIFACTRELAY_BIN_DIR=str(binaries), ARTIFACTRELAY_API_PORT="0",
                        ARTIFACTRELAY_UID=str(os.getuid()), ARTIFACTRELAY_GID=str(os.getgid()))
        self.record = {"name": self.name, "status": "setup", "commands": [], "checks": []}
        self.override = output / "override.json"
        self.limit = 2 * MIB
        self.remaining = self.limit - 256 * 1024
        self.cleaning = False

    def save(self):
        data = json.dumps(self.record, separators=(",", ":")).encode()
        assert len(data) <= self.limit, "evidence budget exhausted"
        target = self.output / "evidence.json"
        target.write_bytes(data)

    def command(self, *args, guard=None):
        command = ["rtk", "proxy", *map(str, args)]
        entry = {"argv": command, "started": time.monotonic()}
        self.record["commands"].append(entry)
        try:
            budget = min(512 * 1024, self.remaining + (64 * 1024 if self.cleaning else 0))
            if budget < 4096:
                self.record["status"] = "incomplete"
                raise RuntimeError("evidence budget exhausted")
            code, out, err = execute(command, self.env, budget, guard)
            entry.update(exit=code, stdout=out, stderr=err)
            self.remaining -= len(json.dumps(entry).encode()) + 64
            if code:
                raise RuntimeError(f"{command}: {err[-500:]}")
            return out
        finally:
            entry["seconds"] = time.monotonic() - entry["started"]

    def docker(self, *args):
        return self.command("docker", *args)

    def log_usage(self):
        # Count retained payload, including rotated records, without buffering
        # the whole stream or reading Docker's private files.
        command = ["rtk", "proxy", "docker", "compose", "-p", self.name, "-f", str(ROOT / "compose.yaml"),
                   "-f", str(self.override), "logs", "--no-color", "--no-log-prefix"]
        errors = None
        if "redis_errorstats" in self.record:
            command.pop()
            errors = self.record["cache_error_events"] = []
        entry = {"argv": command, "payload_bytes": 0}
        self.record["commands"].append(entry)
        with subprocess.Popen(command, cwd=ROOT, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as proc:
            read = proc.stdout.readline if errors is not None else proc.stdout.read
            for chunk in iter(lambda: read(65536), b""):
                entry["payload_bytes"] += len(chunk)
                if errors is not None:
                    record_cache_failure(errors, chunk)
                if entry["payload_bytes"] > 100 * MIB:
                    proc.kill()
                    raise AssertionError("campaign log budget exceeded")
            entry["exit"] = proc.wait(timeout=10)
            assert entry["exit"] == 0
        self.record["log_payload_bytes"] = entry["payload_bytes"]

    def storage(self, runs, built=False, monitoring=False):
        images = set(self.docker("compose", "--profile", "checks", "--profile", "monitoring",
                                 "config", "--images").split())
        image_bytes = sum(map(int, self.docker("image", "inspect", *sorted(images), "--format", "{{.Size}}").split()))
        docker_root = Path(self.docker("info", "--format", "{{.DockerRootDir}}").strip())
        free = {str(path): shutil.disk_usage(path).free for path in (ROOT, docker_root)}
        evidence = sum(size(p) for p in ARTIFACTS.glob("ticket*")) + size(ARTIFACTS / "day1")
        scratch = size(ARTIFACTS / "bin") + sum(size(p) for p in (ROOT / ".cache").glob("tmp*"))
        cache = size(ROOT / ".cache") - scratch + size(ARTIFACTS / "bin")
        fixtures = size(ARTIFACTS / "fixtures")
        inventory = self.inventory()
        assert not any(inventory.values()), inventory
        # Account for the optional monitoring profile before creating its volumes.
        usage = {"fixtures": (fixtures, 0, 320), "images": (image_bytes, 0, 4096),
                 "evidence": (evidence, (runs + 1) * self.limit, 256),
                 "scratch": (scratch, 0 if built else 32 * MIB, 512),
                 "build_cache": (cache, 0 if built else 256 * MIB, 2048),
                 "logs": (0, (100 if monitoring else 90) * MIB, 100),
                 "metrics": (0, 1024 * MIB if monitoring else 0, 1024),
                 "state": (0, 64 * MIB if monitoring else 0, 64)}
        self.record["post_build_storage" if built else "storage"] = {
            "inventory": inventory, "images": sorted(images), "free_bytes": free, "categories_used_planned_limit_MiB": {
            key: [used / MIB, planned / MIB, limit] for key, (used, planned, limit) in usage.items()}}
        assert all(used + planned <= limit * MIB for used, planned, limit in usage.values()), usage
        assert sum(used + planned for used, planned, _ in usage.values()) <= 10240 * MIB
        assert min(free.values()) >= 2048 * MIB + sum(planned for _, planned, _ in usage.values()), free
        self.docker_root = docker_root
        self.evidence_budget = 256 * MIB - evidence + size(ARTIFACTS / "ticket10")

    def reserve(self):
        free = min(shutil.disk_usage(p).free for p in (ROOT, self.docker_root))
        if free < (2048 + 100) * MIB or size(ARTIFACTS / "ticket10") + self.limit > self.evidence_budget:
            self.record["status"] = "incomplete"
            raise RuntimeError("storage reserve threatened")
        self.record["min_free"] = min(free, self.record.get("min_free", free))

    def compose(self, *args):
        return self.docker("compose", "-p", self.name, "-f", ROOT / "compose.yaml", "-f", self.override, *args)

    def inventory(self):
        label = "label=com.docker.compose.project=" + self.name
        return {kind: self.docker(kind, "ls", *flags, "--filter", label, "-q").split()
                for kind, flags in (("container", ["-a"]), ("network", []), ("volume", []))}

    def probe(self, mode, *args):
        self.reserve()
        prior = self.record["status"]
        self.record["status"] = "setup" if prior == "setup" else "incomplete"
        name = self.name + "-client-" + str(len(self.record["commands"]))
        assert not self.docker("ps", "--filter", "label=com.docker.compose.service=harness", "-q")
        self.compose("run", "-d", "--no-deps", "--pull", "never", "--name", name,
                     "--entrypoint", "python", "harness", "/tools/failure_probe.py", mode, *args)
        client = self.inspect(name, "harness")
        self.record.setdefault("harnesses", []).append(client)
        try:
            measured = mode in ("latency", "throughput")
            status = self.command("docker", "wait", name, guard=self.reserve if measured else None).strip()
            result = self.docker("logs", name)
            if status == "0" or (measured and result):
                report = json.loads(result)
                if measured:
                    self.record[mode] = report
            if status != "0":
                error = self.record["commands"][-1]["stderr"] or result
                if "AssertionError" in error or "invalid harness resources" in error or "socket leak" in error:
                    self.record["status"] = prior
                raise RuntimeError((mode, status, error[-500:]))
            self.record.setdefault("resources", []).append({"mode": mode, "sockets": report["socket_peaks"],
                                                           "cgroup": report["harness_resources"]})
            self.record["status"] = prior
            return report
        finally:
            self.docker("rm", "-f", client)

    def container(self, name, service, memory, cpu):
        fmt = "{{json .HostConfig}}\n{{json .Config.Labels}}\n{{json .Mounts}}\n{{json .State}}\n{{.Id}}"
        config, labels, mounts, state, cid = self.docker("inspect", "--format", fmt, name).splitlines()
        config, labels, mounts, state = map(json.loads, (config, labels, mounts, state))
        assert labels["com.docker.compose.project"] == self.name
        assert labels["com.docker.compose.service"] == service
        assert config["ReadonlyRootfs"] and not config["Privileged"] and not config["PublishAllPorts"]
        assert config["NetworkMode"] in (self.name + "_private", self.name + "_frontend")
        assert config["CapDrop"] == ["ALL"] and "no-new-privileges:true" in config["SecurityOpt"]
        assert config["LogConfig"] == {"Type": "json-file", "Config": {
            "max-size": "5m", "max-file": "2", "mode": "non-blocking", "max-buffer-size": "1m"}}
        assert not state["OOMKilled"]
        user = self.docker("inspect", "--format", "{{.Config.User}}", name).strip()
        assert user.split(":")[0] not in ("", "0", "root"), (service, user)
        assert not any(m["Destination"] == "/var/run/docker.sock" for m in mounts)
        assert config["Memory"] == config["MemorySwap"] == memory * MIB and config["NanoCpus"] == cpu * 1e9
        return cid, config, mounts

    def inspect(self, name, service):
        memory, cpu = {"harness": (512, 2), "origin": (128, .25), "proxy": PROXY_PROFILE,
                       **dict.fromkeys(GATEWAYS, (256, 1)), **dict.fromkeys(NODES, (256, .5))}[service]
        cid, config, mounts = self.container(name, service, memory, cpu)
        if service == "proxy":
            assert list(config["PortBindings"]) == ["8080/tcp"]
            binding, = config["PortBindings"]["8080/tcp"]
            assert binding["HostIp"] == "127.0.0.1"
        else:
            assert config["NetworkMode"] == self.name + "_private" and not config["PortBindings"]
        assert all(not m["RW"] and m["Type"] == "bind" and Path(m["Source"]).is_relative_to(ROOT)
                   for m in mounts), mounts
        return cid

    def retrieve(self, sample, status, code, attempts, host="proxy"):
        expected = dict(sample=sample, status=status, code=code, attempts=attempts, host=host)
        check = {"expected": expected}
        self.record["checks"].append(check)
        result = self.probe("retrieve", json.dumps(expected))
        check["actual"] = result["response"]
        check["origin_observations"] = None if attempts is None else result["after"]["attempts"][len(result["before"]["attempts"]):]

    def redis(self, node, *args):
        output = self.compose("exec", "-T", node, "redis-cli", "--raw", *args).strip()
        assert not output.startswith(("ERR", "WRONGTYPE", "NOPERM", "OOM")), output
        return output

    def counters(self, node):
        info = self.redis(node, "INFO", "all")
        return dict(line.split(":", 1) for line in info.splitlines() if ":" in line)

    def cache_fault(self, scenario, sample, node):
        key = sample["sha256"]
        if scenario == "corrupt":
            assert self.redis(node, "SET", key, "x" * sample["size"]) == "OK"
        elif scenario == "oversized":
            assert self.redis(node, "CONFIG", "SET", "proto-max-bulk-len", 8 * MIB) == "OK"
            try:
                for i in range(8):
                    result = self.compose("exec", "-T", node, "sh", "-c",
                                          'head -c 1048576 /dev/zero | redis-cli -x APPEND "$1"', "seed", key)
                    assert int(result) == (i + 1) * MIB
            finally:
                assert self.redis(node, "CONFIG", "SET", "proto-max-bulk-len", MIB) == "OK"
            assert self.redis(node, "CONFIG", "GET", "proto-max-bulk-len").split()[-1] == str(MIB)
            assert self.redis(node, "STRLEN", key) == str(8 * MIB)
        elif scenario == "wrong-type":
            assert self.redis(node, "LPUSH", key, "invalid") == "1"
        elif scenario == "write-failure":
            assert self.redis(node, "ACL", "SETUSER", "default", "-set") == "OK"
            self.retrieve(sample, 200, None, 1)
            assert self.redis(node, "EXISTS", key) == "0"
            assert "rejected_calls=1" in self.counters(node)["cmdstat_set"]
            assert self.redis(node, "ACL", "SETUSER", "default", "+set") == "OK"
        elif scenario == "eviction":
            self.retrieve(sample, 200, None, 1)
            # Redis samples eviction candidates. Avoid a tie with the new keys
            # in its coarse idle-time clock and verify that the target left.
            time.sleep(2)
            self.record["eviction"] = []
            for start in range(1, 257, 64):
                self.compose("exec", "-T", node, "sh", "-c",
                             'for i in $(seq "$1" "$2"); do head -c 1048576 /dev/zero | redis-cli -x SET "fill:$i" >/dev/null || exit 1; done',
                             "fill", start, start + 63)
                evicted = int(self.counters(node)["evicted_keys"])
                present = self.redis(node, "EXISTS", key) == "1"
                self.record["eviction"].append({"fills": start + 63, "evictions": evicted, "present": present})
                if not present:
                    assert evicted > 0
                    break
            else:
                self.record["status"] = "invalid"
                raise RuntimeError("target survived approximate LRU pressure")
        elif scenario == "pressure":
            self.compose("exec", "-T", node, "sh", "-c", "head -c 1048576 /dev/zero | redis-cli -x SET pressure")
            self.probe("pressure", node, "pressure")
            assert int(self.counters(node)["client_output_buffer_limit_disconnections"]) == 1
            self.probe("aggregate", node)
            stats = self.counters(node)
            assert int(stats["evicted_clients"]) > 0 and stats["client_query_buffer_limit_disconnections"] == "0"
        self.retrieve(sample, 200, None, 1)
        assert self.redis(node, "STRLEN", key) == str(sample["size"])
        self.retrieve(sample, 200, None, 0)

    def trace(self, host):
        return self.compose("exec", "-T", host, "cat", "/events/trace")

    def observer(self, nodes=NODES):
        result = {}
        for node in nodes:
            stats = self.counters(node)
            evals = stats.get("cmdstat_eval", "calls=0").split(",")[0].split("=")[1]
            result[node] = int(evals)
            assert int(stats["connected_clients"]) <= 17 and int(stats["used_memory"]) <= 64 * MIB
        return result

    def check_membership(self, config, sample):
        expected = fingerprint(config)
        owner = placement(config)
        phase = {"config": config, "fingerprint": expected, "owner": owner(sample["sha256"]),
                 "gateways": {}, "first_check": len(self.record["checks"])}
        self.record.setdefault("membership", []).append(phase)
        for host in GATEWAYS:
            logs = self.compose("logs", "--no-color", "--no-log-prefix", host)
            startup = [json.loads(line) for line in logs.splitlines() if "configuration_fingerprint=" in line]
            assert len(startup) == 1, startup
            phase["gateways"][host] = startup[0]
            assert startup[0]["msg"] == "configuration_fingerprint=" + expected, startup
            assert startup[0]["membership_version"] == config["membership_version"], startup
        return phase

    def verify_membership(self, phase):
        totals, expected = self.boundaries(phase, placement(phase["config"]))
        checks = self.record["checks"][phase["first_check"]:]
        attempts = sum(c["expected"]["attempts"] for c in checks)
        assert totals["read+"] == totals["shared+"] == len(checks), totals
        assert totals["origin+"] == totals["write+"] == attempts, totals
        assert totals["hit"] == len(checks) - attempts, totals
        previous = phase["redis_before"]
        current = self.observer(previous)
        actual = {node: current[node] - previous[node] for node in previous}
        if "before_loss" in phase:
            actual["redis-c"] += phase["before_loss"]["redis-c"]
            expected["redis-c"] -= 2
        if "redis-c" not in current:
            assert expected["redis-c"] == 0
            del expected["redis-c"]
        phase["redis_reads"] = {"expected": expected, "actual": actual}
        assert actual == expected, phase

    def maintenance(self):
        base = json.loads((ROOT / "config/gateway.json").read_text())
        members = [m for m in base["members"] if m["id"] != "cache-c"]
        assert len(base["members"]) == 3 and len(members) == 2
        version = base["membership_version"]
        reduced = dict(base, members=members, membership_version=version + 1)
        restored = dict(base, membership_version=version + 2)
        before, after = placement(base), placement(reduced)
        mapping = [(before(a["sha256"]), after(a["sha256"])) for a in self.artifacts]
        assert all(old == new or old == "cache-c" for old, new in mapping)
        sample = next(a for a in self.artifacts if before(a["sha256"]) == "cache-c")
        key = sample["sha256"]
        self.record.update(sample=sample, owner="redis-c", corpus_moves=sum(a != b for a, b in mapping))
        phase = self.check_membership(base, sample)
        phase["redis_before"] = self.observer()
        self.retrieve(sample, 200, None, 1)
        # Redis loses its command counters on restart. Preserve the first interval.
        phase["before_loss"] = self.observer()
        self.compose("stop", "redis-c")
        for host in GATEWAYS:
            self.retrieve(sample, 200, None, 1, host)
        assert all(self.redis(node, "EXISTS", key) == "0" for node in NODES[:2])
        self.compose("start", "redis-c")
        self.retrieve(sample, 200, None, 1)
        self.retrieve(sample, 200, None, 0)
        self.verify_membership(phase)

        for config in (reduced, restored):
            self.reserve()
            start = time.monotonic()
            self.compose("stop", *GATEWAYS)
            for host in GATEWAYS:
                name = self.name + "-" + host + "-1"
                assert self.docker("inspect", "--format", "{{.State.Status}}", name).strip() == "exited"
                assert "drain=clean" in self.compose("logs", "--no-color", host)
            self.retrieve(sample, "offline", None, 0)
            self.compose("stop" if config is reduced else "start", "redis-c")
            path = self.output / ("gateway-%d.json" % config["membership_version"])
            path.write_text(json.dumps(config))
            override = json.loads(self.override.read_text())
            for host in GATEWAYS:
                override["services"][host]["volumes"] = [f"{path}:/gateway.json:ro"]
            self.override.write_text(json.dumps(override))
            self.compose("up", "-d", "--no-deps", "--force-recreate", "--pull", "never", *GATEWAYS)
            self.probe("ready")
            phase = self.check_membership(config, sample)
            phase["redis_before"] = self.observer(NODES[:2] if config is reduced else NODES)
            node = phase["owner"].replace("cache-", "redis-")
            assert self.redis(node, "EXISTS", key) == "0"
            self.retrieve(sample, 200, None, 1)
            phase["downtime_seconds"] = time.monotonic() - start
            assert self.redis(node, "STRLEN", key) == str(sample["size"])
            for host in GATEWAYS:
                self.retrieve(sample, 200, None, 0, host)
            self.verify_membership(phase)

    def scenario(self, scenario, sample, node):
        if scenario == "api":
            self.record["api"] = self.probe("api")
            self.record["native"] = self.probe("native")
            return
        if scenario == "maintenance":
            self.maintenance()
            return
        if scenario == "faults":
            self.record["faults"] = self.probe("faults")
            return
        if scenario == "protocol":
            self.record["protocol"] = self.probe("protocol")
            limits = self.compose("logs", "--no-color", "--tail", "500", "proxy")
            assert '"limit":"REJECTED"' in limits, "proxy request gate masked by upstream sockets"
            return
        if scenario == "gateway-loss":
            self.retrieve(sample, 200, None, 1)
            self.retrieve(sample, 200, None, 0)
            self.record["before_stop"] = self.trace("gateway-a")
            self.compose("stop", "gateway-a")
            assert "drain=clean" in self.compose("logs", "--no-color", "gateway-a")
            self.retrieve(sample, "survivor", None, 0)
            self.retrieve(sample, 200, None, 0)
            self.compose("start", "gateway-a")
            self.probe("ready")
            self.retrieve(sample, 200, None, 0, "gateway-a")
            self.retrieve(sample, 200, None, 0)
            return
        if scenario not in ("cache-loss", "origin-loss", "combined"):
            self.cache_fault(scenario, sample, node)
            return
        if scenario == "origin-loss":
            warm = self.artifacts[0]
            self.retrieve(warm, 200, None, 1)
        if scenario != "origin-loss":
            self.compose("stop", node)
        if scenario == "cache-loss":
            self.retrieve(sample, 200, None, 1)
        else:
            self.compose("stop", "--timeout", "1", "origin")
            if scenario == "origin-loss":
                self.retrieve(warm, 200, None, None)
            for _ in range(2):
                self.retrieve(sample, 502, "origin_failure", None)
            self.compose("start", "origin")
            self.probe("ready")
        if scenario != "origin-loss":
            self.compose("start", node)
        self.retrieve(sample, 200, None, 1)
        self.retrieve(sample, 200, None, 0)

    def run(self, scenario, sample, node):
        started = time.monotonic()
        self.record.update(scenario=scenario, sample=sample, owner=node)
        fixture = {"image": CLIENT_IMAGE, "entrypoint": ["python", "/tools/proxy_fixtures.py"],
                   "command": ["origin"], "volumes": [f"{ROOT}/tools:/tools:ro"]}
        gateway = {"tmpfs": ["/events:rw,noexec,nosuid,nodev,size=1m,mode=1777"]}
        if scenario == "protocol":
            gateway = {**fixture, "command": ["peer"]}
        services_override = {} if scenario == "api" else {"origin": fixture, **dict.fromkeys(GATEWAYS, gateway)}
        self.override.write_text(json.dumps({"services": services_override}))
        owned = False
        try:
            self.reserve()
            assert not any(self.inventory().values())
            owned = True
            self.compose("create", "--pull", "never")
            self.record["owned"] = self.inventory()
            assert not self.record["owned"]["volume"]
            assert len(self.record["owned"]["network"]) == 2
            assert self.docker("network", "inspect", self.name + "_private", "--format", "{{.Internal}}").strip() == "true"
            services = (*GATEWAYS, *NODES, "origin", "proxy")
            assert len(self.record["owned"]["container"]) == len(services)
            for service in services:
                self.inspect(self.name + "-" + service + "-1", service)
            self.compose("start")
            if scenario != "api":
                self.probe("ready-peers" if scenario == "protocol" else "ready")
            self.record["status"] = "product-failed"
            self.scenario(scenario, sample, node)
            if scenario not in ("api", "protocol", "maintenance"):
                self.verify(scenario)
            if scenario == "faults":
                from proxy_checks import replace_gateway
                self.record["dns"] = replace_gateway(self.name, self.docker, self.compose, self.probe)
            for service in services:
                self.inspect(self.name + "-" + service + "-1", service)
                peak = int(self.compose("exec", "-T", service, "cat", "/sys/fs/cgroup/memory.peak"))
                limit = int(self.compose("exec", "-T", service, "cat", "/sys/fs/cgroup/memory.max"))
                assert peak < limit
                self.record.setdefault("memory_peaks", {})[service] = peak
            logs = self.compose("logs", "--no-color", "--no-log-prefix", "--tail", "50")
            self.record["log_tail_bytes"] = len(logs.encode())
            self.log_usage()
            self.reserve()
            self.record["status"] = "passed"
        except Exception as error:
            self.record["error"] = str(error)[:1024]
            raise
        finally:
            try:
                self.cleaning = True
                if owned:
                    self.compose("down", "--timeout", "1")
                self.record["remaining"] = self.inventory()
                assert not any(self.record["remaining"].values())
            except Exception:
                self.record["status"] = "cleanup-failed"
                raise
            finally:
                self.record["seconds"] = time.monotonic() - started
                self.save()

    def boundaries(self, record, owner):
        totals = Counter()
        reads = Counter()
        record["boundaries"] = {}
        for host in GATEWAYS:
            data = self.trace(host)
            counts, peaks, owners = verify_trace(data, owner)
            reads.update(owners)
            if host == "gateway-a" and "before_stop" in record:
                before, prior, owners = verify_trace(record["before_stop"], owner)
                reads.update(owners)
                counts.update(before)
                peaks |= prior
            record["boundaries"][host] = {"counts": counts, "peaks": peaks}
            totals.update(counts)
        return totals, {node: reads[node.replace("redis-", "cache-")] for node in NODES}

    def verify(self, scenario):
        totals, expected = self.boundaries(self.record, self.owner)
        if scenario == "faults":
            faults = self.record["faults"]
            overlap = faults["cross_gateway_cold_misses"]
            serial = sum(len(v["responses"]) for v in faults.values() if isinstance(v, dict) and "origin" in v)
            attempts = serial + len(overlap["before_publication"]["attempts"])
            assert totals["origin+"] == attempts and totals["dial"] == attempts, totals
            assert totals["request+"] == serial + len(overlap["responses"]) + 2, totals
            assert totals["shared+"] == attempts + 2 and totals["hit"] == totals["rejected"] == 1, totals
            assert all(host["peaks"]["origin"] == 4 for host in self.record["boundaries"].values())
        else:
            checks = self.record["checks"]
            requests = sum(c["actual"]["status"] != 503 for c in checks)
            attempts = sum(c["expected"]["attempts"] or int(c["actual"]["status"] == 502) for c in checks)
            assert totals["request+"] == totals["shared+"] == requests, totals
            assert totals["origin+"] == attempts, totals
        observed = self.observer()
        if scenario in ("cache-loss", "combined"):
            expected[self.record["owner"]] -= 1 if scenario == "cache-loss" else 2
        self.record["redis_reads"] = {"expected": expected, "actual": observed}
        assert expected == observed, (expected, observed)


def summarize(cases):
    summary = {}
    for name, records in cases.items():
        durations = [r["seconds"] for r in records]
        summary[name] = {"runs": len(records), "seconds": {"min": min(durations), "max": max(durations),
                                                           "median": statistics.median(durations)}}
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=(*SCENARIOS, "maintenance"))
    parser.add_argument("--repeat", type=int, choices=(1, 3), default=3)
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions required")
    root = ARTIFACTS / "ticket10"
    root.mkdir(exist_ok=True)
    with (root / "campaign.lock").open("a") as lock, tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output = root / uuid.uuid4().hex
        output.mkdir()
        print(output, flush=True)
        campaign = Campaign(output, Path(tmp))
        cases = {}
        scenarios = [args.scenario] if args.scenario else SCENARIOS
        try:
            before = snapshot()
            config = json.loads((ROOT / "config/gateway.json").read_text())
            manifest = json.loads((CORPUS / "manifest.json").read_text())
            owner = placement(config)
            sample = next(item for item in manifest["artifacts"] if item["size"] == 1024)
            node = owner(sample["sha256"]).replace("cache-", "redis-")
            campaign.record.update(seed=manifest["seed"], config=config, corpus=before)
            campaign.storage(len(scenarios) * args.repeat)
            campaign.record["commit"] = campaign.command("git", "rev-parse", "HEAD").strip()
            campaign.record["inputs"] = source_digests()
            campaign.record["plan"] = {"scenarios": scenarios, "repeats": args.repeat, "load_clients": 128,
                                       "diagnostic_sockets": 8, "client_guard_seconds": 10, "auto_retries": 0}
            build(ROOT, Path(tmp), campaign.docker, "-tags=campaign")
            campaign.storage(len(scenarios) * args.repeat, built=True)
            campaign.record["binaries"] = {p.name: digest(p) for p in Path(tmp).iterdir()}
            campaign.record["status"] = "built"
            for repeat in range(args.repeat):
                for scenario in scenarios:
                    target = output / f"{repeat + 1}-{scenario}"
                    target.mkdir()
                    case = Campaign(target, Path(tmp))
                    case.docker_root = campaign.docker_root
                    case.evidence_budget = campaign.evidence_budget
                    case.artifacts = manifest["artifacts"]
                    case.owner = owner
                    case.run(scenario, sample, node)
                    cases.setdefault(scenario, []).append(case.record)
                    print("PASS", target.name, flush=True)
            campaign.record["status"] = "passed"
        except Exception as error:
            campaign.record["error"] = str(error)[:1024]
            campaign.record["status"] = "incomplete" if campaign.record["status"] == "built" else "setup-failed"
            raise
        finally:
            campaign.record["summary"] = summarize(cases)
            try:
                if "corpus" in campaign.record:
                    campaign.record["corpus_unchanged"] = snapshot() == before
                    campaign.record["inputs_unchanged"] = all(digest(ROOT / path) == value
                                                               for path, value in campaign.record.get("inputs", {}).items())
                    assert campaign.record["corpus_unchanged"] and campaign.record["inputs_unchanged"], "inputs changed"
            except Exception as error:
                campaign.record.update(status="invalid", verification_error=repr(error)[:1024])
                raise
            finally:
                campaign.save()


if __name__ == "__main__":
    main()
