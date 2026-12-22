# Day-one feasibility evidence

Date: 2026-12-22. Status: feasibility in progress; D40's 256 MiB Grafana probe
passed basic startup. Prior failures remain retained. Sustained-load acceptance
and remaining feasibility checks are not complete.
These observations are distinct from completed application acceptance tests.

## Initial read-only environment inspection

- Visible environment: Linux/amd64, 20 logical CPUs, approximately 6.08 GiB
  available memory at inspection; project filesystem approximately 94.88 GiB free.
  These are momentary observations, not reserved resources or a load-test result.
- Docker Engine reports 29.10.1 and Docker Compose 5.7.1; daemon read access works.
- Existing Docker resources: 91 containers and 49 volumes. No ArtifactRelay-named
  containers/volumes were found. No existing services or volumes were modified.
- Go was not on PATH. A pinned containerized toolchain now runs without a
  host-wide Go installation; identity is recorded below.
- Git status reports no repository metadata visible from this workspace.
  No Git initialization, commit or publication has been performed.
- Initially Graphify/Repowise could not load libstdc++.so.6 in the tool context.
  Existing Nix GCC libraries restored them via a per-process LD_LIBRARY_PATH;
  no global wrapper/configuration or Context Mode hook was changed. Repowise
  help runs; no indexed Repowise answer is claimed. Required AST-only Graphify
  updates succeeded; the latest code graph has 115 nodes/169 edges/11 communities.
  Logs are retained.

## Grafana basic startup at 256 MiB: passed preliminary probe

Run 003 used the approved D40 256 MiB cap, native user 472, fresh disposable
data and an external health client. CPU remained 0.25 and the Go soft target
96 MiB. The health endpoint returned database=ok/version=13.4.1 after 24.832 s
and remained successful for the five-second observation window. No OOM occurred.
Observed charged cgroup peak was 268,439,552 bytes, approximately the hard cap;
this is not an established sustained-load/working-set margin.

Evidence: artifacts/day1/grafana-startup-003.json/log. The owned container and
volume were removed after capture. Image/host caches were not globally flushed.
This passes basic startup only; the provisioned dashboard and queries still
need full-stack acceptance. Other day-one feasibility work can resume under D37.

## Prior corrected Grafana startup failure at 128 MiB

D39 authorized the corrected probe. Run 002 used native image user 472, a fresh
explicitly owned data volume, and health requests from a separate 16 MiB/0.1 CPU
client container so diagnostic memory was not charged to Grafana. Hard limits
remained 128 MiB/0.25 CPU; the soft Go target remained 96 MiB. Shared host/image
filesystem caches were not globally flushed; application data was fresh.

Docker again reported OOMKilled=true and exit 137 before any recorded successful
health response, after approximately 19.8 s. Observed cgroup memory.peak was
134,221,824 bytes (approximately 128 MiB); the user-lookup error was absent.
This establishes failure of the corrected basic startup probe, without claiming
that every possible supported Grafana configuration must fail at 128 MiB.

Work stopped immediately under D37/D39. The new owned container and data volume
were removed after evidence capture; no retest resources remain. Logs/state:
artifacts/day1/grafana-startup-002.log and grafana-startup-002.json. Run 001 is
retained below. The user approved Q40 option A: 256 MiB Grafana, service total
1,952 MiB and campaign total 2,464 MiB. CPU/disk/other caps remain unchanged.

## Earlier Grafana probe and corrected setup confounds

The private Grafana 13.4.1 startup probe failed before readiness. It used the
approved 128 MiB / 0.25 CPU hard limits, plus GOMEMLIMIT=96MiB as a soft Go
runtime target, disabled external reporting/plugin preinstallation/alerting,
and exposed no host ports. Docker reported OOMKilled=true and exit code 137;
the observed cgroup memory peak reached exactly 134,217,728 bytes. The probe
ended after approximately 18.1 s with no successful health response recorded.

The fixture also has a setup confound: its writable bind mount used host user
1000:100, while the image's configured user is 472. Startup logs contain an
OS-user lookup/privilege-detection error. This is evidence of the failed probe,
not proof that every correctly configured 128 MiB instance must fail.

All further runtime probes and dependent implementation stopped under D37.
The owned container was removed after its state/logs were saved. No unrelated
container/volume was changed, and no runtime cap was increased. Evidence:
artifacts/day1/grafana-startup-001.json and grafana-startup-001.log.

The user authorized the corrected probe with "continue" (D39). Its result is
recorded above; neither failure was discarded. This historical pause was superseded by the approved D40 RAM revision.

## Historical image-budget failure, resolved by D38

The pinned Grafana image alone reports 2,018,163,522 bytes (approximately
1.88 GiB). Four downloaded project images report 2,683,706,138 bytes in total
(approximately 2.50 GiB), before Prometheus or application/runtime images.
Docker's verbose accounting also reports approximately 2.48 GiB of unique layers
alone across these four images, so shared-layer double counting cannot explain
the excess over the approved 2 GiB image allowance.

| Image | Pinned identity | Reported image bytes |
| --- | --- | --- |
| Go 1.27.5 Alpine | sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa | 382,040,451 |
| Redis 8.12.2 Alpine | sha256:7c001f908c1ff6b7cb87fabf75dce17abea4de0f4a4a1e26d94a43a7c2a4ddb2 | 182,307,321 |
| NGINX 1.30.9 Alpine | sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce | 101,194,844 |
| Grafana 13.4.1 | sha256:5733544633c2af3000acf7cb689848aaa9a87f8562d15e3f27b3f0f1341263a7 | 2,018,163,522 |

Evidence: artifacts/day1/image-budget-check.json contains immutable digests,
layer identities and selected rows from docker system df --verbose. The larger
Grafana acquisition initially timed out; its bounded retry completed. Prometheus v3.17.0 acquisition and basic startup subsequently passed, as recorded
below. This historical disk-failure evidence predates those tests.

Q38 option A was explicitly approved ("approve 1") on 2026-12-22: image allowance
4 GiB, project disk 10 GiB, host reserve 2 GiB. Campaign category allowances are
8,420 MiB with 1,820 MiB headroom. Runtime memory/CPU limits did not change. This
amends a failed assumption rather than labeling its original check a pass.
No automatic image/global cache cleanup was performed. At the stop no owned temporary
containers remain running or stopped; unrelated containers/volumes were untouched.

## Completed preliminary checks

These are single-run feasibility checks, not D29's full repeated acceptance.

- Go 1.27.5 linux/amd64 runs by immutable image digest. Direct libraries are pinned
  to Redigo v1.9.3 and Prometheus client v1.25.0; go.mod/go.sum record transitives.
  Default Go module checksum verification remained enabled.
- HTTP origin response-head probe: 8,192 bytes accepted, 8,193 rejected.
- HTTP informational-response hooks rejected both tested 100 and 103 responses.
- Native incoming head probe at an 8 KiB setting: 512/8,192/12,288 bytes accepted;
  16,384/65,536 rejected with 431. This samples the allowance, not an exhaustive
  proof of the exact native cutoff or pipelined-request behavior.
- A declared but unsent 1 MiB request body was rejected with 413 in approximately
  191 microseconds using connection closure, without waiting for the body.
- Redis effective config matched the approved limits. Actual container cgroup
  files reported memory.max=268435456 and cpu.max="50000 100000".
- Direct read-only EVAL distinguished missing/empty/exact-limit values, rejected
  oversized values and produced a typed wrong-type error. Rejecting an 8 MiB
  stored value allocated 128 client bytes in this probe.
- Redigo pool held eight connections and rejected the ninth without capacity
  waiting. A blocked command canceled locally in approximately 100.586 ms,
  within the fixed 150 ms observation ceiling; its connection became unusable.
  This does not prove cancellation of remote Redis execution.
- Base Go/process Prometheus collectors exposed 44 samples. The full application
  registry, monitoring servers and sustained workloads remain untested.

## Failed setup/fixture attempts retained separately

- HTTP run 001 could not execute a test binary on a non-executable temporary
  mount. No HTTP assertions ran. Compiler scratch was made executable for run
  002, which passed; this did not change a product security requirement.
- Module download 001 lacked a writable checksum-database cache. A project-owned
  GOPATH/cache fixed it; checksum verification was not disabled.
- Redis run 001 passed config/missing/empty/exact-limit cases but its oversized
  fixture failed before the read: Redis 8.12.2 rejects APPEND beyond its configured
  string-size limit. Run 002 seeds oversized values using a temporary test-only
  allowance, restores 1 MiB before reading, then passes the read checks. Both
  logs/source snapshots remain retained; no production limit was relaxed.
- Monitoring pull batch 001 timed out during acquisition. The later Grafana retry
  succeeded; no monitoring startup/memory result is inferred from image download.

Evidence files are in artifacts/day1/ (ignored generated data). Test sources are
in tools/feasibility/. Redis source snapshots and exact commands accompany runs
001/002. Compiler helpers used a separate 1 GiB/2 CPU build-phase envelope;
these are not measurements of the approved 512 MiB load-harness working set.

## Checks still uncompleted after resumption

- Integrate the verified HTTP body/trailer/encoding/no-replay/pipelining behavior
  into the actual gateway and test its complete response-validation contract.
- Complete sustained Redis eviction/pressure/timeout recovery acceptance.
  Concurrent pool admission and actual server socket counts passed preliminary checks.
- Integrate NGINX with real gateways and test saturation, header allowances,
  timeouts, lifecycle and the complete API. Preliminary stock-peer checks passed.
- Test full monitoring working sets/dashboard queries under the approved caps;
  Prometheus and Grafana basic startup probes passed.
- Complete full service/harness CPU/memory/file-descriptor/socket/disk checks.
- Run race/fuzz tooling and repeatable final application acceptance only after
  the required application/harness exists and all relevant gates are resolved.

No uncompleted item above is claimed passed. No application gateway or full stack
has been deployed. D40 resolved the startup pause for continued feasibility work;
D38 and D40 remain the approved disk/RAM amendments.

## Additional HTTP feasibility: passed run 004

The native transport exposes announced and unannounced response trailers after
reading to EOF and preserves unsupported Content-Encoding when decompression is
disabled. A bounded read observes zero bytes, exactly 1 MiB, and the extra detection
byte. These are building blocks: the application must still reject trailers,
unsupported encoding, oversize data and digest mismatches before sending bytes.
Two client calls generated exactly two origin handler invocations; the second
connection deliberately closed without a response and was not replayed. No
connection was reused. A small first request followed by a pipelined 64 KiB head
returned 200 then 431 with MaxHeaderBytes=8192.

Evidence: artifacts/day1/http-probes-004.json/log. Redis tests explicitly skipped
in this HTTP-only run; their prior live results are separate. Run 003 failed setup
because the old controller omitted the now-required readonly go.sum mount; no test
assertions ran. Both runs are retained, checksum verification remained enabled.

## Prometheus basic startup: passed preliminary probe

Prometheus v3.17.0 is pinned to
sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c,
reported image size 401,430,785 bytes. All five selected base images report
3,085,136,923 bytes combined (about 2.87 GiB), within D38's 4 GiB allowance before
additional builder/application layers. This sum double-counts any shared layers.

At 256 MiB/0.5 CPU with native user, fresh labeled volume, readonly root, no host
ports and external health client, /-/ready succeeded after 1.189 s. The five-second
observation recorded 44,806,144 charged peak bytes and no OOM. Retention flags were
6h and 128MB, GOMEMLIMIT=128MiB. This empty-target probe verifies startup only;
real scrape/TSDB/dashboard load remains untested. Owned container/volume cleanup
succeeded. Evidence: artifacts/day1/prometheus-startup-001.json/log.

## NGINX platform behavior: passed preliminary probes

Pinned NGINX 1.30.9 ran with 32 MiB/0.25 CPU, one worker and 256 connection slots,
readonly root, no capabilities, non-root user and no published ports. Two stock
NGINX peers stood in for gateways on a disposable internal bridge. Assertions
passed for round robin, original-target guards before normalization, immediate
rejection of a declared unsent body and chunked framing, preserved backend 502s
without passive eviction, and generated 503 after a dropped upstream response.
Backend request-counter deltas independently showed exactly one upstream attempt
for that transport failure. After one peer was recreated at a different IP,
runtime DNS found it without restarting the proxy (1.213 s first run; 1.616 s with
the extra chunked check). The latter proxy peak was 6,459,392 bytes with no OOM.

These synthetic peers do not establish gateway API correctness, saturated socket
limits or deadline behavior. Host-side diagnostic requests are outside measured
harness loads. All owned peers/proxy/network were removed; unrelated resources
were untouched. Evidence/configs: artifacts/day1/nginx-001/. Reproduce with
rtk proxy python tools/feasibility/nginx_probe.py.

## Race-toolchain setup and successful host-assisted check

The pinned Alpine Go image has no gcc. Attempts to build a separate gcc/musl-dev
image timed out while downloading Alpine packages; no race result is inferred
from those attempts. No completed extra builder image was retained.
The first controller lost captured output on its timeout; that limitation is
recorded rather than inventing a log. Subsequent attempts stream logs to evidence
files before waiting. This is a setup/acquisition delay, not a demonstrated
mandatory product-contract failure. The successful alternative below uses the already-installed host compiler.

## Concurrent Redigo pool / actual sockets: passed live run 003

Thirty-two simultaneous GetContext calls against MaxActive=8/Wait=false held eight
connections; 24 failed with ErrPoolExhausted within the fixed 250 ms observation
ceiling. A separately accounted diagnostic connection queried Redis CLIENT LIST
and independently counted exactly eight named pool sockets. This checks in-flight
dials as well as already-established connections. The existing config, bounded
read, wrong-type, empty, oversized-allocation and cancellation checks passed too;
local cancellation took 100.464478 ms. This is a single-run component probe, not
sustained eviction or application acceptance. Evidence: redis-probes-003.json/log.

A later host snapshot reported 91.67 GiB free, approximately 286 MiB in project Go
caches and host soft file limit 524,288. These are observations, not reservations.
No project-owned probe containers remained after cleanup. Full deployment/harness
file/socket/memory accounting still needs integration tests.

The host GCC 16.2.0 wrapper executed successfully inside the pinned Go container
with /nix/store mounted read-only. Using that explicit CC and CGO_ENABLED=1,
`go test -race` passed all HTTP, metrics and live Redis feasibility tests. Redis
was present, so those tests did not skip. The build/test phase used 1 GiB/2 CPU
outside measured harness phases; its Redis server retained 256 MiB/0.5 CPU.
Total controller elapsed time was 27.649 s. Owned Redis and test containers were
removed. Evidence: native-compiler-probe.json and race-probes-001.json/log.

This proves the local host-assisted race workflow, not a portable standalone
Alpine builder. /nix/store contains pre-existing host build inputs and is not an
application/runtime mount. Go caches now occupy approximately 449 MiB, below
the 2 GiB build/dependency-cache category. The five base images remain about
2.87 GiB reported bytes combined; pending application layers need later review.

## Native NGINX header observations

With client_header_buffer_size=1k and large_client_header_buffers=1 8k, tested
X-Pad field values of 512 bytes returned 200; 8,192/12,288/65,536 returned native
400. Field values exclude field name, delimiters, request line and other fields;
they are not total wire-head measurements. A large request line may produce 414.
This differs from Go's sampled 431 behavior and is permitted by D34. Exact mixed-
field and pipelined allowances across proxy rewrites remain integration work;
these samples do not establish a byte-exact common cutoff. The latest proxy peak
was 5,959,680 bytes and changed-IP recovery 1.410 s. Earlier result snapshots remain
in artifacts/day1/nginx-001/ alongside the latest config and logs.

## Fixture tooling: implemented and verified

The Go fixture command generated all 262 artifacts, wrote actual hashes/sizes to
its manifest and independently verified them. The persisted corpus and manifest
occupy 270,635,525 logical bytes, below 320 MiB. The full-size temporary-corpus
test also proved refusal to overwrite, manifest preservation and corruption
detection. A golden digest protects the version-1 deterministic recipe. The
stored baseline was not corrupted. Generation/verifying commands and test logs
are in fixture-generation-001.json and fixture-tests-001/002.json/log.

See [fixture instructions](fixtures.md). This completes the planned day-one
fixture-tooling start; runtime origin/fault injection and repeated application
acceptance are not implemented. Remaining integration checks listed above are
still open, including full-stack working sets and effective header allowances.
