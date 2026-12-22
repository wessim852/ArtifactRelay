# 03: Reject faulty origin responses safely

**What to build:** A client receives predictable bounded failures when the origin sends invalid content or protocol responses, while the original fixtures remain intact.

**Blocked by:** 02 — Retrieve verified artifacts through one gateway.

Status: ready-for-agent

- [ ] Exercise isolated, explicitly configured origin 404/500/redirect, delayed headers, slow/stalled bodies, premature close, same-length corruption and oversized declared/actual bodies. Retain the origin resource envelope and allow at most one replacement fault origin per scenario.
- [ ] Prove the exact 8 KiB total origin response-head boundary using status-line/header/delimiter bytes. Reject informational responses, announced/unannounced trailers, unsupported encoding and malformed/truncated framing without an unplanned custom parser.
- [ ] Accept supported identity responses with correct optional Content-Length, including bounded lengthless/chunked bodies. Reject declared oversize promptly and read no more than 1 MiB plus one detection byte.
- [ ] Treat parsing/transport validity before an apparent status; map valid absence, unsupported status/protocol, invalid content and deadline expiry to the approved distinct outcomes. Do not consume or relay error bodies.
- [ ] Independently observe at most one origin attempt per retrieval, with no reused origin connection, redirect following or hidden replay. Close incomplete/unconsumed/invalid responses.
- [ ] Test the two-second origin budget across acquisition, headers, body and verification, capped by remaining parent time; late content cannot become success. Preserve invalid-body failures without sending artifact bytes.
- [ ] Repeated immediate 500, connection refusal and absence produce fresh independent attempts without retries, negative caching, cooldowns, breakers or a requests-per-second promise.
- [ ] Preserve fault configuration, timing, expected/observed outcomes and failed attempts. A native-component contract mismatch stops dependent work for an explicit decision.
