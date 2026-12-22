"""Disposable stock-NGINX peers; probe platform behavior, not the gateway API."""
import http.client
import ipaddress
import json
import pathlib
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/day1/nginx-001"
IMAGE = "nginx@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"
LABEL = "com.artifactrelay.purpose=day1-01a29e03"


def docker(*args, check=True):
    result = subprocess.run(["rtk", "proxy", "docker", *args], text=True,
                            capture_output=True, timeout=20)
    if check and result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    network = "artifactrelay-day1-nginx-001-01a29e03"
    owned = []
    report = {"checks": {}, "limitations": "Synthetic peers; no real gateway, load, or full API acceptance."}
    network_created = False

    def request(address, target="/artifacts/" + "a" * 64, headers=None):
        connection = http.client.HTTPConnection(address, 8080, timeout=2)
        try:
            connection.request("GET", target, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.getheader("X-Probe-Backend"), response.read()
        finally:
            connection.close()

    def launch(name, address, config, alias=None):
        path = OUT / (name + ".conf")
        path.write_text(config)
        args = ["run", "-d", "--pull", "never", "--name", name,
                "--network", network, "--ip", address, "--memory", "32m",
                "--memory-swap", "32m", "--cpus", ".25", "--pids-limit", "64",
                "--read-only", "--user", "101:101", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--label", LABEL,
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=8m",
                "--mount", f"type=bind,src={path},dst=/etc/nginx/nginx.conf,readonly"]
        if alias:
            args += ["--network-alias", alias]
        cid = docker(*args, "--entrypoint", "nginx", IMAGE, "-g", "daemon off;")
        owned.append(cid)
        return cid

    common = """worker_processes 1;
pid /tmp/nginx.pid;
error_log /dev/stderr notice;
events { worker_connections 256; }
http {
 access_log /dev/stdout;
 client_body_temp_path /tmp/client;
 proxy_temp_path /tmp/proxy;
 fastcgi_temp_path /tmp/fastcgi;
 uwsgi_temp_path /tmp/uwsgi;
 scgi_temp_path /tmp/scgi;
"""
    peer = common + """
 server { listen 8080;
  location = /__probe/status { stub_status; }
  location / {
   add_header X-Probe-Backend $hostname always;
   if ($http_x_probe_failure = app) { return 502; }
   if ($http_x_probe_failure = drop) { return 444; }
   return 200 'ok';
  }
 }
}
"""
    proxy = common + """
 resolver 127.0.0.11 valid=1s;
 resolver_timeout 200ms;
 upstream peers {
  zone peers 64k;
  server peer-a:8080 resolve max_conns=32 max_fails=1 fail_timeout=2s;
  server peer-b:8080 resolve max_conns=32 max_fails=1 fail_timeout=2s;
  keepalive 4;
 }
 map $request_uri $bad_target {
  default 0;
  ~[?%] 1;
  ~// 1;
  ~(^|/)\\.\\.?(/|$) 1;
 }
 limit_conn_zone $server_name zone=admitted:32k;
 server { listen 8080;
  client_header_buffer_size 1k;
  large_client_header_buffers 1 8k;
  client_header_timeout 1s;
  keepalive_timeout 5s;
  send_timeout 5s;
  lingering_close off;
  if ($bad_target) { return 400; }
  if ($http_transfer_encoding != '') { return 413; }
  if ($http_content_length !~ ^(0|)$) { return 413; }
  location / {
   limit_conn admitted 64;
   limit_conn_status 503;
   proxy_http_version 1.1;
   proxy_set_header Connection '';
   proxy_connect_timeout 200ms;
   proxy_send_timeout 1s;
   proxy_read_timeout 6s;
   proxy_next_upstream off;
   proxy_intercept_errors off;
   proxy_buffering off;
   proxy_request_buffering off;
   proxy_max_temp_file_size 0;
   error_page 502 =503 @unavailable;
   proxy_pass http://peers;
  }
  location @unavailable { return 503; }
 }
}
"""
    try:
        docker("network", "create", "--internal", "--label", LABEL, network)
        network_created = True
        info = json.loads(docker("network", "inspect", network))[0]
        subnet = ipaddress.ip_network(info["IPAM"]["Config"][0]["Subnet"])
        a, b, p, replacement = [str(subnet.network_address + i) for i in (2, 3, 4, 5)]
        ca = launch(network + "-a", a, peer, "peer-a")
        launch(network + "-b", b, peer, "peer-b")
        cp = launch(network + "-proxy", p, proxy)
        for _ in range(30):
            try:
                if request(p)[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(.2)
        statuses = [request(p) for _ in range(8)]
        assert all(s[0] == 200 for s in statuses), statuses
        assert len({s[1] for s in statuses}) == 2, statuses
        report["checks"]["round_robin"] = True
        heads = {}
        for size in (512, 8192, 12288, 65536):
            # Native buffers limit fields/lines; this samples rather than invents an exact wire cutoff.
            heads[size] = request(p, headers={"X-Pad": "a" * size})[0]
        assert heads[512] == 200 and heads[65536] == 400, heads
        report["checks"]["native_header_field_bytes_to_status"] = heads
        for target in ("/artifacts//x", "/artifacts/%61", "/artifacts/x?q=1", "/artifacts/../x"):
            assert request(p, target)[0] == 400, target
        assert request(p, headers={"Content-Length": "1048576"})[0] == 413
        assert request(p, headers={"Transfer-Encoding": "chunked"})[0] == 413
        report["checks"]["raw_target_and_non_draining_body_guards"] = True
        failures = [request(p, headers={"X-Probe-Failure": "app"}) for _ in range(8)]
        assert all(s[0] == 502 for s in failures), failures
        assert len({s[1] for s in failures}) == 2, failures
        report["checks"]["application_502_preserved_without_peer_eviction"] = True

        def count(address):
            # Reading stub_status itself increments requests once.
            return int(request(address, "/__probe/status")[2].splitlines()[2].split()[2])

        before = count(a) + count(b)
        dropped = request(p, headers={"X-Probe-Failure": "drop"})
        after = count(a) + count(b)
        assert dropped[0] == 503, dropped
        assert after - before - 2 == 1, (before, after)
        report["checks"]["transport_failure_503_one_upstream_attempt"] = True
        removed_logs = subprocess.run(["rtk", "proxy", "docker", "logs", ca], capture_output=True, text=True)
        (OUT / "replaced-peer.log").write_text(removed_logs.stdout + removed_logs.stderr)
        docker("rm", "-f", ca)
        owned.remove(ca)
        new = launch(network + "-a2", replacement, peer, "peer-a")
        new_hostname = json.loads(docker("inspect", new))[0]["Config"]["Hostname"]
        started = time.monotonic()
        seen = []
        while time.monotonic() - started < 8:
            seen.append(request(p))
            if seen[-1][1] == new_hostname:
                break
            time.sleep(.2)
        assert seen[-1][1] == new_hostname, seen
        report["checks"]["new_ip_dns_recovery_seconds"] = round(time.monotonic() - started, 3)
        info = json.loads(docker("inspect", cp))[0]
        pid = info["State"]["Pid"]
        group = next(l.split("::")[1] for l in pathlib.Path(f"/proc/{pid}/cgroup").read_text().splitlines() if "::" in l)
        cg = pathlib.Path("/sys/fs/cgroup") / group.lstrip("/")
        report["proxy_cgroup"] = {n: (cg / n).read_text() for n in ("memory.max", "memory.peak", "memory.events", "cpu.max")}
        report["status"] = "passed preliminary probe"
    except Exception as error:
        report["status"] = "failed; inspect evidence before classifying"
        report["error"] = repr(error)
        raise
    finally:
        for cid in owned:
            info = json.loads(docker("inspect", cid))[0]
            assert info["Config"]["Labels"].get("com.artifactrelay.purpose") == LABEL.split("=", 1)[1]
            (OUT / (cid[:12] + ".inspect.json")).write_text(json.dumps(info, indent=2))
            logs = subprocess.run(["rtk", "proxy", "docker", "logs", cid], capture_output=True, text=True)
            (OUT / (cid[:12] + ".log")).write_text(logs.stdout + logs.stderr)
            docker("rm", "-f", cid)
        if network_created:
            docker("network", "rm", network)
        (OUT / "result.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
