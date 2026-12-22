# 07: Remain bounded during overload and dependency stalls

**What to build:** Clients receive timely overload or timeout outcomes while slow dependencies and consumers leave gateway work, memory and connections bounded.

**Blocked by:** 03 — Reject faulty origin responses safely; 06 — Share overlapping retrievals with independent cancellation.

Status: ready-for-agent

- [ ] Independently hold and exceed 32 admitted requests, 32 shared retrievals, four origin fetches, 64 incoming sockets and eight Redis sockets per node. Include idle/header-reading sockets, simultaneous pool dials and active response delivery.
- [ ] Reject new work without capacity waiting, extra artifact work or retries. Observe isolated admission/pool rejection within 250 ms while the relevant capacity remains held; raw socket closure need not yield an HTTP response.
- [ ] Exercise cache/origin/shared/request budgets of 100 ms/two/three/five seconds with nested remaining-parent limits and correct acquisition/I/O/verification accounting. No late shared result may become success.
- [ ] Use monotonic clocks and fixed epsilon=min(250 ms,max(50 ms,10% of deadline)); latest isolated observations are 150 ms/2.2 s/3.25 s/5.25 s. Check materially early expiry and preserve failures without increasing tolerance.
- [ ] Verify one-second header and five-second keep-alive idle timeouts, bounded native request-head behavior including pipelining, stalled request-body rejection and slow-client delivery cleanup. Document native allowances instead of promising a common exact cutoff.
- [ ] Repeated fast dependency failures remain bounded in-flight without implying a rate/churn bound or introducing breakers, cooldowns or negative caching.
- [ ] Within six seconds after clients stop, local requests/shared work/origin activity return to zero, registries empty and pools remain bounded. Track goroutine, connection and memory trends; unexplained accumulation or OOM fails the gate.
- [ ] Extend existing component/race probes where relevant; distinguish local cancellation from remote Redis execution, and stop for a decision if mandatory limits cannot be met.
