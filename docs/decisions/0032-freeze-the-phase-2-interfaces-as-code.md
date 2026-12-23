# ADR-0032: Freeze the phase 2 interfaces as code, with thirteen corrections to the design

**Status:** accepted 2026-12-22 by both developers · **Date:** 2026-12-22 · **Deciders:** the team (both developers)
**Amended 2026-12-22 by [ADR-0033](0033-simplify-the-phase-2-design.md):** corrections 3 (the expiry of tombstones) and 6 (a `wait` over its limit) have nothing left to correct, and the work classes became one limit. The [freeze document](../design/phase-2-interface-freeze.md) is up to date.
**Applies to:** phase 2 · **Refines:** [ADR-0008](0008-relay-interface-and-envelope-format.md) (the ports), [ADR-0023](0023-asyncio-tcp-wire-protocol.md) (the wire), [ADR-0024](0024-repair-converges-to-the-target-set.md) (repair)
**Inputs:** SDD [§7.8, §7.14, §8](../reports/Report3-Native-Software-Design-Document.md) · [blueprint](../planning/phase-2-blueprint.md) S0, task 4
**Result:** [`../design/phase-2-interface-freeze.md`](../design/phase-2-interface-freeze.md)

## Context

Two developers start in parallel on 22 December. Dev B's first step (S2a) needs
the new port types on its first day, but the blueprint creates them in Dev A's
first step (S1), merged a day later. Phase 1 solved the same problem at gate G0 by
committing `core/ports.py` before either side started.

Writing the interfaces out in full, with every field and limit, also showed that
SDD §8 could not be built as written. Some of the gaps would have lost messages.

## Decision

1. **The freeze is code wherever code can express it**: types, signatures, limits, the
   operation and error tables, the roster and the two digests. It lands now, before S1
   and S2a. Tests pin it. Message bodies, logs, commands and the parts not written yet
   are in the freeze document.
2. **Definitions only.** No graded mechanism is written here.
3. **`native/contracts.py` is the seam** between the two developers: `RelayService`
   (Dev A implements, Dev B calls), and `StartServer`, `ConnectPeers` and
   `ConnectDirectory` (the reverse).
4. **The corrections and the plan changes below** are part of this decision.

### Corrections to the design

| # | The design said | Problem | Now |
|---|---|---|---|
| 1 | `digest`, `push` and `fetch_ids` return bare values (§8.1) | The drop rule needs the epoch of whoever confirmed, and the port threw it away | `PeerReply(epoch, value)` |
| 2 | `digest` returns only what differs, with no size limit | An answer cut short looks like agreement, and agreement licenses deleting a copy. 50 000 mailboxes in one request are 5 MB, against a 1 MiB frame | Batches, and an explicit `equal` list. A mailbox in neither list was not compared |
| 3 | A digest answer lists `(id, is_tombstone)`, and the caller applies the tombstones it lacks (§7.8.2) | **No expiry is sent, so the caller must invent one, and two relays then renew each other's tombstones for ever.** Simulated with two relays: still there on day 60, when the simulation stopped, against day 7 when the expiry is carried | A tombstone travels with its expiry, and a copy keeps it |
| 4 | Only `probe` carries the roster fingerprint, but every relay operation can answer `roster_mismatch` | The other four had nothing to compare | It is in the request envelope of every relays-only operation |
| 5 | `probe` shares the limit of 16 with bulk repair | A relay busy refilling a peer answers probes late, and its peers call it dead | `probe` moves to the class of `status` |
| 6 | A `wait` over the limit is "refused"; bad fields are `bad_request` | No code for the first, no core exception for either, so the mapping was not one to one | `busy`; `RelayBusy`, `BadRequest`, `Unauthenticated` |
| 7 | `store` answers one of three confirmations | It can also answer `expired`, which phase 1 counts as a confirmation today | `store` returns its outcome; only `accepted` ones count. A bad record in a `push` is `invalid`, and the rest of the batch goes on |
| 8 | `get_prekeys` has no errors | A relay still refilling would say "none", and the user would be told that their contact has never been online | It answers `syncing` if it lacks the bundle |
| 9 | Bundles, acknowledged ids and tombstones per message have no limit | Phase 1 accepts a 900 KB bundle (reproduced), so a cap on how many bundles bounds nothing | A limit on each. The largest body is 872 628 bytes |
| 10 | "Repaired" is `under_replicated == 0` | Just after a kill it is still 0, because nobody has noticed | `status` adds `peer_epochs`; the freeze document defines "converged" (§6.3) |
| 11 | A roster entry "may list two addresses", with no syntax | S2a and the partition scripts need one | `name=host:port+host:port` |
| 12 | Every parameter is an environment variable (§7.15) | Two processes with different message limits refuse each other | Only timings that one process uses alone |
| 13 | `handoff` becomes an alias of `push`, and `pull` gains paging | Their results differ, and phase 1 code still calls both | New methods `push` and `pull_page`. `pull` goes in S3 and `handoff` in S5, each with its last caller |

### Changes to the blueprint

| Step | Change | Why |
|---|---|---|
| S0 | Lands the types of S1's tasks 1 and 8, except the relay names | S2a needs them at once |
| S1 | Gains `MailboxStore.entries`, `mailboxes` and per-record `absorb` outcomes, from S5 | S5f needs them on 27 December, before S5 is merged |
| S1 | `send_to_three` counts only accepted outcomes. `store` also refuses an expiry that is not finite: `NaN` is stored today, never expires and uses the quota (reproduced) | Correction 7, R9 |
| S1 | `ring.py` and `MailboxStore` take the relay names, not a `Roster` | A client has only `directory.relay_names` |
| S1 | The receiver drops invalid copies before merging, from S4 | Dev A changes `receiver.py` in S3 while Dev B works on S4 |
| S1 | The receiver splits acknowledgements at `MAX_ACK_IDS` before signing, and puts no overall 5 s limit on `fetch`. Tests: more than 1 000 ids; eight slow pages | Found by the review of this freeze. Either one leaves a long backlog undelivered |
| S1 | The receiver stops logging the mailbox id | ADR-0028 |
| S2a | Gains `native/peers.py`, from S3. `probe` in the control class | One developer owns the bytes |
| S3 | Deletes the old `pull`, in the port, the fake and `peers.py` | Its last caller, `resync`, moves to `pull_page` |
| S4 | Also refuses a bundle over `MAX_BUNDLE_BYTES`. Logs a warning when a relay's fingerprint differs from the client's | Correction 9; Report 4 §3.6 promises the warning |
| S5 | Ports `test_fuzz_two_failures.py` to the new repair rounds | It calls `handoff_round`, which S5 deletes |
| S6 | Waits for "converged", not for `under_replicated == 0` | Correction 10 |

**Done early, on 2026-12-22**, because the defects are in code that already runs:
the S1 rows on accepted outcomes, expiry, invalid copies, acknowledgements, `fetch` and
the log, and the bundle size of S4. The message and tombstone lifetimes of S1's task 6
came with them, since the expiry limit depends on them. Each has a test that failed
before the fix.

The review of those fixes found one more defect. In phase 1, a primary that was full
dropped a handed-over record without an error, and the stand-in then deleted its own copy.
Now `handoff` raises `MailboxFull` if any record was not taken. The same review showed
that the limit on expiry must apply to `store` only, not between relays, so SDD §7.7 was
corrected.

S2a grows and S3 shrinks by the same work. S1 gains some work and loses some. The
team has not re-estimated any step.

## Alternatives considered

### Freeze on paper, as the blueprint said
- **Pros:** nothing to merge before starting.
- **Cons:** each developer types the same definitions from a table, and nothing notices when they differ.
- **Why not:** most of the corrections appeared only when the types and sizes were written out.

### Let S1 create the types, and give Dev B temporary ones
- **Pros:** the blueprint stays as it is.
- **Cons:** Dev B's first two days are built on copies that must then be replaced.
- **Why not:** it moves the disagreement to the day of the merge.

### An interface language (protobuf)
- **Pros:** the codec is generated and typed.
- **Cons:** a build step, a second type system next to the core's dataclasses, and it cannot express the ports.
- **Why not:** ADR-0023 chose msgpack, and twelve small messages do not justify it.

## Consequences

### Positive
- Both developers can start at the same time, and neither waits for the other before 24 December.
- A changed interface fails a test instead of failing at the merge.

### Negative
- Until S1 deletes them, the Ray adapters carry stubs that raise `NotImplementedError` for the new peer calls.
- `RelayPeers` briefly has both the old and the new methods.

### Risks
- **An interface is still wrong.** The freeze document §10 says how to change one: small, agreed, and in its own pull request.
- **Someone updates the expected value to make a test pass.** The test's first lines say not to, and the other developer reviews every step.

## How it was checked

- A throwaway stub of each side, written against the frozen files only, exchanged
  `probe`, `digest`, `push` and `fetch_ids` over localhost, and refused a wrong roster.
- One independent review read the freeze as each developer. It found seven gaps, all
  fixed: among them the unsplit acknowledgements and the server not knowing its own name.
- Seven deliberate interface changes, made in a copy, were each caught by the tests.

## Follow-up: Report 4

Report 4 is the submission, so it was left alone until this was accepted. Changed on
2026-12-22:
- **§3.6**, the protocol row and "When something fails": relays compare fingerprints in every call between them, not only in probes.
- **§3.9**: 16 status requests **and probes**.
- **§3.11**, step 3: the limit on expiry applies to what a client stores, not to copies between relays.
- **§3.12**: a bundle has at most 512 bytes.
- **§3.14**, step 2: the answer names the mailboxes that match, and gives the expiry of each tombstone.
- **§4.2**: the field is `mailbox_id`.
- **§3.16**: `under_replicated` returning to zero shows that repair has finished only once every relay has noticed the failure. `status` also gives the last epoch seen from each relay.

## Assumptions and open questions

F1 to F7 in the [freeze document](../design/phase-2-interface-freeze.md) §2. F2 was
answered with this decision: Dev B writes `peers.py`. Still needed before coding: who
is Dev A and who is Dev B (F1).
