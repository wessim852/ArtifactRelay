# Explaining ArtifactRelay in an interview

A client knows a file's SHA-256 and asks NGINX for the entire file. NGINX
selects a gateway by round robin. That gateway chooses a cache owner by
digest. Both gateways use the same three independent Redis nodes and the
same trusted HTTP origin. The origin serves immutable files populated
outside the service. The [walkthrough](walkthrough.md) shows the request
sequence and the [evidence index](evidence.md) gives the measured outcomes.

## Why buffer a whole file?

A client needs the exact bytes named by the digest. The gateway reads up
to 1 MiB plus one detection byte from the origin, verifies size and SHA-256
and only then commits success. It also hashes cache hits. A corrupt cache
value can trigger a fresh origin fetch. A corrupt origin candidate produces
502 without delivering artifact bytes. The memory cost is bounded by
file size and concurrent work. This choice excludes streaming unverified
prefixes and large files. [ADR 0001](adr/0001-content-identity-and-verified-whole-files.md)

## Why one owner?

Membership is the configured set of cache nodes, including unavailable
ones. Each ID gets 128 virtual positions on a SHA-256 ring. The decoded
artifact digest selects the first position at or clockwise from it, wrapping
at the end. The node at that position is the owner. Order and endpoint
changes preserve placement. The startup fingerprint also includes endpoints
and membership version, so it helps diagnose configuration mismatches.
Operators stop both gateways before changing membership, install the same
configuration and restart. New owners refill on demand. The maintenance
exercise moved an artifact from C to A and back to C across versions 1–3.
[Routing](routing.md) · [ADR 0002](adr/0002-fixed-membership-and-origin-fallback.md)

The gateway issues one atomic Redis read. A direct Lua `EVAL` checks length
before returning bytes and distinguishes missing from empty. A failed read,
miss or exhausted pool can lead to one origin attempt. A verified result
gets at most one best-effort write to the same owner. A failed write still
allows delivery. The Redis nodes use 64 MiB maxmemory with allkeys-LRU,
no persistence and no TTL. Eviction can make an earlier hit cold again.
[Cache behavior](private-cache.md)

## Why can two gateways fetch the same digest?

A shared retrieval is one active load for a digest inside one gateway.
A mutex protects the registry. A goroutine performs the load and signals
completion through a channel. Each caller waits with its own context.
Canceling the initiating caller leaves other callers able to get the result.
Even if everyone leaves, the shared deadline and capacity limit bound
remaining work. Completion removes the entry. A later request starts a
new lookup, including after failure.

The single-gateway barrier held 32 admitted callers behind one fetch.
The cross-gateway test held 16 callers per gateway until both misses were
observed. It recorded two origin attempts. This is the cost of avoiding
distributed coordination. Local cancellation can close a Redis socket
while a command already issued to the server still executes.
[Sharing and cancellation](shared-retrievals.md) · [ADR 0003](adr/0003-independent-bounded-shared-work.md)

## What limits a request?

| Boundary | Limit |
| --- | --- |
| Gateway | 64 inbound sockets including idle and header reads, 32 admitted requests through delivery, 32 shared retrievals |
| Dependency capacity per gateway | Four origin operations and sockets, eight Redis sockets per node including dials and idle connections |
| Time | Five seconds per gateway request, independent three-second shared work, two seconds for origin, 100 ms each for cache read and refill |
| NGINX | 64 processed requests, 32 active upstream connections per gateway, 256 worker connection slots, 1,024 file descriptors |
| Probe | Ten-second total client guard, 128 load sockets and eight diagnostic sockets |

Dependency timeouts include acquisition and are capped by the remaining
shared budget. Origin verification and cache read verification count toward
their respective deadlines. Delivery uses the remaining caller budget.
NGINX uses a 200 ms upstream connect timeout and inactivity timers of one
second for upstream send, six for upstream read and five for client send.
Progress resets inactivity timers. The public transfer can outlast five
seconds. The [overload checks](overload.md) distinguish observation tolerance
from configured timeouts.

Capacity checks reject excess work without a queue. A fast failure can
release a slot immediately, so the limits give no requests-per-second or
churn guarantee. No automatic retry follows an origin failure. A recognized
gateway transport failure can exclude that peer for two seconds. The proxy
does not replay the failed request and application 502/503/504 responses
do not trigger exclusion. A later request can succeed independently.

## Deployment and failure boundaries

| Service | Count | MiB each | CPU each |
| --- | ---: | ---: | ---: |
| Gateway | 2 | 256 | 1 |
| Redis | 3 | 256 | 0.5 |
| Origin | 1 | 128 | 0.25 |
| NGINX | 1 | 64 | 0.25 |
| Prometheus | 1 | 256 | 0.5 |
| Grafana | 1 | 256 | 0.25 |
| Temporary harness | 1 | 512 | 2 |

The core uses 1,472 MiB and 4 CPUs. Monitoring brings the total to
1,984 MiB and 4.75 CPUs. With the harness the caps total 2,496 MiB and
6.75 CPUs before host, Docker and controller overhead. CPU quotas are
ceilings. The one-gateway experiment removes one gateway and its capacity.
[Compose profiles](../compose.yaml) · [Gateway settings](../config/gateway.json)

The host and proxy each sit on every client path. The origin is the sole
source for misses. A warm hit can survive an origin outage. A cache outage
can increase origin load. Restarts are manual. A gateway stops admissions,
drains for up to five seconds and allows one second for cleanup within the
seven-second stop grace. Dependency outages alone leave it ready. Monitoring
is optional and the dashboard samples trends. The local experiment assumes
trusted users and synthetic data. There is no TLS, authentication or
host-level failover.
