# Origin fault acceptance

Ticket 03 exercises the existing verified gateway at its HTTP boundary. The
gateway implementation already handles these faults; this ticket adds repeatable
fault generation and acceptance evidence rather than another parser or retry layer.

Run the private campaign with Docker and the verified fixture corpus present:

```sh
rtk proxy python -u tools/origin_faults.py
```

The campaign reuses `gateway_demo.py` and its pinned Go/Python images. Each of
three repetitions creates a new internal network, one gateway and one replacement
origin per scenario. The origin retains 128 MiB/0.25 CPU and the gateway retains
256 MiB/one CPU, with read-only mounts, no published ports, no extra capabilities
and bounded process counts. Only the owned containers/network are removed.
The normal corpus origin is not started alongside the replacement.

Faults apply only to the selected `hello` digest. Configuration is a fixed local
table in `origin_faults.py`, without a network fault-control endpoint. Fault bytes
are generated in bounded memory; the corpus is mounted read-only and hashed
before/after each run. No fixture files are modified or copied.

Each clean scenario sends three sequential requests. The independent Python
client checks exact stable JSON errors, status, `no-store` and elapsed time:

| Scenario | Expected outcome |
| --- | --- |
| Valid 404, including an unconsumed stalled error body | 404 `artifact_not_found` |
| Immediate 500, redirect, refusal, premature body close | 502 `origin_failure` |
| Same-length corruption, oversized declared/actual content | 502 `origin_invalid_artifact` |
| Delayed headers, stalled/slow body, cumulative header/body delay | 504 `retrieval_timeout` |

Timeout observations must fall within 1.8–2.2 seconds; this epsilon does not
extend the two-second runtime budget. Immediate cases must complete within one
second, including oversized declarations and withheld error bodies. Origin-side
request/closure logs prove exactly three attempts on distinct connections (zero
received requests for refusal); no redirect destination is requested. A separate
Go test counts exactly one native dial per refused retrieval. Repetition proves
fresh attempts without negative caching or cooldowns, not a requests-per-second
guarantee. The fixture origin remains a single point of failure.

`cmd/gateway/fault_test.go` verifies exact 8,191/8,192/8,193-byte response heads,
counting the status line, headers and delimiters. It also checks the cumulative
origin budget and a shorter 250 ms parent context through the gateway handler.
The parent-context check uses an HTTP recorder; it establishes handler behavior,
not delivery after a real socket's write deadline has expired.
`origin_test.go` covers announced/unannounced trailers, informational responses,
unsupported encoding/protocol, malformed/truncated framing and parser validation
before an apparent 404, plus identity, lengthless and chunked successes.
Existing tests retain empty/exact-limit verification, actual-read bounds and
verification before delivery. The application reads at most 1 MiB plus one
detection byte; native TCP read-ahead has its separately recorded 4 KiB allowance.

Every UUID-named record under ignored `artifacts/ticket03/` retains configuration,
commands (including unsuccessful commands), client observations, origin events,
image/container identities, effective limits, charged memory peaks, fixture
snapshots and cleanup errors. Unexpected native-component behavior fails the
campaign; investigate it and obtain an explicit contract decision before changing
the parser, expectations or dependent work. Evidence describes synthetic faults,
not a production-origin or performance measurement.

## Evidence from 2026-12-23

`artifacts/ticket03/campaign-summary.json` indexes 48 passing isolated runs:
an initial pass and three clean repetitions of all 12 scenarios. Their 144 client
requests produced 132 observed origin requests; the 12 refused retrievals reached
no origin listener. Every non-refused scenario recorded three distinct origin
connections and their closure. No failed campaign runs or cleanup errors occurred,
and all before/after fixture snapshots matched.

Timeout observations ranged from 2.000977 to 2.004080 seconds; immediate failures
ranged from 0.000772 to 0.011140 seconds. Maximum charged memory peaks were
30,416,896 bytes for the capped Python fault origin and 12,861,440 bytes for the
gateway. These are isolated functional observations, not load-test limits.

`full-suite.jsonl` and `full-suite-commands.json` record 403 passing test/subtest
events, zero failures/skips, using pinned Go 1.27.5 and a new disposable capped
Redis instance. `go vet ./...` passed and Redis/network cleanup completed.
The final normal demo, recorded at
`artifacts/ticket02/artifactrelay-gateway-b6e04594af50.json`, independently verified
all 262 artifacts with matching fixture snapshots and complete cleanup.
`head-boundary.json`, `protocol.json`, `continue.json`, `deadlines.json`,
`refused-dials.json` and `gateway-fault-tests.json` retain focused checks;
the full suite includes the final expanded cases. Existing gateway behavior
passed these new acceptance tests without a production-code fix.

Race execution remains unrun: `race.json` records the initial CGO-disabled
attempt, and `race-cgo.json` records the explicitly enabled attempt failing to
build because the pinned image has no `gcc`. Neither is a passing race check or
a failing runtime test. Performance and sustained-overload campaigns remain
separate tickets.

The independent specification review identified missing isolated acquisition and
verification-boundary deadline coverage. Follow-up tests add a 900 ms pause
before delegating the real native dial plus a 1,300 ms origin header delay, and
wrap a real origin body with a synthetic pause after complete input at EOF until
the origin deadline expires. The latter proves a valid, fully read candidate
cannot become success after verification; it does not measure CPU hash preemption.
Both returned only timeout JSON at approximately two seconds. Their initial run
failed because the reused raw test client had a one-second read deadline;
`deadline-review-fix.json` preserves it and `deadline-review-fix-final.json`
records both passing with an explicitly bounded three-second HTTP test client.
The full suite and vet were rerun after this review fix with a new disposable
Redis instance; the final results above include both tests.
