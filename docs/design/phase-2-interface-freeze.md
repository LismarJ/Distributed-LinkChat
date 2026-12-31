# Phase 2 interface freeze (gate S0)

**Status:** frozen 2026-12-22 ([ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md)), and simplified the same day before anything was built on it ([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)). Section 10 says how to change it. **Changed on 28 December**, if both developers agree: the id of a record, rule 7 and `WIRE_VERSION` ([ADR-0035](../decisions/0035-relays-name-a-copy-by-its-expiry-too.md))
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
| The mailbox digest, byte for byte | [`core/digests.py`](../../src/linkchat/core/digests.py) | `tests/test_digests.py` |
| Operations, timeouts, limits, error codes, and the seam between A and B | [`native/contracts.py`](../../src/linkchat/native/contracts.py) | `tests/test_interface_freeze.py` |
| Message bodies | **Section 5** | S2a's codec tests |
| Environment, commands, status, logs | **Section 6** | S3 and S4's tests |
| Core functions both use | **Section 7** | S1's tests |
| The fake's partitions | **Section 8** | S5f's tests |

For the first five rows the code is authoritative, and it is not repeated here. Read
`ports.py` and `contracts.py` from top to bottom before starting: the docstrings carry
rules that a signature cannot show.

The files above contain definitions only. Of the graded mechanisms, `target_set` and the
read path came with S1. The anti-entropy plan is S5's.

Which module is the home of each rule is in
[ADR-0034](../decisions/0034-one-home-for-each-rule.md).

## 2. Assumptions and open questions

Nothing below is guessed. Each row is an assumption that can fail, or a decision
that belongs to the team.

| # | Assumption or question | If it goes the other way | Owner | By |
|---|---|---|---|---|
| F1 | ~~Which person is Dev A and which is Dev B?~~ **Answered:** Dev A is Jocdan, Dev B is Lianet | — | — | Closed |
| F2 | ~~Who writes `native/peers.py`?~~ **Answered 2026-12-22: Dev B**, in S2a. The blueprint had given it to Dev A in S3 | — | — | Closed |
| F3 | X3 (the recipient deletes junk) is not decided. X2 (signed tombstones) is withdrawn: there are no tombstones left to sign | Nothing. X3 changes no message | Team | 17 Jan |
| F4 | Docker's DNS is not approved yet, so scripts put fixed addresses in the roster (ADR-0021) | The default roster, names only, works unchanged | Examiners | Open |
| F5 | All relays share one host's clock (SDD A4) | `CLOCK_GRACE_S` must grow | — | Assumed |
| F6 | A client that sees a relay with another roster fingerprint must warn its user (Report 4 §3.6). Today it writes `roster.mismatch` in its log, and only while the relay panel is open, because only `status` carries the fingerprint | Keep the line in the log, and say so in Report 4 (proposed), or show it in the panel | Team | S8 |
| F7 | ~~`tests/test_fuzz_two_failures.py` calls `handoff_round`, which S5 deletes~~ **Done in S5:** it runs one probe and one round of visits per step | — | — | Closed |

## 3. Who writes what

```mermaid
flowchart LR
    IN(("network")) -->|requests| SS["start_server<br/>(native/server.py)<br/>StartServer"]
    SS -->|calls| RN["RelayNode<br/>(native/relay.py)<br/>implements RelayService"]

    RR["repair, reachability<br/>use the RelayPeers port"] -->|call| CP["connect_peers<br/>(native/peers.py)<br/>ConnectPeers"]
    INS["inspect<br/>uses RelayDirectory"] -->|calls| CD["connect_directory<br/>(native/directory.py)<br/>ConnectDirectory"]
    CP -->|requests| OUT(("network"))
    CD -->|requests| OUT

    classDef devA fill:#dbeafe,stroke:#1d4ed8,color:#111
    classDef devB fill:#dcfce7,stroke:#15803d,color:#111
    class RN,RR,INS devA
    class SS,CP,CD devB
```

Blue is Dev A, who owns the meaning. Green is Dev B, who owns the bytes.

Dev A never handles a socket, a frame or msgpack. Dev B never decides what a relay
holds, whether it is ready, or what it should repair.

**One owner per file at a time.** Where a file changes hands (→), merge the first
step before starting the next.

| File | Owner, in order |
|---|---|
| `core/ports.py`, `types.py`, `constants.py`, `roster.py`, `digests.py`, `native/contracts.py` | Frozen. Section 10 to change them |
| `core/ring.py`, `replication.py`, `repair.py`, `repair_plan.py`, `loops.py` | Dev A |
| `core/ask.py`, `core/client/receiver.py`, `client.py`, `overlay.py`, `ordering.py`, `held.py` | Dev A |
| `core/mailbox.py` | S1 Dev A → **S4 Dev B** (hash and size) → S5 Dev A |
| `core/crypto/bundle.py` | S1 Dev A → **S4 Dev B** (signature check) |
| `native/relay.py`, `reachability.py`, `visits.py`, `logs.py` | Dev A |
| `native/settings.py` | Both: whoever adds a setting |
| `native/__main__.py` | S3 Dev A → S2b Dev B (passes the TLS contexts) |
| `native/wire.py`, `transport.py`, `server.py`, `peers.py`, `directory.py`, `faults.py`, `tls.py` | Dev B |
| `client_app/__main__.py` | S1 Dev A (the stub) → S4 Dev B |
| `Dockerfile`, `docker/`, `scripts/native/` | Dev B |
| `tests/fakes/links.py` | **S5f Dev B** |
| `tests/fakes/transport.py` | S1 and S3 Dev A (the relay names; `pull` goes) → **S5f Dev B** → Dev A (it runs real relays) |

**Phase 1 leftovers.** Some members of the ports stayed only because phase 1 code called them. All
of them are gone since S5.

| Leftover | Goes in | State, 26 Dec |
|---|---|---|
| `wait_for_mail`, `ids_digest`, `IdsDigest`; tombstones: `Tombstone`, `TOMBSTONED`, `RelayStatus.tombstones`, `TOMBSTONE_TTL_S`, the tombstone arguments of `absorb`, `handoff` and `PullResult`, and the count in `GET /api/relays`, the browser panel and the contract | S1, with Ray | Removed |
| `History.trim_seen`, which nobody calls and rule 8 forbids | S1 | Removed |
| `RelayPeers.pull`, `PullResult` | S3 | Removed |
| `RelayPeers.handoff`, `Record.hint` | S5 | Removed |

**Working before the other side exists.**
- Dev B tests the server in S2a against a stub `RelayService` that returns fixed
  values.
- Dev A tests `RelayNode` in S3 by calling its methods. Then seven of them run on
  localhost: call `start_server(..., port=0)`, read `.port`, and pass a `resolve`
  function that returns those ports.
- The fake answered `probe` and `pull_page` before the relay existed, so S3 could test the
  startup pull. `digest`, `push` and `fetch_ids` came in S5f. Since 26 December the relays
  behind the fake network are real (section 8).

## 4. Rules a signature cannot show

The first eight lose, hide or repeat messages if one side gets them wrong.

1. **Returning is not confirming.** `store` returns `EXPIRED` without raising. Count
   a relay only if `outcome.accepted`.
2. **Never delete a copy because another relay has one.** Only the recipient's `ack`,
   the expiry or a crash removes it.
3. **The sender's limit does not apply to repair.** `store` answers `full` at 1 000
   records in a mailbox. `push` and `pull` go on to `MAX_LISTED_IDS`. Both stop when
   the whole relay is full. A relay that refused a copy of a `sent` message at 1 000
   would leave it on fewer than three relays.
4. **Leave out the skipped envelopes before counting to 128**, not after. Otherwise 128
   unreadable envelopes hide everything behind them.
5. **Empty the skip list as a whole**: when no relay sent a full answer, and at least 20
   seconds after the last time. One that arrived before another it needs then opens. Do
   not give each envelope its own time: the oldest would come back before the client
   reached the end, and the mail behind them would never arrive. The list is in memory,
   one per contact, and losing it in a restart is harmless.
6. **A call that raised `RelayUnreachable` may still have run.** Retrying is safe,
   because every operation is idempotent.
7. **After a full answer, ask again at once, but only if the round read something new,
   added to the skip list, or a relay with a full answer took the `ack`.** Otherwise a lost
   `ack` would make the client spin. And **open nothing newer than the end of a full
   answer** in that round, even if all of it was junk: that relay may hold more, and the
   client keeps the keys of at most 1 000 messages that it jumps over. After
   `MAX_LISTED_IDS / CHUNK_RECORDS` full answers in a row do neither: a whole mailbox takes
   no more, so somebody is most likely filling that relay (ADR-0035).
8. **Never trim the table of seen messages.** Without tombstones it is all that stops a
   message from being shown twice.

The rest affect `under_replicated`, the counter that says when repair is done, and rule 11 also
decides what is copied. All of them are
inside `Repair` (`core/repair.py`), so no caller has to know them.

9. **A confirmation belongs to (peer, epoch, mailbox, envelope id).** The same envelope
   can be in two mailboxes, so the id alone does not say which copy was confirmed.
10. **A digest confirms the past.** `equal` covers what the caller held when it
    computed the digest. A record that arrived while it waited is not confirmed.
11. **Absent is not equal.** A mailbox in neither `equal` nor `differing` was not
    compared, because the answer was full. Ask again.
12. **`differing` confirms too.** The records it lists are held by that peer. Without
    this, a mailbox with steady traffic would never match and the counter would never
    reach 0.
13. **`push` outcomes are matched by position**, and the list is as long as
    `batch.records`. `peers.py` raises `RelayUnreachable` for any other length.

## 5. Messages

### 5.1 Frame and envelope

```
frame     4-byte length, big endian | msgpack body, at most MAX_FRAME_BYTES

request   {"v": 2, "op": str, "id": u64, "from": str, "roster": str, "body": map}
response  {"v": 2, "id": u64, "epoch": u64, "ok": true,  "body": any}
          {"v": 2, "id": u64, "epoch": u64, "ok": false, "err": str, "msg": str}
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
| **record** | `{mailbox_id, envelope_id, envelope: bin, expires_at}` | A wrong type |

- A list or map over its limit is `bad_request`.
- A missing field is `bad_request`. An unknown field is **ignored**, so an optional
  one can be added without a new `WIRE_VERSION`.
- The server checks types and sizes. The **relay** checks what a value means: that a
  record is 4 090 bytes, that its id is the hash of those bytes and its expiry
  (`record_id`, ADR-0035), and that its expiry is finite.
  That way the fake transport gets the same check. Only `store` also refuses an expiry
  that is too far away (done). `push` and `pull` must not: relay clocks differ, and a
  record that is already `sent` would be refused.

### 5.3 Operations

**Every call ends by itself.** The time limit of each operation, and its error codes, are in
`contracts.OPS`, and the transport applies them. No caller adds a limit of its own: if that one
ended first, the call would be cancelled, and the client's directory would never learn that the
relay is silent. `status` has 2 seconds, because the relay panel must show soon that a relay is
gone. "Syncing" is what a relay
that is still refilling does.

| Op | Request body | Response body | Syncing |
|---|---|---|---|
| `store` | a record | a `StoreOutcome` | Yes |
| `fetch` | `mailbox_id`, `skip` (0 to `MAX_LISTED_IDS` ids) | `[record]`: at most `CHUNK_RECORDS`, by `(expires_at, envelope_id)` | `syncing` |
| `ack` | `mailbox_id`, `credential`, `envelope_ids` (1 to `MAX_ACK_IDS`) | records removed, an integer | Yes |
| `publish_prekeys` | `user_id`, `bundle` | nil | Yes |
| `get_prekeys` | `user_id` | the bundle, or nil | The bundle if it is there, otherwise `syncing` |
| `status` | — | `RelayStatus`, by field name | Yes |
| `probe` | — | nil. The epoch is in the envelope | Yes |
| `pull` | `for_relay`, `cursor` | `{records, bundles, next_cursor}` | Yes, with what is there |
| `digest` | `mailboxes: {mailbox_id: digest}`, `users: [user_id]` | `{equal: [mailbox_id], differing: {mailbox_id: [envelope_id]}, missing_users: [user_id]}` | Yes |
| `push` | `records`, `bundles: {user_id: bundle}` | `[StoreOutcome]`, one per record, in order | Yes |
| `fetch_ids` | `mailbox_id`, `envelope_ids` (1 to `CHUNK_RECORDS`) | `[record]` | Yes |

Notes:
- `fetch` carries no credential. Whoever knows a mailbox id can read it, as in phase 1
  (ADR-0018); only `ack` is signed. The port does not ask for one either.
- `fetch` is one call with one answer. The client keeps no place in the mailbox: what it
  acknowledged is gone, and what it could not open is in `skip`.
- `digest` compares mailboxes in any order until `MAX_LISTED_IDS` is used up. It
  always compares at least one, and never returns part of a mailbox.
- Prekey bundles are compared by user id only. A relay keeps the bundle it has
  (they never change, SDD A10), so there is nothing else to compare.

### 5.4 Who checks what, in order

1. **Server:** the length, before reading the body. Too long: answer `bad_request`
   with `id` 0 and close.
2. **Server:** the frame decodes, `v` is 1, `op` is known → `bad_request`.
3. **Server, relays-only operations:** the caller is a roster relay other than
   `service.name` → `unauthenticated`. With TLS, the certificate's name must equal `from`.
   **Without TLS, `from` is only a claim and proves nothing.** Then `roster` equals ours →
   `roster_mismatch`, and a `roster.mismatch` log line.
4. **Server, every operation but `probe`:** fewer than `MAX_CALLS_AT_ONCE` calls are in
   progress → `busy`, at once. The call keeps its place until its answer is sent.
5. **Server:** the body, by section 5.2 → `bad_request`.
6. **Relay:** everything that depends on its state.

On the calling side, anything that is not a well-formed answer (a timeout, a refused
connection, a short read, a wrong `id` or `v`) is `RelayUnreachable`.

### 5.5 Room left on purpose

- **TLS:** wraps the connection. No message changes. `native/tls.py` makes the contexts, and
  [ADR-0027](../decisions/0027-mutual-tls-between-relays.md) says who shows a certificate.

## 6. A relay from the outside

Dev A builds the process. Dev B starts it, stops it and reads what it prints.

### 6.1 Environment

One module reads all of it, `native/settings.py`, with one function per program. The rest of the
code gets values: `connect_peers` and `connect_directory` take the faults as an optional
parameter, `faults`, and no longer look in the environment. Each function imports the default timings
of its own program, and not at the top of the module, so that a relay does not load the client nor a
client the relay ([ADR-0036](../decisions/0036-the-client-uses-the-cryptography.md)).

| Variable | Read by | Default | Meaning |
|---|---|---|---|
| `LINKCHAT_RELAYS` | Every process | The seven default names | The roster, in the format of `core/roster.py` |
| `LINKCHAT_NODE_NAME` | Relay; a client only if it has a fault file | **Required** for a relay | Its roster name, which is also its container's name. In a client it only selects the rules of the fault file, and is never sent |
| `LINKCHAT_RELAY_PORT` | Relay | `7400` | The port to listen on, on every interface |
| `LINKCHAT_CERTS_DIR` | Every process | Unset: plain TCP, and anyone on the network can pass for a relay | The folder with its certificates: `ca.pem`, and in a relay also `relay.pem` and `relay.key`. All processes must have it, or none. If something is missing, or no other process would accept it, the program stops with code 2 |
| `LINKCHAT_FAULTS` | Every process | Unset: no faults | The path of the fault file. The process reads it again when it changes. Format owned by Dev B |
| `LINKCHAT_LOG_LEVEL` | Every process | `INFO` | |
| `LINKCHAT_DATA_DIR` | Client | `data` | The folder of its SQLite file. One client at a time: a second one exits with code 2 |
| `LINKCHAT_HOST` | Client | `127.0.0.1` | The address its page listens on. The page asks for no password, so by default only this machine reaches it. In a container it must be `0.0.0.0`, and `up-client.sh` sets it. The page answers only to a browser that calls it `localhost`, `127.0.0.1` or this value |
| `LINKCHAT_PORT` | Client | `8000` | The port of its page |
| `LINKCHAT_<PARAMETER>` | The process that uses it | In the table below | **Only timings that one process uses alone** |

<!-- AUTO-GENERATED by /ecc:update-docs from native/settings.py and the modules in the last column -->

| Timing | Read by | Default | Meaning | Defined in |
|---|---|---|---|---|
| `LINKCHAT_PROBE_INTERVAL_S` | Relay | `1.0` | Seconds between two rounds of probes | `native/reachability.py` |
| `LINKCHAT_MISSES_TO_UNREACHABLE` | Relay | `3` | Probes missed in a row that make a relay unreachable | `native/reachability.py` |
| `LINKCHAT_HITS_TO_REACHABLE` | Relay | `2` | Answers in a row that make it reachable again | `native/reachability.py` |
| `LINKCHAT_SYNC_DEADLINE_S` | Relay | `5.0` | The longest a starting relay waits for the others | `core/repair.py` |
| `LINKCHAT_REPAIR_INTERVAL_S` | Relay | `2.0` | Seconds between two visits of a relay to another. A change in what it can reach starts them at once | `native/relay.py` |
| `LINKCHAT_POLL_INTERVAL_S` | Client | `1.0` | Seconds between two rounds of reading | `core/client/receiver.py` |

<!-- END AUTO-GENERATED -->

**A wrong value stops the process** with exit code 2 and one line, which begins with the name of the
variable: `linkchat relay: LINKCHAT_RELAY_PORT: 'x' is not a port, from 1 to 65535`.

- A variable that is **set but empty** is wrong, whichever it is. A script passes that when one of
  its own variables is missing.
- A timing is a positive number. `LINKCHAT_MISSES_TO_UNREACHABLE` and
  `LINKCHAT_HITS_TO_REACHABLE` are whole numbers, 1 or more.
- A process with a fault file needs a `LINKCHAT_NODE_NAME`.
- One wrong value is found only later: a `LINKCHAT_HOST` that is not an address of this machine.
  The web server cannot listen, and the client ends with code 3, as when its port is taken.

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
- `r.reachable[p]` is true for exactly the other relays that should be up. A dead one that
  is still seen as reachable means that nobody has noticed, and its copies are not replaced;
- `r.peer_epochs[p]` equals the epoch that *p* itself reports;
- `r.under_replicated` is 0.

**How long it takes.** The copies are made in the first round of visits, which starts as soon as the
probes notice a change. The counter reaches 0 later: a relay that has just received a copy counts it
only after it has visited the others itself, which can be a whole turn of about twelve seconds.

`churn-same-names` waits for this before each kill. Keep the recipient online in that
scenario, or stop sending while it waits: a new message always counts as
under-replicated until its three copies are confirmed between relays.

### 6.4 Logs

One JSON object per line on stdout: `ts` (Unix seconds, a float), `node`, `epoch`
(16 hex digits, relays only), `level`, `event`, then the fields below.

The formatter is in `native/logs.py`. Write an event like this:

```python
log = logging.getLogger(__name__)
log.info("ae.push", extra={"fields": {"peer": peer, "records": 12}})
```

| Event | Fields |
|---|---|
| `probe.reachable`, `probe.unreachable` | `peer` |
| `probe.epoch_changed` | `peer`, `old`, `new` |
| `probe.failed` | `peer`, `error`, the kind of error. A `warning`, once when a peer stops answering and again only when the kind changes |
| `roster.mismatch` | `peer`, `theirs` |
| `sync.start` | — |
| `sync.done` | `peers_answered`, `records`, `seconds` |
| `ae.round` | `peer`, `compared` and `differing` (mailboxes), `taken` (envelopes it lacked and got). One line per visit, so one every two seconds. A visit that failed is a `warning` and also has `failed`, the kind of error |
| `ae.push` | `peer`, `records` that the other relay stored, `bundles` sent to it. Only if one of them is above 0 |
| `store` | `envelope`, `outcome` |
| `store.bad_id` | `envelope` |
| `ack` | `count` |
| `expire` | `records` |
| `loop.failed` | `loop`, `error`, `where` and `in_a_row`. When the relay is about to exit, `loop` is `relay` and there is no `in_a_row` |
| `faults.loaded` | `rules` |
| `faults.invalid` | `error` |
| `server.internal` | `op`, `error`, `where` |

A line about an exception also has `error`, its type, and `where`, the file and line that
raised it. Never its text.

`envelope` is the first 8 characters of the id. **Never log a mailbox id, a user id or
content** (ADR-0028). An event may gain fields, so scripts ignore those they do not know.

## 7. Core functions both use

Dev A wrote them in S1; Dev B calls them in S4 and S5f. Signatures only.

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
MailboxStore.ids(mailbox_id) -> list[EnvelopeId]            # unexpired only
MailboxStore.fetch(mailbox_id, skip=()) -> list[Record]     # as RelayGateway.fetch
MailboxStore.held() -> dict[MailboxId, list[EnvelopeId]]    # the ids of everything, now
MailboxStore.absorb(records) -> list[StoreOutcome]          # one per record, in order
MailboxStore.records(mailbox_id, envelope_ids) -> list[Record]   # those that are here

MailboxStore.put_bundle(user_id, bundle) -> None            # as RelayGateway.publish_prekeys
MailboxStore.bundle(user_id) -> bytes | None
MailboxStore.users() -> list[UserId]
MailboxStore.bundles(users) -> dict[UserId, bytes]          # those that are here
MailboxStore.absorb_bundles(bundles) -> None                # keeps the ones it has

MailboxStore.share_for(relay, *, after=("", ""), limit=None) -> list[Record]
MailboxStore.page_for(relay, cursor) -> PullPage            # as RelayPeers.pull_page
MailboxStore.compare(query: DigestQuery) -> DigestAnswer    # as RelayPeers.digest

# core/repair.py
Repair(this_relay, names, store: MailboxStore, peers: RelayPeers)
async Repair.round(peer, reachable) -> RoundReport           # one visit. A peer that fails is no error
Repair.under_replicated(reachable, epochs) -> int            # as RelayStatus.under_replicated
```

- They take the **names**, not a `Roster` as blueprint S1 says: a client has only
  `directory.relay_names`.
- **A relay puts itself in `reachable`.** Otherwise it would not count its own copy. A
  client passes only relays.
- `target_set` returns fewer than three names when fewer are reachable.
- `store`, `ack` and `counts` keep their phase 1 signatures.
  `expire` returns only a number.
- `share_for` gives its records in order of (mailbox, envelope id). `after` is the last pair
  already sent.
- `preference_list` remembers its answers, so calling it for every record is cheap.
- `store` and `absorb` never raise for one bad record: its outcome is `INVALID`.
- `store` applies the sender's limit and `absorb` does not (rule 3).

## 8. The tests' cluster and its partitions

In `tests/fakes/`. The partitions are Dev B's, and Dev A's fuzz (S5) calls them. Relays go by name,
and each client by any name the test gives it.

**The relays are real.** `FakeCluster` runs seven `RelayNode`s, and only the network between them is
fake. So do not write a rule of the relay again here: test it where it is.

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

cluster.nodes: dict[RelayName, RelayNode]
cluster.give_store(name, store: MailboxStore) -> None   # starts it again, on this store
async cluster.sync(name) -> None                        # what a relay does when it starts
cluster.set_ready(name) -> None                         # serve without refilling
async cluster.probe_once() -> None                      # one round of probes on every live relay
async cluster.probe_until_settled() -> None             # every view becomes the truth
async cluster.repair() -> None                          # every live relay visits all it can reach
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
- `restart(name)` puts a new relay in its place: empty, `SYNCING`, with a new epoch.
- The loops of the relays do not run by themselves. A test calls `sync`,
  `probe_until_settled` and `repair` when it wants them to happen.
- `store`, `ack` and `publish_prekeys` accept calls while syncing, as section 5.3 says.
- `digest`, `push` and `fetch_ids` work, with the limits of section 5.3.

## 9. Not frozen

Change these without asking:

- Anything private to one file, and how a graded mechanism works inside.
- Every timing in SDD §7.15 that one process uses alone. S7 tunes them.
- The format of `LINKCHAT_FAULTS`, the scripts, subnets, published ports, the
  Dockerfile, and how certificates are stored: Dev B.
- `RelayNode`'s constructor, the reachability class, the confirmation book: Dev A.
- `ordering.timeline` and `HeldMessages`, which only `ChatClient` uses.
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

Written on 22 December. S1 and S2a are written since then. The state of every step is in the
[blueprint](../planning/phase-2-blueprint.md), section 4.

| | First | It is done when |
|---|---|---|
| Both | Read this, `ports.py` and `contracts.py`. Settle F1 | Both names are in blueprint §3 |
| Dev A | S1. The types of its tasks 1 and 8 exist already. It gains `ids`, `mailboxes` and the new `absorb` from S5, because S5f needs them on 27 December | Section 7 exists |
| Dev B | S2a, with `peers.py` | A stub `RelayService` answers all eleven operations over localhost |
