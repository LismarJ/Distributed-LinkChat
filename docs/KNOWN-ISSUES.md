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
| K3 | A full relay does not refill in 5 seconds | Medium | Not assigned |
| K5 | The relay ignores one setting and misreads two | Low | Not assigned. The first half ends with S2b |
| K6 | A held message can appear late | Low | Not assigned |
| K7 | `status` is slow with many mailboxes | Low | Not assigned |
| K8 | Some tests fail on Windows | Low | Not assigned |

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
| K11 | Repair between running relays | A relay that misses a copy while it is running gets it back only if it restarts | S5 |
| K12 | TLS | A program that says it is a relay is believed. Tested: a stranger downloaded envelopes that way. Their content is encrypted, but the mailbox ids are visible. When S5 adds `push`, a stranger will be able to store that way too | S2b, the first step to be cut if time runs out |
| K14 | Telling the user when a relay has another list of relays | Report 4 §3.6 says that the client warns the user. It only writes `roster.mismatch` in its log, while the relay panel is open | None (question F6 of the freeze) |
| K15 | Deleting junk that nobody can open | A mailbox full of junk accepts nothing new until the junk expires | Not decided (candidate X3) |

## 3. Not tested since Ray was removed

- **Docker:** a real network split between containers has not been tried (S6).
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
| A container on the same Docker network can open a client's page, which asks for no password, and read its messages. From outside the machine nobody can | [Interface freeze](design/phase-2-interface-freeze.md) §6.1 |
| Losing a client's data loses that user, who has only one device | [ADR-0015](decisions/0015-how-the-cryptography-is-used.md) |
| Relays cannot be added or removed while messages wait | [ADR-0021](decisions/0021-static-relay-roster.md) |
| A very busy computer can make a healthy relay look unreachable | [ADR-0022](decisions/0022-all-to-all-reachability-probing.md) |
| Asking every relay suits about fifteen relays at most | [ADR-0025](decisions/0025-seven-relays-and-read-every-reachable-relay.md) |

## 5. Pending in branches and documents

| # | What | Before |
|---|---|---|
| K18 | [`phase-plan.md`](planning/phase-plan.md) has not been compared with the phase 2 design as it is now | S8 |
| K19 | Report 4 has Mermaid diagrams. GitHub draws them, but we have not tried to export the report to PDF | 1 January, if it is submitted as a PDF |
| K20 | **High.** A hostile web page can read and send the user's chats, because the client's page accepts any `Host` | PR 26 is merged |
| K21 | **Medium.** A client that starts before the relays publishes its keys again only after 60 seconds. Until then nobody can write it a first message | PR 26 is merged |
| K22 | **Medium.** When the 3-second pause for a dead relay ends, every call goes to it again, so some messages wait up to 5 seconds | PR 26 is merged |
| K23 | **Medium.** An empty `LINKCHAT_HOST` opens the client's page to the whole network | PR 26 is merged |
| K24 | Both README files say that the client is not connected to the relays, and S4 connects it | PR 26 is merged |
| K25 | No document records that the exit criteria of S4 were met | PR 26 is merged |
| K26 | Eight smaller points of PR 26: error messages, log lines, scripts, tests and documents | Not decided. They do not block the merge |

K20 to K26 are for Lianet. The [review of PR 26](reports/PR26-review-2026-12-26.md) has the place
and the fix of each one, and also the fix of the script tests of K8.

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
| K4: client logs held full user ids | `d9c00d0`, and S4 for the text of `CannotOpen` and the `DEBUG` lines of the web server: no user id is logged, and envelope ids are cut |
| K1: a relay did not check the size or the id of an envelope | S4: `core/mailbox.py` refuses it from clients and from relays |
| K2: a relay accepted a key bundle with a false key | S4: `core/crypto/bundle.py` checks the signature |
| K9: the client had no connection to the relays | `179726d` |
| K10: the Docker image still started Ray | S4: one image without Ray, with the roles `relay` and `client` |
| K13: `python -m linkchat.native inspect` did not exist | S4: `native/inspection.py`, and `scripts/native/status.sh` |
| K16: the S4 branch used code that S1 removed | `b6297e7` |

The defects found in the review of 25 November, before the submission, are in
[their own guide](guides/2026-11-25-review-and-durability-fixes.md).
