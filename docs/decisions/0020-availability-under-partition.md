# ADR-0020: Availability under partition, without redefining `sent`

**Index:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md)

## Context

Phase 2 must tolerate network partitions, and the methodology asks us to state
which side, if any, may continue, and what consistency/availability trade-off
we chose.

Phase 1 treats a silent relay as dead. That was safe only because partitions
were excluded: a relay on the far side of a partition is silent and alive.

Two facts about our data decide most of this:

- **Records never conflict.** An envelope's id is the hash of its ciphertext,
  and records are never modified. Two sides of a partition can hold different
  *sets* of records, never different *versions* of one.
- **Deletion is the only conflicting state**, and tombstones already carry it
  ([`../../src/linkchat/core/mailbox.py`](../../src/linkchat/core/mailbox.py)).

## Options

1. **CP.** A write needs a majority of the relay set. The minority side
   refuses to send.
2. **AP, redefining `sent`.** Each side confirms with the copies it can reach,
   even fewer than three.
3. **AP, keeping `sent`.** Each side accepts and delivers. `sent` still means
   three distinct relays confirmed. A side with fewer than three reachable
   relays keeps the message `pending` until it can.

## Decision

**Option 3.**

- `send_to_three` is unchanged. It stores on whatever relays of the preference
  list answer and reports `sent` only at three distinct confirmations. Partial
  copies are kept, not rolled back.
- The outbox keeps retrying a `pending` message. After the heal it reaches
  three copies and turns `sent`. If the partition outlasts the message TTL, it
  becomes `not_delivered`, as defined in the behavioural contract.
- Readers ask the first three relays that answer, in preference order. Because
  the preference list comes from the member set and not the live set
  ([ADR-0021](0021-membership-and-placement.md)), a reader on one side asks the
  same relays a writer on that side used.
- Mailboxes converge after the heal by set union, with tombstones winning
  ([ADR-0023](0023-anti-entropy-and-merge.md)).

What a user observes:

| Sender and recipient | Relays on the sender's side | What happens |
|---|---|---|
| Same side | Three or more | Delivered; `sent` |
| Same side | One or two | **Delivered**; `pending` until the heal, then `sent` |
| Same side | None | `pending`; delivered after the heal |
| Opposite sides | Any | Delivered after the heal; `sent` as soon as three relays on the sender's side confirm |

## Consequences

- **The behavioural contract does not change.** No route, state or guarantee
  is different. The contract records that partitions are now tolerated.
- **Durability is never over-claimed.** Option 2 would show `sent` for a
  message held by two relays that could be the next two failures, which the
  methodology names as unacceptable.
- **No consensus, no leader, no majority.** Option 1 makes the minority unable
  to send, which is the worst outcome for a messenger, and costs a consensus
  implementation the problem does not need.
- **Messages across the cut wait for the heal.** That is inherent to the AP
  choice and is stated in the report.
- **An `ack` made on one side does not reach the other side until the heal.**
  The recipient may fetch the same record again from the other side; the
  persistent seen-set drops it. Exactly-once display holds.
- **Delivery receipts would not change this.** They are still out of scope.
