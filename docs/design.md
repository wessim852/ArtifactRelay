# ArtifactRelay design review

Status: consolidated scope approved; local implementation authorized under D37.
Day-one feasibility resumed after D40's 256 MiB Grafana probe passed basic
startup. D38 disk budgets and all other runtime limits remain unchanged.

The supplied project overview is a proposal. Its technology choices and guarantees
are not confirmed merely because they appear in that proposal.

Current approved decisions are summarized as D1–D40 below. The question history
retains earlier proposals and caveats; later explicit approvals supersede stale
historical wording. Remaining consistency-review items are tracked in
[consistency-review.md](consistency-review.md). D37 records implementation approval.

## Confirmed constraints

- One developer, approximately 14 intensive days.
- Prioritize a correct, demonstrable, fault-tolerant distributed caching system
  and genuine distributed systems learning.
- The developer must understand and defend the design in an engineering interview.
- Challenge product and architecture choices; prefer feasible scope over technology count.
- Discuss one question at a time, with alternatives, a recommendation and trade-offs.
- Freeze requirements only after an explicit user decision.
- Do not implement until scope and architecture are sufficiently clarified and approved.

## Confirmed product and architecture decisions

- D1 — MVP artifact boundary: small immutable whole files retrieved through our
  own HTTP API. Focus on distributed caching and failure handling. Confirmed by
  the user on 2026-12-22 (Q1, option A).
- The precise HTTP contract remains unresolved.
- D2 — Artifact identity: SHA-256 digest of the exact file bytes. Demo clients
  receive known digests out of band; naming and discovery are outside the MVP.
  Confirmed by the user on 2026-12-22 (Q2, option A).
- D3 — Origin boundary: one predefined trusted HTTP origin, populated outside
  ArtifactRelay. The MVP is retrieval-only, with no uploads or caller-selected
  origin URLs. Confirmed by the user on 2026-12-22 (Q3, option A).
- D4 — Verify before delivery: buffer the entire artifact in bounded memory and
  verify its SHA-256 digest before sending any artifact body bytes, on cache
  hits and origin fetches. Explicit size and concurrency limits are required;
  concurrency values remain pending; size was resolved by D5.
  Confirmed on 2026-12-22 (Q4, option A).
- D5 — Maximum artifact size: 1 MiB (1,048,576 bytes), enforced on actual
  received bytes even if a declared size is missing or incorrect. Confirmed
  on 2026-12-22 (Q5, option A).
- D6 — Per-gateway admission: at most 32 admitted artifact requests and 4 active
  origin fetches. Reject work requiring an unavailable permit immediately with
  HTTP 503; capacity waiting queues are outside the MVP. Request slots remain
  held through response completion/cancellation, including slow client writes.
  Origin permits cover reading and verification. Confirmed on 2026-12-22
  (Q6, option A). Coalescing waits are a separate pending decision.
- D7 — Per-gateway coalescing: overlapping requests for the same digest share
  one in-flight retrieval and its verified result or failure within a gateway.
  Each waiting client occupies an admission slot. Duplicate fetches across
  gateways are accepted; distributed coordination is outside the MVP.
  Confirmed on 2026-12-22 (Q7, option A).
- D8 — Independent cancellation: each client can stop waiting independently;
  shared work continues until completion, its own deadline or gateway shutdown,
  including when all clients leave. Shared resource usage must remain bounded.
  Origin permits remain held until the underlying work actually ends. Confirmed
  on 2026-12-22 (Q8, option B). Numerical deadlines and a separate bound on shared
  work outside origin fetches remain pending.
- D9 — Deadline profile: each cache operation 100 ms; each origin fetch 2 s;
  each shared retrieval 3 s from creation; each admitted client request 5 s
  through response completion. Operation budgets include connection acquisition
  and I/O; origin includes full body reading and verification. Dependency
  deadlines are capped by the remaining shared deadline. Joining does not reset
  it, and client deadlines do not cancel shared work. Confirmed on 2026-12-22
  (Q9, recommended profile). These are initial budgets, not measured optima.
- D10 — Shared-work admission: at most 32 active shared retrievals per gateway,
  with immediate HTTP 503 for new digests when full. Acquire capacity before
  cache lookup; retain it through actual termination, including cache writes
  and work with no remaining clients. Joining existing work needs a client slot
  but no new shared-work slot. Remove completed coalescing entries; existing
  responders may retain their result. Completed-result caching is outside the
  MVP. Confirmed on 2026-12-22 (Q10, option A).
- D11 — Incoming gateway connections: at most 64 accepted connections per
  gateway, including active and idle connections; 1 s request-header timeout;
  5 s keep-alive idle timeout; HTTP/1.1 only. Enforce in the gateway, with prompt
  closure of excess connections and no application capacity queue. Raw excess
  connections are not guaranteed an HTTP 503 response. Confirmed on 2026-12-22
  (Q11, option A). Kernel backlogs and future proxy limits are not covered.
- D12 — Request framing: the original byte-exact request-head limit was revised
  by D34 to native bounded parser limits with documented allowances. No request bodies: reject
  positive Content-Length or any Transfer-Encoding with 413 and close without
  draining. Absent Content-Length or Content-Length: 0 is permitted without
  Transfer-Encoding. Oversized heads receive 431 where the parser can respond;
  malformed/conflicting framing is rejected by the standard parser. Confirmed
  on 2026-12-22 (Q12, option A and proposed rejection rules).
- D13 — Retrieval HTTP contract: GET /artifacts/{digest}, with exactly 64
  lowercase hexadecimal digest characters; verified whole-file 200 responses
  with application/octet-stream and exact Content-Length. Application errors
  use small JSON stable error codes with no internal/upstream details, using
  the status mapping recorded under Q13. Parser/transport errors may differ in
  format; responses already started cannot be replaced with JSON errors.
  Confirmed on 2026-12-22 (Q13, proposed contract).
- D14 — Cache-aside recovery: the origin is authoritative; cached content is
  replaceable. Per shared retrieval, perform at most one selected-owner read
  and one origin attempt, with no automatic retries. Cache miss, read failure,
  timeout, oversized content or digest mismatch may fall back to origin within
  existing budgets. Cache writes are best effort to the same owner; write
  failure must not fail an already verified retrieval. No alternate-node writes
  or failure-driven ring changes. Never serve corrupt bytes. Confirmed on
  2026-12-22 (Q14, option A and recovery rules).
- D15 — Membership: all gateways load the same versioned startup configuration
  with stable logical node IDs and endpoints. Planned membership changes stop
  all gateways and restart them with the new configuration; planned downtime
  is accepted. No live reload, mixed-version rollout or automatic membership.
  Failed nodes remain members. New owners refill on demand, with no eager data
  migration. Expose/log a configuration fingerprint for deployment checks;
  it is diagnostic, not distributed agreement. Confirmed on 2026-12-22
  (Q15, option A).
- D16 — Routing and validation: consistent-hash ring with 128 equal-weight
  virtual nodes per cache node and one owner per artifact. Use decoded artifact
  digests as positions and standard SHA-256 for virtual-node positions; exact
  encoding, lookup and validation rules are recorded under Q16. Support 1–16
  nodes; validate the entire configuration/ring before accepting traffic without
  requiring node reachability. Canonical routing fingerprints are independent
  of configuration list order. Confirmed on 2026-12-22 (Q16, full contract).

- D17 — Cache backend: independent standalone Redis nodes, each with 64 MiB
  maxmemory, allkeys-lru, no TTL, no persistence and a 256 MiB container memory
  cap. Store one verified binary value per artifact; Redis does not own routing.
  No Redis Cluster, Sentinel, replication or persistent cache volumes. Confirmed
  on 2026-12-22 (Q17, proposed Redis profile). Memory headroom is unmeasured.

- D18 — Gateway resource profile: 256 MiB hard container memory cap; at most
  4 total origin connections and 8 Redis connections per configured node per
  gateway, including idle connections. Share verified buffers across waiters;
  bound reads before oversized allocation. Connections are created on demand;
  no prewarming, pipelining, retries, pool-capacity queues, origin redirects or
  speculative parallel fetches. Pool exhaustion on cache read uses D14 fallback;
  skip cache writes without capacity. Acquisition/I/O obey D9 and cancellation
  must not exceed connection caps. Confirmed on 2026-12-22 (Q18, full profile).

- D19 — Redis-side client profile per node: maxclients 64; aggregate
  maxmemory-clients 32 MiB; normal-client output hard limit 4 MiB with no soft
  timer; query-buffer limit 4 MiB per client; inbound bulk-argument limit 1 MiB.
  Pressure-induced disconnects/rejections follow D14, with no automatic retries
  and no artifact-path client exemption from memory eviction. Exact bytes,
  caveats and verification requirements are recorded under Q19. Confirmed on
  2026-12-22 (Q19, proposed profile).

- D20 — Initial deployment: one-host Docker Compose with 2 gateways, 3 Redis
  shards, 1 fixture origin and 1 NGINX proxy. Core caps total 1,440 MiB and
  4 CPU-equivalents, allocated as recorded under Q20. Application/observability
  container memory caps must sum to at most 2 GiB, leaving 608 MiB after core.
  Host/runtime/build/test overhead is additional. No Kubernetes, multi-host
  deployment or proxy failover. Confirmed on 2026-12-22 (Q20, full envelope).

- D21 — Proxy behavior: Q21's full profile is approved: one worker/256 total
  connection slots, 64 concurrent artifact requests, round robin, 32 active
  connections per gateway plus 4 group idle connections; 1 s frontend headers,
  5 s idle/client-send inactivity, 200 ms upstream connect, 1 s upstream-send
  and 6 s upstream-read inactivity. No retries, proxy caching or disk buffering.
  Passive transport-failure exclusion lasts 2 s; preserve gateway application
  errors. Proxy-local unavailability -> 503; upstream timeout -> 504; terminate
  committed failed transfers. D9's 5 s total is gateway-only, not a public
  end-to-end transfer deadline. Confirmed on 2026-12-22 (Q21, full profile).

- D22 — Gateway lifecycle: Q22's full lifecycle is approved. SIGTERM marks
  not-ready, stops admissions/listening and drains existing work for up to 5 s
  under existing deadlines; then cancel/close remaining work, clean up for up
  to 1 s and exit by 6 s, with 7 s container stop grace. Internal GET /livez
  and /readyz share the existing connection budget but bypass artifact permits;
  readiness depends on initialization/draining, not dependencies/capacity.
  Manual restarts validate config, preserve Redis data and never replay lost
  work. NGINX runtime DNS uses 1 s validity/200 ms timeout for recreated gateway
  addresses. Confirmed on 2026-12-22 (Q22, full lifecycle).

- D23 — Origin HTTP contract: Q23's full proposed contract is approved. One
  configured private HTTP/1.1 origin and canonical digest path; identity encoding,
  no redirects/retries/environment proxy discovery; 200 candidate content, 404
  absence, other statuses rejected. Response head capped at 8 KiB; bounded actual
  body read capped at 1 MiB plus one overflow-detection byte; optional length or
  chunked body. Verify before caching/delivery; existing 2 s total fetch deadline
  applies. Reject unsupported encoding/informational/trailer responses; do not
  consume or relay error bodies. Error mapping and connection-reuse rules are
  recorded under Q23. Confirmed on 2026-12-22 (Q23, proposed contract).

- D24 — Trust model: Q24's trusted single-user local-demo boundary is approved.
  Only NGINX artifact access is published on IPv4 loopback; internal services,
  health and fault controls are not host-published. Use synthetic/public
  non-sensitive fixtures, no TLS/authentication/authorization/multi-tenancy.
  Validate service inputs despite trusted runtime/host/operator assumptions;
  digests do not authorize access or authenticate a publisher. Configuration
  and origin mounts are read-only; no privileged containers, Docker socket or
  host networking; avoid bodies/secrets in logs. No hostile-local-user isolation,
  malicious-service-process tolerance or DDoS guarantee. Confirmed on 2026-12-22
  (Q24, full boundaries).

- D25 — Bounded Redis read: Q25 option A is approved. One fixed read-only Lua
  script per owner-read round trip checks STRLEN before GET, rejects values
  above 1 MiB and distinguishes missing keys from empty strings. Send directly
  without EVALSHA/loading/retry machinery; verify shape, size and digest in the
  gateway. Zero-byte artifacts are verified, cached and served normally; a
  missing empty-digest key still requires origin lookup. The 100 ms deadline
  bounds local waiting/I/O, not cancellation of an already executing remote
  Redis command; this also applies to writes. Confirmed on 2026-12-22
  (Q25, strategy, zero-byte behavior and cancellation boundary).

- D26 — Fixtures/faults: Q26's profile is approved: deterministic synthetic
  corpus of 256 distinct 1 MiB artifacts plus boundary-size files, verified
  out-of-band digest/size manifest, read-only baseline and bounded generation.
  Fixture directory budget is 320 MiB including generation temporaries/manifest;
  baseline payload remains below 260 MiB. Fault responses and protocol fixtures
  are isolated, with no public controls; infrastructure/cache injection uses
  disposable services and records expected versus measured outcomes. Confirmed
  on 2026-12-22 (Q26, full profile and fixture budget).

- D27 — Observability: Q27's full profile is approved. One Prometheus
  (256 MiB, 0.5 CPU) and one provisioned Grafana dashboard (128 MiB, 0.25 CPU);
  full deployment totals 1,824 MiB container-memory caps and 4.75 CPU-equivalents.
  Internal metrics scrape every 5 s with 1 s timeout, at most 2,000 samples per
  target, fixed histogram buckets and bounded labels. No artifact/request/raw
  path labels or added exporter services. Retain metrics for 6 h or 128 MiB of
  TSDB blocks, with a 1 GiB working-directory disk allowance. Rotate logs at
  two 5 MiB files per container, using nonblocking 1 MiB logging buffers;
  pressure may drop logs. Export experiment evidence separately. Monitoring
  loss must not prevent retrieval. Exclude tracing, centralized log search and
  alert delivery. Exact signal, retention and verification rules remain under
  Q27. Confirmed on 2026-12-22 (Q27, full profile).

- D28 — Acceptance policy: approved correctness/failure/resource guarantees are
  mandatory gates under reproducible scenarios. Required performance experiments
  must be executed and analyzed without a predetermined speedup/throughput target.
  Report errors and origin traffic alongside latency and successful throughput;
  missing evidence remains incomplete. Confirmed on 2026-12-22 (Q28, option A).

- D29 — Acceptance execution: Q29's complete workload protocol, three
  repetitions of stateful scenarios/benchmark runs and timing allowances are
  approved. Use explicit overlap barriers, paired cold/warm corpus retrievals,
  30 s scaling measurements after 5 s warm-up, 60 s resource stress and seeded
  routing comparisons; exact cases remain under Q29. Observation tolerance is
  min(250 ms, max(50 ms, 10% of deadline)), without changing runtime deadlines.
  Preserve every run/failure, distinguish invalid runs with evidence, and do
  not substitute sampled gauges for invariant assertions. Confirmed on
  2026-12-22 (Q29, full protocol).

- D30 — Disk/evidence profile: Q30 is approved: 8 GiB overall project disk
  allowance with a separate 2 GiB host free-space reserve. Original category
  allowances total 6,362 MiB (6,372 MiB during campaigns with the D36 harness),
  including a 256 MiB protected benchmark-evidence budget.
  Preserve all campaign repetitions/failures and the latest complete acceptance
  campaign/unresolved failures until explicit archival/deletion. Exploratory
  campaigns older than 14 days are cleanup candidates, not automatically deleted.
  Check space before/during runs; stop rather than overwrite evidence or clean
  unrelated resources. Exact category/ownership rules remain under Q30.
  Confirmed on 2026-12-22 (Q30, disk and retention profile).

- D31 — Delivery plan: 14 focused working days at approximately 6 productive
  hours/day (84 hours), with day-1 feasibility checks, day-3 vertical slice,
  day-7 complete core and feature freeze after day 10. Protect days 11–14 for
  acceptance, measurements, fixes and documentation. Missed milestones trigger
  explicit scope/time replanning; no silent cuts or invented passing evidence.
  Day-by-day exits are in delivery-plan.md. Confirmed on 2026-12-22 (Q31,
  schedule, effort assumption and contingency policy). Implementation still
  requires final scope/architecture approval.

- D32 — Implementation profile: Go and its standard library, Redigo for Redis
  and the Prometheus Go client are approved; strict JSON config and standard
  testing/race/fuzz tooling. Two direct runtime dependencies, with transitive
  dependencies recorded. Use bounded non-waiting Redis pools and direct EVAL;
  no retry helpers or custom HTTP/RESP/crypto implementations. Origin HTTP/1.1
  connections are not reused, preventing net/http's reused-connection GET retry
  path; the four-connection cap still applies. Pin supported exact versions at
  day-one setup and verify actual behavior. Confirmed on 2026-12-22 (Q32, full
  profile including no origin connection reuse). No implementation go-ahead.

- D33 — API edges: Q33's strict whole-file rules are approved: explicit GET
  only, 405/Allow: GET for other artifact methods, bodyless HEAD errors, rejection
  of range/conditional requests and noncanonical/query targets, no automatic
  normalization/redirects, exact lowercase digest validation, and 200/zero length
  for valid empty artifacts. Emit no-store for downstream HTTP caching; the
  digest-keyed Redis application cache remains enabled. Exact error precedence
  and exceptions remain under Q33. Confirmed on 2026-12-22 (Q33, full rules).

- D34 — Request-head limits: native bounded header limits with documented
  per-hop allowances are approved, starting from 8 KiB configuration targets.
  This supersedes D12's exact 8,192-byte wire cutoff and associated exact-boundary
  expectations. Verify effective finite limits, parser rejections and proxy
  rewriting behavior at day one; no custom wire parser or claim that every
  8,193-byte head is rejected. Artifact-body limits/integrity and D23's origin
  response-head contract are unchanged. Confirmed on 2026-12-22 (Q34, option A).

- D35 — Fast failures: no origin/cache circuit breaker, failure cooldown,
  rate limiter or negative cache in the MVP. Each new admitted shared retrieval
  can make one owner read and at most one origin attempt within existing caps;
  completed failures are not retained. Protection is concurrency/deadline/no-
  retry protection only, with no attempt-rate or connection-creation-rate
  guarantee. Existing errors/readiness and NGINX passive gateway exclusion remain
  unchanged. Record repeated fast-failure behavior under the three-run protocol.
  Confirmed on 2026-12-22 (Q35, option A and narrowed protection claim).

- D36 — Harness: one disposable private-network Go load container, limited to
  512 MiB, 2 CPU-equivalents, 128 load clients and 8 diagnostic sockets, with
  no public port, Docker socket or privileges. Host-side project-scoped fault
  orchestration remains separately accounted overhead. Use streamed bounded
  verification and fresh HTTP/1.1 measured requests without retries; test
  keep-alive separately. With the harness, caps total 2,336 MiB / 6.75 CPU;
  campaign logs approximately 100 MiB, disk categories 6,372 MiB, leaving
  1,820 MiB within 8 GiB. Run builds/race/fuzz outside measurement windows;
  report generator bottlenecks and maintain identical comparison settings.
  Confirmed on 2026-12-22 (Q36, limits, client policy and accounting).

- D37 — Final scope/implementation approval: the consolidated scope and remaining
  verification assumptions are approved. Local implementation is authorized,
  starting with day-one feasibility checks. If a mandatory assumption fails,
  stop dependent work and bring the result back for an explicit decision; no
  silent relaxation. No publication/cloud deployment/global cleanup is implied.
  Confirmed by the user on 2026-12-22 (Q37, final approval).

- D38 — Image/disk budget amendment: option A approved by the user's "approve 1"
  on 2026-12-22. Increase image allowance from 2 to 4 GiB and project disk from
  8 to 10 GiB; retain 2 GiB host reserve, all other category allowances and all
  runtime CPU/RAM limits. Campaign categories total 8,420 MiB, leaving 1,820 MiB.
  Resume day-one feasibility; new image fit and monitoring working sets still
  require verification. This explicitly resolves the D30 image-budget failure,
  without treating that failed assumption as a pass.

- D39 — Controlled Grafana retest: the user's "continue" on 2026-12-22 authorizes
  the recommended Q39 option A: use the image-native user and fresh explicitly
  owned disposable data, retaining 128 MiB / 0.25 CPU and the 96 MiB soft Go
  memory target. Correct probe-only resource accounting by issuing health checks
  outside Grafana's cgroup. Do not infer approval of the 256 MiB alternative.
  If the corrected startup fails, stop again; a pass is only basic startup evidence.

- D40 — Grafana RAM amendment: option A approved by the user's "approve" on
  2026-12-22. Raise Grafana from 128 to 256 MiB and authorize an otherwise-
  equivalent native-user startup retest at 0.25 CPU and a 96 MiB soft Go target.
  Service caps total 1,952 MiB, leaving 96 MiB below 2 GiB; campaign caps total
  2,464 MiB. All CPU/disk/other service caps remain unchanged. The new working
  set is not proven until measured, and mandatory failures still stop work.

## Remaining verification assumptions

- Product/architecture policy decisions D1–D36 and final approval D37 are closed.
  The [consolidated scope](scope-for-approval.md) is authorized for local work.
  Day-one evidence and any blocked assumptions are tracked in day-one-feasibility.md.
- Day-one image accounting disproved D30's original 2 GiB image fit. D38 explicitly
  amended that budget; remaining components must fit 4 GiB images/10 GiB project
  disk before the corresponding assumption is called satisfied.
- Grafana startup probe 001 was OOM-killed at 128 MiB and also reported an OS-user
  lookup error under a non-native probe UID. D39 authorizes a controlled corrected
  probe. Probe 002 also OOM-killed with native user 472, fresh data and external
  health checks, without the user-lookup error. D40 explicitly revises the
  Grafana cap to 256 MiB for a controlled retest; no other resource cap changes.
- Exact toolchain/library/image versions, effective native parser/client behavior
  and host feasibility remain day-one verification work, not verified facts.

## Decision sequence

1. Product boundary: opaque whole artifacts, registry integration or chunked files.
2. Artifact identity, origin contract, API and integrity semantics.
3. Resource budgets and deployment/failure model.
4. Placement, membership changes and routing consistency.
5. Cache failure behavior and availability guarantees.
6. Request coalescing, origin protection and overload behavior.
7. Timeouts, cancellation, retries and shutdown.
8. Necessary technologies, observability and the 14-day delivery boundary.
9. Measurable correctness, failure and performance acceptance criteria.
10. Final scope and architecture approval before implementation.

Later questions depend on earlier answers; this sequence may change.

## System guarantees and invariants

- Integrity: no artifact body bytes may be sent until the complete buffered
  artifact has been verified against the requested digest (D4).
- Resource bounds: artifact size is limited to 1 MiB of actual received content
  (D5). Each gateway admits at most 32 artifact requests and performs at most
  4 concurrent origin fetches, with no capacity waiting queue (D6). Across N
  gateways this permits up to 4N origin fetches; it is not a request-rate limit.
  Container memory budgets follow D17/D18/D20/D27. Effective transport-bound
  enforcement remains unverified, with request-head semantics under review.
- Shared work is independently bounded to 32 active retrievals per gateway,
  including work outliving its clients (D10). Completed responses may still
  hold buffers under the separate 32-request bound; these are not RSS limits.
- Cancellation: one client's cancellation must not cancel shared work needed
  by other clients (D8). Client departure must not prematurely release an
  active origin fetch's permit.
- Deadlines follow D9 and stop local waiting/I/O rather than leave abandoned
  local operations. Local capacity is reclaimed after local work terminates;
  D25 explicitly excludes revoking already-issued remote Redis commands.
- Pre-admission protection follows D11 independently of request admission.
  Header reads and keep-alive idle connections have their own deadlines.
- Incoming request framing follows D12 and native bounded head limits follow
  D34. Effective per-hop parser limits/allowances must be verified.
- Membership follows D15; identical valid routing configuration is an operating
  prerequisite, not a condition established by distributed consensus.
- Gateway/proxy failure and lifecycle boundaries follow D21/D22; these do not
  provide host/proxy/origin high availability or transparent request replay.

## Failure behavior

- Cache miss/failure/corruption: D14 origin fallback, subject to capacity and
  deadlines. Overwrite corrupt content only with verified bytes; no separate
  delete or background repair is required.
- Origin fallback: no fetch capacity -> 503; confirmed absence -> 404;
  transport/protocol failure or invalid artifact -> 502; terminal timeout before
  a verified result exists -> 504. Successful verified retrieval remains
  successful despite a failed/timed-out best-effort cache write; skip writes
  without remaining budget.
- Overlapping requests and cancellation: D7/D8. Overload: D6/D10/D11.
- Combined selected-cache and origin failure has no success guarantee.
- Gateway loss/shutdown follows D21/D22; detailed origin handling follows D23.
  Configuration agreement remains an operator prerequisite under D15, with no
  automatic drift prevention. Repeated fast failures follow D35; in-flight caps
  are not rate limits, and subsequent requests may attempt a failed origin again.

## Scope exclusions

The following exclusions remain in force after final scope approval.
Registry compatibility and chunking/reconstruction are excluded from this MVP
by D1.
Naming, discovery and a separate artifact identity/metadata mapping service are
excluded by D2.
Uploads, publication workflows and caller-selected origin URLs are excluded by D3.
Application queues waiting for admission or origin-fetch capacity are excluded
by D6. Admitted requests may wait on shared work under D7.
Distributed request coordination, including cross-gateway leases/locks, is
excluded by D7.
Completed-result caching inside gateways is excluded by D10.
HTTP/2 support is excluded by D11.
Request bodies are excluded by D12.
Automatic retrieval retries, alternate cache-node fallback and failure-driven
ring changes are excluded by D14. Library defaults must honor the retry policy.
Live membership reload, automatic membership, zero-downtime resizing and eager
cache migration are excluded by D15.
Kubernetes/multi-host deployment and proxy failover are excluded by D20;
TLS/authentication/multi-tenancy by D24; tracing, centralized log search, alert
delivery and added exporter services by D27; custom HTTP/RESP/crypto
implementations by D32. API feature exclusions follow D33.
Origin/cache circuit breakers, failure cooldowns, rate limiting and negative
caching are excluded by D35. NGINX passive gateway failure exclusion is retained.

## Acceptance criteria

- D4-derived criterion: inject incorrect bytes into the cache and origin;
  neither may be delivered as artifact body bytes. Recovery follows D14 and
  error mapping follows D13. This criterion is specified, not tested.
- D5-derived criterion: reject oversized content, including responses with no
  declared length or an incorrect declared length, without delivering artifact
  body bytes or allowing an unbounded read. Cache-client allocation behavior
  must also be checked. This criterion is specified, not tested.
- D6-derived criteria: hold 32 admitted requests open and verify that another
  artifact request receives 503 without waiting for capacity. Hold 4 distinct
  origin fetches open and verify that a request requiring a fifth receives 503;
  verify capacity is released after completion/failure/cancellation. Cache hits
  must not require origin permits. These criteria are specified, not tested.
- D7-derived criterion: synchronize overlapping requests for one cold digest
  within a gateway and verify one shared origin fetch and a shared verified
  result or failure. Across gateways, duplicate fetches are permitted. This
  criterion is specified, not tested.
- D8-derived criteria: cancel the initiating client while another waits and
  verify the remaining client can succeed; cancel all clients and verify shared
  work remains bounded and ends by completion, its deadline or shutdown. Check
  permits are retained until actual work termination and then reclaimed. These
  criteria are specified, not tested.
- D9-derived criteria: inject stalled cache operations, stalled origin headers
  and stalled origin bodies; verify the relevant deadlines terminate local I/O
  and release local permits after termination. Per D25, this does not prove
  cancellation of a Redis command already executing remotely. Verify joining
  does not extend a shared deadline and slow
  response writes end within the client budget, allowing scheduling tolerance
  to be defined by the test harness. These criteria are specified, not tested.
- D10-derived criteria: hold 32 distinct shared retrievals active after their
  initiating clients disconnect; verify a new digest receives immediate 503,
  an admitted caller can still join existing work, and capacity returns only
  after work terminates. Verify completed coalescing entries are removed. These
  criteria are specified, not tested.
- D11-derived criteria: fill the 64-connection budget with active/idle/header-read
  connections and verify excess connections are closed promptly; verify stalled
  header reads and idle keep-alives expire and release capacity. Verify HTTP/2
  is not enabled. These criteria are specified, not tested.
- D12/D34-derived criteria: establish native request-head acceptance/rejection
  boundaries and finite allowances at each hop, rather than assert a byte-exact
  8,192-byte wire cutoff. Exercise
  positive/zero/absent Content-Length; Transfer-Encoding; conflicting framing;
  and a body sender that stalls. Verify rejection without draining or starting
  retrieval work, allowing parser-level rejection to take precedence over
  application errors. These criteria are specified, not tested.
- Later-decision acceptance coverage is indexed in consistency-review.md. The
  detailed scenarios/repetitions/tolerances follow D28/D29. No criterion is
  implemented or passed merely because it appears in these documents.

## Decision history

Q1: What is the MVP's artifact and client boundary?

- A: A controlled collection of small immutable opaque files, fetched whole through
  a project-specific HTTP API by scripts or a demo client.
- B: Compatibility with an existing package or artifact ecosystem.
- C: Large files split into independently cached chunks and reconstructed by clients.

Recommendation: A, to keep the 14-day effort focused on distributed cache behavior.
Decision: A, confirmed by the user on 2026-12-22.

Q2: How does a client identify an immutable artifact?

- A: The SHA-256 digest of its exact bytes is its public identifier; clients
  obtain identifiers out of band. No naming/catalog service in the MVP.
- B: A human-readable name and version identify it, with a trusted manifest
  mapping that pair to the expected digest.
- C: An opaque ID identifies it, with separate trusted metadata specifying the
  expected digest.

Recommendation: A, to avoid a second identity mapping and its consistency rules.
Decision: A, confirmed by the user on 2026-12-22. Digest syntax, endpoint details,
origin provisioning remain unresolved. Verification timing was resolved by D4.

Q3: What is the origin and publication boundary?

- A: One predefined trusted HTTP origin, populated with immutable demo files
  outside ArtifactRelay. ArtifactRelay provides retrieval only, without uploads
  or caller-selected origin URLs.
- B: ArtifactRelay accepts uploads and publishes artifacts to an origin.
- C: Clients select among multiple origins or supply source URLs.

Recommendation: A, keeping publication and origin selection outside the MVP.
Decision: A, confirmed by the user on 2026-12-22. Origin HTTP details, missing-artifact behavior, deployment
exposure and origin authentication remain separate decisions.

Q4: When must integrity verification finish relative to sending artifact bytes?

- A: Buffer the whole artifact in bounded memory and verify its digest before
  sending any artifact body bytes, on both cache hits and origin retrievals.
- B: Stream bytes while hashing; a mismatch can only be detected after bytes
  have already reached the client, which must discard the response.
- C: Spool to a temporary file, verify it, then send it; this adds disk lifecycle
  and capacity management.

Recommendation: A for small whole files. It requires an explicit artifact size
limit and bounds on simultaneous retrievals and retained response buffers.
Decision: A, confirmed by the user on 2026-12-22. Corrupt-cache recovery, error statuses and resource budgets
will be settled separately.

Q5: What is the maximum supported artifact size?

- A: 1 MiB (1,048,576 bytes).
- B: 8 MiB (8,388,608 bytes).
- C: 64 MiB (67,108,864 bytes).

Recommendation: A for the small-file demo. Larger values increase per-transfer
buffering and verification work without adding a new distributed systems concept.
Decision: A, confirmed by the user on 2026-12-22, including enforcement on actual
received bytes. Cache-client allocation behavior still needs validation.

Q6: What per-gateway concurrency and admission policy should the MVP use?

- A: At most 32 admitted artifact requests and 4 active origin fetches; no
  application waiting queue for either permit. Reject excess work with HTTP 503.
- B: The same active limits, plus a bounded waiting queue with its own deadline
  and capacity, whose values would need a subsequent decision.
- C: At most 128 admitted artifact requests and 16 active origin fetches, with
  immediate rejection rather than an application waiting queue.

Recommendation: A as the initial demo budget. A request holds its admission slot
through cache lookup, any coalescing wait, and response completion/cancellation,
including slow client writes. An origin permit covers a complete fetch through
bounded reading and verification. A request needing a new fetch fails with 503
if no origin permit is available; an existing shared fetch does not require
another origin permit if coalescing is adopted later.

Decision: A, confirmed by the user on 2026-12-22. These are process-local limits: N gateways permit up to 4N
active origin fetches under A, not a fixed cluster-wide cap or request-rate cap.
They are not a process-memory ceiling; client-library buffers, copies, transport
resources and background work must also be bounded or measured. Connection
limits, deadlines, cancellation and coalescing lifecycle remain unresolved.

Q7: Should overlapping requests for the same digest share work within a gateway?

- A: Coalesce within each gateway. Admitted requests for the same digest join
  one in-flight retrieval and share its verified result or failure. Waiting
  requests retain admission slots; they do not queue for new origin capacity.
- B: No coalescing; every admitted request independently reads cache/fetches
  origin, subject to D6.
- C: Coordinate coalescing across gateways with distributed leases/locks.

Recommendation: A. It reduces duplicate work without coordination infrastructure.
It cannot promise one fetch across the deployment: two gateways missing the same
digest can each fetch it. The intended guarantee concerns overlapping retrievals
within one process, not exactly-once retrieval over time or across failures.
Decision: A, confirmed by the user on 2026-12-22. Shared-fetch cancellation was
resolved by D8; result retention and retry behavior remain separate decisions.

Q8: What cancels a shared retrieval when clients disconnect or time out?

- A: The initiating client's cancellation cancels shared work for every waiter.
- B: Each client may stop waiting independently. Shared work has its own finite
  deadline and is canceled on gateway shutdown; it may finish even if all clients
  leave. Origin work continues to hold its origin permit until it actually ends.
- C: Independent client cancellation plus cancellation of shared work when the
  last waiter leaves, using waiter tracking and race-safe work replacement.

Recommendation: B for the MVP: a predictable independent lifetime without
reference-counted cancellation races. It accepts bounded work after clients
leave. No origin permit may be released merely because a waiter disconnects.
Decision: B, confirmed by the user on 2026-12-22. Numeric deadlines and resource bounds for shared work outside
the origin-fetch phase, including cache operations and result retention, still
need resolution. D6's 32 client slots alone do not bound detached shared work.

Q9: Which deadline budget should the local MVP start with?

Recommended profile:

- Each cache operation: 100 ms total, including connection acquisition and I/O.
- Each origin fetch: 2 s total, including connection acquisition, connection,
  headers and the full bounded body read and verification.
- Shared retrieval: 3 s from creation, covering cache access, origin work,
  verification and any cache write. Joining clients do not reset this clock.
- Each admitted client request: 5 s from admission through response completion,
  including waiting and slow client writes. Earlier client cancellation wins
  for that caller only.

Dependency operations use the smaller of their own budget and the remaining
shared-work budget. Client deadlines do not become shared-work deadlines.
Deadline expiry must stop actual I/O and release resources after termination;
it is not merely a timeout while work continues in the background. A deadline
after response delivery has started can terminate the transfer, not replace
already-sent HTTP status/body bytes.

Alternatives: a tighter profile (50 ms cache / 750 ms origin / 1 s shared /
2 s client) detects failures sooner but is more sensitive to local scheduling;
a generous profile (250 ms / 8 s / 10 s / 15 s) tolerates slow responses but
holds scarce capacity longer.

Decision: recommended profile confirmed by the user on 2026-12-22. These are
initial demo values, not measured optimal values.
Pre-admission HTTP transport limits, shutdown grace, retry policy, timeout HTTP
statuses and independent shared-work concurrency bounds remain unresolved.

Q10: What bounds independent shared retrievals within each gateway?

- A: At most 32 active shared retrievals (one per digest), with immediate 503
  when a new digest needs a slot and none is available.
- B: At most 8, with the same immediate rejection policy; lower resource use
  but more rejections during distinct-key cache traffic.
- C: A byte-weighted admission budget; more flexible for mixed file sizes but
  requires accounting for unknown sizes before reading and separate limits on
  tiny/empty-file work.

Recommendation: A. Acquire a shared-work slot before cache lookup or origin work;
hold it until the shared retrieval actually terminates, including cache writes,
even after all clients leave. Existing work may be joined without another
shared-work slot, provided a client admission slot is available. The 4-origin
limit remains independent; no waiting queue is added.

Completed entries are removed from the coalescing registry; existing clients
may retain the verified result only while delivering their responses. There is
no extra completed-result cache in the gateway. This keeps active work bounded
without tying it to the initiating client's lifetime.

Decision: A, confirmed by the user on 2026-12-22. A permits up to 32 active shared retrievals plus buffers held
by up to 32 admitted client requests. This does not imply a 32 MiB RSS ceiling;
copies, library allocations and transport overhead still need measurement and
bounds. It also does not cap accepted connections before request admission.

Q11: What bounds incoming gateway connections before request admission?

- A: Enforce bounds in each gateway: at most 64 accepted inbound connections,
  including idle connections and those reading headers; a 1 s request-header
  read deadline; a 5 s keep-alive idle timeout; HTTP/1.1 only for the MVP.
  Excess connections are promptly closed rather than put in an application
  capacity queue. A parseable admitted HTTP request can receive the specified
  503, but an excess raw connection is not guaranteed an HTTP response.
- B: Enforce connection bounds only in a front proxy, with direct gateway
  access prohibited. This makes protection depend on topology and the proxy.
- C: Enforce both gateway and front-proxy bounds now; stronger deployment-level
  coverage, but introduces proxy configuration before its necessity is settled.

Recommendation: A, retaining protection when a gateway is exercised directly.
The 64-connection cap is distinct from the 32-request cap; idle clients can
consume connection capacity. HTTP/1.1 avoids multiplexed streams requiring an
additional pre-admission stream budget. Client request deadlines still start
at admission; header and idle timeouts cover their own earlier/idle phases.

Decision: A and recommended values confirmed by the user on 2026-12-22.
These bounds apply to gateway inbound accepted connections,
not kernel TCP backlogs, outbound pools or future proxy connections. Header
size/request-body limits, deployment exposure, TLS and any front-proxy limits
remain unresolved. This is local resource protection, not a DDoS guarantee.

Q12: What request-header and request-body limits should retrieval use?

- A: An 8 KiB (8,192-byte) total request-head budget, including the request
  line, headers and delimiters; zero request-body bytes supported.
- B: A 32 KiB request-head budget and the same bodyless retrieval contract;
  more room for metadata but a larger per-connection parsing budget.
- C: An 8 KiB request-head budget plus a bounded request body; this adds a
  body-read deadline and parsing rules without a current retrieval use case.

Recommendation: A. Reject oversized request heads with 431 where the parser can
respond. Reject requests declaring a nonempty body (Content-Length greater than
zero) or any Transfer-Encoding with 413 and close the connection without draining
the body. An absent Content-Length or Content-Length: 0 is acceptable when there
is no Transfer-Encoding. Malformed or conflicting framing must be rejected by
the HTTP parser, not interpreted by a custom permissive parser.

Decision: A and proposed rejection rules confirmed by the user on 2026-12-22.
The size budget must be checked against effective HTTP-server
behavior, including any built-in allowance; a configured knob alone is not proof
of enforcement. Bodylessness refers to HTTP framing, not an ability to determine
whether arbitrary later TCP bytes were intended as an undeclared body. Full API
methods/routes and HTTP error mapping remain separate decisions.

Q13: What is the client-facing retrieval HTTP contract?

Recommended contract:

- GET /artifacts/{digest}, where digest is exactly 64 lowercase hexadecimal
  characters representing SHA-256. No filename, origin URL or lookup metadata.
- Success: 200, Content-Type: application/octet-stream, Content-Length equal
  to the verified artifact size, and the complete artifact body.
- Application errors: small JSON bodies of the form {"error":"stable_code"},
  with Content-Type: application/json, no upstream body, internal address or
  stack trace. Parser/transport failures need not use this JSON envelope.

| Status | Meaning / example error code |
| --- | --- |
| 400 | Invalid digest: invalid_digest |
| 404 | Unknown route: route_not_found; origin confirms absence: artifact_not_found |
| 405 | Unsupported method on retrieval route: method_not_allowed; Allow: GET |
| 413 | Request body declared: request_body_not_allowed, per D12 |
| 431 | Request head too large, per D12; parser response may differ in format |
| 503 | Client/shared/origin capacity exhausted: overloaded |
| 502 | Terminal origin transport/protocol error: origin_failure; corrupt or oversized origin artifact: origin_invalid_artifact |
| 504 | Terminal upstream/shared retrieval timeout: retrieval_timeout |
| 500 | Unexpected gateway failure: internal_error |

Cache misses are internal, not client-facing 404s. Cache failure/corruption
recovery is not decided by this table; a recovered failure may still yield 200.
No success body is sent before verification. Once response bytes have started,
a client deadline or disconnect terminates the connection/transfer rather than
replacing the status with a JSON error. A disconnected caller has no guaranteed
HTTP response. Parser safety checks precede application routing/status mapping.

Alternatives: a named/versioned API (conflicts with D2's scope) or separate
cache-inspection/job/status endpoints (adds client workflow and surface area).
Recommendation: the single synchronous retrieval endpoint above. Operational
health/metrics endpoints will be considered separately with observability;
HEAD, ranges, conditional requests and retry policy are not yet specified.
Decision: proposed contract confirmed by the user on 2026-12-22.

Q14: How should a retrieval recover from cache failure or corruption?

- A: Cache-aside with origin fallback. Read only the selected owner; a miss,
  connection error, timeout, oversized value or digest mismatch leads to one
  bounded origin fetch. Verify origin bytes, return success and attempt a
  best-effort write to the same owner within remaining work/dependency budgets.
  No alternate cache node, failure-driven ring change or cache replication.
- B: Try another cache node before origin. Without replicas it usually also
  misses; storing fallback copies adds placement and rejoining-node semantics.
- C: Fail the request when its cache owner fails, even if origin is available.
  Simpler dependency semantics, but cache failure directly causes unavailability.

Recommendation: A. Origin is authoritative and cached data is replaceable.
Cache write failure/timeout does not turn an already verified retrieval into
failure; skip the write if there is no remaining budget. A corrupt cached value
is never served and may be overwritten only with verified origin bytes. No
separate delete or background repair job is required for the MVP.

If origin fallback cannot succeed: no origin capacity -> 503; origin confirms
absence -> 404; origin transport/protocol failure or invalid bytes -> 502;
terminal origin/shared timeout before a verified result exists -> 504. Never
return corrupt cached bytes as a fallback. No automatic retry within the same
shared retrieval: at most one owner read and one origin attempt. Any cache
client/HTTP-library automatic retries must respect this policy.

Decision: A and recovery rules confirmed by the user on 2026-12-22.
This tolerates cache loss only while origin is usable and
capacity/deadlines permit retrieval. It does not promise success during combined
cache and origin failure. Replica policy, circuit breaking and membership changes
must not be inferred from this proposal; they will be discussed separately.

Q15: How should gateways receive cache membership and apply planned changes?

- A: One versioned configuration shared by all gateways, loaded at startup.
  It lists stable logical node IDs and endpoints. Planned membership changes
  use a maintenance stop of all gateways, then restart them with the same new
  configuration; no live reload or supported mixed-version rollout.
- B: Live configuration reload with an explicit transition protocol. Requires
  rules for gateways on different routing versions, warming and rollout failure.
- C: Automatic membership discovery and reconfiguration. Adds a control plane,
  failure interpretation and agreement requirements beyond D14's fixed ring.

Recommendation: A for the 14-day MVP. A crashed node stays a member; reads time
out/fail and use D14 fallback. A restarted node keeps its identity. Adding or
removing members is a separate operator action, not failure detection. Cache
contents may remain in place, but newly assigned owners may miss and refill;
no eager migration is implied. Membership experiments can compare mappings and
cold-cache behavior before/after the maintenance change.

Expose/log a routing configuration fingerprint for deployment verification;
this is diagnostic, not distributed agreement. Validate configuration locally
before serving. Canonical fingerprint inputs, startup validation and the hash
ring algorithm remain subsequent decisions.

Decision: A, including planned downtime, confirmed by the user on 2026-12-22.
A explicitly permits planned downtime; it does not guarantee
zero-downtime resizing or automatic detection/prevention of configuration drift.

Q16: What routing algorithm and startup validation should be used?

Recommended routing contract:

- A consistent-hash ring with 128 virtual nodes per physical cache node,
  equal weights, and one owner per artifact. Implement ring construction and
  lookup; reuse the standard SHA-256 implementation.
- Treat the decoded 32-byte artifact digest as the artifact's ring position.
- Virtual-node positions are SHA-256 of UTF-8 `node:<node-id>:<index>`, with
  decimal indices 0 through 127 and node IDs restricted to lowercase ASCII
  letters/digits/underscore/hyphen, 1 through 32 characters.
- Sort 32-byte positions lexicographically as unsigned bytes; select the first
  position greater than or equal to the artifact position, wrapping to the
  first point. Node endpoints and configuration list order do not affect point
  positions. Reject duplicate ring positions rather than allow ambiguous ties.
- Keep 128 fixed in the MVP, not a per-node tuning option. Weighted placement,
  replicas and dynamic load-aware routing are outside this proposed contract.

Recommended startup validation:

- Reject malformed configuration, unknown fields, missing/unsupported schema
  or algorithm versions, and missing/nonpositive membership versions.
- Require 1 to 16 cache nodes, unique valid IDs, and unique explicit host:port
  endpoints with nonempty hosts and numeric ports from 1 through 65535. Textual
  endpoint uniqueness cannot establish that different DNS names are different
  physical nodes; deployment must preserve independent-node assumptions.
- Reject invalid/nonpositive resource limits and deadline values; validate
  the current origin setting under its eventual origin URL contract.
- Build and validate the complete ring before accepting requests. Do not require
  every cache node to be reachable at startup: unavailable members must remain
  compatible with D14 fallback, rather than silently disappearing from the ring.
- Fingerprint a canonical representation containing schema/algorithm versions,
  membership version, the fixed virtual-node count, and node IDs/endpoints sorted
  by ID. Same config reordered -> same fingerprint; endpoint or version change
  -> different fingerprint. Endpoint changes alone preserve ring positions.

Alternatives: rendezvous hashing (less ring machinery, but changes the intended
consistent-hash-ring learning exercise) or modulo hashing (simple baseline,
but broader remapping on membership changes). Neither is inherently invalid;
the ring is recommended for the stated placement/remapping learning goals.

Decision: full contract, including 128 virtual nodes and 16-node cap, confirmed
by the user on 2026-12-22. These are demo bounds, not experimentally tuned values.
Distribution, determinism and add/remove
remapping require measured acceptance tests; virtual nodes do not guarantee
equal byte usage or solve hot keys. Config format and backend/origin specifics
remain unresolved.

Q17: What cache backend, memory budget and eviction policy should the MVP use?

- A: Independent standalone Redis instances, with gateway-owned sharding;
  64 MiB maxmemory per node, allkeys-lru eviction, no TTL, and a proposed
  256 MiB container memory limit per node as an outer resource bound.
- B: Custom in-memory HTTP cache services; directly teaches storage/eviction
  implementation but adds another service codebase and failure surface.
- C: Disk-backed cache services; larger capacity but adds disk lifecycle,
  capacity management and crash-recovery concerns.

Recommendation: A. Store one binary string per artifact, keyed by
artifact:<lowercase-digest>, using an atomic whole-value write after verification.
Disable RDB snapshots and AOF persistence; no persistent cache volumes, Redis
Cluster, Sentinel or replication. Restarts may empty a node, which recovers
through D14; Redis does not own membership or placement.

No TTL is needed for immutable byte identity; eviction reclaims capacity under
pressure. This implies no time-based deletion, revocation or guaranteed retention.
allkeys-lru is approximate, not exact LRU, and cannot guarantee scan resistance
or fair capacity across shards. LFU is an alternative if measured reuse patterns
justify it; noeviction is another policy but rejects cache writes when full.

Redis maxmemory is an eviction threshold, not a strict RSS or artifact-payload
capacity ceiling. Keys, allocator overhead and buffers consume memory; a 64 MiB
setting does not promise sixty-four 1 MiB artifacts. The proposed 256 MiB
container cap provides headroom but is not experimentally sized or an OOM
prevention guarantee. Exceeding it can kill the node and invokes D14 fallback.
Gateway memory, outbound connection pools, Redis client/output buffers and a
whole-deployment budget still require separate decisions/validation.

References consulted: https://redis.io/docs/latest/develop/reference/eviction/
and https://redis.io/faq/doc/1jbxid5qq7/ .
Decision: Redis profile confirmed by the user on 2026-12-22.
Redis version/image pinning and client selection are deferred
until the architecture is approved; no services have been started.

Q18: What gateway memory and outbound-connection budget should the MVP use?

Recommended profile:

- A 256 MiB hard container memory cap per gateway. It is a containment limit,
  not proof of sufficient memory or graceful behavior at exhaustion. Existing
  1 MiB artifact, 32 client-request and 32 shared-work limits remain mandatory.
- Share immutable verified artifact buffers among coalesced callers; do not
  copy one full payload per waiter or retain completed results in a gateway
  cache. Bound read buffers before consuming oversized origin/cache values;
  checking size only after a large allocation is insufficient.
- At most 4 total origin connections per gateway, including idle connections,
  to the one configured origin. No prewarming, redirects to other origins or
  parallel hedged requests; existing origin permits prevent capacity queues.
- At most 8 Redis connections per configured node per gateway, including idle
  connections, created on demand with no minimum idle/prewarming requirement.
  At the 16-node membership cap this permits up to 128 Redis connections per
  gateway. No pipelining, automatic retries or pool-capacity waiting queues.
- If a cache read cannot immediately obtain a pool slot, treat it as a cache
  failure and apply D14; a cache write without a slot is skipped. Connections
  remain counted until the operation/connection actually ends or becomes idle;
  cancellation must not create replacement connections outside these caps.
- Pool acquisition/dial/read/write time is included in D9 deadlines. Failed
  connections are closed/discarded; outbound sockets need not stay open after
  the configured operation deadline or gateway shutdown.

Alternatives: 128 MiB per gateway with the same connection limits (tighter host
budget, greater risk that library buffers/copies exhaust it) or 512 MiB with the
same limits (more headroom, larger local deployment). Larger Redis pools reduce
pool-exhaustion fallback under hot-shard traffic but retain more sockets/buffers.

Decision: profile and proposed rules confirmed by the user on 2026-12-22.
A 256 MiB budget must be tested under distinct-key maximum-size
requests, slow consumers, disconnect churn and dependency failure. It is not a
claim that 32 shared slots imply 32 MiB RSS. Redis-client bounded-read behavior,
outbound response-head limits, Redis-side client/output-buffer limits and full
deployment resource limits remain unresolved. The cached-value read strategy
must preserve D14's single read while preventing oversized-value allocations.

Q19: What Redis-side client/buffer profile should each node use?

Recommended profile (explicit bytes in eventual configuration):

| Setting | Proposed value |
| --- | --- |
| maxclients | 64 connections per Redis node, across gateways and diagnostic clients |
| maxmemory-clients | 32 MiB (33,554,432 bytes) aggregate client-memory eviction threshold |
| client-output-buffer-limit normal | 4 MiB hard limit; soft limit disabled |
| client-query-buffer-limit | 4 MiB (4,194,304 bytes) per client |
| proto-max-bulk-len | 1 MiB (1,048,576 bytes) per inbound bulk argument |

Recommendation rationale: leave overhead above one legitimate 1 MiB artifact
reply/write, prevent an individual slow reader retaining arbitrary output, and
bound aggregate client pressure without introducing another soft-limit timer.
The existing 100 ms gateway cache-operation deadline remains in force.

Redis may disconnect clients at output/query limits or under aggregate client
pressure, and may reject excess connections. Treat those events as ordinary
cache read/write failures under D14, with no automatic retries. No artifact-path
connection is exempted from client-memory eviction. Gateway admission limits
still apply when reconnecting on a later independent request.

These are enforcement/eviction thresholds, not a synchronous reservation system
or exact RSS ceiling; retain D17's 256 MiB container cap. The bulk-argument limit
does not prove stored values are at most 1 MiB: commands/admin fault injection
can create larger values. Gateway bounded-read protection remains necessary.
Redis's configured/effective maxclients and supported settings must be verified
on the eventual pinned version, including host file-descriptor constraints.

Alternatives: tighter aggregate/output thresholds (16 MiB / 2 MiB) reduce client
memory but risk more disconnections during legitimate concurrent 1 MiB traffic;
default unlimited normal-client output/disabled aggregate eviction avoids these
disconnects but provides weaker resource protection.

Decision: profile confirmed by the user on 2026-12-22.
Each node's connection budget must accommodate 8 times the
gateway count plus monitoring/test connections; it does not support unlimited
gateway scaling. The initial deployment topology/count and remaining operational
headroom must be agreed separately. No buffer-pressure tests have been run.

Sources: https://redis.io/docs/latest/develop/reference/clients/ and the official
Redis 7.4 reference configuration at
https://raw.githubusercontent.com/redis/redis/7.4/redis.conf . The latter documents
configurable query-buffer and bulk-argument limits; the overview client-handling
page's claim that query-buffer size is non-configurable is inconsistent with it.

Q20: What initial topology and runtime resource envelope should the local MVP use?

Recommended topology: one Docker Compose deployment on one host, containing
2 gateways, 3 independent Redis nodes, 1 fixture HTTP origin and 1 NGINX front
proxy. Clients enter through the proxy; Redis and origin stay on private
container networking. Direct gateway tests run within that network. No
Kubernetes, multi-host deployment or proxy failover in the MVP.

| Core component | Count | Memory cap each | CPU quota each |
| --- | --- | --- | --- |
| Gateway | 2 | 256 MiB | 1 CPU |
| Redis | 3 | 256 MiB | 0.5 CPU |
| Fixture origin | 1 | 128 MiB | 0.25 CPU |
| NGINX | 1 | 32 MiB | 0.25 CPU |
| Core total | 7 | 1,440 MiB | 4 CPUs |

Use a 2 GiB ceiling on the sum of deployed application/observability container
memory caps: the core leaves 608 MiB for any monitoring services approved later.
The core CPU quotas sum to 4 CPU-equivalents; any future monitoring CPU budget
must be stated separately. Quotas bound use, not reserve dedicated host CPUs.
The host OS, container engine, image/build caches and load/fault-test tools are
outside these runtime totals; disk/fixture/log-retention limits remain pending.

Under this topology: at most 8 concurrent origin fetches across gateways and
16 gateway Redis connections per node (48 total), leaving connection-count
headroom below each node's 64-client cap. No more than 192 MiB of configured
Redis maxmemory across nodes; usable artifact capacity is smaller/variable.

Rationale: two gateways expose independent coalescing and process-failure
behavior; three shards enable meaningful placement and loss experiments;
NGINX provides a stable client address and balances requests without a custom
load balancer. Proxy limits/timeouts/failure detection must be decided next;
no automatic upstream retries are implied. A gateway dying can fail its active
requests, while later requests may use the survivor under a subsequent proxy
policy. Origin, proxy and host remain single points of failure.

Alternatives: 1 gateway/3 shards is leaner but cannot demonstrate gateway
failover or cross-gateway duplicate work; multi-host deployment better exercises
machine/network failures but adds operations beyond the local 14-day target.

Decision: topology and resource envelope confirmed by the user on 2026-12-22.
These are approved caps, not measured working-set needs or
performance guarantees. Benchmark reports must disclose quotas, host contention
and the doubled admission/origin capacity when comparing one versus two gateways.
No container, host-capacity or resource-enforcement checks have been run.

Q21: What proxy limits, timeouts and gateway failure policy should NGINX use?

Recommended profile:

- One worker with 256 worker_connections, counting both frontend and upstream
  connections; effective OS descriptor limits must support this configuration.
- A global limit of 64 concurrently processed artifact requests, with immediate
  503 on excess and no capacity queue. NGINX limit_conn counts requests only
  after full headers are read, so this is not a raw frontend connection cap.
  Incomplete-header/idle sockets remain bounded by worker connections/timeouts.
- HTTP/1.1 on both hops, equal-weight round robin; at most 32 active upstream
  connections per gateway and 4 cached idle upstream connections across the
  group. Idle connections count separately from the active upstream cap, but
  remain below each gateway's 64-connection cap in this single-proxy topology.
- Frontend request-header timeout 1 s and keep-alive idle timeout 5 s.
- Upstream connect timeout 200 ms; upstream send inactivity timeout 1 s;
  upstream read inactivity timeout 6 s; frontend send inactivity timeout 5 s.
- No upstream retries (proxy_next_upstream off), proxy cache, response/request
  disk buffering or response transformation/compression. Stream verified
  gateway responses with response buffering disabled and small bounded buffers.
  Client disconnect closes its upstream request; D8 still governs shared work.
- Reject body-bearing requests at the proxy before forwarding, checking original
  framing as well as gateway validation, so normalization cannot hide a forbidden
  Transfer-Encoding. Keep parser/header handling bounded; edge/gateway 8 KiB
  contract compatibility must be validated including proxy-added headers.
- Passive gateway failure detection: one connection/I/O/protocol failure marks
  a peer unavailable for 2 s; subsequent requests use eligible peers. Recovery
  is tested by a later real request, not an active health-check service. Gateway
  application statuses such as 502/503/504 do not themselves evict the peer.
- A failed request is not replayed on the survivor. Before response commitment,
  proxy-local no-capacity/no-peer/connect/protocol failures return 503 with
  error proxy_unavailable; proxy upstream timeouts return 504 with proxy_timeout.
  Preserve gateway-generated statuses/JSON. After commitment, terminate the
  transfer rather than replacing its status. Pre-header transport failures
  need not produce a JSON response.

Important deadline distinction: D9's 5 s request budget applies to the gateway
hop. NGINX read/send timers are inactivity timers, not a hard public end-to-end
deadline. Proxy/kernel buffers can retain verified bytes after a gateway finishes;
a slow trickling client can therefore take longer than 5 s. Count/resource limits
still apply. No hard public wall-clock transfer deadline is promised by this
profile; demo/load clients should set their own total request deadlines.

Alternatives: retry once on another gateway (hides some failures, but can duplicate
origin work after ambiguous failure) or add active probing/readiness integration
(faster independent detection, additional configuration and lifecycle behavior).
Recommendation: no retries and passive detection for transparent fault tests.

Decision: profile, including gateway-only deadline boundary, confirmed by the
user on 2026-12-22. Public 503 mapping extends D13 to proxy-local unavailability;
it must not rewrite an origin_failure 502 emitted by a healthy gateway. Quota,
header/framing, buffer usage, failure accounting and JSON mapping require tests
against the eventual pinned NGINX version. Graceful shutdown/restart addressing,
health endpoints and proxy parser-specific rejection formats remain unresolved.

Sources: https://nginx.org/en/docs/http/ngx_http_proxy_module.html ,
https://nginx.org/en/docs/http/ngx_http_upstream_module.html ,
https://nginx.org/en/docs/http/ngx_http_limit_conn_module.html and
https://nginx.org/en/docs/ngx_core_module.html .

Q22: What shutdown, health and restart lifecycle should gateways implement?

Recommended shutdown:

- On SIGTERM, atomically enter draining/not-ready state, reject new artifact
  admissions with 503 gateway_draining where an existing connection reaches a
  handler, close the listener and idle connections, and prevent new shared work.
- Allow already-admitted requests and existing shared work up to 5 s to drain,
  without extending their existing D9 deadlines. During drain, D8 work may
  finish even if its clients leave. Shutdown cancellation takes effect at the
  end of the drain, not automatically at initial SIGTERM.
- At 5 s, cancel remaining shared work and forcibly close remaining request and
  dependency connections. Allow up to 1 s for cleanup, then exit by 6 s.
  Configure container stop grace to 7 s as an outer kill boundary. Clean drain
  exits successfully; forced/incomplete shutdown is recorded distinctly.
- No handoff, replay or persistence of in-flight work. A crash/SIGKILL skips
  draining; affected clients can fail under D21.

Recommended health contract:

- GET /livez -> 200 with a fixed small response while the HTTP handler responds.
  This reports process/HTTP responsiveness, not proof every goroutine is healthy.
- GET /readyz -> 200 only after config validation/ring initialization and before
  draining; otherwise 503 if reachable. Once the listener is closed, connection
  refusal is an expected not-ready observation.
- Do not require Redis/origin reachability or spare artifact capacity for
  readiness; otherwise dependency failure/overload would remove healthy fallback
  gateways. No dependency probes or active proxy health integration are added.
- Health routes use the same listener and global 64-connection budget, bypass
  artifact/shared/origin permits, and return no secret/config content. They are
  internal-only and not forwarded by the public NGINX artifact route. Saturated
  connections may make health unreachable; no dedicated probe-capacity guarantee.

Recommended restart:

- Manual restarts in the MVP; no automatic restart loop masking fault tests.
  Startup validates everything before serving; invalid config exits nonzero.
- Keep stable Compose service names and the same approved routing config. Redis
  contents survive a gateway restart; client slots, pools and coalesced work do
  not. Never resume/replay old requests.
- Configure NGINX runtime DNS resolution against Docker embedded DNS, using a
  1 s validity and 200 ms resolution timeout, with upstream shared state as
  required by its resolve feature. Pin a compatible NGINX release later.
  Re-resolving gateway addresses is distinct from changing cache membership.
- A recreated gateway may have a new IP. Test recovery without restarting the
  survivor or reloading NGINX. DNS refresh and passive-failure exclusion can
  delay recovery; no exact recovery SLA is promised before tests. Real requests
  exercise recovery; readyz does not automatically gate NGINX routing.

Alternatives: cancel everything immediately on SIGTERM (simpler, more dropped
requests) or coordinated proxy removal/active readiness plus rolling deployment
(smoother maintenance, more lifecycle/control-plane work). Recommendation: bounded
drain and manual restart with passive recovery for the 14-day local MVP.

Decision: lifecycle confirmed by the user on 2026-12-22.
This makes D8's shutdown boundary explicit and extends D13
with gateway_draining. Shutdown races, unresponsive clients, health saturation,
DNS/IP changes and restart recovery require integration/failure tests.

References: https://nginx.org/en/docs/http/ngx_http_upstream_module.html and
https://docs.docker.com/engine/network/ .

Q23: What origin HTTP and response-size contract should the MVP support?

Recommended contract:

- Configure one explicit HTTP origin base URL on the private Compose network,
  e.g. http://origin:8080, with no userinfo, query, fragment or non-root path.
  Gateway sends GET /artifacts/{canonical-lowercase-digest}; caller input never
  selects a host, scheme or origin path prefix. HTTP/1.1 only; no redirects,
  credentials, proxy discovery from host environment or conditional/range fetches.
- Send Accept-Encoding: identity and disable automatic decompression. Reject
  nonidentity Content-Encoding; artifact identity refers to the received entity
  bytes after HTTP transfer framing, not gzip-decoded content or chunk markers.
  Origin Content-Type is not trusted/forwarded; public success remains octet-stream.
- Accept 200 as a candidate artifact, 404 as confirmed absence, and map other
  final statuses (including 3xx, 206, 429, 5xx) to 502 origin_failure. No retry,
  redirect following or negative caching. Informational responses/trailers are
  outside the supported origin subset and must not allow unbounded parsing.
- Enforce an 8 KiB total response-head budget including status line, headers
  and delimiters; reject unsupported informational/trailer responses. Validate
  effective parser limits, rather than assuming a configuration knob is exact.
- Accept a correct Content-Length or an absent length, including a chunked
  response, under a bounded read. A declared length above 1 MiB is rejected
  immediately. Read at most 1 MiB plus one detection byte; reject overflow,
  incomplete/malformed framing or a digest mismatch before cache publication
  or client artifact-body delivery. Declared length is never an allocation size.
- The 2 s origin deadline covers DNS/connection acquisition, connect, headers,
  full body and verification, capped by the shared retrieval's remaining time.
  No new phase timeout is added. A late verified result after the shared
  deadline cannot become a successful retrieval.
- Do not read/relay/store origin error bodies; close them promptly. Drop a
  connection after malformed, truncated, oversized or otherwise unconsumed
  responses; reuse only after a fully consumed valid response, under D18 caps.

Error details: valid 404 -> 404 artifact_not_found; origin transport/protocol,
unsupported encoding/status or invalid response head -> 502 origin_failure;
oversized artifact or digest mismatch -> 502 origin_invalid_artifact; terminal
origin/shared deadline -> 504 retrieval_timeout. No origin slot -> 503 overloaded.
Error precedence follows parsing/transport validity before treating an apparent
status as authoritative. No upstream response body enters application error JSON.

Alternatives: require Content-Length on every successful origin response (simpler
supported subset, but rejects ordinary streaming/chunked origins), or add range,
compression and redirect support (broader compatibility with more byte-identity,
size-accounting and trust-boundary rules). Recommendation: bounded identity
responses with optional length, as above; no richer HTTP delivery features.

Decision: origin HTTP contract confirmed by the user on 2026-12-22.
Deployment trust assumptions must be agreed explicitly; HTTP-only/no origin
authentication is not a production security claim. Origin fixture generation, fault modes, zero-byte
artifact/cache-read handling and total fixture disk budget remain unresolved.

Q24: What deployment trust model and security boundary does the local demo claim?

- A: Single trusted operator on a trusted development host; synthetic/public
  non-sensitive fixtures and disposable caches. Publish NGINX only on host IPv4
  loopback (127.0.0.1), never all interfaces. No LAN/Internet access, multi-tenancy,
  TLS, authentication or authorization in the MVP. Any future monitoring UI must
  be private or explicitly loopback-bound, within this same trust model.
- B: Shared LAN demo with TLS and authenticated access. Adds certificate/token
  management and an explicit rule for who may retrieve which artifacts.
- C: Public/multi-tenant service. Requires a new security design, abuse/rate
  controls, tenant isolation and secret-management/operations work.

Recommendation: A, with these concrete boundaries:

- Only the NGINX artifact API is host-published. Gateways, Redis, origin, health,
  future metrics and fault controls have no published host port. Private Compose
  networking is reachability reduction, not a defense against a compromised
  host, Docker-capable user or another compromised service on that network.
- Treat the host/operator, configuration, Docker DNS/runtime, service images
  and internal processes as trusted. Cache/origin bytes and HTTP/Redis framing
  still require size, deadline and integrity checks for faults/corruption. No
  claim of surviving a malicious origin/Redis process executing arbitrary code.
- A digest identifies/verifies bytes; it is not an access credential or proof of
  publisher authenticity. Anyone within the allowed local trust boundary may
  retrieve any available fixture. No confidential datasets, credentials or
  proprietary artifacts are used for this demo.
- Fixed origin/endpoint configuration is operator-controlled and validated;
  requests contain only canonical digests. No arbitrary URLs, path traversal,
  host-file paths, filesystem browsing or upload/control endpoints. Origin
  fixture directory and configuration mounts are read-only to runtime services.
- Fault injection is performed by the trusted test harness via internal tooling,
  not a public administrative API. No Docker socket, privileged containers or
  host networking is provided to application containers. Use unprivileged users
  where supported by selected images; image/user details remain implementation
  verification, not evidence already obtained.
- Public errors stay minimal under D13/D21. Logs contain operational metadata,
  not artifact bodies, credentials or raw upstream error bodies. Resource caps
  and fail-fast behavior protect the local demo but are not DDoS protection.
- No firewall/egress-isolation guarantee is claimed merely because services
  share a private network; application fetch destinations remain fixed by D23.

Decision: A and boundaries confirmed by the user on 2026-12-22.
Local processes can still reach the loopback API and consume
its budget; this proposal intentionally provides no isolation among hostile
local users/processes. Exposing the demo beyond this host requires a separate
approved security scope. Verification should check published binds/internal
ports, mount permissions, malformed-input handling and absence of public
health/admin/fault routes; no security review or penetration testing has run.

Q25: What bounded Redis read strategy should preserve zero-byte artifacts?

- A: One small read-only Lua operation, sent directly with EVAL each time.
  Within one atomic server execution, inspect STRLEN; reject values above
  1,048,576 bytes without retrieving them; otherwise GET and return an explicit
  miss or hit with payload. A nil GET is a miss, while an empty string is a
  valid zero-byte hit. Wrong-type/script errors use D14 fallback. This is one
  owner-read round trip, with no script-loading/EVALSHA retry machinery.
- B: One GETRANGE capped at limit plus one detection byte; treat an empty reply
  as a miss because it cannot distinguish absent and empty values. Accept empty
  artifacts from origin but skip their cache storage: a deliberate zero-byte
  caching exception rather than a full cache-hit implementation.
- C: Separate STRLEN and GET requests. Adds a round trip and allows the value
  to change between check and read; unsafe without another bounded-read/atomic
  mechanism, so it does not by itself satisfy D18.

Recommendation: A, a minimal use of existing Redis programmability to meet all
requirements without a custom RESP parser. Use a fixed trusted script, canonical
key and fixed artifact limit. It performs no writes, scans or unbounded loops;
maximum returned artifact payload is 1 MiB plus small fixed result framing.
Gateway validates result shape/length and verifies the digest on every hit.
Redis atomic execution prevents another command replacing a checked small value
with a large value before GET. Script execution briefly blocks other Redis work;
measure its cost with maximum-size values rather than claiming negligible cost.

Zero-byte semantics: origin 200 with an empty body is a valid artifact only for
the empty body's digest. Verify, cache as an empty binary string, and return
200 with Content-Length: 0. Subsequent empty-value hits verify and return the
same response. A missing key still requires origin fallback; do not synthesize
an empty artifact solely because its digest is known. Origin 404 remains 404.

Deadline clarification: the 100 ms cache-operation budget bounds gateway waiting
and socket I/O. Disconnecting/timing out does not revoke a Redis command already
executing remotely. Local permits/sockets are reclaimed after local work ends;
the fixed bounded server operation may finish later. No hard remote-command
cancellation guarantee is claimed. This distinction also applies to an already
issued cache write. A Lua script must not be mistaken for distributed locking
or cross-gateway request coordination, which remain excluded.

Decision: A, zero-byte behavior and cancellation boundary confirmed by the user
on 2026-12-22. Add acceptance cases for missing, empty, exactly 1 MiB,
oversized, wrong-type and digest-mismatched values, concurrent modification and
timeout/reconnect behavior. Test allocation bounds with oversized cached values;
the guarantee assumes trusted Redis executes the fixed script, not arbitrary
malicious RESP replies outside D24's model. No script/code has been written.

Sources: https://redis.io/docs/latest/commands/getrange/ ,
https://redis.io/docs/latest/commands/strlen/ and
https://redis.io/docs/latest/develop/programmability/eval-intro/ .

Q26: What fixture generation, fault injection and fixture disk budget should be used?

Recommended baseline:

- Generate synthetic binary files deterministically from a fixed documented
  seed, file index and size recipe, with a recorded generator version. Generate
  in bounded chunks, not by holding the full corpus in memory. Do not download
  external datasets or describe these bytes as real production artifacts.
- Include 256 distinct 1 MiB files plus boundary files of 0, 1, 1,024, 65,536,
  1,048,575 and 1,048,576 bytes. Total baseline file payload stays below 260 MiB,
  larger than the initial deployment's combined 192 MiB Redis maxmemory so
  capacity-pressure experiments can force eviction.
- Produce an out-of-band manifest containing actual computed SHA-256 digests,
  sizes and generation identifiers. Verify generated files against it before
  experiments. Runtime origin paths are digests, not manifest names; this is
  fixture tooling, not the naming/discovery API excluded by D2.
- Keep fixture bytes immutable after generation and mount them read-only.
  Corruption tests modify responses or disposable cache values, not baseline
  source files. Origin streams files; it does not preload the corpus.

Recommended fault coverage:

- Origin application/transport modes: selected-digest 404/500/redirect;
  delayed headers; slow or stalled bodies; premature connection close;
  same-length corrupted bytes; oversized declared and actual bodies.
- Protocol rejection cases (oversized heads, unsupported encoding,
  informational/trailer responses, malformed/truncated framing) use isolated
  HTTP test fixtures rather than a general production fault-control API.
- Faults are selected by explicit test configuration/environment on an isolated
  origin/test instance. At most one origin instance replaces the normal origin
  in a scenario, retaining its resource caps. No public toggle/admin endpoint.
- Generate faulty bytes on demand with bounded state, including at most the
  1 MiB + 1 overflow sentinel, rather than storing copies of a large corpus.
- Infrastructure scenarios use the harness to stop/restart disposable services;
  Redis corruption/oversized/wrong-type entries are injected directly into the
  isolated test deployment. No shared Redis/container/volume cleanup.
- Each scenario records seed/manifest, fault selection, timings, expected
  outcome and measured outcome, then restores a clean baseline. Synchronize
  overlapping/stalled requests explicitly instead of relying on guessed sleeps.

Recommended fixture storage budget: 320 MiB maximum logical bytes for the
generated fixture directory, including manifest and temporary generation files.
Preflight against the planned corpus size; write individual files atomically
with bounded temporary space and verify the directory total. Reuse one mounted
corpus instead of making per-container or per-fault copies. Refuse growth beyond
the budget; this is a tooling-enforced directory budget, not a filesystem quota.
Disk images, build caches, logs and benchmark results are separate budgets still
to be agreed; the 2 GiB D20 budget is RAM, not disk.

Alternatives: a 32 MiB corpus is faster/leaner but cannot by itself force eviction
under the accepted initial cache budget; a multi-GiB/real-artifact corpus adds
disk/setup cost without being necessary to prove the MVP guarantees.
Recommendation: the deterministic sub-260 MiB corpus, 320 MiB fixture budget and
bounded isolated faults above.

Decision: profile and 320 MiB fixture budget confirmed by the user on 2026-12-22.
No fixtures, manifests, fault servers or tests have been
created or run. Timeouts and origin slowness must be reported as injected demo
conditions; they do not establish production-network performance.

Q27: What observability, metric and log-retention scope should the MVP use?

Recommended stack and budget:

- One Prometheus (256 MiB RAM, 0.5 CPU) and one provisioned Grafana dashboard
  (128 MiB RAM, 0.25 CPU). Total with core: 1,824 MiB container-memory caps and
  4.75 CPU-equivalents; 224 MiB remains below D20's 2 GiB memory ceiling.
- Grafana is loopback-bound for the trusted operator; Prometheus and service
  GET /metrics endpoints remain internal. Metrics share each service's bounded
  listener and bypass artifact permits, like health checks; no unbounded admin
  listener or separate probe-capacity guarantee is introduced.
- Scrape the two gateways and fixture origin every 5 s with a 1 s scrape timeout
  and at most 2,000 samples per target scrape. Use fixed histogram buckets and
  bounded labels. No per-artifact/request/client-IP/raw-path/error-text labels.
- No Redis/NGINX/container exporter services in the MVP. Harness snapshots of
  Redis INFO and container statistics provide eviction, memory, connection and
  CPU evidence; NGINX access logs provide proxy outcomes and upstream timing.

Required gateway metrics:

- Request counts/statuses and duration histogram, with canonical route labels.
- Cache read/write outcomes by configured node: hit, miss, error, corruption,
  oversized value, skipped write/pool exhaustion as bounded result categories.
- Origin attempts, outcomes and duration; bytes fetched and delivered.
- Active client requests, shared retrievals and origin fetches; rejection counts
  by capacity stage; coalesced joins and cancellation/deadline/shutdown outcomes.
- Integrity failures by source, process RSS/CPU, runtime allocation/GC/goroutines
  if Go is confirmed, and routing configuration fingerprint in diagnostic output.
- Fixture origin independently counts requests and active/max concurrent fetches
  for test evidence. Metrics are not cross-process coordination or admission.

Dashboard: request rate, error rate and latency percentiles; cache outcomes;
origin load; current work/capacity rejection; integrity failures and process
memory. It displays observed data, never assumed improvement. Direct harness
assertions/counters establish short-lived concurrency maxima; 5 s sampled
gauges alone cannot prove a cap was never exceeded.

Retention/logging:

- Prometheus retention: 6 h or 128 MiB retained TSDB blocks, whichever expires
  first; allow a 1 GiB working data-directory disk budget for WAL/head/compaction
  overhead. Retention settings do not impose an exact directory-size cap.
  Check disk use during experiments; no filesystem quota is implied.
- Provision Grafana datasource/dashboard from files; no persistent edited
  dashboards or long-term Grafana database is required.
- Gateway/origin structured JSON logs and structured NGINX access logs; Redis
  and monitoring services may retain their native formats. Log completion/status,
  timings, bounded server-generated request/shared IDs and dependency outcomes;
  no payloads, secrets, raw request headers or raw upstream bodies. Default debug
  logging is off, with no per-byte/chunk logs; gateway/origin lines are bounded
  to 2 KiB and omit raw user-controlled paths/error text.
- Per-container rotated logs: 5 MiB per file, two files, approximately 10 MiB
  per service/90 MiB across nine containers. Rotation is size-based, not a
  guaranteed time history. Use nonblocking logging with a 1 MiB per-container
  buffer; under pressure logs may be dropped instead of blocking retrieval.
  Runtime-owned logging buffers are additional host/container-engine overhead.
- Benchmark/failure evidence must be exported separately before rotation or
  metric expiry; logs are best-effort diagnostics, not an audit trail or sole
  correctness oracle. Result-retention budgets remain a subsequent decision.

Alternatives: Prometheus without Grafana is leaner but less convenient for a
live demo; tracing/Loki/ELK/exporter stacks add operational cost without being
necessary for the requested evidence. Recommendation: one dashboard, metrics,
rotated logs; exclude tracing, centralized log search and alert delivery from MVP.
Monitoring loss must not prevent artifact retrieval.

Decision: full profile confirmed by the user on 2026-12-22.
Monitoring overhead/working sets, label bounds, retention,
log rotation/drop behavior and failure independence are untested. Disk allowances
for image/build caches and benchmark result archives remain unresolved.

Sources: https://prometheus.io/docs/prometheus/latest/storage/ and
https://docs.docker.com/engine/logging/configure/ .

Q28: What makes the MVP acceptable: correctness gates plus performance evidence,
or predetermined performance targets?

- A: All approved correctness, failure-behavior and resource-bound criteria are
  mandatory pass/fail gates under defined reproducible scenarios. Required
  performance experiments must be run and analyzed, but there is no invented
  minimum throughput or speedup target before measurement.
- B: Add fixed latency/throughput/scaling targets as mandatory gates now; these
  require a pinned host/workload and may consume time tuning local bottlenecks.
- C: Treat some approved correctness/failure requirements as demonstrations
  rather than mandatory gates; this weakens the claimed MVP and requires an
  explicit scope revision, not silently accepting failed tests.

Recommendation: A. Required evidence includes correct verified bytes and error
mapping; bounded admission/reads/work/connections; coalescing and cancellation;
cache-failure recovery; routing determinism/remapping; shutdown/restart; and
deployment/monitoring isolation, each traceable to its approved decision.
Stress scenarios must show no unexplained OOM, data race or accumulating local
work/connection leak within the approved envelope. Test workloads, repetition,
timing tolerance and memory observations remain subsequent decisions.

Performance evidence must cover cache hits versus cold retrieval, placement
distribution, modulo versus ring remapping and one versus two gateways. Report
latency percentiles, successful throughput, errors and origin traffic together;
report resource quotas and controlled delays. A benchmark showing no speedup
must be reported and explained, not relabeled as an improvement. A correctness
failure cannot be offset by a fast benchmark. Missing experiments remain
incomplete evidence, not an achieved deliverable.

Decision: A, correctness gates plus reproducible performance evidence with no
fixed speedup target, confirmed by the user on 2026-12-22.
No gate has been executed. All subsequent delivery/scope
changes require an explicit decision; implementation remains unapproved.

Q29: What workloads, repetition and timing tolerance define the acceptance runs?

Recommended protocol:

1. Deterministic boundary/correctness cases use the D26 corpus plus on-demand
   invalid responses and cache entries. Test absent, zero-byte, exact-limit,
   oversized, corrupt and wrong-type content; API/framing rules; overload;
   deadlines; cancellation; shutdown/restart; and exposure/monitoring independence.
   Repeat stateful concurrency/failure scenarios 3 times from a clean baseline.
   Pure deterministic unit/property checks do not need arbitrary repetition.
2. Coalescing: 32 admitted callers for one cold digest on one gateway, with
   explicit request/start/origin barriers, must share one held origin fetch.
   For two gateways, direct 16 callers to each so both groups overlap: expect
   exactly two origin fetches when both miss before either publishes cache.
   Do not infer simultaneous misses merely from simultaneous client launch.
   Cancel leader/one waiter/all waiters as distinct cases under D8/D25.
3. Capacity/failure: hold the exact relevant capacity with controlled blocked
   work, then test one excess request/connection. Test 32 admitted requests,
   32 independent shared retrievals, 4 origin fetches and configured connection
   caps separately; deliberately use selected faults/pool conditions so a lower
   cap does not accidentally replace the intended test. Test cache loss, origin
   loss, one gateway loss and combined cache/origin loss as distinct scenarios.
4. Latency: start with empty disposable caches and request all 256 distinct
   1 MiB corpus artifacts once, one at a time. Immediately repeat each request
   to obtain a paired warm retrieval. Verify outcomes/cache state and origin
   counts, rather than label an unverified request a hit. Repeat the full series
   3 times. Run with zero injected origin delay and with 100 ms injected header
   delay; disclose both as synthetic conditions. No whole-corpus warm-fit claim.
5. Throughput/scaling: use a fixed seeded set of 32 prewarmed 1 MiB artifacts,
   across the same 3 Redis nodes. Closed-loop concurrency levels 1, 8, 32 and 64;
   5 s warm-up then 30 s measured per level/topology, repeated 3 times. Compare
   1 versus 2 gateways through the same proxy with identical per-process caps,
   cache/origin settings and observability. Report that 2 gateways receive
   twice the gateway CPU/admission/origin budget; this is deployment scaling,
   not an equal-total-resource algorithm comparison. A separate 128-client,
   60 s stress case exercises rejection/churn/slow consumers, not peak-speed claims.
6. Routing: 10,000 seeded simulated identifiers (no additional disk fixtures)
   for deterministic mapping, distribution and modulo-versus-ring remapping.
   Offline compare 3->4 and 4->3 membership. Addition may move keys only to the
   new node; removal may move only keys previously owned by the removed node.
   Live membership maintenance uses 3->2->3 nodes, retaining the approved memory
   envelope instead of adding a fourth live Redis container. Gateway list order
   permutations must preserve ownership and canonical fingerprints.

Timing/checking rules:

- Use monotonic clocks. Define start/end events for each budget and test origin
  fetches/shared work through gateway counters/events, not just client latency.
  Budget includes connection acquisition where D9 requires it.
- Fixed observation tolerance: epsilon = min(250 ms, max(50 ms, 10% of the
  configured deadline)). Examples: 100 ms cache -> 150 ms latest local completion;
  2 s origin -> 2.2 s; 3 s shared -> 3.25 s; 5 s gateway client -> 5.25 s.
  This is a harness observation allowance, not a change to runtime settings or
  a promise of a hard real-time scheduler. Controlled stall tests also check
  that expiry did not occur materially before its configured deadline.
- Isolate deadline checks from saturation benchmarks; do not silently expand
  epsilon after failure. A demonstrably invalid host/test run is recorded as
  invalid with evidence and rerun; it does not count as a pass or erase a failure.
- Immediate admission/pool-capacity rejection is checked while capacity remains
  held, with at most 250 ms from handler admission check to rejection observation
  in isolated tests. No extra artifact work may start after rejecting admission.
- Do not apply the gateway 5 s total to public proxy transfer duration. Proxy
  inactivity tests deliberately stop progress and test the appropriate idle
  timer. No fixed passive/DNS recovery SLA is introduced by this protocol.
- After stopping test clients, allow 6 s for local work to settle; active
  requests/shared work/origin fetches must return to zero, registries empty and
  pools within bounds. Remote Redis completion follows D25. Track goroutine,
  connection and memory trends across repetitions; do not require RSS to return
  exactly to startup after GC/allocator caching. No unexplained accumulating
  resources or container OOM under these scenarios is acceptable.
- Harness clients use a 10 s total guard deadline unless a specifically bounded
  slow-client scenario needs a documented override. Clients do not auto-retry.

Reporting: preserve every run and failure. Report per-run p50/p95/p99, successful
requests/s, total/failed requests, bytes/s, origin attempts/peak concurrency,
cache outcomes and resource peaks, plus median and min/max across the 3 runs.
For small sample counts, percentiles are descriptive and p99 is unstable; do not
claim statistical significance or universal performance. Record seed, build/image
revisions, configuration fingerprints, test commands, host/runtime details,
quotas, logging/monitoring state and reset/warm-up steps. Restore only isolated
test resources; never clear another project's Redis data/volumes.

Alternatives: one short run is faster but weak evidence of repeatability; 5 or
more multi-minute repetitions improve characterization but compete with the
14-day delivery. Recommendation: the 3-run protocol above, expanding only to
investigate demonstrated anomalies.

Decision: workload protocol, three repetitions and timing tolerances confirmed
by the user on 2026-12-22. Workload feasibility, timing variance and harness resource
needs have not been measured. A failure must be fixed or lead to an explicitly
approved scope change; it cannot be discarded because another run passed.

Q30: What benchmark-result retention and remaining project disk budgets apply?

Recommended project-owned storage allowances:

| Category | Allowance |
| --- | --- |
| Generated fixtures, manifest and generation temporaries (D26) | 320 MiB |
| Prometheus working data, including WAL/head (D27) | 1,024 MiB |
| Rotated runtime logs across 9 containers (D27) | approximately 90 MiB |
| Benchmark/failure evidence, including manifests and archives | 256 MiB |
| Other writable service state, including ephemeral Grafana data | 64 MiB |
| Test/build scratch and archive temporary space | 512 MiB |
| Project-attributable container images/layers | 2,048 MiB |
| Isolated dependency/compiler/build caches | 2,048 MiB |
| Allocated total | 6,362 MiB |

Use an 8 GiB overall project disk allowance, leaving 1,830 MiB unallocated
headroom above these categories. Keep a separate 2 GiB free-space reserve on
the host filesystem: for an empty setup, plan for at least 10 GiB free. Before
each later campaign check current free space, expected additional writes and
category usage; monitor space during experiments and stop with an explicit
incomplete result if the reserve/budget is threatened. No filesystem quota or
guarantee against other host processes filling disk is implied.

Evidence policy:

- Keep all repetitions, failures and invalid-run records from each campaign,
  with run IDs linking commands/build/config/seed/manifest to measurements.
- Retain per-run summaries, latency distributions/samples, status/count totals,
  resource timelines, origin/coalescing counters and bounded relevant log windows.
  Do not archive artifact bodies, full fixture copies or unlimited debug streams.
  Export necessary evidence before D27 telemetry/log expiry.
- Keep the latest complete acceptance campaign and unresolved failure evidence
  until explicitly archived/deleted by the user. Exploratory campaigns older
  than 14 days become cleanup candidates, not automatically deleted files.
- Evidence directory has a 256 MiB total allowance including compressed archives.
  Use streaming compression/bounded capture where appropriate; account for
  temporary archive files under the separate scratch allowance. Compression
  must not hide loss/truncation or remove failed runs from the manifest.
- If required evidence cannot fit, stop before starting another campaign or
  record the current campaign incomplete, preserving evidence already captured.
  Explicitly revise a budget or archive old material; never rotate away the
  only failure/accepted-baseline evidence to claim a clean pass.
- Generated raw results stay out of Git by default. A curated final report and
  evidence index may be versioned later; no commit, upload or external archival
  is authorized by this retention decision.

Ownership/cleanup:

- Track only this project's data. Use isolated cache paths where feasible;
  never run global Docker prune or delete another project's images/volumes or
  shared language/tool caches. Shared image layers cannot be cleanly charged
  twice; record attributable/incremental use and actual host free space.
- Image/build allowances are planning caps requiring checks, not proof selected
  versions fit. Container engine metadata, the OS and unrelated projects are
  outside project ownership but consume the host reserve/free-space envelope.
- Writable-state and scratch budgets require bounded outputs, cleanup of owned
  temporary files after completion and inspection of actual container paths.
  Large core dumps/profiles or extra archives need an explicit budget adjustment;
  do not let them grow unnoticed. Logging keeps the already-approved size rotation.
- Provide an inventory/cleanup guide; no automatic cleanup of evidence, images,
  caches or persistent resources is introduced. A full disk is a recorded failure,
  not a reason to delete unrelated files or silently change retention.

Alternatives: a 4 GiB allowance is leaner but risks insufficient room for images,
build caches and telemetry; 16 GiB with longer raw traces is more forgiving but
adds storage/capture beyond the minimum interview evidence. Recommendation:
8 GiB project allowance, 2 GiB host reserve and 256 MiB protected evidence budget.

Decision: disk and retention profile confirmed by the user on 2026-12-22.
Actual host space, image sizes, scratch peaks and evidence
volume have not been checked. No cleanup, installation or benchmark has run.

Q31: Is the proposed 14-day delivery plan and its contingency policy acceptable?

The proposed day-by-day plan is in [delivery-plan.md](delivery-plan.md).
It assumes 14 focused working days at approximately 6 productive hours per day,
starting only after final scope/architecture approval. No calendar start date
or personal availability has been assumed.

- A: Use the 14-day target with early technical feasibility gates, a working
  vertical slice by day 3, a complete core by day 7 and feature freeze after
  day 10. Protect days 11–14 for acceptance, benchmarks, fixes and final evidence.
- B: Allow 18–21 working days for the same scope; more recovery room, less
  schedule pressure, but exceeds the original 14-day target.
- C: Keep 14 days with less scope; explicitly reopen affected approved decisions
  before removing any guarantee, workload or deliverable.

Recommendation: A as an ambitious target, not a completion guarantee. Day 1
must verify strict parser byte limits, bounded Redis-client behavior and the
proxy/restart assumptions before building on them. Failed milestones trigger
an explicit scope/time decision; never silently drop correctness or invent
passing evidence. Language/client/version selections and final approval remain
separate decisions. Approval of this schedule alone does not authorize coding.

Decision: 14-day plan, six productive hours/day and contingency policy confirmed
by the user on 2026-12-22. No implementation is authorized by this approval.

Q32: Which implementation language and core libraries should be used?

Recommended implementation profile:

- Go for gateway, fixture origin/generation and the acceptance/benchmark harness.
  Pin a supported stable toolchain patch and exact module versions during day-1
  setup; record them in reproducibility metadata. Do not use floating latest
  dependency/image references in the accepted build.
- Standard library for HTTP client/server/routing, contexts/deadlines, bounded
  I/O, SHA-256, configuration JSON, synchronization, structured logging and tests.
  No Gin/Chi framework, YAML configuration parser, custom crypto implementation,
  custom HTTP/RESP parser, generic cache framework or separate logging library.
  Docker Compose YAML remains deployment configuration, not an application
  configuration-parser dependency.
- Application config is strict JSON with standard decoding and explicit
  validation/canonical fingerprinting. Coalescing uses a small bounded in-flight
  map with mutex/channels so D7/D8/D10 lifetimes and admission remain explicit.
- Redis: github.com/gomodule/redigo/redis. Use context-aware dialing/commands and
  a pool bounded to 8 total connections per node with waiting disabled. Execute
  the fixed D25 EVAL directly, not a helper that tries EVALSHA then retries EVAL.
  No borrow-time PING commands or automatic command retry wrapper. Validate
  effective cancellation, allocation, connection disposal and pool-exhaustion
  behavior with the pinned version rather than infer compliance from its API.
- Metrics: github.com/prometheus/client_golang, using an explicit registry,
  bounded counters/gauges/histograms, required process/runtime collectors and
  promhttp for internal /metrics. Two direct runtime dependencies; transitive
  dependencies still exist and must be recorded in go.mod/go.sum.
- Tests use testing/net/http/httptest, supported Go fuzzing/race tooling and the
  project's purpose-built bounded harness. No Testify or separate k6 dependency
  is required for the agreed closed-loop experiments. The ring algorithm and
  coalescing policy remain learning-owned application logic; protocol parsers,
  hashing primitives and metrics exposition reuse established implementations.

Important standard-library default: net/http Transport can retry an idempotent
GET after a network failure on a previously used connection. To retain D14's
one-origin-attempt policy without a custom transport, the proposed MVP disables
origin keep-alive reuse and HTTP/2, with at most 4 fresh active connections and
zero cached idle origin connections. This is within D18's cap but intentionally
trades connection setup overhead for transparent attempt accounting. NGINX's
gateway keep-alive policy is unaffected. Test actual request counts on injected
stale/failed connections; a single application Client.Do call is not proof of
one wire attempt. Strict head/framing handling remains a day-1 feasibility gate.

Alternatives:

- Go plus github.com/redis/go-redis/v9 instead of Redigo: broader high-level
  features, but explicitly audit/disable default command/dial retries and pool
  waits and verify total connection bounds. It is viable if it satisfies the
  same gates; additional features are not a requirement.
- Another language such as Rust/Python would change the intended Go-concurrency
  learning goal and tooling plan; reconsider that explicitly rather than mix
  gateway implementation languages in the MVP.

Recommendation: Go + standard library + Redigo + Prometheus client, with the
origin no-reuse policy above. This selection is about control and small scope,
not a claim that the alternative Redis client is incorrect.

Decision: Go, standard library, Redigo, Prometheus client and no origin connection
reuse confirmed by the user on 2026-12-22.
No toolchain/dependencies were installed, no versions pinned,
and no client compatibility or feasibility tests ran. Approval selects the
profile; it is not the final implementation go-ahead.

Sources: https://pkg.go.dev/github.com/gomodule/redigo/redis ,
https://pkg.go.dev/net/http#Transport , https://pkg.go.dev/log/slog ,
https://pkg.go.dev/github.com/prometheus/client_golang/prometheus and
https://github.com/redis/go-redis/blob/master/options.go .

Q33: What remaining public API edge behavior should the MVP expose?

Recommended whole-file-only contract:

| Case | Behavior |
| --- | --- |
| GET with canonical path/digest | Existing D13 verified whole-file response |
| HEAD/OPTIONS/other methods on an artifact route | 405, Allow: GET; no retrieval work |
| HEAD error response | No response body, including no JSON error content; omit Content-Length rather than invent artifact metadata |
| Range or If-Range | 400 unsupported_request_feature; no partial response |
| If-Match, If-None-Match, If-Modified-Since, If-Unmodified-Since | 400 unsupported_request_feature; no conditional response |
| Query string, including a trailing empty question mark | 400 invalid_request_target |
| Percent-encoded path, dot segments, repeated slashes or extra/trailing artifact path segments | 400 invalid_request_target; no normalization/redirect |
| Artifact segment with invalid length/hex/case, or empty segment after /artifacts/ | 400 invalid_digest |
| Unknown route, including /artifacts without its slash/digest | 404 route_not_found; no slash redirect |
| Empty valid artifact | Existing 200 with Content-Length: 0; never 204 |

Validation order: parser/framing and declared-body rules first (D12), then
canonical request-target/route checks, method, digest and unsupported-feature
checks, then admission/retrieval. Do not start cache/shared/origin work for a
rejected request. HEAD never receives response content, even on error.

Canonical paths are literal ASCII /artifacts/{64 lowercase hex}; do not accept
equivalent encoded aliases. Guard before framework redirects and proxy path
normalization; verify identical behavior through NGINX and direct gateways.
Go ServeMux GET patterns also match HEAD by default, so method checks cannot
be inferred from registering a GET handler. Standard-library protocol parsing
is retained; this is application routing/validation, not a new wire parser.

Success always uses octet-stream and identity bytes. No ETag/Last-Modified,
range/conditional handling, negotiated compression, CORS headers or automatic
Retry-After are added. Existing health/metrics routes remain internal. The
API is an explicit retrieval subset, not a general HTTP artifact registry.

Set Cache-Control: no-store on application/proxy-generated retrieval responses
and errors where headers can be emitted. This prevents downstream/browser
caching from hiding requests during the demo; it does not disable the gateway's
explicit digest-keyed Redis application cache. Client cache directives do not
provide a Redis bypass/refresh/invalidation API. Origin metadata does not change
the fixed D17 application-cache policy. Parser/transport responses may retain
their documented differences in format/available headers.

Alternatives: implement HEAD metadata plus Range/conditional support (more
compatibility but adds verification/metadata/partial-response rules), or accept
query/path aliases and silently ignore unsupported feature headers (fewer
rejections, less explicit client contract). Recommendation: strict whole-file
subset with the table above; don't silently promise partial/conditional behavior.

Decision: API edge-case rules confirmed by the user on 2026-12-22.
This adds explicit 400 codes and a bodyless-HEAD exception
to D13's application JSON format. Exact edge/parser precedence and proxy
canonicalization require integration cases; no such tests have run.

Sources: https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.2 and
https://pkg.go.dev/net/http#ServeMux .

Q34: Must request heads have an exact 8 KiB wire cutoff, or may the MVP use
platform-native bounded limits with explicitly documented parser allowances?

The review found that Go's native header setting has a buffering allowance and
NGINX uses buffer/per-field/request-line limits; neither configuration knob
alone establishes the byte-exact D12 contract. Proxy rewrites also mean the
two hops do not necessarily have identical serialized request-head sizes.

- A: Revise D12's byte-exact requirement to platform-native bounded request-head
  limits, starting with 8 KiB configuration targets. Document effective bounds,
  allowances and parser-specific rejections separately at each hop; prove those
  bounds in day-one checks before calling the requirement satisfied. No custom
  wire parser and no claim that every 8,193-byte request is rejected.
- B: Retain the exact 8,192-byte wire contract at both hops. Additional raw-byte
  accounting/proxy behavior must be designed and tested; existing configuration
  settings are insufficient evidence. Reassess schedule and D32's prohibition
  on custom HTTP parsing if a bespoke guard is required.

Recommendation: A for the local 14-day cache project. Artifact size/integrity,
admission limits and time budgets are unaffected; this changes the interpretation
of request-head limits and relevant parser status/acceptance expectations only.
Origin response-head behavior remains a separate day-one check under D23.

Decision: A confirmed by the user on 2026-12-22. D34 explicitly supersedes
D12's exact request-head interpretation; native limits remain unverified.

Q35: What behavior applies to repeated fast dependency failures?

- A: No circuit breaker, failure cooldown, origin rate limiter or negative cache
  in the MVP. Each new admitted shared retrieval may perform one owner read and
  one origin attempt within existing budgets. Overlapping callers still coalesce;
  completed failures are not retained. Origin-protection claims are explicitly
  limited to bounded in-flight work, deadlines and no automatic retries.
- B: Add a per-gateway circuit breaker. Repeated selected failures open it and
  later probe recovery. Must specify which failures count, thresholds, cooldown,
  half-open concurrency and public errors; it does not cap healthy traffic rate.
- C: Add a per-gateway origin-attempt rate limiter. Must choose a sustained rate,
  burst allowance and rejection policy; a process-local limit scales with gateway
  count and is not automatically an origin-wide quota. No distributed limiter
  is implied by this option.

Recommendation: A under the approved trusted local-demo model and 14-day target.
An immediately failing origin can receive many requests per second despite the
8 deployment-wide in-flight cap. No reuse under D32 can also cause high connection
creation rates. State these limitations, do not imply a requests/second guarantee
or DDoS protection. A new request after a completed failure gets a fresh attempt;
there is no memoized failure/negative result or intentional failure wait.

Cache read failure still uses D14 bounded fallback. Origin immediate transport/
protocol/5xx failures return the established 502; missing content is 404;
capacity exhaustion 503; deadline expiry 504. A healthy gateway returning these
dependency outcomes remains ready and is not evicted by NGINX merely for those
application statuses. Passive NGINX gateway transport exclusion under D21
remains unchanged; it is not an origin/cache circuit breaker.

Acceptance addition for A: repeat immediate origin 500, connection-refusal and
missing-artifact scenarios from the bounded harness; report attempted request/
connection rate, origin attempt counts, peak in-flight work, errors and recovery.
Verify one attempt at most per shared retrieval, no hidden retries, no cached
negative results and no retained completed coalescing entries. These add failure
cases to the existing three-run protocol, not a fixed throughput target or a
new service. Zero traffic to a failed origin is not an acceptance guarantee.

Decision: A, concurrency-only protection and exclusion of circuit breakers/rate
limiting confirmed by the user on 2026-12-22.
If measured fast-failure load makes the local demo unstable,
return to a scope/budget decision rather than add a silent breaker/limiter or
claim the current concurrency limits provide a rate bound.

Q36: Where should the acceptance/benchmark harness run, with what resource budget?

- A: One disposable Go harness container on the same private Compose network,
  started only for test campaigns. Limit measured load execution to 512 MiB RAM,
  2 CPU-equivalents, 128 concurrent load clients and 8 separate diagnostic/control
  network connections. No published ports, Docker socket or privileged access.
- B: A host-only process. Easier interactive debugging, but caps/environment
  accounting are less reproducible unless equivalent OS controls are applied.
- C: A separate load-generator machine. Reduces client/server CPU contention,
  but adds a second host and network environment outside the accepted local scope.

Recommendation: A. The harness issues requests and collects bounded evidence;
a small host-side controller runs explicit project-scoped Docker lifecycle/fault
commands and snapshots. Do not give the harness Docker's control socket. Check
project labels/names before acting and never stop or clean unrelated services.
Host controller/container-runtime overhead remains additional host usage, not
secretly included in the harness or service cgroup caps.

Accounting:

- Nine service containers retain D27's 1,824 MiB / 4.75 CPU total within their
  2 GiB memory ceiling. With the one running load harness: 2,336 MiB / 6.75 CPU
  of configured caps, before OS/runtime/controller overhead. CPU quotas do not
  reserve physical cores; verify actual host capacity and contention on day one.
- The harness reuses the approved build/image/cache/scratch/evidence categories,
  not a copied corpus or extra always-on stack. Rotating its logs at two 5 MiB
  files adds approximately 10 MiB: campaign log allowance becomes 100 MiB,
  category total 6,372 MiB, leaving 1,820 MiB within the 8 GiB project allowance.
- One harness runs at a time. Compilation, unit/race/fuzz runs and installation
  occur outside measured load windows. Their toolchain/process overhead is
  recorded separately rather than falsely claimed to fit the load-phase cap.
  They use only approved project-owned build/cache paths and disk allowances.
- In benchmark runs stream each response through a fixed buffer of at most
  64 KiB/client, enforcing the expected response/size bound and digest check;
  do not retain artifact bodies or unbounded per-request traces. Aggregation,
  timelines and failure evidence obey D30's 256 MiB protected evidence budget.
- Send each measured request once, using fresh HTTP/1.1 connections so standard
  client connection-reuse retries cannot hide failures. Keep-alive correctness
  is tested separately with explicit non-replaying connection handling. Record
  this connection policy in every performance report; it measures that policy,
  not optimized persistent-connection throughput.
- Global load sockets, active plus idle, are bounded independently of per-host
  pools. Diagnostic sockets are bounded separately; counters/metrics do not
  bypass the tested service's own connection/admission limits.

Measurement validity: keep the same harness cap, client policy and monitoring
settings for one-versus-two-gateway comparisons. Record harness CPU/RSS/socket
peaks and any throttling alongside service metrics. If the generator saturates,
report the client bottleneck; do not attribute its throughput ceiling to gateway
capacity. Revise the experiment/resource scope explicitly if stronger scaling
evidence is required. No automatic quota increases or extra generator replicas.

Decision: A, including harness limits, client policy and resource accounting,
confirmed by the user on 2026-12-22. No harness/container/build or capacity
check has run; this profile is not a claim that the host has 6.75 dedicated CPUs.

Q37: Does the user approve the consolidated scope and remaining verification
assumptions, and authorize implementation starting with day-one feasibility work?

The reviewable consolidated scope is [scope-for-approval.md](scope-for-approval.md).
It incorporates D1–D36, the D34 request-head revision and D36 harness/log/disk
accounting. The detailed interview remains in this file; schedule and acceptance
coverage are linked from the scope. No unresolved product-policy question was
identified after those decisions; software/host feasibility is unverified.

Approval authorizes local implementation within that scope, starting with
dependency/version/resource/parser/client feasibility gates. If a mandatory
contract cannot be met, return to an explicit requirement/budget/schedule
decision rather than silently weaken it. It does not authorize publication,
remote/cloud deployment, destructive global cleanup or scope extensions.

Decision: approved and local implementation authorized by the user on 2026-12-22,
starting with day-one feasibility checks and a stop/decision gate for failed
mandatory assumptions. At approval time no implementation/feasibility tests had run.

Q38: How should the mandatory container-image disk-budget failure be resolved?

The four selected/downloaded Go, Redis, NGINX and Grafana images exceed the
approved 2 GiB allowance: approximately 2.50 GiB reported total and 2.48 GiB
unique layers alone, before Prometheus/application images. See the evidence in
[day-one-feasibility.md](day-one-feasibility.md). All dependent implementation
and further runtime probes are stopped under D37.

- A: Increase the image allowance from 2 to 4 GiB and the overall project disk
  allowance from 8 to 10 GiB, retaining the separate 2 GiB host reserve. Other
  category allowances and runtime CPU/RAM remain unchanged. Campaign categories
  would total 8,420 MiB, leaving 1,820 MiB within 10 GiB; an empty setup would
  plan for at least 12 GiB free including the host reserve. Resume feasibility
  checks, without claiming the new allowance or monitoring memory caps proven.
- B: Keep the original disk envelope and remove Grafana/the Grafana dashboard
  deliverable, using a smaller explicitly agreed monitoring surface instead.
  Reconcile D27, service budgets and acceptance evidence, then verify remaining
  image fit; do not assume it without acquiring/inspecting Prometheus.
- C: Keep the current requirements/budgets and investigate a smaller supported
  official Grafana image/version before changing scope. No suitable alternative
  has been verified; this consumes additional setup time and may still fail.

Recommendation: A: a concrete extra 2 GiB preserves the approved architecture
and other category headroom, with no extra service/feature. The initial project
filesystem had approximately 95 GiB free, but current space/reserve and actual
remaining image fit must still be checked before continuing.

Decision: option A approved by the user ("approve 1") on 2026-12-22. D38 amends
the image/project-disk allowances and permits feasibility work to resume. No
runtime memory/CPU limit changed and no unrelated services/volumes were modified.

Q39: How should the failed Grafana startup probe be resolved?

Probe 001 used the approved 128 MiB / 0.25 CPU caps and a 96 MiB soft Go memory
target. Docker reported OOMKilled=true, exit 137 and a 128 MiB cgroup peak before
readiness. The probe used host UID/GID 1000:100 for its writable mount rather
than the image-native user 472, and logged an OS-user lookup error. Preserve
both observations; do not conclude all valid 128 MiB configurations fail.

- A: Authorize one corrected startup probe using the image-native user and a
  fresh, labeled disposable data volume, retaining 128 MiB / 0.25 CPU and the
  same soft memory target. No other implementation resumes before that result.
  If it still fails, stop again; a pass is basic startup evidence only.
- B: Correct the probe user and increase Grafana to 256 MiB before retesting.
  Service caps become 1,952 MiB (96 MiB below the 2 GiB ceiling); campaign caps
  become 2,464 MiB. CPU, disk and all other limits remain unchanged. This is a
  proposed amendment, not evidence that 256 MiB is enough for the final workload.
- C: Remove Grafana/dashboard from the MVP and agree a reduced monitoring
  deliverable; reconcile D27/resources/acceptance before resuming.

Recommendation: A to remove the known setup confound before changing RAM.
The user required a stop on mandatory-assumption failure, so the kernel OOM
is recorded and this controlled retest is brought back explicitly rather than
silently changing the probe or declaring the original profile passed.

Decision: recommended option A authorized by the user's "continue" on 2026-12-22.
Retain the unchanged caps and stop rule. Prior logs/state remain retained;
the D38 image/disk amendment remains approved and unchanged.

Outcome: the corrected probe was OOM-killed before readiness at approximately
19.8 s, exit 137. It used native user 472, fresh owned data and a separate health
client; no OS-user lookup error was logged. Observed cgroup peak was 134,221,824
bytes. Owned container/volume cleanup succeeded; work stopped under D37/D39.

Q40: How should the confirmed native-user Grafana startup failure be resolved?

- A: Increase Grafana from 128 to 256 MiB and authorize one otherwise-equivalent
  native-user startup retest, keeping 0.25 CPU and the 96 MiB soft Go target.
  Service caps become 1,952 MiB, leaving 96 MiB below the 2 GiB service ceiling;
  campaign caps become 2,464 MiB. All CPU/disk/other service caps remain unchanged.
- B: Keep 128 MiB and authorize investigation of a smaller supported official
  image/configuration. No candidate has been proved to fit; a bare image swap
  or successful download must not be claimed as memory acceptance.
- C: Remove Grafana and its dashboard deliverable, agree a reduced Prometheus-
  based monitoring presentation and reconcile D27/resource/acceptance documents.

Recommendation: A as the smallest practical resource revision that retains the
approved dashboard while remaining inside the existing service-memory ceiling.
The current image has failed basic startup twice, including the corrected probe.
256 MiB is a proposed next test budget, not a proven final working-set estimate.

Decision: option A approved by the user on 2026-12-22. D40 revises only Grafana's
RAM cap and authorizes the controlled retest. D38's disk amendment stands;
another mandatory failure still requires a stop/decision gate.

Outcome: probe 003 passed basic startup with database=ok at approximately 24.8 s
and no OOM during a five-second post-readiness observation. This does not prove
dashboard/sustained-load headroom; see day-one-feasibility.md.
