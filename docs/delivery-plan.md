# Approved 14-day delivery plan

Status: Q31 approved on 2026-12-22; local implementation authorized by final
approval D37, starting with day-one feasibility checks and the mandatory-failure gate.

The authoritative scope is [design.md](design.md), including delivery decision D31.
This plan schedules that scope; it does not add features or weaken guarantees.

## Planning assumptions

- One developer, 14 focused working days, approximately 6 productive hours per
  day (84 hours). The user approved this effort assumption with Q31.
- Day 1 starts after final scope/architecture approval, with no calendar date yet.
- Go, the standard library, Redigo and the Prometheus client are approved in
  D32. Exact toolchain/library/image versions remain to be pinned, with the
  sequence conditional on the early feasibility checks.
- Each day includes implementation, relevant tests and short evidence notes.
  Tests are part of the work, not deferred to the last two days.
- Local disposable services only. No publishing, remote deployment or resource
  cleanup beyond the approved project-owned boundaries is implied.

## Milestones and observable exits

| Day | Focus | Observable exit |
| --- | --- | --- |
| 1 | Verify environment/resources; pin approved tools; small isolated feasibility checks for HTTP head limits, bounded Redis replies, fail-fast pools and NGINX DNS/framing behavior | Required budgets/features are feasible with selected components; document any contract mismatch before proceeding; deterministic fixture generator/manifest begins here |
| 2 | Minimal gateway-to-origin retrieval | Valid artifact/404 responses, digest/size verification and bounded reads/deadlines have focused tests; no unverified bytes sent |
| 3 | One Redis owner and one gateway | Cold retrieval, verified cache hit, empty artifact, atomic bounded read and best-effort write work; corrupt/oversized cache data recovers correctly |
| 4 | Ring and startup configuration; three Redis shards | Deterministic ownership, 128 virtual nodes, canonical fingerprint, validation and offline add/remove mapping tests pass |
| 5 | Client/shared/origin admission and local coalescing | Capacity rejection and synchronized same-digest sharing pass; independently bounded shared work survives client departure |
| 6 | Remaining connection/pool/deadline/framing boundaries | Focused tests cover inbound/outbound limits, origin response subset, cancellation cleanup and no hidden retries/queues |
| 7 | Two gateways through NGINX; health/drain/restart | End-to-end core works; cache/gateway failure behavior, passive routing, graceful stop and changed-IP restart are demonstrated with tests |
| 8 | Complete isolated fault harness and fixtures | Origin/cache/protocol fault cases run from recorded configuration; baseline remains immutable; expected/observed outcomes are separate |
| 9 | Metrics, rotated logs and one Grafana dashboard | Required bounded signals are visible; monitoring failure does not block retrieval; full deployment respects configured caps |
| 10 | Integrate and close the functional acceptance matrix | Each approved guarantee has an executable check and evidence location; resolve functional gaps; freeze feature additions |
| 11 | Full repeated correctness/failure/resource acceptance | Execute the approved three-run stateful protocol; preserve failures, resource trends and timing observations; list blockers honestly |
| 12 | Performance and placement experiments | Execute the agreed cold/warm, scaling and routing measurements; export per-run results, resource/context metadata and uncertainty |
| 13 | Fixes and justified reruns | Fix demonstrated failures; rerun affected gates and invalidate measurements made obsolete by changes; retain earlier results |
| 14 | Fresh-start walkthrough and final handoff | Reproduce documented commands, inspect evidence completeness, finalize README/API/architecture/ADRs and known limitations; prepare an interview explanation |

## Schedule protection

- By end of day 3, the one-gateway/one-cache vertical slice must work. If it
  does not, replan before adding more services.
- By end of day 7, core two-gateway behavior and resource/failure boundaries must
  be demonstrated. A missed gate requires an explicit schedule/scope discussion.
- After day 10, accept defect fixes, necessary evidence work and documentation;
  add no new features, tools or extensions.
- Days 11–14 are reserved for acceptance, measurements, corrections and final
  review. Their time is not available for optional tracing, replication,
  distributed leases, Kubernetes, AI tooling or extra dashboards.
- Documentation grows with decisions/implementation. Day 14 is final editing
  and reproduction, not the first attempt to write all documentation.
- A change after measurement requires reviewing which results it invalidates;
  rerun those results rather than presenting stale evidence.

## High-risk assumptions to resolve early

- Native request-head limits/allowances (D34), the origin response-head budget
  and original request framing need verification against the selected parsers
  and proxy. Test effective behavior, including
  allowances, normalization and proxy-added headers. Return mismatches to a
  decision; do not hide them or start an unplanned custom HTTP parser project.
- Redis client pooling/retries/buffering must implement the agreed caps and
  atomic bounded-read contract; a configured pool size alone is not evidence.
- Low CPU quotas, strict cache deadlines and co-located load generators may
  expose scheduling noise or bottlenecks. Preserve failures and use the agreed
  tolerance; do not increase limits silently.
- Gateway/container memory and Prometheus working storage are planning caps
  awaiting measurement. OOM or disk pressure is a blocker, not proof of resilience.

## If the plan slips

The first choice is an explicit decision between extending time and reducing
scope. Reducing scope means revisiting the exact affected decisions/acceptance
criteria before changing the implementation plan. No silent cuts to integrity,
resource bounds, failure behavior or evidence are permitted.

Day 14 produces either a complete accepted MVP or a clearly documented partial
result with failed/missing gates. A deadline does not authorize calling partial
work complete. The current scope is ambitious for 84 hours; the schedule is a
planning target, not a measured effort estimate or guaranteed delivery date.
