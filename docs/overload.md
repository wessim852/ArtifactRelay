# Bounded overload and dependency stalls

Run the ticket07 checks from the repository root:

```sh
rtk python tools/overload_checks.py
```

The runner reuses the existing pinned Go/Redis images, disposable internal Docker
networks and cache-check infrastructure. It requires the existing fixture corpus,
Go module/build caches and host GCC setup described in the earlier cache checks.
It runs three focused race checks from newly created three-node Redis baselines,
three private production-gateway campaigns, build/vet checks and one full race
suite. Compilation and race probes are outside the service measurement envelope.
Failures, commands, JSON test events and container profiles remain under
`artifacts/ticket07/`; cleanup removes only resources created by that run.

## Capacity and timing checks

| Contract | Observation |
| --- | --- |
| 32 admitted requests, including delivery | Native HTTP clients leave 32 one-MiB responses unread with deliberately small server write buffers; request 33 receives 503 within 250 ms. |
| 32 shared retrievals, including abandoned work | The approved shared-work component seam holds distinct loads, rejects a new digest within 250 ms, allows an existing digest to join and exercises completion/deadline cleanup. Lower origin/Redis limits cannot mask this check. |
| Four origin fetches/sockets | Four distinct cold HTTP requests hold the origin behind a barrier; an excess digest receives 503 within 250 ms without a new origin attempt. Abandonment retains shared work; completion permits a fresh verified request. |
| 64 inbound sockets | Native connection-state events confirm 32 idle keep-alive and 32 header-reading sockets before connection 65 must close within 250 ms. Closure events establish capacity release. |
| Eight Redis sockets per node, including idle and dialing | Controlled real-Redis replies hold eight distinct reads; an excess operation falls back without another dial. A separately labeled synthetic dial barrier holds eight pool reservations before real network acquisition; excess read/refill cannot reserve another socket. Real idle sockets remain counted. |
| Cache 100 ms | Independently timestamp origin fallback after the stalled read: 50–150 ms, both with native acquisition and a synthetic 60 ms acquisition delay. A failed refill has its own bounded best-effort budget. Native Redis component tests include dial/I/O time and an 80 ms remaining parent budget. |
| Origin two seconds | Native delayed headers, stalled/slow bodies and cumulative acquisition/I/O tests observe 1.8–2.2 seconds. A documented synthetic EOF scheduling delay tests rejection of a complete candidate after the origin deadline. |
| Shared retrieval three seconds | Abandoned component loads return a deliberately late success; all callers instead receive timeout within 2.75–3.25 seconds. Completed entries must release capacity. |
| Request five seconds | An unread native response is closed after 4.75–5.25 seconds; it cannot become a second JSON response after commitment. The request/fetch permits are released. A shorter caller deadline independently ends that caller while shared work continues. |
| Header one second; idle five seconds | Native socket closure is timed independently, with 100 ms and 250 ms observation epsilon respectively. A declared but unsent body receives 413 without origin work or an implicit body drain. |

Timing uses Go's monotonic `time.Now`/`time.Since` and Python's
`time.monotonic`. Observation epsilon is
`min(250 ms, max(50 ms, deadline/10))`; it never extends runtime deadlines.
Timing tests run separately from burst load. Early expiry also fails.

Go's `MaxHeaderBytes=8192` has a native read-ahead allowance; it is not an exact
8 KiB wire cutoff. The pinned runtime accepts the tested 8,192- and 12,288-byte
request heads and rejects the tested 16,384-byte head with 431, including a second
request pipelined after a small valid request. These are tested finite bounds,
not a promise of an identical exact cutoff across parser states or Go versions.
Raw connection rejection and parser errors need not use application JSON.

## Failures and cleanup

The HTTP race probe sends sequential same-digest failures and distinct-digest
bursts against immediate 500, 404 and refused origins. Sequential requests require
fresh attempts; burst attempts cannot exceed client requests. After clients stop,
requests, shared entries, origin permits and observed origin activity must reach
zero within six seconds. Retained heap, goroutine and process-FD samples follow
each round, with a warmed baseline and explicit bounds on unexplained growth.
These are finite resource-trend probes, not an exact RSS-return guarantee.

The separate capped campaign runs the actual gateway binary with 256 MiB/one CPU,
the synthetic fault origin with 128 MiB/0.25 CPU and an isolated bounded client
container. Each campaign sends 432 requests: sequential fresh failures and
32-client bursts across three immediate-failure rounds. It records independently
observed origin attempts/activity, response counts, latency and cleanup time;
the controller checks cgroup memory peaks, running/OOM state, private networking,
read-only fixtures and complete owned-resource cleanup. The in-process race probe
provides goroutine observations; the production campaign provides charged memory
and process observations. Neither is a sustained throughput measurement.

No retries, breakers, cooldowns or negative cache are added. In-flight caps do not
bound failure rate or connection churn. Local cancellation closes local I/O; it
cannot revoke a Redis command already executing remotely. Proxy behavior and the
longer throughput/128-client stress campaigns belong to their separate tickets.
