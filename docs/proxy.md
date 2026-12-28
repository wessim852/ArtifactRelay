# Two gateways behind NGINX

The original strict protocol-normalization probe failed; its evidence remains at
`artifacts/ticket08/artifactrelay-ticket08-9aa31092e902/evidence.json`.

The synthetic peer sends `HTTP/1.1 broken\r\n\r\n`. Instead of the originally required
`503 proxy_unavailable`, the client receives that malformed line and raises
`http.client.BadStatusLine`. The original NGINX error log recorded `upstream sent no valid HTTP/1.0 header`.
Its native status parser has a legacy HTTP/0.9 fallback; this is not an error
that `error_page` can normalize. The upstream implementation is visible in
[NGINX's proxy status parser](https://github.com/nginx/nginx/blob/master/src/http/modules/ngx_http_proxy_module.c).

On 2026-12-26 the user explicitly approved keeping stock NGINX, documenting this
exception and limiting normalization to protocol errors NGINX recognizes. The
harness retains the malformed-status observation and separately requires 503
JSON for an invalid Content-Length response that NGINX rejects. The exception
does not relax gateway artifact verification: the private Go gateways emit
HTTP/1.1 and verify complete bytes before delivery. NGINX is not an independent
validator of an arbitrarily faulty upstream's response syntax or artifact body.

For a new checkout use the [walkthrough](walkthrough.md), including the
unique project name and user IDs. From the repository root, using the
existing immutable fixture corpus and Go module/build caches:

```sh
rtk proxy python3 tools/proxy_checks.py build
rtk docker compose up -d --pull never
rtk curl -i http://127.0.0.1:8080/artifacts/bad
rtk docker compose down
```

The expected response is `400` with `{"error":"invalid_digest"}`. Retrieve a
known digest from `artifacts/fixtures/corpus/manifest.json` for verified bytes.
`ARTIFACTRELAY_API_PORT` changes the loopback port; the default is 8080.
`ARTIFACTRELAY_UID`/`ARTIFACTRELAY_GID` default to 1000/1000; set them when the
fixture permissions require another user. The check runner supplies the current
user and an ephemeral loopback port automatically.

Only NGINX publishes a port. Gateways, three independent Redis nodes and the
origin share an internal network. NGINX additionally joins a frontend bridge so
Docker can publish its loopback port. Internal health, metrics and control paths
are never forwarded. The host, proxy and origin remain single points of failure. Restarts are manual.

## Monitoring

Enable the monitoring profile after building the binaries. It adds Prometheus
on the private network and Grafana on loopback. Open the
[retrieval dashboard](http://127.0.0.1:3000/d/retrieval) as an anonymous viewer
on this trusted local demo. Set `ARTIFACTRELAY_GRAFANA_PORT` to change the port.

```sh
rtk docker compose --profile monitoring up -d --pull never
rtk docker compose --profile monitoring stop grafana prometheus
rtk docker compose --profile monitoring down
```

The gateways and origin expose GET /metrics on their existing listeners.
One scrape can run at a time per target. Prometheus scrapes every five seconds
with a one-second timeout and a 2,000-sample ceiling. Use the dashboard for
rates and trends. Use the private harness for peaks between scrapes. A gateway
attempt can fail before the origin receives a request.

Prometheus retains blocks for six hours or 128 MiB, whichever limit applies
first. Check the entire /prometheus volume, including head and WAL, against
the one-GiB allowance. Compose retains named volumes across down. The Grafana
database lives under /var/lib/grafana. The dashboard and datasource come from
read-only provisioning files.

Gateway and origin logs use JSON with local request and shared-work IDs.
NGINX records status, duration, upstream timing and the connection limit
result. Native error messages can expose raw targets, so the proxy discards
them. Each container uses two five-MiB files and a nonblocking one-MiB buffer.
Records can drop during bursts. Export evidence before expiry or rotation.
Logs are diagnostic and cannot establish correctness on their own.

Run `rtk proxy python3 tools/monitoring_checks.py` for a fresh, isolated profile
with the private campaign build. It checks live dashboard queries, limits,
retention, retrieval during monitoring loss, log rotation and drops. It saves
evidence under artifacts/ticket11 before removing its own containers and volumes.

## Proxy contract

The pinned stock NGINX configuration uses one worker, 256 connection slots and
an effective 1024-file descriptor limit. Connection slots count frontend,
upstream and internal sockets. A shared connection zone rejects processed
artifact request 65 immediately. Each gateway has at most 32 active upstream
connections; the group retains at most four idle keep-alive connections. Neither
limit introduces a capacity queue. Incomplete heads use connection slots and
the header timer rather than artifact permits.

Equal-weight round robin selects gateways. A recognized transport/protocol failure excludes
the selected peer for two seconds; the failed request is never replayed. Gateway
502/503/504 statuses and JSON pass through without passive eviction. Before
commitment, generated capacity/no-peer/connect/protocol errors recognized by NGINX become
`503 proxy_unavailable`, and upstream timeout becomes `504 proxy_timeout`.
After commitment, a broken transfer ends with its original status and incomplete
body rather than a replacement JSON response. Retrieval responses use
`Cache-Control: no-store`.

Runtime resolution uses Docker DNS, one-second answer validity and a 200 ms
resolver timeout. Changed-IP recovery is demonstrated by actual requests, not
inferred from DNS configuration. DNS caching, passive exclusion and scheduling
prevent an exact recovery SLA.

Header timeout is one second and keep-alive idle timeout is five seconds.
Upstream connect is 200 ms; upstream send/read inactivity timers are one/six
seconds, and client-send inactivity is five seconds. An inactivity timer resets
when progress occurs. It does not bound total transfer duration. The gateway's
five-second request budget and the harness's ten-second total client guard are
separate mechanisms; NGINX does not promise a five-second public total deadline.

Proxy cache, disk request/response buffering, compression, redirects, range
handling, validators and X-Accel response controls are disabled. The proxy
retains the raw original target for validation before NGINX normalization can
hide escapes, queries, duplicate slashes or dot segments. Framing/body rejection
precedes target guards. An explicit bare `/artifacts` location prevents NGINX's
automatic slash redirect. Requests without a body, including zero-length bodies,
proceed to gateway validation; rejected bodies close without draining.

NGINX normally supplies Content-Length for locally rendered HEAD errors. A
HEAD-only identity `sub_filter` suppresses that generated length on JSON errors,
including target/body guards and proxy failures. HEAD emits no body to rewrite;
all other methods use an empty match and bypass the filter. GET artifact bytes,
JSON bodies and exact success lengths remain unchanged. This uses the pinned
stock image's existing module, without changing gateway code or the approved
malformed-status exception. Native parser responses retain their documented
separate framing behavior.

## Reproducible checks and evidence

```sh
rtk python tools/proxy_checks.py
```

The runner builds the existing Go binaries, creates a uniquely named Compose
project, checks the real origin/gateways/Redis deployment, then substitutes
private fixtures under the same service caps. The fixtures' control listeners
are accessible only on the internal network and are absent from the normal
deployment. They are synthetic test instruments, not product endpoints.
One capped disposable client container runs at a time without Docker access.
Cleanup affects only that Compose project; unrelated containers are preserved.

Evidence under `artifacts/ticket08/<run>/` retains commands, failed runs, HTTP
observations, independent attempt counters, configuration/image identities,
container limits/peaks and before/after fixture hashes. It is local ignored
evidence, not a published performance claim. The core demonstration retrieves
all 262 fixtures directly through both gateways and through NGINX, including
empty and exact-one-MiB artifacts. API checks cover targets, methods, conditional
headers, bodies, framing and native parser limits. Controlled origins exercise
absence, corruption, oversized/truncated responses, errors and deadlines.

For cross-gateway sharing, 16 callers target each gateway while origin responses
are held. The fixture must observe two active attempts from distinct gateway
addresses before either response can publish bytes. All callers then complete
and a warm proxied request adds no attempt. This proves two actual cold misses;
simultaneous client launch alone would not.

## Native HTTP allowances

The pinned Go server targets 8192 header bytes with native read-ahead: tested
mixed 8192/12288-byte heads reach application validation, while a 16384-byte head
returns native 431, both fresh and after a small pipelined request. NGINX has a
1 KiB initial buffer and one 8 KiB large buffer:
the tested mixed 8192-byte head reaches the gateway, while 12288/16384-byte heads
receive native 400. Tested 8000-byte field values pass both hops; a 9000-byte
value passes Go but receives native 400 at NGINX. An 8000-character digest
segment reaches application validation on both hops; a 9000-character segment
reaches Go but receives native 414 at NGINX. The mixed-head bounds also hold in
the tested pipelined case. These are measured finite
allowances, not a byte-exact 8193-byte rejection contract.

NGINX rejects malformed framing before rewrite rules. In particular,
Content-Length plus chunked Transfer-Encoding receives native 400 at NGINX,
while the pinned Go parser accepts that framing into the body guard and returns
413. Native errors may have HTML/plain text and different headers. Application
errors retain JSON and HEAD responses have no body or Content-Length.
NGINX forwards valid targets without a replacement URI, replaces Host with the
upstream group name, and removes Connection for upstream HTTP/1.1 keep-alive.
It adds no forwarding or request-ID headers. Per-hop header accounting therefore
differs; downstream native parsing remains independently bounded.
An incomplete request head closes without an HTTP response at its native
one-second timer. Native parser outcomes are distinct from application JSON.

## Recorded core demonstration

The complete ticket08 campaign on 2026-12-26 passed in
`artifacts/ticket08/artifactrelay-ticket08-ee11985a28fa/evidence.json`. This is
the delivery plan's day-7 core demonstration, not full-system acceptance or a
throughput result. It preserves all earlier failures, including the strict
protocol-normalization failure that led to the approved exception.

All 262 artifacts verified through each gateway and the proxy. Origin fault
checks preserved 404/502/504 JSON, the real gateway overload check preserved 503,
and synthetic peers preserved application 502/503/504 without passive eviction.
Transport drops and recognized invalid headers each produced one independently
observed upstream attempt, then passive exclusion and recovery. A six-second
upstream read timeout produced 504 JSON, and a committed truncated transfer
retained 200 with only its three original bytes.

While 64 synthetic upstream requests were held at 32 per peer, request 65
received 503 in 1.40 ms without another attempt. The native limit-zone event
confirms the global gate was reached rather than masked by the upstream caps.
A separate single-peer check held 32 requests and rejected the excess in
1.02 ms. After release, exactly four idle upstream sockets remained across the
group. Synthetic peers isolate proxy capacity from the gateways' lower origin
limits; they do not replace the real-gateway correctness checks.

The native header/idle observations were 1.000/4.999 seconds. The upstream read
timeout is measured separately; connect and send inactivity settings are
retained in effective `nginx -T` output, without claiming isolated timing
measurements for every setting. Replacing a real gateway with a new address was
observed through proxy requests in 0.134 seconds in this run, with the survivor
and proxy container identities/start times unchanged. This is an observation,
not a recovery SLA.

The NGINX worker had 1024 effective descriptors and a 9.38 MiB charged peak under
its 32 MiB/0.25 CPU profile. Real gateway peaks were 10.07/16.35 MiB; each Redis
peak was below 65 MiB under its 256 MiB cap. The controlled origin peaked at
22.17 MiB under 128 MiB; the largest client peak was 28.70 MiB under 512 MiB.
The runner verified each service's effective cgroup memory/CPU limits, private
bindings, read-only mounts, immutable corpus hashes and owned-resource cleanup.

A final repeat passed in
`artifacts/ticket08/artifactrelay-ticket08-b5bfedc9d7aa/evidence.json`, including
resource snapshots after the 64-client synthetic-peer phase. The proxy's charged
peak was 11.04 MiB, and every service/harness had zero OOM/kill events. Both
capacity rejections remained below two milliseconds. Earlier observations above
are retained as separate run measurements.

Go regression validation reused `cache_checks.main(routing=True)` with real
disposable Redis and the existing host-assisted GCC race setup. Evidence is in
`artifacts/ticket05/artifactrelay-ticket05-09c357dc0f34/`: three focused race
repetitions passed 165 tests/subtests, three stopped-owner repetitions passed,
vet passed, and the full race suite passed 474 tests/subtests across three
packages (477 pass events including package results), with zero failures or
skips. These are local executed checks; hosted CI and throughput campaigns were
not run for ticket08.

The HEAD review regression failed before the fix in
`artifacts/ticket08/artifactrelay-ticket08-9dda2d9a4446/evidence.json` and passed
with the expanded campaign in
`artifacts/ticket08/artifactrelay-ticket08-6e9ea1e703b0/evidence.json`.
Eight HEAD guard/route cases passed through each real gateway and the proxy;
synthetic drop, invalid-header, timeout and both capacity gates also returned
bodyless HEAD errors without Content-Length. GET integrity, error JSON,
no-replay/passive recovery, DNS replacement and socket limits passed again.
The proxy's post-load peak was 9.52 MiB, all OOM/kill counters remained zero,
and cleanup completed with unchanged fixture/source hashes. The harness now
waits for the corpus-verifying origin's listening socket before its first
artifact request, after a preserved startup-race failure; it does not retry
artifact requests.

The final Go regression repeat is retained at
`artifacts/ticket05/artifactrelay-ticket05-d345b23b751b/`: focused race checks,
three stopped-owner repetitions and vet passed, followed by 474 tests/subtests
across three packages in the full race suite, with zero skips or failures.
