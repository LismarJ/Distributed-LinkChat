# Phase 2 blueprint: how the native LinkChat was built

**Delivers:** the architecture report on **2027-01-01**, and the running system at the first oral defence on **2027-02-01**
**For:** the two developers of the team
**Executes:** [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), the [interface freeze](../design/phase-2-interface-freeze.md) and [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) to [ADR-0035](../decisions/0035-relays-name-a-copy-by-its-expiry-too.md)

Each step below is one pull request, with its own context, tasks, verification commands and exit
criteria. Read sections 1 to 5 once. After that, each step stands alone.

---

Three decisions changed the steps after they were written, and the steps below include them:

- [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) froze the interfaces, and moved
  some tasks between steps.
- [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md) removed the drop rule, tombstones, parked
  `wait` calls and the separate limits per kind of call.
- [ADR-0034](../decisions/0034-one-home-for-each-rule.md) gave each rule of the relay and the client one
  module, in a pull request of its own ([tickets](../../.scratch/deep-modules/spec.md)).

References to the SDD (Report 3) are background only. Where it disagrees with Report 4 or the
freeze, it is wrong.

## 1. What the plan rests on

| Subject | Answer |
|---|---|
| Team | Two developers: Dev A (Jocdan), relay track, and Dev B (Lianet), client and infrastructure track |
| Language of the report | English is accepted |
| Headings of the report | The five sections of the [methodology's template](methodology-phase-2-report-template.md) |
| Submission of phase 1 | Commit `3887ae9`, tagged `phase-1-submission` |
| Does a client keep its published port after a network move? | Yes on Linux. Not tried on Docker Desktop |
| Memory without Ray | 28 MiB per relay with a few messages, and 42 MiB per client |

## 2. Rules that hold for every step

**Invariants, checked at the end of every step:**

1. `scripts/check.sh` is green (ruff, ruff format, `mypy --strict`, pytest).
2. Nothing under `linkchat.core` imports Ray or opens a socket.
   `tests/test_core_is_ray_free.py` is extended to `socket` and `asyncio.open_connection`.
3. Nothing under `linkchat.native` imports Ray. Only `linkchat/native/transport.py` opens connections.
4. The client API tests (`tests/test_client_api.py`) pass. They are the
   behavioural contract in executable form. **The only change allowed in them
   is replacing `RELAY_COUNT` / `RELAY_NAMES` with the default roster**, in
   S1.

**Branches and pull requests.** One branch per step, named
`feat/p2-<step>-<slug>` (for example `feat/p2-s1-roster-placement`).
Conventional commits. The developer who
did *not* write a step reviews it, which is also how each author learns the
other's mechanisms for the individual phase 3 defence.

**Each of us can defend every mechanism.** `target_set`, the anti-entropy plan and the
read path are graded, and any of the two can be asked about any of them. The shortest way
into the anti-entropy plan is its tests, one decision each (`tests/test_repair_plan.py`).

## 3. The split, and the dependency graph

| | Dev A (Jocdan), relay track | Dev B (Lianet), client and infrastructure track |
|---|---|---|
| Owns | Core placement and repair, the relay node, reachability, anti-entropy | The transport, the client directory, image and scripts, the fake transport's partitions, fault injection, the workload and measurements, TLS |
| Steps | S1, S3, S5 | S2a, S4, S2b, S5f, S6, S9 |
| Defends at phase 3 | Why two failures plus a partition lose nothing (C1, C2, C4, C6; Report 4 §5.3) | What is on the wire, who may call what, how faults were injected and measured |
| Shared | S0, S7, S8, and reviewing each other's steps |

```mermaid
flowchart TB
    S0["<b>S0</b> decide, freeze, tag 3887ae9<br/>both"]
    S1["<b>S1</b> roster, read-all, Ray removed<br/>Dev A"]
    S2a["<b>S2a</b> wire, transport, server, fault table<br/>Dev B"]
    S3["<b>S3</b> relay node: probes, epochs, startup pull<br/>Dev A"]
    S4["<b>S4</b> client directory, image, scripts<br/>Dev B"]
    S4e["<b>S4</b> end to end with S3<br/>Dev B"]
    S2b["<b>S2b</b> TLS<br/>Dev B"]
    S5f["<b>S5f</b> fake link matrix<br/>Dev B"]
    S5["<b>S5</b> anti-entropy and partition fuzz<br/>Dev A"]
    S6["<b>S6</b> partitions, scripts, scenarios, workload<br/>Dev B"]
    S8["<b>S8</b> contract, docs, report, submit<br/>both"]
    S7["<b>S7</b> tune and measure<br/>both · phase 3"]
    S9["<b>S9</b> Ray baseline from the tag<br/>Dev B · phase 3"]

    S0 ==> S1 & S2a
    S1 ==> S3
    S2a ==> S3
    S2a --> S4
    S1 --> S5f
    S4 --> S2b
    S4 --> S4e
    S3 --> S4e
    S3 ==> S5
    S5f -->|for the fuzz| S5
    S4e --> S6
    S5 -.->|for the partition<br/>scenarios to pass| S6
    S5 ==> S8
    S6 --> S8
    S8 --> S7
    S8 --> S9

    classDef devA fill:#dbeafe,stroke:#1d4ed8,color:#111
    classDef devB fill:#dcfce7,stroke:#15803d,color:#111
    classDef both fill:#f3f4f6,stroke:#4b5563,color:#111
    class S1,S3,S5 devA
    class S2a,S4,S4e,S2b,S5f,S6,S9 devB
    class S0,S7,S8 both
```

Blue is Dev A, green is Dev B, grey is both. An arrow means "depends on what comes
before it". Thick arrows are the critical path.

**Critical path:** S0 → S2a and S1 → S3 → S5 → S8. S2a is on it,
because the relay node is built on the transport. **Parallel pairs:** S1 ‖ S2a,
S3 ‖ S4 (S4's end-to-end part waits for S3), S5 ‖ S5f and S6.

## 4. The steps and the deliveries

| Step | Owner | Result |
|---|---|---|
| S0 | Both | The decisions, the freeze and the tag |
| S1 | A | Merged in pull request 24 |
| S2a | B | Merged in pull request 22 |
| S3 | A | Merged in pull request 25. `inspect` came with S4 |
| S4 | B | Merged in pull request 26, and its corrections in 30 |
| S5f, and the refactor of [ADR-0034](../decisions/0034-one-home-for-each-rule.md) | B, A | Merged in pull request 28 |
| S5 | A | Merged in pull requests 29 and 31 |
| S6 | B | Merged in pull request 31. The scenario `unauthorized` came with S2b |
| S2b (TLS) | B | Merged in pull request 32 |
| S8 | Both | The documents and the report |
| S7 and S9 | Both, B | Measurements and the comparison with Ray, in phase 3 |

| Delivery | What it includes |
|---|---|
| **2027-01-01** | Report 4, with the system of steps S0 to S6 and S2b |
| **2027-02-01**, first oral defence | The running system, the fault campaign, the measurements (S7) and the comparison with Ray (S9). Each of us defends the whole system alone, including the other's part |

## 5. What was left out

No step was cut. Two additions were designed and not built, and each one is a stated limit:

| # | Addition | What it would close | Why it is not built |
|---|---|---|---|
| **X1** | **Two-roster transition**: change the list of relays in two passes, while mail is in flight (SDD §7.2) | Churn with *new* relay identities (F18) | The campaign uses only scenarios that we disclose, and projects must "not invent architectural elements merely to satisfy a predefined scenario". Our roster is static by design, and `churn-same-names` covers F18 |
| **X3** | **The recipient deletes junk**: the client acknowledges envelopes that have failed authentication against every session for a long time (SDD §7.12) | An outsider who fills a mailbox to block delivery, and only partly: the attacker can refill | It deletes mail that the client could not read, so a mistake in it would lose real messages |

---

## 6. The steps

### S0 — Decide, freeze, tag

**Owner:** both · **Depends on:** nothing

**Context.** Nothing should be built on a decision that the team has not accepted, and
phase 2 starts with twelve (ADRs 0020 to 0031). Phase 1 froze `core/ports.py` at a
shared gate (G0) so that two tracks could work in parallel without talking;
phase 2 needs the same for the port changes, the wire protocol and the
in-process test addressing. The Ray system must be tagged before S1 deletes it
([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)).

**Tasks.**
1. Read SDD §5.1, §6, §7.8 and §10.1 together (about 40 minutes). Accept,
   amend or reject each of ADR-0020 to ADR-0031.
2. Decide who is Dev A and who is Dev B.
3. Tag the phase 1 submission:
   `git tag -a phase-1-submission 3887ae9 -m "Phase 1 as submitted, 2026-12-01"`,
   then push the tag.
4. Freeze ([ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md)):
   - the port changes (SDD §8.1);
   - the wire protocol (SDD §8.2);
   - the roster entry format `name` or `name=host:port`, with the transport
     taking an injected resolver (SDD §7.2), so that the in-process tests
     run seven relays on localhost.
5. Apply ADR-0030's six changes to
   [`../design/behavioral-contract.md`](../design/behavioral-contract.md), with an
   entry in its §7.
6. State as a limit each addition that is not built (§5).
7. Make ADR-0005, ADR-0013 and ADR-0014 point to their successors.

**Exit criteria.**
- Every ADR from 0020 to 0031 is accepted or rejected, and owners are named.
- The tag exists.
- The port, wire and addressing decisions are frozen.
- The contract is amended, or explicitly not.

**Rollback.** Not applicable (decisions only).

---

### S1 — Core: placement over a roster, read every relay, Ray removed

**Owner:** Dev A · **Depends on:** S0 (tag, frozen ports)
**Parallel with:** S2a
**Explained in** the [guide](../guides/2026-12-25-relay-without-ray-guide.md). What differs from the tasks below:
- `mailboxes_not_ours` is deleted and `placement_fingerprint` moved into `tests/test_ring.py`: only tests used them;
- `ring.py` and `MailboxStore` take the relay **names**, not a `Roster`;
- `MailboxStore` also has `ids`, `mailboxes` and an `absorb` that returns outcomes, which S5 needs.

**Context.** The core of phase 1 assumed five fixed relay names
(`constants.RELAY_NAMES`), and so did several modules:
- `ring.py`;
- `mailbox.py`, which rejected any other name (line 150);
- `receiver.py`, whose assertion at line 30 was false at seven relays;
- `overlay.py`;
- six test files and `scripts/dev_ui.py`.

Phase 2 places over a configured roster of seven
([ADR-0021](../decisions/0021-static-relay-roster.md), [ADR-0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)). The **target set**, the first three *reachable* relays of the preference list, is the central concept (SDD §7.4). The reader asks every relay (SDD §7.6). S1 also changes the APIs `ray_runtime` uses, so Ray is deleted here, after S0's tag. The client's entry point imports Ray, so it is stubbed until S4.

**Tasks.**
1. `core/roster.py`: `Roster` (names, optional `name=host:port` entries,
   `fingerprint()` over the **sorted** names, `from_env("LINKCHAT_RELAYS")`),
   and a default roster of seven names.
2. `core/ring.py`: `preference_list`, `primaries`, `stand_ins`, `is_primary`
   and `placement_fingerprint` take a roster. Add
   `target_set(mailbox, roster, reachable) -> tuple[RelayName, ...]`. Keep
   rendezvous hashing exactly as it is.
3. `core/mailbox.py`: `MailboxStore(relay, roster, clock)`; remove the
   `RELAY_NAMES` check; `share_for` and `mailboxes_not_ours` use the roster;
   refuse `store` when `expires_at` is beyond now + TTL + grace;
   `store` refuses at 1 000 records per mailbox and `absorb` does not, up to
   `MAX_LISTED_IDS`; `fetch(mailbox_id, skip)` as in the freeze §7.
4. `core/replication.py`: take the roster from the directory; stop setting `hint`.
5. `core/client/receiver.py`, the new loop (freeze §4, rules 4, 5, 7 and 8):
   - delete the assertion; read every roster relay at once; acknowledge to
     every relay that answered;
   - one round a second (`LINKCHAT_POLL_INTERVAL_S`), and at once after a full
     answer if the round read something new or added to the skip list;
   - an envelope that fails to open goes on the skip list. Empty the whole list
     when no relay sent a full answer, at most every 20 s;
   - delete `_park`, the splitting in `_ack`, and their tests: a round has at
     most 896 ids.
6. `core/client/client.py`: give `DEFAULT_TTL_S` its own constant (7 days)
   instead of `DEFAULT_TOMBSTONE_TTL_S`.
7. `core/client/overlay.py`; `core/crypto/bundle.py` (`publish_bundle` takes
   one snapshot of the names).
8. `core/ports.py`: the changes frozen at S0 (SDD §8.1).
9. `core/constants.py`: `MAX_FAILURES = 2`; the default roster replaces
   `RELAY_COUNT` and `RELAY_NAMES`.
10. Move the relay-count constants to the default roster in
    `tests/test_client_api.py`, `test_client.py`, `test_bundle.py`,
    `test_overlay.py`, `test_ring.py`, `test_fuzz_two_failures.py`,
    `tests/fakes/transport.py` and `scripts/dev_ui.py`.
11. **Remove Ray** (its own commit):
    - delete `src/linkchat/ray_runtime/`, `tests/test_ray_runtime.py` and the
      Ray scripts;
    - remove `ray`, and the unused PyNaCl and aiosqlite, from
      `pyproject.toml`; update `uv.lock`;
    - drop the `ray.*` and `linkchat.ray_runtime.*` mypy overrides and the
      `test_ray_runtime.py` ruff exception;
    - update the Ray comments in `.github/workflows/ci.yml`;
    - replace `client_app/__main__.py`'s Ray wiring with a stub that exits
      with "no runtime wired yet (blueprint S4)".
12. Move the loop-supervision wrapper from `ray_runtime/relay_actor.py` into a
    new Ray-free `core/loops.py` **before** deleting the file, with its tests.
13. **Remove tombstones and `wait_for_mail`** (its own commit, after Ray is gone,
    because Ray's code calls them). The list is in the freeze §3, "Phase 1
    leftovers". Phase 1's fuzz must still pass: a message that comes back after
    its `ack` is now recognised by the client and acknowledged again.
    The count also leaves `GET /api/relays`, the browser panel (rebuild the UI)
    and the behavioural contract, with an entry in its §7. Delete
    `History.trim_seen` too.

**Tests to add (first, and failing before the change).**
- `target_set` with 0 to 4 relays unreachable: always the first three
  reachable relays in preference order.
- Rendezvous balance at seven relays: each relay's first-primary share within
  **1.5 percentage points** of 14.3% over 20 000 mailboxes.
- Read-all: with two relays killed and the record on one survivor, the
  receiver delivers it; with a record only on a stand-in, it delivers it.
- The acknowledgement reaches every answering relay. One that missed it offers
  the message again, and the user sees it once.
- 50 good envelopes behind 2 600 unreadable ones all arrive, also when every
  round takes 2 s. One that cannot be opened at first, and can be later, arrives.
- A full mailbox refuses a `store` and still takes copies through `absorb`.
- `store` with an over-long `expires_at` is refused.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_ring.py tests/test_receiver.py tests/test_mailbox.py tests/test_fuzz_two_failures.py tests/test_client_api.py
```

**Exit criteria.**
- Every invariant in §2 holds.
- The phase 1 fuzz still passes with seven relays.
- Nothing imports Ray.

**Rollback.** Revert the pull request. The Ray removal is its own commit, and
the tag keeps the Ray system.

---

### S2a — Wire protocol, transport, server, fault table

**Owner:** Dev B · **Depends on:** S0
**On the critical path:** S3 builds on it. **Parallel with:** S1

**Context.** Ray carried every call. Phase 2 uses asyncio TCP, a 4-byte
length prefix, msgpack bodies, one request per connection
([ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md)). The transport is
the single chokepoint for sockets and fault injection
([ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md)).
It takes an `ssl` parameter from the start so that TLS (S2b) can be added
without touching callers. The protocol is in
[section 5 of the freeze document](../design/phase-2-interface-freeze.md).

**Tasks.**
1. `linkchat/native/wire.py`: encode and decode frames (≤ 1 MiB,
   `readexactly`); request and response schemas; validation into the core's
   frozen dataclasses; the error-code table to and from the core's
   exceptions.
2. `linkchat/native/transport.py`:
   `async def call(name, op, body, *, timeout, resolver, ssl=None) -> Any`.
   - It gets the relay's fixed address from its roster entry
     (`name=host:port`) through the injected resolver, connects, sends one
     frame, reads one frame and closes. Docker's DNS is not used
     (ADR-0021).
   - A timeout or a refused connection becomes `RelayUnreachable`.
   - It consults the fault table before connecting.
3. `linkchat/native/faults.py`: per (caller, callee): drop, delay, lose some,
   duplicate. `LINKCHAT_FAULTS` is the path of a file, read again when it
   changes; off when unset. No administrative operation. A file with a mistake
   keeps the last good rules and logs an error.
4. `linkchat/native/server.py`:
   - `start_server`, and dispatch by `op` to handlers;
   - at most 256 calls at once, and `busy` for the next; `probe` is exempt;
   - at most 512 connections; one that has not sent its request, or not taken
     its answer, in 5 s is closed;
   - the responder's epoch added to every response;
   - a hook for the peer-certificate check, active once S2b lands.
5. `fetch`, `fetch_ids`, `pull` and `push` carry at most 128 records. Only `pull` has a
   cursor. **Test:** while 256 calls are held open, the next gets `busy` at once
   and a `probe` still gets its answer.
6. A roster entry may list two addresses (ADR-0021): connect to both at once
   and keep the first that succeeds.
7. `linkchat/native/peers.py`: `RelayPeers` over the transport. Its `pull_page` is paged.

**Tests to add.**
- Codec:
  - round trips;
  - a truncated frame → error;
  - an oversize frame → error;
  - wrong field types → `bad_request`;
  - an unknown `v` or `op` → `bad_request`.
- Localhost: a client calls every operation's frame against a stub handler,
  through the resolver, with roster entries `name=127.0.0.1:port`.
- Faults:
  - a drop → `RelayUnreachable` within the timeout;
  - a delay longer than the timeout → `RelayUnreachable`;
  - a duplicate reaches the handler twice.
- Guards: only `transport.py` opens connections; `linkchat.native` never
  imports Ray.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_native_wire.py tests/test_native_transport.py
```

**Exit criteria.** A test client and server on localhost exchange every
operation's frame; fault injection works.

**Rollback.** The package is new and nothing depends on it until S3 and S4;
revert freely.

---

### S3 — The relay node: lifecycle, probing, epochs, startup pull

**Owner:** Dev A · **Depends on:** S1, S2a
**Explained in** the [guide](../guides/2026-12-25-relay-without-ray-guide.md)

**Context.** A relay is now a plain process: one event loop, a `MailboxStore`,
background loops under supervision, `SYNCING` then `READY` (SDD §7.1). While
`SYNCING` it accepts `store` and refuses `fetch`. It probes every
other relay every second, with hysteresis
([ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)). It carries a
random boot epoch in every reply ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)).
At start it pulls its share from **every roster peer**, bounded to 5 s and
never fatal (SDD §7.8.1). An unreachable peer is never a loop failure.

**Tasks.**
1. **Start with the pure parts:** the reachability state machine
   (3 misses, 2 hits, last epoch per peer, `on_change` callback) as a pure
   class tested with the fake clock.
2. `linkchat/native/reachability.py`: the probe loop around it (1 s, 0.5 s
   timeout), with roster fingerprint checking.
3. Delete the old `RelayPeers.pull`, in the port, the fake and `native/peers.py`: the startup
   pull is its last user.
4. `linkchat/native/relay.py`: `RelayNode` with:
   - the client operations over `MailboxStore`, and `status` with the new
     fields;
   - the lifecycle;
   - the startup pull (`core.repair.resync` over every roster peer, bounded
     by `SYNC_DEADLINE_S`, never exiting);
   - the TTL sweep loop under `core/loops.py`.
5. A JSON-lines log formatter ([ADR-0028](../decisions/0028-structured-logs-and-inspection.md)) and the event names.
6. `python -m linkchat.native relay`. `inspect` comes with S4, because it needs the client's directory.

**Tests to add.**
- In process: seven `RelayNode`s on localhost ports (`name=host:port`
  roster), with short test parameters.
  - Stop one; the other six mark it unreachable within 3 s.
  - Restart it with a new epoch; the others report `epoch_changed`.
- The startup pull:
  - a restarted relay receives every record of mailboxes it is a primary of,
    from any one surviving holder, and becomes `READY`;
  - a relay started alone becomes `READY` after the deadline and does not
    exit.
- An unreachable peer does not count towards `MAX_LOOP_FAILURES`.
- A relay with a different roster is refused (`roster_mismatch`) for every
  peer operation.
- Logs never contain a 64-hex mailbox id.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_native_relay.py tests/test_native_reachability.py
```

**Exit criteria.** Seven in-process relays probe each other, detect a stop
and a restart, and refill a restarted relay.

**Rollback.** Revert; S4's end-to-end waits.

---

### S4 — Client directory, image, scripts, first end-to-end

**Owner:** Dev B · **Depends on:** S2a (directory); S3 (end to end)

**Context.** The client reaches relays through `RelayDirectory`. Phase 2
implements it over the transport with the static roster (SDD §5.4). S1 left
the client's entry point stubbed; this step wires it. The image must carry no
Ray. Containers start one by one, in any order, without Compose, under
`--init` (SDD §5.3).

**Tasks.**
1. `linkchat/native/directory.py`: `RelayDirectory` and `RelayGateway` over
   the transport, with a 3 s quarantine of failing relays, and a warning in the log when a relay's
   roster fingerprint differs.
2. `client_app/__main__.py`: build the `ChatClient` with the native directory
   and the roster from `LINKCHAT_RELAYS`, replacing S1's stub.
3. `Dockerfile` and `docker/entrypoint.sh`: no Ray; roles `relay` and
   `client`.
4. `scripts/native/`:
   - `env.sh`, `net-up.sh`;
   - `up-relay.sh <i>`, with `--init` and a fixed `--ip` (ADR-0021), and
     without `--restart` (ADR-0026);
   - `up-client.sh <i>`, `up.sh`, `down.sh`, `status.sh`;
   - `kill-nodes.sh`, `kill-process.sh`.
5. Measure memory per relay (`docker stats`).
6. **Required hardening (SDD §7.14, items 1 and 2; latent in phase 1).** In
   `core`, so that both runtimes' code paths get it:
   - `MailboxStore.store` and `absorb` refuse a record that is not exactly
     4 090 bytes or whose id is not `BLAKE2b(envelope)`, so every relay write path (`store`, `push`, `pull`
     results, `fetch_ids` results) is verified;
   - the receiver drops invalid copies before merging;
   - `decode_bundle` verifies the prekey signature, on relays and clients, and
     `fetch_bundle` skips a bundle that fails; at most 10 000 bundles per
     relay (SDD §7.14, items 7 and 8);

   Tests:
   - junk stored under a real id is refused, and the real copy is then
     accepted;
   - a reader given one junk and one real copy delivers the real one;
   - 10 000 self-signed acks for made-up ids leave nothing behind;
   - a bundle with the right identity key and a forged prekey is refused.

**Verification.**
```bash
scripts/native/up.sh            # 7 relays + 2 clients, in a shuffled order
scripts/native/status.sh        # every relay READY, every peer reachable
scripts/native/kill-nodes.sh 1 3  # two relays; sending continues; nothing lost
```

**Exit criteria.** Two users exchange messages through the browser over seven
native relays. `baseline`, `send-while-down`, `recipient-offline`,
`two-nodes` and `two-processes` pass. Redundancy is restored only
after S5, but nothing confirmed is lost: read-all finds the surviving copy.

**Result.** All met, on Linux with Docker. Two users exchanged messages through the
browser. The five scenarios pass with `scripts/native/scenario.sh` of S6, which
checks each message: none lost, none twice, all in order.

**Rollback.** Revert; the client falls back to S1's stub.

---

### S5f — The fake transport's link matrix

**Owner:** Dev B · **Depends on:** S1 · **Feeds:** S5's fuzz
**The exact calls** are in the [freeze](../design/phase-2-interface-freeze.md) §8. The relays behind the
fake network are the real ones ([ADR-0034](../decisions/0034-one-home-for-each-rule.md)).

**Context.** In phase 1, `tests/fakes/transport.py` injected faults per relay. A
partition is a property of *links*, so that fake could not express one.
Building it is test infrastructure, split from S5 so that Dev A can write the
pure repair functions at the same time.

**Tasks.**
1. A per-link reachability matrix, with:
   - `partition(groups)`;
   - `isolate(name)`;
   - `bridge(name, a, b)`;
   - `ring_of_majorities()` (Jepsen's four shapes);
   - `asymmetric(a, b)`;
   - `heal()`.
2. Caller-aware directories and peers, so that a client or relay sees only
   what it can reach.
3. Epochs: `restart(name)` gives a new epoch and an empty store.
4. The new peer operations (`digest`, `push`, `fetch_ids`) on the fake.

**Verification.** `pytest -q tests/test_fake_transport.py`, with new tests
for each shape.

**Exit criteria.** Every shape is tested; S5 can write its fuzz against it.

**Rollback.** Revert; S5's fuzz waits.

---

### S5 — Anti-entropy and the partition fuzz

**Owner:** Dev A · **Depends on:** S3; S5f for the fuzz

**What differs from the tasks below:**
- the pure functions are in `core/repair_plan.py`. `core/repair.py` makes the calls and hides rules
  9 to 13 of the freeze ([ADR-0034](../decisions/0034-one-home-for-each-rule.md));
- whom to visit next is a module of its own, `native/visits.py`;
- `test_fuzz_two_failures.py` changed, because it called `handoff_round`;
- the fuzz strikes twice as soon as repair reports that it has finished, at two holders of the
  scarcest message. With random victims, repair that stopped at two copies lost nothing in 48 seeds;
- a seed repeats its run, because it gives the keys too. In phase 1 the keys were random, so the
  relays that held a message changed every time;
- **planted bugs:** with repair that stops at two copies, 37 of 48 seeds fail (first: 0, 2, 3).
  If the test may not count copies, 9 fail by a message that is gone (first: 2, 6, 17). With
  the sender's limit applied to repair, 47 of 48 fail (first: 0, 1, 2).

**Context.** This step is the durability guarantee
([ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md), Report 4
§3.14 and §5.3).
- Every holder copies a record to its target set, using per-mailbox digests.
- Nobody ever deletes a copy because another relay has one.
- Any change in reachability triggers an immediate sweep.
- Prekey bundles travel the same way.

**Tasks.**
1. As pure functions: the sweep plan, the diff, and the confirmation book keyed by
   (peer, epoch), which only feeds `under_replicated`. Retire `handoff_round`.
2. `linkchat/native/relay.py`:
   - the anti-entropy loop (2 s per peer, round robin, and an immediate
     sweep on any reachability change);
   - the `digest`, `push` and `fetch_ids` handlers;
   - bundles exchanged with every peer;
   - the `under_replicated` count.
3. A new `tests/test_fuzz_partitions.py`, next to the phase 1 fuzz.
   Seeded rounds of random sends interleaved with random pairs of failures,
   random partitions in the four shapes, and heals. **Invariants checked
   after the final heal:**
   - every `sent` message is shown exactly once to its recipient;
   - after enough rounds, every unexpired, unacknowledged record has at least
     three holders;
   - once every recipient has been online for one full sweep, no relay holds
     an acknowledged record.

   One of the shapes fills a mailbox to the sender's limit with different mail
   on each side.

**The planted-bug check (mandatory).** Temporarily make repair stop at two
copies instead of three. The fuzz must fail, because it kills two more relays
after each repair. Do the same with the sender's limit applied to repair.
Record the failing seeds, then remove the plants. Phase 1's fuzz caught a planted bug
the same way, at seed 21.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_repair.py tests/test_fuzz_partitions.py
```

**Exit criteria.**
- The fuzz passes over at least 40 seeds, and the planted bug is caught.
- The in-process seven-relay test shows a killed relay's share re-created on
  the next relays: `under_replicated` back to 0.

**Rollback.** Revert. The system keeps S4's guarantees (no loss under two
failures), but without restored redundancy or partition merging, so S6's
partition scenarios would fail.

---

### S6 — Partitions, fault scripts, scenarios and the workload

**Owner:** Dev B · **Depends on:** S4 (S5 for the partition scenarios to pass)
**Every scenario waits for "converged"** ([freeze](../design/phase-2-interface-freeze.md) §6.3), because
`under_replicated` is still 0 just after a kill.

**Context.** One partition, `symmetric-partition` (3–4), is a real Docker network move.
Every other partition, and all delay, loss and duplication, come from one fault file
that every process reads again when it changes
([ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md),
[ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)).
The scenario list, with the methodology's F-ids, is SDD §12.2.

**Tasks.**
1. Check two things before writing any scenario: that a running container sees a changed fault
   file (its folder is mounted, read-only), and that a client keeps its published port after it
   changes networks (§1).
2. `scripts/native/partition.sh <group…>` writes the fault file for a split, and
   `heal.sh` writes `[]` in it. With `--network` it moves the containers instead:
   - create `linkchat-side-b` if needed;
   - connect each named container to it and disconnect it from
     `linkchat-net`;
   - refuse to finish if any container is attached to both.
3. Fault rules for `slow-and-lossy` and `duplicate-and-replay` in the same file.
   Every scenario records **which pairs could talk**, from `reachable` in each
   relay's status, and whether the split was real or came from the file.
4. `scripts/native/scenario.sh <name|all>`: every scenario in SDD §12.2.
   - It starts a system of its own (`LINKCHAT_PREFIX`), so that it never touches
     anyone's conversations. The scenarios are in `scenarios.py`; the system they
     use and the checks are in `testbed.py`.
   - The relays it kills are the ones that keep the messages under test.
   - Include `restart-fast`, `two-down-then-split`, and `unauthorized` (with S2b).
   - Include **`churn-same-names` (F18)**: while one client sends
     continuously, kill and replace a relay with a fresh container under the
     same name. **Before each kill, wait for `under_replicated` to reach 0 on
     every relay**, since repair can take up to 30 s. Run for several minutes,
     never with more than two down at once.
   - Include `relay-and-client`, `task-failure` and `long-backlog` (1 000
     messages to an offline user), which Report 4 §5.6 lists.
   - Include **`mailbox-spam`**: an unauthenticated container fills one
     mailbox to its quota on every relay. It checks that nothing is lost.
   - Include **`two-and-then-two`**, the promise of S5: two relays die, the others
     repair, two more die, and nothing is lost.
   - Each scenario compares both clients' histories message by message (no
     duplicates, same order) and checks the relay counters.
5. `scripts/workload.py`: drives N clients' HTTP APIs concurrently.
   - It records, per message, the time from the request to `state == "sent"`.
   - It prints p50, p95, p99 and the error counts.
   - It takes the client URLs as arguments, so that it is reused for the Ray
     system in phase 3.
6. Every run writes its log to `docs/experiments/runs/`.

**Verification.**
```bash
scripts/native/scenario.sh baseline
scripts/native/scenario.sh minority-partition
scripts/native/scenario.sh all
```

**Exit criteria.** Every scenario exists and runs; the non-partition ones pass
(the partition ones pass once S5 is merged).

**Rollback.** Scripts only; revert freely.

---

### S7 — Tune and measure

**Owner:** both · **Phase 3** · **Depends on:** S5, S6

**Context.** `scenario.sh all` passes three times in a row on Linux
([logs](../experiments/runs/)). What is left is to put numbers on it, for the fault campaign.

**Tasks.**
- **Dev A:**
  - Tune the probe and anti-entropy parameters if false suspicion appears.
  - Measure detection time, repair time (`under_replicated` back to 0) and
    convergence after a heal.
  - Measure how many extra copies remain after a heal, and the processor time
    that asking once a second takes with TLS and without.
- **Dev B:**
  - Run the workload for p50, p95 and p99.
  - Measure startup to all `READY`, memory per relay and lines per
    mechanism.
  - Write the experiment record in `docs/experiments/`, in the methodology's format.

**Exit criteria.** The experiment record is written.

---

### S8 — Contract, documents, report, submission

**Owner:** both · **Depends on:** S5, S6

**Tasks, in priority order** (the first three are the submission itself):
1. The root README: one command to run the native system, the configuration
   table, and the scenarios.
2. Update `docs/README.md` and `ai_use.yml`.
3. Tag `phase-2-submission`, and submit.
4. Bring [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), the
   phase 2 submission in the methodology's five sections, to *as built*. It describes the
   system, and the result of each step is in section 4 of this plan.
5. Add a native column to `docs/design/middleware-dependency-map.md`, mapping
   each of the 13 Ray rows to the code that now does it.
6. Check phase 2 against the methodology, as `docs/planning/methodology-compliance.md`
   does for phase 1.
7. **Cross-explanation rehearsal**, where phase 3's individual defence
   starts:
   - Dev B explains why a `sent` message survives (Report 4 §5.3), the read path
     with its skip list, and epochs.
   - Dev A explains the wire protocol, fault injection and the partition
     scripts.
   - Anything that cannot be explained is explained or removed.

**Exit criteria.**
- `scripts/check.sh` is green.
- `scenario.sh all` is green on a fresh build from the tag.
- The documents agree with the code, and the submission is made.

---

### S9 — The Ray baseline, from the tag

**Owner:** Dev B · **Phase 3** · **Depends on:** S0 (tag), S6 (workload script)

**Context.** Phase 3's Ray/native comparison needs the Ray system's latency
percentiles and mechanism counts, which phase 1 did not measure
([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)). `main` no longer
has Ray after S1, so the measurement runs from the `phase-1-submission` tag.

**Tasks.**
1. `git worktree add ../linkchat-phase1 phase-1-submission`, then build and
   start the Ray cluster there with its own `scripts/up.sh`.
2. From `main`, run `scripts/workload.py` against the Ray clients' URLs, with
   the same parameters S7 used for the native system.
3. Record startup time, p50, p95 and p99, and lines per mechanism, side by
   side with S7's native numbers, in the experiment record.

**Exit criteria.** The comparison table exists. If the tagged system no longer
builds, record why, and keep the numbers of phase 1.

---

### S2b — TLS

**Owner:** Dev B · **Depends on:** S2a, S4

**Context.** [ADR-0027](../decisions/0027-mutual-tls-between-relays.md):
- mutual TLS between relays, server-auth TLS from clients;
- certificates from a cluster CA, CN = relay name;
- the CA key never enters a container.

The transport already takes an `ssl` parameter (S2a).

**Tasks.**
1. `scripts/native/certs.py`, wrapped by `certs.sh`: a CA, plus one key and
   certificate per roster name, in `certs/<name>/`. Add `certs/` to
   `.gitignore`.
2. `linkchat/native/tls.py`: a server context, a peer client context and a
   client context.
3. Activate the server's peer-certificate check; mount the certificates in
   `up-relay.sh` and `up-client.sh`.
4. A pytest fixture that generates certificates for the seven test names.
5. The `unauthorized` container scenario.

**Exit criteria.**
- Peer operations without a roster certificate get `unauthenticated`.
- A client rejects a relay whose certificate name does not match.
- `scenario.sh all` is still green.

**Rollback.** Revert; plain TCP with the stated threat model.
