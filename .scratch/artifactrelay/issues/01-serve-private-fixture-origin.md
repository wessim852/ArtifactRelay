# 01: Serve immutable fixtures from the private origin

**What to build:** An operator can start a private HTTP origin and retrieve the existing verified synthetic artifacts without modifying or preloading the corpus.

**Blocked by:** None (can start immediately).

Status: ready-for-human

- [x] Reuse the existing version-1 generator, manifest and 262-artifact corpus; verify actual digests/sizes before serving and preserve the immutable baseline.
- [x] GET on the canonical artifact route returns the exact fixture bytes, including zero-byte and 1 MiB boundaries; absent artifacts return 404. No upload, discovery or caller-selected source is introduced.
- [x] Stream files with bounded memory; do not preload the corpus or copy it per service. Keep fixture directory contents, manifest and generation temporaries within 320 MiB.
- [x] Run with the pinned Go toolchain, a read-only corpus/configuration and the origin's 128 MiB/0.25 CPU envelope. Publish no origin port on the host and expose no public fault controls.
- [x] Focused HTTP tests independently check bytes, status and attempted requests. Existing generator/probe results are reused as preliminary evidence, not reported as origin-service acceptance.
- [x] Provide a reproducible isolated start/verify/stop demonstration and clean up only owned temporary resources. Return any mandatory feasibility mismatch for an explicit decision before dependent work.

## Comments

2026-12-22 — Implemented as `fixtures serve DIRECTORY`, reusing startup verification
and streaming only canonical digest files. See [private-origin.md](../../../docs/private-origin.md)
for mechanisms, limits, reproducible commands and exact evidence paths. Final
independent client checked 262 artifacts and 269 HTTP attempts, baseline unchanged,
charged memory peak 12,685,312 bytes within 128 MiB, no host port, read-only mounts
and 0.25 CPU. No mandatory feasibility mismatch observed in this ticket's checks.

Pinned Go vet/typechecking and the full suite passed: 313 passing test/subtest
events, zero failures/skips, including live isolated Redis probes. Independent
spec review found no gaps; standards review found a slow rejected-body drain,
reproduced by a TCP regression test and fixed by closing rejected-method
connections. Reviewer confirmed resolution. Race/load checks remain unrun.

Ready for human review and post-implementation comprehension checks. The requested
commit and commit-based review remain blocked because this directory has no Git
metadata; source reviews were performed instead. No repository was initialized.

2026-12-22 — User subsequently authorized Git initialization and publication to
`https://github.com/wessim852/ArtifactRelay.git`. The earlier Git blocker describes
the implementation handoff; source-review and test evidence above remains valid.
