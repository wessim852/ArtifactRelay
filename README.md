# ArtifactRelay

ArtifactRelay serves immutable files up to 1 MiB by SHA-256 digest. Two Go
gateways share three independent Redis caches behind NGINX. Each gateway
verifies the entire file before sending it, including on cache hits.

The local demo uses synthetic data on one trusted host. The host, NGINX and
origin are single points of failure. A digest identifies bytes. It does not
authenticate a publisher or grant access.

- [Start from an empty checkout](docs/walkthrough.md) to verify a hit, stop
  the origin and observe recovery. The same guide covers the dashboard and cleanup.
- [HTTP contract](docs/api.md) covers requests, error codes and native parser behavior.
- [Architecture and interview guide](docs/architecture.md) explains placement,
  cancellation, deadlines, resource limits and the three design decisions.
- [Evidence and experiments](docs/evidence.md) identifies the tested revisions,
  accepted runs, failures and remaining limits.

The API listens on loopback at port 8080. The optional dashboard uses loopback
port 3000. Gateway, origin, Redis, health, metrics and fault controls stay private.
