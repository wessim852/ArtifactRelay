# 13: Pass repeated correctness and resource acceptance

**What to build:** The operator can produce a complete, reproducible acceptance campaign showing which approved guarantees pass, fail or remain incomplete under the full deployment envelope.

**Blocked by:** 11 — Observe retrieval without making monitoring a dependency; 12 — Demonstrate placement and planned membership maintenance.

Status: ready-for-agent

- [ ] Map every approved API, integrity, placement, cache-recovery, concurrency, deadline, lifecycle, exposure and monitoring invariant to an executable check and evidence result. Functional feature work is frozen by day 10; do not call a partial matrix complete.
- [ ] Run stateful concurrency/failure scenarios three times from clean owned baselines with explicit overlap barriers and independent attempt counts. Pure deterministic unit/property checks require no arbitrary repetition.
- [ ] Apply the approved fixed timing tolerance without changing runtime settings, separating timing checks from saturation. Retain early-expiry, late-completion, failure and demonstrably invalid-run evidence; invalid runs are rerun rather than counted as passes.
- [ ] Include the separate 128-client/60-second rejection, churn and slow-consumer stress case. After clients stop, local work settles within six seconds with empty registries/bounded pools and no unexplained accumulating connections/goroutines/memory or OOM.
- [ ] Verify effective memory/CPU/descriptor/socket/container settings, including gateway 256 MiB/one CPU, Redis 256 MiB/0.5 CPU, origin 128 MiB/0.25 CPU, NGINX 32 MiB/0.25 CPU, Prometheus 256 MiB/0.5 CPU, Grafana 256 MiB/0.25 CPU and harness 512 MiB/two CPU. Service totals are 1,952 MiB/4.75 CPU; campaign totals 2,464 MiB/6.75 CPU before host/runtime/controller/build overhead.
- [ ] Verify the ten-GiB project allowance and two-GiB host reserve with fixtures 320 MiB, Prometheus 1,024 MiB, campaign logs about 100 MiB, protected evidence 256 MiB, other state 64 MiB, scratch 512 MiB, images 4,096 MiB and build/dependency caches 2,048 MiB. Category allocation is 8,420 MiB with 1,820 MiB headroom; record attributable/incremental use without claiming filesystem quotas.
- [ ] Verify loopback-only API/approved UI, unexposed internal services, read-only mounts, unprivileged application configuration and retrieval during monitoring failure. Treat near-cap monitoring working sets as measured acceptance questions, not startup proof.
- [ ] Run applicable race/fuzz checks outside measured phases, reusing the demonstrated host-assisted race workflow while reporting its portability limit. Record generator saturation separately from gateway saturation.
- [ ] Preserve all runs with commands, seeds/manifests, build/image/configuration identities, quotas, environment, outcomes, resource timelines and bounded relevant logs. Protect the latest complete accepted campaign and unresolved failures; stop rather than discard evidence or loosen a mandatory guarantee.
- [ ] Produce a clear pass/fail/incomplete gate report before performance tickets start. Demonstrated failures require correction and affected reruns or an explicit approved scope/budget/schedule decision.
