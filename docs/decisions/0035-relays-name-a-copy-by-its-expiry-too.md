# ADR-0035: Relays name a copy by its expiry too

**Status:** proposed 2026-12-28. The code and its tests are written. It changes frozen rules, so the other developer has to agree before it merges ([freeze](../design/phase-2-interface-freeze.md) §10) · **Date:** 2026-12-28 · **Deciders:** both developers
**Applies to:** phase 2 · **Amends:** [ADR-0008](0008-relay-interface-and-envelope-format.md) (what an envelope id is) and rule 7 of the freeze
**Comes from:** the [review of S0](../reports/phase-2-review/S0-review.md), findings 1 and 2

## Context

The id of an envelope was the hash of its bytes, and the expiry was not part of it. A relay that
already had the id answered `already_present` without looking at the expiry, and repair compares ids
only. Whoever knows two user ids can read their mailbox and store in it, so an outsider could store
a real envelope again to expire in a minute. Both of these lost a message that its sender saw as
`sent`:

- **The sender's retry.** Two relays had the message, the third had the planted copy, and the three
  counted as three.
- **Repair.** Planted copies waited on the stand-ins. As the real holders died, the relays compared
  ids, found nothing missing, and `under_replicated` stayed at 0.

There was a second problem in the client. When a relay gives a full answer of 128, newer messages
wait, because there may be older ones behind it. Messages already read count in those 128. A relay
that was away while they were read delayed new mail by a second for every 128, and an outsider who
stored them again and again held it back for as long as they wanted.

## Decision

**1. Two ids, each for one question.**

| Id | Covers | Answers | Used by |
|---|---|---|---|
| `envelope_id` | the bytes | Which message is it? | Clients: history, the seen table, order, the page |
| `record_id` | the bytes and the expiry | Which copy is it? | Relays, repair, the skip list, `ack` |

`Record.envelope_id` and the `envelope_ids` of the wire keep their names and now hold a `record_id`.
A relay and a receiver refuse a record whose id does not match both. `WIRE_VERSION` goes to 2, because
an old and a new process would refuse each other's records without knowing why.

**2. Two rules for a full answer**, both inside the receiver:

- An `ack` that a full relay took is progress, so the client asks again at once.
- After 63 rounds in a row with a full answer, the client stops holding and stops hurrying. A mailbox
  holds at most 8 000 records, so what goes on longer is most likely somebody who keeps filling it.

**The two decisions go together.** The first alone makes the second problem worse: one saved envelope
can now be given any number of expiries, and each is another record that was already read.

## Alternatives

- **One id that covers the expiry.** It stops both attacks, and the review recommended it. But a
  message then has as many ids as copies. When the recipient read a planted copy first, the next two
  messages were hidden for 30 seconds, a gap was shown that did not exist, and three copies stayed
  on the relays.
- **Keep the later of two expiries.** The retry is safe. Repair still loses the message, because it
  sees only ids.
- **The expiry inside the envelope, encrypted or signed with it.** One id would be enough, and nobody
  could make a valid second copy. It changes the envelope, its size and the messages that already
  wait in an outbox. We did not try it.
- **Stop holding when a round opens nothing new.** One word in the code. In one test it lost 34 of
  500 messages for good.
- **Count the copies of one message once, so that they do not make a full answer.** We built it, and the
  review of this change found the flaw. Two copies of one message on each relay left 127 different
  ones in the answer, the hold ended, and 744 `sent` messages of a backlog of 2 900 could never be
  opened. Without that rule none is lost.

## Evidence

On the fake network with real relays, and the last four rows over TCP, once each. There, one process on
one Windows laptop ran the seven relays, both clients and the attacker, so the times are only a guide.

| Question | Before | Now |
|---|---|---|
| Does a `sent` message survive the planted copy, after a retry and after repair? | No, no | Yes, yes |
| A new message behind 1 000 read ones | 7 s | No wait |
| New message while 128 read ones are stored without pause | Not in 42 s | 9.3 s, and the next one 1.1 s |
| The same with 900 | Not in 25 s | 0.1 s |
| The same with 128 expiries of one message | 0.3 s | 9.1 s, and the next one 1.1 s |
| The same with 400 expiries of one message | 1.4 s | 75 s, and the next one 12 s |

Each of the eleven conditions involved was removed in turn, and a test failed every time.

## Consequences

- **Every relay and client must be rebuilt together.** Relays keep nothing on disk, so nothing is
  migrated there. A message that waits in an outbox is sent under its new id.
- A planted copy still takes a place in the mailbox until it is read or expires. An outsider could
  already fill mailboxes ([Report 4](../reports/Report4-Phase-2-Architecture-Report.md) §5.7).
- The id in a relay's log is no longer the one in the client's log or page. To follow one message
  through both, compute `record_id` from the envelope and its expiry.
- **An outsider who never stops can still delay new mail**, by up to 63 rounds, and needs only one
  saved envelope for it. Last row of the evidence: slower than before for that one attack. We prefer a
  delay to a loss.
- **A relay that ignores the skip list** and always gives the same full answer holds back the mail of
  the others for 63 rounds, a second each. Measured on the fake network: the message came in round 64.
- After those 63 rounds, a client with a long backlog can lose messages
  ([K52](../KNOWN-ISSUES.md)).
- It did not fix [K33](../KNOWN-ISSUES.md), and did not make it worse. A later change fixed it.

## Assumptions and open questions

| # | Assumption or question | Owner | By |
|---|---|---|---|
| 1 | The other developer agrees to change the id, rule 7 and `WIRE_VERSION` | Dev B | The review |
| 2 | The scenarios give the same results on containers. They were not run: there was no Docker on the machine | Both | Before the merge |
