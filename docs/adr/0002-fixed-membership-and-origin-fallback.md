# Fixed membership and origin fallback

Gateways independently build the same versioned consistent-hash ring; cache
failure does not remove a member or write to another shard. Failed/missing cache
reads fall back to the authoritative origin within fixed budgets, while planned
membership changes accept downtime and refill new owners on demand. This avoids
replication and membership agreement machinery in the 14-day MVP, at the cost of
origin dependence during cache loss and planned downtime during resizing.
Accepted in [D14–D17](../design.md).
