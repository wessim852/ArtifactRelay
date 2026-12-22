# Private fixture origin (ticket01)

The fixture tool now accepts `serve DIRECTORY`. It verifies the entire approved
version-1 corpus before listening on port 8080, reusing the generator's actual
size/digest, regular-file, manifest and 320 MiB budget checks. It does not generate,
copy or preload the corpus.

`GET /artifacts/{digest}` accepts exactly 64 lowercase hexadecimal characters and
returns complete identity bytes with status 200, `application/octet-stream`, exact
`Content-Length` and `Cache-Control: no-store`. Empty artifacts work. Range requests
still return the complete file. Missing or noncanonical paths return 404; other
methods return 405 and close the connection; GET bodies return 413 and close it.
Errors contain
only a stable JSON error code. There is no manifest endpoint, directory listing,
upload, caller-selected source or fault-control interface.

The handler streams an open file using Go's bounded copy machinery. A read/write
failure after headers aborts the connection. Header waiting is bounded to one
second, response writes to five seconds and idle connections to five seconds.
The native header parser limit is 8,192 bytes with Go's parser allowance, not an
exact wire-byte limit or the future gateway's connection/admission policy.

The corpus must stay immutable throughout serving. Startup verification and the
read-only bind mount establish that contract; they do not defend against a host
operator replacing files behind the mount. Gateway verification is a separate ticket.

## Reproduce the isolated demonstration

From the project root, with Docker and Python 3.11 or newer available:

```sh
rtk proxy python tools/origin_demo.py
```

The script uses already-acquired digest-pinned Go 1.27.5 and Python 3.11 images.
It builds a static binary using the existing Go build cache. Build resources are
separate from the origin's runtime envelope. It never generates or overwrites the
baseline corpus; see [fixtures.md](fixtures.md) for out-of-band fixture tooling.

It creates a uniquely named internal Docker network and starts the origin with no
published port, read-only root/binary/corpus, an unprivileged user, dropped
capabilities, a 128 MiB memory and swap-total limit, and 0.25 CPU. The runtime uses
`GOMEMLIMIT=96MiB` and `GOMAXPROCS=1`; the container supplies the hard memory boundary.

A separate Python client compares all 262 responses against baseline bytes,
sizes and manifest digests. Seven further requests check absent artifacts,
manifest privacy, uploads, caller-selected sources, whole-file Range behavior,
GET bodies and escaped paths: 269 HTTP attempts total, without redirects/replays.
Readiness uses TCP connections before HTTP requests. The script checks runtime
settings and compares every baseline file's hash, size and mode before and after.

It removes only its named container/network and owned build temporary, including
on probe failure, and retains JSON evidence under `artifacts/ticket01/`. Cleanup
failures make the run fail. An external kill or host crash can prevent cleanup;
the evidence's unique name identifies owned resources. Existing caches, baseline
data and unrelated resources are preserved.

## Executed evidence — 2026-12-22

- `artifacts/ticket01/artifactrelay-origin-2f4b9389a477.json`: final demonstration passed,
  262 artifacts and 269 requests verified, baseline unchanged, owned resources
  removed. Charged cgroup memory peak: 12,685,312 bytes, including startup and the
  `docker exec` measurement. This is one observed run, not a load/headroom guarantee.
- `artifacts/ticket01/typecheck.json`: pinned `go vet -mod=readonly ./...` passed,
  including Go typechecking.
- `artifacts/ticket01/full-suite-final.json`: pinned
  `go test -mod=readonly -json -count=1 ./...` passed both packages against a
  dedicated live Redis with approved feasibility limits. There were 313 passing
  test/subtest events, zero failures and zero skips. Owned resources removed.
- Focused origin tests passed after the initial compile failure for the missing
  constructor. They observe exactly 262 incoming requests for 262 successful
  retrievals and reject corrupted/missing startup corpora. Existing generator and
  probe results remain separate preliminary evidence.
- Independent source reviews: specification review found no gaps. Standards review
  identified implicit draining of rejected POST bodies; a real TCP test reproduced
  the timeout, then passed after rejected methods were changed to close connections.
  The reviewer confirmed the fix. `focused-tests.json` retains final focused results.
  Earlier full-suite and demonstration evidence is retained alongside final runs.

Race detection and saturation/slow-consumer load measurements were not run for
ticket01. Full application acceptance and benchmark campaigns remain unverified.
At the implementation handoff, this directory had no `.git` metadata, so source
reviews were performed instead of a commit-based review. Git initialization and
publication were subsequently authorized by the user.
