# Content identity and verification before delivery

ArtifactRelay uses immutable whole files identified by their SHA-256 digest and
verifies the complete artifact before sending artifact bytes, including on cache
hits. This excludes naming/discovery and partial delivery, but gives a simple
integrity invariant; the 1 MiB limit and bounded concurrency contain the resulting
buffering cost. The source origin remains outside
ArtifactRelay's publication scope.

The gateway limits origin reads to 1 MiB plus one byte for oversize detection.
A cache hit also requires a fresh digest check. The synthetic fixture origin
validates its corpus before listening, and the client probe checks the bytes
again. The digest establishes identity given a trusted identifier. It provides
no publisher authentication. See the [HTTP contract](../api.md) and
[origin-loss walkthrough](../walkthrough.md#demonstrate-failure-and-recovery).
