# Known problems and limits

What fails, what is missing and what the system will not do. Written on 25 December 2026 from
the code of the branch `feat/p2-s3-relay-node`, and updated on 26 December. "Tested" and
"measured" mean that we ran it on one of those days on one Windows laptop, unless a line says
otherwise.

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
| K5 | The relay ignores one setting | Low | Not assigned. It ends with S2b |
| K8 | One test fails on Windows | Low | Not assigned |
| K33 | Junk can make a client lose messages of a long backlog | High | Not assigned |

### K5. The relay ignores one setting

`LINKCHAT_CERTS_DIR` does nothing until TLS exists. Even if the folder is missing, the relay
starts without encryption and does not say so.

### K8. One test fails on Windows

`test_an_answer_nobody_takes_does_not_keep_its_place` always fails there and passes in CI, which
runs Linux. We have not looked for the cause.

### K33. Junk can make a client lose messages of a long backlog

A client opens nothing newer than the end of a full answer, because it keeps the keys of at most
1 000 messages that it jumps over (K32). There is one exception: if nothing older opened, it goes on
with the newer ones, so that junk cannot stop a mailbox. A stranger can use that exception. They store
128 pieces of junk that expire before the real messages, the client sees only junk from that relay,
opens newer messages from the others, and throws away keys that it still needed.

Measured on 28 December on the fake network, with the real limits: 2 100 messages waited, a third on
each of three relays, one copy each. Junk went to the first relay in two rounds, 256 pieces. When it
was gone, 1 828 messages could be opened and 272 never could. Without junk all 2 100 opened, and with
1 500 waiting none was lost.

It needs more than 1 000 waiting messages, and room for the junk on every relay that has the oldest
ones. Since [ADR-0035](decisions/0035-relays-name-a-copy-by-its-expiry-too.md), one real envelope
stored with 128 expiries does the same as the junk. We did not try it with three copies of each
message, or in Docker.

## 2. Not built yet

| # | Missing | What it means today | Step |
|---|---|---|---|
| K12 | TLS | A program that says it is a relay is believed. Tested: a stranger downloaded envelopes that way. Their content is encrypted, but the mailbox ids are visible. Relays answer `push` since 26 December, so a stranger can also store that way, without the limits for clients: up to 8 000 records per mailbox instead of 1 000, and with any expiry, even after seven days | S2b, the first step to be cut if time runs out |
| K14 | Telling the user when a relay has another list of relays | Report 4 §3.6 says that the client warns the user. It only writes `roster.mismatch` in its log, while the relay panel is open | None (question F6 of the freeze) |
| K15 | Deleting junk that nobody can open | A mailbox full of junk accepts nothing new until the junk expires | Not decided (candidate X3) |

## 3. Not tested since Ray was removed

- **Docker:** a real network split was tried on Linux only, not on Docker Desktop (S6).
- **The browser UI:** used by hand only to exchange messages, on Linux.
- **A hostile web page** (K20): the client refuses a false `Host`, but we sent it with a program
  and not from a real browser.
- **The script tests on Windows** (K8): corrected on Linux, and not run on Windows since.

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
| With more than two failures, messages can arrive before older ones that nobody can reach yet. After a jump of more than 1 000 messages, some of the older ones can no longer be opened | Report 4 §3.4 |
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
| K1: a relay did not check the size or the id of an envelope | `f16a619`: `core/mailbox.py` refuses it from clients and from relays |
| K2: a relay accepted a key bundle with a false key | `f4f827a`: `core/crypto/bundle.py` checks the signature |
| K9: the client had no connection to the relays | `179726d` |
| K10: the Docker image still started Ray | `5d7ebce`: one image without Ray, with the roles `relay` and `client` |
| K13: `python -m linkchat.native inspect` did not exist | `39eabb3`: `native/inspection.py`, and `scripts/native/status.sh` |
| K16: the S4 branch used code that S1 removed | `b6297e7` |
| K3: a full relay did not refill in 5 seconds (13.6 s for 10 000 mailboxes) | `7628b5b`: 0.09 s. Each mailbox is placed once and pages go in order |
| K7: `status` took 79 ms with 10 000 mailboxes | `7628b5b`: 3.6 ms, and 70 ms the first time. Since S5 about 45 ms on a full relay, because it also counts what is not on three relays yet |
| K6: a held message could appear late, because its timer ended a little early | `3f21fde`: the client looks again and waits the rest |
| K27: after a restart, a client never announced a message that was held before | `3f21fde` |
| K28: collecting 1 000 waiting messages took 38.8 s, because every message ordered the whole conversation again | `3f21fde`: 0.6 s |
| K5, second half: `LINKCHAT_MISSES_TO_UNREACHABLE=0.5` became 0, so one lost probe made a relay unreachable | `4c1f225`: a count must be a whole number |
| K23: an empty `LINKCHAT_HOST` opened the client's page to the whole network | `4c1f225`: no variable can be set and empty |
| K26a and b: a wrong port or interval gave an error that did not name the variable, and a folder in use one that did not name the folder | `4c1f225`: `native/settings.py` reads every setting |
| K31: with a damaged history, the client printed what it had read, which could include private keys | `b26c72e`: one line with the kind of error, and exit code 2 |
| K11: a relay that missed a copy while running got it back only by restarting | S5: relays compare what they hold and copy what is missing (`core/repair.py`) |
| K30: a seed of the random tests did not repeat its run, because the keys were random | S5: the seed gives the keys too (`rng` in `tests/conftest.py`) |
| K32: with more than about 2 000 messages waiting from one person, some `sent` ones could never be opened. In a test, 744 of 2 100 | `15625e0`: the client opens nothing while a relay may still have something older, so it jumps over no keys. Collecting them also went from more than 50 seconds to 2 |
| K29: the random tests ran a copy of the relay, so a real relay that kept nothing passed them | `9c7da4b`: they run the real one ([ADR-0034](decisions/0034-one-home-for-each-rule.md)) |
| K20: a hostile web page could read and send the user's chats, because the client's page accepted any `Host` | `e1e9455`: it answers only to `localhost`, `127.0.0.1` and `LINKCHAT_HOST`. Any other name gets 400 |
| K21: a client that started before the relays published its keys again only after 60 seconds | `e1e9455`: it tries every second until three relays have them |
| K22: when the 3-second pause for a dead relay ended, every call went to it again | `e1e9455`: a question of its own goes to look, and no message waits for it. With two dead relays, 56 of 100 messages took more than 1 second, and now none does |
| K8, second half: three script tests failed on Windows, because Python started the `bash` of WSL | `57da2a7`: they run the `bash` of the `PATH` |
| K24 and K25: both README files said that the client was not connected, and nothing recorded that S4 met its exit criteria | The READMEs say how to start the system, and the [blueprint](planning/phase-2-blueprint.md) has the result under S4 |
| K26c: some log lines held the text of an error, which a relay can choose | `e1e9455`: only the type of the error |
| K26d, f and g: `status.sh 5` found no relay, `xeddsa` was not declared, and two behaviours had no test | `57da2a7`, and `e1e9455` for the test of a port in use |
| K26e: three variables of `scripts/native/env.sh` had no user | They stay. The scenarios of S6 set them, to run a second system next to yours |
| An outsider could store a real envelope again to expire sooner, and that copy counted as one of the three. A `sent` message was lost, and no relay noticed ([review of S0](reports/phase-2-review/S0-review.md), 1) | `c6ed1c0`: relays name a copy by its bytes and its expiry |
| New messages waited behind messages already read: 7 s behind 1 000, and for ever if someone stored them again (review of S0, 2) | `00e2b7d` |
| Scenarios printed PASS when a client stopped taking messages, when `inspect` said nothing about a relay, when no fault was applied, and when a name was given twice ([review of S6](reports/phase-2-review/S6-review.md), 1, 2, 3 and 6) | `9a11de2` |
| K26h: documents named scripts that no longer exist, or lacked some | `CONTRIBUTING.md`, `methodology-compliance.md` and this record |

The defects found in the review of 25 November, before the submission, are in
[their own guide](guides/2026-11-25-review-and-durability-fixes.md).
