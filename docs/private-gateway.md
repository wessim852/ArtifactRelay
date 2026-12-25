# Verified single gateway

Ticket 02 adds `cmd/gateway`. Build with the pinned Go 1.27.5 toolchain:

```sh
rtk go build -o /tmp/artifactrelay-gateway ./cmd/gateway
rtk proxy /tmp/artifactrelay-gateway /path/to/gateway.json
```

The command validates the origin and versioned membership configuration before
listening on port 8080. See [Cache routing](routing.md) for the JSON format added
in ticket 05. Deploy on the private Docker network without publishing this port.

Ticket 04 introduced the Redis cache behavior; see
[Verified single-owner cache](private-cache.md) for behavior and reproduction.

Ticket 06 adds [independent shared retrievals](shared-retrievals.md), so overlapping
requests for one digest share work within this gateway.

Candidates are read through a 1 MiB plus one detection-byte limit, then verified
with standard-library SHA-256 before any success headers or artifact bytes are
sent. Declared length never determines allocation. Empty artifacts return 200
with `Content-Length: 0`; absence still requires an origin attempt. Success uses
`application/octet-stream`, exact Content-Length and `Cache-Control: no-store`.

Validation runs in the approved order: native parsing/body, original target and
route, method, digest, unsupported features, admission, retrieval. Rejected bodies
cause connection closure without draining. HEAD errors omit body and length.
Errors are stable JSON codes without upstream details. Unexpected pre-commit
panics become 500; failed committed transfers abort without replacing the status.

Nonblocking permits cap admitted requests at 32 through delivery, origin fetches
and origin sockets/dials at four, and accepted incoming sockets at 64 including
idle/header reads. Dial permits remain owned until socket closure even if
cancellation races with dialing. Parallel IPv4/IPv6 fallback dialing is disabled
so it cannot multiply origin sockets. Acquisition never queues.

The two-second origin budget includes acquisition, headers, body and verification
and is capped by the request's remaining five-second budget. A socket write
deadline also bounds slow delivery. Header/idle timeouts are one/five seconds.
Origin calls use identity encoding, fresh connections and no environment proxy,
credentials, redirects, decompression or automatic replay. This ticket adds no
cache, coalescing, retries or negative caching. The origin remains a single point
of failure; full buffering trades streaming latency for the integrity invariant.

## Reproduce private integration

With Docker and the verified corpus at `artifacts/fixtures/corpus`, run:

```sh
rtk proxy python tools/gateway_demo.py
```

The harness reuses pinned builder/client identities from `origin_demo.py`, builds
both binaries and starts a disposable internal network. The read-only origin
uses 128 MiB/0.25 CPU; the read-only gateway uses 256 MiB/one CPU. Neither publishes
a host port. A separate Python client compares all 262 artifacts with the corpus
and checks errors. Evidence includes commands, image/container identities,
configuration, charged memory peaks, fixture snapshots and cleanup. Failed runs
are retained. This is functional evidence, not throughput or maximum-load memory
measurement.

## Evidence from 2026-12-22

- `artifacts/ticket02/artifactrelay-gateway-fd5e401b1603.json`: passed; 262 artifacts,
  266 HTTP attempts; gateway peak 13,074,432 bytes, origin peak 12,967,936 bytes;
  private network/caps/read-only mounts checked, fixtures unchanged, cleanup complete.
- `artifacts/ticket02/artifactrelay-gateway-72e974f7f834.json`: failed first probe
  used `digest` instead of the manifest's `sha256` field; resources were cleaned
  up. The field and dependency-readiness checks were corrected before the passing run.
- `artifacts/ticket02/gateway-tests.jsonl`: 61 focused test/subtest passes, zero
  failures/skips. Checks include no early delivery, bounded reads, fresh attempts,
  error-body nonconsumption, validation precedence, 32 slow deliveries, four origin
  fetches, 64 incoming sockets, disconnect cleanup, two-second stalled-origin and
  five-second blocked-delivery timeouts.
- `artifacts/ticket02/full-suite.jsonl` and `full-suite-commands.json`: pinned
  `go test -json ./... -count=1 -timeout=60s` passed 374 tests/subtests in all three
  packages, zero failures/skips, with isolated disposable Redis 8.12.2; Redis and
  its internal network were removed. `go vet ./...` passed.
- Post-commit review found one overbroad target guard: unknown `/other/` and a
  literal invalid digest character received the wrong stable errors. Three
  failing regressions reproduced it; the narrowed guard passed them.
  `gateway-tests-final.jsonl` records 64 focused passes and
  `full-suite-final.jsonl`/`full-suite-final-commands.json` record 377 full-suite
  test/subtest passes, zero failures/skips, with a new disposable Redis instance
  and complete cleanup. Final `go vet ./...` passed. The standards review had
  no findings; the spec review's one finding was corrected.

Tests use real HTTP/TCP except a deliberately panicking transport and failing
response writer for synthetic unexpected/committed failures. Those checks are
not live-origin observations. Full command records and fixture snapshots stay in
ignored local `artifacts/`, following the existing origin-harness convention.

## Native parser allowances

`MaxHeaderBytes: 8192` is a native setting, not an exact wire cutoff. Gateway tests
accepted 512-, 8,192- and 12,288-byte request heads (application 404) and rejected
16,384 bytes with native 431. Native rejection can reset a socket with unread
request bytes after its response head. An incomplete request line at the
one-second timeout produced native 400 and closure. Parser errors need not use
application JSON or `no-store`. These observations establish neither every
12,289-byte input's outcome nor another hop's behavior.

The existing full-suite feasibility test accepted an 8,192-byte origin response
head and rejected 8,193 with the same transport setting. Application entity reads
stop at 1,048,577 bytes; native TCP buffering can read ahead. An oversized
lengthless origin produced 1,048,615 observed wire bytes including its 38-byte
head; a declared huge length was rejected after 75 wire bytes. The read test allows
one native 4 KiB buffer beyond the bounded entity read and does not claim the
kernel received only that many bytes.

Detailed adversarial-origin campaigns remain ticket 03, sustained overload
campaigns ticket 07, proxy behavior ticket 08 and graceful draining ticket 09.
Race detection and performance benchmarks have not run in this ticket.
