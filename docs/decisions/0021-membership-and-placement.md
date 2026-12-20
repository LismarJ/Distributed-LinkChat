# ADR-0021: Membership, failure detection and placement

**Supersedes for phase 2:** [ADR-0004](0004-discovery-through-ray.md) (discovery through Ray)
**Index:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md)

## Context

In phase 1, five relay names are a constant (`core/constants.py`) and Ray keeps
those five alive. `core/ring.py` hashes over that fixed list, and every process
agrees on placement because the list never changes.

In phase 2 nobody keeps relays alive, relays join and leave, and partitions
make nodes disagree about who is reachable. Placement must still agree, or a
message is stored where nobody looks for it.

## Options for the placement input

1. **The live set** (members the failure detector currently trusts). Each side
   of a partition computes different primaries; every false suspicion moves
   data; the heal needs a full rebalance.
2. **The member set** (every relay that joined and was not decommissioned,
   alive or not). Placement changes only on a join or a decommission. Silent
   relays are covered by stand-ins with hints, as in phase 1.
3. **A set agreed by consensus.** Strongest, and needs a consensus protocol
   for one small piece of state.

## Decision

**Option 2**, with three mechanisms.

**Discovery.** A relay starts with `LINKCHAT_SEEDS` (at least three addresses)
and its own name and address. It contacts any seed that answers, sends its own
entry and receives the view. Every member it has seen is a seed for its next
restart. Clients do the same with the `members` operation and refresh the view
periodically; clients are not members.

**Membership.** Each entry is `name → (address, incarnation, liveness,
removed)`. Views are merged entry by entry:

- `removed` is absorbing: once decommissioned, a name never returns.
- Otherwise the higher incarnation wins. At equal incarnation, `dead` beats
  `suspect`, which beats `alive`.
- A relay that hears itself suspected or dead raises its incarnation and
  gossips `alive` (self-refutation).

The merge is commutative, associative and idempotent, so views converge after
a partition whatever order gossip arrives in. Dissemination is push-pull: every
period each relay exchanges its full view with one random member. The view is
small (a few entries), so full exchange is cheaper than delta tracking.

**Failure detection (SWIM-style).** Every period, ping one random member. No
answer within the ping timeout: ask two other members to ping it. Still no
answer: mark it `suspect` and gossip that. Not refuted within the suspicion
timeout: `dead`. Starting values are a period of 1 s, a ping timeout of 0.3 s
and a suspicion timeout of 5 s, all configurable and to be tuned by experiment.

**Liveness is advisory.** It orders the relays a caller tries first and feeds
the relay view in the UI. It never changes placement and never decides
correctness: every call has its own timeout and falls through to the next
relay. A false positive costs a hinted copy; a false negative costs one
timeout.

**Placement.** `preference_list(mailbox, members)` keeps rendezvous hashing
and takes the member set as input instead of the constant. The first three are
the primaries. The rest are the stand-in order.

**Joins and decommissions move data.** When the member set changes, some
relays stop being primaries for some mailboxes. Records held by a relay that
is no longer a primary are handed to the current primaries and dropped only
after three primaries have confirmed them
([ADR-0023](0023-anti-entropy-and-merge.md)).

## Consequences

- **Both sides of a partition compute the same placement**, because neither
  removes the other's relays from the member set. That is what makes
  [ADR-0020](0020-availability-under-partition.md) work.
- **Removing a relay for good is a manual operation** (`decommission`), as in
  Dynamo. A dead relay that never returns stays in the member set and its
  share is covered by stand-ins until its records expire. Automatic removal
  after a long timeout is possible later, at the cost of the moves it causes.
- **During a join, views briefly disagree.** A writer with an older view can
  store on a relay that is no longer a primary. The rebalancing step moves
  that record; until it does, a reader may not see it. That is a delay, never
  a loss, and it is the trade-off for having no consensus.
- **Incarnation at startup** is the wall-clock time in milliseconds, so a
  restarted relay outranks rumours from its previous life without having to
  remember anything. If clocks went backwards, the relay refutes the old
  rumour with an incarnation higher than any it hears.
- **`core/constants.py` loses `RELAY_NAMES`** as the source of placement; it
  stays only as the default bootstrap configuration for tests.
