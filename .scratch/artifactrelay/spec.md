# ArtifactRelay: bounded, verified distributed artifact caching

Status: ready-for-agent

## Problem Statement

I want to build and fully understand a distributed caching system that I can
demonstrate and defend in an engineering interview. The project must teach
placement, concurrency, cancellation, resource bounds and failure recovery while
remaining feasible for one developer in 14 focused working days. Adding services
without a clear purpose would consume the time needed to establish correctness.

The system must retrieve immutable artifacts correctly despite cache misses,
cache corruption, unavailable dependencies and process failures. It must expose
its limits honestly: a one-host demonstration does not establish host-level high
availability, and successful benchmarks do not replace correctness evidence.

## Solution

Build a retrieval-only HTTP API for whole artifacts of at most 1 MiB, identified
by their SHA-256 digests. Two gateways use the same deterministic consistent-hash
ring to select one of three independent Redis cache nodes. Missing or invalid
cached content falls back to one predefined trusted HTTP origin. Gateways verify
the complete artifact before sending any artifact bytes to a client.

Bound admitted requests, independently running shared retrievals, dependency
operations, sockets, deadlines and storage. Coalesce overlapping requests within
each gateway without distributed coordination. Demonstrate behavior through a
single-host Compose deployment, deterministic fixtures, controlled faults,
bounded observability and reproducible acceptance evidence.

This specification synthesizes approved decisions D1–D40. It does not reopen
product decisions or represent unfinished verification as completed acceptance.
The user explicitly approved the test seams and local publication on
2026-12-22. Local implementation is already authorized under D37.

## User Stories

1. As a learner, I want a project that fits 14 focused working days, so that I can finish and explain its guarantees.
2. As a learner, I want every service to have a clear purpose, so that I understand the architecture and its costs.
3. As a client, I want to retrieve an artifact by its known digest, so that no naming or discovery service is required.
4. As a client, I want the exact complete artifact bytes, so that cached and origin responses mean the same thing.
5. As a client, I want corrupt content rejected before delivery, so that availability never depends on serving invalid bytes.
6. As a client, I want valid empty artifacts supported, so that empty content is distinguishable from absence.
7. As an operator, I want artifact size checked against received bytes, so that misleading metadata cannot bypass the memory bound.
8. As a client, I want stable errors for invalid targets and unsupported request features, so that the API contract is predictable.
9. As a client, I want body-bearing requests rejected promptly, so that an unsent body cannot occupy retrieval work.
10. As an operator, I want bounded native HTTP parsing, so that malformed or oversized requests cannot cause unbounded parsing state.
11. As an operator, I want one fixed origin, so that clients cannot turn retrieval into arbitrary outbound requests.
12. As a client, I want a cache miss to fall back to the origin, so that cache residency is not a condition of availability.
13. As a client, I want cache failure or corruption to permit bounded recovery, so that a replaceable cache is not authoritative.
14. As an operator, I want cache writes to be best effort, so that a write failure does not invalidate verified content.
15. As a learner, I want deterministic artifact ownership, so that I can explain placement and reproduce routing results.
16. As an operator, I want invalid startup configuration rejected before serving, so that ambiguous membership cannot enter operation.
17. As an operator, I want canonical configuration fingerprints, so that differing gateway configuration can be diagnosed.
18. As a learner, I want unavailable cache nodes to retain membership, so that transport failure is distinct from a membership change.
19. As an operator, I want planned membership maintenance with downtime, so that live coordination is unnecessary in the MVP.
20. As a learner, I want measured add/remove remapping, so that I can compare the ring with modulo placement.
21. As a client, I want overlapping same-artifact requests to share work locally, so that a burst does not duplicate work within one gateway.
22. As a learner, I want cross-gateway duplicate fetches made explicit, so that local coalescing is not mistaken for distributed locking.
23. As a client, I want to cancel independently, so that my departure does not cancel another client's shared retrieval.
24. As an operator, I want abandoned shared retrievals independently bounded, so that disconnected clients cannot leave unlimited work.
25. As a client, I want immediate overload rejection, so that capacity exhaustion does not create hidden queues.
26. As an operator, I want separate request, shared-work and origin limits, so that each kind of resource remains bounded.
27. As an operator, I want connection limits before request admission, so that idle and incomplete-header connections are also contained.
28. As a client, I want retrieval deadlines, so that dependency stalls eventually terminate local work.
29. As a learner, I want local cancellation distinguished from remote Redis execution, so that I do not promise revocation I cannot enforce.
30. As an operator, I want oversized Redis values rejected without downloading them, so that a faulty cache cannot defeat gateway memory bounds.
31. As an operator, I want automatic retries disabled, so that origin attempts and fault outcomes remain explainable.
32. As a client, I want the proxy to preserve gateway errors, so that dependency failure is distinguishable from proxy unavailability.
33. As an operator, I want failed gateway transport excluded temporarily without replay, so that later requests can use the survivor transparently.
34. As an operator, I want changed gateway addresses discovered after restart, so that proxy restart is unnecessary for normal address replacement.
35. As an operator, I want bounded graceful shutdown, so that existing requests can finish without indefinite draining.
36. As an operator, I want readiness independent of cache and origin health, so that dependency errors do not remove an otherwise functioning gateway.
37. As an operator, I want internal services unexposed on the host, so that the trusted local-demo boundary is maintained.
38. As a learner, I want a deterministic corpus with real computed digests, so that demonstrations and comparisons are reproducible.
39. As a learner, I want faults isolated from immutable baseline files, so that recovery experiments do not silently change their source data.
40. As a learner, I want origin, cache, gateway and combined failures tested separately, so that each failure behavior has clear evidence.
41. As an operator, I want bounded metrics and logs, so that observing the system does not consume unlimited resources.
42. As an operator, I want retrieval to continue without monitoring, so that telemetry is not a data-path dependency.
43. As a learner, I want correctness and resource gates enforced independently of speedup, so that disappointing performance cannot hide a defect.
44. As a learner, I want repeated cold/warm and scaling experiments, so that I can explain variability and unequal resource allocation.
45. As a learner, I want barriers and independent counters in concurrency tests, so that apparent overlap is not mistaken for demonstrated sharing.
46. As an operator, I want evidence retained before telemetry expires, so that acceptance claims remain reviewable.
47. As an operator, I want failures and invalid runs preserved, so that reruns cannot erase inconvenient results.
48. As an operator, I want project storage budgets and a host reserve checked, so that experiments stop before exhausting their storage envelope.
49. As an operator, I want cleanup limited to explicitly owned disposable resources, so that unrelated projects and persistent data are preserved.
50. As a learner, I want an explicit decision when a mandatory assumption fails, so that scope and guarantees are never weakened silently.
51. As a learner, I want a fresh-start walkthrough and known limitations, so that the final system is reproducible and defensible.

## Implementation Decisions

- **Authority and delivery:** D1–D40 and the existing ADRs govern this work. Later approved decisions supersede historical proposals. The ADRs retain content verification before delivery, fixed membership with origin fallback, and independent bounded shared work. The plan provides 84 productive hours: a vertical slice by day 3, complete core by day 7, feature freeze after day 10, and repeated acceptance, measurements, fixes and handoff during days 11–14. A failed mandatory assumption or missed protected milestone returns for an explicit scope, budget or schedule decision.
- **Module responsibilities:** Build the gateway HTTP boundary, retrieval/coalescing coordinator, deterministic routing/configuration logic, Redis adapter, origin client, fixture tooling/origin, private acceptance harness, deployment configuration and monitoring presentation. Prefer the standard library and small direct interfaces; do not create extra services or public testing endpoints.
- **Language and libraries:** Use Go and its standard library, Redigo and the Prometheus Go client. Current pinned versions are Go 1.27.5, Redigo 1.9.3 and Prometheus client 1.25.0, with normal transitive dependencies and checksum verification. Use standard SHA-256; do not implement cryptographic primitives. Selected container versions are Redis 8.12.2, NGINX 1.30.9, Prometheus 3.17.0 and Grafana 13.4.1, with acquired image digests retained as evidence.
- **Topology:** One-host Compose runs two gateways, three independent Redis cache nodes, one fixture origin, NGINX, Prometheus and one provisioned Grafana dashboard. At most one separate disposable harness runs during campaigns. The separate learning workspace is not an implementation or deployment target. The host, origin and proxy remain single points of failure.
- **Artifact identity and integrity invariant:** An artifact is immutable whole-file content identified by the lowercase SHA-256 digest of its exact bytes. Clients obtain identifiers out of band. Accept at most 1,048,576 actual content bytes, using at most one extra detection byte. Buffer and verify the complete candidate from both cache and origin before sending artifact body bytes. Invalid bytes are never served to improve availability.
- **Empty content:** A verified empty artifact is a normal cacheable artifact and returns 200 with Content-Length zero. A missing key for the empty-content digest still requires origin retrieval; knowledge of that digest does not establish availability.
- **Public API:** GET /artifacts/{digest}, with exactly 64 lowercase hexadecimal characters. Success returns 200, application/octet-stream and exact Content-Length. Errors use small JSON containing a stable error code without upstream bodies, addresses or stack traces. Parser/transport responses may differ. Application and proxy-generated retrieval responses set Cache-Control: no-store where headers can be emitted; this does not disable Redis application caching.
- **Validation precedence:** Native parser/framing checks and declared-body rules precede target/route validation, method checks, digest validation, unsupported-feature checks, admission and retrieval. Positive Content-Length or any Transfer-Encoding is rejected with 413 and connection closure without draining, subject to earlier native-parser rejection. Absent Content-Length or zero is accepted when there is no transfer encoding.
- **API edge cases:** Unsupported methods on an artifact route return 405 with Allow: GET and start no retrieval; HEAD errors contain no body and omit Content-Length. Range, If-Range and conditional request headers return 400 unsupported_request_feature. Any query, including an empty trailing question mark, returns 400 invalid_request_target. Encoded paths, dot segments, repeated slashes and extra/trailing artifact segments return 400 invalid_request_target without normalization redirects. Invalid or empty digest segments return 400 invalid_digest. Unknown routes, including the bare artifacts route, return 404 route_not_found. Do not add compression, validators, CORS or Retry-After.
- **Error outcomes:** Origin-confirmed absence returns 404 artifact_not_found. Capacity exhaustion returns 503 overloaded; draining and proxy unavailability also use their approved 503 behavior. Terminal origin transport/protocol errors return 502 origin_failure; corrupt or oversized origin content returns 502 origin_invalid_artifact. Terminal upstream/shared timeout returns 504 retrieval_timeout. Unexpected gateway failure returns 500 internal_error. Once response bytes are committed, failure terminates the transfer rather than replacing its status. A disconnected client has no guaranteed response.
- **Native parsing:** HTTP/1.1 is the supported deployment protocol. Request heads use bounded native settings targeting 8 KiB, with per-hop allowances and native rejection statuses documented; there is no byte-exact 8,193-byte rejection promise. Origin response heads retain the separate 8 KiB total limit. Custom wire parsers are excluded.
- **Origin contract:** Retrieve only from one predefined trusted HTTP origin, populated outside ArtifactRelay. Use canonical digest paths, identity bytes, no credentials, environment proxy discovery or redirects. Accept a valid 200 candidate or valid 404 absence; reject other statuses, unsupported encoding, informational responses, trailers and malformed/truncated framing. Bounded lengthless and chunked content are permitted. Do not consume error bodies. Close invalid or incomplete connections. Disable origin connection reuse to prevent automatic replay on reused connections.
- **Placement invariant:** Each artifact has exactly one cache owner under a validated configuration. Use 128 equal-weight virtual nodes per cache node and 1–16 members. The decoded 32-byte artifact digest is its ring position. Virtual-node positions are SHA-256 of UTF-8 node:<node-id>:<index>, with decimal indices 0–127. Sort unsigned 32-byte positions lexicographically, choose the first position at least the artifact position, and wrap around. Reject duplicate positions. Endpoints and list ordering do not affect positions.
- **Startup configuration:** Use strict versioned JSON; reject malformed/unknown fields, unsupported or missing schema/algorithm versions, nonpositive membership versions, invalid limits/deadlines and invalid origin configuration. Node IDs contain 1–32 lowercase ASCII letters, digits, underscores or hyphens. IDs and explicit host:port endpoints must be unique; ports are numeric 1–65535 with nonempty hosts. Different DNS names do not prove physically independent nodes. Build the complete ring before serving without requiring every node to be reachable.
- **Configuration fingerprint and maintenance:** Fingerprint canonical schema/algorithm/membership versions, fixed virtual-node count and IDs/endpoints sorted by ID. Reordering preserves the fingerprint; endpoint or version changes alter it. Endpoint-only changes preserve positions. Fingerprints diagnose differences and do not establish consensus. Failed nodes remain members. Planned changes stop all gateways and restart them with the same new configuration; new owners refill on demand without migration.
- **Retrieval invariant:** Each shared retrieval performs at most one selected-owner read and at most one origin attempt. Misses, unavailable cache nodes, wrong types, oversized entries and digest corruption permit bounded origin fallback. Write only verified content to that same owner on a best-effort basis; write failure cannot invalidate verified success. No alternate-owner write, failure-driven ring change or automatic retry is permitted.
- **Redis read strategy:** Use one fixed atomic read-only script invoked with direct EVAL. Check stored length before GET, return no oversized payload, and distinguish missing from empty. Do not add EVALSHA/script-loading retry machinery. Verify every returned candidate in the gateway. Local cancellation closes local I/O but cannot revoke Redis execution already issued remotely.
- **Shared retrieval lifecycle:** Coalesce only overlapping same-digest requests within one gateway. Duplicate work across gateways is accepted. Clients cancel independently; shared work continues until completion, its own deadline or shutdown even if every client leaves. Remove completed registry entries; retain result buffers only for active responders. There is no completed-result or negative-result cache in the gateway.
- **Per-gateway capacity:** Hold at most 32 admitted artifact requests through delivery, 32 active shared retrievals including abandoned work, four active origin fetches and total origin sockets, 64 accepted inbound sockets including idle/header reads, and eight Redis sockets per configured node including idle. Acquire capacity without queues; reject immediately with 503 when needed. Joining an existing shared retrieval needs a client slot but no new shared/origin slot. Excess raw connections may close without an HTTP response.
- **Deadlines:** Cache 100 ms, origin two seconds, shared retrieval three seconds, gateway request five seconds, incoming headers one second and keep-alive idle five seconds. Apply nested budgets using the remaining parent budget and include the agreed acquisition/I/O/verification phases. Keep best-effort cache writes bounded. Cancellation and timeout cleanup must release locally owned permits, sockets and registry state.
- **Redis profile:** Each node uses 64 MiB maxmemory, approximate allkeys-lru, no TTL, persistence or replicas. Configure maxclients 64, aggregate client threshold 32 MiB, normal-client output hard limit 4 MiB without a soft limit, query buffer 4 MiB and inbound bulk argument 1 MiB. These settings do not promise an exact artifact capacity or strict RSS ceiling.
- **Proxy profile:** One NGINX worker has 256 connection slots counting frontend and upstream sockets. Bound processed artifact requests globally at 64; incomplete headers are controlled separately by connection slots/timeouts. Use equal-weight round robin, at most 32 active upstream sockets per gateway and four idle upstream sockets across the group. Header/idle timeouts are one/five seconds; upstream connect 200 ms, send inactivity one second, read inactivity six seconds, and client-send inactivity five seconds. Disable retry, proxy caching, response/request disk buffering and transformation. Guard original targets/framing before normalization can hide invalid input.
- **Proxy failure behavior:** One gateway transport/I/O/protocol failure excludes that peer for two seconds; application 502/503/504 responses do not evict it. Never replay the failed request on another gateway. Before commitment, generated no-capacity/no-peer/connect/protocol errors map to 503 proxy_unavailable and upstream timeout to 504 proxy_timeout; preserve gateway statuses and JSON. Runtime DNS uses one-second validity and 200 ms resolver timeout for changed addresses, without an exact recovery SLA. Proxy inactivity timers do not establish a five-second public end-to-end deadline.
- **Lifecycle:** On shutdown become not-ready, stop new admissions/listening, drain up to five seconds under existing deadlines, cancel/close remaining work, and allow one second for cleanup within seven-second container stop grace. Internal GET /livez and /readyz share the socket budget but bypass artifact permits. Dependency failures alone do not make a gateway unready. Restart manually from validated configuration without in-flight replay.
- **Service resources:** Each gateway has 256 MiB/one CPU; each Redis node 256 MiB/0.5 CPU; origin 128 MiB/0.25 CPU; NGINX 32 MiB/0.25 CPU; Prometheus 256 MiB/0.5 CPU; Grafana 256 MiB/0.25 CPU. D40 increased Grafana from 128 MiB after retained startup OOM evidence. Service caps total 1,952 MiB/4.75 CPU, within the two-GiB service ceiling. Quotas do not reserve physical cores.
- **Harness resources:** At most one harness has 512 MiB/two CPU, 128 load clients and eight diagnostic sockets, no retries, Docker socket or published port. Verify bodies with bounded streaming state and use fresh connections during measured workloads. A default ten-second total client guard applies except documented bounded slow-client overrides. Campaign caps total 2,464 MiB/6.75 CPU before host/runtime/controller/build overhead. Build/race/fuzz phases are outside measurements. Record generator saturation separately from server saturation.
- **Fixture contract:** Generate 256 distinct one-MiB artifacts plus boundaries of zero, one, 1,024, 65,536, 1,048,575 and 1,048,576 bytes. Use a documented deterministic seed/index recipe and generator version, bounded chunks, atomic file publication and a manifest with actual computed sizes/digests. Preflight temporary space and verify the directory remains within 320 MiB; payload remains below 260 MiB. Keep baseline bytes immutable and mounted read-only; origin streams rather than preloading the corpus. Existing version-1 tooling uses seed 1000 with math/rand Source(seed+index), 32 KiB streaming chunks, and a golden digest.
- **Fault injection:** Use isolated configuration for selected-digest origin 404/500/redirect, delayed headers, slow/stalled bodies, premature close, same-length corruption and oversized declared/actual bodies. Use isolated HTTP fixtures for malformed framing, excessive heads, encoding, informational and trailer responses. Generate faulty bytes on demand with bounded state; do not store corpus copies. At most one fault origin replaces the normal origin under the same caps. Inject Redis corruption/oversize/wrong types directly into disposable nodes. Host orchestration affects only owned test services and exposes no public fault API.
- **Trust and exposure:** This is a trusted single-user local demo with synthetic/public data. Publish only the API proxy and approved Grafana UI on loopback. Keep gateway, Redis, origin, health, metrics and fault controls private. Use read-only configuration/origin mounts and no privileged application containers, host networking or Docker socket. Digests provide content identity, not publisher authentication or access control.
- **Observability:** Scrape gateways and origin every five seconds with one-second scrape timeout and 2,000 samples per target. Use bounded labels without artifact IDs, arbitrary paths or unbounded error text. One dashboard covers requests/latency/errors, cache outcomes, origin traffic, active work, rejection/coalescing, integrity and process resources. Use direct harness observations for transient maxima and Redis/container snapshots without extra exporters. Monitoring failure must not block retrieval.
- **Retention and disk:** Metrics retain six hours or 128 MiB of blocks within a one-GiB working directory that also accommodates head/WAL. Logs rotate at two five-MiB files per container with a nonblocking one-MiB buffer that may drop diagnostics. Logs are not an audit trail or sole correctness oracle. D38 sets ten GiB project disk and a separate two-GiB host free-space reserve. Category allowances are fixtures 320 MiB, Prometheus 1,024 MiB, campaign logs about 100 MiB, protected evidence 256 MiB, other state 64 MiB, scratch 512 MiB, images 4,096 MiB and build/dependency caches 2,048 MiB: 8,420 MiB allocated, 1,820 MiB headroom. Check actual attributable/incremental use and host free space; these are tooling-enforced allowances, not filesystem quotas.
- **Evidence preservation:** Record run identifiers, commands, build/image/configuration identities, seeds/manifests, expected and observed outcomes, distributions, counters, resources and relevant bounded logs. Export before telemetry expiry. Preserve every repetition/failure/invalid run, latest complete accepted campaign and unresolved failure evidence. Older exploratory campaigns are cleanup candidates only. If required evidence cannot fit or the reserve is threatened, stop or record the run incomplete; never erase failure evidence, globally prune Docker or clear unrelated data to claim success.

## Testing Decisions

- **Approved primary seam:** Exercise externally visible retrieval through the deployed HTTP API behind NGINX. Use real Redis and isolated configurable origin fixtures. Assert response status, headers, complete verified bytes, independently observed origin attempts and resource behavior. Fault orchestration and diagnostic observations are private harness facilities, not additional product endpoints.
- **Necessary supporting seams:** Direct gateway HTTP tests isolate gateway budgets, local coalescing and behavior that proxy buffering/timers would otherwise obscure. Pure routing/configuration properties run in process. Reuse the narrow shared-work component boundary only to hold 32 independent retrievals when the lower four-origin or eight-Redis limits would prevent reaching that gate externally. Verify fixture generation/verification through its existing tooling behavior. Do not expose a public capacity-control API for tests.
- **What constitutes a good test:** Assert an approved observable outcome or invariant, not private helper names, incidental goroutine structure or arbitrary sleeps. Prefer the highest seam that isolates the property. Use explicit request/origin/start barriers and independently observed counters for overlap and attempt accounting. Keep expected and measured outcomes distinct. Preserve failures; a later pass does not erase them.
- **Prior art:** Existing feasibility tests use standard-library HTTP test servers and raw TCP peers, the actual Redigo client against disposable Redis, Prometheus base collectors and stock NGINX peers on an owned private network. Existing fixture tests generate a full-size temporary corpus, check a golden digest, verify overwrite refusal and detect corruption. Reuse these patterns; preliminary component success does not substitute for application integration.
- **API and integrity acceptance:** Cover valid, absent, zero-byte, exact-limit, oversized, corrupt, truncated and wrong-type candidates; direct and proxied target/method/body/framing/feature rejection; native header allowances and origin's exact response-head boundary; unsupported encoding/1xx/trailers; and failure before/after commitment. Assert no artifact body byte is sent before successful verification and no work begins for rejected admission/input.
- **Coalescing and cancellation acceptance:** Hold one cold origin fetch for 32 admitted same-digest callers on one gateway and observe exactly one fetch. Direct 16 callers to each gateway with both misses explicitly synchronized before publication and observe exactly two fetches. Test cancellation of the initiating client, one waiter and all waiters separately. Test orphaned work remains slot/deadline bounded and completed entries disappear.
- **Capacity and deadline acceptance:** Hold each relevant capacity independently before sending one excess operation: 32 admitted requests, 32 shared retrievals, four origin fetches, 64 inbound sockets and eight Redis sockets per node. Check pool dials as well as established sockets. Observe immediate rejections while capacity is still held with no new artifact work; isolated admission observation must be within 250 ms. Exercise stalls, cleanup, slow consumers and header/idle sockets without letting a lower limit mask the intended gate.
- **Failure and lifecycle acceptance:** Separately test cache loss, origin loss, one gateway loss, combined cache/origin loss, corrupt/oversized/wrong-type cache values, write failure, eviction/refill and Redis client pressure. Check one owner/one origin attempt, no automatic retry or ring mutation, preserved application errors, no proxy replay, passive exclusion/recovery, changed-IP replacement, shutdown/drain/forced close and manual restart. Repeat fast origin 500/refusal/missing outcomes without claiming a rate bound or adding a failure cache.
- **Routing acceptance:** Use 10,000 seeded simulated identifiers for determinism, distribution and ring-versus-modulo remapping. Offline compare three-to-four and four-to-three members: addition moves keys only to the new owner, removal moves only keys previously owned by the removed node. Live maintenance uses three-to-two-to-three members to retain the resource envelope. Permutations preserve ownership/fingerprint; endpoint/version changes follow the approved fingerprint/placement rules. Distribution is measured, not promised equal.
- **Timing protocol:** Use monotonic clocks and defined start/end events including acquisition where applicable. Observation epsilon is min(250 ms, max(50 ms, ten percent of the configured deadline)); it does not change runtime budgets. Latest isolated observations are 150 ms for cache, 2.2 seconds for origin, 3.25 seconds for shared work and 5.25 seconds for gateway requests. Check against material early expiry too. Keep timing isolation from saturation and never expand epsilon to erase failure. Test proxy inactivity separately from gateway total deadlines.
- **Repetition and cleanup:** Repeat stateful concurrency/failure scenarios three times from clean owned baselines; deterministic unit/property tests need no arbitrary repetition. After clients stop, allow six seconds for local work to settle: requests/shared work/origin operations return to zero, registries empty and pools stay bounded. Track connection, goroutine and memory trends; exact RSS return is not required, but unexplained accumulation or OOM is unacceptable. Remote Redis execution remains outside local revocation guarantees.
- **Latency experiment:** From empty disposable caches, request each of the 256 one-MiB artifacts sequentially and immediately repeat it to obtain a verified paired warm request. Repeat the full series three times, both with zero injected delay and with 100 ms injected origin-header delay. Verify cache outcomes and origin counts rather than assuming every second request is a hit. Disclose synthetic delays and do not claim the whole corpus fits warm.
- **Throughput experiment:** Use a fixed seeded set of 32 prewarmed one-MiB artifacts on the same three nodes. At concurrency one, eight, 32 and 64, run five-second warm-up plus 30-second measurement, three repetitions per topology. Compare one versus two gateways through the same proxy with identical per-process caps; disclose the doubled gateway CPU/admission/origin budget. Separately run 128-client, 60-second stress for rejection/churn/slow-consumer behavior.
- **Resource, exposure and monitoring acceptance:** Verify effective container limits, settings, descriptors, sockets, working sets and storage categories during the required workloads. Verify private ports/read-only mounts, nonblocking log drop/rotation, metric cardinality/sample limits, retention and retrieval while monitoring is stopped. Include harness/controller/host overhead and identify client saturation. Run applicable race/fuzz checks outside measured phases. No unexplained OOM is acceptable under accepted workloads.
- **Reporting and completion:** Correctness/failure/resource gates are mandatory; there is no fixed speedup target. Report per-run p50/p95/p99, successful requests/second, totals/failures, bytes/second, origin attempts/peak concurrency, cache outcomes and resource peaks, plus median and min/max across three runs. Explain unstable small-sample percentiles and invalid runs without claiming statistical significance. Final completion requires reproducible commands, complete acceptance evidence, one dashboard, API/architecture/ADR explanations, cleanup inventory, walkthrough and limitations.

## Out of Scope

- Uploads, naming/discovery, registry metadata, version tags, caller-selected origins and production datasets.
- Chunking, streaming unverified artifact bytes, ranges, conditional requests, HEAD retrieval, negotiated compression and broader HTTP artifact-registry compatibility.
- Replication, alternate cache owners, distributed leases/locks, consensus, automatic failure-driven membership, live rolling membership changes, migration, weights and load-aware routing.
- Automatic retries, distributed coalescing, completed-result caching, negative caching, circuit breakers, cooldowns, rate limiting, requests-per-second guarantees and DDoS protection.
- Custom wire parsers or cryptographic primitives, an exact common 8,193-byte request-head cutoff, public five-second total transfer guarantees and remote Redis revocation.
- Kubernetes, multiple hosts, cloud dependencies, managed coordination, automatic restarts, host-level high availability and removal of the origin/proxy/host single points of failure.
- TLS, authentication, authorization, multi-tenancy, publisher authenticity, confidential artifacts and hostile-local-user isolation in this trusted local demo.
- Extra exporters, tracing, log search, alert delivery, AI operations assistants, public fault-control endpoints and unrelated services.
- Global cleanup, automatic evidence deletion, publication of source/evidence, remote deployment and changes to the separate learning workspace. This specification is published only to the approved local Markdown tracker; no external tracker publication is authorized.

## Further Notes

**Confirmed:** The consolidated product/architecture scope, 14-day plan and local
implementation authorization are approved. D38 increased image allowance to four
GiB and project disk to ten GiB. D40 increased Grafana to 256 MiB while preserving
other runtime caps. Neither amendment erases the failed original assumptions.

**Implemented and preliminarily verified:** The repository currently contains
planning/ADR material, dependency pins, feasibility probes and fixture tooling.
The 262-artifact corpus and manifest were generated and independently verified
within 320 MiB. HTTP and live Redis component probes passed, including race
checks, bounded oversized reads and eight observed sockets under 32 concurrent
acquisitions. NGINX stock-peer tests passed original-target/body guards, one-
attempt transport failure, application-error preservation and changed-IP DNS
recovery. Prometheus and the amended Grafana profile passed basic startup.

**Open verification assumptions:** No production gateway or complete Compose
stack is implemented, and no full application acceptance or benchmark campaign
has passed. Mixed-field/pipelined per-hop request-head allowances, full response
validation, saturation/deadline/lifecycle integration, sustained eviction,
full-stack working sets, harness generation capacity, telemetry/evidence storage
and dashboard load remain unverified. Grafana's startup charged peak was near its
hard cap; basic startup does not establish load headroom. Race feasibility used
the existing host GCC through a read-only build-only Nix-store mount after Alpine
compiler downloads timed out; a portable standalone Alpine race builder has not
been established. Existing unrelated resources were preserved.

**Test seams approved:** On 2026-12-22 the user explicitly approved the primary
public HTTP seam through NGINX, direct gateway checks, and focused routing,
shared-work and fixture tests. This confirms the Testing Decisions above without
changing the approved product scope or treating open verification as passed.

**Published locally:** On 2026-12-22 the user authorized publication to the
configured local Markdown tracker with Status: ready-for-agent. The five default
triage labels apply. This spec is the canonical local tracker record; no
implementation tickets or external tracker issues were created by publication.
