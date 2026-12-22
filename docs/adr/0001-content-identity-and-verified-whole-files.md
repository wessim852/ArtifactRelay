# Content identity and verification before delivery

ArtifactRelay uses immutable whole files identified by their SHA-256 digest and
verifies the complete artifact before sending artifact bytes, including on cache
hits. This excludes naming/discovery and partial delivery, but gives a simple
integrity invariant; the 1 MiB limit and bounded concurrency contain the resulting
buffering cost. Accepted in [D1–D5](../design.md); the source origin remains outside
ArtifactRelay's publication scope.
