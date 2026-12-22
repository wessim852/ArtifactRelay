# 10: Reproduce dependency failures with the bounded harness

**What to build:** An operator can run isolated, reproducible failure scenarios and inspect independent evidence of correct retrieval, bounded failure and recovery without affecting other projects.

**Blocked by:** 08 — Retrieve through two gateways behind NGINX; 09 — Drain and restart gateways predictably.

Status: ready-for-agent

- [ ] Assemble the existing scenario checks into the approved private harness with explicit seeds/configuration, barriers, expected outcomes and actual results. Exercise cache loss, origin loss, one gateway loss and combined cache/origin loss separately.
- [ ] Exercise corrupt, oversized and wrong-type cache values, best-effort write failure, eviction/refill and Redis client-pressure disconnects. Prove one selected-owner read/at most one origin attempt and no failure-driven membership changes.
- [ ] Reuse the controlled origin/protocol faults and lifecycle checks without modifying the immutable corpus, adding public fault toggles or running multiple normal/replacement origins together.
- [ ] Run at most one harness within 512 MiB/two CPU, 128 load clients and eight diagnostic sockets, with bounded streamed verification, default ten-second client guards and no automatic retries. Document bounded slow-client overrides and distinguish diagnostic sockets from load sockets.
- [ ] Keep Docker control in the trusted host orchestrator; grant no application/harness Docker socket, privilege, host networking or published harness port. Track owned containers, networks and volumes explicitly.
- [ ] Capture independent origin/coalescing/attempt observations and boundary events; logs or scrape snapshots alone cannot prove transient maxima. Record setup failures separately from product failures.
- [ ] Check storage category usage, expected writes and the two-GiB host reserve before runs; bound capture and preserve failure/invalid-run evidence. Stop or record incomplete execution if the envelope is threatened.
- [ ] Reset/restore only the owned baseline and verify cleanup after every scenario, retaining commands/build/configuration identities, timings and outcomes. Do not prune shared resources or erase failed runs.
