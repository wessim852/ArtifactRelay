# 12: Demonstrate placement and planned membership maintenance

**What to build:** A learner can reproduce and explain artifact distribution/remapping and perform a planned membership change without adding live coordination or exceeding the cache-node envelope.

**Blocked by:** 10 — Reproduce dependency failures with the bounded harness.

Status: ready-for-agent

- [ ] Use 10,000 seeded simulated artifact identifiers to measure deterministic mapping, distribution and ring-versus-modulo remapping without generating more disk artifacts.
- [ ] Offline three-to-four addition moves keys only to the added node; four-to-three removal moves only keys previously assigned to the removed node. Verify all mapping properties and report measured distribution rather than promising equal load/bytes.
- [ ] Reordered node lists preserve ownership/canonical fingerprints; endpoint-only changes preserve positions but alter fingerprints; membership/schema/algorithm changes follow the approved validation/fingerprint contract.
- [ ] Demonstrate unavailable members remaining configured, with origin fallback and no automatic owner replacement, replicas, migration or live consensus.
- [ ] Live maintenance uses three-to-two-to-three cache nodes. Stop all gateways, install one validated versioned configuration and restart consistently; new owners refill on demand. Do not add a fourth live Redis container.
- [ ] Record before/after membership versions, fingerprints, mapping outcomes, real retrieval/refill observations, downtime and owned cleanup. Preserve source artifacts and resource limits.
