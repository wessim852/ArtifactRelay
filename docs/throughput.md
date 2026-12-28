# Gateway throughput

Use the host, images, Go caches and verified corpus described in
[acceptance](acceptance.md). Run from the repository root with assertions
enabled. The controller also reads the local combined stress index at
`artifacts/ticket13/accepted-9231b1d/evidence.json`. A clean checkout
requires the retained local evidence for this command. See the
[evidence guide](evidence.md) for the dependency. Keep other load tests
and builds outside the measurement windows.

```sh
rtk proxy python3 -m unittest discover -s tools -p 'test_*.py'
rtk proxy python3 tools/throughput.py
```

To repeat the single failed case from a campaign, pass its directory ID
with `--retry`. Use the ID for the failed case with matching inputs.

```sh
rtk proxy python3 tools/throughput.py --retry FAILED_RUN_ID
```

The controller checks the original build hashes, service inputs, corpus
and runtime before starting a fresh deployment. It records a separate
result linked to the original campaign. The retry gate covers that one
repetition. The archive retains cumulative Redis error counts by gateway,
node and operation at each phase boundary. It also records cumulative
rejections by stage and captures Redis error statistics on a cache error.
These counters can identify a server error or a rejected origin admission.
They cannot identify the cause of a client-side socket failure. The current
strict gate fails on cache errors even if every response passes verification.
The accepted historical comparison used the explicitly approved exception
described in the [evidence guide](evidence.md).

When a configuration fix changes the service inputs, use a new single-case
run and continue from its passing directory ID.

```sh
rtk proxy python3 -u tools/throughput.py --case 1gw-32clients-1
rtk proxy python3 -u tools/throughput.py --after PASSING_RUN_ID
```

The latter checks the build, runtime, corpus and source files against that
single case and runs the next 11 repetitions in order. Each gate covers its
own cases. Keep the earlier campaign and failure evidence alongside these
results. A single-configuration aggregate requires all 24 runs.

The controller takes the acceptance lock, builds once and prints a new
directory under `artifacts/ticket15/`. A full campaign takes at least
14 minutes of load plus deployment and cleanup. Each of 24 runs uses a
fresh monitored stack with three empty Redis nodes. Each level (1, 8, 32,
64 clients) alternates one and two gateways for three repetitions. The
single-gateway configuration removes gateway B from the proxy and scrape
targets. The same proxy image, limits and request policy apply throughout.

## Reading the results

The harness reads the first 32 one-MiB artifacts from seed 1000. Each
first GET must produce a miss, store and one origin attempt and request.
Each immediate repeat must produce a hit alone. Both responses must pass
the length, header and digest checks. The harness then runs five seconds
of warm-up and 30 seconds of measured load. Each client cycles through the
manifest from its own index, waiting for each response before opening a
fresh connection. The ten-second guard applies to each request. No retry
is made. Each phase drains outstanding requests before taking counters.
Concurrent callers can join an in-flight cache read. Verified deliveries
must equal hits plus joins plus successful origin fallbacks. A full Redis
pool can trigger a fallback even with a warm cache. The gateway counts an
attempt before acquiring an origin socket. The harness reconciles attempts
with origin responses plus socket rejections. Each socket rejection must
match an overloaded origin result and be covered by gateway 503s. Each
successful fallback must end in a store or a recorded write pool rejection.
Unexpected misses fail the run.

The rate denominator includes drain time. Only verified responses count
toward requests and bytes per second. The p50, p95 and p99 use nearest
rank over successful request durations including connection setup and
body verification. The archive retains counts per whole millisecond
alongside the unrounded percentile calculations. A fast 503 can increase the total request count by
freeing a client sooner. The report separates gateway overload from proxy
unavailability. An unexpected response, digest mismatch, unexplained
cache or origin activity, resource violation or incomplete run blocks
the campaign. Small samples make the upper percentiles sensitive to a
few observations. Three repetitions show a range on this host.

The second gateway doubles gateway CPU, request permits and origin
capacity. Both deployments use 64 MiB, 0.25 CPU and 64 request slots for
NGINX. The two-gateway stack totals 1,984 MiB, or 2,496 MiB with the harness.
The user approved the higher proxy cap on 2026-12-27 after an OOM at 32 MiB.
Compare delivered bytes, p99 and rejections with CPU use and throttling
across the proxy, gateways, Redis and harness. A flat delivery rate with
proxy CPU near its quota and frequent throttling suggests proxy pressure.
Check the harness and host as well. A single busy thread can limit a
generator below its two-core quota.

The controller samples service cgroups about once per second. Reported
service CPU and throttling use the first and last samples inside measured
load. The harness reads its own counters around the phase. Controller CPU
covers the Python process. Memory peaks cover each container lifetime.
Origin peak includes prewarming. Each run checks that gateway work,
registries and Redis pools settle within six seconds of the final delivery.
The separate stress evidence comes from the accepted 128-client runs in
ticket 13 at the earlier 32 MiB proxy cap. To check stress under the revised
cap, run `rtk proxy python3 tools/acceptance.py --scenario stress` separately.

`report.md` links to each compressed case record. The campaign record
contains build and input hashes, manifest entries, ownership, environment,
commands, storage checks and the repetition summaries. Keep failed and
incomplete directories for diagnosis. Check the gate before interpreting
any result.
