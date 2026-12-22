# 05: Route artifacts across three cache nodes

**What to build:** Gateways using the same validated configuration select the same single cache owner for each artifact across three independent cache nodes.

**Blocked by:** 04 — Cache artifacts and recover from cache failures.

Status: ready-for-agent

- [ ] Use 128 equal-weight virtual nodes per cache node and one owner per artifact; decoded 32-byte artifact digests are ring positions. Virtual-node positions use standard SHA-256 of node:<node-id>:<decimal-index> for indices 0–127.
- [ ] Compare unsigned positions lexicographically, choose the first position at least the artifact position and wrap around. Reject duplicate positions. List order and endpoints do not affect placement.
- [ ] Validate strict versioned JSON before accepting requests: unknown/malformed fields, missing/unsupported schema/algorithm versions, nonpositive membership version/limits/deadlines and invalid origin settings fail startup.
- [ ] Require 1–16 members, unique IDs of 1–32 lowercase ASCII letters/digits/underscore/hyphen, and unique explicit endpoints with nonempty hosts and numeric ports 1–65535. Document that textual endpoint uniqueness does not prove physically independent nodes.
- [ ] Canonical fingerprints cover versions, membership version, fixed virtual-node count and members sorted by ID. Reordering preserves the fingerprint; endpoint/version changes alter it, while endpoint-only changes preserve ring positions.
- [ ] Actual cold/warm retrievals use only the selected owner across three privately deployed Redis nodes. An unavailable member remains configured and permits origin fallback without ring mutation or alternate-owner writes.
- [ ] Focused deterministic/property checks cover ordering, boundaries, wraparound, configuration errors and add/remove ownership properties; fingerprints diagnose configuration differences without claiming consensus.
