# Verified single-owner cache

Ticket 04 introduced the Redis cache. Ticket 05 replaces the positional arguments
with a strict JSON configuration; see [Cache routing](routing.md).

```sh
rtk proxy /tmp/artifactrelay-gateway /path/to/gateway.json
```

For this one-owner demo, the harness generates a configuration containing one
member. Configuration is validated before listening; startup does not require
Redis reachability. Deploy Redis
privately using `config/redis.conf`, a read-only root/configuration, no persistent
volume or published port, and a 256 MiB/0.5 CPU container cap. The existing
gateway profile remains 256 MiB/one CPU.

The gateway issues one direct read-only `EVAL` to the selected owner. The
script checks `STRLEN` before `GET` atomically, returning no oversized bytes.
An absent key differs from a present zero-byte value. Every returned candidate
is verified before delivery. Wrong-type, corrupt, oversized, missing,
disconnected, unavailable and exhausted-pool reads fall back to one origin
attempt under its existing verification and error rules. There is no read
retry, alternate owner, script-loading path or invalid-byte delivery.

The Redigo 1.9.3 pool counts in-flight dials, active and idle connections against
eight slots, with no capacity waiting or prewarming. Parallel IPv4/IPv6 dialing
is disabled. Each read has one 100 ms parent-capped budget spanning acquisition,
I/O and verification; a deadline check follows verification. A verified origin
result receives at most one separate 100 ms best-effort `SET` to the same owner.
Failed writes preserve success and full pools skip the write. Entries have no
TTL. Local cancellation closes I/O; it cannot revoke remote Redis execution.

## Reproduce

With Docker, the pinned images, populated `.cache/go-mod` and the existing
verified corpus at `artifacts/fixtures/corpus`:

```sh
rtk proxy python tools/cache_demo.py
rtk proxy python tools/cache_checks.py
```

The demo reuses the private gateway harness and starts one gateway, one Redis
owner and one synthetic five-byte HTTP/1.1 origin. Independent origin logs and
Redis command statistics must show two reads, one refill and one origin attempt
for the cold/warm pair. It checks resource caps, read-only mounts, private
networking, memory peaks, unchanged corpus and cleanup. This demonstrates the
day-three vertical slice; it is not a latency benchmark or full-topology proof.

The checks use an owned disposable Redis with the production profile. They run
focused gateway HTTP integration tests three times with the race detector,
`go vet`, and the full race-enabled suite once. The full suite runs packages
serially because fault tests modify Redis configuration and clients. Tests
independently observe origin attempts, stored values, EVAL counts and socket
dials. A private TCP proxy gates real Redis replies to hold eight reads and
checks immediate fallback plus idle-socket reuse. Raw TCP stalls/cancellation
tests check local cleanup and timeout behavior. The oversized setup temporarily
raises the seeding limit and restores it before production retrieval; setup
errors fail separately from retrieval assertions.

The check runner uses this NixOS host's existing GCC and a read-only `/nix/store`
build mount because the pinned Alpine Go image lacks GCC. Application containers
do not receive that mount. Build/test containers use 1 GiB/two CPUs, outside the
measured runtime profiles. This race setup needs adaptation on another host.

## Evidence from 2026-12-23

- `artifacts/ticket04/artifactrelay-gateway-a3b6613d536e.json`: passing cold/warm
  binary demo; two EVALs, one SET, one independently logged origin attempt.
  Charged peaks: gateway 7,655,424 bytes, origin 20,271,104 bytes, Redis
  15,556,608 bytes. Resource/private-network/read-only checks passed; fixtures
  unchanged and cleanup complete.
- `artifacts/ticket04/artifactrelay-cache-checks-ed566a754e0d/`: focused race
  checks passed 57 tests/subtests across three repetitions; full race suite
  passed 422 tests/subtests in three packages. Zero failures/skips; vet passed.
  This initial full-suite run used parallel packages; subsequent reproduction
  serializes them to avoid interference between configuration-changing probes.
  The retained `commands.json` records exact commands and cleanup.
- Oversized gateway retrieval allocated 63,176–65,016 bytes across the gateway,
  HTTP client and small origin after seeding an 8 MiB cache value. The payload
  was rejected before transfer. Stalled reads plus failed refills took
  203–206 ms under race instrumentation, exercising two separate 100 ms budgets.
- `artifacts/ticket04/artifactrelay-gateway-4d31d728e87a.json`: retained failed
  first demo, caused by the synthetic origin's HTTP/1.0 default; corrected to
  HTTP/1.1. The gateway correctly rejected it. Cleanup completed.
- Initial race attempts were blocked by disabled CGO and then missing GCC;
  only the later host-assisted runs above count as passing race evidence.

Evidence is local and ignored by Git. No hosted CI was run. Multi-owner routing,
coalescing, the proxy topology and sustained eviction/load acceptance remain
with their later tickets. A cache outage can increase origin load, bounded here
by the existing origin permits rather than retries or a negative cache.
