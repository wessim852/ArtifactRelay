# Engineering revision notes

Initial review on 2026-12-27 from the local learning record for tickets 01–10.
The dates below refer to the recorded work. Pending prompts await an answer.

## Concepts covered

| Tickets | Transferable concepts | Evidence |
| --- | --- | --- |
| 01–03, Dec 22–23 | Content identity, verification before delivery, bounded streaming, HTTP framing and cumulative deadlines | Familiarity reported. Independent recall pending. |
| 04, Dec 23 | Atomic cache reads, integrity checks, connection ownership and best-effort writes | Partial explanation of atomicity and integrity. See the revision prompt below. |
| 05, Dec 23 | Consistent hashing, fixed membership and configuration identity | Demonstrated stable placement, origin fallback and the distinction between a node ID and its endpoint. |
| 06–09, Dec 26 | Goroutine lifetimes, cancellation, coalescing, admission limits, proxy failures and graceful shutdown | Teaching requested for goroutines and contexts. Readiness reported. Independent explanations pending. |
| 10, Dec 26 | Barriers, independent observations, bounded failure and recovery | Readiness reported. Recall of attempt accounting pending. |
| 11, Dec 27 | Counters, gauges, histograms, bounded labels and monitoring independence | Readiness reported after the Go instrumentation handoff. Independent recall pending. |

## Misconception to revisit

**Ticket 05, Dec 23 — local health and global placement.** The user initially
predicted that two gateways could never select different owners. If one gateway
removes B and the other keeps it, a key assigned to B can move to C on the
first ring alone. With fixed membership both still select B. The user then
correctly predicted that the gateway unable to reach B fetches from the origin
while the other reads from B. Recheck the divergent-ring case with a different
key and ask for both owners explicitly.

## Revision queue

Use these prompts at the next relevant opportunity. Record the answer and
next interval here after each review.

| Ticket | Gap or pending check | Recall prompt |
| --- | --- | --- |
| 04 | The answer linked atomicity to preventing changes and verification to detecting changed bytes. The size-check race and digest comparison need a fresh explanation. | A writer replaces a value between a length check and a read. What can the reader receive, and what does comparing the bytes with the requested digest establish? |
| 05 | Distinguish logical ownership from retained cache contents. | A node restarts empty with the same ID. Which keys belong to it, and how does the first request recover the bytes? |
| 06, 09 | Shared work lifetime, cancellation and shutdown remain unverified. | The initiating client disconnects, a second caller is still waiting and shutdown begins. Which work can continue and what bounds it? |
| 07, 08 | Concurrency versus rate and gateway-local sharing need independent recall. | Why can fast failures produce a high request rate under a fixed concurrency cap? What changes when callers split across gateways? |
| 10 | Attempt accounting is awaiting a first answer. | When the origin is stopped, why can the gateway record one attempt while the origin records zero requests? |
| 11 | Explain the measurement boundaries and cleanup of concurrent work. | Two callers share one fetch and one cancels. Which counters change, when do the gauges fall, and what can a five-second scrape miss? |
| 14, Dec 27 | Demonstrated per-request hit attribution through a gateway hit increment and unchanged origin count. Revisit at the next performance review. | If an immediate repeat is faster but the hit count stays flat, what would you check before calling it a cache hit? |
| 13, Dec 27 | Demonstrated the distinction between sharing and later cache hits. With 32 successes and 20 joins, the user identified 11 possible cache hits and required 31 joins before release. Revisit at the next concurrency review. | All 32 slots are occupied, but the join counter is still 30. What might the last caller be doing, and what happens if the origin is released now? |
| 13, Dec 27 | The manual stress runs passed. Independent interpretation of saturation evidence is pending for the performance review. | The generator reports zero throttled periods while NGINX rejects requests. What would you measure to locate the bottleneck and explain the observed delivery rate? |
| 12, Dec 27 | Planned membership changes and retained cache contents. The exercise passed. Independent explanation is pending. Revisit at the next routing review. | One gateway uses version 2 and the other still uses version 1. The artifact moves from C to A in version 2. C is unreachable and A is empty. Which owner does each select, and where can each write the verified bytes? |
