# ADR-0006: Message time-to-live, retry, and what the sender sees at expiry

**Applies to:** both phases · **Relates to:** [`../design/fault-tolerance.md`](../design/fault-tolerance.md), cases 3 and 9

## Context

Two requirements of the brief collide. R3 says deliver to people who are
offline; R9 says no component may become a permanent archive. A relay that
keeps a message until the recipient returns, however long that takes, is an
archive. No mechanism satisfies both without a limit, so the limit has to be a
number we choose and a behaviour we state.

> **In phase 2** the time to live is the same seven days, and relays keep no
> tombstones ([ADR-0033](0033-simplify-the-phase-2-design.md)). A relay also refuses
> to store a record that expires more than five minutes after those seven days
> (`CLOCK_GRACE_S` in `core/constants.py`). If a client's clock is more than five
> minutes fast, its messages stay `pending` until their expiry comes within the
> limit. They are late, not lost.

## Decision

**One TTL, seven days, for every message record.** The client stamps
`expires_at = now + 7 days` when it queues a message
(`DEFAULT_TTL_S` in `core/client/client.py`). Relays drop a record at its
expiry whether or not anyone collected it (`core/mailbox.py`).

**In phase 1, tombstones live exactly as long as the longest record:** seven days
(`DEFAULT_TOMBSTONE_TTL_S`). The rule is that the message TTL must never
exceed the tombstone TTL, and `client.py` enforces it by defining one as the
other. The reason: a tombstone suppresses a late copy of an acknowledged
record, which a stand-in or a relay that missed the ack may still hand back.
In phase 1 nothing spreads tombstones actively
([ADR-0014](0014-phase-1-scope-cuts.md)), so a tombstone that expired before the
record it guards would let that record come back.

**Retry until `sent` or expiry.** The outbox retries a `pending` message with
exponential backoff and full jitter, starting at 0.5 s and capped at 30 s
(`core/client/outbox.py`), so a crowd of clients does not retry in lockstep
after a relay returns. The row is written before the first attempt, so it
survives the client being killed.

**What the sender sees.** Exactly one transition is driven by expiry:

| Situation | Sender sees |
|---|---|
| Reached three relays before its TTL | `sent`, permanently |
| Never reached three relays before its TTL | `not_delivered`. The outbox gives up, because relays would refuse a record that is already expired |
| Reached `sent`, then expired on the relays before the recipient collected it | **Still `sent`.** The sender is not told |

The third row is a limit, stated rather than hidden. Telling the sender would
need a delivery receipt from the recipient, and the system has none
([ADR-0014](0014-phase-1-scope-cuts.md)). The relay cannot tell the sender
either: it does not know who sent the message, and must not.

**Quotas trade against the TTL.** A relay accepts at most 1 000 records per
mailbox and 50 000 in total (`core/mailbox.py`). A longer TTL means more
records held for the same traffic. A sender who hits a quota gets
`MailboxFull`, keeps the message `pending`, and retries, so a full mailbox
delays a message and does not lose it.

## Consequences

- Delivery to an absent recipient is guaranteed **within seven days**, not
  without limit. This is the R3/R9 trade, and it is what the behavioural
  contract promises.
- "Deleted on acknowledgement" is best effort; "deleted at expiry" is the
  guarantee. A lost ack leaves a record on a relay until its TTL, where the
  recipient's seen-set absorbs it.
- `not_delivered` means only "never confirmed". A sender cannot distinguish
  "collected" from "expired uncollected" for a `sent` message.
- The client's **seen-set is not trimmed** in phase 1. `History.trim_seen`
  exists but nothing calls it, so the set grows by one row per received
  message. That costs a little disk and nothing in correctness. Trimming would
  be safe only for ids older than the TTL plus a margin, because until then a
  relay may still offer them.
- Seven days is a choice, not a derivation. It is long enough to cover a
  weekend offline with margin and short enough that a relay's memory is
  bounded by a week of traffic. Changing it means changing both constants
  together.
