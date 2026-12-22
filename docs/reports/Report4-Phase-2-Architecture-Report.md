# Report 4: Phase 2 architecture report — LinkChat without Ray

**Status:** draft *as designed*, 2026-12-21. Blueprint step S8 updates it to *as built*, with measured numbers, before the deadline (end of 2027-01-01).
**Shape:** the methodology's five sections, in order ([template](../planning/methodology-phase-2-report-template.md)), followed by the seventeen required architectural decisions and the decision table.
**Detail:** every claim here is argued at length in [Report 3, the SDD](Report3-Native-Software-Design-Document.md), and every decision has an ADR ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) to [0031](../decisions/0031-retire-the-ray-runtime.md)).

| Template section | Here | SDD sections |
|---|---|---|
| 1. Service and guarantees | §1 | §3, §11 |
| 2. Architecture without Ray | §2 | §5, §7 |
| 3. Component profile | §3 | §5.4, §7, §8 |
| 4. End-to-end operation | §4 | §7.5 to §7.8 |
| 5. Two failures and recovery | §5 | §10, §12 |
| Required architectural decisions | §6 | throughout |
| Decision table | §7 | §6 |

---

## 1. Service and guarantees

### 1.1 The clients

LinkChat is one-to-one messaging between people whose devices may be
switched off, with no server that keeps their history. There are two kinds of
client, at two levels:

| Client | What it is | What it calls |
|---|---|---|
| **A user** | A person with a browser, talking to their own client container: one identity, one local database. No account, no registration | The client's HTTP and WebSocket API (§1.2) |
| **A client process** | The program in that container. It holds the keys, the outbox and the history | The relay tier's operations (§1.3) |

Relays also call each other (probing, repair), but they are part of the
service, not clients of it.

### 1.2 The operations users need

All under `/api` ([`../design/behavioral-contract.md`](../design/behavioral-contract.md) §2), unchanged from phase 1:

| Operation | Route | Result | Failure outcomes |
|---|---|---|---|
| Learn my identity | `GET /api/me` | `{user_id}`, the BLAKE2b-256 of the Ed25519 identity key | — |
| Add a contact | `POST /api/contacts` | `201` | `422` not a UserId; `400` that is you |
| List contacts | `GET /api/contacts` | the list | — |
| **Send a message** | `POST /api/conversations/{peer}/messages` | `201 {envelope_id, state: "pending"}` | `404` not a contact; `409` no relay this client can reach has the contact's keys; `503` no relay answered; `413` too long |
| Read a conversation | `GET /api/conversations/{peer}` | the messages, in order, once each | `404` |
| Watch for changes | `WS /api/ws` | one event per change | the socket closes |
| Inspect the relay tier | `GET /api/relays[?peer=]` | each relay's state (`ready`, `syncing`, `unreachable`) and counts | never fails because a relay is down |

### 1.3 The operations a client process needs from relays

`store` a ciphertext record; `fetch` what a mailbox holds; `ack` (delete, with
the recipient's signature); `wait` for mail; `publish_prekeys` and
`get_prekeys`; `status`. Every one is idempotent, and none returns history
(§6, Retries).

### 1.4 The observable results we promise

**Each message is always in exactly one of four delivery states:**

| State | Meaning |
|---|---|
| `pending` | Accepted and durably queued on the sender's device; retried across restarts until `sent` or expiry |
| `sent` | **Three distinct relays confirmed holding it** |
| `received` | In the recipient's own history, shown once |
| `not_delivered` | Its seven-day TTL passed before three relays confirmed it |

A message may additionally be marked `after_gap` when a causal predecessor
never arrived.

**The guarantees:**

1. A message sent while the recipient is offline is delivered when they
   return, within seven days.
2. Once `sent`, no two simultaneous failures of relays or relay nodes lose
   it, **with no component exempt**.
3. No message is ever shown twice, under any retry, duplicate, restart or
   relay wipe.
4. Both clients show the same order for the same conversation.
5. Relays learn nothing of the content: they hold fixed-size ciphertext, in
   memory, with no history operation. They do learn who talks to whom (see
   below).
6. Only the recipient can empty a mailbox (signed acknowledgement).
7. The history is the clients'; every relay can be wiped and both histories
   survive.
8. **New in phase 2, partitions:** during a network partition, a user whose
   client reaches at least three relays can send and reach `sent`. A
   recipient on the same side receives normally; one on the other side
   receives after the heal, within the TTL. Neither the partition nor its
   healing loses or duplicates a message.

**What is not promised:**
- delivery beyond the TTL;
- telling the sender that a `sent` message expired uncollected;
- durability against every relay losing power at once;
- hiding traffic patterns, or **who talks to whom**: an acknowledgement's
  credential names the sender, and its key hashes to the recipient (ADR-0018),
  so a relay that receives one learns both parties of that mailbox. The
  contract's old wording, that a relay "cannot tell who they are", is
  corrected by [ADR-0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md);
- `sent` on a side of a partition with fewer than three reachable relays
  (messages stay `pending`, and may still be delivered on that side);
- delivery across a partition while it lasts;
- a direct client-to-client path.

Guarantee 8 and the partition limits are the one change to the frozen
contract, and they are forced by the phase 2 partition requirement, not by
removing Ray. Removing Ray alone changed nothing in the contract
([ADR-0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md)).

---

## 2. Architecture without Ray

### 2.1 Nodes, processes and communication paths

```
 HOST (one laptop, Docker Desktop on WSL2; every container is its own `docker run`, no Compose)
 │
 │  browser ──HTTP/WS :8100──┐                         browser ──HTTP/WS :8101──┐
 │                           ▼                                                  ▼
 │  ┌─ CLIENT CONTAINER linkchat-client-0 ─────┐       ┌─ CLIENT CONTAINER linkchat-client-1 ─┐
 │  │ PID 1: tini                              │       │ (same)                               │
 │  │ client process (one asyncio loop):       │       └──────────────────┬───────────────────┘
 │  │   FastAPI API + WebSocket  ◄── UI        │                          │
 │  │   ChatClient: crypto, outbox, receiver   │                          │
 │  │   SQLite on a volume (the only history)  │                          │
 │  │   native directory → transport           │                          │
 │  └──────────────┬───────────────────────────┘                          │
 │                 │ TCP :7400, length-prefixed msgpack, one request per connection
 │                 │ (server-authenticated TLS when S2b lands)
 │                 │ store · fetch · ack · wait · publish/get_prekeys · status
 │   ┌─────────────┴─────────────────────────────────────────────────────┴─────────────┐
 │   │ RELAY CONTAINERS linkchat-relay-0 … linkchat-relay-6  (seven, all alike)          │
 │   │  PID 1: tini → relay process (one asyncio loop):                                  │
 │   │    server (dispatch, bulkheads) · MailboxStore (memory only)                     │
 │   │    loops: probe (1 s) · anti-entropy (2 s) · TTL sweep (1 s) · startup pull      │
 │   │                                                                                   │
 │   │  relay ⇄ relay, TCP :7400 (mutual TLS when S2b lands):                            │
 │   │    probe (every relay → every relay, 1 s) · pull (at start) ·                     │
 │   │    digest / push / fetch_ids (anti-entropy)                                       │
 │   └───────────────────────────────────────────────────────────────────────────────────┘
 │  Docker embedded DNS: resolves container names → current IP, on every connect
 │  network linkchat-net (and linkchat-side-b, only during partition tests)
 │  host scripts (not running services): start/stop, certificates, partition/heal, scenarios
```

There is **no head, no seed node, no coordinator and no leader**. Every relay
runs the same program with the same configuration. Any container can be
killed, and any start order works: a relay that is not up yet is simply an
unreachable name.

### 2.2 Who took over each job Ray did

| Ray's responsibility (phase 1) | Native component | How |
|---|---|---|
| Nodes finding each other (the head's GCS) | **Roster** + Docker DNS | Every process is configured with the same ordered list of relay names. Names are resolved on every connection, so restarts and network moves are followed ([ADR-0021](../decisions/0021-static-relay-roster.md)) |
| Knowing who is alive (GCS health check, ~31 s) | **Reachability prober**, in every relay | Probes every other relay every second. A peer is unreachable after 3 misses (~3 s) and reachable after 2 hits. Views are local and never gossiped ([ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)) |
| Remote calls and serialization | **Transport + wire codec** | asyncio TCP, a 4-byte length prefix, a msgpack body validated into frozen types, one request per connection, a timeout per call ([ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md)) |
| Finding a relay by name (named actors) | **Native directory** | The roster name is the DNS name |
| Restarting a dead relay (`max_restarts`) | **Nobody**, by design. **Anti-entropy** re-creates the dead relay's share on the next relays | A dead relay's records are pushed to the next reachable relays of each preference list. Docker's local `on-failure` policy may restart a crashed process. It returns empty, with a new boot epoch, and refills ([ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md), [ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) |
| One relay per node (custom resource) | **Deployment** | One relay per container, by construction |
| Retrying across a restart (`max_task_retries`) | **Outbox** (already ours) | Exponential backoff with full jitter, 0.5 s to 30 s; every operation idempotent |
| Concurrency inside a relay (four groups, four event loops) | **Relay server** | One event loop with one semaphore per work class. Phase 1's cross-loop wake-up bug cannot occur |
| Cluster access control (not enabled) | **TLS contexts** (S2b) | Mutual TLS between relays; server-authenticated TLS from clients; cluster CA ([ADR-0027](../decisions/0027-mutual-tls-between-relays.md)) |
| Dashboard and state CLI | **`status` + JSON logs + `inspect` + the UI's relay view** | [ADR-0028](../decisions/0028-structured-logs-and-inspection.md) |
| Bootstrapping the relay set (`ray job submit`) | **Nothing to bootstrap** | A relay starts with the roster, probes, pulls its share, and serves |
| The head node, a single point of failure | **Removed** | No component is special; the only remaining single point of failure is the Docker host and its network, outside the fault model |

---

## 3. Component profile

Eighteen components. Each profile answers the same nine questions. "Relay"
means one of the seven identical relay processes. §3.15 to §3.18 were added
after a review found them missing: roster and placement, the relay lifecycle,
the bundle store, and the TLS contexts.

### 3.1 Client API and UI

| | |
|---|---|
| **Responsibility** | Serve the React UI and the user operations of §1.2; push change events over WebSocket |
| **Placement** | Client container, in the client process (FastAPI, one worker) |
| **Inputs → outputs** | HTTP requests and a WebSocket → JSON responses and events |
| **State owned** | None of its own; it reads the history store |
| **Dependencies** | ChatClient (§3.2 to §3.5) |
| **Protocol** | HTTP/1.1 and WebSocket on port 8000, published to the host |
| **How it decides** | Maps errors to status codes: `409` when no reachable relay has the contact's bundle, `503` when no relay answered |
| **Why this design** | Unchanged from phase 1 ([ADR-0017](../decisions/0017-react-ui-with-a-committed-build.md)): the contract's routes are the interface examiners test |
| **Failure handling** | Its own failure is the client process failing: the user restarts the container on its volume, and nothing is lost (§5). A dependency failing (relays unreachable) shows as `pending` messages and `unreachable` rows, never as a crash |

### 3.2 Secure channel (cryptography and envelope)

| | |
|---|---|
| **Responsibility** | X3DH session set-up, the Double Ratchet, padding to a fixed 4 090-byte envelope, the envelope id, signed acknowledgements |
| **Placement** | Client process (`core/crypto`) |
| **Inputs → outputs** | Plaintext and the peer's bundle → envelope bytes; envelope → plaintext |
| **State owned** | Identity keys and ratchet state, stored in SQLite in the same transaction as the message they produced |
| **Dependencies** | The adopted X3DH and DoubleRatchet libraries ([ADR-0009](../decisions/0009-adopt-a-cryptography-library.md)); the history store |
| **Protocol** | None on the network; its output is the payload other components carry |
| **How it decides** | When both sides start a session at once, it keeps both and sends with the one started by the smaller UserId ([ADR-0015](../decisions/0015-how-the-cryptography-is-used.md)) |
| **Why this design** | Relays must never hold keys; a fixed size leaks no length |
| **Failure handling** | A failed transaction rolls the in-memory ratchet back, so a crash never desynchronises it. An envelope that cannot be decrypted is not acknowledged and stays until its TTL |

### 3.3 Outbox and sender

| | |
|---|---|
| **Responsibility** | Make a message durable locally, then place it on three distinct relays; drive `pending` → `sent` / `not_delivered` |
| **Placement** | Client process (`core/client/outbox.py`, `core/replication.py`) |
| **Inputs → outputs** | Queued envelopes → `store` calls; confirmations → state changes and WebSocket events |
| **State owned** | The outbox table in SQLite: the authoritative copy of a message until it is `sent` |
| **Dependencies** | The native directory (§3.6), the roster |
| **Protocol** | `store` over the wire protocol (§6, Communication) |
| **How it decides** | Writes to the mailbox's first three relays on the preference list. For every failure or timeout (5 s) it moves down the list to the next untried relay. Three distinct confirmations in one attempt mean `sent` |
| **Why this design** | A sloppy quorum stays available on any side with three relays ([ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)); `f + 1 = 3` copies survive two failures |
| **Failure handling** | Its own failure: the row was written before the first attempt, so a restart resumes the retry, and duplicates are absorbed by idempotent stores. Relays failing: fall through the list; fewer than three reachable keeps the message `pending`, and the copies already placed stay |

### 3.4 Receiver

| | |
|---|---|
| **Responsibility** | Collect a conversation's mail, hand it to the channel and the history, then acknowledge it |
| **Placement** | Client process (`core/client/receiver.py`) |
| **Inputs → outputs** | `fetch` answers and `wait` wake-ups → committed messages and signed `ack` calls |
| **State owned** | None durable (it uses the history store's seen-set) |
| **Dependencies** | The native directory, the secure channel, the history store |
| **Protocol** | `fetch`, `wait`, `ack` |
| **How it decides** | Fetches from **every** relay at once and merges by envelope id. Acknowledges only after committing, and to every relay that answered. Parks on its target set (the first three reachable relays) |
| **Why this design** | Reading every reachable relay finds any record a reachable relay holds, without any agreement between views ([ADR-0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)) |
| **Failure handling** | Its own failure between commit and ack: the message is fetched again and the seen-set discards it. A relay failing: it simply contributes nothing to the merge |

### 3.5 History store, ordering and seen-set

| | |
|---|---|
| **Responsibility** | The permanent conversation history, in causal order, each message once |
| **Placement** | Client container: SQLite on a Docker volume (WAL, `synchronous=FULL`) |
| **Inputs → outputs** | Decrypted messages → ordered history; ids → "seen before?" |
| **State owned** | **Authoritative** for identity, contacts, sessions, the outbox, the seen-set and the history |
| **Dependencies** | The local disk |
| **Protocol** | Local SQL |
| **How it decides** | Order comes from a two-element vector clock plus a predecessor reference, with a deterministic tie-break; a message held too long for a missing predecessor is released with `after_gap` |
| **Why this design** | R7 says history is local; ordering at the client needs no coordination between relays |
| **Failure handling** | A transaction commits or does not. Losing the volume is losing the user, which is excluded and stated |

### 3.6 Native directory and transport

| | |
|---|---|
| **Responsibility** | Turn "call relay X" into a TCP exchange: name resolution, connection, framing, timeout, error mapping, and fault injection in tests |
| **Placement** | Every process: clients use the directory and gateways; relays use the transport for peer calls (`linkchat/native/transport.py`, `directory.py`, `wire.py`) |
| **Inputs → outputs** | (relay name, operation, body, timeout) → result or one of the core's exceptions |
| **State owned** | A client's 3-second quarantine of failing relays (speed only) |
| **Dependencies** | Docker DNS; the roster; TLS contexts (S2b) |
| **Protocol** | A 4-byte big-endian length, then msgpack `{v, op, id, from, body}`, answered by `{v, id, epoch, ok, body \| err, msg}`; frames at most 1 MiB |
| **How it decides** | A timeout or a refused connection is `RelayUnreachable`. It never retries: retrying is the caller's decision |
| **Why this design** | One request per connection leaves no half-dead connection behind after a partition; it is the single chokepoint for sockets ([ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md)) |
| **Failure handling** | Stateless, so nothing to recover. Every failure surfaces as an exception the core already handles |

### 3.7 Relay server

| | |
|---|---|
| **Responsibility** | Accept connections, decode, check authorization, dispatch to handlers, enforce per-class concurrency, stamp the boot epoch on every reply |
| **Placement** | Each relay process (`linkchat/native/server.py`) |
| **Inputs → outputs** | Frames → handler calls → frames |
| **State owned** | Semaphores: client 256, waiters 1 000, peer 16, status 16 |
| **Dependencies** | The mailbox store, the prober, the repair logic |
| **Protocol** | The wire protocol. Peer operations need a roster certificate (S2b) and a matching roster fingerprint |
| **How it decides** | While `SYNCING` it accepts `store`, `ack`, `push` and `probe`, and refuses `fetch` and `wait` |
| **Why this design** | One event loop removes phase 1's cross-loop bug; semaphores keep one class of work from starving another (bulkheads) |
| **Failure handling** | Its own failure is the relay process failing (§5). A malformed frame is `bad_request`, never a crash. *A dependency failing:* if a handler raises, the request gets `internal` and the connection closes, so the caller sees a definite error and retries elsewhere. A full semaphore makes a request wait for capacity; it is never refused for load alone |

### 3.8 Mailbox store

| | |
|---|---|
| **Responsibility** | Hold ciphertext records and tombstones per mailbox; idempotent store; ack to tombstone; expiry; per-mailbox digests |
| **Placement** | Each relay process, in memory (`core/mailbox.py`) |
| **Inputs → outputs** | Records, acks and tombstones → outcomes (`stored`, `already_present`, `tombstoned`, `expired`, `full`); digests |
| **State owned** | **A non-authoritative replica** of in-flight ciphertext. Nothing on disk |
| **Dependencies** | The clock; the roster (for which mailboxes it is a primary of) |
| **Protocol** | Called by the server and the repair logic |
| **How it decides** | Order of checks: a tombstone wins, then expiry (including the cap on `expires_at`), then presence, then quotas (1 000 per mailbox, 50 000 in total) |
| **Why this design** | Memory only and TTL-bound makes R9 structural; content ids make every store idempotent |
| **Failure handling** | Lost with its process by design. Durability is the other copies, re-created by anti-entropy. *Its dependency, the clock:* a clock that runs fast expires records early on this relay only. The other copies, and the 5-minute grace on tombstones, absorb small skew (SDD §7.7). It refuses a record whose id is not the hash of its bytes, so a dependency that hands it bad data cannot plant junk (SDD §7.14) |

### 3.9 Reachability prober

| | |
|---|---|
| **Responsibility** | Know which peers this relay can reach right now, and notice restarts |
| **Placement** | Each relay process (`linkchat/native/reachability.py`) |
| **Inputs → outputs** | Probe replies → a reachability view plus `on_change(peer, reachable, epoch_changed)` events |
| **State owned** | Per peer: hits, misses, last epoch, last success |
| **Dependencies** | The transport |
| **Protocol** | `probe` carrying the roster fingerprint, every second, to every peer, 0.5 s timeout |
| **How it decides** | 3 consecutive misses → unreachable; 2 consecutive hits → reachable; a changed epoch → restarted |
| **Why this design** | At seven relays, each node's own view is exactly what placement needs. It never stops probing a dead peer, so it notices a heal by itself (Dynamo §4.8.3) |
| **Failure handling** | It is a supervised loop. A wrong verdict costs time and extra copies, never data, because nothing deletes on a verdict |

### 3.10 Repair: startup pull, anti-entropy and the drop rule

| | |
|---|---|
| **Responsibility** | Keep every record on its target set (the first three reachable relays of its preference list); refill a restarted relay; spread tombstones and bundles; merge after a partition |
| **Placement** | Each relay process (`core/repair.py` for the logic, `linkchat/native/relay.py` for the loop) |
| **Inputs → outputs** | Digests, pairs and push outcomes → pushes, fetches, tombstone application, drops |
| **State owned** | Confirmations keyed by (peer, epoch, record), kept 15 s; when each target set last changed |
| **Dependencies** | The mailbox store, the prober, the transport |
| **Protocol** | `pull` (at start, paged); `digest`, `push`, `fetch_ids` (every 2 s with one peer in turn; at once on any reachability change) |
| **How it decides** | Pushes what a target lacks. Deletes its own copy only when: it is not a target itself; three targets confirmed within 15 s with their current epochs; and the target set has been stable for 10 s |
| **Why this design** | One rule replaces phase 1's hinted handoff, re-replication and digest repair. The *rank argument* proves no relay's own action takes a record below three copies ([ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md); §5.2) |
| **Failure handling** | An unreachable peer is not a failure of the loop. A failed round is retried at the next tick. Repeated exceptions in our own code exit the process, which is a tolerated relay failure |

### 3.11 TTL sweeper and loop supervisor

| | |
|---|---|
| **Responsibility** | Drop expired records and tombstones; keep every background loop alive and visible |
| **Placement** | Each relay process (`core/loops.py`) |
| **Inputs → outputs** | The clock → removals; loop exceptions → restarts and `loop.failed` events |
| **State owned** | The expiry heaps (inside the store); each loop's last successful round |
| **Dependencies** | The clock |
| **Protocol** | — |
| **How it decides** | Ten consecutive failures of a loop exit the process rather than leave a relay that looks alive with a dead duty |
| **Why this design** | Expiry is the guarantee R9 rests on; an asyncio task that dies silently would otherwise go unnoticed |
| **Failure handling** | A loop failure is restarted. Persistent failure becomes a process failure, which the rest of the system tolerates |

### 3.12 Docker infrastructure (DNS, network, restart policy)

| | |
|---|---|
| **Responsibility** | Name resolution, the network, optional local process restarts |
| **Placement** | The Docker host |
| **Inputs → outputs** | Container names → IPs; a crashed relay process → container restart (if enabled) |
| **State owned** | Not ours |
| **Dependencies** | — |
| **Protocol** | DNS at 127.0.0.11 on user-defined networks |
| **How it decides** | It makes no distributed decision: it resolves names and restarts a local process. The restart policy ignores manually stopped containers and applies only after 10 s of uptime |
| **Why this design** | No Compose is allowed; names are the stable identity |
| **Failure handling** | Correctness never depends on a restart ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)). Loss of DNS or of the host equals losing the whole network, which is outside the fault model and stated |

### 3.13 Fault table (tests only)

| | |
|---|---|
| **Responsibility** | Inject drop, delay and duplication per (caller, callee) for F3, F4, F9 and asymmetric partitions |
| **Placement** | Inside the transport, off unless `LINKCHAT_FAULTS` is set at container start |
| **Inputs → outputs** | Rules → altered calls |
| **State owned** | The rule list |
| **Dependencies** | The transport, which consults it before each connection |
| **Protocol** | An environment variable; no administrative operation (that would itself be an attack surface) |
| **How it decides** | Before each connection, by matching the rules |
| **Why this design** | `tc netem` is absent from the WSL2 5.15 kernel; real partitions use Docker networks instead ([ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md)) |
| **Failure handling** | It fails with its process, as part of the transport. A malformed rule list stops the process at start, a loud configuration error rather than a silently unfaulted test. When `LINKCHAT_FAULTS` is unset, it does nothing |

### 3.14 Host scripts (deployment, certificates, partitions)

| | |
|---|---|
| **Responsibility** | Start each container with its own `docker run`; generate certificates (S2b); partition and heal; run the scenarios |
| **Placement** | The host (`scripts/native/`) |
| **Inputs → outputs** | Configuration (`LINKCHAT_*`) → containers, networks, run logs |
| **State owned** | The CA key, which never enters a container |
| **Dependencies** | The Docker CLI |
| **Protocol** | Docker CLI |
| **How it decides** | `partition.sh` refuses to leave a container on both networks, because it would bridge the split |
| **Why this design** | No Compose; any start order |
| **Failure handling** | Not a runtime component: if a script fails, nothing running depends on it |

### 3.15 Roster and placement

| | |
|---|---|
| **Responsibility** | Say which relays exist, and for any mailbox which relays should hold it: the preference list, its first three (primaries), and the target set, the first three *reachable* relays |
| **Placement** | Every process, client and relay (`core/roster.py`, `core/ring.py`); a pure library, with no thread of its own |
| **Inputs → outputs** | The roster, a mailbox id and a reachability predicate → an ordered list of relay names |
| **State owned** | The roster (from `LINKCHAT_RELAYS`) and its fingerprint, a hash of the *sorted* names |
| **Dependencies** | None at run time; its reachability input comes from the prober (relays) or from call outcomes (clients) |
| **Protocol** | None; its fingerprint travels in every `probe` |
| **How it decides** | Rendezvous hashing: each name scores `BLAKE2b(mailbox ‖ 0 ‖ name)`, highest first, ties by name. Because the score depends only on the mailbox and the name, every process ranks the relays the same way, which is what the rank argument (§5.2) needs |
| **Why this design** | Measured in phase 1 within ±0.4% of perfect balance. Removing a relay moves only the mailboxes it won. No lookup and no coordinator ([ADR-0021](../decisions/0021-static-relay-roster.md)) |
| **Failure handling** | It cannot fail at run time. A *misconfigured* roster is its failure mode: peers refuse a relay with a different fingerprint (`roster_mismatch`), and `status` shows it, so a wrong roster is loud, not silent |

### 3.16 Relay lifecycle and boot epoch

| | |
|---|---|
| **Responsibility** | Give each relay process an incarnation (a random 64-bit boot epoch) and a state, `SYNCING` then `READY`; run the startup pull |
| **Placement** | Each relay process (`linkchat/native/relay.py`) |
| **Inputs → outputs** | Process start → epoch and state; pull answers → refilled store; the state → what the server accepts |
| **State owned** | The epoch, the state, and the startup pull's progress |
| **Dependencies** | The transport and every roster peer (for the pull); the mailbox store |
| **Protocol** | `pull`, paged, to every roster peer; the epoch is stamped on every reply |
| **How it decides** | `READY` when every roster peer has answered or failed, or after 5 s, whichever is first. A new process always takes a new epoch |
| **Why this design** | Without epochs, a relay restarted faster than failure detection would still count as a holder while empty. That gap was found by the council ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) |
| **Failure handling** | Its own failure is the process failing; the next start is a new epoch. Peers failing during the pull: they are skipped, the deadline bounds the wait, and anti-entropy fills the rest later. It never exits for lack of peers |

### 3.17 Bundle store (prekey bundles on relays)

| | |
|---|---|
| **Responsibility** | Keep every user's signed prekey bundle, so that someone can start a session with a user who is offline |
| **Placement** | Each relay process, in memory |
| **Inputs → outputs** | `publish_prekeys` and anti-entropy pushes → stored bundles; `get_prekeys` → one bundle or nothing |
| **State owned** | One bundle per user, on every relay; kept indefinitely (a stated limit: it is public key material, not a message) |
| **Dependencies** | The bundle check (`check_published_bundle`) |
| **Protocol** | `publish_prekeys` and `get_prekeys` from clients; bundles inside `pull`, `digest` and `push` between relays |
| **How it decides** | It accepts a bundle only if its identity key hashes to the user id (so no relay or outsider can substitute one). On merge, it keeps the one it has and adds those it lacks (no rotation, [ADR-0015](../decisions/0015-how-the-cryptography-is-used.md)) |
| **Why this design** | One small bundle per user is cheap to hold everywhere, and spreading them means a restarted relay can serve them without waiting for owners to republish |
| **Failure handling** | Lost with the process; refilled by the startup pull and anti-entropy, and by owners republishing every 60 s. A client that finds no reachable relay with the bundle answers `409` |

### 3.18 TLS contexts (built in step S2b)

| | |
|---|---|
| **Responsibility** | Authenticate relays to each other and to clients |
| **Placement** | Every process (`linkchat/native/tls.py`), used by the transport and the server |
| **Inputs → outputs** | Certificate files → SSL contexts; a handshake → a verified peer name |
| **State owned** | Its own key and certificate, and the cluster CA certificate, mounted read-only; the CA *key* never enters a container |
| **Dependencies** | The stdlib `ssl` module; the host's certificate script |
| **Protocol** | TLS: mutual between relays, server-authenticated from clients |
| **How it decides** | Peer operations require a client certificate whose name is in the roster; a client accepts a relay only if the certificate's name is the roster name it dialled |
| **Why this design** | It is what stops an outsider from pushing tombstones (deleting mail) or answering `store` in a relay's place (faking `sent`), with no hand-written cryptography ([ADR-0027](../decisions/0027-mutual-tls-between-relays.md)) |
| **Failure handling** | Missing or invalid certificates mean the relay refuses to start: a node failure, which is tolerated. **If S2b is cut**, this component does not exist, and the system runs plain TCP on an isolated network with phase 1's threat model stated |

---

## 4. End-to-end operation: a message to someone who is offline

**The request:** Alice sends "hola" to Bob while Bob's container is stopped.
Bob starts later and reads it. This is the request the relay tier exists for.

**Setup, for concreteness:**
- Seven relays `r0` to `r6` (`linkchat-relay-0` … `-6`).
- Bob's inbox from Alice is mailbox `m = BLAKE2b("linkchat-mailbox\0" ‖ alice ‖ "\0" ‖ bob)`.
- Suppose rendezvous hashing gives `m` the preference list
  `[r4, r1, r6, r0, r2, r5, r3]`, so the primaries are `r4, r1, r6`. These
  names are illustrative; the real order is whatever the hash gives.

| # | Where | Messages | Decision | State change |
|---|---|---|---|---|
| 1 | Browser → Alice's client | `POST /api/conversations/bob/messages {"text":"hola"}` | Bob is a contact; a session with Bob exists, or (first message) the client fetches Bob's bundle with `get_prekeys` from every relay and keeps the first one whose identity key hashes to Bob's UserId | — |
| 2 | Alice's client | — | Advance the ratchet; pad the plaintext to 3 904 bytes; encrypt to a 4 090-byte envelope; `envelope_id = BLAKE2b(envelope)`; payload carries the vector clock and the predecessor id | **One SQLite transaction:** history row (`pending`), outbox row, new ratchet state. Reply `201 {envelope_id, state:"pending"}` |
| 3 | Alice's client → relays | Three `store` frames at once to `r4`, `r1`, `r6`, each on its own connection: `{v:1, op:"store", id:n, from:"client", body:{mailbox:m, envelope_id, envelope, expires_at: now+7d}}` | `preference_list(m, roster)` gives the order; each call has a 5 s timeout | — |
| 4 | Each of `r4`, `r1`, `r6` | Reply `{v:1, id:n, epoch:…, ok:true, body:"stored"}` | The store checks, in order: the id is `BLAKE2b(envelope)`? yes. Tombstone? no. `expires_at` past or beyond the cap? no. Already present? no. Quotas? fine | The record is in memory, with an entry in the expiry heap; any parked `wait` on `m` wakes |
| 5 | Alice's client | WebSocket event `{kind:"state", envelope_id}` | Three **distinct** relays confirmed, so `sent` | Outbox row removed; history row `sent` (one transaction). The UI shows the tick |
| 6 | Relays, in the background | Probes every second; anti-entropy every 2 s: `r4` sends `digest {m: h}` to `r1` and `r6` | Each relay's target set for `m` is `{r4, r1, r6}`, and the digests are equal | No change: three copies, already home |
| 7 | Bob's client starts | `publish_prekeys` to every relay (and every 60 s); then `fetch m` to **all seven** relays at once | Read every reachable relay | — |
| 8 | Relays → Bob | `r4`, `r1`, `r6` return the record; the others return nothing | — | — |
| 9 | Bob's client | — | Drop any copy whose `id != BLAKE2b(envelope)`, then merge by id; not in the seen-set; the X3DH header opens or reuses the session; decrypt; the vector clock says it is next in order | **One SQLite transaction:** history row, seen-set entry, ratchet state. WebSocket event to Bob's UI: Bob sees "hola" |
| 10 | Bob's client → relays | `ack {mailbox:m, ids:[id], credential}` to every relay that answered. The credential (129 bytes) is a version byte, Alice's user id, Bob's public key, and Bob's Ed25519 signature over `"linkchat-ack\0" ‖ m ‖ the sorted ids` | Each relay checks that the key hashes to the signer, that `mailbox_for(alice, signer) == m`, and the signature | `r4`, `r1`, `r6`: record → tombstone. The other relays: tombstone only, so a late copy is refused everywhere |
| 11 | Bob's client | `wait {mailbox:m, known:digest}` on its target set `{r4, r1, r6}`, where `known` is a digest of the ids each relay just returned | Each relay returns at once only if it holds ids outside `known`; otherwise it parks until a new store or 25 s | — |
| 12 | Relays, later | — | After 7 days and 5 minutes the tombstones expire | Nothing about the message remains on any relay |

Alice's message stays `sent`: there are no read receipts. Note what the relays
learned along the way: at step 10, from the credential, both user ids of `m`.
That is a stated metadata limit (§1.4, §6 Security).

---

## 5. Two failures and recovery

### 5.1 Why every pair of components is covered

**The components that can fail independently:**
- 7 relay processes and 7 relay containers (nodes);
- each relay's background loops;
- 2 client processes and 2 client containers.

The Docker host, its network and its DNS are outside the fault model: losing
them loses everything at once, under any design.

**How §3's eighteen components map onto those failure units.** A pair of
components fails independently only if they sit in different failure units.
So every pair of components reduces to a pair of failure units:

| Failure unit | Components that fail with it |
|---|---|
| A client process (or its container) | 3.1 API and UI, 3.2 secure channel, 3.3 outbox, 3.4 receiver, the client side of 3.6, and 3.15 and 3.18 as used by the client. 3.5, the history, is *on disk* and survives the process: only losing the volume loses it, which is excluded |
| A relay process (or its container) | 3.6 to 3.11, 3.15 to 3.18 as used by the relay, and 3.13 when enabled |
| A background loop inside a relay | Part of 3.9, 3.10 or 3.11; supervised, and escalates to its relay process (G4) |
| Outside the fault model | 3.12, Docker infrastructure |
| Not running components | 3.14, the host scripts. Nothing at run time depends on them |

So "every pair of components" is "every pair of failure units". The groups
below cover all of those pairs.

**Grouping pairs that behave alike, and why the grouping is sound:**

| Group | Pairs in it | Why they behave alike | Why the design covers them |
|---|---|---|---|
| **G1: two relays** | Process + process, node + node, process + node, in any positions on any preference list | For the data, a relay process failure and a relay node failure have the same effect: its memory is gone, and if it returns, it returns empty with a new boot epoch. The only difference is *whether* it returns quickly, and correctness never assumes it does | **Durability:** a `sent` record had three holders; the rank argument (§5.2) shows no relay's own action removes a copy unless three relays above it hold it, so two failures leave at least one. **Visibility:** the reader asks every reachable relay, so it finds the survivor. **Availability:** five relays remain, so writes still find three. **Repair:** anti-entropy re-creates three copies within seconds |
| **G2: a relay and a client** | Sender or recipient, process or container, with any relay | They share no state. The client's durability is its SQLite; the relay's is the other two copies. Each failure is handled by its own mechanism, unchanged by the other | The outbox row exists before the first store, so a killed sender resumes, and idempotent stores absorb duplicates. A recipient killed between commit and ack refetches, and its seen-set discards the copy. The relay side is G1 with one failure |
| **G3: two clients** | Alice and Bob, processes or containers | Neither holds the other's state | In-flight mail waits on the relays (within the TTL); each history is on its own volume |
| **G4: a background loop and anything** | A relay's probe, anti-entropy or sweep loop, plus any other component | A loop is restarted by its supervisor. After 10 consecutive failures the process exits, which is a relay process failure | Reduces to G1 or G2 |
| **G5: two failures in one failure domain** | A relay's process and its own container | Counted as one component: they fail together | Within G1 |

**Partitions** are not a component failure, but phase 2 must survive them
too. The hardest combination, two relays dead and then a 3/2 split of the
five survivors, is a scenario of its own (`two-down-then-split`). The 3-side
keeps sending and reaching `sent`. The 2-side keeps its messages `pending`
but deposited and readable there. After the heal, both sides converge on
three copies, with acknowledgements applied.

### 5.2 Why the drop rule never loses a copy: the rank argument

A relay always counts itself as reachable, so a relay that is not in its own
target set has all three of its targets **ranked above it** on the
preference list. The roster is static, so that ranking is the same everywhere.

Take the highest-ranked relay whose last action on a record was a drop. When
it dropped, three relays above it had confirmed holding the record. None of
them can have dropped it since, or one of them would be a higher-ranked last
dropper. So they still hold it, unless they failed, and each failure removes
at most one holder.

Two consequences:
- No cycle of relays can drop by relying on each other.
- The first-ranked holder never drops.

This holds with stale or inconsistent views, and under any partition (SDD §10.1).

### 5.3 The representative pair, traced: two primaries of Bob's mailbox fail at once

The same request as §4. **At the moment Alice presses send, `r4`'s container
is killed (`docker kill`) and `r1`'s relay process is killed
(`docker exec … kill -9`), in one command**: a node and a process, both
primaries of `m`. Bob is offline. The restart policy is on for `r1`.

| t | What happens | What the client observes |
|---|---|---|
| 0 s | Alice's client stores to `r4`, `r1`, `r6`. `r6` replies `stored`. `r4`'s container is gone. The connect fails fast if its name stops resolving, or, if Docker's DNS forwards the unknown name upstream, it fails at the 5 s timeout. `r1`'s container is exiting, so the connection is refused. Both are `RelayUnreachable` | Alice sees `pending` |
| ~0–5 s | `send_to_three` falls through the list to the next untried relays, `r0` and `r2`, which reply `stored` | Three distinct confirmations (`r6`, `r0`, `r2`): **`sent`**, under a second later when the failures are fast, or about 5 s later when a call waits for its timeout |
| ~1–2 s | Docker restarts `r1`'s container: its process exited with an error, and it had run for more than the 10 s the policy requires. `r1` starts **empty, with a new boot epoch**, `SYNCING`, and pulls from every roster peer. It receives `m`'s records from `r6`, `r0` and `r2`, because the pull returns everything for the mailboxes `r1` is a primary of, stand-in copies included. `READY` within 5 s | `r1` shows `syncing`, then `ready` |
| ≤ 3 s | Every prober misses `r4` three times: unreachable. `r1` came back **faster than detection**, so it may never be marked unreachable. Its peers instead see the **changed epoch** in its probe replies. They void every confirmation from its old incarnation and run an anti-entropy sweep with it at once. This is the case boot epochs exist for: without them, `r1` would still count as a holder while empty | The relay view shows `r4` `unreachable` |
| ≤ 3 s | For `m`, every view's target set is now the first three reachable relays: `{r1, r6, r0}`. Any **older** record of `m` that was only on `r4`, `r1` and `r6` is pushed by `r6` to `r1` and `r0`. `r2` is not a target and keeps its copy until the drop rule allows otherwise | `status` shows `under_replicated` rising, then back to 0 within seconds: three copies again |
| ~15–30 s | `r2` collects confirmations from `r1` (its new epoch) and `r0` in the immediate sweep, because both entered its target set. `r6` neither entered it nor changed epoch, so `r6`'s confirmation arrives on its round-robin turn, up to about 12 s later. Once all three fall within the 15 s window, and the set has been stable for 10 s, `r2` drops its copy, without a tombstone. If `r1` had missed three probes after all, the stability timer would restart, adding about 10 s | Copies are back on the preference list's first reachable relays |
| later | `r4` stays down, because nobody restarts a manually killed container. If the operator starts it, it is a new epoch and refills the same way, and the target set returns to the primaries `{r4, r1, r6}`. Then `r0` drops by the same rule | — |
| Bob online | Bob fetches from every reachable relay; `r1`, `r6` and `r0` (and `r2`, if it has not dropped yet) return the record. Merged once, decrypted, committed, acknowledged to every relay that answered | **Bob sees "hola" once, in order.** Alice still sees `sent` |

With the restart policy **off**, `r1` stays down like `r4`. Both become
unreachable within 3 s, and the target set for `m` becomes `{r6, r0, r2}`:
exactly the relays Alice's client already wrote to. Older records are pushed
from `r6` to `r0` and `r2`, and Bob reads from them. Correctness never waited
for a restart.

### 5.4 How we verify that the promise holds

| Evidence | What it checks |
|---|---|
| **Container scenarios** (`scripts/native/scenario.sh`): `two-nodes`, `two-processes`, `one-of-each`, `restart-fast`, `send-while-down`, `recipient-offline`, `client-mid-send`, `minority-partition`, `symmetric-partition`, `heal-and-reconcile`, `two-down-then-split`, `churn-same-names` (F18), and `churn-new-relay` (F18) if the two-roster transition is built. Also `overload` (F16, F17), `unauthorized` (F20, with TLS) and `mailbox-spam` (nothing lost; delivery resumes if X3 is built) | Each kills or partitions in one command. It then asserts: every message reached `sent` (or stayed `pending` exactly where the contract says); both histories match message by message (same ids, same order, no duplicates); after repair, `under_replicated` is 0 on every relay; after the recipient's ack, records are 0 and tombstones are present on every reachable relay |
| **Seeded fuzz** (`tests/test_fuzz_partitions.py`) | Thousands of sends with random pairs of failures, Jepsen-shaped partitions (halves, isolated node, bridge, ring of majorities) and heals. Every `sent` message is delivered exactly once after the final heal, and no drop ever takes a record below three holders |
| **Hardening tests** | Junk stored under a real id is refused, and a reader given junk and real copies delivers the real one. Self-signed acks for 10 000 made-up ids leave at most 2 000 tombstones. An unreadable envelope does not make the receive loop spin. These cover three latent phase 1 bugs found by the second review (SDD §7.14) |
| **The planted-bug check** | The drop rule is temporarily weakened to drop after one confirmation; the fuzz must fail. A harness that cannot fail proves nothing |
| **Logs and status** | JSON-lines events (`probe.unreachable`, `probe.epoch_changed`, `ae.push`, `ae.drop`, `sync.done`) give the timeline of each scenario; `status` gives the counts. Every run's log is committed under `docs/experiments/runs/` |
| **Measurements** (S7) | Detection time, repair time, convergence after a heal, and send latency p50, p95 and p99, recorded as an experiment against the Ray baseline |

**What is not covered, stated:**
- three or more simultaneous relay failures;
- a second pair of failures inside one repair window;
- a three-way split of the survivors after two failures;
- loss of the Docker host or network;
- a malicious member relay forging tombstones (closed if signed tombstones,
  candidate X2, are built);
- churn that brings in a *new* relay identity while mail is in flight (closed
  if the two-roster transition, candidate X1, is built). Churn under the same
  names is covered;
- an outsider who knows two user ids filling their mailbox to its quota, which
  delays delivery without losing anything. Candidate X3 lets the recipient
  delete the junk; secret-derived mailbox ids would prevent it, and are not
  built;
- a relay that confirms a store and does not keep the record. That is
  Byzantine behaviour, outside the honest-but-curious model. Storage audits
  would detect it and are not built; three copies absorb up to two such
  relays.

---

## 6. The required architectural decisions

Each of the methodology's questions, answered. Where a mechanism is omitted,
the reason is given.

| Decision | Our answer | Where |
|---|---|---|
| **Communication** | asyncio TCP on port 7400; 4-byte length prefix; msgpack request and response maps; one request per connection; a timeout on every call. Users reach their own client over HTTP/WebSocket. TLS (mutual between relays, server-auth from clients) once S2b lands | §3.6, [ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md), [0027](../decisions/0027-mutual-tls-between-relays.md) |
| **Identity** | *Users:* UserId = BLAKE2b-256 of their Ed25519 key (self-certifying). *Relays:* the container name (identity) plus a random boot epoch per process start (incarnation). *Objects:* a mailbox id derived from the two UserIds; a record's id = BLAKE2b of its ciphertext, **verified by every relay on every write path and by the reader before merging**, so an id cannot be attached to other bytes. *Operations:* a request id per connection (matching only); deduplication uses the content id, never the request id | §3.2, §3.8, [ADR-0007](../decisions/0007-mailbox-identifiers.md), [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md) |
| **Discovery/bootstrap** | Every process is configured with the roster of relay names (`LINKCHAT_RELAYS`). Names are resolved through Docker DNS on every connect. A relay finds its peers by probing them; a client by calling them. No rendezvous node | [ADR-0021](../decisions/0021-static-relay-roster.md) |
| **Membership** | *Who exists:* the static roster, identical everywhere, checked by a fingerprint in every probe. *Who is reachable:* each relay's local view from probing. Changing the roster with mail in flight needs the two-roster transition: every relay first learns the next roster, then each switches; one relay restarted at a time, with convergence between restarts. It is a candidate decided at S0 (X1); without it, a roster change requires draining the tier. Churn under the same names, relays killed and replaced, is always supported | [ADR-0021](../decisions/0021-static-relay-roster.md), [0022](../decisions/0022-all-to-all-reachability-probing.md) |
| **State ownership** | **The clients are authoritative** for everything permanent: identity, keys, sessions, contacts, outbox, seen-set, history. The sender's outbox is authoritative for a message until it is `sent`, and the recipient's history after it is received. **No relay is authoritative for anything**: relays hold replicas of in-flight ciphertext. Which relays should hold a record is computed by every process from the roster and its own reachability, with no owner | §3.5, §3.8 |
| **Durability** | `sent` is acknowledged only after three distinct relays confirmed holding the record in memory, which survives any two failures. It is *not* durable against every relay losing power at once (stated). The client's history and outbox are durable on disk (WAL, `synchronous=FULL`) before the API replies | §1.4, [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) |
| **Replication** | Envelope records and tombstones: three copies, on the first three reachable relays of the mailbox's preference list, to survive two failures. Prekey bundles: on every relay (one per user, small). **Not replicated:** history, keys and sessions, which live only on the user's device by design (R7, R9) | [ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md), [0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md) |
| **Consistency** | Per conversation, both clients show the **same causal order** (vector clock, predecessor, deterministic tie-break), each message **exactly once**. Delivery is **eventual within the TTL**. A message may be shown with an `after_gap` marker. During a partition a reader sees only what its side holds. No global or real-time order is promised, and none is needed: the only shared state is a set of immutable records | §3.5, contract §4 |
| **Retries** | Every operation is safe to repeat. `store` is idempotent on the content id (present or tombstoned both answer success); `ack` is idempotent and replays are harmless; `fetch` and `wait` only read; `pull`, `push` and `digest` are idempotent. Duplicates are detected at the relay (content id, tombstones) and at the client (the persistent seen-set with a unique index). The outbox retries with backoff and full jitter, from 0.5 s to 30 s | [ADR-0006](../decisions/0006-message-ttl-and-expiry.md), [0008](../decisions/0008-relay-interface-and-envelope-format.md) |
| **Failure detection** | Each relay probes every other relay every second. 3 misses → unreachable; 2 hits → reachable; a changed epoch → restarted. Views are local and never gossiped. **Effect:** they decide target sets (where writes and repairs go) and trigger immediate repair. **No safety decision rests on a verdict**: writes count confirmations, reads ask everyone, and drops need three epoch-tagged confirmations. Clients use per-call timeouts plus a 3-second quarantine | [ADR-0022](../decisions/0022-all-to-all-reachability-probing.md) |
| **Partition policy** | **AP.** Every side with at least three reachable relays keeps accepting writes, and both sides merge by set union after the heal. This is safe because records are immutable and content-named, so sides can only hold different sets, never different versions. The one conflicting operation, deletion, is resolved by tombstones always winning. There is no "authoritative work" that needs one side: a deletion's authority is the recipient's signature, valid on either side | [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) |
| **Recovery** | A returning relay is a new incarnation (new epoch), empty and `SYNCING`. It pulls its share from every peer within 5 s and never exits for lack of peers. Peers see its new epoch, void old confirmations, and push to it. A returning client resumes its outbox and refetches unacknowledged mail | [ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md), [0024](../decisions/0024-repair-converges-to-the-target-set.md) |
| **Reconciliation** | Per-mailbox digest anti-entropy: each relay exchanges one hash per shared mailbox with each peer in turn, every 2 s and at once on any reachability change. It pushes what the other lacks, applies tombstones first, and drops non-target copies only by the three-confirmation rule | [ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md) |
| **Scheduling** | **Omitted, because unnecessary.** There are no jobs or tasks to place. Each container runs exactly one relay or one client, chosen by the operator when starting it. Placing *data* is a pure function every process computes (rendezvous hashing over the roster), so no component ever decides where work runs. Ray's scheduler and its custom resource did this placement in phase 1, and the native design needs no equivalent | §2.2 |
| **Backpressure** | Quotas: 1 000 records per mailbox and 50 000 per relay, refused with `MailboxFull`, so the message stays `pending` (delay, not loss). One semaphore per work class bounds concurrent work (256, 1 000, 16, 16). Frames are capped at 1 MiB and bulk transfers chunked at 128 records. The outbox backs off with jitter. Anti-entropy talks to one peer per tick. Probes are bounded to one per peer per second. `expires_at` is capped, so no record can be made to live longer than the TTL. **Tombstones are capped** at 2 000 per mailbox and 100 000 per relay, oldest evicted first; the client's seen-set keeps display exactly-once. **`wait` returns only on new mail**, and the receiver backs off after an empty round, so an unreadable envelope cannot make a client spin | §3.7, §3.8 |
| **Observability** | JSON-lines logs with stable event names and no mailbox ids. `status`: state, epoch, roster fingerprint, reachability, counts, `under_replicated`, and each loop's last success. `linkchat inspect` and `status.sh`. The UI's relay view. Scenario run logs committed under `docs/experiments/runs/` | [ADR-0028](../decisions/0028-structured-logs-and-inspection.md) |
| **Security** | *Users:* end-to-end encryption (X3DH and the Double Ratchet); relays never hold keys. *Who may delete mail:* only the recipient, by an Ed25519 signature that relays check against the self-certifying UserId. *Who is a relay:* only holders of a cluster-CA certificate whose name is in the roster (mutual TLS, S2b); clients check a relay's certificate. *Trusted to:* relays are trusted to store and forget, not to read. **Stated limits:** <ul><li>a malicious member relay could forge tombstones, because they travel between relays without the ack signature (signed tombstones, X2, would close this);</li><li>`store` is unauthenticated, so that senders stay anonymous to relays, which lets an outsider who knows two user ids fill that mailbox's quota and delay delivery (X3 lets the recipient delete the junk);</li><li>a relay is not audited for actually keeping what it confirms, which is unnecessary under the honest-but-curious model;</li><li>**metadata:** a relay that receives an acknowledgement learns both user ids of that mailbox from the credential, and the first envelopes of a session carry the sender's identity key. Content stays hidden; who talks to whom does not</li></ul> | [ADR-0018](../decisions/0018-signed-acknowledgements.md), [0027](../decisions/0027-mutual-tls-between-relays.md) |

---

## 7. Decision table

In the methodology's format. Each row links its ADR, where the alternatives
are compared with sources ([`../research/08-native-runtime-options.md`](../research/08-native-runtime-options.md)).

| Requirement | Ray phase 1 | Native candidates | Selected design | Reason / trade-off |
|---|---|---|---|---|
| communication | actor method calls | asyncio TCP + msgpack / HTTP+JSON / gRPC / UDP + TCP | **asyncio TCP, length-prefixed msgpack, one request per connection** ([0023](../decisions/0023-asyncio-tcp-wire-protocol.md)) | No stale connection survives a partition; gRPC's retries and balancing would be delegated decisions. Costs a handshake per call |
| discovery | runtime (head GCS) | static / registry / gossip / DHT | **static roster of names, resolved by Docker DNS per connect** ([0021](../decisions/0021-static-relay-roster.md)) | A registry is a single point of failure; gossip lets the sides of a partition disagree about placement. No live joins |
| membership | runtime (node table) | static roster / gossiped roster with eviction / placement over the alive members | **static roster + local reachability view** ([0021](../decisions/0021-static-relay-roster.md)) | One ranking everywhere, which the rank argument needs (Dynamo §4.8.1). Changing the roster with mail in flight needs the two-roster transition (candidate X1) |
| failure detection | runtime health check (~31 s) | SWIM / all-to-all probing / gossiped heartbeats / phi accrual | **all-to-all probing, 3 misses, local views** ([0022](../decisions/0022-all-to-all-reachability-probing.md)) | Each node's own reachability is what placement needs (Dynamo §4.8.3); heals by itself. O(N²) at 7 relays is 42 probes a second |
| state | actor memory, restarted empty | local disk / primary / replicated log / CRDT | **clients authoritative on local disk; relays hold an in-memory replicated set of immutable records** | A set of immutable, content-named records merges by union, so it behaves as a grow-only set with tombstones, and no log, primary or consensus is needed. Relays keep nothing on disk (R9) |
| replication | three copies, fixed ring, stand-ins | strict quorum / sloppy quorum / majority 3-of-5 / flooding | **sloppy quorum of three distinct relays** ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) | Available on every side with three relays. No `sent` on a smaller side |
| durability | three copies in memory | disk / more copies / majority | **`sent` = three relays in memory; history on client disk** | Survives any two failures, which is the requirement; not a power loss of every relay (stated) |
| retry | runtime policy (`max_task_retries`) | idempotency / dedup / no retry | **idempotency + dedup + outbox backoff** | Every operation keyed by content; duplicates absorbed at the relay and the client |
| failover | runtime (restart on a spare node) | restart / election / reroute | **reroute** to the next reachable relay on the preference list, plus **re-replication** by anti-entropy; restart optional and never relied on ([0024](../decisions/0024-repair-converges-to-the-target-set.md), [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) | No leader means no election. A restarted relay is a new empty incarnation |
| partition policy | not tolerated | CP majority / AP union merge / read-only minority | **AP, union merge, tombstones win** ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) | Immutable records cannot conflict. Cross-side delivery waits for the heal |
| reconciliation | resync + hinted handoff; digests deferred | handoff only / per-mailbox digests / Merkle trees / Scuttlebutt / full push-pull | **per-mailbox digests, convergence onto the target set, three-confirmation drop** ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) | One rule, provably never below three copies. More traffic than handoff |
| recovery | Ray restart + resync | resync / push-on-join / checkpoint | **boot epoch + bounded startup pull + push by peers** ([0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) | A checkpoint store would be the archive R9 forbids. The epoch catches restarts faster than detection |
| scheduling | runtime (custom resource) | scheduler / static placement | **none needed**: one process per container, data placed by hashing | Nothing to schedule |
| backpressure | concurrency groups, quotas | quotas / semaphores / rate limits / backoff | **quotas + per-class semaphores + frame cap + chunking + jittered backoff** | Overload delays messages, never loses them |
| observability | dashboard, state CLI | stdlib JSON logs / structlog / OpenTelemetry | **stdlib JSON lines, `status`, `inspect`** ([0028](../decisions/0028-structured-logs-and-inspection.md)) | No collector to run; mailbox ids never logged (R9) |
| security | none enabled | network isolation / shared-key HMAC / mutual TLS / signed per-node identities | **signed acks; content ids verified at every relay; mutual TLS between relays and server-auth TLS from clients if S2b is built** (plain TCP on an isolated network otherwise) ([0027](../decisions/0027-mutual-tls-between-relays.md)) | With TLS, outsiders cannot delete mail or fake `sent`. Member relays are still trusted with tombstones, and relays learn who talks to whom |
| fault injection | kill scripts | Docker networks / iptables + netem / our transport | **our transport for tests, Docker networks for graded partitions** ([0029](../decisions/0029-fault-injection-transport-and-docker-networks.md)) | netem is absent from the WSL2 5.15 kernel; delay and loss come from our own code, said plainly |
| keeping Ray comparable | — | optional extra / branch / tag | **tag `3887ae9` as `phase-1-submission`, delete Ray from `main`, measure it from the tag** ([0031](../decisions/0031-retire-the-ray-runtime.md)) | One runtime on `main`; the baseline stays reproducible |

---

## 8. To complete at S8 (as built)

- State which of the candidate additions were built: X1 (two-roster
  transition), X2 (signed tombstones), X3 (recipient deletes junk). Update the
  membership and security rows of §6, and the limits in §5.4, to match.
- State whether TLS (S2b) was built, and remove whichever of "with TLS" or
  "plain TCP" no longer applies in §2.1, §3.18, §6 and §7.

- Replace "S2b" conditionals with what was built.
- Insert the measured detection time, repair time, heal convergence, startup
  time, memory per relay and latency percentiles, next to the Ray baseline.
- Link each scenario's committed run log.
- Record which items of the cut list were taken.
- Reconcile any parameter changed in tuning.
