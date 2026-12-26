# Independent shared retrievals

`cmd/gateway/shared.go` coordinates overlapping requests for one digest within a
gateway. A mutex protects admission and the active registry; a completion channel
publishes one immutable result to all callers. Registry entries disappear at
completion, before waiting callers resume. Later requests start a fresh attempt;
there is no completed-result or negative cache in the gateway.

Each admitted caller waits with its own HTTP context and five-second total
request budget. The shared goroutine owns a separate three-second context, so
canceling the initiating client, another waiter or every client leaves shared
work running until completion, its deadline or forced shutdown. This accepts
bounded unwanted work instead of introducing waiter-counting cancellation races.
The lifecycle follows ADR 0003 and the [gateway drain](private-gateway.md#gateway-lifecycle).

The registry admits at most 32 active digests, including work abandoned by all
clients. A new digest at capacity returns `503 overloaded` without queuing; an
already admitted caller can still join existing work. Existing bounds remain
separate: 32 HTTP requests through delivery, four origin operations/sockets,
eight Redis sockets per node, and the nested cache/origin budgets. Shared work
performs one cache-aside retrieval, with at most one selected-owner read and one
origin attempt. Separate gateways can still retrieve the same digest twice.

Completion publishes only a verified result from the existing retrieval path.
The coordinator discards a result that arrives at or after its deadline. A panic
in the worker becomes the existing sanitized `500 internal_error`, wakes waiters
and removes the entry. A canceled caller cannot receive success merely because
completion is also ready. Result bytes remain reachable only by the worker and
active responders after registry removal.

## Verification

With the pinned Go toolchain:

```sh
rtk go test -race ./cmd/gateway -run 'TestSharedRetrieval|TestGatewayShared' -count=3
```

Tests hold a cold HTTP origin behind an explicit barrier while 32 requests are
admitted, observe one origin attempt, cancel the initiator, a waiter or all
callers, and verify remaining responses. They also check immediate request
rejection and origin permit reuse. The approved component seam holds 32 distinct
retrievals independently of lower dependency caps; it checks abandonment,
joining at capacity, deadline expiry, fresh attempts after success/failure,
and simultaneous ready completion/cancellation. The HTTP test additionally
injects a synthetic transport panic after the controlled origin reply and checks
sanitized errors for all waiters followed by a successful fresh attempt.

The cache-capacity test uses eight distinct digests so coalescing cannot hide the
Redis socket bound. Run it against a disposable Redis configured with
`config/redis.conf` via `ARTIFACTRELAY_REDIS_ADDR`; it changes test data and inspects
server statistics. Full-suite routing tests additionally require the environment
documented in [Cache routing](routing.md). The existing slow-client tests cover
the five-second delivery deadline and retention of request slots through writes.
