# Phase 2 interface freeze (gate S0)

**Status:** frozen 2026-12-22, accepted by both developers ([ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md)). Section 10 says how to change it
**For:** Dev A (relay track) and Dev B (client and infrastructure track)
**Closes:** the freeze in task 4 of step S0 ([blueprint](../planning/phase-2-blueprint.md))
**Replaces, where they differ:** [SDD](../reports/Report3-Native-Software-Design-Document.md) §8.1 and §8.2

From 22 December two people write code that has to fit together a few days later.
This document, and the code it points to, is everything they must agree on first.

**The test for what is in here:** both developers read it, or two processes must
agree on it. Everything else belongs to whoever writes it (section 9).

## 1. What is frozen, and where

| What | Where it is defined | What checks it |
|---|---|---|
| Ports, their types and errors | [`core/ports.py`](../../src/linkchat/core/ports.py), [`core/types.py`](../../src/linkchat/core/types.py) | `tests/test_interface_freeze.py` |
| Limits that two processes share | [`core/constants.py`](../../src/linkchat/core/constants.py), phase 2 block | `tests/test_interface_freeze.py`, which also checks that the largest message of each kind fits in a frame |
| The roster: format, default, fingerprint | [`core/roster.py`](../../src/linkchat/core/roster.py) | `tests/test_roster.py` |
| The two digests, byte for byte | [`core/digests.py`](../../src/linkchat/core/digests.py) | `tests/test_digests.py` |
| Operations, timeouts, limits, error codes, and the seam between A and B | [`native/contracts.py`](../../src/linkchat/native/contracts.py) | `tests/test_interface_freeze.py` |
| Message bodies | **Section 5** | S2a's codec tests |
| Environment, commands, status, logs | **Section 6** | S3 and S4's tests |
| Core functions both use, not written yet | **Section 7** | S1's tests |
| The fake's partitions | **Section 8** | S5f's tests |

For the first five rows the code is authoritative, and it is not repeated here. Read
`ports.py` and `contracts.py` from top to bottom before starting: the docstrings carry
rules that a signature cannot show.

The code contains definitions only. The graded mechanisms (`target_set`, the drop
rule, the anti-entropy plan, the read path) are still to be written by their owner.

## 2. Assumptions and open questions

Nothing below is guessed. Each row is an assumption that can fail, or a decision
that belongs to the team.

| # | Assumption or question | If it goes the other way | Owner | By |
|---|---|---|---|---|
| F1 | Which person is Dev A and which is Dev B? | Nothing in the interfaces | Team | 22 Dec |
| F2 | ~~Who writes `native/peers.py`?~~ **Answered 2026-12-22: Dev B**, in S2a. The blueprint had given it to Dev A in S3 | — | — | Closed |
| F3 | X2 (signed tombstones) and X3 (the recipient deletes junk) are not decided | Nothing now. X2 adds one optional field to `pull` and `push` (section 5.5). X3 changes no message | Team | 17 Jan |
| F4 | Docker's DNS is not approved yet, so scripts put fixed addresses in the roster (ADR-0021) | The default roster, names only, works unchanged | Examiners | Open |
| F5 | All relays share one host's clock (SDD A4) | `TOMBSTONE_GRACE_S` must grow | — | Assumed |
| F6 | A client that sees a relay with another roster fingerprint must warn its user (Report 4 §3.6). No step builds this | Give it to S4 (proposed), or remove the sentence from Report 4 | Team | S4 |
| F7 | `tests/test_fuzz_two_failures.py` "stays as it is" (blueprint S5), but it calls `handoff_round`, which S5 deletes | Not a decision: S5 has to port it to the new repair rounds | Dev A | S5 |

## 3. Who writes what

```
          Dev A: meaning                          Dev B: bytes
 ┌───────────────────────────────┐      ┌─────────────────────────────────┐
 │ RelayNode  (native/relay.py)  │◄─────│ start_server (native/server.py) │◄── network
 │   implements RelayService     │      │   StartServer                   │
 │                               │      │                                 │
 │ repair, reachability          │─────►│ connect_peers (native/peers.py) │──► network
 │   use the RelayPeers port     │      │   ConnectPeers                  │
 │                               │      │                                 │
 │ inspect                       │─────►│ connect_directory (directory.py)│──► network
 │   uses RelayDirectory         │      │   ConnectDirectory              │
 └───────────────────────────────┘      └─────────────────────────────────┘
```

Dev A never handles a socket, a frame or msgpack. Dev B never decides what a relay
holds, whether it is ready, or what it should repair.

**One owner per file at a time.** Where a file changes hands (→), merge the first
step before starting the next.

| File | Owner, in order |
|---|---|
| `core/ports.py`, `types.py`, `constants.py`, `roster.py`, `digests.py`, `native/contracts.py` | Frozen. Section 10 to change them |
| `core/ring.py`, `replication.py`, `repair.py`, `loops.py` | Dev A |
| `core/client/receiver.py`, `client.py`, `overlay.py` | Dev A |
| `core/mailbox.py` | S1 Dev A → **S4 Dev B** (hash, size, tombstone caps) → S5 Dev A |
| `core/crypto/bundle.py` | S1 Dev A → **S4 Dev B** (signature check) |
| `native/relay.py`, `reachability.py`, `logs.py` | Dev A |
| `native/__main__.py` | S3 Dev A → S2b Dev B (passes the TLS contexts) |
| `native/wire.py`, `transport.py`, `server.py`, `peers.py`, `directory.py`, `faults.py`, `tls.py` | Dev B |
| `client_app/__main__.py` | S1 Dev A (the stub) → S4 Dev B |
| `Dockerfile`, `docker/`, `scripts/native/` | Dev B |
| `tests/fakes/transport.py` | S1 and S3 Dev A (the relay names; `pull` goes) → **S5f Dev B** → S5 Dev A (`handoff` goes) |

**`pull` and `handoff` are leftovers.** They stay in `RelayPeers` only for phase 1
code and have no wire operation, so `peers.py` raises `NotImplementedError` for both.
Dev A deletes `pull` in S3 and `handoff` in S5 everywhere at once: the port, the
freeze test, the fake and `peers.py`. This is agreed here and needs no new agreement.

**Working before the other side exists.**
- Dev B tests the server in S2a against a stub `RelayService` that returns fixed
  values.
- Dev A tests `RelayNode` in S3 by calling its methods. Then seven of them run on
  localhost: call `start_server(..., port=0)`, read `.port`, and pass a `resolve`
  function that returns those ports.
- The fake already answers `probe` and `pull_page`, so S3 can test the startup pull.
  `digest`, `push` and `fetch_ids` arrive in S5f.

## 4. Rules a signature cannot show

These lose or duplicate messages if one side gets them wrong.

1. **Returning is not confirming.** `store` returns `EXPIRED` without raising. Count
   a relay only if `outcome.accepted`.
2. **A confirmation belongs to (peer, epoch, mailbox, envelope id).** Leave out any of
   the four and the drop rule can delete a last copy. The same envelope can be in two
   mailboxes, so the id alone does not say which copy was confirmed.
3. **A digest confirms the past.** `equal` covers what the caller held when it
   computed the digest. A record that arrived while it waited is not confirmed.
4. **Absent is not equal.** A mailbox in neither `equal` nor `differing` was not
   compared, because the answer was full. Ask again.
5. **`differing` confirms too.** The entries it lists are held by that peer. Without
   this, a mailbox with steady traffic would never match, so its extra copies would
   never be dropped and `under_replicated` would never reach 0.
6. **A copied tombstone keeps its expiry.** With a new one, no tombstone would ever
   expire (ADR-0032, correction 3).
7. **`push` outcomes are matched by position**, and the list is as long as
   `batch.records`. `peers.py` raises `RelayUnreachable` for any other length.
8. **A call that raised `RelayUnreachable` may still have run.** Retrying is safe,
   because every operation is idempotent.
9. **`fetch` returns everything or raises.** Pages are hidden inside the gateway.
10. **A `wait` is cancelled when the client hangs up**, so the relay must clean up in
    `finally`.
11. **Split an acknowledgement at `MAX_ACK_IDS` before signing it.** The signature covers
    the exact list, so nobody can split it later. Reading every relay can give more
    than 1 000 ids after a partition. Unsplit, every relay would refuse them all, every
    time, and the mailbox would stay full.
12. **Do not put one call's timeout around `fetch`.** The gateway limits each page. A
    full mailbox is eight pages. On a slow link, one limit for all of them would cut it
    off every round, and it would never be delivered.

## 5. Messages

### 5.1 Frame and envelope

```
frame     4-byte length, big endian | msgpack body, at most MAX_FRAME_BYTES

request   {"v": 1, "op": str, "id": u64, "from": str, "roster": str, "body": map}
response  {"v": 1, "id": u64, "epoch": u64, "ok": true,  "body": any}
          {"v": 1, "id": u64, "epoch": u64, "ok": false, "err": str, "msg": str}
```

| Field | Rule |
|---|---|
| `id` | Random. The response repeats it; the caller treats a different one as `RelayUnreachable` |
| `from` | The relay's roster name, or exactly `client`. Never a user id or a container name: that would tell a relay who is asking |
| `roster` | The caller's roster fingerprint. **Required on every relays-only operation**, not only `probe`. Clients leave it out |
| `epoch` | The relay's boot epoch, on every response, errors included |
| `err` | An `ErrorCode` value. A caller that does not know the code raises `RelayError` |
| `msg` | For a human reading a log. Never a mailbox id, never parsed |

One connection carries one request and one response. The caller keeps its sending side
open until it has the answer: the server reads an end of stream as "hung up" and
cancels the call.

### 5.2 Types

**A field on the wire has the name of the Python parameter or field it carries.**

| Type | On the wire | Refused with `bad_request` |
|---|---|---|
| Mailbox, envelope or user id | string | Not exactly 64 characters of `0-9a-f` |
| Time | float or integer | A boolean |
| Digest | binary | Not exactly 32 bytes |
| Bundle | binary | Empty, or over `MAX_BUNDLE_BYTES` |
| Cursor | string or nil | Over `MAX_CURSOR_CHARS` |
| `StoreOutcome`, `RelayState` | its value, a string | — (only in responses) |
| **record** | `{mailbox_id, envelope_id, envelope: bin, expires_at}` | A wrong type. `hint` is never sent |
| **tombstone** | `{mailbox_id, envelope_id, expires_at}` | A wrong type |
| **held** | `[envelope_id, nil]` for a record, `[envelope_id, expires_at]` for a tombstone | — (only in responses) |

- A list or map over its limit is `bad_request`.
- A missing field is `bad_request`. An unknown field is **ignored**, so an optional
  one can be added without a new `WIRE_VERSION`.
- The server checks types and sizes. The **relay** checks what a value means: that a
  record is 4 090 bytes and hashes to its id (S4), and that its expiry is finite (done).
  That way the fake transport gets the same check. Only `store` also refuses an expiry
  that is too far away (done). `push` and `pull` must not: relay clocks differ, and a
  record that is already `sent` would be refused.

### 5.3 Operations

Timeouts, classes and error codes are in `contracts.OPS`. "Syncing" is what a relay
that is still refilling does.

| Op | Request body | Response body | Syncing |
|---|---|---|---|
| `store` | a record | a `StoreOutcome` | Yes |
| `fetch` | `mailbox_id`, `cursor` | `{records, next_cursor}`: at most `CHUNK_RECORDS`, in id order | `syncing` |
| `ack` | `mailbox_id`, `credential`, `envelope_ids` (1 to `MAX_ACK_IDS`) | records removed, an integer | Yes |
| `wait` | `mailbox_id`, `timeout_s` (0 to `MAX_WAIT_S`), `known` (a digest) | boolean | `syncing` |
| `publish_prekeys` | `user_id`, `bundle` | nil | Yes |
| `get_prekeys` | `user_id` | the bundle, or nil | The bundle if it is there, otherwise `syncing` |
| `status` | — | `RelayStatus`, by field name | Yes |
| `probe` | — | nil. The epoch is in the envelope | Yes |
| `pull` | `for_relay`, `cursor` | `{records, tombstones, bundles, next_cursor}` | Yes, with what is there |
| `digest` | `mailboxes: {mailbox_id: digest}`, `users: [user_id]` | `{equal: [mailbox_id], differing: {mailbox_id: [held]}, missing_users: [user_id]}` | Yes |
| `push` | `records`, `tombstones`, `bundles: {user_id: bundle}` | `[StoreOutcome]`, one per record, in order | Yes |
| `fetch_ids` | `mailbox_id`, `envelope_ids` (1 to `CHUNK_RECORDS`) | `[record]` | Yes |

Notes:
- `fetch` and `wait` carry no credential. Whoever knows a mailbox id can read it, as in
  phase 1 (ADR-0018); only `ack` is signed. The ports keep the argument.
- `wait` needs `known` on the wire. The gateway turns `None` into `ids_digest(())`.
- `digest` compares mailboxes in any order until `MAX_DIGEST_ENTRIES` is used up. It
  always compares at least one, and never returns part of a mailbox.
- Prekey bundles are compared by user id only. A relay keeps the bundle it has
  (they never change, SDD A10), so there is nothing else to compare.

### 5.4 Who checks what, in order

1. **Server:** the length, before reading the body. Too long: answer `bad_request`
   with `id` 0 and close.
2. **Server:** the frame decodes, `v` is 1, `op` is known → `bad_request`.
3. **Server, relays-only operations:** the caller is a roster relay other than
   `service.name` → `unauthenticated`. With TLS, the certificate's name must equal `from`. **Until
   S2b lands, `from` is only a claim and proves nothing.** Then `roster` equals ours →
   `roster_mismatch`, and a `roster.mismatch` log line.
4. **Server:** a place in the operation's class → wait for one, or `busy`.
5. **Server:** the body, by section 5.2 → `bad_request`.
6. **Relay:** everything that depends on its state.

On the calling side, anything that is not a well-formed answer (a timeout, a refused
connection, a short read, a wrong `id` or `v`) is `RelayUnreachable`.

### 5.5 Room left on purpose

- **X2, signed tombstones:** an optional `proofs` field in `pull` and `push`. An old
  relay ignores it. No new version.
- **TLS (S2b):** wraps the connection. No message changes.

## 6. A relay from the outside

Dev A builds the process. Dev B starts it, stops it and reads what it prints.

### 6.1 Environment

| Variable | Read by | Default | Meaning |
|---|---|---|---|
| `LINKCHAT_RELAYS` | Every process | The seven default names | The roster, in the format of `core/roster.py`. Set but empty is an error |
| `LINKCHAT_NODE_NAME` | Relay | **Required** | Its roster name, which is also its container's name |
| `LINKCHAT_RELAY_PORT` | Relay | `7400` | The port to listen on, on every interface |
| `LINKCHAT_CERTS_DIR` | Every process | Unset: plain TCP | S2b |
| `LINKCHAT_FAULTS` | Every process | Unset: no faults | Format owned by Dev B |
| `LINKCHAT_LOG_LEVEL` | Every process | `INFO` | |
| `LINKCHAT_DATA_DIR`, `LINKCHAT_PORT` | Client | As in phase 1 | |
| `LINKCHAT_<PARAMETER>` | The process that uses it | SDD §7.15 | **Only timings that one process uses alone**, such as `LINKCHAT_PROBE_INTERVAL_S` or `LINKCHAT_DROP_GRACE_S` |

Nothing in `core/constants.py` or `native/contracts.py` can be set from the
environment. Two processes with different limits would refuse each other's messages.

### 6.2 Commands

```
python -m linkchat.native relay
python -m linkchat.native inspect [--json] [NAME ...]
```

| Command | Exit code |
|---|---|
| `relay` | 0 after SIGTERM · 1 after a loop failed `MAX_LOOP_FAILURES` times · 2 for bad configuration, with one line on stderr |
| `inspect` | 0 if every relay asked answered · 1 if one did not · 2 for bad configuration or arguments |

`inspect` asks the named relays, or the whole roster if none is named, **from where it
runs**. During a partition it shows what that container's side can reach.

`inspect --json` prints one object per relay and per line:

```json
{"name": "linkchat-relay-0", "status": {"state": "ready", "epoch": "9f3c0a5512d47be8", "under_replicated": 0}}
{"name": "linkchat-relay-1", "error": "unreachable"}
```

- `status` has every field of `RelayStatus` by name. The example shows three.
- `error` is `unreachable`, or an `ErrorCode` value.
- **Epochs are text: 16 hex digits**, here and in logs. `jq` may read a 64-bit number
  as a double and change its last digits, so two different epochs could look equal.

### 6.3 "Repaired", for scripts

`under_replicated == 0` is **not enough**. Just after a kill it is still 0 everywhere,
because nobody has noticed yet. The tier has converged when, for every relay *r* that
should be up:

- `r.state` is `ready`;
- `r.reachable[p]` is true for every other relay *p* that should be up;
- `r.peer_epochs[p]` equals the epoch that *p* itself reports;
- `r.under_replicated` is 0.

`churn-same-names` waits for this before each kill. Keep the recipient online in that
scenario, or stop sending while it waits: a new message always counts as
under-replicated until its three copies are confirmed between relays.

### 6.4 Logs

One JSON object per line on stdout: `ts` (Unix seconds, a float), `node`, `epoch`
(16 hex digits, relays only), `level`, `event`, then the fields below.

Both developers log from their first day, and Dev A writes the formatter in S3. Until
then the standard one prints only the event name. Write it like this from the start:

```python
log = logging.getLogger(__name__)
log.info("ae.push", extra={"fields": {"peer": peer, "records": 12}})
```

| Event | Fields |
|---|---|
| `probe.reachable`, `probe.unreachable` | `peer` |
| `probe.epoch_changed` | `peer`, `old`, `new` |
| `roster.mismatch` | `peer`, `theirs` |
| `sync.start` | — |
| `sync.done` | `peers_answered`, `records`, `tombstones`, `seconds` |
| `ae.round` | `peer`, `compared`, `differing` |
| `ae.push` | `peer`, `records`, `tombstones`, `bundles` |
| `ae.drop` | `envelope`, `targets` |
| `store` | `envelope`, `outcome` |
| `store.bad_id` | `envelope` |
| `ack` | `count` |
| `expire` | `records`, `tombstones` |
| `loop.failed` | `loop`, `error`, `in_a_row` |

`envelope` is the first 8 characters of the id. **Never log a mailbox id, a user id or
content** (ADR-0028). An event may gain fields, so scripts ignore those they do not know.

## 7. Core functions both use, landing in S1

Dev A writes them; Dev B calls them in S4 and S5f. Signatures only.

```python
# core/ring.py: `names` is directory.relay_names or roster.names
preference_list(mailbox_id, names: Sequence[RelayName]) -> tuple[RelayName, ...]
primaries(mailbox_id, names) -> tuple[RelayName, ...]
stand_ins(mailbox_id, names) -> tuple[RelayName, ...]
is_primary(relay, mailbox_id, names) -> bool
target_set(mailbox_id, names, reachable: AbstractSet[RelayName]) -> tuple[RelayName, ...]

# core/mailbox.py
MailboxStore(relay: RelayName, names: Sequence[RelayName], clock: Clock, ...)
MailboxStore.mailboxes() -> list[MailboxId]
MailboxStore.entries(mailbox_id) -> list[Held]                   # unexpired only
MailboxStore.absorb(records, tombstones) -> list[StoreOutcome]   # one per record, in order
```

- They take the **names**, not a `Roster` as blueprint S1 says: a client has only
  `directory.relay_names`.
- **A relay puts itself in `reachable`.** The proof that repair never removes the last
  copy (SDD §10.1) needs it. A client passes only relays.
- `target_set` returns fewer than three names when fewer are reachable.
- `store`, `fetch`, `ack`, `share_for`, `forget_record`, `expire` and `counts` keep
  their phase 1 signatures.
- `store` and `absorb` never raise for one bad record: its outcome is `INVALID`.
- Phase 1's `absorb` returns two counts, so `MailboxStore.refused(records)` says how many
  records it turned away. Once `absorb` returns outcomes, S1 deletes `refused` and its
  callers read the outcomes.
- The tombstone caps of S4 evict the one with the smallest `(expires_at, envelope_id)`.
  A newcomer that would be the smallest is not kept. If relays chose differently, two
  of them could keep sending each other the same tombstones.

## 8. The fake's partitions, landing in S5f

Dev B writes it; Dev A's fuzz (S5) calls it. Relays go by name, and each client by any
name the test gives it.

```python
cluster.partition(*groups: Iterable[str]) -> None
cluster.isolate(name: str) -> None
cluster.bridge(name: str, left: Iterable[str], right: Iterable[str]) -> None
cluster.ring_of_majorities() -> None
cluster.cut(caller: str, callee: str) -> None
cluster.heal() -> None

cluster.directory(client: str = "client") -> RelayDirectory
cluster.peers(name: RelayName) -> RelayPeers
cluster.reachable_from(name: str) -> frozenset[RelayName]
```

- Each call replaces the previous shape, except `cut`, which adds to it. `heal` removes
  everything. Killed relays stay killed.
- `partition`: nodes in no group form one more group together.
- `bridge`: `left` and `right` cannot reach each other, and `name` reaches both.
- `ring_of_majorities`: each relay reaches the two before it and the two after it in
  roster order. Every relay sees five of seven, and no two see the same five. Clients
  reach every relay.
- `cut` blocks calls **from** `caller` **to** `callee` only. A call's answer uses the
  same connection, so calls the other way still work.
- `reachable_from` is the truth, for checking invariants. It includes the relay itself
  and leaves out killed ones.
- `restart(name)` gives an empty store and a new epoch (already done).
- The fake's `store`, `ack` and `publish_prekeys` start accepting calls while syncing,
  as section 5.3 says. Today they refuse.

## 9. Not frozen

Change these without asking:

- Anything private to one file, and how a graded mechanism works inside.
- Every timing in SDD §7.15 that one process uses alone. S7 tunes them.
- The format of `LINKCHAT_FAULTS`, the scripts, subnets, published ports, the
  Dockerfile, and how certificates are stored: Dev B.
- `RelayNode`'s constructor, the reachability class, the confirmation book: Dev A.
- What a pull cursor contains: Dev A. Only the relay that made it reads it.

## 10. How to change something frozen

1. **An addition that breaks nobody** (an optional parameter with a default, an optional
   wire field, a log field): make it, update this document and the expected value in
   `tests/test_interface_freeze.py`, and tell the other developer in the pull request.
2. **Anything else:** agree first. One pull request with only the change, this document
   and the test, merged before either side builds on it.
3. A change that lets an old and a new process misread each other raises
   `WIRE_VERSION`.

If a test in `test_interface_freeze.py` fails and nobody meant to change an interface,
fix the code, not the test.

## 11. What each developer does next

| | First | It is done when |
|---|---|---|
| Both | Read this, `ports.py` and `contracts.py`. Settle F1 | Both names are in blueprint §3 |
| Dev A | S1. The types of its tasks 1 and 8 exist already. It gains `entries`, `mailboxes` and the new `absorb` from S5, because S5f needs them on 27 December | Section 7 exists |
| Dev B | S2a, with `peers.py` | A stub `RelayService` answers all twelve operations over localhost |
