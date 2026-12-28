# ArtifactRelay

**A verified, distributed cache for small immutable files.** Ask for a file
by its SHA-256 digest. ArtifactRelay returns the complete file, up to 1 MiB,
after checking its bytes against that digest.

[Interactive walkthrough](docs/interactive.html) · [Run locally](docs/walkthrough.md) · [HTTP API](docs/api.md) · [Architecture](docs/architecture.md) · [Measurements](docs/evidence.md)

## The problem

Imagine several build workers downloading the same dependency from one
artifact server. Each download consumes origin bandwidth. A cache can reduce
that load, but a corrupt entry can put the wrong bytes into every build.
If the origin stalls, repeated requests can also tie up the workers and
exhaust the gateway's connections.

ArtifactRelay explores how to serve repeated downloads from a shared cache
while checking the content of every response and bounding the work that
a slow or unavailable dependency can trigger.

## The solution

NGINX sends requests to two Go gateways. Both gateways use the same
consistent hash ring to select one of three independent Redis nodes for
each digest. A verified hit avoids the origin. On a miss or unusable cache
entry, the gateway makes at most one origin attempt and tries to store the
verified result on the same Redis node.

The client supplies a trusted identifier from an external manifest. The
digest establishes content identity. Publisher authentication and access
control are outside the scope of this local demo.

## How a request moves through the system

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant P as NGINX
    participant G as Go gateway
    participant R as Redis owner
    participant O as HTTP origin
    C->>P: GET /artifacts/{digest}
    P->>G: Select one gateway by round robin
    G->>G: Validate, admit and select the cache owner
    G->>R: Check length and read atomically
    R-->>G: Return candidate, miss or error
    G->>G: Verify size and SHA-256 if bytes arrived
    alt Verified cache hit
        G->>G: Use verified bytes
    else Missing, corrupt or unavailable
        G->>O: Fetch once within the remaining budget
        O-->>G: Return candidate or error
        opt Valid origin bytes
            G->>G: Verify size and SHA-256
            G->>R: Attempt a best-effort refill
        end
    end
    G-->>P: Verified file or bounded error
    P-->>C: Forward the response
```

The diagram follows the caller that starts a retrieval. Overlapping requests
for the same digest on that gateway can join the work already in progress.

## What we implemented

| Component | Behavior |
| --- | --- |
| [HTTP gateway](cmd/gateway/gateway.go) | Validates the request, limits candidate reads to 1 MiB plus one detection byte and verifies SHA-256 before sending success headers. |
| [Cache and placement](docs/routing.md) | Uses 128 virtual positions per Redis node. A failed node keeps its ownership. Planned membership changes require restarting both gateways with matching configuration. |
| [Shared retrievals](docs/shared-retrievals.md) | A mutex protects an active-load registry. A goroutine fetches the file and a channel signals completion. Canceling one caller leaves other callers free to receive the result. |
| [Resource limits](docs/overload.md) | Each gateway admits 32 requests, 32 shared loads, four origin operations and eight Redis sockets per node. Excess work is rejected without a capacity queue. |
| [Proxy and monitoring](docs/proxy.md) | NGINX forwards gateway errors without replay. An optional Prometheus and Grafana profile provides one dashboard covering requests, latency, cache outcomes and origin work. |
| [Fixtures and failure probes](docs/failure-harness.md) | A deterministic corpus of 262 files supports integrity, outage, recovery and overload exercises. The probes check response bytes, dependency counts and cleanup. |

A caller has a five-second gateway budget including delivery. Shared work
has an independent three-second deadline, with up to 100 ms for each cache
operation and two seconds for the origin. NGINX uses separate inactivity
timers, so public transfer time can exceed five seconds.

## Try it

### Explore the request flow

Open `docs/interactive.html` in a browser after cloning the repository.
GitHub displays the HTML source. The page simulates five scenarios without
starting any services. Choose **Cold miss**, **Warm hit**, **Corrupt cache**,
**Origin down** or **Concurrent requests**, then step through the path or
press **Play**. Select a service to inspect its role. **Sequence view**
loads Mermaid from jsDelivr and falls back to an ordered list offline.

### Run the local demo

Use Linux with Docker Engine, Compose, cgroup v2, Python 3.11+ and
[RTK](https://github.com/rtk-ai/rtk). Follow the [setup steps](docs/walkthrough.md#prepare-the-checkout)
to acquire the pinned images, verify Go modules and generate the fixtures.
From the repository root, run

```sh
rtk proxy python3 tools/failure_checks.py --scenario origin-loss --repeat 1
```

The probe warms a file, stops the origin, verifies a cache hit and requests
a different file twice. It then restarts the origin and checks the refill
and repeat hit. Expect `200, 200, 502, 502, 200, 200` and
`PASS 1-origin-loss`. The controller saves a record under
`artifacts/ticket10/` and removes its disposable stack.

The [manual walkthrough](docs/walkthrough.md#run-the-ordinary-origin-and-inspect-grafana)
starts the ordinary fixture origin and dashboard. The API listens on
`127.0.0.1:8080` and Grafana on `127.0.0.1:3000`. The gateways,
Redis, origin and metrics endpoints remain private.

## What we measured

The [paired retrieval experiment](docs/latency.md) verified 1,536 cold/warm
pairs on one host. Each repeat produced a cache hit and zero new origin
requests. The table shows the median of three run medians for 1 MiB files.

| Synthetic origin header delay | Cold p50 | Warm p50 |
| --- | ---: | ---: |
| 0 ms | 9.24 ms | 8.75 ms |
| 100 ms | 113.90 ms | 11.93 ms |

In the [scaling experiment](docs/throughput.md), moving from one to two
gateways at 64 clients changed median verified throughput from 305.9 to
347.4 requests/s. Rejections fell from 13,781 to four across three runs
per topology. At 32 clients the rates were nearly identical. The second
gateway doubles gateway capacity, while both configurations share the same
0.25-CPU proxy. These results describe this workload and host.

The [evidence guide](docs/evidence.md) documents the tested revisions,
monitoring differences, preserved failures and reruns. A fresh clone can
run the demo. Repeating the throughput campaign requires the retained local
stress index at `artifacts/ticket13/accepted-9231b1d/evidence.json`, which
is outside Git.

## Limits

This is a single-host engineering project with synthetic data. The host,
proxy and origin are single points of failure. Redis nodes have no replicas.
Two gateways can independently fetch the same digest. Concurrency limits
bound simultaneous work and give no fixed rate guarantee. The project
assumes a trusted local environment and has no TLS or authentication.
