# Checkpoints of the phase 2 review

What is saved, so the review can go on from here if the session ends. The plan and the state of
each step are in [README](README.md).

**To go on:** review `main` at `3686878` in a separate worktree
(`git worktree add --detach <folder> origin/main`, then `uv sync --extra dev` in it). The baseline is
in [S0-review](S0-review.md), "State of `main`".

## Checkpoint 1: after S0 (28 December 2026)

| Step | State |
|---|---|
| S0 | Recorded in [S0-review](S0-review.md): 2 high, 4 medium, 1 low |
| S1 | Since recorded in [S1-review](S1-review.md): 1 medium, 4 low |
| S2a | Since recorded in [S2a-review](S2a-review.md): 2 medium, 3 low |
| S3 to S6 | Not started |

The lists below are first results. They move into the record of their step once it is written.

### S1 (pull request 24), from `code-review`

| Finding | On `main` |
|---|---|
| `docker/entrypoint.sh` still ran `ray start` after Ray was removed | Fixed: no `ray start` is left |
| A stand-in copy lost its hint, so a `sent` message could stay on two relays | Fixed: there are no hints, and repair copies (S5). Read, not tried |
| `receiver.py`, `_ack`: with 8 or more relays, one round can hold more ids than one `ack` allows | Present. Read, not tried |
| One hung relay delays every round | Bounded: `fetch` ends after 2 s |
| The same warning every second while three relays are down | Present. Read |
| `_round` is over 50 lines | Present |

### S2a (pull request 22), from `code-review`

Not checked on `main` yet. The review agent is checking them.

| Finding | Note |
|---|---|
| `server.close` can hang on a connection that was cancelled before it ran | `c6d24b2` seems to fix it |
| With TLS, `MAX_CONNECTIONS` does not count connections still in the handshake | TLS is not built yet |
| A huge integer in the fault file raises `OverflowError` | Open |
| An empty `LINKCHAT_FAULTS` stops the process | `4c1f225` refuses every empty variable, on purpose |

## Checkpoint 2: after S3

Reached on 28 December 2026. S0 to S3 are recorded. The lists under checkpoint 1 are now part of
those records.

| Step | Record | High | Medium | Low | Fix first |
|---|---|---|---|---|---|
| S0 | [S0-review](S0-review.md) | 2 | 4 | 1 | An outsider can make a `sent` message disappear |
| S1 | [S1-review](S1-review.md) | 0 | 1 | 4 | New messages wait behind read ones (same as S0, finding 2) |
| S2a | [S2a-review](S2a-review.md) | 0 | 2 | 3 | Small requests use very large memory |
| S3 | [S3-review](S3-review.md) | 0 | 1 | 4 | No test notices if expired mail stays |

**Next:** S4 (pull requests 26 and 30), S5 (28 and 29), S6 (31).

## Checkpoint 4: all seven steps recorded

Reached on 28 December 2026. The review is finished. The order of the fixes is in
[README](README.md), "What to fix first". The lists below are history: each row is now in the record
of its step, or left out there because K12 or an earlier finding already has it.

## Checkpoint 3: S6 and S4 recorded, S5 running

S6 is in [S6-review](S6-review.md): 2 high, 4 medium, 7 low. It finished before S4 and S5.
S4 followed, in [S4-review](S4-review.md): 2 medium, 7 low. Its rows below are now in that record.
Only S5 is left.

`code-review` results for the two steps still running. Not yet checked, except where said:

| Step | PR | Finding |
|---|---|---|
| S4 | 26 | A hostile page can read and send chats. Fixed since (K20) |
| S4 | 26 | `.dockerignore` lets `__pycache__` folders of `src/` into the image |
| S4 | 26 | Naming a node twice makes `kill-nodes.sh` report a failure |
| S4 | 26 | A second client on one folder did not name the folder. Fixed since (`4c1f225`) |
| S4 | 30 | A healthy relay fails the first call after its pause, so an idle client gives it the keys late |
| S4 | 30 | While fewer than three relays take the keys, the client retries every second with no backoff |
| S4 | 30 | With `LINKCHAT_HOST=::`, the page refuses `[::1]`. A later commit of the same PR (`aaca922`) seems to fix it |
| S5 | 29 | A failed repair visit is logged like an idle one (also in S3, finding 3) |
| S5 | 29 | A full relay downloads the same records on every visit and logs nothing |
| S5 | 29 | `ae.push` counts the bundles sent, not those taken |
| S5 | 29 | The docstring of `difference` can be read the wrong way |
| S5 | 29 | The "standing in" count stays above zero after a split heals |
| S5 | 28 | A stranger can `push` records that expire in 10^18 s and fill a relay. Part of K12, but the expiry has no limit |
| S5 | 28 | A reply can be missing from your own conversation while an older message is held |
| S5 | 28 | The log no longer says which relay missed an `ack` |
