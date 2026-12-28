# Fixed membership and origin fallback

Gateways independently build the same versioned consistent-hash ring; cache
failure does not remove a member or write to another shard. Failed/missing cache
reads fall back to the authoritative origin within fixed budgets, while planned
membership changes accept downtime and refill new owners on demand. This avoids
replication and membership agreement machinery in the 14-day MVP, at the cost of
origin dependence during cache loss and planned downtime during resizing.

The [maintenance exercise](../routing.md#planned-membership-maintenance)
uses three, then two, then three members. Both gateways restart with the same
membership version and fingerprint. An old copy can remain on a former owner
until eviction. Only the selected owner receives the refill. There is no
automatic migration or health-based ring change.
