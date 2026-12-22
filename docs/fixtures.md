# Synthetic fixture corpus

The version-1 generator implements D26: 256 distinct 1 MiB files followed by
boundary files of 0, 1, 1,024, 65,536, 1,048,575 and 1,048,576 bytes. These are
synthetic test bytes, not production artifacts or performance evidence.

With the pinned Go 1.27.5 toolchain, run:

```sh
rtk go run ./cmd/fixtures generate artifacts/fixtures/corpus
rtk go run ./cmd/fixtures verify artifacts/fixtures/corpus
```

The parent directory must exist. Generation requires a new corpus directory and
refuses to overwrite an existing one. An interrupted generation leaves partial
files for inspection; verification rejects them. It never automatically removes
data. The current generated corpus already exists, so use `verify` to inspect it.
This host uses the containerized Go toolchain; exact executed Docker commands
are retained in `artifacts/day1/fixture-generation-001.json`.

Recipe: `math/rand.NewSource(1000 + index)` feeds `rand.Rand.Read`, streamed in
32 KiB chunks. Indices start at zero, with the six boundaries after index 255.
Generator version and seed are stored in manifest.json alongside each index,
actual size and computed SHA-256 digest. A golden first-artifact digest test
protects the version-1 recipe. Runtime filenames are the lowercase digests; the
manifest is out-of-band tooling and must not become a public discovery endpoint.

Each file is renamed atomically from its temporary and made read-only. The
manifest is published last. Generation preflights the 320 MiB logical directory
budget with temporary/manifest headroom; verification checks actual regular
files, count, total bytes, sizes, distinct digests and every file's hash. Runtime
services must mount the corpus read-only and must not use it as fault scratch.
This is a logical directory budget, not a filesystem quota or a crash-durability
guarantee. Verification should run before experiments.

The generated corpus plus manifest currently totals 270,635,525 logical bytes
(about 258.10 MiB). Test corruption was performed only in a disposable temporary
corpus. The private streaming origin is implemented; see
[private-origin.md](private-origin.md) for its isolated start/verify/stop
demonstration. No fault-control interface is exposed.
