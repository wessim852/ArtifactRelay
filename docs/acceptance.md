# Repeated correctness and resource acceptance

Start with the [fresh checkout instructions](walkthrough.md). Run from the
project root with Python 3.11+, RTK, Docker Compose, cgroup v2,
the pinned images, the verified seed 1000 corpus and the project Go caches.
The race workflow uses the host GCC wrapper and a read-only Nix store mount.
The runner resolves `/run/current-system/sw/bin/gcc` and mounts `/nix/store`.
Another host needs a compatible compiler setup. The single origin-loss demo
uses the pinned Go container without the host compiler.

```sh
rtk proxy python3 -m unittest discover -s tools -p test_acceptance.py
rtk proxy python3 tools/acceptance.py
```

Use `--scenario stress` or another name from `--help` for a single diagnostic.
A diagnostic leaves the campaign incomplete. The controller uses one private
project at a time and fresh Redis nodes for each repetition. It runs the
isolated timing tests and stateful tests outside the measured deployment,
then the full race suite and vet outside the workload. No Go fuzz targets
are defined in this revision.

Each run prints a unique directory under `artifacts/ticket13/`. Read
`report.md` for the gate and `evidence.json.gz` for the run plan, status,
hashes and environment. Each numbered directory contains the corresponding
commands and observations. The Go directories retain the JSON test events
inside `commands.json.gz`. Keep failed and incomplete runs alongside later
results. A diagnostic result cannot replace a missing repetition.

The stress probe prewarms one exact-limit artifact. Each round synchronizes
128 connections before sending and again before reading. Thirty-two clients
read slowly, 64 read normally and 32 disconnect. The probe verifies delivered
bytes and checks gateway attempts against origin requests. The stress period
lasts at least 60 seconds. The cleanup clock starts when clients finish.
The probe records gateway activity, goroutines, descriptors and RSS, and
separately records harness CPU usage and throttling. The controller checks
the service cgroups and Redis connection counts.

When the RSS trend remains unexplained, the controller keeps the initial
sample and observes natural GC for up to ten more samples at two-second
intervals. It requires a new collection, a lower heap allocation, heap and
RSS within the last load window's peaks and another pass of the growth
checks. The six-second cleanup limit applies before this observation.

The 10 GiB project allocation and 2 GiB host reserve are checked by the
controller. The allowances are accounting limits. The image total includes
shared layers conservatively. Keep the most recent complete campaign and
unresolved failures. The controller stops if evidence space is insufficient.
