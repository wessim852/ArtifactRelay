# 04: Cache artifacts and recover from cache failures

**What to build:** One gateway transparently serves verified Redis hits and falls back to the origin when its single configured cache owner cannot supply valid content.

**Blocked by:** 02 — Retrieve verified artifacts through one gateway.

Status: ready-for-agent

- [ ] Demonstrate cold retrieval followed by a verified hit without an origin attempt. Verify cached content before delivery; valid empty content is a hit, while a missing empty-digest key still requires origin retrieval.
- [ ] Use pinned Redigo and one direct atomic read-only EVAL that checks length before GET, distinguishes missing/empty and returns no oversized payload. Do not add EVALSHA/script-loading retries.
- [ ] Recover from missing, corrupt, oversized and wrong-type values and unavailable/disconnected Redis using at most one owner read and one origin attempt. Never serve invalid cached bytes.
- [ ] Write only verified content back to the same owner on a bounded best-effort basis. A failed write cannot invalidate verified success; do not select an alternate owner or retry the operation.
- [ ] Bound cache operations at 100 ms including the agreed acquisition/I/O/verification phases and cap total active/idle Redis sockets at eight with no capacity waiting. Close locally canceled connections without promising remote command revocation.
- [ ] Configure Redis with 64 MiB maxmemory/allkeys-lru, no TTL/persistence, maxclients 64, aggregate client threshold 32 MiB, normal output hard limit 4 MiB/no soft limit, query buffer 4 MiB and bulk argument 1 MiB; run within 256 MiB/0.5 CPU.
- [ ] Focused integration tests independently observe cache/origin outcomes and bounded oversized-read allocation. Any temporary test-only oversized seeding allowance is restored before the production read under test, with setup failures preserved separately.
- [ ] Provide the reproducible one-gateway/one-owner vertical-slice demonstration required by day 3; an unmet milestone triggers an explicit planning decision.
