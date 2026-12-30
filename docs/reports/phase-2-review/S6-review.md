# Review of S6: partitions, fault scenarios and the workload

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed, and Docker was not started.

**In short:** the scripts are largely there, but **a green `scenario.sh all` is not evidence yet**.
Some scenarios print PASS when what they test failed or never happened. Fix findings 1, 2, 3 and 6
before S7 records any result. All four are small.

## Pull request of this step

| PR | What it brought | Merge |
|---|---|---|
| [31](https://github.com/LismarJ/Distributed-LinkChat/pull/31) | `partition.sh`, `heal.sh`, `scenario.sh` with a test bed, `workload.py`, and the K32 fix | `3686878` |

## Tasks and exit criteria

| Item | Result |
|---|---|
| Task 1: does a container see a changed fault file, and Q7 | **Partly.** Q7 was tried on Linux only. No recorded answer for the fault file on Docker Desktop |
| Task 2: `partition.sh`, `heal.sh` | Mostly met (finding 7) |
| Task 3: fault rules, and who could talk | **Partly.** `slow-and-lossy` never proves its rules applied |
| Task 4: scenarios | 21 of 22. `unauthorized` waits for TLS, and there is no version on the fake network |
| Task 5: `workload.py` | Met |
| Task 6: a log of every run in `docs/experiments/runs/` | **Partly.** The code writes it, and no S6 log is committed |
| Exit: every scenario exists and runs, the others pass | **Not shown.** Pull request 31 says the Docker scenarios were not run again on the merged code |

## Findings

**How we know:** "reproduced" means the real `scenarios.py` and `testbed.py` ran against fake client
pages, or the shell scripts against a fake `docker`.

### Must fix

#### 1. HIGH: a client that refuses or stops taking messages still gives PASS

- **Where:** `scripts/native/testbed.py`, `send` and `burst`.
- **What happens:** a failed `send` returns quietly, and an error in the background sender is lost.
  The final check compares only the messages that were accepted, so it shrinks with the failure.
  - Alice's page answers 500 from message 15 on: `two-nodes` prints PASS with 14 messages.
  - One POST of `long-backlog` times out: it says "alice wrote 1000 messages", the history has 50,
    and it prints PASS.
- **How we know:** both reproduced.
- **Fix:** `send` raises unless the scenario says the client may die, and `burst` keeps and raises its
  errors, as `writing` does.
- **Test:** a fake page that answers 500, and one that times out. Both must fail.

#### 2. HIGH: if `inspect` prints nothing, the relay checks pass

- **Where:** `testbed.py`, `inspect`, and the three checks that take its result.
- **What happens:** exit code 1 is allowed. If `docker exec` ends with 1 and no answer, `inspect`
  returns `{}`, and every check over an empty set reports no problem. `baseline` prints PASS with no
  relay looked at. This is the relay check that all scenarios share.
- **How we know:** reproduced. No input is known that crashes `inspect` today.
- **Fix:** return one entry for every relay asked, `None` if it gave no answer.
- **Test:** output with no JSON gives `None` for every relay.

### Should fix

| # | Severity | What happens | Fix |
|---|---|---|---|
| 3 | MEDIUM | `slow-and-lossy` passes when no fault is applied (reproduced) | Require more than three copies offered for each message, which only a lost answer causes. (The first advice, `already_present > 0`, can fail by chance: Bob is online, so a copy he has read is `stored` again) |
| 4 | MEDIUM | `two-down-then-split`: Bob usually has all 10 messages **before** the split, so two failures plus a split with waiting mail is not tried on containers. Read | Split first, start Bob afterwards |
| 5 | MEDIUM | `restart-fast` prints PASS when the others did see the relay down, so the restart was not fast. Read | Fail, or retry |
| 6 | MEDIUM | A scenario named twice keeps only the last result: a first failure and a second success give "1 of 1 passed" and exit code 0 (reproduced) | Keep a list of results, not a dictionary by name |

### Nice to have

| # | Severity | What happens |
|---|---|---|
| 7 | LOW | If a move fails halfway, `heal.sh` says healed and leaves a relay on no network. It looks only at the second network (reproduced) |
| 8 | LOW | Every log says "with uncommitted changes": the log file is created before `git status` runs (reproduced). With `LINKCHAT_SKIP_BUILD=1` it names a commit the image may not hold |
| 9 | LOW | An unexpected error ends `all` with no verdict for the rest (reproduced) |
| 10 | LOW | On Windows the command time limit does not stop a script that hangs: a 1 s limit returned after 8 s (reproduced) |
| 11 | LOW | The scenarios use the addresses that `net-up.sh` tells a user to take when 10.77 is busy. Read |
| 12 | LOW | A second `partition.sh --network` without `heal.sh` puts both groups on the same side, while it reports them apart. From `code-review`, read |
| 13 | LOW | A relay that lies, and repeats one read message among 127 bad ones, holds back all newer mail from that contact. It is the attack of [S0](S0-review.md) finding 2 by a lying relay, which Report 4 leaves outside the model. From `code-review`, read |

No test covers `Testbed.send`, `burst`, `inspect`, `finish` or the exit code after a failure. A fake
page of about 40 lines is enough for findings 1, 2, 3 and 6.

## Checked and found correct

- The comparison of histories finds loss, duplicates, another order, wrong state and gaps.
- The wait for "converged" checks the four conditions of freeze §6.3.
- The percentiles are right at 1, 2 and 100 values, and a slow answer does not delay later messages.
- The K32 fix: three ways of breaking it each failed its tests.
- Containers, volumes and fault rules are removed after a failure or Ctrl-C.

## Not checked

Any scenario on real containers, `docker network connect` on Docker Desktop, the clock difference
between Windows and the Docker machine, and `workload.py` against the phase 1 system.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 2 |
| MEDIUM | 4 |
| LOW | 7 |

**Verdict:** warning. Fix 1, 2, 3 and 6 before using a green run as evidence.
