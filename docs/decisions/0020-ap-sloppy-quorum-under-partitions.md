# ADR-0020: Under partitions, stay available: three distinct relays, sloppy quorum, merge by union

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Amended 2026-12-22 by [ADR-0033](0033-simplify-the-phase-2-design.md):** there are no tombstones. A `store` of a message already read is simply kept again, and counts as a confirmation. The two sides still merge by union, and a deletion that missed one side is repeated by the recipient.
**Applies to:** phase 2 · **Supersedes, for phase 2:** [ADR-0005](0005-three-copies-before-sent.md) (whose rule survives; its "not partition-safe" caveat is what this ADR answers)
**Inputs:** SDD [§7.5, §7.9, §10](../reports/Report3-Native-Software-Design-Document.md) · research [§1](../research/08-native-runtime-options.md)

## Context

Phase 2 must tolerate network partitions (examiner statement E8), and any two
simultaneous failures with no exempt component. ADR-0005's rule (three copies
on three relays before `sent`) was correct only because phase 1 excluded
partitions: a silent relay was dead. Now it may be alive on the other side
and still accepting writes. The methodology says "a partition does not imply
that both sides must remain writable" but requires stating the trade-off.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Writes under partitions; meaning of `sent` | Three copies, no majority, no partitions | Sloppy quorum · strict owners · majority 3 of 5 · gossip flooding | **Sloppy quorum of three distinct relays (AP), union merge** | No `sent` on a side with fewer than three relays; cross-side delivery waits for the heal |

## Decision

- **`sent` keeps its meaning:** three distinct relays confirmed holding the
  record within one send attempt. No contract change to it.
- A writer stores on the **first three reachable relays of the preference
  list** (Dynamo's sloppy quorum, §4.6). Any side of a partition with three
  reachable relays keeps sending.
- On a side with fewer than three reachable relays, the message stays
  `pending`. The copies that were confirmed are kept (early deposit), so a
  recipient on the same side can still receive it.
- **A `store` of an id a relay holds a tombstone for succeeds**, with the
  outcome `tombstoned`, and counts as a confirmation. This was phase 1's
  behaviour, and is now explicit in the wire protocol. It is what lets a
  message received on a minority side reach `sent` after the heal, instead of
  ending `not_delivered`.
- The availability claim covers **two-way** splits: with two relays failed, a
  three-way split of the five survivors (2/2/1) leaves no side able to reach
  `sent`.
- Two sides merge by **set union**. This is safe because records are
  immutable and named by their content, so there are no conflicting versions,
  only different sets. Deletion, the one conflicting operation, is resolved by
  tombstones always winning (Demers et al.'s death certificates).
- In PACELC terms the system is PA/EL.

## Alternatives considered

### Strict quorum: only the three primaries
- **Pros:** data always sits where it belongs; no repair to move it back.
- **Cons:** one dead primary stops sends for about 3/7 of mailboxes.
- **Why not:** a single failure would affect the system. ADR-0005 rejected this for phase 1 already.

### Majority quorum: five copies, confirm at three
- **Pros:** the minority side cannot diverge; the textbook answer to partitions.
- **Cons:** the minority side cannot send at all; more copies; more relays.
- **Why not:** a majority buys agreement on a single value. Immutable, content-addressed records have nothing to agree on, so we would pay availability for nothing.

### Gossip flooding (option D of `architecture-options.md`) as a partition fallback
- **Pros:** survives any partition; the original plan's "dramatic demo".
- **Cons:** O(N) storage, and "who holds it?" has no answer.
- **Why not:** the sloppy quorum already writes to whatever relays are reachable, so flooding adds nothing but ambiguity about what `sent` counts.

## Consequences

### Positive
- Every side with three relays keeps working. With seven relays ([ADR-0025](0025-seven-relays-and-read-every-reachable-relay.md)), two failures plus any two-way split of the survivors leaves such a side.
- No consensus, no leader, no election. F13 to F15 stay "not applicable".

### Negative
- A message written on one side reaches a recipient on the other only after the heal, within the TTL.
- On a minority side a recipient can receive a message whose sender still sees `pending`. That is truthful (`pending` means "not yet durable against two failures") but surprising, and is stated in the contract amendment ([ADR-0030](0030-behavioral-contract-amendment-for-partitions.md)).

### Risks
- Copies outside their primaries must be moved back without ever dropping below three. That is [ADR-0024](0024-repair-converges-to-the-target-set.md)'s job, and the risk is a bug there. Mitigated by a seeded fuzz with a planted bug.

## Assumptions and open questions
- Assumes relays fail by crashing and do not lie (A7 in the SDD).
- Open: none specific to this decision.
