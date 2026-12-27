# ArtifactRelay failure campaigns

Run from the repository root with Python 3.11 or later, RTK, local Docker
Compose and cgroup v2. Use the pinned images from `compose.yaml`, the project
Go caches under `.cache/` and the verified version 1 fixture corpus under
`artifacts/fixtures/corpus`. The controller checks seed 1000, the manifest,
file sizes and SHA-256 digests. It builds in a private temporary directory.

```sh
rtk proxy python3 tools/failure_checks.py
rtk proxy python3 tools/failure_checks.py --scenario pressure --repeat 1
rtk proxy python3 tools/origin_faults.py
rtk proxy python3 tools/cache_checks.py --lifecycle
```

The first command runs the ticket 10 scenarios three times. The
[planned membership exercise](routing.md#planned-membership-maintenance)
requires explicit selection. Use `--help` for the scenario
names. A single repetition is useful for diagnosis. Run the last two commands
separately from the campaign. The raw-wire origin suite covers redirect,
delayed headers, stalled and slow bodies, truncation, declared and actual
oversize, refusal and error responses. Its independent connection records are
under [artifacts/ticket03](../artifacts/ticket03/). Run the last command
separately for the Go race checks, including the 32-caller barrier, cancellation,
SIGTERM, SIGKILL, stalled delivery, forced cleanup and restart. It also runs vet
and the full suite. Its JSONL results are under [artifacts/ticket09](../artifacts/ticket09/).
Keep these build and race checks outside measured workloads.

Each scenario creates a fresh Compose project. The private fixture replaces the
normal origin from the start. The protocol scenario uses controlled upstream
peers to test NGINX. Only the host controller performs Docker operations. It
checks ownership, limits, mounts, the private network and loopback proxy binding.
The harness runs alone with 512 MiB and two CPUs. A project lock excludes other
campaigns and the controller checks for an existing harness before each launch.

Load clients use fresh HTTP/1.1 connections, one send per request, a ten-second
total guard and 32 KiB reads. They retain a digest, length and at most 128 bytes
of prefix. The limit is 128 concurrent load sockets. The separate eight-socket
diagnostic budget covers control requests and Redis pressure clients. The
aggregate pressure test reserves all eight slots and waits up to three seconds
for a disconnect. Each diagnostic socket has a two-second I/O timeout. The
campaign has no extended slow-client guard. The separate Go slow-delivery and
shutdown tests use six- and eight-second socket deadlines respectively to
observe the gateway's five-second delivery boundary.

The controller records attempted work from the private `campaign` build in
bounded per-gateway tmpfs files. It verifies event ordering, balanced start/end
pairs, time budgets and transient peaks. Redis command counts and the fixture's
independent observations cross-check work that reached each dependency. A
stopped dependency can receive zero requests even when the gateway tried once.
The two gateways can each start one shared retrieval for the same artifact.
The private client releases the held origin only after both gateways report
16 admitted callers, 15 new joins and one shared retrieval. The host checks
the independent traces after the probe finishes.

The printed directory under `artifacts/ticket10/` contains the run plan, input
and binary hashes, storage checks and per-scenario evidence. Each case records
commands, timings, expected and observed responses, resource limits and final
inventory. Inspect the case status and error before interpreting a failed run.
Setup failures, incomplete runs and cleanup failures require separate diagnosis.
Keep the original evidence when repeating a scenario. A successful cleanup
leaves the project's container, network and volume lists empty.
