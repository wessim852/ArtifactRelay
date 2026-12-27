# Paired retrieval latency

Use the host, verified corpus, pinned images and Go caches described in
[Repeated correctness and resource acceptance](acceptance.md). Run from the
repository root with no other harness running.

```sh
rtk proxy python3 -m unittest discover -s tools -p test_latency.py
rtk proxy python3 tools/latency.py
```

The controller prints a new directory under `artifacts/ticket14/`. It takes
the acceptance lock and builds the campaign binaries once. Each of six runs
creates its own monitored Compose project, checks that all three Redis
databases are empty and removes the project and its volumes on exit.

The first three runs inject zero delay. The next three hold successful origin
headers for 100 ms in the campaign build. This synthetic delay models one
component of a remote fetch. The ordinary origin has no delay setting.

The harness requests manifest indices 0–255 in order, immediately repeating
each 1 MiB artifact. It opens a fresh connection to the proxy for each GET,
uses the ten-second guard and verifies the response and SHA-256 digest.
The first request must add one cache miss, one successful store, one gateway
origin attempt and one completed origin request. The repeat must add exactly
one cache hit. Both gateways contribute to the counters. The checks happen
outside the client timer. Redis can evict older entries during the series.

Read `report.md` for per-run results and the median, minimum and maximum
across each set of three runs. Rates divide verified successes or bytes by
summed client times. The elapsed series time includes the counter checks.
Nearest-rank p99 uses the third slowest of 256 observations, so a few slow
requests can change it substantially. The reported percentiles describe this
host and workload. There is no required speedup.

The root `evidence.json.gz` records the identities, commands and configuration.
Each run directory contains a separate compressed record with individual
observations, resource checks and cleanup results. A failed check stops the
campaign. Keep the directory and rerun the full command after resolving the
failure or changing anything that affects the measurements. Only use a
campaign with `Gate: passed` and matching inputs for the comparison.
