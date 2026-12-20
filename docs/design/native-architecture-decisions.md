# Phase 2 architecture decisions (native, no Ray)

**Required by:** the examiners' methodology, *Phase 2 — Native distributed-system design*: the explicit architectural decisions, the compact decision table, the common baseline, and the P08 design questions.
**Work plan:** [`../planning/phase-2-work-plan.md`](../planning/phase-2-work-plan.md)

This document is the index of the phase 2 design. Every row points to the ADR
that argues it. Both authors read it and change what they disagree with before
building on it: the design is graded (architecture and justification, 10%) and
each author must defend all of it alone.

---

## 1. Language: Python, and why that is allowed

The methodology says the native implementation "should normally use Go", and
that another language needs a reason from the project's domain. Ours, recorded
in [ADR-0019](../decisions/0019-python-for-every-phase.md):

1. **The cryptography.** X3DH and the Double Ratchet come from maintained
   Python libraries ([ADR-0009](../decisions/0009-adopt-a-cryptography-library.md)).
   A Go rewrite would mean writing the ratchet ourselves or adopting different
   libraries, which is the risk ADR-0009 retired.
2. **The application core carries over.** `linkchat.core` (about 2 000
   statements: crypto, mailbox store, replication, repair, ordering, history)
   never imported Ray ([ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md)),
   so phase 2 replaces one runtime package.
3. **It hides nothing.** The native runtime uses `asyncio` streams from the
   standard library: our own framing, membership, failure detection, retries
   and supervision. No framework makes a distributed decision for us (§6).

The architecture report repeats points 1 to 3 in one paragraph.

## 2. Topology

| Element | How many | Runs | Talks to |
|---|---|---|---|
| Relay node | `LINKCHAT_RELAYS`, default **5** | One container, one Python process: the relay server and its background loops | Every other relay (membership, repair) and clients (mail) |
| Client node | One per user | One container: the client, its SQLite history and the web UI | Any relay, never another client |
| Head node | **None** | — | — |

Five relays because a record needs three copies to survive two failures and
two more relays keep writes at three copies while two are down
([ADR-0005](../decisions/0005-three-copies-before-sent.md)). Seven relays make
a partition demonstration richer, because a 4 | 3 split lets both sides
confirm `sent`; the count is a parameter, not a constant.

Losing a node loses its one process, so in this topology "two processes" and
"two nodes" are the same failure for relays. That is stated, not hidden: the
report's two-failure section groups those pairs.

## 3. The decision table

Columns as the methodology asks. One row per architectural decision it lists.

| Requirement | Ray phase 1 | Native candidates | Selected design | Reason / trade-off |
|---|---|---|---|---|
| **Communication** | Actor method calls, Ray serialization | gRPC; HTTP+JSON; asyncio TCP with our own framing | **asyncio TCP, 4-byte length prefix, msgpack request/response with ids** ([ADR-0022](../decisions/0022-native-transport-and-wire-protocol.md)) | Smallest thing we fully control. gRPC would hide connection management and retries. Cost: we write reconnection and timeouts |
| **Identity** | User id = hash of Ed25519 key; relays named by Ray actor names | Unchanged for users; relays by name, address or key | **Users unchanged. Relays named `relay-N` plus an incarnation number** ([ADR-0021](../decisions/0021-membership-and-placement.md)) | The name is what placement hashes; the incarnation tells a restarted relay from a rumour about its earlier life |
| **Discovery / bootstrap** | Join through the head's address (GCS) | Multicast; seed list plus gossip; a directory service | **Seed list (`LINKCHAT_SEEDS`, at least three) plus push-pull gossip; any known member acts as a seed** (ADR-0021) | No rendezvous to lose. Multicast depends on the Docker backend. A directory service would be the head again |
| **Membership** | Fixed set of five actor names, kept alive by Ray | Live set from the failure detector; explicit set; consensus-managed set | **Explicit set: a relay joins itself, leaves only by an operator's `decommission`. Gossiped as a CRDT** (ADR-0021) | Placement must not change when a relay is merely silent, or every false suspicion and every partition moves data. Cost: permanent removal is a manual step |
| **State ownership** | Rendezvous hashing over five fixed names | Same over the live set; same over the member set | **Rendezvous hashing over the member set; first three are primaries** (ADR-0021) | Both sides of a partition compute the same preference list, so writers and readers on one side meet on the same stand-ins |
| **Durability** | `sent` = three distinct relays hold it in memory | Same; disk on relays; majority quorum | **Unchanged: `sent` = three distinct relays confirmed. In memory** ([ADR-0020](../decisions/0020-availability-under-partition.md)) | Survives two failures. Disk on relays would push them toward the archive R9 forbids. Not promised: losing every holder at once |
| **Replication** | Write to three primaries, stand-ins with hints | Same; chain replication; consensus log | **Unchanged mechanism (`send_to_three`), preference list from the member set** (ADR-0020) | Records are immutable and content-addressed: no write conflicts to order, so no log or leader is needed |
| **Consistency** | Read three, merge; seen-set at the client | Linearizable (consensus); eventual (union merge) | **Eventual convergence of each mailbox as a set; exactly-once display at the client** (ADR-0020, [ADR-0023](../decisions/0023-anti-entropy-and-merge.md)) | The only state that conflicts is deletion, and a tombstone always wins. Ordering is the client's job (vector clock), as in phase 1 |
| **Retries** | `max_task_retries`, outbox | Retry in the transport; retry at the caller | **No retries in the transport. Callers retry: outbox, stand-in fall-through, repair loops. Every operation is idempotent (§4)** (ADR-0022) | One place per retry policy avoids retry amplification (F17). Duplicates are harmless by construction |
| **Failure detection** | GCS health checks (~30 s per node) | Heartbeats with timeout; SWIM; phi accrual | **SWIM-style: direct ping, two indirect pings, suspicion timeout, self-refutation by incarnation. Advisory only** (ADR-0021) | Correctness never depends on it: every call has its own timeout and falls through. A false positive costs one extra hinted copy |
| **Partition policy** | Not tolerated, by the examiners' leave | CP: minority refuses; AP: both sides continue | **AP. Both sides accept and deliver; `sent` still needs three distinct relays, so a side with fewer stays `pending`** (ADR-0020) | A messenger that refuses to send is worse than one that delivers late. Durability is never over-claimed |
| **Recovery** | Ray restarts the actor elsewhere; R6 resync | Automatic restart; operator restart; replacement relay | **The operator restarts a relay under its old name; it resyncs (R6) before serving. No automatic restarter** ([ADR-0024](../decisions/0024-relay-lifecycle.md)) | Reuses tested code. An automatic restarter is a supervisor that decides for us; the system works without the relay meanwhile |
| **Reconciliation** | Resync on restart, hinted handoff (R7) | Digest anti-entropy; Merkle trees; full exchange | **Periodic per-mailbox digest anti-entropy; merge as a two-phase set; misplaced records moved to their primaries** (ADR-0023) | After a partition, divergence is normal, not exceptional. Data per relay is small, so a flat digest suffices |
| **Scheduling** | Custom resource `relay_slot`, Ray places actors | — | **Not needed.** One relay per container, started by the scripts | There are no jobs to place. The only placement decision is which relays hold a mailbox, and that is the hash |
| **Backpressure** | Concurrency groups (four event loops) | Semaphores per class; bounded queues | **One event loop; a semaphore per class of work (`client`, `waiters`, `repair`); mailbox quotas (`MailboxFull`); a maximum frame size** (ADR-0022) | Same limits as phase 1 without the cross-thread wake-up bug Ray's groups caused |
| **Observability** | Ray dashboard, `status()` behind `/api/relays` | Metrics server; structured logs; status endpoint | **JSON-lines logs with stable ids; `status` extended with the membership view; `/api/relays` shows it** (§5) | The phase 3 campaign needs machine-readable evidence, not screenshots |
| **Security** | No node authentication (network isolation); signed acks | Mutual TLS; signed requests; shared cluster key | **Unchanged trust model: relays honest-but-curious on an isolated network. Acks signed, bundles self-certifying. Relay-to-relay unauthenticated, stated as a limit** (§5) | What a relay could abuse (deleting mail) is already signed. Signing gossip is the first thing to add if time allows |

## 4. Operations and their retry semantics

Every operation can be repeated. That is what lets the transport have no
retry logic of its own.

| Operation | Caller | Effect | Why a repeat is harmless |
|---|---|---|---|
| `store` | client, stand-in | Insert a record | Keyed by `envelope_id` (hash of the ciphertext); refused if tombstoned |
| `fetch` | client | Read a mailbox | Read-only |
| `ack` | client | Tombstone records | Tombstoning twice is one tombstone; signed by the reader (ADR-0018) |
| `wait_for_mail` | client | Park until mail arrives | Read-only; times out |
| `publish_prekeys` | client | Store the bundle | Same user, same bundle |
| `get_prekeys` | client | Read the bundle | Read-only |
| `members` | client, relay | Read the membership view | Read-only |
| `gossip` | relay | Exchange membership views | Merge is a CRDT join: idempotent, commutative |
| `digest`, `pull` | relay | Compare and copy a mailbox | Read-only, then idempotent `absorb` |
| `handoff` | relay | Give a record to its owner | `store` underneath; the giver drops its copy only after confirmation |
| `decommission` | operator | Remove a member for good | Removal is absorbing: removing twice is removing once |

## 5. Baseline items not covered by an ADR

**Observability.** Every process writes JSON lines to stdout with `ts`,
`node`, `incarnation`, `event` and, where they apply, `peer`, `mailbox_id` and
`envelope_id`. Mailbox and envelope ids are opaque hashes, so logging them
leaks nothing a relay does not already hold. The events that matter for
diagnosis: member state changes, store/ack/fetch outcomes, stand-in use,
handoff, anti-entropy rounds and their differences, rebalancing, sync
progress. `docker logs` is the collector; no log service is involved.

**Trust model.** Unchanged from phase 1 and stated rather than improved:
relays are curious, not malicious; they are reachable only on the cluster
network, and only client ports are published. What a curious relay can learn
is in the behavioural contract §5. What a host that joins the relay network
could do (gossip false state, decommission a member) is a declared limit; a
shared cluster key over gossip is the mitigation if time allows.

**Configurable deployment.** Every parameter is a `LINKCHAT_*` environment
variable with a default, documented in the README table: relay count, seeds,
ports, timeouts, SWIM period and suspicion timeout, anti-entropy period.

## 6. External dependencies, checked against the rule

The rule: nothing that "simplifies or hides a distributed operation your code
does not manage". Each runtime dependency, and why it is allowed:

| Dependency | Used for | Makes a distributed decision? |
|---|---|---|
| Python `asyncio` (stdlib) | Sockets, event loop, timeouts | No |
| `msgpack` | Serialization | No |
| `pynacl`, `cryptography`, `X3DH`, `DoubleRatchet` | Cryptography | No |
| `fastapi`, `uvicorn` | The client's local HTTP API for its own browser | No: one process, one user |
| `aiosqlite` | The client's local history | No: local storage |
| Docker | Containers and one user-defined network | No. Containers get **fixed IPs** on the network so that seeds need no name resolution; no restart policy, no Compose, no Swarm |
| `iptables`, `tc` (in the image) | Injecting partitions, delay and loss in tests | No: test tooling only |
| **Ray** | Nothing | Removed from the native build ([ADR-0025](../decisions/0025-removing-ray-from-the-native-build.md)) |

## 7. The P08 design questions

| Question | Answer |
|---|---|
| What state exists and which nodes own or replicate it? | Clients own identities and full histories. Relays hold mailbox records, tombstones and prekey bundles, temporarily. A mailbox's records live on its three primaries under the member set, or on stand-ins with hints. Membership is replicated on every relay. (ADR-0021) |
| When is an operation acknowledged? | A message is `sent` when three distinct relays have confirmed `store` (ADR-0020). An `ack` is best-effort per relay and spread by anti-entropy |
| Which operations are safe to retry and how are duplicates handled? | All of them (§4). Content-hash ids, idempotent store, tombstones, persistent client seen-set |
| How are members or endpoints discovered? | Seeds plus gossip for relays; clients pull `members` from any relay (ADR-0021) |
| What happens when one node fails? | Writes fall through to stand-ins with hints; reads skip it; the failure detector marks it suspect then dead; nothing moves. When it returns under its name it resyncs, then hints flow back (ADR-0024) |
| What happens during a partition and after it heals? | Both sides accept and deliver. A side with fewer than three relays cannot confirm `sent`. On heal, anti-entropy unions records and tombstones and outboxes complete pending sends (ADR-0020, ADR-0023) |
| Which guarantees are safety, which availability or performance goals? | Safety: no confirmed message lost under two failures; never displayed twice; same order on both sides; no relay reads plaintext; only the reader deletes. Availability: sending while some relays are reachable. Performance: delivery latency, time to converge after heal |
| What evidence will phase 3 use? | The JSON logs, `/api/relays` snapshots, the clients' SQLite histories (checked for completeness, order and duplicates) and the scenario scripts' pass/fail output |
