# Guide to the interface freeze

**Written:** 2026-12-22 · **Branch:** `feat/p2-s0-interface-freeze`
**For:** both developers, and anyone new to the code. You need to know roughly what a relay and a mailbox are. If you do not, read sections 3 and 4 of the [phase 2 guide](2026-12-21-phase-2-documents-guide.md) first.

## 1. Why we did this before writing any feature

From today two of us write code at the same time. One builds what a relay *does*. The other builds how messages *travel*. In a few days both halves have to fit together.

If each of us guesses what the other expects, we find out on the day we merge. So we agreed on the meeting points first, and wrote them as code. This is what "freezing the interfaces" means: neither of us changes them alone.

**What is not here:** no feature works yet. There are names, types, limits and tests. The mechanisms we are graded on are still ours to write.

## 2. An interface, a port, a contract

| Word | Meaning here | Example |
|---|---|---|
| **Interface** | What a piece of code offers, without how it does it | "`store` takes a record and says what happened to it" |
| **Port** | An interface between our core code and the outside world. The core calls it and never knows whether Ray, TCP or a test is behind it | `RelayPeers`, in `core/ports.py` |
| **Contract** | The interfaces between the two of us | `native/contracts.py` |

In Python we write them as `Protocol` classes. They have method names and types and no body. If your class has the same methods, `mypy` accepts it, and tells you when it does not.

## 3. The files, one by one

### Core

| File | What it is for |
|---|---|
| `core/roster.py` (new) | The list of relays. Every process reads it from one variable, `LINKCHAT_RELAYS`. It also computes a *fingerprint*, a short code for the list. Two relays with different lists would put mail in different places, so they compare codes and refuse to work together if they differ |
| `core/digests.py` (new) | Two relays need to know whether they hold the same messages without sending them all. Each one computes a 32-byte summary, and they compare summaries. If both computed it slightly differently they would never agree, so the exact bytes are fixed here |
| `core/ports.py` | The new calls between relays: `probe` (are you there?), `pull_page` (give me my share), `digest` (do we hold the same?), `push` (take these) and `fetch_ids` (give me these). Also new errors, so that "I am busy" and "your request is wrong" are different things |
| `core/types.py` | A name for each kind of value, such as `Epoch`. To Python an epoch is a number, but `mypy` will not let you pass one where a count is expected |
| `core/constants.py` | Limits both sides must share, such as 128 records per message |
| `core/mailbox.py` | `StoreOutcome` moved to `ports.py`, because it now travels between processes |

### Native (phase 2's own code)

| File | What it is for |
|---|---|
| `native/contracts.py` (new) | The line between the two of us. `RelayService` is what the relay offers and the server calls. `StartServer`, `ConnectPeers` and `ConnectDirectory` are the reverse. It also has a table of the twelve operations with their timeouts |

### Changed only so that everything still runs

`ray_runtime/` and `tests/fakes/transport.py` implement the ports, so they had to follow. In Ray's files the new calls just raise an error: step S1 deletes them. The fake already answers `probe` and `pull_page`, so that the relay work can start.

### Tests

| File | What it catches |
|---|---|
| `test_interface_freeze.py` | Any change to a name, a type, a number or a value on the wire. It also builds the largest possible message of each kind and checks that it fits |
| `test_digests.py`, `test_roster.py` | A change in the exact bytes, or a bad roster being accepted |
| `test_core_is_ray_free.py` | Now also checks that phase 2 code never imports Ray |

**If `test_interface_freeze.py` fails, you changed an interface.** If you did not mean to, fix your code. If you did, section 10 of the [freeze](../design/phase-2-interface-freeze.md) says how.

## 4. Three mistakes the freeze found

Writing every field down showed that the design had gaps. These three are worth understanding, because the examiners may ask about them.

**Tombstones that never die.** When Bob reads a message, relays keep a small note, a *tombstone*, that says "this was read, do not accept it again". It should expire after a week. In the design, relay A told relay B "I have a tombstone for this", but not when it expires. B would choose a new date. Later A's note expires, A asks B, and A chooses a new date too. They would renew each other for ever. We simulated two relays: the note was still there on day 60. Now the note travels with its date.

**A yes from someone who no longer exists.** A relay may delete an extra copy once three others say "I have it". But a relay that restarts is empty and keeps its name. Its old yes means nothing. So every answer now says *which run* of the relay gave it: that is the `epoch` in `PeerReply`.

**Silence read as a yes.** If a relay compares 1 000 mailboxes and its answer fills up at 600, what about the other 400? The design listed only the differences, so a missing mailbox looked equal, and the caller could have deleted a copy. Now the answer lists what is equal, and anything not listed means "ask me again".

All thirteen corrections are in [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md).

## 5. Where to start

1. Read [the freeze](../design/phase-2-interface-freeze.md), sections 3 and 4: who owns which file, and the rules that types cannot show.
2. Read `core/ports.py`, then `native/contracts.py`.
3. Find your step in the [blueprint](../planning/phase-2-blueprint.md). Read the line "Changed by ADR-0032" first.
4. We still have to write down who is Dev A and who is Dev B.

## 6. Check yourself

1. Why does a relay refuse another one that has a different roster?
2. `store` returned `EXPIRED` and did not raise an error. Does it count as one of the three copies?
3. Why does a digest leave out the expiry of a tombstone?
4. Why must a long acknowledgement be split *before* it is signed?

Answers: the fingerprint row in section 3; freeze section 4, rule 1; the docstring of `mailbox_digest`; freeze section 4, rule 11.
