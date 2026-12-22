# 16: Complete the fresh-start demonstration and interview handoff

**What to build:** Another reader can reproduce the accepted local system, inspect its evidence and follow a defensible explanation of its distributed-systems decisions and limitations.

**Blocked by:** 14 — Measure reproducible cold-versus-warm retrieval; 15 — Measure throughput and gateway scaling.

Status: ready-for-agent

- [ ] Perform and record a fresh-start walkthrough using pinned tools/images, validated configuration and verified fixtures; demonstrate retrieval, verified cache hit and representative bounded failure/recovery without relying on undocumented local state.
- [ ] Finalize the API contract, domain vocabulary, architecture/ADRs, configuration/resource profiles, one-dashboard instructions, experiment commands and evidence index, keeping confirmed behavior separate from assumptions, failures and untested work.
- [ ] Explain content verification, one-owner placement, fixed membership, gateway-local shared retrievals, independent cancellation, nested budgets and no-retry semantics using actual demonstrations and evidence.
- [ ] State the one-host/proxy/origin single points of failure, accepted cross-gateway duplicate fetches, lack of rate/churn guarantees, native parser allowances, proxy inactivity-versus-total deadline distinction and remote Redis cancellation limit.
- [ ] Provide an inventory and cleanup guide for project-owned data/services without automatic evidence/image/cache deletion or touching unrelated resources. Preserve the latest accepted campaign and unresolved failure evidence until explicitly archived/deleted by the user.
- [ ] Review changes since measurement and rerun only affected gates/experiments with justified invalidation, retaining old results. Reserve days 11–14 for acceptance, measurements, corrections and final documentation rather than optional scope.
- [ ] Conclude with an honest complete or partial acceptance result. A day-14 deadline does not turn missing gates into success; no source/evidence publication, remote deployment or separate-learning-workspace change is implied.
