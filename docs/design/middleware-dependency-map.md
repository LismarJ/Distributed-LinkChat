# Middleware dependency map

**Describes:** phase 1
**Required by:** the examiners' methodology, *Required Phase 1 artifacts* item 4
**Answers the exit-gate questions:** "Which behaviour currently comes from my code?" and "Which behaviour currently comes from Ray?"

For every distributed requirement: what provides it in phase 1, the question
that removing Ray raises, and the answer that phase 2 gives. The methodology asks
for the first three columns. The design itself is in
[`ray-architecture.md`](ray-architecture.md).

---

## 1. Requirements Ray provides in phase 1

These are the rows where **Ray is load-bearing**. Phase 2 does every one of
them itself or does not need it, and together they are the answer to "what
did Ray have to do for this apparently simple application code to work?"

| Requirement | Phase 1 mechanism | Question for the native redesign | Phase 2's answer |
|---|---|---|---|
| **Nodes finding each other** | Every container runs `ray start --address=linkchat-head:6379`; the GCS on the head is the rendezvous | What replaces a single well-known rendezvous, and what happens when it is the thing that fails? | Nothing has to be found: every process carries the same fixed list of relays and addresses. No head, so no single rendezvous to lose ([ADR-0021](../decisions/0021-static-relay-roster.md)) |
| **Knowing who is alive** | GCS health checks. Measured: a dead *node* is noticed in ~30 s, a dead *worker* in ~1.3 s | How is suspicion produced, how fast, and what does a false positive cost? | Each relay probes all the others every second and marks one as unreachable after three failures. That is only its own view; a false positive costs an extra copy ([ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)) |
| **Remote calls** | Actor method calls (`handle.store.remote(...)`) | What protocol, framing and message types? | asyncio TCP with our own length-prefixed framing, one request per connection ([ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md)) |
| **Serialization** | Ray serializes our dataclasses across the boundary automatically | What is on the wire, exactly, and who versions it? | msgpack messages with a version number, checked when they arrive. The *envelope* keeps its binary layout (`core/crypto/wire.py`) |
| **Finding a relay by name** | Named, detached actors in a namespace; `ray.get_actor("relay-2")` | Without a name service, how does a client address a relay? | The same fixed list: a name gives its address locally ([ADR-0021](../decisions/0021-static-relay-roster.md)) |
| **Restarting a dead relay** | `max_restarts=-1`. Ray reruns the constructor, on a **spare node** if the original is gone (measured, three times) | Who notices, who decides where it restarts, and does a replacement even make sense? | Nobody of ours restarts it. A relay that is started again keeps its name, comes back empty and refills from the others, and a new number tells the others that it is empty ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) |
| **One relay per node** | Custom resource `relay_slot: 1`, `num_cpus=0` | Does this application need scheduling at all? | No. Placement is ours already (the ring); relays are started by hand, one per container |
| **Retrying a call across a restart** | `max_task_retries=2` | Which operations are safe to repeat, and how are duplicates detected? | All of them: `store` is idempotent on `envelope_id`, `ack` is idempotent and signed. Retry with backoff is ours, in the outbox |
| **Concurrency inside a relay** | Async actor with four concurrency groups (`client` 256, `waiters` 1000, `repair` 16, `report` 16) | What prevents one class of work starving another? | One event loop, and one limit on the calls that a relay serves at once ([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)). Each Ray group is its own event loop in its own thread (see §4) |
| **Cluster access control** | **None enabled.** Ray offers token authentication, but it is the default only from 2.61 and is not turned on for our 2.60.0 cluster; isolation comes from the user-defined Docker network | Who is trusted to do what, and how is it enforced? | TLS certificates between relays ([ADR-0027](../decisions/0027-mutual-tls-between-relays.md)). Client→relay authorization is ours in both phases ([ADR-0018](../decisions/0018-signed-acknowledgements.md)) |
| **Seeing node and actor placement** | Ray dashboard and `ray list nodes` / `ray list actors` | What evidence must the native design expose? | JSON logs, each relay's `status`, and an `inspect` command ([ADR-0028](../decisions/0028-structured-logs-and-inspection.md)) |
| **Bootstrapping the relay set** | `ray job submit` runs an idempotent script using `get_if_exists=True` | How does the system come up, and is it still idempotent? | One `docker run` per relay, in any order. There is nothing to create in advance |
| **The head node existing at all** | One head, never killed ([ADR-0012](../decisions/0012-head-node-policy.md)) | **This is phase 1's single point of failure.** What replaces it? | Nothing replaces it: phase 2 has no head |

## 2. Requirements that are ours

The methodology's exit gate asks which behaviour comes from our code. This is
that list for phase 1.

Nothing below depends on Ray, because no module under
`linkchat.core` imports Ray and the rule is enforced by a test that fails the
build ([ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md),
`tests/test_core_is_ray_free.py`).

| Requirement | Mechanism in phase 1 |
|---|---|
| Which relays hold a mailbox | Rendezvous hashing over the five relay names (`core/ring.py`) |
| Durable acknowledgement | Three distinct relays confirm before `sent` (`core/replication.py`, [ADR-0005](../decisions/0005-three-copies-before-sent.md)) |
| Covering an unreachable relay | Stand-ins down a fixed preference list, carrying a hint |
| Refilling a restarted relay | Pull from peers before serving (`core/repair.py`, R6) |
| Returning covered records | Hinted handoff, dropping our copy only after the primary confirms (R7) |
| Forgetting | Acknowledgement → tombstone; TTL sweeper; tombstones outlive records (`core/mailbox.py`) |
| Duplicate suppression | Content-hash `envelope_id`, idempotent store, persistent client seen-set |
| Ordering | Two-element vector clock, predecessor reference, hold-and-release with a gap marker (`core/client/ordering.py`) |
| Local history | SQLite, WAL, `synchronous=FULL`, unique index on `envelope_id` |
| Retry and backoff | The outbox, written before the first attempt and cleared on confirmation |
| Identity, sessions, encryption | X3DH + Double Ratchet ([ADR-0009](../decisions/0009-adopt-a-cryptography-library.md), [ADR-0015](../decisions/0015-how-the-cryptography-is-used.md)) |
| Authorization of `ack` | Ed25519 signature by the mailbox's reader ([ADR-0018](../decisions/0018-signed-acknowledgements.md)) |
| Application observability | `status()` counts (records, tombstones, mailboxes, hinted records, per-loop last-success time) surfaced at `GET /api/relays` |
| Background-loop supervision | Our own supervisor: counts failures, records the last good round, takes the process down after `MAX_LOOP_FAILURES` |

## 3. What the map says about the redesign

Counting the rows is itself a result:

- **13 requirements** are Ray's in phase 1. Phase 2 answers all 13.
- **14 requirements** are ours and do not depend on Ray. Phase 2 keeps most of
  them as they are, and changes the ones that partitions touch: repair, reading,
  and how a deletion is remembered.

So removing Ray is not a rewrite: it is a **transport, membership and
supervision** project under an interface that already exists (`core/ports.py`).
That is what [ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md) gives.

The three rows that are *design* changes and not ports:

1. **A dead relay.** Ray makes a replacement with the same name on a spare node.
   Phase 2 has nobody who does that, so the other relays copy the records of a dead
   relay among themselves, and a relay that comes back refills from them.
2. **The head node.** Phase 1 is allowed one component that does not fail. Phase 2
   is not, and it has none.
3. **Partitions.** Phase 1 treats a silent relay as dead, which is only safe
   because partitions are excluded. Phase 2 keeps both sides working and joins what
   each side has when the network heals. That is sound because envelopes never
   change and are named by their content
   ([ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)).

## 4. Failure semantics we observed rather than assumed

The methodology's exit gate asks this one separately, and it is the question
most easily answered with wishful thinking. Each of these was measured on a
real cluster; none was taken from Ray's documentation.

| What we assumed | What we observed |
|---|---|
| A killed relay's actor restarts somewhere with a free slot | **True**, and onto a *spare node* specifically — observed three times |
| Restart is fast | **False, for a node.** ~31 s for a killed container (30.7 / 31.1 / 31.1), versus ~1.3 s for a killed worker process. The gap is Ray's node health check, and it sets the demonstration's pacing |
| A caller sees a Ray exception when a relay is gone | **Not always.** Between the kill and the restart being registered, `ray.get_actor` raises a plain `ValueError`. Resolution had to move inside the `try` so it maps to `RelayUnreachable` |
| Concurrency groups are just scheduling limits | **False.** Each group is its own asyncio event loop in its own thread (different thread *and* loop ids, measured with a probe actor). `asyncio.Event.set()` is neither thread-safe nor cross-loop, so a reader parked in `waiters` is not woken by a `store` running in `client`. Waking it needs `loop.call_soon_threadsafe` |
| An exception in a background task stops the actor | **False.** The actor keeps serving, which is why every loop runs under our own supervisor |

The last two are the most valuable entries in this document: in both cases
correct-looking code does not do what it claims, and only a measurement shows it.
Full detail in the
[initial experiments](../experiments/2026-11-26-phase-1-initial-experiments.md)
and in [`../research/07-ray.md`](../research/07-ray.md) §12.
