# ArtifactRelay

ArtifactRelay delivers small immutable whole files through its own HTTP API,
with a focus on distributed caching and failure handling.

## Language

**Artifact**:
A small immutable file retrieved as a whole and identified by the SHA-256 digest
of its exact bytes, with a maximum supported size of 1 MiB (1,048,576 bytes).
_Avoid_: Chunk, package

**Artifact identifier**:
The SHA-256 digest of an artifact's exact bytes. Demo clients obtain known
identifiers out of band, without naming or discovery through ArtifactRelay.
_Avoid_: Filename, version tag

**Origin**:
The single predefined trusted HTTP source from which ArtifactRelay retrieves
artifacts. Its files are populated outside ArtifactRelay.
_Avoid_: Upload endpoint, caller-supplied URL

**Gateway**:
The service entry point that coordinates retrieval of a verified artifact for
a client. Each gateway has its own active requests and shared retrievals.
_Avoid_: Origin, cache node

**Cache node**:
A replaceable store of artifact copies assigned to it by the routing configuration.
_Avoid_: Origin, replica

**Cache owner**:
The cache node selected for an artifact under a particular routing configuration.
_Avoid_: Healthy node, fallback node

**Membership**:
The configured set of cache nodes participating in artifact placement.
A member can be unavailable without leaving that set.
_Avoid_: Currently reachable nodes

**Shared retrieval**:
One active attempt to obtain an artifact within a gateway, whose result can serve
multiple overlapping client requests.
_Avoid_: Distributed lock, client request

**Fixture artifact**:
A synthetic artifact with known bytes and an expected identifier, used in
reproducible tests and demonstrations.
_Avoid_: Production dataset

**Fault-injection scenario**:
A controlled test that introduces a specified failure and compares the resulting
behavior with an expected outcome.
_Avoid_: Random crash, production incident
