# Independent bounded shared work

Overlapping requests for one artifact share work only within a gateway, and one
client's cancellation does not cancel that work for other clients. Shared work
has its own admission bound/deadline and may finish after all callers leave;
this avoids waiter-reference-counting races and distributed leases while accepting
bounded unwanted work and duplicate origin fetches across gateways. Cancelling
local work cannot revoke a Redis command already executing remotely.

The [barrier tests](../shared-retrievals.md#verification) hold one origin fetch
until 32 callers are admitted on one gateway. The [two-gateway probe](../failure-harness.md)
observes two origin attempts with 16 callers on each gateway. The separate
three-second shared deadline bounds work left behind when all callers cancel.
The five-second caller budget includes delivery. A completed registry entry
is removed so a later request starts a fresh lookup.
