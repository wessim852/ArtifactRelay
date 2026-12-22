# Pre-implementation consistency review

Date: 2026-12-22. Status: policy questions and final approval closed by D37.
Local implementation is authorized, starting with feasibility checks. This
review is document/source analysis, not test evidence; current feasibility
results are tracked in day-one-feasibility.md.
Day-one execution found a mandatory image-budget mismatch and stopped for Q38.
The user approved amendment D38 (4 GiB images/10 GiB project disk); work resumed.
This explicit budget change is not passing runtime evidence for untested components.
The later Grafana startup probe was OOM-killed at 128 MiB and logged a user-lookup
error with its non-native probe UID. Work stopped for Q39; the proposed corrected
probe was authorized by D39 and also OOM-killed with native user/fresh data/external
health client. The user approved D40's 256 MiB Grafana cap/retest; other caps
remain unchanged. The new working set remains to be verified.

## Authority and reconciliations

[design.md](design.md) contains approvals D1–D40 and the historical interview.
Later approvals supersede earlier caveats. The active summary was reconciled:

- Go/API edges are approved; old pending language/HEAD/range wording is history.
- D25 bounds local cache I/O; it does not cancel an executing remote Redis command.
- D32 disables all origin connection reuse, superseding D23's conditional reuse
  allowance. The four-connection ceiling remains; zero idle origin sockets is valid.
- D22 defines shutdown cancellation after a bounded drain, not immediately on SIGTERM.
- D21 permits NGINX inactivity timeouts, not a hard public five-second wall clock.
- D27 permits loopback Grafana access; D24's private-service rule is not a ban
  on that later explicitly approved monitoring UI exception.
- Config agreement is manual under D15; a fingerprint is not consensus or a
  fleet-wide mismatch detector. Cache failure leaves membership unchanged.
- Historical learning handoffs may say Q27 is pending; they are snapshots,
  not the current design authority. Production approval state is in design.md.

No new guarantee is accepted by this review. Open requirements are not silently
relaxed to fit selected libraries.

## Decisions still needing user closure

Resolved on 2026-12-22: **request-head semantics (D34)** now use native bounded
limits with documented per-hop allowances. The original exact wire cutoff is
superseded. Effective boundaries still require day-one verification; this is
an explicit scope clarification, not a passed parser test.

Resolved on 2026-12-22: **fast failures (D35)** explicitly exclude dependency
circuit breakers, cooldowns, rate limiting and negative caching. Protection is
in-flight/deadline/no-retry protection, not attempts/second or connection churn.
NGINX's existing passive gateway failure exclusion remains in scope.

Resolved on 2026-12-22: **harness accounting (D36)** uses one private disposable
512 MiB / 2 CPU load container with 128 clients plus 8 diagnostic sockets;
host orchestration is separate overhead. Campaign totals are reconciled below.

**Final scope/implementation approval (Q37/D37)** was granted on 2026-12-22.
The [consolidated scope](scope-for-approval.md) is authorized for local day-one
feasibility work. A failed mandatory assumption must return for an explicit
decision; a future calendar completion date has not been promised.

## Arithmetic and topology checks

- Core caps: 1,440 MiB and 4 CPU-equivalents. Monitoring adds 384 MiB and 0.75 CPU:
  total 1,824 MiB and 4.75 CPU, leaving 224 MiB below the 2 GiB service ceiling.
  D36's separate load harness brings campaign caps to 2,336 MiB and 6.75 CPU;
  OS/runtime/host controller and unmeasured build tools are additional overhead.
  D40 supersedes the original Grafana cap: current service total is 1,952 MiB
  with 96 MiB remaining below 2 GiB; current campaign total is 2,464 MiB.
- Two gateways allow 8 concurrent origin fetches and 16 gateway Redis sockets
  per node (48 across three nodes), below maxclients 64 before diagnostic clients.
  Idle and active Redis sockets both count. This is not unlimited gateway scaling.
- Redis maxmemory totals 192 MiB, not the 768 MiB sum of Redis container caps.
  The generated corpus payload is below 260 MiB, above the eviction thresholds;
  metadata and uneven assignment further affect usable capacity.
- A fourth live Redis would add 256 MiB: 2,080 MiB total, 32 MiB above the
  service ceiling. D29 already avoids this: simulate 3->4 offline and use
  3->2->3 for live maintenance. Do not quietly launch a fourth live node.
- After D38, disk categories total 8,420 MiB during a harness campaign, leaving
  1,820 MiB within the 10 GiB project allowance (service-only logs yield
  8,410 MiB). The 2 GiB host reserve is additional. Prometheus's 128 MiB
  retained-block threshold is not its 1 GiB working-directory allowance.
- Quotas and thresholds are approved planning limits, not proof of host capacity,
  RSS headroom, disk enforcement or measured performance.

## Acceptance coverage index

Existing detailed cases in design.md remain authoritative. This index connects
later decisions to required evidence; no rows below have been executed.

| Area | Decisions | Required evidence |
| --- | --- | --- |
| Identity/integrity/bounded content | D1–D5, D23, D25 | Correct bytes/digest, empty/missing distinction, exact/oversized/truncated/corrupt values, bounded allocations before payload acceptance |
| Admission/coalescing/cancellation | D6–D10, D25 | Held-capacity rejection, actual overlap, independent client departure, bounded orphan work, reclamation after local termination |
| Connections/framing/API | D11–D13, D18, D23, D33–D34 | Socket/pool counts, no hidden queues/retries, parser/body/route/method cases, bodyless HEAD and direct/proxy behavior; native per-hop head limits/allowances verified |
| Routing/membership | D15–D16, D29 | Canonical fingerprints, order independence, stable identity/endpoint behavior, add/remove properties and planned-stop maintenance |
| Cache recovery/eviction | D14, D17, D19, D25, D35 | One owner operation and at most one origin attempt, best-effort writes, eviction/refill, client-pressure disconnects, bounded script result and repeated fast-failure/recovery behavior without rate-bound claims |
| Proxy/lifecycle | D20–D22, D32 | No request replay, passive transport failure, preserved application errors, drain/forced close, startup validation and recreated-address recovery |
| Security/exposure | D24, D33 | Loopback-only API/approved UI, no published internal services/admin controls, read-only mounts, bounded malformed inputs and no secrets/payload logs |
| Monitoring | D27 | Bounded samples/labels, required signals, pressure/drop/rotation behavior, retention accounting and retrieval with monitoring stopped |
| Resource/stress | D17–D20, D27, D29–D30, D36 | Measured service/harness CPU/RSS/socket/disk peaks, no unexplained accumulating local work or OOM, all three scenario runs and immutable baseline |
| Evidence/performance | D26, D28–D30 | Every run/failure retained, paired cold/warm outcomes verified, latency/throughput/errors/origin counts together, declared quotas and synthetic delays |

Specific observability snapshots cannot prove transient concurrency bounds; use
the harness's direct assertions/counters and explicit barriers. The 32 shared-
retrieval gate may need a component-level held-work test so lower cache/origin
limits do not prevent reaching the intended capacity; no public test hook is
required. Fault controls remain private test tooling.

## Day-one verification, not additional product choices

- Pin supported exact Go/modules/images and check platform support. Verify
  NGINX resolve/passive failure accounting, direct EVAL, Redigo cancellation and
  actual total socket bounds, with no hidden origin/Redis attempts.
- Verify actual request/response parser limits, informational/trailer rejection,
  body non-draining and proxy normalization against the selected versions.
  D34 settles request-head semantics; effective behavior remains unverified.
- Check host RAM/CPU/free disk and effective Compose limits, Redis settings and
  file-descriptor ceilings. Leave unrelated resources untouched.
- Validate memory/storage assumptions under the agreed workloads. If they fail,
  return to an explicit scope/budget decision; do not turn a failed gate into
  merely an interesting benchmark.
- The 84-hour plan is ambitious. Day-3/day-7 exits and day-10 freeze are schedule
  protection, not a reason to label unfinished code or missing evidence complete.

## Source basis and limitations

The repository contained planning documents only during this review. No build,
container, network, dependency, benchmark or fault test was run.

- [Go server source](https://go.dev/src/net/http/server.go): initial read limit
  uses the configured header limit plus a 4,096-byte buffering allowance.
- [NGINX header buffer documentation](https://nginx.org/en/docs/http/ngx_http_core_module.html#large_client_header_buffers): request-line/per-field limits and parser-specific rejection statuses.
- [Go transport documentation](https://pkg.go.dev/net/http#Transport): reused-
  connection retry semantics motivating the already-approved no-reuse policy.

These sources establish why configuration values were not sufficient evidence
for the former exact request-head contract, explicitly superseded by D34.
They do not constitute an executed boundary test
of the eventual pinned software or proof that any proposed replacement works.
