# 02: Retrieve verified artifacts through one gateway

**What to build:** A client can retrieve a supported artifact through one gateway and receive only complete, verified content or the approved stable error response.

**Blocked by:** 01 — Serve immutable fixtures from the private origin.

Status: ready-for-agent

- [ ] Support GET on the canonical artifact route with exactly 64 lowercase hexadecimal digest characters. Return 200, application/octet-stream, exact Content-Length and Cache-Control: no-store only after complete size/digest verification.
- [ ] Cover ordinary, absent, zero-byte and exact-1-MiB artifacts. Enforce actual bytes with at most one extra detection byte; never allocate according to an untrusted declared length or send artifact bytes before verification.
- [ ] Implement the approved target/route/method/feature precedence: reject queries, encoded/dot/repeated/trailing path aliases, invalid digests, ranges and conditional requests; preserve 404 unknown-route behavior and avoid redirects.
- [ ] Reject positive Content-Length or Transfer-Encoding without draining, subject to earlier native-parser rejection. Unsupported methods return 405/Allow: GET; HEAD errors are bodyless and omit Content-Length.
- [ ] Validate one fixed HTTP origin base URL with no userinfo, query, fragment or non-root path. Use canonical digest requests, identity encoding, no environment proxy, redirects, credentials or origin connection reuse.
- [ ] Apply the two-second origin and five-second gateway-request budgets, bounded 32 admitted requests, four origin fetches/sockets and 64 incoming sockets; close excess raw connections or reject excess admitted work without queues. Use one-second header and five-second idle timeouts and native request-head settings targeting 8 KiB.
- [ ] Map absence, invalid artifact, origin failure, overload, timeout and unexpected failure to the approved stable statuses/codes without leaking upstream bodies or internal details. Terminate an already-committed failed transfer rather than replacing its response.
- [ ] Run privately within 256 MiB/one CPU with focused direct-HTTP tests proving responses, bounded reads and no early artifact delivery. Record commands, identities, observations and unresolved native-parser allowances.
