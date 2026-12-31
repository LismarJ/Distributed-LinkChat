# A learning roadmap for LinkChat

**Written for:** a team member who must be able to explain and modify the whole system at the individual defence, not only the part they wrote.
**Time:** about 4 to 6 focused days for the full path; the first two days are enough to demonstrate and talk about the system.

The examiners grade three things: that the system works, that you can explain why every guarantee holds, and that you can predict what happens when something breaks. This roadmap is ordered to build those three in that order.

> **Written for the phase 1 system.** `src/linkchat/ray_runtime/`, `scripts/up.sh`,
> `scripts/scenario.sh` and the other cluster scripts exist only on the branch
> `ray-prototype` and the tag `phase-1-submission`: switch to it to follow the stages that
> use them. For phase 2, continue with
> [Report 4](../reports/Report4-Phase-2-Architecture-Report.md) and the
> [guide to the relay without Ray](2026-12-25-relay-without-ray-guide.md).

---

## Stage 0: Frame the problem (about 1 hour)

Read, in this order:

1. [`Orientacion.pdf`](../Orientacion.pdf): the one-page brief. Note the words "entrega diferida" (deferred delivery) and "no se permite almacenar permanentemente toda la conversación" (the whole conversation may not be stored permanently). Those two phrases are the whole project.
2. [`README.md`](../../README.md): the layout section and "the design in one line": *Ray keeps the relays alive; we keep the data alive.*
3. [`docs/design/behavioral-contract.md`](../design/behavioral-contract.md) §§1–5: what a user can do, the four delivery states, the seven guarantees, and the six things we deliberately do not promise.

**Checkpoint:** without looking, say what a message's four states are and which one makes a distributed claim (`sent`, three distinct relays confirmed). Say what the system does *not* promise (delivery after the TTL, durability against losing every relay at once, partitions).

---

## Stage 1: Why the methodology shapes everything (about 1 hour)

1. [`docs/planning/phase-plan.md`](../planning/phase-plan.md) §1: the three graded phases (15 / 50 / 35%) and the rule "no Ray in phase 2".
2. [`docs/planning/methodology-compliance.md`](../planning/methodology-compliance.md) §0: the latest audit, and what is still open.
3. [`docs/decisions/0013-ray-free-core-for-phase-2.md`](../decisions/0013-ray-free-core-for-phase-2.md) and [`0019-python-for-every-phase.md`](../decisions/0019-python-for-every-phase.md).

**Why this matters:** the code is split into a `core` package that never imports Ray, and a `ray_runtime` package that does. That split is the reason phase 2 is achievable. Understanding the split is understanding the architecture.

**Checkpoint:** explain what would have to change for phase 2 and what would not. (Answer: only `ray_runtime` is replaced; `core`, the client, the UI and the tests stay.)

---

## Stage 2: The vocabulary (about 2 hours)

Read these small files in order. Each is short, pure Python, and has no Ray.

| # | File | What to learn |
|---|---|---|
| 1 | `src/linkchat/core/types.py` | The typed identifiers: `UserId`, `EnvelopeId`, `MailboxId`, `RelayName`. |
| 2 | `src/linkchat/core/constants.py` | Five relays, three copies, and the *reason* for each number. |
| 3 | `src/linkchat/core/envelope.py` | The envelope is always 4 090 bytes. Padding happens *before* encryption. `envelope_id` is a BLAKE2b hash of the bytes. |
| 4 | `src/linkchat/core/clock.py` | Time is injected, so expiry can be tested without waiting. |
| 5 | `src/linkchat/core/payload.py` | What is inside an envelope: the sender's clock, a predecessor reference, the text. |

**Exercise:** change `PAYLOAD_SIZE` (and the derived constants) in your head. Which assertion in `tests/test_envelope.py` breaks first, and why? Then run it.

**Checkpoint:** say why a relay can compute `envelope_id` without knowing anything about the message. (Because the id is the hash of what it already holds, so duplicates are recognised by content, not by a counter.)

---

## Stage 3: The contract between the two halves (about 2 hours)

1. `src/linkchat/core/ports.py`: the only way `core` talks to anything outside itself. Four ports: `RelayGateway` (one relay: `store`, `fetch`, `ack`, `wait_for_mail`, prekeys, `status`), `RelayDirectory`, `RelayPeers` (`pull`, `handoff`), and `Clock`.
2. Read the **error types** at the top of that file. Every failure a caller sees is one of ours. Ray's exceptions never cross this line.
3. [`docs/decisions/0008-relay-interface-and-envelope-format.md`](../decisions/0008-relay-interface-and-envelope-format.md): the rules that hold for every operation (idempotent; no history operation; only the recipient may `ack`).
4. `tests/test_core_is_ray_free.py`: the build fails if `core` imports Ray. Read how it checks.

**Key idea:** `fetch` has no parameter for "older than X". A relay cannot be asked for history, so requirement R9 ("do not become an archive") holds by construction, not by promise.

**Checkpoint:** list every operation a relay supports and say which one would let a relay leak history if it existed. (None does; that is the point.)

---

## Stage 4: The relay side: replication and repair (about 4 hours)

This is the part the examiners will press hardest. Read it slowly, with the tests open beside you.

1. `src/linkchat/core/ring.py`: rendezvous hashing. Given a mailbox, every process computes the same ordered list of five relays; the first three are its primaries. Why rendezvous and not consistent hashing: the measurement in the file's docstring and [`phase-1-work-plan.md`](../planning/phase-1-work-plan.md) §R1.
2. `src/linkchat/core/mailbox.py`: the in-memory store. Read `store`, `ack`, `fetch`, expiry and the tombstone rule. **A tombstone is written even when this relay never held the record**, so a late copy cannot resurrect an acknowledged message. Read the `DEFAULT_*` docstrings: they say which numbers are provisional.
3. `src/linkchat/core/replication.py`: the three-copy send. Write to the primaries at once; fall through the preference list when one fails; confirm when three *distinct* relays have answered. Read `tests/test_three_copy_send.py` next to it.
4. `src/linkchat/core/repair.py`: sync on restart (R6) and hinted handoff (R7). **Study this file most carefully.** A review on 2026-11-25 found that repair could destroy a confirmed message under two failures; the fix is written up in [`2026-11-25-review-and-durability-fixes.md`](2026-11-25-review-and-durability-fixes.md).

**Exercise (the one that matters):** on paper, kill relays 0 and 3 and then restart relay 0. Trace the state of a message that was confirmed by relays 0, 1 and 2 before the kills. Which relays hold it at each step? Then run `pytest tests/test_repair.py -v` and compare.

**Checkpoint:** explain why three copies is the minimum that survives two failures. (Two failures remove two holders; one must remain. With two holders, two failures could remove both.) Then explain why the rule is *not* safe under a partition. (A partition can leave all three holders on the far side, while both sides keep accepting writes. Phase 2 must solve this.)

---

## Stage 5: Running on Ray (about 2 hours)

1. [`docs/design/ray-architecture.md`](../design/ray-architecture.md) §§1–4: the cluster layout, both diagrams (§2 and §2.1), and the relay actor.
2. `src/linkchat/ray_runtime/relay_actor.py`: the actor and its decorator. Find `max_restarts=-1` (Ray restarts a dead relay), `resources={"relay_slot": 1}` (one relay per node), and the four concurrency groups. Read the supervisor: background loops restart on failure and the process exits after too many.
3. `src/linkchat/ray_runtime/gateway.py`: turns Ray calls into our errors. Note the per-call timeout (5 s) and the cached handle that is dropped on any failure.
4. `src/linkchat/ray_runtime/bootstrap.py`: creates the five named relays, idempotently.
5. [`docs/experiments/2026-11-26-phase-1-initial-experiments.md`](../experiments/2026-11-26-phase-1-initial-experiments.md): four experiments, in the methodology's format. **E4 is the one to understand**: each Ray concurrency group is its own event loop in its own thread, so waking a parked reader needs a thread-safe call.

**Checkpoint:** say what Ray does for us (finds nodes, knows who is alive, restarts actors, routes calls) and what we do (replication, repair, expiry, ordering, dedup, crypto). The table is in [`Report2-Architecture-and-Design.md`](../reports/Report2-Architecture-and-Design.md) §10.3; you should be able to produce it from memory.

---

## Stage 6: The client: storage, sending, ordering (about 4 hours)

1. `src/linkchat/core/client/history.py`: the SQLite database. WAL mode, `synchronous=FULL`, a unique index on `envelope_id`. The message states live here. Read `confirm_sent` and `give_up`, which decide `sent` and `not_delivered`.
2. `src/linkchat/core/client/outbox.py`: the retry loop. The row is written before the first attempt. Backoff is exponential with full jitter, 0.5 s base, 30 s cap. Read `_attempt`, which is where `not_delivered` is decided.
3. `src/linkchat/core/client/receiver.py`: fetch, merge, decrypt, commit, *then* acknowledge. The order matters: if the client acknowledges before it commits, a crash loses the message.
4. `src/linkchat/core/client/ordering.py`: a two-element vector clock plus a predecessor reference. Ordering never uses timestamps. Read the gap rule: a message whose predecessor never arrives is released after a timeout, marked as a gap.
5. `src/linkchat/core/client/client.py`: the façade that wires the above together. `DEFAULT_TTL_S` lives here.
6. `src/linkchat/core/mailbox_ids.py` and [`0007-mailbox-identifiers.md`](../decisions/0007-mailbox-identifiers.md): one mailbox per *direction* of a conversation, so a client never reads its own messages back.
7. `src/linkchat/core/client/overlay.py` and `events.py`: the relay view and the change notifications the UI uses.

**Exercise:** kill a client in the middle of a send (the `client-mid-send` scenario does this). What survives? (The outbox row, so the send resumes on restart; the recipient sees one copy.)

**Checkpoint:** explain why the client, not the relay, is the only permanent copy of history, and why that is the guarantee "the history is the clients'".

---

## Stage 7: Cryptography (about 3 hours)

Do not skim this. The examiners said: whoever integrates a library must read its specification.

1. [`0009-adopt-a-cryptography-library.md`](../decisions/0009-adopt-a-cryptography-library.md): why we did not write X3DH or the Double Ratchet ourselves.
2. [`0015-how-the-cryptography-is-used.md`](../decisions/0015-how-the-cryptography-is-used.md): the choices we made *on top of* the library (no one-time prekeys; bundles bound to the user id; a fixed envelope).
3. `src/linkchat/core/crypto/identity.py`: the identity key and the UserId, which is the BLAKE2b-256 hash of the public key. Self-certifying: holding the key proves the id.
4. `src/linkchat/core/crypto/bundle.py`: the signed prekey bundle relays hold. Relays refuse a bundle whose key does not hash to the user id.
5. `src/linkchat/core/crypto/sessions.py`, `src/linkchat/core/client/channel.py`, `src/linkchat/core/crypto/suite.py`: session state in SQLite, the encrypt/decrypt channel, and the glue to the library.
6. `src/linkchat/core/crypto/wire.py`: the exact byte layout of an envelope (the table in [`0008`](../decisions/0008-relay-interface-and-envelope-format.md)). The first 98 bytes are authenticated, so a relay that edits them breaks decryption.
7. `src/linkchat/core/crypto/acks.py` and [`0018-signed-acknowledgements.md`](../decisions/0018-signed-acknowledgements.md): only the recipient can delete their mail. Knowing both user ids is not enough.

**Checkpoint:** say what a relay can read in an envelope (that it exists, its mailbox, its expiry, and the ratchet header in the clear) and what it cannot (the text, or the sender's identity beyond the mailbox pair).

---

## Stage 8: The application layer (about 2 hours)

1. `src/linkchat/client_app/api.py`: the HTTP and WebSocket routes. Compare each route with the table in `behavioral-contract.md` §2. They should match exactly.
2. `src/linkchat/client_app/__main__.py`: the process entry point and its environment variables.
3. `frontend/src/`: the React UI. `App.tsx` and `api.ts` first, then `Conversation.tsx` (where the four states are shown) and `RelayPanel.tsx` (the relay view). The built output is committed under `src/linkchat/client_app/static/` (ADR-0017), so you do not need Node to run the system.
4. `scripts/dev_ui.py`: runs several real clients over in-process fake relays, so you can explore the UI without Docker or Ray. Use it to watch a `pending` tick turn into `sent`.

---

## Stage 9: Prove it yourself (about 3 hours)

1. **The unit suite.** `scripts/check.sh` runs ruff, mypy `--strict` and pytest. Expect 507 passed and 20 skipped (the skipped tests need Linux `fork` and `SIGKILL`).
2. **The fuzz test.** `tests/test_fuzz_two_failures.py`: seeded random runs with two relays down together. Read the harness before running it. Its history is instructive: a first version passed a planted bug. The lesson is in [`2026-11-25-review-and-durability-fixes.md`](2026-11-25-review-and-durability-fixes.md) and in `ai_use.yml`.
3. **The cluster.** `scripts/up.sh`, then `scripts/status.sh`, then open the two client UIs at `http://localhost:8100` and `http://localhost:8101`.
4. **The scenarios.** `scripts/scenario.sh --list`, then `scripts/scenario.sh two-nodes`. Watch the relay panel go red and back to green. Time the recovery.
5. **Break something on purpose.** Run `scripts/kill-relay-process.sh linkchat-relay-0` and predict, before you run it, how long recovery takes (about 1.3 s) and why a process restart is faster than a container restart (about 31 s; the reason is in `ray-architecture.md` §2.1).

**Checkpoint, the defence question:** "Predict what happens if the head is killed." (Relays cannot be looked up or restarted. Messages already flowing between a client and a relay keep working, because calls go directly to the relay once its address is known. Phase 1 names the head as its single point of failure, and the examiners exempted it.)

---

## Stage 10: Reconcile the documents with the code (about 2 hours)

Documents are graded alongside the code. Check that you can find, in the code, every claim in:

- [`fault-tolerance.md`](../design/fault-tolerance.md): the failure model and the eighteen edge cases.
- [`middleware-dependency-map.md`](../design/middleware-dependency-map.md): 13 requirements Ray provides, 14 that are ours.
- [`Report2-Architecture-and-Design.md`](../reports/Report2-Architecture-and-Design.md): the argument that ties everything together.

Known limits to state before anyone asks (from the 2026-11-28 audit): **no authentication between cluster nodes** in phase 1 (Ray token auth is not enabled); the head is a single point of failure; `sent` means three copies **in memory**; and `not_delivered` means "never confirmed", not "expired uncollected".

---

## How to know you are ready

You are ready for the defence when you can do all of the following without notes:

1. Trace one message from `POST /api/conversations/{peer}/messages` to the recipient's history, naming each file it passes through.
2. Say which two failures the design survives, and give one pair that it survives only because of repair.
3. Predict the state a message is in after any given kill, before running it.
4. Explain why `not_delivered` does not mean what a user might expect.
5. Say what phase 2 replaces, and what it keeps.
6. Name at least three things the system does not guarantee, and why each was cut.

## Reading order at a glance

`Orientacion.pdf` → `behavioral-contract` → `phase-plan` → `0013` → `types`, `constants`, `envelope`, `payload` → `ports` → `ring`, `mailbox`, `replication`, `repair` → `ray_runtime/*` → client `history`, `outbox`, `receiver`, `ordering`, `client` → `crypto/*`, `0015`, `0018` → `client_app/api.py` and the React UI → run the cluster and the scenarios → the reports.

Keep a notebook of every prediction you get wrong. That list is the most useful revision material you will have.
