# Review of S1: placement over a roster, read every relay, Ray removed

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed.

**In short:** S1 is done. Every task and exit criterion is met on `main`, and nothing is critical or
high. Fix the delay of finding 1 before S7 measures anything.

## Pull request of this step

| PR | What it brought | Merge |
|---|---|---|
| [24](https://github.com/LismarJ/Distributed-LinkChat/pull/24) | Roster and placement over seven relays, read every relay, skip list, tombstones and wait calls removed, Ray removed | `2b6b662` |

## Tasks and exit criteria

| Item | Result |
|---|---|
| Tasks 1 to 13 of the blueprint | All met. Ray (`a616691`), `loops.py` before it (`73cc24d`) and tombstones (`0af88a1`) are separate commits, as asked |
| Tests to add | All there. The expiry limit is tested only loosely (finding 3) |
| Exit: invariants of section 2 | Met. No test enforces that only `transport.py` opens connections; a search says it is true |
| Exit: phase 1 fuzz passes with seven relays | Met, 40 seeds |
| Exit: nothing imports Ray | Met, and a test checks it |

## Findings

### Should fix

#### 1. MEDIUM: new messages wait after a relay comes back with mail already read

This is finding 2 of [S0](S0-review.md), measured here with the real receive loop. An attacker
makes it worse there, where it is rated high.

| Read messages on the returning relay | New `sent` message shown after | With the fix |
|---|---|---|
| 100 | 0.9 s | 0.9 s |
| 1,000 | 8.0 s | 1.0 s |
| 2,000 (after one repair round) | 16.1 s | 1.0 s |

- **Where:** `src/linkchat/core/client/receiver.py`, `_round`. Nothing is lost.
- **Fix:** let `_ack` say whether every relay asked took it, and count that as progress:
  `new > 0 or acked or len(skipped) > skipped_before`. A lost `ack` still waits a second. Freeze §4
  rule 7 needs the same words. Tried on a copy: the receiver, client and two-failure tests pass.
- **Test:** `run()` with a long poll interval, one relay with 300 seen envelopes and another with
  one new one. The new one must appear without waiting.

#### 2. LOW: one lying relay can hide a message that two honest relays hold

- **Where:** `receiver.py`, `_round`, the set `forged` and `skipped.update(...)`.
- **What happens:** a relay sends false bytes under the id of a real message. While the honest
  relays still have older mail, the id goes on the skip list, so they are told not to send it. If
  the liar always sends a full answer, the list is never emptied.
- **How we know:** reproduced. After 200 rounds, 199 of 200 messages arrived.
- **Why only low:** Report 4 leaves relays that lie outside the model. But the comment above says
  this code defends against them, and these three lines undo that.
- **Fix:** delete them. All 200 then arrive, and the receiver and client tests pass.
- **Test:** the case above.

#### 3. LOW: three rules can break without a test failing

| Rule | Change that no test noticed | Test to add |
|---|---|---|
| No spinning after a lost `ack` (rule 7) | `return new, True` | Full answer of seen mail with failing acks: count the fetches |
| Furthest expiry (`mailbox.py`) | One hour more | The limit plus 1 s gives `INVALID` |
| Not served at the exact second of expiry | `>=` for `>` | `fetch` at `expires_at` gives nothing |

Add the first one with the fix of finding 1. The non-native tests caught 11 of 15 changes.

#### 4. LOW: one test no longer tests what its name says

`tests/test_three_copy_send.py`, `test_an_already_acknowledged_record_counts_as_sent`: without
tombstones the `ack` leaves nothing behind, so it repeats the normal send. Delete it, or test that a
message read and sent again is shown once.

### Nice to have

#### 5. LOW: smaller points

- **Old words:** `core/ports.py`, `envelope.py`, `payload.py` and `client/overlay.py` still describe
  Ray as if it were there. `core/types.py` says `fetch` takes a credential, and
  `tests/test_fuzz_two_failures.py` still argues "3 + 2 = 5".
- **More than seven relays:** `_ack` signs every id of a round at once. With eight or more relays a
  round can hold over 1,000 ids, and every relay refuses it. Read, not tried. Split by
  `MAX_ACK_IDS`, or refuse more than seven relays in `Roster`.
- **Log noise:** while three relays are down, the warning repeats every second for each contact.
- `receiver.py`, `_round` is about 68 lines, over the project's limit of 50.

## Checked and found correct

- Limits: 1,000 records per mailbox for `store` and 8,000 for `absorb`, and a full mailbox fits in one
  digest answer.
- Sending counts only accepted outcomes from different relays. Reading skips before counting to 128
  and acknowledges every relay that answered. Planted errors in these were caught.
- NaN and infinite expiry are refused. Placement does not depend on the order of the roster, and
  pull cursors survive changes between pages.
- Two findings of the first `code-review` pass are fixed on `main`: `docker/entrypoint.sh` no longer
  starts Ray, and stand-in copies no longer need a hint, because repair copies them.

## Not checked

Docker, a real network split, the browser UI and Linux. Finding 1 was timed on the fake network
only. A question for S4 or S7: the outbox sends everything that is due at once, so thousands of
`pending` messages would open thousands of connections when a split heals. Not measured.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 0 |
| MEDIUM | 1 |
| LOW | 4 |

**Verdict:** approve. Fix 1 first.
