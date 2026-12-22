# Independent bounded shared work

Overlapping requests for one artifact share work only within a gateway, and one
client's cancellation does not cancel that work for other clients. Shared work
has its own admission bound/deadline and may finish after all callers leave;
this avoids waiter-reference-counting races and distributed leases while accepting
bounded unwanted work and duplicate origin fetches across gateways. Accepted in
[D7–D10](../design.md); [D25](../design.md) distinguishes local cancellation from
revoking a Redis command already executing remotely.
