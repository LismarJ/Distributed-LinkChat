# The behavioural contract

**Status:** frozen at the phase 1 exit gate, 2026-11-26 · **Amended:** 2026-11-28, 2026-12-21, 2026-12-25 and 2026-12-26 (§7)
**Required by:** the examiners' methodology, *Required Phase 1 artifacts* item 3
**Frozen at:** the phase 1 exit gate. Changes after that need an explicit justification, recorded here and in an ADR.

This is the externally visible contract of the system: the operations a client
can perform and the outcomes it may observe. It is the one thing the
methodology says must **survive the redesign** — the internal architecture is
expected to change completely when Ray is removed, and this document is what
both implementations are measured against.

It deliberately names no Ray concept. There are no actors, no `ObjectRef`s and
no cluster in anything below. A reader who knows nothing about how the system
is built should be able to tell, from this document alone, whether a given
observed behaviour is a bug.

---

## 1. Clients, operations, and what is promised

The client is **a person and their own device**: one container, one identity,
one local database. There is no account, no server that knows them, and no
administrator. Two people exchange messages; that is the whole service.

| Operation | What the user means by it |
|---|---|
| **Learn my own identity** | "What do I give someone so they can write to me?" |
| **Add a contact** | "Here is the identity of someone I want to talk to." |
| **List contacts** | "Who can I talk to?" |
| **Send a message** | "Deliver this text to this contact, whether or not they are switched on." |
| **Read a conversation** | "Show me what was said, in the order it was said, once each." |
| **Watch for changes** | "Tell me when something arrives, without me asking repeatedly." |
| **Inspect the relay tier** | "Which relays are holding my mail, and which are in trouble?" |

The last one needs a word, because it looks like an implementation detail
leaking into the contract. It is not. The relay tier is part of **our**
problem domain, not of the middleware: [ADR-0001](../decisions/0001-two-tier-relay-overlay-architecture.md)
chose a replicated relay overlay as the architecture, the brief requires that
no component become a permanent archive, and the examiners require that two
simultaneous failures be *demonstrated*. A user — and a grader — must be able
to see the tier's state to believe either claim. The view names relays and
their states, never Ray nodes or actors, and it assumes neither how many
relays exist nor how many copies a message has, so it is unchanged by the
removal of Ray.

## 2. The operations

All routes live under `/api` ([ADR-0017](../decisions/0017-react-ui-with-a-committed-build.md)).
Paths are stable; this is the contract.

| Operation | Route | Success | Failure outcomes |
|---|---|---|---|
| Learn my identity | `GET /api/me` | `200` `{user_id}` | — |
| List contacts | `GET /api/contacts` | `200` `{contacts: [...]}` | — |
| Add a contact | `POST /api/contacts` | `201` `{user_id}` | `422` not a UserId · `400` that is you |
| Send a message | `POST /api/conversations/{peer}/messages` | `201` `{envelope_id, state: "pending"}` | `404` not a contact · `409` contact's keys not yet published · `503` no relay answered for the keys · `413` message too long |
| Read a conversation | `GET /api/conversations/{peer}` | `200` `{peer, messages: [...]}` | `404` not a contact |
| Watch for changes | `WS /api/ws` | `{kind, peer, envelope_id}` per change | socket closes |
| Inspect the relay tier | `GET /api/relays[?peer=]` | `200` `[{name, state, records, hinted_records, holds_mailbox, rank}]` | `404` unknown `peer` |

A **UserId** is 64 lowercase hex digits: BLAKE2b-256 of an Ed25519 identity
public key. It is self-certifying — holding the key proves the id — which is
what lets the system have no account and no registry.

`GET /api/relays` **never fails because a relay is down.** That is the state it
exists to report. This is a promise, not an accident: a view that 500s when
the cluster is damaged is useless at exactly the moment it is needed.

### The two error outcomes worth distinguishing

`409` and `503` both mean "cannot send yet", and a user would reasonably
confuse them, so the API does not:

- **`409`** — no relay this client can reach has the contact's prekey bundle,
  so no session can be started. Usually the contact has never been online, and
  waiting will not help until they run their client once. During a partition
  their keys may instead be on the other side, and arrive when it heals.
- **`503`** — no relay *answered*. The keys may well exist. This is
  transient; retrying shortly is the correct response.

## 3. Delivery states

Each message carries exactly one state. These four are the contract; the UI
renders them, and a grader reads them.

| State | Meaning | Promise attached |
|---|---|---|
| `pending` | Accepted locally and durably queued | It will be retried across restarts until it is `sent` or it expires |
| `sent` | **Three distinct relays have confirmed holding it** | It survives any two simultaneous failures of relays or their nodes |
| `received` | The recipient's client has it in its own history | It is in the recipient's permanent copy and will be shown exactly once |
| `not_delivered` | Its TTL passed before three relays confirmed it | It will not be retried, and the sender may send again. The recipient may still have it, if one or two relays held it for a time |

`pending → sent` is the transition the demonstration turns on, and `sent` is
the only one that makes a distributed claim. It means three *distinct* relays
confirmed, not three attempts and not two confirmations plus a hope
([ADR-0005](../decisions/0005-three-copies-before-sent.md)).

A message may also be flagged `after_gap`. That means a message causally
before it never arrived and the buffer gave up waiting: the conversation is
shown rather than blocked, with the gap marked. Availability over
completeness, deliberately.

## 4. The guarantees

These are the statements the system is willing to defend.

1. **Delivery to an absent recipient.** A message sent while the recipient's
   container is stopped is delivered when it returns, within the TTL. This is
   the requirement the relay tier exists for.
2. **Any two simultaneous failures.** Once a message reads `sent`, no two
   relays or relay nodes failing at the same instant can lose it. Two
   *logical processes*, two *whole nodes*, or one of each.
   *In the native implementation no component is exempt. In phase 1 the
   examiners exempted Ray's head node.*
3. **Exactly once, in both histories.** No message is ever shown twice, under
   any retry, duplicate delivery, relay restart, or total relay wipe. An
   envelope's identity is the hash of its ciphertext, the relay store is
   idempotent on it, and each client keeps a persistent seen-set.
4. **A consistent order.** Both clients display the messages they both hold in
   the same order, including messages sent concurrently. Order comes from a
   two-element vector clock plus a predecessor reference, never from a
   timestamp. The exception is a permanently lost message: what follows it is
   shown with a gap marker, and may then be placed differently on the two
   sides.
5. **Relays learn nothing of the content.** A relay holds fixed-size (4090-byte) ciphertext
   under an opaque mailbox id, in memory, and has **no operation to ask for
   history**. It cannot read a message because it never holds a key, and it
   cannot serve an old one because nothing can request one.
6. **Only the recipient may empty a mailbox.** `ack` requires an Ed25519
   signature from the mailbox's reader ([ADR-0018](../decisions/0018-signed-acknowledgements.md)).
   Knowing both user ids — which are semi-public — is not enough to delete
   someone's mail.
7. **The history is the clients'.** Every relay can be wiped, simultaneously,
   and both participants still hold their full conversation. The relay tier is
   a transport, never a store of record.
8. **Partitions** *(native implementation only)*. During a network partition, a
   user whose client can reach at least three relays can send, and messages
   reach `sent`. A recipient on the same side receives them normally; a
   recipient on the other side receives them after the partition heals, within
   the TTL. Neither the partition nor its healing loses or duplicates a
   message.

## 5. What is deliberately not promised

Stated plainly, because a contract without limits is marketing.

| Not promised | Why, and what the user sees |
|---|---|
| Delivery beyond the TTL | "Do not become an archive" and "deliver to the offline" collide. We pick a TTL of seven days ([ADR-0006](../decisions/0006-message-ttl-and-expiry.md)); past it the relays drop the message |
| Telling the sender that a `sent` message expired uncollected | Needs a delivery receipt from the recipient, and receipts are out of phase 1. Such a message stays `sent` on the sender's side. `not_delivered` means only that the message never reached three relays |
| Durability against total power loss | `sent` means three relays hold it **in memory**. That survives two failures, which is the requirement; it does not survive losing every relay at once before collection. The clients' own history *is* on disk (WAL, `synchronous=FULL`) |
| Hiding *traffic patterns*, or who talks to whom, from relays | A relay that receives an acknowledgement learns both user ids of that mailbox, and can link the pair's traffic over time. The first messages of a conversation also carry the sender's public key. It cannot read any message |
| Partition tolerance in phase 1 | Not required there: a silent relay is treated as dead. The native implementation provides guarantee 8 |
| `sent` on a side of a partition with fewer than three reachable relays | Messages stay `pending`, and may still be delivered to a recipient on that side |
| Delivery across a partition while it lasts | It happens after the heal |
| A direct client-to-client path | Every message goes through relays, without exception ([ADR-0014](../decisions/0014-phase-1-scope-cuts.md)). A property, not an omission |
| Read receipts, streaming, multi-device | Out of phase 1 scope |

## 6. Why nothing here names Ray

The methodology asks for a contract phrased in the problem's own terms —
"send message", not "call actor named X". Checked against the list above:

- No operation mentions an actor, a node, a task, an `ObjectRef`, a
  namespace, or a resource.
- The only infrastructure word that appears is **relay**, which is ours: it
  predates the Ray requirement ([ADR-0001](../decisions/0001-two-tier-relay-overlay-architecture.md),
  2026-11-10) and survives it.
- `sent` is defined as "three distinct relays confirmed", a statement about
  our replication rule, not about Ray's delivery semantics.
- The relay view reports `ready` / `syncing` / `unreachable` — three states of
  *our* relay lifecycle. Ray's own actor states, node ids and restart counts
  are not exposed and are not part of the contract.

Consequently this document should need **no change** when Ray is removed. That
is the test of whether it was written at the right altitude, and it is the
reason it is frozen here rather than after phase 2.

## 7. Change control

Frozen at the phase 1 exit gate (2026-11-26). To change it:

1. Record what changed and why, here, with a date.
2. Open an ADR if the change alters a guarantee in section 4 or a limit in
   section 5.
3. Say explicitly whether the change was forced by the Ray removal. The
   methodology expects the contract to be stable across that boundary, so a
   change forced by it is a finding worth reporting, not a detail.

**2026-11-28 — `not_delivered` corrected to match the implementation.** §3
said `not_delivered` meant "expired on the relays before the recipient
collected it, and the sender is told". The system has never done that: the
outbox marks a message `not_delivered` only when its TTL passes **before**
three relays confirmed it (`core/client/outbox.py`), and a `sent` message
that later expires uncollected stays `sent`. The guarantee was never
implemented. The document described it wrongly, and §5 now states the limit.
**Not forced by the Ray removal**; found by the second methodology audit.
No guarantee in §4 changes, so no new ADR is needed beyond
[ADR-0006](../decisions/0006-message-ttl-and-expiry.md), which records the TTL
rule.

**2026-12-21 — six changes for phase 2.** Decided in
[ADR-0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md).

| Change | Where | Why |
|---|---|---|
| Guarantee 8, partitions | §4 | Required in phase 2 |
| No component exempt from the two-failure guarantee | §4, guarantee 2 | Required in phase 2 |
| Partition limits | §5 | Follow from guarantee 8 |
| `409` means no *reachable* relay has the keys | §2 | True under partitions |
| Relays do learn who talks to whom | §4 guarantee 5, §5 | Correction: false since [ADR-0018](../decisions/0018-signed-acknowledgements.md) |
| The same order holds unless a message is permanently lost | §4, guarantee 4 | Correction: shown by running `core/client/ordering.py` |

**None was forced by the Ray removal.** The first four come from the partition
and failure requirements that phase 2 adds, and the last two correct claims
that were already wrong in phase 1. Section 6's prediction, that removing Ray
would need no change here, held.

**2026-12-25.** `GET /api/relays` no longer returns `tombstones`: phase 2 relays
keep none ([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)). The
browser panel drops the same count.

**2026-12-26 — `not_delivered` corrected again.** §3 said that such a message
"never reached the relay tier durably". One or two relays may have held it, and
the recipient may have collected it from them, for example during a partition that
outlasts the TTL ([Report 4](../reports/Report4-Phase-2-Architecture-Report.md) §1.5).
The state means only that three relays never confirmed it. The browser texts for
`pending` and `not_delivered` had the same mistake. The behaviour and the guarantees
do not change, and the Ray removal did not force this. The project's words are now
in [`GLOSSARY.md`](../../GLOSSARY.md).
