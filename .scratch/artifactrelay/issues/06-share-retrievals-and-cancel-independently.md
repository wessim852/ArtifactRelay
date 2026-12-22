# 06: Share overlapping retrievals with independent cancellation

**What to build:** Overlapping callers for one artifact share one gateway-local retrieval, while each client can cancel without disrupting other callers or leaving unlimited abandoned work.

**Blocked by:** 04 — Cache artifacts and recover from cache failures.

Status: ready-for-agent

- [ ] Coalesce only overlapping requests for the same digest within one gateway. Completed entries are removed, with result buffers retained only for active responders; no completed-result or negative cache is added.
- [ ] Bound active shared retrievals, including work with no remaining clients, at 32 with a three-second deadline. Bound admitted artifact requests through delivery separately at 32 and origin fetches/sockets at four.
- [ ] A new digest without shared capacity returns 503 immediately. An admitted caller can join an existing retrieval without consuming another shared/origin slot; capacity acquisition never queues.
- [ ] Canceling the initiating client, one waiter or all waiters does not cancel shared work automatically. Work ends at completion, its deadline or the approved shutdown-cancellation boundary.
- [ ] Explicit barriers hold one cold origin request while 32 admitted callers overlap; independently observe one origin attempt and correct verified results for remaining callers.
- [ ] Test abandonment, completion/deadline races, permit release, registry cleanup and five-second client budget handling. No distributed coordination or extra public testing endpoint is introduced.
- [ ] Exercise 32 independent held shared retrievals through the approved narrow component seam when lower origin/Redis limits would otherwise mask this bound; retain the externally observable assertions.
