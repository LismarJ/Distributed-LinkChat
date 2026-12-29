# Review of S3: the relay node

For Jocdan and Lianet. `main` at `3686878`, reviewed on 28 December 2026. It joins the
`code-review` skill and one review agent that applied the ECC and ponytail rules. No code was
changed.

**In short:** S3 works. The review found no way to lose a `sent` message in its code. What is
left is one gap in the tests and some silent or untested places.

## Pull request of this step

| PR | What it brought | Merge |
|---|---|---|
| [25](https://github.com/LismarJ/Distributed-LinkChat/pull/25) | The relay as a plain process: lifecycle, probes, boot epochs, startup pull, JSON logs, `relay` command | `2edc146` |

`inspect` came later, in `39eabb3` (pull request 26), as the blueprint says.

## Tasks and exit criteria

| Item | Result |
|---|---|
| Tasks 1 to 6 | All met |
| Test: the others notice a stopped relay within 3 s | **Partly.** The test uses a short probe period. With real processes and default timings it took 2.6 to 3.5 s. ADR-0022 says about 3 s |
| Test: logs never contain a mailbox id | **Partly** (finding 2) |
| The other tests to add | Met |
| Exit: seven relays probe, detect a stop and a restart, and refill | Met, also with seven real processes |
| Exit code 0 after SIGTERM | Not run: that test is skipped on Windows |

## Findings

### Should fix

#### 1. MEDIUM: no test fails if the relay stops deleting expired mail

- **Where:** `src/linkchat/native/relay.py`, `run`; the existing test calls `_sweep` by hand.
- **What happens:** without the `ttl_sweeper` task, a relay keeps expired mail for ever, against
  requirement R9. Expired records count towards the limits, so a mailbox with 1,000 of them refuses
  every new message.
- **How we know:** reproduced. With the task removed, the 31 relay and inspection tests pass.
- **Test:** start a relay with `run()`, store a record that expires in 0.1 s, and wait until it is
  gone without calling `_sweep`.

### Nice to have

#### 2. LOW: the check for mailbox ids in logs misses the sync and repair lines

`tests/test_native_relay.py` checks `store` and `publish_prekeys` only. With mailbox ids added to
`sync.done` and `ae.round`, no test failed. The code is clean today: no id was found in the logs of
seven real relays. **Fix:** apply the same check to the logs of the repair test.

#### 3. LOW: a failed visit or startup pull leaves no trace

- **Where:** `src/linkchat/core/repair.py`: `resync` returns on `RelayError`, and a visit
  suppresses it.
- **What happens:** a peer that refuses everything logs the same line as a visit with nothing to do,
  and `under_replicated` stays above 0 with no reason given. Records refused as `FULL` are not
  counted or logged. The second half came with S5 (`ff2d1a6`).
- **How we know:** reproduced with a peer that answers `BadRequest`.
- **Fix:** put the error's type in the report and in the `ae.round` and `sync.done` lines.

#### 4. LOW: nothing checks that the settings reach the relay

`native/__main__.py`. Swapping the number of misses and of hits, or dropping the three intervals,
breaks no test. The code is right today. **Test:** build a relay from five different values and
check its fields.

#### 5. LOW: `loop.failed` does not say where the error happened

`core/loops.py`. Freeze §6.4 asks for `error` and `where`. The warning of each failed round has only
`error`. **Fix:** pass `exc_info` to that line. Read, not run.

## Checked and found correct

- Seven real processes with 3,000 and 40,000 messages: no false "unreachable" and no failed loop.
  `under_replicated` returned to 0 in 8 to 10 s after a kill.
- A fast restart gets a new epoch and starts repair at once. Confirmations from the old epoch do not
  count.
- A restarted relay got 18,600 records back in 2.0 s.
- Store changes cannot be seen half done by sync, repair, `ack` or `store`.
- Bad configuration exits with code 2, a loop that gives up with code 1. About 6,000 malformed key
  bundles were refused cleanly.
- The findings of the first `code-review` pass on envelope checks, refill time, key bundles and
  fractional settings are fixed (K1, K3, K2, K5).

## Seen and not counted

The startup pull gives up on a peer at its first lost call. With one holder left and 20% of calls
lost, the relay became ready with only part of its share, and repair finished it 7 to 15 s later.
The design accepts this (SDD 7.8.1).

## Not checked

SIGTERM, Docker, a real network split and TLS.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 0 |
| MEDIUM | 1 |
| LOW | 4 |

**Verdict:** approve. Add the test of finding 1.
