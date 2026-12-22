# 14: Measure reproducible cold-versus-warm retrieval

**What to build:** A learner can compare verified paired cold/warm artifact retrievals under disclosed synthetic conditions and explain the measured costs without a required speedup claim.

**Blocked by:** 13 — Pass repeated correctness and resource acceptance.

Status: ready-for-agent

- [ ] From empty disposable caches, request each of the 256 distinct 1 MiB artifacts sequentially, immediately repeating each artifact for its paired warm observation. Independently verify bytes, cache outcome and origin counts instead of assuming a hit.
- [ ] Repeat the complete series three times with zero injected delay and three times with 100 ms injected origin-header delay. Record the reset, seed/manifest and ordering, and disclose delay as synthetic rather than production-network evidence.
- [ ] Keep actual service/harness limits, fresh measured connections, default client guards, monitoring/logging state and no-retry behavior recorded and consistent. Do not claim the full corpus fits in the combined cache capacity.
- [ ] Preserve per-run latency observations/distributions, p50/p95/p99, successes/failures, bytes, origin/cache outcomes and resource peaks, plus median and min/max across repetitions. Explain descriptive/unstable percentiles without statistical-significance claims.
- [ ] Preserve failures/invalid runs and link every result to commands, build/image/configuration identities and environment. Stop on correctness/resource/reserve violations rather than interpreting them as merely slow benchmark results.
- [ ] Produce a bounded retained report with no fixed speedup target; invalidate/rerun measurements affected by subsequent changes and retain previous evidence.
