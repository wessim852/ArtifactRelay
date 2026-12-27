# Cache routing and startup configuration

Start the gateway with `gateway /path/to/gateway.json`. The former positional
origin/cache arguments have been replaced. `config/gateway.json` is a complete
three-node example; mount it read-only and give every gateway the same file.
The existing demos generate a one-member configuration for their isolated scope.

Schema and algorithm versions are both `1`; membership versions are positive.
All fields are required. Configuration is limited to 64 KiB and rejects unknown
fields, duplicate keys, nulls, incorrect field casing, trailing JSON and invalid
values before opening the listener. Limits and millisecond deadlines must match
the fixed profile in the example. This ticket does not make the approved resource
envelope tunable. Existing request, origin and Redis bounds remain in effect;
shared-work admission and its deadline belong to the subsequent lifecycle ticket.

There must be 1–16 members. IDs contain 1–32 lowercase ASCII letters, digits,
underscores or hyphens. IDs and explicit endpoint strings must be unique, with
nonempty hosts and numeric ports 1–65535; bracket IPv6 hosts. Textually different
endpoints, including different DNS names, do not prove physically independent
nodes. Operators must deploy independent stores; startup requires no reachable
dependency.

Each member has 128 equal-weight virtual nodes at standard SHA-256 of
`node:<id>:<decimal-index>` for indices 0–127. The decoded artifact digest is used
directly as its position. Unsigned byte ordering, inclusive successor lookup and
wraparound select one owner. Duplicate virtual-node positions fail startup.
Ordering and endpoints do not affect placement. A failed owner remains configured:
perform one bounded owner read, fall back to origin, and attempt a bounded refill
only on that same owner. There are no alternate owners or failure-driven changes.

Startup prints `configuration_fingerprint` and `membership_version` on stderr.
The fingerprint hashes compact UTF-8 JSON with fields in this order:
`schema_version`, `algorithm_version`, `membership_version`, `virtual_nodes`,
`members`. Members are sorted by ID and contain `id`, then `endpoint`. The virtual
node count is always 128. Origin and resource settings are outside this routing
fingerprint. Reordering preserves it; endpoint or version changes alter it.
Fingerprints diagnose configuration differences; they provide no consensus.
Stop all gateways before planned membership changes, then restart them with the
same new configuration. New owners refill on demand; no data migration occurs.

Run `rtk proxy python3 tools/routing_checks.py` for the independent Python oracle,
focused race tests, an externally stopped owner, `go vet` and the full race suite.
Use `--focused` to omit the full suite, or `--oracle` for only the Python oracle.
The runner owns three capped Redis containers on a private internal network,
publishes no ports and removes only its own resources. It records commands and
test JSON under `artifacts/ticket05/`. The Go harness starts the actual gateway
binary and also checks two gateway instances, cold/warm retrieval for all three
owners, configuration validation, fingerprints and 10,000 seeded ring/remapping
properties. Distribution is measured, not guaranteed equal. The offline fourth
member is simulated; no fourth Redis container is deployed.

## Planned membership maintenance

Run the opt-in exercise from the repository root with the prerequisites in
[the failure harness guide](failure-harness.md).

```sh
rtk proxy python3 tools/failure_checks.py --scenario maintenance --repeat 1
```

The controller selects an existing artifact assigned to C. It stops Redis C
while both gateways still use version 1. Each gateway attempts C and retrieves
the bytes from the origin. The controller checks that neither surviving cache
received the artifact. Restarting C leaves its ring positions intact. The next
request refills C and a repeat request hits it.

For each planned change, the controller drains both gateways, confirms both
exited and checks that the proxy reports unavailability or a timeout. It stops
or starts Redis C, writes one private configuration and recreates both gateways
with that file mounted read-only. Each gateway validates the file before
listening. The controller compares their startup versions and fingerprints with
the independent Python calculation. Version 2 removes C. Version 3 restores
the original members with a new fingerprint.

The first proxy retrieval after each change must find the new owner empty,
fetch verified bytes from the origin and refill the owner. Both gateways then
serve the same artifact without another origin request. The controller checks
the selected owner on every cache operation and compares gateway attempts with
Redis command counts. It records the elapsed time from issuing the stop command
through the first successful proxy retrieval. This interval includes controller
and readiness checks and gives an upper bound on the observed interruption.

The printed run directory contains the plan and input hashes. Open
`1-maintenance/evidence.json` for the membership versions, fingerprints,
observed responses, origin attempts, Redis reads, timings and cleanup inventory.
The two versioned files alongside it belong to the private exercise.

## Evidence from 2026-12-23

- `artifacts/ticket05/artifactrelay-ticket05-befafedc3647/`: final focused race checks
  repeated three times, stopped-owner checks repeated three times, `go vet` and
  the full race suite passed, with zero skipped or failing tests. Commands and
  successful cleanup are retained in `commands.json`.
- The full-suite JSON contains 458 pass events including three package results.
  The independent oracle and binary startup checks agreed on the sample routing
  fingerprint and the empty/hello/world owners. All three cold/warm owner paths
  passed through two gateway instances; a real stopped owner preserved fallback.
- For 10,000 seeded identifiers, three-member ownership counts were
  3,258 / 3,457 / 3,285. Adding a fourth simulated member moved 2,667 identifiers;
  full-digest modulo routing moved 7,446. Removing the fourth owner preserved
  every identifier it had not owned. These are sample measurements.
- `artifacts/ticket04/artifactrelay-gateway-90b03c546aa5.json`: the existing
  one-owner private binary demo passed after migration to JSON startup, with
  independently checked origin work, Redis commands and cleanup.
- Standards review found no issues. Spec review found that Go's JSON decoder
  accepted a Unicode long-s alias for an ASCII field name; an ASCII field-name
  check fixes it. The regression failed before the fix and passed three times
  in the final focused race checks. Review confirmed the correction.
- `artifacts/ticket03/artifactrelay-gateway-89a9f5c904cf.json`: the existing private
  origin-absence fault demo passed after JSON startup migration and cleaned up.

These results cover the local functional and race checks for ticket 05.
