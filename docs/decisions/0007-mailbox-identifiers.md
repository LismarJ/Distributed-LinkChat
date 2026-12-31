# ADR-0007: One mailbox per direction of each conversation

**Implemented in:** `core/client/mailbox_ids.py`
**Applies to:** both phases · **Relates to:** [ADR-0018](0018-signed-acknowledgements.md), who may acknowledge a mailbox

## Context

A relay stores records under a `MailboxId` and must learn nothing from it. The client needs to know which mailbox to send to, which to read, and who sent what it reads. If both directions of a conversation shared one mailbox, a client reading it would also get its own messages back and try to decrypt them.

## Options considered

1. **One mailbox per direction of each conversation**, derived from the two user ids.
2. One mailbox per conversation, shared by both directions.
3. One inbox per user, for all of their conversations.

## Decision

Option 1. Alice leaves mail for Bob at

```
mailbox_for(alice, bob) = BLAKE2b-256("linkchat-mailbox\0" || alice || "\0" || bob)
```

and reads her own mail at `mailbox_for(bob, alice)`. Implemented in `linkchat/core/client/mailbox_ids.py`; the client stores both per conversation (`send_mailbox`, `recv_mailbox`, schema version 2).

## Consequences

**Gains.**

- Both clients compute the mailboxes from the two ids alone, with no exchange beyond knowing each other's id.
- The mailbox identifies the sender, so the envelope does not have to carry it and no sealed-sender scheme is needed.
- A client never reads its own messages.

**Costs.**

- A relay can see that the same mailbox receives mail repeatedly, and link the traffic of one pair over time. It still cannot tell who the pair is: a mailbox id is a hash, and user ids are hashes of public keys. Deriving the mailbox from the X3DH shared secret would remove even that linkage, because a relay does not know the secret; we do not do it.

**Rejected.** Option 2 makes a client read its own messages back. Option 3 needs the sender inside the envelope, hidden from the relay, which is a sealed-sender scheme we would have to build; and it makes one mailbox a single target holding all of a user's traffic.

**Effect on the relay track.** None. A relay treats `MailboxId` as opaque, and placement (`ring.py`) hashes it whatever it contains.

**Who may use a mailbox.** Anyone who can compute a mailbox id can read its ciphertext, which is fixed-size and unreadable without the keys. Only the recipient can acknowledge its records, because an acknowledgement carries the recipient's signature ([ADR-0018](0018-signed-acknowledgements.md)).

**How two users exchange their ids.** One user copies their UserId and the other pastes it. There is no other invitation format.
