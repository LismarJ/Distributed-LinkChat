# Guide to steps S1 and S3: a relay without Ray

**Written:** 2026-12-25 · **Branches:** `feat/p2-s1-roster-placement` (six commits), then `feat/p2-s3-relay-node` (five more, on top of it)
**For:** both developers, and anyone new to the code. You need to know what a relay, a mailbox and an acknowledgement (`ack`) are. If you do not, read sections 1 and 2 of [Report 4](../reports/Report4-Phase-2-Architecture-Report.md) first.

## 1. What changed, in short

In phase 1, Ray started our relays, found them, restarted them and carried their messages. Phase 2 may not use Ray. After these two steps:

- **S1:** Ray is gone from the code. Mail is placed over seven relays instead of five, and a client reads all seven.
- **S3:** a relay is an ordinary program that you start with one command.

**What does not work yet.** You cannot chat. The client is not connected to the new relays (S4), and the Docker image still tries to start Ray (S4). Relays do not yet repair a copy that one of them missed while it was running (S5).

To run phase 1 as we submitted it, use the `ray-prototype` branch.

## 2. The life of a relay

The code is `src/linkchat/native/relay.py`, class `RelayNode`. Start one by hand:

```bash
LINKCHAT_NODE_NAME=linkchat-relay-0 uv run python -m linkchat.native relay
```

It prints one line of JSON for each event. With no other relay running, you see `sync.start` and then `sync.done` with `"peers_answered": 0`.

**1. It starts empty, in the state `SYNCING`.** A relay keeps everything in memory, so a restart loses it all. While it is `SYNCING` it accepts new mail but refuses to serve any. If it answered "you have no mail", that could be false.

**2. It refills from the others.** It asks all six relays at once for the mail it should hold (`resync`, in `core/repair.py`). The answers come in pages of at most 128 messages, and each page is kept as soon as it arrives. After 5 seconds it stops waiting, whatever happened.

Why one answer is enough: a message counts as sent only when three relays hold it, and at most two relays are down at once. So at least one relay still has it.

**3. It becomes `READY`** and serves mail, even if nobody answered. A relay that waited for the others could wait for ever.

**4. It does two jobs until it is stopped:**

- **Every second it asks each relay "are you there?"** (`native/reachability.py`). Three misses in a row mean *unreachable*. Two answers in a row mean *reachable*. One lost packet therefore changes nothing.
- **Every second it deletes expired mail.**

**How do the others notice a fast restart?** Each time a relay starts, it picks a random number, its *epoch*, and sends it with every answer. A new number means a new process with an empty memory, even if no question went unanswered.

**What if a job keeps failing?** After ten failures in a row the relay exits with code 1 (`core/loops.py`). A relay that restarts and refills is better than one that looks healthy and has stopped doing its work.

## 3. How a client reads now

The code is `src/linkchat/core/client/receiver.py`.

- **It asks all seven relays, not three.** After a failure, a copy can be on any relay. Asking only three of seven could miss it.
- **It acknowledges to every relay that answered**, so the copies are deleted everywhere it can reach.
- **It keeps a list of what it cannot open** and asks relays to leave those out. Otherwise 128 unreadable messages at the front would hide the good ones behind them. [The simplification guide](2026-12-22-simplification-guide.md), section 3, explains this list.

A relay remembers nothing about deleted mail. If an old copy comes back, the client recognises it and acknowledges it again ([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)).

## 4. The commits, one by one

**Branch S1**

| Commit | What it does | Why |
|---|---|---|
| `73cc24d` | Moves the "run this job for ever" code out of the Ray actor, to `core/loops.py` | The new relay needs it, and the actor was about to be deleted |
| `a616691` | Deletes Ray: the runtime, its scripts, its tests, its dependencies | ADR-0031 |
| `ff7453f` | Seven relays, reading from all of them, and the list of unreadable messages | One commit, because seven relays with the old reader could miss mail |
| `0af88a1` | Deletes tombstones and `wait_for_mail` | ADR-0033 |
| `4a890e4` | Fixes from the first review. A failed job logs only the type of its error | The text of an error could contain a mailbox id |
| `8e828a1` | A relay keeps nothing about a message after its `ack` | See section 5 |

**Branch S3**

| Commit | What it does | Why |
|---|---|---|
| `c6d24b2` | A fix in `server.py`: `close()` could wait for ever | A relay told to stop could hang. **Dev B: this is your file, please check it** |
| `81d6d0f` | Refilling works by pages, from every relay at once | One relay that hangs no longer delays the others |
| `d7cf4f5` | The relay, the "are you there?" loop, the logs and the command | The main commit. Start reading here |
| `d408875` | Fixes from the first review. A failed round still lasts its full second | Ten quick failures used to end a relay in an instant |
| `9e9a31a` | A relay stops at once, and more tests | See section 5 |

## 5. Three mistakes worth knowing

**A list that only grew.** To delete expired mail quickly, a relay kept a second list, ordered by expiry date. An `ack` deleted the message but not its entry in that list. After 50 000 messages, all acknowledged, the relay held no mail and still had 50 000 entries (10 MB). No limit counted them. We deleted the list: the relay now looks at the mail it holds, which takes about 4 ms when it is full.

**A fix that caused a bug.** To make a failed round last its full second, we waited for the second in a `finally` block. `finally` also runs when a task is cancelled, so a relay told to stop waited too. The two waits now run side by side (`_probe_round`, in `relay.py`), and cancelling stops both.

**Tests that passed whatever the code did.** We broke seven important lines on purpose, and no test failed. One of them checks that an `ack` is signed by the owner of the mailbox. Each line now has a test. When you write a test for a rule, break the rule once and see the test fail.

## 6. The tests that protect this

| Test | The mistake it catches |
|---|---|
| `test_a_restarted_relay_is_refilled_by_the_one_holder_left` | A restart that loses mail or keys, reads only the first page, or trusts a false key |
| `test_resync_gives_up_on_a_peer_that_hangs_and_keeps_the_rest` | One silent relay that blocks a restart |
| `test_the_others_notice_a_stop_and_a_restart` | A stop or a restart that nobody sees |
| `test_an_ack_that_is_not_the_owners_deletes_nothing` | A stranger who deletes your mail |
| `test_nothing_is_left_of_a_record_once_it_is_acknowledged` | Memory that only grows |
| `test_good_mail_behind_much_unreadable_mail_all_arrives` | Junk that hides good messages |
| `test_confirmed_messages_survive_random_two_failures` | An order of two failures that loses a sent message |

Two tests can fail for reasons outside this work:

- `test_a_held_message_is_announced_again_when_released` fails now and then, on `main` too. The simplification guide, section 7, explains it. If it is the only failure, run it again.
- `test_an_answer_nobody_takes_does_not_keep_its_place` fails on our Windows laptop and passes in CI, which runs on Linux.

## 7. What to do next

**Dev B, before S4 is merged.** Git reports no conflict between S4 and S3, but the result does not start: `directory.py` imports `IdsDigest`, which S1 deleted. Remove three things:

1. the import of `IdsDigest` in `src/linkchat/native/directory.py`;
2. the method `wait_for_mail` in the same file;
3. the test `test_the_call_that_only_phase_1_used_is_not_here`.

With the first two removed, the other tests of `directory.py`, the partition tests and the relay tests passed in a trial copy.

**Dev A.** Step S5, planned for 27–29 December: relays compare what they hold and send each other what is missing.

**Merge S1 first, then S3.** S3 contains the commits of S1.

## 8. Known limits

The full and current list is in [the known problems](../KNOWN-ISSUES.md). These four matter for this change:

- **A copy missed while a relay is running is not repaired.** Only a restart refills a relay, until S5.
- **A very full relay may not refill in 5 seconds.** Each page reads the whole store again. The other holders still have the mail, and S5 will bring the rest.
- **Two log lines from phase 1 contain a full user id**, against section 6 of the [interface freeze](../design/phase-2-interface-freeze.md): `receive loop for … failed` in `receiver.py` and `fetch of …'s bundle raised` in `crypto/bundle.py`. They are not fixed yet.
- **`python -m linkchat.native inspect` does not exist yet.** It needs `directory.py`, from S4.
