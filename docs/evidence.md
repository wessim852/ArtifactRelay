# Evidence and reproducibility

The local evidence tree is under `artifacts/` at the repository root.
The IDs below identify recorded runs in that tree. The reports and raw
records stay local. A fresh source checkout can run the [demonstration](walkthrough.md)
without the historical archive. The measurements cover a single trusted
Linux host and synthetic fixtures.

## Fresh-start record, 2026-12-28

I cloned revision `61abf245385e5a8f1d9c11f4951727649b53648a` locally into
a new directory with empty Go caches. The pinned Go image downloaded and
verified the modules, generated the corpus and verified all 262 files.
The corpus hashes matched the benchmark records. The campaign build matched
the gateway and fixture hashes of the final scaling retry. The first setup
failed because the storage check expected `artifacts/day1`. Creating the
empty directory resolved it. Both records are under `artifacts/ticket16/61abf24/`.

| Record | Result |
| --- | --- |
| `40fe58ff01844632898ffe4ecb4d55aa/evidence.json` | Setup failed before deployment |
| `07cf3914d6514cd2b4a6be11d7ec6cf5/evidence.json` | Passed, unchanged input hashes and corpus |
| `07cf3914d6514cd2b4a6be11d7ec6cf5/1-origin-loss/evidence.json` | Six verified outcomes, seven containers and two networks removed |

The two fixture indices were 0 and 258. The successful responses matched
the manifest's full digests. The two 502 responses contained 27 bytes each
including the newline. The probe measured the entire client operation.

| Request | Index | Origin state | HTTP | Elapsed ms |
| --- | ---: | --- | --- | ---: |
| Initial load | 0 | Running | 200 | 24.56 |
| Warm read | 0 | Stopped | 200 | 16.76 |
| Missing from cache | 258 | Stopped | 502 | 6.27 |
| New client request | 258 | Stopped | 502 | 6.96 |
| Refill | 258 | Restarted | 200 | 2.60 |
| Repeat | 258 | Running | 200 | 1.66 |

The trace accounted for six reads, two hits, four origin attempts, two
dial events and two writes. Redis B observed all six reads. The origin
observer saw one request for each initial load and zero on the last repeat.
During the outage the observer was unavailable. The gateway trace establishes
the attempts and their bounds. The elapsed times illustrate one run.

I also ran the manual steps with the ordinary origin in that checkout.
The nine services started. The loopback API returned `invalid_digest`
for the malformed path. Both downloads matched the first manifest digest
`9624a43eb5b992b3bead6805ba2733b7fc48312c4df5c577aff5f726300dd668`.
The Grafana API returned the retrieval dashboard with 12 panels. After
checking the two disposable volumes, I removed them with the demo stack.
The project label matched zero remaining containers, networks or volumes.

## Reproduction and evidence index

Run commands individually, in sequence, after the [setup](walkthrough.md#prepare-the-checkout).
Each controller prints a unique output directory. Keep failures and invalid
runs. Check the gate, inputs, resource peaks and final inventory before
using a result.

| Check | Command | Local record |
| --- | --- | --- |
| API, failure, cancellation and resource acceptance | `rtk proxy python3 tools/acceptance.py` | `artifacts/ticket13/accepted-9231b1d/report.md` and `evidence.json` |
| Membership change | `rtk proxy python3 tools/failure_checks.py --scenario maintenance --repeat 1` | Ticket 13 report, maintenance rows |
| Dashboard and monitoring loss | `rtk proxy python3 tools/acceptance.py --scenario monitoring` | `artifacts/ticket13/5320a36b28c9468d89ec27298f7df282/1-monitoring/evidence.json.gz` |
| Paired latency | `rtk proxy python3 tools/latency.py` | `artifacts/ticket14/bc8b14b32444499aaf6faf78b2a5e95d/report.md` |
| Scaling | `rtk proxy python3 tools/throughput.py` | `artifacts/ticket15/accepted-1352857d.md` |
| Stress diagnostic | `rtk proxy python3 tools/acceptance.py --scenario stress` | Ticket 13 report, stress rows |
| Go race checks and vet | `rtk proxy python3 tools/routing_checks.py` | `artifacts/ticket05/artifactrelay-ticket05-ecf408a0921c/` |
| Python checks | `rtk proxy python3 -m unittest discover -s tools -p 'test_*.py'` | Terminal output |

The [acceptance guide](acceptance.md) covers the Nix GCC dependency and
the distinction between single diagnostics and a complete gate. The
[latency](latency.md) and [scaling](throughput.md) guides explain the
per-run compressed evidence, workloads and retry rules.

The throughput controller reads the previously accepted stress index at
`artifacts/ticket13/accepted-9231b1d/evidence.json`. To run on a second
checkout, copy the trusted local index and keep its referenced evidence
available for inspection. The controller requires its passed status. A
new acceptance campaign creates a different directory and does not create
that historical index. Without the retained index, the scaling command
stops during setup. The code contains no general fresh-start replacement
for that dependency.

## What changed since acceptance

Ticket 13 combined 45 non-stress deployments from `7958f01` and three
stress runs from `9231b1d`. The original failed report and the three
diagnostic reports remain separate. The combined index records 19 passed
gates, including the race suite and vet. That profile used 32 MiB for
NGINX. The [report](acceptance.md) describes the checks and the local
combined report links the raw records.

After an OOM in a scaling pilot, the approved proxy cap rose to 64 MiB.
Grafana later disabled 15 unused plugins. The gateway added cache-read
failure reasons and the harness added diagnostic accounting. The fixture
campaign build gained a synthetic header delay. The changes affect
resource measurements and the cache failure path. The routing algorithm,
gateway budgets, public contract and corpus stayed the same. The original
acceptance evidence remains tied to the earlier build.

The current profile passed three independent stress diagnostics. Each
used 128 clients with slow readers and disconnects. The checks found zero
service OOM events, no harness throttling and empty final inventories.
The controller allows one host page of memory-peak accounting tolerance.
Each diagnostic's overall campaign status is incomplete by design. The
individual stress case passed in each record.

| Directory under `artifacts/ticket13/` | Load in seconds | Cleanup in seconds | NGINX peak in MiB |
| --- | ---: | ---: | ---: |
| `20bbb4c3877a4828a21f2d063c39c739` | 60.76 | 0.509 | 30.16 |
| `59d6edf35dcb42deaf3999e8af87a8aa` | 60.75 | 0.539 | 31.87 |
| `49d17385eae64df8980db52b3f35dcbf` | 60.05 | 0.480 | 30.70 |

The monitoring diagnostic checked all 16 queries across 12 panels, three
scrape targets, retention and retrieval during monitoring loss. Four more
single-case diagnostics passed with the current cache diagnostics. Their
records are under `artifacts/ticket13/`.

| Scenario | Directory |
| --- | --- |
| Cache loss | `241177bf9e514fbb9792a60b24190adb` |
| Combined cache and origin loss | `2716d99b3ae14e1c8bec0bdfc74e99b3` |
| Wrong type | `ca28e03b3f094cd29313c1e767de1558` |
| Redis pressure | `f8ce54343cb34c1eadd25661f001dc8c` |

The Go runner passed the independent placement oracle, focused checks,
stopped-owner checks, vet and the full race suite. The full suite emitted
494 test and subtest passes with no failures or skipped tests. Two packages
had no tests. All 22 Python tests passed. The four failure diagnostics
provide current-build checks. The repeated failure matrix belongs to
the earlier acceptance revision.

The original latency campaign `1a173e1c8dd941db9e3272692ce2c1d9` used
the earlier gateway and proxy cap. The new six-series run used the current
profile. All 1,536 pairs passed. Each cold request added one miss, one
store and one origin attempt and response. Each immediate repeat added
one hit alone. The table gives the median of the three run medians.

| Synthetic header delay | Cold p50 | Warm p50 |
| --- | ---: | ---: |
| 0 ms | 9.24 ms | 8.75 ms |
| 100 ms | 113.90 ms | 11.93 ms |

These are immediate repeats. Redis can evict older entries. The injected
delay isolates a header wait on this host. It provides no estimate of
production network latency.

## Scaling and retained failures

The approved comparison selected 24 passing cases with 190,597 verified
deliveries. The first 12 used the original Grafana configuration. The
remaining cases used the reduced plugin set. Both topologies at each
client count used the same monitoring configuration. The last three
passing cases reported 4 KiB less host memory. The report names all source
runs and probe revisions. The final retry's source hashes, service binaries
and corpus match this checkout. The subsequent changes to failure evidence
collection and its tests leave successful measurements intact.

At 32 clients the median verified rate was 316.7 versus 316.3 requests/s
for one versus two gateways. At 64 clients it was 305.9 versus 347.4.
Rejections across the three 64-client runs fell from 13,781 to four.
The second gateway doubles gateway capacity. NGINX was near its CPU quota
and often throttled. A fast rejection frees a closed-loop client sooner.
Use verified bytes, latency and rejections together. Three repetitions
support a local comparison with no general speedup guarantee.

The user approved the mixed monitoring configurations and fully accounted
timeout fallbacks for this comparison. The selected runs had zero cache
errors under the strict gate. Earlier failures remain outside the aggregate.
The cause of the cache deadlines is unresolved. Preserve the failed measured
case `artifacts/ticket15/1dc459e34b2c4e68a6469debe0007900/`, the original
OOM pilot `artifacts/ticket15/pilot-9f4d69bef4204954b7d2850e1e8f7185/`
and the failure records linked by the accepted report. The failed RSS
trend and Grafana excursion in ticket 13 also remain evidence of those
individual runs. A successful retry cannot explain the original event.

## When to repeat measurements

Compare the current files with `inputs` in each root record. Check image
digests, binary hashes, configuration, corpus, quotas, runtime, workload
and measurement logic. A change to artifact verification or routing merits
new correctness checks and affected measurements. A change to a quota
requires rechecking resource behavior and comparable workloads. A change
to a probe requires checking its effect on observations and gate decisions.
Documentation changes alone leave the measured inputs intact. Keep the
original and replacement records with the reason for each rerun.

## Acceptance result

The fresh-start walkthrough and interview handoff are complete. The
accepted local evidence spans the revisions identified above. The current
build passed the affected checks, and the earlier aggregate remains the
record of the complete repeated acceptance matrix. A claim of a new
single-revision acceptance campaign would require all three repetitions
of the full matrix on this build. The throughput experiment still needs the
retained stress index. The source checkout alone reproduces the demo.
