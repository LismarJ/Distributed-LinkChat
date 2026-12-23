# Guide to the simplification of phase 2

**Written:** 2026-12-22 · **Branch:** `refactor/p2-simplify-design`, on top of `fix/p2-s0-latent-defects`
**For:** both developers, and anyone new to the code. You need to know what a relay, a mailbox and an acknowledgement (`ack`) are. If you do not, read sections 1 and 2 of [Report 4](../reports/Report4-Phase-2-Architecture-Report.md) first.

## 1. Why we did this

At the defence, each of us must be able to explain and change any part of the system alone. The design was correct, but some parts were harder to explain than they were useful. We removed those parts before anyone wrote them.

**What is not here:** no phase 2 feature works yet. This batch changes definitions, limits, tests and documents. The mechanisms we are graded on are still ours to write.

The decision, its costs and its evidence are in [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md).

## 2. What changed in the design

| Before | Now | Why it is easier |
|---|---|---|
| A relay deleted its extra copy once three others confirmed theirs | A relay never deletes a copy because others have one | No proof is needed that the last copy is safe |
| A relay remembered each deleted message (a *tombstone*) and told the others | Only the recipient's signed `ack` deletes. If an old copy comes back, the client recognises it and acknowledges it again | The client already kept a table of seen messages, so nothing new is needed |
| The client left a call waiting on each relay until mail arrived | The client asks every relay once a second | No calls stay open, so there is nothing to clean up |
| Four kinds of call, each with its own limit | One limit: 256 calls at once, then `busy` | One number to explain |
| Fault rules fixed when a container starts | One file that every process reads again when it changes | A test can start and end a partition without restarting anything |
| Two long design documents | One: Report 4. Report 3 is history | Nothing to keep in step |

## 3. The two ideas to understand well

### Why a message is not shown twice

A relay that missed an `ack` still offers its copy, so the client can receive the same message again. The client looks for its id in the table of seen messages, finds it, shows nothing and sends the `ack` again.

That table is now the only protection against repeats. **Never delete rows from it.** A method that does, `History.trim_seen`, exists and nobody calls it. Step S1 removes it.

### The skip list

A relay answers with at most 128 messages, the oldest first. Some may be impossible to open: junk from an outsider, or a message that arrived before another one it needs. The client never acknowledges what it could not read, so they stay on the relay.

Imagine 128 of them at the front. Every answer would contain the same 128, and the good messages behind them would never arrive. So:

1. What fails to open goes on a list. The client sends the list with each request, and relays leave those out **before** counting to 128.
2. When no relay sends a full answer, the client has reached the end. If 20 seconds have passed since the list was last emptied, it empties the list, and everything is tried again.

Why not give each message its own 20 seconds? We tried that in a simulation. With 2 600 unreadable messages, the first ones came back before the client reached the last ones, and the good messages never arrived.

## 4. The commits, one by one

Every commit passes all the checks alone, so you can read and test them one at a time.

| Commit | What it does | Where to look |
|---|---|---|
| `docs(decisions): simplify the phase 2 design` | The decision, and a note in each older decision it changes | ADR-0033 |
| `refactor(core): name the clock margin after what it is for` | `TOMBSTONE_GRACE_S` becomes `CLOCK_GRACE_S`. It protects against clocks that disagree, and that is still needed without tombstones | `constants.py`, `mailbox.py` |
| `refactor(core): take tombstones out of the phase 2 messages` | Relays now compare and send only messages and key bundles. The digest covers ids only | `ports.py`, `digests.py` |
| `refactor(core): state that relays never delete extra copies` | The rule, written where you will implement it. A sender is stopped at 1 000 messages per mailbox, but repair between relays may go up to 8 000 | `ports.py`, `constants.py` |
| `feat(core): let a client skip envelopes it cannot open` | `fetch` takes a `skip` list and returns at most 128, oldest first. The fake relay in the tests already does it | `ports.py`, `tests/fakes/transport.py` |
| `refactor(native): drop the parked wait call` | One operation less on the network: eleven | `native/contracts.py` |
| `refactor(native): use one limit on calls` | 256 at once. Only `probe` is never refused, because a relay that is busy must not look dead | `native/contracts.py` |
| `docs(…)`, one per document | The interface freeze, Report 4, Report 3, the blueprint, the compliance audit and this guide | `docs/` |

**Why is phase 1 code still there?** Ray's code still uses tombstones and `wait_for_mail`. If we deleted them now, phase 1 would stop working before phase 2 exists. They go in step S1, together with Ray. Section 3 of the [freeze](../design/phase-2-interface-freeze.md) lists every leftover and the step that removes it.

## 5. The tests that protect this

| Test | The mistake it catches |
|---|---|
| `test_unreadable_envelopes_do_not_hide_the_mail_behind_them` | Counting to 128 first and skipping after |
| `test_a_fetch_gives_the_oldest_records_first_and_at_most_one_chunk` | A different order, or no limit |
| `test_a_missing_envelope_changes_the_digest` | Two relays that differ and do not notice |
| `test_only_a_probe_is_never_refused_as_busy` | A busy relay that looks dead |
| `test_one_acknowledgement_covers_a_whole_round` | Limits that would force the client to split an `ack` |
| `test_the_limits_leave_room_to_merge_every_relays_full_mailbox` | A limit too small to join both sides after a partition. Step S1 must still test that `absorb` uses it |

The skip list's 20 seconds, and the claim that nothing is lost, were checked only in simulations. They need real tests in steps S1, S5 and S7.

## 6. What it costs

- After a partition, a message can stay on up to seven relays until it is acknowledged or expires.
- A message can arrive up to one second later, and about three if a relay is silent.
- Each open conversation makes seven calls a second.

## 7. A bug we found and did not fix

`test_a_held_message_is_announced_again_when_released` can fail now and then. It is a real bug from phase 1, not from this batch.

A message whose predecessor is missing is hidden for 30 seconds. Then the client tells the browser to refresh (`_announce_later`, in `core/client/client.py`). On our laptop about one timer in five ended up to 18 ms early. The browser then refreshes too soon, does not see the message, and shows it only when something else happens in the conversation.

If CI fails on that test alone, run it again. The fix is small and waits for a decision by both of us.

## 8. What to do next

- **Dev A:** step S1 of the [blueprint](../planning/phase-2-blueprint.md). Read section 4 of the freeze first, above all rules 2 to 8.
- **Dev B:** step S2a. The limits are in `native/contracts.py`.
- **Both:** decide who is Dev A and who is Dev B, and whether to build X3, which would let the recipient delete messages that nobody can open. ADR-0033 lists it as open.
