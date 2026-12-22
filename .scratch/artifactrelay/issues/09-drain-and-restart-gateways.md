# 09: Drain and restart gateways predictably

**What to build:** An operator can observe gateway readiness, stop it gracefully within a fixed bound and restart it without replaying work or depending on cache/origin health.

**Blocked by:** 06 — Share overlapping retrievals with independent cancellation.

Status: ready-for-agent

- [ ] Internal GET /livez reports HTTP responsiveness with a fixed small response; /readyz succeeds only after validated initialization and before drain. Neither endpoint reveals secrets or requires healthy dependencies or spare artifact capacity.
- [ ] Health uses the same listener/64-socket bound and bypasses artifact/shared/origin permits. Saturation may make health unreachable; do not promise reserved probe capacity or add active proxy health integration.
- [ ] SIGTERM atomically enters draining/not-ready state, stops new admissions/shared work, closes listener/idle sockets and returns 503 gateway_draining when a surviving connection reaches a rejected handler.
- [ ] Let existing requests/shared work drain up to five seconds without extending their deadlines. Initial SIGTERM does not immediately cancel otherwise allowed abandoned shared work.
- [ ] At the drain boundary cancel/close remaining work, dependency connections and requests; allow one second of cleanup and exit by six seconds within seven-second container stop grace. Record clean and forced/incomplete drain distinctly.
- [ ] Manual restart validates configuration before serving, preserves cache contents and creates fresh local permits/pools/registry state. No replay, handoff, in-flight persistence or automatic restart loop is introduced.
- [ ] Focused process/HTTP tests cover dependency loss, overload, successful drain, stalled delivery, shutdown races, forced closure and abrupt crash behavior. Preserve day-7 lifecycle evidence and restore only owned resources.
