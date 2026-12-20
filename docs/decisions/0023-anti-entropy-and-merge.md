# ADR-0023: Anti-entropy, merge rule and rebalancing

**Index:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md)

## Context

Phase 1 repairs at two moments: a restarted relay pulls its mailboxes from its
peers before serving (R6), and a stand-in hands a hinted record back to its
primary (R7). Periodic digest comparison was cut from phase 1
([ADR-0014](0014-phase-1-scope-cuts.md)) because, without partitions,
divergence was rare.

With partitions, divergence is normal. Two sides accept different records and
different acknowledgements, and must converge after the heal. Membership
changes ([ADR-0021](0021-membership-and-placement.md)) also leave records on
relays that are no longer their primaries.

## Decision

**Merge rule.** For each mailbox a relay holds two sets, records and
tombstones, each keyed by envelope id. Merging two replicas is the union of
each set, and a record whose id has a tombstone is dropped. This is a
two-phase set, a CRDT: the merge is commutative, associative and idempotent,
so replicas converge regardless of the order or repetition of exchanges.

**Why a deleted message cannot come back.** A tombstone is written at
acknowledgement, after the record was sent, and lives as long as the message
TTL. So every copy of a record expires before its tombstone does. If a stale
copy still reached a client, its persistent seen-set would drop it.

**Anti-entropy round.** Periodically (starting at 5 s, configurable) each relay
picks one live member and, for the mailboxes both of them should hold under
the current placement, exchanges a digest per mailbox: a hash of the sorted
record ids and tombstone ids. For each mailbox whose digests differ, both
exchange the id sets and then the missing records and tombstones, and
`absorb` them. A flat digest per mailbox is enough at our data volumes; a
Merkle tree would save bandwidth we do not spend.

**Prekey bundles** join the round as one more set, keyed by user id. A user
publishes one bundle and never rotates it, so two copies for one user id are
the same bundle; if they ever differed, the deterministic tie-break is the
lower hash.

**Rebalancing.** A relay holding records for a mailbox it is no longer a
primary of (after a join or a decommission) hands them to the current
primaries and drops its copy only after three primaries have confirmed them.
Hinted handoff (R7) is the special case where the record names its primary.

## Consequences

- Partitions heal without a special mode: the same round that fixes a lost
  `store` fixes a partition.
- Tombstones spread, so deletion after a partition is prompt rather than
  waiting for expiry.
- The number of copies of a record never drops below three during a move,
  because the old holder drops its copy last.
- Cost: one digest exchange per relay per period, plus the differences.
  Bounded by the number of mailboxes two relays share.
- **R6 stays.** A restarted relay still syncs before serving; anti-entropy
  then keeps it in step.
