# 08: Retrieve through two gateways behind NGINX

**What to build:** Clients retrieve artifacts through one loopback proxy backed by two gateways, with predictable errors and recovery when a gateway transport fails or its address changes.

**Blocked by:** 05 — Route artifacts across three cache nodes; 07 — Remain bounded during overload and dependency stalls.

Status: ready-for-agent

- [ ] Run two gateways and three cache nodes behind pinned NGINX on the private deployment network. Publish only the API proxy on loopback at this stage; do not forward internal health/metrics/control routes.
- [ ] Configure one worker/256 connection slots, a global 64 processed-artifact-request bound, round robin, 32 active upstream sockets per gateway and four idle upstream sockets across the group. Verify effective descriptor limits and no capacity queue.
- [ ] Use one-second headers/five-second idle, 200 ms upstream connect, one-second upstream-send inactivity, six-second upstream-read inactivity and five-second client-send inactivity timers. Disable upstream retries, proxy cache, disk buffering and response transformation.
- [ ] Verify original target/framing guards and the complete API edge cases through both proxy and direct gateway. Document per-hop native head/line/field allowances, normalization effects, proxy-added headers and native statuses.
- [ ] Preserve gateway-generated statuses/JSON. Generated pre-commit no-capacity/no-peer/connect/protocol failures return 503 proxy_unavailable; upstream timeout returns 504 proxy_timeout. After commitment, terminate rather than replace the response.
- [ ] A transport failure excludes that peer for two seconds without replaying the failed request; gateway application 502/503/504 responses do not evict it. Independent attempt counts prove the no-replay behavior.
- [ ] Runtime DNS uses one-second validity and 200 ms resolver timeout. Recreate a gateway with a new address and recover through real requests without restarting the survivor or proxy; claim no exact recovery SLA.
- [ ] Synchronize 16 cold callers per gateway so both miss before publication and independently observe exactly two origin attempts; do not mistake simultaneous client launch for simultaneous misses.
- [ ] Verify NGINX's 32 MiB/0.25 CPU cap and all existing component caps. Record the day-7 core demonstration and explain why proxy inactivity timers are not a public five-second total transfer deadline.
