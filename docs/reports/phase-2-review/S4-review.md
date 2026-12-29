# Review of S4: client directory, image and scripts

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed, and Docker was not started.

**In short:** S4 works, and no message was lost in any run. The fixes that the earlier
[review of PR 26](../PR26-review-2026-12-26.md) asked for are in. Fix finding 1: a client that
restarts with thousands of waiting messages floods the relays.

## Pull requests of this step

| PR | What it brought | Merge |
|---|---|---|
| [26](https://github.com/LismarJ/Distributed-LinkChat/pull/26) | Client directory, entry point, image, native scripts, checks of envelopes and key bundles | `b4664f4` |
| [30](https://github.com/LismarJ/Distributed-LinkChat/pull/30) | The fixes of the review of PR 26 | `0f843fb` |

## Tasks and exit criteria

| Item | Result |
|---|---|
| Tasks 1, 2 and 6 (directory, entry point, hardening) | Met |
| Tasks 3 and 4 (image and scripts) | Met by reading; the script tests pass |
| Task 5: memory per relay | Met on record (SDD Q9: 28 MiB per relay), not measured again |
| Exit: chat in the browser and five scenarios by hand | Met according to the blueprint, not repeated |
| Points of the review of PR 26 | Fixed, except one line: `methodology-compliance.md` still names `scripts/env.sh` |

## Findings

**How we know:** "reproduced" means seven real relay processes on one Windows laptop, unless a
line says otherwise. Times are sizes, not exact values.

### Should fix

#### 1. MEDIUM: after a restart the client sends everything at once, then treats healthy relays as dead

- **Where:** `core/client/history.py`, `due_outbox` (no `LIMIT`) and `outbox.py`, `run_once`.
- **What happens:** every due message starts together, with three connections each. A relay closes
  connections over 512 with no answer. The client reads that as "dead" and skips the relay for 3 s,
  also for reading.

| Waiting | Calls open at once | A new message waits | Reading meanwhile |
|---|---|---|---|
| 1,000 | 3,007 | 1.0 s | normal |
| 3,000 | 9,007 | 9.5 s | one round with no relay at all |
| 5,000, review agent | 15,007 | 25 s | five rounds with no relay |
| 5,000 with `LIMIT 64`, review agent | 199 | 6.9 s | all seven always |

- **How we know:** 1,000 and 3,000 reproduced twice. After a long split the burst does not happen,
  because the retry times have spread out.
- **Fix:** add `LIMIT 64` to the query. The loop already runs again at once while something is due.
- **Test:** 200 due messages and a `send` that counts how many run together: at most 64, all sent.

#### 2. MEDIUM: more than about 2,000 messages to one offline contact keep everything busy

- **Where:** `outbox.py`, the retry limit of 30 s; `core/replication.py`.
- **What happens:** a mailbox takes 1,000 messages per relay, so about 2,000 become `sent`. Each of
  the others is offered to all seven relays about every 15 s, with its 4 KB.
- **How we know:** by the review agent: with 5,000 messages the client made about 970 calls a second
  and used about 93% of one core. Other contacts still work.
- **Fix:** when every relay that answered said `full`, wait much longer, for example 5 minutes.
- **Test:** relays that answer `MailboxFull`, then room again: retried later, and still sent.

### Nice to have

| # | Severity | What happens | How we know | Fix |
|---|---|---|---|---|
| 3 | LOW | `POST /api/contacts` accepts an id with a line break at the end and stores a contact that is nobody. It cannot be removed | Reproduced | `fullmatch` |
| 4 | LOW | A message text with half an emoji (`\ud800`) gives a 500 and not a 422 | Reproduced | Refuse text that is not UTF-8 |
| 5 | LOW | A relay that is healthy again still fails the first call after its pause, so an idle client gives it the keys up to a minute late | Read | Look again from a timer |
| 6 | LOW | While fewer than three relays take the keys, the client retries every second with no backoff | Read | Grow the delay up to the normal one |
| 7 | LOW | With `LINKCHAT_HOST=::`, the page refuses `[::1]` | Read | Allow `[::1]` for a wildcard address |
| 8 | LOW | `.dockerignore` names `__pycache__` only at the root, so the ones under `src/` go into the image | Read | `**/__pycache__` |
| 9 | LOW | Naming a node twice makes `kill-nodes.sh` report a failure after killing it | Read | Skip repeated names |

## Checked and found correct

- A false `Host` gets 400, and a cross-site `POST` is refused. Path tricks give 404, and the page
  never inserts raw HTML.
- The pause for a dead relay: one question goes to look and no message waits for it.
- Envelope size and id, prekey signatures and the limit of 10,000 bundles.
- The scripts check that a container is ours before they stop it, and publish the page only on
  `127.0.0.1`.

## Not checked

Docker, a real network split, a real browser, Linux, and the test with two real client programs,
which is skipped on Windows.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 0 |
| MEDIUM | 2 |
| LOW | 7 |

**Verdict:** approve. Fix 1 first.
