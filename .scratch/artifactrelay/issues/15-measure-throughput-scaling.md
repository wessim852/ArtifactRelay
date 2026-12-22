# 15: Measure throughput and gateway scaling

**What to build:** A learner can reproduce one-versus-two-gateway scaling experiments and explain throughput, latency, rejection and resource costs together.

**Blocked by:** 13 — Pass repeated correctness and resource acceptance.

Status: ready-for-agent

- [ ] Use a fixed seeded set of 32 prewarmed 1 MiB artifacts across the same three Redis nodes; verify actual warm state, content and origin outcomes before measurement.
- [ ] For one and two gateways through the same proxy, measure closed-loop concurrency one, eight, 32 and 64 with five-second warm-up followed by 30 seconds measured, repeated three times per level/topology.
- [ ] Keep per-process limits, cache/origin settings, observability and fresh measured client connections consistent, with no automatic retries. Explicitly disclose the doubled gateway CPU/admission/origin budget; this is deployment scaling, not equal-total-resource algorithm comparison.
- [ ] Report successful requests/second, total/failed requests, bytes/second, p50/p95/p99, origin attempts/peak concurrency, cache outcomes and resource peaks per run, with median and min/max across repetitions.
- [ ] Independently observe harness/controller saturation and include the previously accepted 128-client/60-second stress evidence as a separate stress result, not a peak-throughput claim. Repeat that case only if affected changes justify a rerun.
- [ ] Preserve commands, environment, quota/configuration/build identities, seeds/manifests, reset/warm-up steps and monitoring state. Retain failures/invalid runs and respect storage/evidence/reserve limits.
- [ ] Explain observed bottlenecks/variability without a fixed speedup or statistical-significance promise. Correctness/resource failure blocks acceptance of measurements until corrected or explicitly resolved.
