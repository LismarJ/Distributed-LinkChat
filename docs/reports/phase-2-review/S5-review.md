# Review of S5: repair, the partition fuzz and the refactor

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed.

**In short:** the durability promise holds. **No way was found to lose a `sent` message** with two
failures and any split. The shipped code follows freeze rules 2, 3 and 9 to 13. What is weak is the
written definition of "repaired" and some tests that cannot fail.

## Pull requests of this step

| PR | What it brought | Merge |
|---|---|---|
| [28](https://github.com/LismarJ/Distributed-LinkChat/pull/28) | The refactor of [ADR-0034](../../decisions/0034-one-home-for-each-rule.md), and the fake network with real relays and links (S5f) | `9e5cf6a` |
| [29](https://github.com/LismarJ/Distributed-LinkChat/pull/29) | Repair between running relays and the partition fuzz | `9ee1986` |

## Tasks and exit criteria

| Item | Result |
|---|---|
| S5f: links with the four shapes, directories per caller, epochs, the new peer operations | Met |
| S5: plan, diff and confirmations; loop, handlers, bundles and count; partition fuzz | Met |
| Exit: at least 40 seeds | Met: 48 pass, and 82 more that the review agent ran |
| Exit: a dead relay's share is made again and `under_replicated` returns to 0 | Met |
| Exit: planted bugs are caught | Met, with other numbers (below) |

**Planted bugs over 48 seeds**, run by the review agent:

| Bug | Seeds that fail | PR 29 says |
|---|---|---|
| Repair stops at two copies | 21 | 39 |
| The same, and the test does not count copies | 4 | 11 |
| The sender's limit applied to repair | 43 | 43 |

The first two differ, probably because the bug was planted in another place.

## Findings

### Should fix

#### 1. MEDIUM: "repaired", as written, says yes with two copies just after a kill

- **Where:** `docs/design/phase-2-interface-freeze.md` §6.3, copied in `_converged` of
  `tests/test_fuzz_partitions.py`.
- **What happens:** the definition looks only at relays that should be up, and never asks that the
  dead one is seen as unreachable. After a kill it stays true with 2 live copies until the third
  missed probe, about 3 s. A script that follows the text can kill two more relays in that window.
- **How we know:** reproduced. True after 0, 1 and 2 probe rounds, false after 3.
- **Already right:** `wait_repaired` in `scripts/native/testbed.py` compares the exact set of
  reachable relays.
- **Fix:** "`r.reachable` is true for exactly the other relays that should be up", in the freeze and
  in `_converged`.
- **Test:** kill a holder without probing; `_converged` must be false.

#### 2. MEDIUM: three tests cannot fail, and three rules of the counter have no test

Each bug below was planted alone, and no test failed.

| Planted bug | Why nothing fails |
|---|---|
| `repair_plan.py` ignores the mailbox in a confirmation (rule 9) | The second mailbox of the test has other targets |
| `repair.py` gives back mail that was read during the round | The fake deletes after every push, also the wrong one |
| `repair.py` accepts two relays as enough | Nothing was confirmed, so the count is the same |
| An absent mailbox counts as equal (rule 11) | No test |
| The confirmations are never forgotten, so they grow | `round` is not checked |
| `mailbox.py` uses `<` for `<=` at 8,000: that mailbox is never compared | No test at exactly 8,000 |

- **How we know:** all six by the review agent. The third one also reproduced by me: 136 repair,
  fuzz and relay tests pass.
- **Fix:** for the first three, the agent wrote tests that pass on `main` and fail with the bug:
  a second mailbox with the same three targets; acknowledge only after the first push; one round
  with the second relay first. They were not committed.

### Nice to have

| # | Severity | What happens | How we know |
|---|---|---|---|
| 3 | LOW | A relay that restarts starts its first visit when only one peer is in view, and copies mail to a relay that should not hold it (82 and 102 of 300 messages). No loss. Fix: hurry once, after the whole probe round | Reproduced, seven processes |
| 4 | LOW | An urgent visit that fails is not urgent any more. The third copy came after 0 s with no lost call, 2 s with one and 8 s with two | Reproduced |
| 5 | LOW | "At most 7,000 per mailbox" is not a bound: stand-ins that restart take 1,000 more each time. Far above the expected load. Fix the sentence in `constants.py`, ADR-0033 and Report 4 | Reproduced at a small scale |
| 6 | LOW | The fuzz never overlaps two visits and never loses an answer (rule 6). The agent's own fuzz did both: 143 seeds, 5,129 `sent` messages, no failure. Add `lose_answer` to the fake | Run by the agent |
| 7 | LOW | A full relay downloads the same records on every visit and logs nothing | Read |
| 8 | LOW | `ae.push` counts the bundles sent, not the bundles taken | Read |
| 9 | LOW | The docstring of `difference` in `repair_plan.py` can be read as "outside the target set gives nothing" | Read |
| 10 | LOW | The "standing in" count stays above zero after a split heals, because extra copies count too | Read |
| 11 | LOW | A reply can be missing from your own conversation while an older message is held. It did before the refactor | Read |
| 12 | LOW | The log no longer says which relay missed an `ack` | Read |

A failed visit that is logged like an idle one is [S3](S3-review.md) finding 3.

## Checked and found correct

- No loss under two failures with any split, also with all loops overlapping and up to 30% of calls
  lost.
- With `under_replicated` at 0 and current views, every record had at least three copies.
- A new epoch voids old confirmations. Each batch limit holds, and a failing peer cannot end a relay.
- The refactor: old and new message ordering agree on 663,684 random conversations, and no
  accidental change was found.

## Seen and already known

`push` takes any expiry, so a stranger can fill a relay with records that never expire. This is part
of K12 and ends with TLS. The expiry could be limited in `absorb` without waiting for it.

## Not checked

Docker, Linux, repair time on a full relay or a slow link, and one slow peer delaying the visits to
the others.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 0 |
| MEDIUM | 2 |
| LOW | 10 |

**Verdict:** approve. Fix 1 and 2 first; both are small.
