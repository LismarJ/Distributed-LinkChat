# Known problems and limits

What fails, what is missing and what the system will not do. Written on 25 December 2026 from
the code of the branch `feat/p2-s3-relay-node`. "Tested" and "measured" mean that we ran it
that day on one Windows laptop, unless a line says otherwise.

**How to use this record**

- **New problem:** add it with the next free number. Say what happens and how you know.
- **Fixed problem:** move it to section 6 with its commit. Never reuse a number.
- **Questions the team has not decided** are not here. They are in the
  [interface freeze](design/phase-2-interface-freeze.md) §2, the
  [blueprint](planning/phase-2-blueprint.md) §1 and
  [ADR-0033](decisions/0033-simplify-the-phase-2-design.md).

## 1. Problems in the code

**High:** someone can stop messages from arriving. **Medium:** a rule or a promise is broken
in some conditions. **Low:** an annoyance.

| # | Problem | Severity | Who fixes it, and when |
|---|---|---|---|
| K1 | A relay does not check the size or the id of an envelope | High | Lianet, S4 (task 6) |
| K2 | A relay accepts a key bundle with a false key | High | Lianet, S4 (task 6) |
| K3 | A full relay does not refill in 5 seconds | Medium | Not assigned |
| K4 | Client logs contain full user ids | Medium | Not assigned. Best before S4 puts client logs in containers |
| K5 | The relay ignores one setting and misreads two | Low | Not assigned. The first half ends with S2b |
| K6 | A held message can appear late | Low | Not assigned |
| K7 | `status` is slow with many mailboxes | Low | Not assigned |
| K8 | Some tests fail on Windows | Low | Not assigned |

### K1. A relay does not check the size or the id of an envelope

Anyone who knows the user ids of two people can store envelopes in the mailbox between them.
The relay should refuse what is not exactly 4 090 bytes, or whose id is not the hash of its
bytes. It checks neither. Tested:

- **Two envelopes of 900 KB block a mailbox.** The answer no longer fits in a message of 1 MB,
  so every read of that mailbox fails with `internal`. The real messages in it cannot be read
  from that relay until the junk expires, up to seven days later.
- **Junk stored under the id of a real message keeps that message out.** The relay answers
  `already_present` to the real one and never stores it. The attacker must know the id before
  the message arrives.
- **The limit of 50 000 messages does not limit memory,** because each one can be 900 KB.

### K2. A relay accepts a key bundle with a false key

A bundle holds the keys that a new contact needs to write to Bob. The relay checks that the
identity key is Bob's, but not that Bob signed the second key. Tested on the fake relays: a
stranger replaced Bob's bundle on all seven, and a new contact could not start a conversation.

Nothing is exposed, because the contact's client sees the bad signature and refuses. Bob's
client publishes the good bundle again every 60 seconds, but while Bob is offline the false
one stays.

### K3. A full relay does not refill in 5 seconds

A relay that restarts asks the others for its messages, and starts to serve after at most
5 seconds. Measured with one other relay that holds 50 000 messages, without a network:

| Mailboxes | Messages to send | Time needed | Sent after 5 s |
|---|---|---|---|
| 100 | 17 000 | 5.4 s | 15 872 |
| 10 000 | 16 760 | 13.6 s | 5 632 |

**Why:** each page reads the whole store again and calculates where every mailbox belongs.

**Effect:** the relay serves with part of its mail. Readers ask every relay, so they still get
the rest from the other copies. But those messages have one copy less until repair (K11)
exists. A demonstration holds far fewer messages, so it does not reach this.

**Fix:** keep the store sorted by mailbox, and calculate each placement once.

### K4. Client logs contain full user ids

The [interface freeze](design/phase-2-interface-freeze.md) §6.4 forbids it. Four messages do it:

- `receiver.py:96`, when a round of reading fails;
- `crypto/bundle.py:206` and `:218`, when a relay serves a bad bundle or the request fails;
- `crypto/bundle.py:160`, only at the `DEBUG` level.

**Fix:** write the first 8 characters, as is done for envelopes.

### K5. The relay ignores one setting and misreads two

- `LINKCHAT_CERTS_DIR` does nothing until TLS exists. Even if the folder is missing, the relay
  starts without encryption and does not say so.
- `LINKCHAT_MISSES_TO_UNREACHABLE` and `LINKCHAT_HITS_TO_REACHABLE` lose their decimals, so
  `0.5` becomes `0`. Then one missed probe is enough to call a relay unreachable.

### K6. A held message can appear late

A message that waits for an earlier one is hidden for 30 seconds, and then the client tells
the browser to refresh. Sometimes the timer ends a few milliseconds early. The browser finds
nothing new, and shows the message only when something else happens in that conversation.

This is why `test_a_held_message_is_announced_again_when_released` fails now and then. The
bug is from phase 1 ([guide](guides/2026-12-22-simplification-guide.md) §7).

### K7. `status` is slow with many mailboxes

It took 79 ms in a relay with 10 000 mailboxes, and 1 ms with 100. During that time the relay
answers nobody else, and every open relay panel asks every 2 seconds. The cause is the same
as in K3: it calculates where every mailbox belongs.

### K8. Some tests fail on Windows

- `test_an_answer_nobody_takes_does_not_keep_its_place` always fails there and passes in CI,
  which runs Linux. We have not looked for the cause.
- Three script tests of the S4 branch fail on Jocdan's laptop, because Python starts the
  `bash` of WSL and not Git Bash.

## 2. Not built yet

| # | Missing | What it means today | Step |
|---|---|---|---|
| K9 | The client's connection to the relays | Nobody can send a message through the phase 2 relays | S4 |
| K10 | The phase 2 Docker image | The image still starts Ray, which is no longer installed | S4 |
| K11 | Repair between running relays | A relay that misses a copy while it is running gets it back only if it restarts | S5 |
| K12 | TLS | A program that says it is a relay is believed. Tested: a stranger downloaded envelopes that way. Their content is encrypted, but the mailbox ids are visible. When S5 adds `push`, a stranger will be able to store that way too | S2b, the first step to be cut if time runs out |
| K13 | `python -m linkchat.native inspect` | The state of a relay can only be read in its logs | After S4 |
| K14 | The client's warning when a relay has another list of relays | Report 4 §3.6 says that the client warns. No step builds it | None (question F6 of the freeze) |
| K15 | Deleting junk that nobody can open | A mailbox full of junk accepts nothing new until the junk expires | Not decided (candidate X3) |

## 3. Not tested since Ray was removed

- **Docker:** no phase 2 container has run, so the memory of a relay is not measured (S4), and
  a real network split has not been tried (S6).
- **The browser UI:** its types and its build pass, but nobody has used it by hand.
- **Linux:** only through CI.

## 4. Limits we accept

These follow from the design. The document in the last column explains each one.

| Limit | Explained in |
|---|---|
| An undelivered message is deleted after seven days | [Report 4](reports/Report4-Phase-2-Architecture-Report.md) §1.5 |
| Losing all seven relays at once loses the undelivered messages | Report 4 §1.5 |
| More than two failures before repair ends can lose messages | Report 4 §5.7 |
| On a side of a split with fewer than three relays, messages stay `pending` | Report 4 §1.5 |
| The sender never learns that a `sent` message expired without being collected | Report 4 §1.5 |
| Relays learn who talks to whom, but not what they say | Report 4 §1.5 |
| Outsiders can fill mailboxes and relays, or keep relays busy | Report 4 §5.7 |
| A relay that lies can confirm a message and discard it | Report 4 §5.7 |
| Anyone who knows the two user ids can download the encrypted messages of a mailbox | [ADR-0018](decisions/0018-signed-acknowledgements.md) |
| The first message of a conversation is protected less than the rest if a key is stolen | [ADR-0015](decisions/0015-how-the-cryptography-is-used.md) |
| Losing a client's data loses that user, who has only one device | [ADR-0015](decisions/0015-how-the-cryptography-is-used.md) |
| Relays cannot be added or removed while messages wait | [ADR-0021](decisions/0021-static-relay-roster.md) |
| A very busy computer can make a healthy relay look unreachable | [ADR-0022](decisions/0022-all-to-all-reachability-probing.md) |
| Asking every relay suits about fifteen relays at most | [ADR-0025](decisions/0025-seven-relays-and-read-every-reachable-relay.md) |

## 5. Pending in branches and documents

| # | What | Before |
|---|---|---|
| K16 | The S4 branch uses code that S1 removed. The [guide](guides/2026-12-25-relay-without-ray-guide.md) §7 lists what to take out | S4 is merged |
| K17 | The rule against new third-party libraries is only on the branch `chore/no-third-party-rule` | — |
| K18 | [`phase-plan.md`](planning/phase-plan.md) has not been compared with the phase 2 design as it is now | S8 |
| K19 | Report 4 has Mermaid diagrams. GitHub draws them, but we have not tried to export the report to PDF | 1 January, if it is submitted as a PDF |

## 6. Fixed

The code submitted for phase 1 (tag `phase-1-submission`) still has the first three, and K1 and
K2 as well. Remember it when phase 3 compares the two versions.

| Problem | Fixed in |
|---|---|
| Relays kept a note of every deleted message, without a limit | `0af88a1`: relays keep no such notes now |
| One unreadable message made the client ask again without pause | `ff7453f` and `0af88a1`: the client asks once a second |
| The memory of a relay grew with every message, even after delivery | `8e828a1` |
| Comments in the graded files described Ray, five relays or unwritten code | `8e828a1` |
| Seven important lines could break without any test failing | `9e9a31a` |
| A relay told to stop could wait for the probe timer | `9e9a31a` |

The defects found in the review of 25 November, before the submission, are in
[their own guide](guides/2026-11-25-review-and-durability-fixes.md).
