# ArtifactRelay: consolidated scope for final approval

Status: D1–D36, final approval D37 and explicit disk amendment D38 approved. Local
implementation is authorized, starting with day-one feasibility checks; failed
mandatory assumptions require an explicit user decision before dependent work.
Project disk is 10 GiB, images 4 GiB and host reserve 2 GiB under D38. Runtime
Grafana is now capped at 256 MiB under D40, with CPU/other runtime caps unchanged.
The 256 MiB retest passed basic startup; dashboard/load acceptance remains open.
Both prior startup failures remain retained.
This document consolidates decisions, not execution evidence. See
[day-one feasibility](day-one-feasibility.md) for the current verification state.

Detailed authority: [decision record](design.md), [consistency review and acceptance
index](consistency-review.md), [approved delivery plan](delivery-plan.md),
[domain glossary](../GLOSSARY.md) and ADRs for
[verified whole files](adr/0001-content-identity-and-verified-whole-files.md),
[fixed membership/fallback](adr/0002-fixed-membership-and-origin-fallback.md) and
[bounded shared work](adr/0003-independent-bounded-shared-work.md).
Later explicitly approved decisions supersede historical proposal wording.

## Product and deployment boundary

One developer builds a local distributed cache for small immutable whole files,
identified by their SHA-256 digest. Clients receive demo identifiers out of band.
The single predefined trusted HTTP origin is populated outside ArtifactRelay;
there are no uploads, naming/discovery service or caller-selected origin URLs.

One-host Docker Compose: two Go gateways, three independent Redis cache nodes,
one fixture origin, NGINX, Prometheus and one provisioned Grafana dashboard.
One disposable harness runs during campaigns. The learning workspace is separate
and is not an implementation/deployment target.

```mermaid
flowchart LR
    C[Client] --> P[NGINX]
    P --> G1[Gateway A]
    P --> G2[Gateway B]
    G1 -->|Selected owner| R[Three independent Redis nodes]
    G2 -->|Selected owner| R
    G1 -->|Miss or cache failure| O[Trusted origin]
    G2 -->|Miss or cache failure| O
```

This demonstrates process/shard failures, not host-level high availability.
The host, origin and NGINX remain single points of failure.

## Retrieval contract and guarantees

- Public endpoint: GET /artifacts/{64 lowercase hexadecimal digest characters}.
  Maximum artifact size: 1 MiB, enforced on actual bytes, with at most one extra
  byte read to detect overflow. Buffer and verify the complete artifact before
  delivering any artifact body bytes, on origin fetches and cache hits.
- Valid empty artifacts are verified/cached normally and return 200 with length
  zero. Missing cache keys do not synthesize artifact availability.
- Successful responses use 200, application/octet-stream and exact Content-Length.
  Application errors are small stable-code JSON without internal/upstream details:
  400 invalid input/unsupported features, 404 unknown route/origin absence,
  405 unsupported method, 413 declared body, parser-dependent oversized-head
  rejection, 503 unavailable capacity/draining/proxy unavailability, 502 origin
  transport/protocol/invalid-content failure, 504 terminal retrieval timeout and
  500 unexpected internal failure.
  Exact codes/precedence are in D13/D21/D23/D33; committed failures terminate
  the transfer. HEAD errors have no body; transport/parser responses can differ.
- No request bodies. Reject declared positive Content-Length or Transfer-Encoding
  and close without draining, subject to earlier standard-parser rejection.
- GET-only whole-file subset: no HEAD retrieval, ranges, conditional requests,
  query targets, encoded/path aliases or automatic redirects. No compression,
  validators or CORS. Set downstream Cache-Control: no-store; the Redis
  application cache remains enabled.
- Request-head limits use native bounded parser settings, starting with 8 KiB
  targets and documented per-hop allowances (D34). There is no exact 8,193-byte
  rejection promise. Origin response heads retain D23's 8 KiB total budget;
  actual compatibility is an early feasibility gate.
- Origin: HTTP/1.1, fixed canonical digest path, identity bytes, no redirect,
  environment proxy discovery or credentials. Accept 200 candidate content and
  valid 404 absence; reject other statuses/unsupported encoding/informational/
  trailer responses. Allow bounded lengthless/chunked bodies. Do not consume
  error bodies; close invalid/incomplete connections. Origin connections are
  never reused, preserving one-attempt accounting.

## Placement, concurrency and failure semantics

- Deterministic consistent-hash ring, 128 equal-weight virtual nodes/cache node,
  one owner/artifact, 1–16 configured nodes. Standard SHA-256 positions and the
  exact encoding/order/validation/fingerprint rules remain in D16.
- One versioned strict-JSON startup configuration is shared by gateways. Stable
  logical IDs determine placement. Failed nodes remain members; planned changes
  stop gateways and restart with the same new configuration. New owners refill
  on demand. Fingerprints diagnose configuration differences, not consensus.
- Each shared retrieval performs at most one selected-owner read and one origin
  attempt. Cache miss/failure/corruption falls back within budgets; only verified
  bytes may be written back to the same owner. Writes are best effort and cannot
  invalidate already-verified success. No alternate-owner writes or ring changes.
- Overlapping same-digest callers share work within each gateway. Duplicate
  fetches across gateways are accepted. Clients cancel independently; shared work
  may continue after all leave, bounded by its own slot/deadline/shutdown.
  Remove completed coalescing entries; retain results only for active responders.
- Cache reads use one fixed atomic read-only Redis script: check length before
  GET, distinguish nil from empty, return no oversized payload. Use direct EVAL
  without script-loading/retry machinery. The gateway verifies every result.
- No automatic retries, dependency circuit breakers, cooldowns, rate limiting or
  negative caching. Protection is bounded concurrent work/deadlines, not requests
  per second, connection churn or DDoS protection. Dependency failure may prevent
  retrieval; corruption is never served to obtain availability.
- Cancellation ends local I/O/work; it cannot revoke an already-issued Redis
  command remotely. Origin/cache failure does not by itself make a gateway unready.

## Resource and lifecycle contracts

| Per gateway | Approved bound |
| --- | --- |
| Admitted artifact requests, through delivery | 32 |
| Active shared retrievals, including abandoned work | 32 |
| Active origin fetches / total origin sockets | 4 / 4, with no idle reuse |
| Accepted inbound sockets, including idle/header reads | 64 |
| Redis sockets per configured node, active plus idle | 8 |
| Cache / origin / shared / gateway-request budgets | 100 ms / 2 s / 3 s / 5 s |
| Request-header / keep-alive idle timeout | 1 s / 5 s |

Budgets include the agreed acquisition/I/O/verification phases. New work without
capacity fails immediately; existing shared work can still be joined if a client
slot is free. Raw excess sockets can be closed without an HTTP response.

Redis per node: 64 MiB maxmemory, approximate allkeys-lru, no TTL/persistence/
replicas; 256 MiB container cap. maxclients 64, aggregate client threshold 32 MiB,
normal output hard limit 4 MiB, query buffer 4 MiB and inbound bulk argument 1 MiB.
These thresholds are not strict RSS ceilings or guarantees of artifact capacity.

NGINX: one worker/256 connection slots including upstream sockets; 64 active
artifact requests globally; round robin; 32 active upstream sockets/gateway plus
four group idle sockets. Header/idle timeouts 1/5 s; connect 200 ms; upstream-send/
read inactivity 1/6 s; client-send inactivity 5 s. No retry, proxy cache or disk
buffering. Passive transport failure excludes a gateway for 2 s; gateway
application dependency errors do not. No hard public end-to-end five-second SLA.

Shutdown: become not-ready/stop admissions and listener, drain up to 5 s under
existing deadlines, cancel/close remaining work, clean up for up to 1 s; container
stop grace 7 s. Internal GET /livez and /readyz share the connection budget and
bypass artifact permits. Manual restart, validated configuration, no in-flight
replay. Runtime DNS refresh handles changed gateway IPs; no exact recovery SLA.

| Component | Count | Memory cap each | CPU quota each |
| --- | --- | --- | --- |
| Gateway | 2 | 256 MiB | 1 |
| Redis | 3 | 256 MiB | 0.5 |
| Origin | 1 | 128 MiB | 0.25 |
| NGINX | 1 | 32 MiB | 0.25 |
| Prometheus | 1 | 256 MiB | 0.5 |
| Grafana | 1 | 256 MiB | 0.25 |
| Campaign harness | At most 1 | 512 MiB | 2 |

Service-only caps: 1,952 MiB / 4.75 CPU, below the 2 GiB service ceiling (D40).
Campaign caps: 2,464 MiB / 6.75 CPU before host/runtime/controller/build overhead.
Quotas do not reserve physical cores. Harness: 128 load clients plus eight
diagnostic sockets, streamed bounded verification, fresh measured connections,
no retries/Docker socket/public port. Builds/race/fuzz are outside measurements.
Report generator saturation rather than attribute it to gateway limits.

Disk: 10 GiB project allowance plus 2 GiB host free-space reserve (D38). Categories:
fixtures 320 MiB; Prometheus 1,024 MiB; campaign logs approximately 100 MiB;
protected evidence 256 MiB; other state 64 MiB; scratch 512 MiB; images 4,096 MiB;
build/dependency caches 2,048 MiB. Campaign allocation totals 8,420 MiB, leaving
1,820 MiB. These are checked allowances, not filesystem quotas. Preserve latest
accepted evidence/unresolved failures; no automatic evidence/global cache pruning.

## Security and observability boundary

Trusted operator/host/runtime/internal services, synthetic/public fixtures only.
Publish NGINX and the approved Grafana UI on loopback; do not publish internal
gateway, Redis, origin, health, metrics or fault-control ports. No TLS/authentication/
authorization/tenants; digests do not authenticate publishers or authorize access.
Read-only configuration/origin mounts; no privileged application containers,
host networking or Docker socket. Host-side fault control targets owned test
resources only. No hostile-local-user or arbitrary malicious-service guarantee.

Prometheus scrapes every 5 s with 1 s timeout/2,000-sample target limit. Bounded
labels and one dashboard cover requests/latency/errors, cache outcomes, origin
traffic, active work/rejections/coalescing, integrity and process resources.
Use direct harness assertions for transient maxima and Redis/container snapshots
without extra exporters. Monitoring failure must not block retrieval.

Retain metrics for 6 h or 128 MiB of blocks, allowing WAL/head working space.
Rotate logs at two 5 MiB files/container; nonblocking 1 MiB logging buffers may
drop diagnostic logs. No payloads/secrets/unbounded raw text. Export evidence
before expiry; logs are not an audit trail or sole correctness oracle.

## Acceptance and delivery

Correctness/failure/resource gates must pass; no fixed speedup target. Generate
the deterministic D26 corpus/manifest, keep baseline bytes immutable, and run
isolated origin/cache/process faults with expected/observed results separated.
Use the full D29 workloads: three stateful/benchmark repetitions, explicit overlap,
paired cold/warm retrievals, fixed scaling runs, stress and seeded routing checks.
Timing observation allowance is min(250 ms, max(50 ms, 10% of deadline)); it does
not extend runtime settings. Preserve failed/invalid runs; report all outcomes.

Day 3: working vertical slice. Day 7: complete core. Day 10: feature freeze.
Days 11–14: repeated acceptance, measurements, fixes/reruns and final documentation.
Plan: 14 focused working days at six productive hours/day, starting after final
authorization. Missed milestones trigger explicit scope/time decisions, not silent
cuts. Deliver source, tests, Compose, API/architecture/ADRs, one dashboard,
reproducible experiments, retained evidence, README/demo and known limitations.

Excluded: registry/naming/upload/chunking, replication, distributed leases,
automatic membership, live resizing, custom protocol parsers/cryptographic primitives, custom
consensus, Kubernetes/multi-host/cloud dependencies, tracing/log-search/alerts,
AI operations assistants and other unapproved services/features.

## Verification assumptions and stop conditions

These are not facts already established:

1. Selected supported Go/modules/images can be pinned and run on this host.
2. Native request-head bounds/allowances and strict origin response-head/body/
   framing/encoding rules can be demonstrated with standard components.
3. Redigo/pools/HTTP transport enforce actual cancellation/socket bounds and no
   hidden queue, retry or unbounded cached-value allocation; direct EVAL works
   within the cache budget. Informational/trailer and non-draining behavior need tests.
4. NGINX preserves original request rules, application errors and no-replay
   behavior, with effective DNS refresh/passive exclusion on pinned versions.
5. Available host CPU/RAM/disk/file descriptors and effective Compose settings
   support the service/harness envelope; memory/storage/measurement headroom and
   timing tolerance remain unmeasured. Compiler/controller/OS costs are additional.
6. Monitoring stays within sample/resource budgets and cannot become a retrieval
   dependency; the harness can generate the required workload without hiding a
   client bottleneck. Evidence fits and is exported before telemetry expiry.

Start authorized work with these feasibility gates. If a mandatory contract or
budget cannot be met, report the mismatch and return to a concrete scope/budget/
schedule decision before dependent work. Do not build an unplanned custom parser,
silently loosen limits, discard failed evidence or report completion on day 14
with missing mandatory gates. No host capacity/performance promise is made here.

## Final approval requested

Approve this consolidated scope and its verification assumptions, and authorize
local implementation starting with day-one feasibility checks. This authorizes
only the agreed local work; it does not authorize publication, remote/cloud
deployment, unrelated destructive cleanup or scope extensions.

Q37 was explicitly approved on 2026-12-22. The user authorized local implementation
starting with feasibility checks and required a stop/decision gate on mandatory
assumption failures. Unapproved extensions/publication remain outside that authority.
