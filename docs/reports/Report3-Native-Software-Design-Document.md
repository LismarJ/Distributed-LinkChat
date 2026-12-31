# Report 3: Software Design Document for the native LinkChat (phase 2)

> **Two parts, since 2026-12-26.**
>
> **Current, and describing the code as it is:** §5.4 (components), §7.15 (parameters), §8.1
> (ports), §9 (data), §12.1 (tests) and §13 (code map). They were rewritten after the refactor of
> [ADR-0034](../decisions/0034-one-home-for-each-rule.md).
>
> **History, not to build from:** everything else. It is the design as it was before
> [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md) simplified it on 22 December.
> It still describes parts that no longer exist: the drop rule and its proof (§7.8,
> §10.1), tombstones, parked `wait` calls and one limit per kind of call.
> What is current: [Report 4](Report4-Phase-2-Architecture-Report.md) for the design, the
> [interface freeze](../design/phase-2-interface-freeze.md) for the messages, and the
> [blueprint](../planning/phase-2-blueprint.md) for the work. Its analysis of edge cases
> is still useful as background.

**Status:** history, replaced by Report 4, except the six sections above · **Date:** 2026-12-21 · **Updated:** 2026-12-26
**Phase:** 2, the Ray-free system, due 2027-01-01 · **Weight:** 50% of the mark
**Audience:** the two developers who build it, and the examiners who grade it.
**Decisions:** [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) to [ADR-0031](../decisions/0031-retire-the-ray-runtime.md), all accepted 2026-12-21
**Execution plan:** [`../planning/phase-2-blueprint.md`](../planning/phase-2-blueprint.md)
**Submission report:** [Report 4](Report4-Phase-2-Architecture-Report.md) presents this design in the methodology's five-section template ([`../planning/methodology-phase-2-report-template.md`](../planning/methodology-phase-2-report-template.md)), with the seventeen required decisions answered
**Supporting records:** [`../research/08-native-runtime-options.md`](../research/08-native-runtime-options.md) (option comparisons with verified sources) · [`../design/phase-2-council-2026-12-21.md`](../design/phase-2-council-2026-12-21.md) (the council on the four close decisions)
**Succeeds:** [Report 2](Report2-Architecture-and-Design.md) §13, "Phase 2 in outline", which left the partition argument "to be worked out in full at the start of phase 2". It is worked out here.

This document describes how LinkChat works once Ray is removed and every
distributed mechanism is ours. It follows the viewpoint structure of
IEEE 1016 (context, composition, interfaces, data, behaviour, deployment),
adapted to what this course grades: the fault model, the edge cases, and what
each decision gains and loses. Every stage lists its assumptions and open
questions, and nothing is guessed. Where a fact could not be established, it
is in the register in Appendix A with an owner and a date.

---

## 0. How to read this document

| If you want | Read |
|---|---|
| The design in one minute | §5.1 |
| What replaced each thing Ray did | §5.5 |
| Every decision, with the options it beat | §6, then the ADRs |
| How a message moves | §7.5 to §7.9 |
| Why two failures plus a partition lose nothing | §10 |
| What the user-visible contract gains | §11 |
| What to build, in what order, by whom | the blueprint |
| What is still unknown | Appendix A |

---

## 1. Introduction

### 1.1 Purpose and scope

Phase 1 ran LinkChat on Ray. Ray found nodes, detected failures, carried calls,
restarted dead relays and named them. Phase 2 must "remove Ray completely and
redesign and implement everything ourselves" (examiner statement E7,
[`../research/00-problem-analysis.md`](../research/00-problem-analysis.md)
§6). It must also tolerate any two simultaneous failures with no exempt
component, and it must tolerate network partitions (E8).

In scope: the relay tier, the transport between every pair of processes,
membership and failure detection, placement, replication and repair, the
partition behaviour, the security of node-to-node traffic, deployment
without Compose, observability, and fault injection.

Out of scope, and unchanged from phase 1: the cryptography, the envelope, the
client's outbox, ordering and history, the HTTP API and the React UI. They
live in `linkchat.core`, which never imported Ray
([ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md)), and in
`linkchat.client_app`. One exception: the client's entry point,
`client_app/__main__.py`, imports `ray` and `ray_runtime`, because it is where
the runtime is chosen. It is stubbed in blueprint S1, when Ray is deleted, and
rewired to the native directory in S4.

### 1.2 What changes, in one paragraph

Phase 1's sentence was "Ray keeps the relays alive; we keep the data alive."
Phase 2's sentence is **"nobody keeps the relays alive; the data keeps itself
alive."** A dead relay is not brought back by anyone. Its share of every
mailbox is re-created on the next relays of the same preference list. A
relay that does come back, because Docker restarted its process or an
operator restarted its container, is treated as a new, empty process. Because
partitions are now in scope, a silent relay is no longer assumed dead. The
replication rule is re-argued so that both sides of a partition stay
writable and merge correctly when it heals.

### 1.3 Definitions

| Term | Meaning in this document |
|---|---|
| **Relay** | A process that stores ciphertext records in memory. One per container. Identified by its **name**, which is its container name |
| **Roster** | The fixed, ordered list of every relay name, identical on every node ([ADR-0021](../decisions/0021-static-relay-roster.md)). Seven names by default |
| **Preference list** of a mailbox | Every roster name, ordered by rendezvous hash score for that mailbox (`core/ring.py`). Depends only on the roster, so every node computes the same list |
| **Primaries** | The first three names on a preference list |
| **Reachability view** | What one process believes it can reach right now. A relay builds it by probing ([ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)); a client builds it from the outcome of its calls. Views may differ between processes |
| **Target set** `T_v(m)` | The first three relays on mailbox `m`'s preference list that are reachable in view `v`. Where data for `m` *should* live, as seen by `v` |
| **Holder** | A relay that currently holds a given record |
| **Boot epoch** | A random 64-bit number a relay chooses each time its process starts, carried in every reply ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)). A changed epoch means "new, empty process" |
| **Side** | During a partition, the set of processes that can reach each other |
| **`sent`** | Three distinct relays have confirmed holding the record, within one send attempt. Unchanged from the contract |

### 1.4 Inputs

| Input | Role |
|---|---|
| The brief, [`../Orientacion.pdf`](../Orientacion.pdf) | R1 to R9 |
| Examiner statements E1 to E8, [`../research/00-problem-analysis.md`](../research/00-problem-analysis.md) §6 | R10, R11, "remove Ray" |
| *Final Project Methodology*, as audited in [`../planning/methodology-compliance.md`](../planning/methodology-compliance.md) | Phase weights, the library rule, F0 to F21, the report and ADR shapes |
| [`../design/behavioral-contract.md`](../design/behavioral-contract.md) | What must survive the redesign |
| [`../design/middleware-dependency-map.md`](../design/middleware-dependency-map.md) | The 13 jobs Ray did, each a question for this document |
| [`../design/architecture-options.md`](../design/architecture-options.md) §4, §5, §9 | The pre-Ray design, the starting point ADR-0001 named for phase 2 |
| [`../research/06-distributed-primitives.md`](../research/06-distributed-primitives.md) | The mechanism toolbox |
| The code at `main` @ `c2123f4` | What carries over, and what assumes the five-relay set |

---

## 2. Stage 0: assumptions and open questions at the start

These were true, or unknown, before any decision was taken. The full
register, with what each one affects and who closes it, is Appendix A. The
later sections add their own.

**Assumptions**

- **A1.** The team is two developers, the same split as phase 1: a relay track
  and a client track ([`../planning/phase-1-work-plan.md`](../planning/phase-1-work-plan.md) §3). Git history shows two authors. [`../design/architecture-options.md`](../design/architecture-options.md) says "there are three of us", which predates the work plan; see Q1.
- **A2.** Eleven calendar days remain (2026-12-21 to 2027-01-01), including
  24, 25 and 31 December. No phase 2 code exists: the phase plan's December
  windows (§5) were not used.
- **A3.** Python 3.12 and asyncio, with the examiners' permission ([ADR-0019](../decisions/0019-python-for-every-phase.md)).
- **A4.** Everything runs on one laptop under Docker Desktop with WSL2, as in phase 1. All containers share the host's clock.
- **A5.** Serialization libraries (msgpack) and cryptography libraries
  (`cryptography`, the stdlib `ssl`) are allowed. Anything that picks
  replicas, detects failures or reroutes is not (ADR-0019, quoting the
  methodology). A search of PyPI and GitHub found Python implementations of
  SWIM (`swim-protocol`, dormant since 2023) and Raft (`pysyncobj`,
  maintained). Both are excluded by this rule, and are cited only as prior art
  ([`../research/08-native-runtime-options.md`](../research/08-native-runtime-options.md) §9).
- **A6.** Docker's embedded DNS resolving container names, and Docker's
  *local* restart policy, are infrastructure that make no distributed
  decision. See Q4.
- **A7.** Relays are honest but curious, as in phase 1: they follow the
  protocol and would read what they are given. Byzantine relays are out of
  scope.

**Open questions at the start** (also in Appendix A)

- **Q1.** Is the team two people or three, and who is available on which
  days between 22 and 31 December?
- **Q2.** The methodology asks for a "five-section architecture report" for
  phase 2. Its section headings are not recorded anywhere in this repository,
  so this document cannot be mapped onto them yet. Paste the template into
  `docs/planning/` and the mapping is an hour's work.
- **Q3.** Is "due 2027-01-01" a submission by the start or by the end of that day, and is it again a GitHub issue?
- **Q4.** Do the examiners accept Docker's local restart policy and Docker DNS
  name resolution as infrastructure (A6)? Our answer does not *depend* on
  either: correctness assumes no restart ever happens, and names are only an
  addressing convenience.
- **Q5.** Must the written deliverable be in Spanish? This has been open since
  2026-11-10 ([ADR-0003](../decisions/0003-english-for-all-documentation.md)).

---

## 3. Requirements that drive the design

### 3.1 Functional requirements

R1 to R9 are unchanged ([`../research/00-problem-analysis.md`](../research/00-problem-analysis.md) §1). Almost all of them are already met by code that does not change.

| | Requirement | Met by | Changes in phase 2? |
|---|---|---|---|
| R1 | Identity and contact discovery | Self-certifying UserIds, invitations, prekey bundles on relays | Bundles are now spread by anti-entropy (§7.10) |
| R2 | One-to-one conversations | Per-pair session and vector clock | No |
| R3 | Delivery to offline recipients | Store-and-forward on relays | Mechanism re-argued for partitions |
| R4 | Store-and-forward | Three copies, repair | **Repair redesigned** (§7.8) |
| R5 | Ordering | Client-side vector clock and predecessor | No |
| R6 | Duplicate suppression | Content-hash ids, idempotent store, seen-set | No |
| R7 | Local history | SQLite on the client's volume | No |
| R8 | Authentication and encryption | X3DH, Double Ratchet, signed acks | Node-to-node traffic is now authenticated too (§7.12) |
| R9 | No permanent central archive | Memory only, TTL, no history operation | No, but anti-entropy is checked against it (§10.1, C7) |

### 3.2 The fault model

| | Phase 1 | Phase 2 |
|---|---|---|
| Simultaneous failures to tolerate | Any two, the head excepted | **Any two, nothing excepted** |
| What may fail | Relay processes, relay nodes, clients, background loops | The same, plus whatever replaces Ray. There is no head, and no seed or coordinator whose loss is special |
| Partitions | Excluded | **Required**: any split of the network, healing at any time. Safety holds under every split; the availability promise covers two-way splits (§7.9) |
| Repair between failures | Ray restart time plus resync | Detection time plus anti-entropy time (§7.8), measured in S7 |
| Excluded by us | Byzantine relays and clients; loss of a client's volume; loss of the Docker host | Unchanged |

"Must not affect the system" keeps phase 1's reading
([`../design/fault-tolerance.md`](../design/fault-tolerance.md) §1): nothing
confirmed is lost, and users whose own client runs can keep sending and
receiving. Partitions add a third promise, and a limit on it, in §7.9.

### 3.3 Constraints

- **No framework that makes a distributed decision** (A5). Membership,
  failure detection, placement, retry, routing and repair are written by us.
- **Docker without Compose.** Each container is its own `docker run`, and
  containers start in any order.
- **The behavioural contract survives** ([`../design/behavioral-contract.md`](../design/behavioral-contract.md)). Changes go through its §7 and an ADR. The one change this design needs is [ADR-0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md).
- **The phase 3 comparison needs the Ray system measurable** ([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)).
- **Time.** About fourteen person-days of build at most (A1, A2). Every
  mechanism below was chosen so that its correctness argument fits in one
  whiteboard minute, because each author must defend all of it alone in
  phase 3.

### 3.4 Quality attributes, in priority order

1. **Safety:** a `sent` message is never lost to any two failures, partition or not; nothing is shown twice.
2. **Explainability:** one invariant, a small number of mechanisms, each testable without containers.
3. **Availability under partition:** every side with three relays keeps sending.
4. **Recovery speed:** detection in seconds rather than Ray's measured 31 s.
5. **Footprint:** seven relays and two clients on one laptop.

---

## 4. How this design was made

The user asked for a specific method, and it changed the outcome in places.
That is recorded here because the examiners grade the reasoning, not only
the result.

| Step | What it was | What it changed |
|---|---|---|
| Read the record | Every ADR, design document, plan and the core code | Found that the code's assumption of five relays is narrow (§13). Found the read-path assertion that fails at seven relays (§7.6) |
| Search first | Each major decision compared against at least three options, with sources opened and checked ([`../research/08-native-runtime-options.md`](../research/08-native-runtime-options.md)), including a search of PyPI and GitHub for existing implementations | Primary-source support for two decisions (Dynamo §4.8.1 and §4.8.3). Found that the WSL2 5.15 kernel lacks netem. Confirmed that adopting a membership or replication library is excluded by the methodology |
| Independent architect | An architecture agent given the constraints but not the designer's answers | Contributed the drop rule tied to boot epochs (§7.8), reading every reachable relay, mutual TLS, removing phase 1's exit on a failed sync, and twelve edge cases |
| Council | Four voices on the four close decisions ([record](../design/phase-2-council-2026-12-21.md)) | **Reversed three of the designer's first positions**: static roster instead of a gossiped one, no custom supervisor, no `tc`/`iptables`. Found the boot-epoch gap |
| ADRs | One per decision, 0020 to 0031, in the methodology's decision-table shape | |
| Blueprint | The design as dependency-ordered steps per developer | |
| Second adversarial review | The same, aimed at the submission report and everything written after the first review | Found three latent bugs in the submitted phase 1 code, now required fixes (§7.14): <ul><li>relays never verify content ids;</li><li>tombstones are uncapped;</li><li>`wait` returns at once while mail is held, so an unreadable envelope makes the receive loop spin.</li></ul> It also found a false metadata claim in the contract; redesigned the roster transition, which pointed the wrong way; and corrected the junk-deletion rule, which would have deleted genuine mail |
| Adversarial review | A strongest-model agent asked to break the design and the plan | **Could not break the safety argument** (the rank argument, read-all, tombstones, epochs). It found the following, all fixed in this revision: <ul><li>a stated roster-change procedure that lost mail with no failure (§7.2);</li><li>an undefined "round" in the drop rule (§7.8.3);</li><li>repair that was not immediate (§7.8.2);</li><li>parking on the primaries, which stalls across a partition (§7.6);</li><li>an unspecified `store` outcome on tombstones (§7.9);</li><li>a tombstone margin defeated by a shared constant (§7.7);</li><li>"any split", which should have read "any two-way split" (§7.9);</li><li>a plan whose first step could not pass its own gate, and a calendar that did not fit</li></ul> |

**Where the architect and the council disagreed**, the council's verdict was
taken and the dissent kept:

| Decision | Architect | Council | Taken | Why |
|---|---|---|---|---|
| Membership | Placement over the live view, with hysteresis | Static roster | **Static roster with reachability-based target sets** | The target set (§7.4) re-creates copies on the next reachable relays, which was the architect's reason for live placement, without letting two sides disagree about the roster itself |
| Failure detector | SWIM-lite | All-to-all probing | **All-to-all** | The architect agreed that the detector affects only speed, never safety, and named all-to-all as the fallback. All-to-all also never stops probing a dead peer, so it heals partitions without the extra mechanism SWIM needs |
| Supervision | A small supervisor of ours as PID 1 | No supervisor; optional Docker restart | **No supervisor** | Docker's `on-failure` policy gives the same process-versus-node distinction with no code (§7.1) |
| Fault injection | `tc netem` after a check | Transport-level table plus Docker networks | **Transport table plus Docker networks** | netem is absent from the WSL2 5.15 kernel config and only a loadable module on 6.x. It is unverified on our machines, and a lost day is unaffordable |

---

## 5. Architecture overview

### 5.1 The design in one paragraph, and its invariant

Seven relays, named in a fixed roster that every node shares, hold padded
ciphertext in memory. Each relay probes every other relay once a second and
keeps its own view of whom it can reach. A record belongs on the **first
three reachable relays of its mailbox's preference list**. A sender writes it
there and calls it `sent` when three distinct relays confirm. A reader asks
**every** relay it can reach and merges the answers. Every relay that holds a
record keeps pushing it towards that target set, and a relay outside the
target set deletes its copy only after all three targets have confirmed
holding it in the same round. Two sides of a partition each do this on their
own side and merge by union when they meet again. Tombstones make
acknowledgements win over late copies, and the TTL bounds everything.

> **The invariant.** A record that reached `sent` always has at least three
> holders, minus those that have failed since. Nothing but an
> acknowledgement or the TTL removes a copy unless three targets already hold
> one.

Everything in §7 is either a way to establish that invariant, a way to keep
it, or a way to make it visible.

### 5.2 Context view

```
            browser (host)                       browser (host)
                 │ HTTP/WS :8100                      │ HTTP/WS :8101
        ┌────────┴────────┐                  ┌────────┴────────┐
        │ CLIENT  alice   │                  │ CLIENT  bob     │
        │ keys, ratchets, │                  │ the only        │
        │ outbox, history │                  │ permanent copy  │
        │ (SQLite volume) │                  │ of the history  │
        └───────┬─────────┘                  └────────┬────────┘
                │ TLS (server-auth)                   │
                │ store · fetch · ack · wait · prekeys · status
   ┌────────────┴─────────────────────────────────────┴────────────┐
   │ RELAY TIER: 7 peers, no head, no coordinator                   │
   │  relay-0  relay-1  relay-2  relay-3  relay-4  relay-5  relay-6 │
   │   └─ mutual TLS: probe · pull · digest · push · fetch_ids ─┘   │
   │  memory only: padded ciphertext, tombstones, prekey bundles     │
   └─────────────────────────────────────────────────────────────────┘
```

### 5.3 Deployment view

```
 host: Docker Desktop (WSL2) — no Compose; one `docker run` per container
 ┌──────────────────────────── network linkchat-net ─────────────────────────────┐
 │ linkchat-relay-0 … linkchat-relay-6   image linkchat:native, role "relay"     │
 │   --init  (tini as PID 1, the relay as its only child)                         │
 │   --restart=on-failure (optional, ADR-0026)  ·  listens :7400 (TLS)           │
 │   -v certs/<name>:/certs:ro   (own key + certificate, cluster CA)             │
 │   env LINKCHAT_RELAYS=linkchat-relay-0,…,linkchat-relay-6                     │
 │ linkchat-client-0, linkchat-client-1   role "client"                          │
 │   -p 8100:8000 / -p 8101:8000 · -v client-N-data:/data · CA certificate only  │
 └────────────────────────────────────────────────────────────────────────────────┘
 network linkchat-side-b: empty except during a partition test (ADR-0029)
```

No container is special. Any can be killed. Any start order works, because a
name that does not resolve yet is just an unreachable relay.

### 5.4 Component view

**As built, 2026-12-30.** Two rules are behind it.
[ADR-0034](../decisions/0034-one-home-for-each-rule.md): each rule has one module that knows it,
and its callers do not repeat it. [ADR-0036](../decisions/0036-the-client-uses-the-cryptography.md):
`client/` imports `crypto/` and never the other way round, and each program loads only its own code.

```
 linkchat.core          no sockets; reaches the network only through ports.py
   roster.py            the fixed list of relays, their addresses and its fingerprint
   ring.py              where a mailbox belongs: preference list, primaries, target set.
                        Remembers its answers
   mailbox.py           MailboxStore: everything a relay holds, key bundles included.
                        What it accepts, serves, deletes, compares, and the pages another
                        relay gets
   repair.py            resync, the refill of a relay that starts; and Repair, one visit to
                        another relay
   repair_plan.py       what to compare, what to copy, and what counts as safe. Pure
   digests.py           the summary two relays compare, byte for byte
   replication.py       send_to_three
   ask.py               ask every relay the same thing at once, and keep the answers
   mailbox_ids.py       the mailbox from one user to another. Clients and relays use it
   loops.py             background loops that end the process if they keep failing
   ports.py             RelayDirectory and RelayGateway for clients, RelayPeers for relays,
                        and Clock
   client/ordering.py   timeline: what the user sees, and when time alone will change it
   client/held.py       tells the browser when a message that was waiting becomes visible
   client/identity.py   the user's identity: created on the first start, then reloaded
   client/channel.py    SecureChannel: seals or opens a message and stores it with the ratchet,
                        for one contact at a time
   client/history.py    SQLite. A message is written in one transaction with the ratchet
   client/outbox.py     sends again until three relays confirm, or the message expires
   client/receiver.py   reads every relay, opens, commits, and only then acknowledges
   client/overlay.py    what the relay panel shows
   client/client.py     ChatClient: joins the modules above
   crypto/ …            user ids, bundles, sessions, sealing, signed acknowledgements

 linkchat.native        the only package that opens sockets
   contracts.py         operations, limits, times and errors, as tables. Frozen
   wire.py, bodies.py, checks.py   frames, the body of each operation, and each field
   transport.py         one call: connect, send, receive, close. Faults are injected here
   tls.py               the certificates that prove who a relay is
   server.py            listens, checks each request, asks the relay
   relay.py             RelayNode: the store, the state and the loops
   reachability.py      the prober: who can be reached, and in which run (epoch)
   visits.py            whom repair visits next, and when
   peers.py             RelayPeers over the transport, for relays
   directory.py         RelayDirectory over the transport, for clients
   faults.py            the fault file. Off unless a path is given
   settings.py          reads the environment, one function per program, which loads only
                        the code of that program
   inspection.py        what `inspect` prints
   logs.py              one JSON object per line
   __main__.py          `python -m linkchat.native relay|inspect`

 linkchat.client_app    the HTTP and WebSocket interface, and the client's entry point
```

Two things that this view said on 21 December and that are no longer true: the key bundles are
in `MailboxStore` and not in a store of their own, and `linkchat.ray_runtime` is deleted.

### 5.5 What replaces each job Ray did

The thirteen rows of [`../design/middleware-dependency-map.md`](../design/middleware-dependency-map.md) §1, answered:

| Ray's job in phase 1 | Native mechanism | Decision |
|---|---|---|
| Nodes finding each other (GCS rendezvous at the head) | Static roster of container names, resolved by Docker DNS on every connect; no rendezvous node | [0021](../decisions/0021-static-relay-roster.md) |
| Knowing who is alive (GCS health check, ~31 s) | Each relay probes every other relay every second; unreachable after 3 misses (~3 s) | [0022](../decisions/0022-all-to-all-reachability-probing.md) |
| Remote calls | asyncio TCP, length-prefixed msgpack frames, one request per connection | [0023](../decisions/0023-asyncio-tcp-wire-protocol.md) |
| Serialization | Explicit frame schema, validated into the core's frozen dataclasses | [0023](../decisions/0023-asyncio-tcp-wire-protocol.md) |
| Finding a relay by name | The roster name *is* the DNS name | [0021](../decisions/0021-static-relay-roster.md) |
| Restarting a dead relay | **Nobody.** Data is re-created on the next relays of the preference list. Docker may restart a crashed *process*; it comes back empty with a new boot epoch | [0024](../decisions/0024-repair-converges-to-the-target-set.md), [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md) |
| One relay per node (custom resource) | One relay per container, by construction | [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md) |
| Retrying across a restart (`max_task_retries`) | The outbox's backoff (unchanged); idempotent operations | ADR-0006 |
| Concurrency inside a relay (four concurrency groups, four event loops) | **One** event loop with a semaphore per class of work. The cross-loop wake-up bug of phase 1 cannot occur | §7.11 |
| Cluster access control (none enabled) | Mutual TLS between relays, server-auth TLS from clients, certificates from a cluster CA | [0027](../decisions/0027-mutual-tls-between-relays.md) |
| Seeing nodes and placement (dashboard, state CLI) | `status` operation, `linkchat inspect`, JSON-lines logs, the UI's relay view | [0028](../decisions/0028-structured-logs-and-inspection.md) |
| Bootstrapping the relay set (`ray job submit`) | Nothing to bootstrap: each relay starts with the roster and finds peers by probing | [0021](../decisions/0021-static-relay-roster.md) |
| The head node (single point of failure) | **No such node.** Every relay is the same program with the same configuration | [0021](../decisions/0021-static-relay-roster.md) |

---

## 6. Decision summary

The methodology's decision table shape: requirement, what Ray did, the native
candidates, the one selected, and its trade-off. The full comparison of each
row, with sources, is in the ADR and in
[`../research/08-native-runtime-options.md`](../research/08-native-runtime-options.md).
All were accepted on 2026-12-21.

| ADR | Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off accepted |
|---|---|---|---|---|---|
| [0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) | Writes under partitions; meaning of `sent` | Three copies, no majority; no partitions | Sloppy three-copy quorum · strict owners only · majority 3-of-5 · gossip flooding | **Sloppy quorum of three distinct relays, AP, union merge** | A side with fewer than 3 relays cannot reach `sent`; cross-side delivery waits for the heal |
| [0021](../decisions/0021-static-relay-roster.md) | Membership | GCS node table, fixed 5 names | Static roster · gossiped roster with eviction · placement over live view | **Static roster, names resolved per connect** (council) | Adding a relay is a configuration change and rolling restart |
| [0022](../decisions/0022-all-to-all-reachability-probing.md) | Failure detection | GCS health check (~31 s) | SWIM · all-to-all probing · gossip heartbeats / phi accrual | **All-to-all probing, 3 misses, local views only** (council) | O(N²) probes; fine at 7, SWIM is the scale-out path |
| [0023](../decisions/0023-asyncio-tcp-wire-protocol.md) | Remote calls and wire format | Actor calls, Ray serialization | asyncio TCP + msgpack · HTTP/JSON · gRPC · ZeroMQ | **asyncio TCP, length-prefixed msgpack, one request per connection** | A connection per call costs a handshake; pooling is a documented upgrade |
| [0024](../decisions/0024-repair-converges-to-the-target-set.md) | Repair, re-replication, partition merge | Resync on restart + hinted handoff; digests deferred | Phase 1 mechanisms only · per-mailbox digest anti-entropy · Merkle trees · full-state push-pull | **Per-mailbox digests; holders converge data onto the target set; drop only after three confirmations** | More traffic than handoff alone; replaces two phase 1 mechanisms |
| [0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md) | Relay count; read path | 5 relays; read first 3 ready | 5 · 6 · 7 · 9 relays; read first 3 · read N−W+1 · read all | **7 relays; read every reachable relay** | O(N) fetches per read; fine at 7 |
| [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md) | Process failure and restart semantics | Ray restarts the actor, same name | Own supervisor · PID 1 never restarted · Docker restart policy | **Relay as tini's child; optional `--restart=on-failure`; boot epochs** (council) | Process restart depends on Docker; correctness never does |
| [0027](../decisions/0027-mutual-tls-between-relays.md) | Node-to-node trust | None enabled | Network isolation · shared-key HMAC · mutual TLS · signed per-node identities | **Mutual TLS for relays, server-auth TLS for clients** | A certificate script and mounted keys; relays still trust each other with tombstones |
| [0028](../decisions/0028-structured-logs-and-inspection.md) | Observability | Dashboard, state CLI | stdlib JSON logging · structlog · OpenTelemetry | **stdlib logging, JSON lines; `status` and `inspect`** | No central log collection |
| [0029](../decisions/0029-fault-injection-transport-and-docker-networks.md) | Injecting partitions, delay and loss | Kill scripts only | Docker networks · iptables/tc netem · transport fault table | **Transport table for tests; Docker networks for graded scenarios** (council) | Delay and loss are injected in our own code, not the kernel |
| [0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md) | The contract under partitions | "Partition tolerance: not promised" | Amend · keep silent · new contract | **Amend §2, §4, §5 under the contract's change control** | The frozen contract changes, for a reason forced by E8 |
| [0031](../decisions/0031-retire-the-ray-runtime.md) | Keeping phase 1 comparable | — | Keep as optional extra · separate branch · measure now, tag, delete · tag now, measure later from the tag | **Tag `3887ae9` at S0; delete Ray from `main` in S1; measure the Ray system from the tag in S9 (31 Dec)** | The Ray cluster must be rebuilt from the tag before measuring it |

---

## 7. Detailed design

### 7.1 Node roles and processes

| Role | Process | Restarted by | On restart |
|---|---|---|---|
| Relay | `python -m linkchat.native relay`, the only child of `tini` (`docker run --init`) | Nobody required. Optionally Docker's `on-failure` policy, which restarts the container when the relay process exits abnormally | A new boot epoch, an empty store, state `SYNCING`, then `READY` (§7.8.1) |
| Client | `python -m linkchat.client_app` (FastAPI, one worker) | The user, by restarting the container on its volume | Outbox resumes, unacknowledged mail is fetched again (unchanged) |

**What "two processes failing" means now.** In phase 1 a Ray worker could die
inside a living node and Ray restarted it in ~1.3 s. Here the relay process
is the container's only workload. Killing it (`docker exec <c> kill -9 <pid>`)
ends the container; with the restart policy on, Docker starts it again. This
is a process failure followed by a fast restart, as in phase 1, without a
supervisor of ours. `docker kill` stops the container, and Docker does not
restart a container that was stopped by hand: a node failure. Two
documented details of Docker's policy matter here:

- A manually stopped container's "restart policy is ignored until the Docker
  daemon restarts or the container is manually restarted".
- A policy "only takes effect after a container starts successfully", which
  the documentation defines as running for at least ten seconds.

A relay killed in its first ten seconds therefore stays down. That is one more
reason correctness must not lean on restarts. The demonstration covers both
shapes with the restart policy off too
([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)).

**Threads.** A relay is one asyncio event loop. The units that fail
independently inside it are its background loops (probe, anti-entropy, TTL
sweep, startup sync), each run under the existing supervision wrapper
(moved from `ray_runtime/relay_actor.py` to `core/loops.py`). A loop that fails
`MAX_LOOP_FAILURES` times in a row exits the process: a process failure,
tolerated as above. **An unreachable peer is not a loop failure.** A round
that finds its peer unreachable completes normally, and only an exception in
our own code counts. Otherwise a long partition would make every relay's
anti-entropy loop exit its process. For the same reason, phase 1's rule that a
relay exits after a failed sync is **removed**: under partitions an isolated
relay would otherwise crash-loop for as long as the partition lasted.

**Relay lifecycle.**

```
 start ──► SYNCING ──(startup pull done, or SYNC_DEADLINE_S passed)──► READY
             │  fetch/wait answer `syncing`; store/ack/push/probe accepted
             └─ never exits for lack of peers
```

A `SYNCING` relay **accepts** `store`: the copy it stores is real, and
refusing it would only push the writer one relay further down the list.
Phase 1 refused it (`_require_ready`), so this is a behaviour change (§15).
It refuses `fetch` and `wait`, because it may not yet hold what it should.

`SYNCING` is kept so that the relay view in the UI shows a refill, and so
that a reader skips a relay that is known to be empty. It is **no longer
needed for read correctness**, because a reader asks every relay (§7.6). Phase
1 needed it because a reader asked only three.

### 7.2 Roster, names and bootstrap

The roster is `LINKCHAT_RELAYS`, a comma-separated list of relay names, given
to every relay and every client. The default is the seven container names
`linkchat-relay-0` to `linkchat-relay-6`, all on port 7400.

- **Amended 2026-12-21: fixed addresses until Docker's DNS is approved.** See
  the amendment in [ADR-0021](../decisions/0021-static-relay-roster.md). For
  the same reason the restart policy of §7.1 is not used
  ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)). The next
  point applies only if approval arrives.
- **Names, never addresses.** A name is resolved through Docker's DNS at
  every connection attempt. A container that was restarted, or reconnected to
  a network, may have a new IP. A cached address would silently point at the
  wrong place or at nothing.
- **Any start order.** A name that does not resolve yet is simply an
  unreachable relay. Nothing waits for anything.
- **The roster fingerprint.** `Roster.fingerprint()` is a hash of the
  **sorted** names, reusing the idea behind `ring.placement_fingerprint`.
  Placement does not depend on the order of the list, so a reordered roster
  must not be refused. Every probe
  carries it, and a peer whose fingerprint differs is refused for every peer
  operation (`roster_mismatch`), logged loudly and reported in `status`. Two
  processes that disagree about the roster disagree about placement, which is
  the one disagreement this design must not have.
- **Changing the roster is not supported while mail is in flight.** A
  rolling restart under a new roster would *lose* messages, even with no
  failure at all (found by the adversarial review).
  - **Why.** A relay restarted under the new roster is empty. Its pull and
    anti-entropy towards peers on the old roster are refused
    (`roster_mismatch`). Restart each of a record's three holders in turn and
    the record is gone.
  - **Accepting both fingerprints does *not* break the rank argument**
    (corrected after the second review). `preference_list` orders names by a
    score of `(mailbox, name)` alone, so any two rosters rank their common
    names identically. Every relay's targets therefore rank above it in one
    global order, the union of both rosters, and the argument in §10.1 holds
    across rosters. For the same reason, the roster fingerprint hashes the
    **sorted** names: reordering the list changes nothing and must not be
    refused.
  - **Without the transition below,** a roster change is maintenance: stop
    the senders, let mailboxes drain to the TTL or be acknowledged, then
    restart the tier with the new list. Undelivered mail is lost, as in
    `wipe-all-relays`.
  - **The two-roster transition** (blueprint candidate X1, decided at S0;
    about 1.5 to 2 person-days). It is what churn with *new* relay identities,
    the methodology's F18, needs. *Redesigned after the second review.* The
    first version made the new-roster relays accept the old fingerprint. Old
    relays were started before the new roster existed, so they refused the new
    ones, and the transition could not refill anything.
    1. **Certificates first.** Issue certificates for the union of both rosters
       (with TLS), so that every relay accepts every name in either roster.
    2. **Pass 1, every relay learns the next roster.** Restart each relay, one
       at a time, with `LINKCHAT_RELAYS=old` and `LINKCHAT_NEXT_RELAYS=new`.
       It still places by the old roster, and accepts **every peer
       operation** (`probe`, `pull`, `digest`, `push`, `fetch_ids`) from a peer
       on either fingerprint.
    3. **Pass 2, every relay switches.** Start any added relay (for example
       `r7`) with `LINKCHAT_RELAYS=new`. Then restart each existing relay, one
       at a time, with `LINKCHAT_RELAYS=new` and `LINKCHAT_PREVIOUS_RELAYS=old`.
       Anti-entropy moves about 1/N of the records to their new targets.
    4. **Confirmations count across fingerprints.** The rank argument holds in
       the union order (above), so no restriction is needed, and none can
       deadlock the transition.
    5. **Between any two restarts, wait for convergence.** This means:
       - every relay reachable;
       - each has completed one full anti-entropy sweep since the last
         restart;
       - each reports `under_replicated == 0`, computed against the newest
         roster it knows.

       The script aborts with a report if convergence does not come within a
       timeout (120 s), rather than restarting another holder blind.
    6. **Removing a relay** (`r2`): the new roster omits it. After pass 2, `r2`
       holds nothing that is not on three new-roster targets. Stop it, then
       restart the others once more without `LINKCHAT_PREVIOUS_RELAYS`.
    7. Each restart is a single failure followed by repair, which the fault
       model covers. During a transition only **one** further simultaneous
       failure is tolerated, because the restart in progress uses one of the
       two. That is stated.

    Clients read every reachable relay, so a client still on the old roster
    finds the mail regardless; a client writing with an old roster writes to
    old targets, and anti-entropy moves the records.

  This is the limit the council accepted, made explicit. It is Dynamo's own
  choice: "a node outage rarely signifies a permanent departure and therefore
  should not result in rebalancing of the partition assignment or repair of
  the unreachable replicas", so "an explicit mechanism" adds and removes nodes
  (§4.8.1). A gossiped roster is the further extension
  ([ADR-0021](../decisions/0021-static-relay-roster.md)).
- **Roster entries for tests.** An entry is `name` or `name=host:port`. The
  second form lets the in-process tests run seven relays on localhost ports
  under their real names, and lets the transport take an injected resolver.
  This is frozen with the wire protocol at blueprint step S0.

### 7.3 Reachability: who can I reach right now?

Each relay runs a probe loop ([ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)):

- Every `PROBE_INTERVAL_S` (1 s), send `probe` to every other roster name,
  concurrently, each with `PROBE_TIMEOUT_S` (0.5 s).
- Hysteresis: a peer becomes **unreachable** after `MISSES_TO_UNREACHABLE` (3)
  consecutive failures, and **reachable** again after `HITS_TO_REACHABLE` (2)
  consecutive successes. A reachable peer's reported epoch is remembered. A
  *changed* epoch is a restart (§7.8.4), even if no probe was ever missed.
- The view is **local and never gossiped.** Under a partition each side sees
  exactly its own side. A death rumour cannot cross the split and exclude a
  node that is alive where it matters. Dynamo made the same choice: "a purely
  local notion of failure detection is entirely sufficient: node A may
  consider node B failed if node B does not respond to node A's messages"
  (§4.8.3).
- Dead peers are still probed every period, so a heal is noticed within
  about two seconds with no extra mechanism. (SWIM needs one for this; see
  the ADR.)

Clients run no probe loop. A client's view is the outcome of its own calls,
as in phase 1: a relay that failed or timed out is skipped for
`QUARANTINE_S` (3 s). The next call after that sends one `status` to see whether
it is back, and does not wait for the answer. That only makes failover faster;
correctness never depends on it.

**Why the detector cannot break safety.** Nothing in this design deletes a
copy, or counts one, on the strength of a detector verdict. Writes count
explicit confirmations. Reads ask everyone reachable. Drops require explicit
confirmations from three targets, tied to their epochs (§7.8.3). A wrong
verdict costs time and extra copies, never a lost message. Framed for the
defence: per-call timeouts give completeness, and reset-on-success gives
eventual accuracy. That is the eventually-perfect (◇P) detector of
Chandra and Toueg, and safety needs no more than that.

### 7.4 Placement: preference list, primaries, target set

Placement keeps phase 1's rendezvous hashing (`core/ring.py`), measured
there as balanced within ±0.4% of ideal. Its input changes from the constant
`RELAY_NAMES` to the roster.

```
preference_list(m, roster)  = roster sorted by (-BLAKE2b64(m ‖ 0 ‖ name), name)
primaries(m, roster)        = preference_list(m, roster)[:3]

target_set(m, roster, reachable) =
    the first 3 names of preference_list(m, roster) for which reachable(name)
```

The preference list depends only on the roster, so it is identical on every
node and on both sides of any partition. Only the *target set* depends on a
view. With every relay reachable, the target set is the primaries. With a
primary unreachable, the next reachable relay on the list takes its place.
This is Dynamo's sloppy quorum: operations go to "the first N healthy nodes
from the preference list" (§4.6). It is also phase 1's "stand-in", which
needed an explicit `hint` because the ring was fixed and a stand-in had to
know whom to give the record back to. Here a stand-in is simply a target that
stops being a target when the primary returns. The drop rule (§7.8.3) moves
the record back with no hint. `Record.hint` stays in the port for
compatibility, is ignored when it comes from a client, and is set by a relay
only for display ("held for an unreachable primary").

### 7.5 Write path

Unchanged in shape from phase 1 (`core/replication.py`, `send_to_three`):

1. The client writes the envelope to its outbox (SQLite, before any attempt).
2. It stores the record on the three primaries at once, each call with a 5 s
   timeout. For every failure it moves down the preference list to the next
   relay not yet tried. It stops when three **distinct** relays have
   confirmed, or the list is exhausted.
3. Three confirmations in this attempt mean `sent`. Fewer leave the message
   `pending`. **The copies that were confirmed are not withdrawn**: they are
   real copies and stay where they are (§7.9).
4. The outbox retries a `pending` message with backoff and full jitter
   (0.5 s to 30 s), until `sent` or expiry (ADR-0006, unchanged).

The relays the client reaches are the target set *as the client sees it*.
They need not match any relay's view; §7.8 converges them.

The only code change is that `send_to_three` no longer sets `hint`
(§7.4).

### 7.6 Read path

**Phase 1 read the first three ready relays on the preference list, and its
justification is broken for phase 2.** `client/receiver.py:30` asserts
`READ_COPIES + WRITE_COPIES > RELAY_COUNT`. With seven relays, 3 + 3 > 7 is
false, so the client would fail at import. The real phase 1 argument was not
the quorum inequality anyway. It was about order along a shared preference list:
both a writer's three and a reader's three lie within the first five
positions when at most two relays are skipped, and any two three-element
subsets of five positions intersect. That argument needs the writer and the
reader to skip relays for the same reasons. Under partitions and asymmetric
reachability they do not.

**Phase 2 reads every reachable relay** ([ADR-0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)):

1. `fetch` on every roster relay at once, each with the 5 s timeout. Relays
   that are unreachable or `SYNCING` simply contribute nothing.
2. Merge the answers by `envelope_id` (unchanged), decrypt, check the
   seen-set, order, commit (unchanged).
3. Sign the acknowledgement once and send it to **every relay that
   answered**, not only those that held the records. A relay that never held
   a record still writes the tombstone (`MailboxStore.ack` already does), so
   a late copy pushed to it later is refused there too.
4. Park: `wait_for_mail` on the mailbox's **target set as this client sees
   it**, the first three relays of the preference list that are reachable
   from here. Wake on the first that returns. Phase 1 parked on one relay.
   Parking on the *primaries* was this design's first draft. The review showed
   that, on a side of a partition without them, it either stalls each message
   for the 25 s timeout or falls into a one-second error loop. A writer on the
   same side writes to the same target set, so the park wakes. The 25 s
   timeout bounds the delay when views differ.

**Why this is correct.** A `sent` record has at least one holder after two
failures (§10.1, C1). If that holder is reachable from the reader, the reader
asks it. If none is reachable, the reader is on the other side of a
partition from every holder, and no design could deliver it before the heal.
No placement view has to agree with any other.

**Cost.** Seven fetches per round per conversation. A round happens when a
park returns, which is at most every 25 s while idle. Above about fifteen
relays, read the target set plus the relays that digests show as holders
instead. That is documented as the scaling limit, not built.

### 7.7 Forgetting: acknowledgement, tombstones, TTL

Unchanged mechanisms, with one constant adjusted:

- `ack` requires the recipient's Ed25519 signature ([ADR-0018](../decisions/0018-signed-acknowledgements.md)), turns records into tombstones, and writes tombstones for ids it never held.
- Expiry at `expires_at` on every relay, whether or not acknowledged. This is
  still the guarantee R9 rests on.
- **A record's `expires_at` is capped.** A relay refuses a `store` whose
  `expires_at` is later than its own clock plus the TTL plus the grace below.
  Otherwise a buggy or hostile client could make a record live for years, and
  anti-entropy would keep spreading it, against R9.
  *Corrected 2026-12-22:* the cap applies to `store` only. This section also
  applied it to records that relays send each other. Those passed the cap when
  a client stored them, and a second check on a slower clock would refuse a
  record that is already `sent`. Between relays the expiry only has to be finite.
  A client whose clock is more than 5 minutes fast is refused: its messages stay
  `pending`, and are accepted once their expiry comes within the cap.
- **Tombstone TTL becomes 7 days plus `TOMBSTONE_GRACE_S` (5 minutes).** The
  client's message TTL **must get its own constant (7 days)**. Today
  `client/client.py:41` defines it as the tombstone TTL, so raising one would
  silently raise the other and the margin would be zero. A tombstone must
  outlive the record it guards. That held exactly in phase 1,
  with one relay's clock. Under anti-entropy, a tombstone written by one relay
  guards records whose expiry was judged by another, so a small margin
  covers clock skew. On one host the skew is negligible (A4); the margin
  costs five minutes of memory per tombstone. This is the "death
  certificate" of Demers et al., kept for a bounded time; they note that
  dropping one too early risks resurrecting the item it guarded.
- **New: tombstones spread.** Anti-entropy carries tombstones to every target
  (§7.8.2), so an acknowledgement that reached only one side of a partition
  reaches the other after the heal. ADR-0014 accepted that phase 1 could not
  do this. In phase 2 it is necessary.

### 7.8 Repair

Phase 1 had two repair mechanisms, sync on restart (R6) and hinted handoff
(R7), and deferred a third, digest comparison. Phase 2 needs all three ideas
and expresses them as one rule plus a startup step
([ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md)).

#### 7.8.1 Startup pull

A relay that starts (first boot, process restart or container restart) asks
every reachable peer for what it should hold, with `pull`. The peer answers
with every record and tombstone of the mailboxes for which the starting relay
is a primary, plus every prekey bundle, in chunks of `CHUNK_RECORDS`. It is
the phase 1 `resync`, with the roster as input.

It asks **every roster peer**, not only those its prober already marks
reachable: at boot the probe view is empty, since two successes are needed to
mark a peer reachable. The relay becomes `READY` when every roster peer has
answered or failed, or `SYNC_DEADLINE_S` (5 s) after it started, whichever
comes first. **It never
waits for a peer, and never exits for lack of one.** A relay that is alone
(the first one started, or the only one on its side) is `READY` after five
seconds and fills in later through anti-entropy.

#### 7.8.2 Anti-entropy rounds

Every `AE_INTERVAL_S` (2 s), each relay `X` takes the next reachable peer `P`
in round-robin order. One pass over every reachable peer is a **sweep**, about
12 s at seven relays. **On any change in `X`'s reachability view** (a peer
lost, a peer gained, an epoch changed), `X` runs an immediate sweep over every
peer that entered one of its target sets or changed epoch, instead of waiting
for their turn. Without this, a relay that newly *enters* a target set,
because a primary died, would wait up to six ticks (found by the review).

1. `X` collects the mailboxes it holds anything for (records or tombstones)
   for which `P` is in `X`'s target set. For each one it sends a digest:
   BLAKE2b over the sorted pairs `(envelope_id, is_tombstone)` of its
   unexpired entries.
2. `P` compares each digest with its own. For each mailbox that differs, `P`
   returns its pairs.
3. `X` pushes to `P` the records `P` lacks and `P` has no tombstone for, and
   the tombstones `P` lacks. It applies `P`'s tombstones itself, **with the
   expiry `P` sent** (corrected by ADR-0032: with an expiry of its own, two
   relays would renew each other's tombstones for ever). It fetches
   the records it lacks (`fetch_ids`) only if it is itself in its own target
   set for that mailbox.
4. Pushes return a per-record outcome (`stored`, `already_present`,
   `tombstoned`, `expired`, `full`). `stored`, `already_present` and
   `tombstoned` count as a confirmation, tagged with `P`'s epoch from the
   reply.
5. Prekey bundles go through the same exchange, over all bundles, with every
   peer (§7.10).

All of it is idempotent. `absorb` applies tombstones before records, so a
late copy never resurrects an acknowledged message.

The digest is one hash per mailbox, which is a hash tree of depth two:
mailbox hashes, then id lists only where they differ. Dynamo (§4.7),
Cassandra repair and Riak's active anti-entropy use deeper Merkle trees,
because they compare large key ranges kept on disk. Ours is a few thousand
records in memory, and a mailbox is already the natural unit of difference.
Scuttlebutt's version-vector digests need per-writer versions, and
content-addressed records do not have them.

#### 7.8.3 The drop rule

> A relay `X` deletes its copy of a record, without a tombstone, only when
> (1) `X` is not in its own target set for that mailbox; (2) that target set
> has three members; (3) all three confirmed holding the record, or a
> tombstone for it, by a push outcome or an equal digest, **within the last
> `CONFIRM_WINDOW_S` (15 s, a little more than one sweep)**, each
> confirmation tagged with an epoch that is still that relay's current epoch
> at the moment of the drop; and (4) the target set has been the same for
> `DROP_GRACE_S` (10 s).
>
> The window replaces this design's first wording, "in this round". Rounds
> are pairwise (one peer per tick), so three confirmations could never fall
> into one round, and nothing would ever have been dropped (found by the
> review).

Why this is safe is proved in §10.1, the rank argument. In short, a relay's
targets all rank above it, so drops can only lean on higher-ranked holders,
and the first-ranked holder never drops. Safety needs conditions 1 to 3 only,
with confirmations from the targets' current epochs. The confirmation window and
condition 4 keep traffic and flapping down.

Condition 2 means a relay on a side with fewer than three reachable relays
never drops anything. Condition 3 is what makes hints unnecessary: whoever
placed the copies, three relays hold the record before a fourth lets go.
Dynamo's hinted handoff states the same property: the stand-in "may delete
the object from its local store without decreasing the total number of
replicas" (§4.6). Condition 4 stops a flapping link from moving data back and
forth. The phase 1 `handoff_round`, which dropped after a single primary
confirmed, is retired: under changing views it could leave fewer than three
copies (architect, edge case 1).

#### 7.8.4 Boot epochs

A relay that restarts faster than three probe periods is never marked
unreachable. Without more, its peers would keep counting it as a holder
while it is empty: a silently lost copy. The council found this. **Every
reply carries the responder's boot epoch.** A peer that sees a new epoch
forgets every confirmation it held from the old one and starts an
anti-entropy round with it at once. That round re-creates the copies it
should hold. SWIM's incarnation numbers serve a related purpose, letting a
member's newer self override older news about it, but SWIM's are incremented
by the member to refute suspicion. Ours are random per process start, because a
relay keeps no disk state to count with.

#### 7.8.5 What each phase 1 mechanism became

| Phase 1 | Phase 2 |
|---|---|
| R6 sync on restart (`resync`) | §7.8.1, kept, bounded, never fatal |
| R7 hinted handoff (`handoff_round`) | Subsumed: a stand-in is a non-target once the primary returns, and drops by §7.8.3 |
| Digest comparison (deferred, ADR-0014) | §7.8.2, now essential |
| Re-replication after a permanent loss (did not exist; Ray restarted relays) | §7.8.2: when a target becomes unreachable, the next relay enters every holder's target set and receives the record in the next round |

**Repair time**, the window during which a second pair of failures would be
dangerous: detection (≤ 3 s), plus the immediate sweep that the reachability
change triggers, plus transfer. The estimate is under 10 s for a mailbox of a
few hundred records, and under 30 s in the worst case, if the immediate sweep
were missed and the round robin had to come round. It is measured in blueprint step S7, and
exposed as an `under_replicated` count in `status`: records `X` holds whose
target set has not confirmed three copies.

### 7.9 Partitions

The CAP choice is **AP**, as provisionally argued in [`../planning/phase-plan.md`](../planning/phase-plan.md) §2 and now decided in [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md). Gilbert and Lynch prove that availability and atomic consistency cannot both be had when messages are lost. In Abadi's PACELC terms this system is PA/EL, the class to which, he writes, "the default versions of Dynamo, Cassandra, and Riak" belong. It is safe for a specific reason. Records are immutable and named by their content, so two sides can never hold conflicting versions of a record, only different sets of records. Merging sets is a union, and the one conflicting operation, deletion, is resolved by tombstones always winning.

**What each side can do during a partition.** Seven relays; with two failed,
five remain; any **two-way** split of five leaves one side with at least
three. A three-way split of the five (2/2/1) leaves no side with three, and
then no side reaches `sent` until a heal. That is stated, not hidden. In
general a two-way split of `N − f` survivors always leaves a side with `W`
relays when `N − f ≥ 2W − 1`, so `N ≥ f + 2W − 1 = 7` for `f = 2`, `W = 3`.

| A side with… | Send | Receive | Acknowledge |
|---|---|---|---|
| ≥ 3 reachable relays | Yes, `sent` normally | Everything written on this side, and everything held on this side from before | Yes |
| 1 or 2 reachable relays | **Stays `pending`.** The copies placed are kept (early deposit) | Yes, including messages from senders on the same side that are still `pending` for them | Yes |
| 0 reachable relays | `pending` | Nothing new | — |

**The minority-side subtlety, stated before an examiner finds it.** On a side
with two relays, a message can be *received* while its sender still sees
`pending`. That is truthful: `pending` means "not yet durable against two
failures", not "not delivered". When the partition heals, the outbox's next
retry reaches three relays and the message becomes `sent`. The recipient has
already acknowledged it, so the relays that receive the retry may already hold
its tombstone, through anti-entropy or the ack-to-everyone of §7.6. **A
`store` of an id the relay holds a tombstone for succeeds** with the outcome
`tombstoned`, and that counts as a confirmation. It was phase 1's behaviour
too ("storing an id the relay … has a tombstone for, succeeds and changes
nothing", `core/ports.py`), and it is now explicit in the wire protocol
(§8.2). Without it, a message the recipient already has would never reach
`sent` and would end `not_delivered`. The seen-set absorbs any copy that gets
through first.

**Healing.** Nothing special happens. Probes succeed again, target sets grow
back to the primaries, anti-entropy rounds start immediately with the peers
that just became reachable, records flow towards the unified targets, extra
copies are dropped by §7.8.3, and tombstones from either side reach both.

**What is not promised.** Delivery across a partition *during* it, which no
design can offer; delivery of a message whose partition outlasts its TTL; and
`sent` on a side with fewer than three relays. These are the amended §5 of
the contract ([ADR-0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md)).

### 7.10 Prekey bundles

Unchanged in format and validation: a bundle is accepted only if its identity
key hashes to the UserId ([ADR-0015](../decisions/0015-how-the-cryptography-is-used.md)). Changes:

- A client publishes to every roster relay and republishes every 60 s
  (unchanged mechanism, seven relays instead of five).
- **Bundles are spread by anti-entropy to every relay**, not only to
  targets. There is one bundle per user and it is small, so every relay
  holding every bundle costs little. A relay that restarted empty gets bundles
  back through the startup pull without waiting for the owner to republish.
- Merge rule: a relay keeps the bundle it has and adds the ones it lacks.
  Without signed-prekey rotation (ADR-0015 §3), two valid bundles for one user
  carry the same keys. If rotation is ever added, a signed version number must
  come with it (Appendix A, Q8).
- **`409` under partition.** "No relay has this contact's keys" becomes "no
  relay *you can reach* has them": the contact has never been online, or was
  online only on the other side of a partition and their bundle has not
  crossed yet. Reworded in the contract amendment.
- Fix in `crypto/bundle.py`: `publish_bundle` reads `directory.relay_names`
  twice (lines 148 and 150) and zips the results with `strict=True`, which
  raises if the list changes between the reads. The fix is to take one
  snapshot. (`fetch_bundle` reads it once and is fine.)
- **Bundles are effectively never forgotten.** Each relay keeps every user's
  bundle in memory, and the startup pull and anti-entropy refill it, so a
  bundle outlives its owner's last republish for as long as any relay runs.
  A bundle is public key material, not a message, so R9 is not engaged. But
  it is stated: a user who stops using LinkChat stays discoverable. Expiring
  bundles some time after their last republish is the fix, not scheduled.

### 7.11 Concurrency inside a relay

One asyncio event loop. Work classes are separated with semaphores, as Ray's
concurrency groups did, with the same limits: client operations 256, parked
waiters 1000, peer operations 16 (Ray's `repair` group), status 16 (Ray's
`report` group). Because there is a single loop,
`asyncio.Event.set()` wakes parked readers directly. Phase 1's silent bug
came from each Ray concurrency group being its own loop in its own thread
(experiment E4), and that bug cannot occur here. The `loop.call_soon_threadsafe`
workaround is deleted.

No blocking call runs on the loop. The heaviest synchronous work is Ed25519
verification of an ack and msgpack decoding of a frame of at most 1 MiB. A
stalled loop delays probe replies, and its peers would call it unreachable;
hysteresis absorbs short stalls (§7.3). Lifeguard (Dadgar et al.) documents
this exact failure in SWIM, "slow message processing can cause SWIM to mark
healthy members as failed", and it is one more reason a false verdict must
cost only time here.

### 7.12 Security and trust

[ADR-0027](../decisions/0027-mutual-tls-between-relays.md):

| Path | Protection | Proves |
|---|---|---|
| Relay ↔ relay | **Mutual TLS** (stdlib `ssl`), certificates signed by a cluster CA, CN = relay name. Peer operations require a client certificate whose CN is in the roster | The peer is the relay it claims to be. No outsider can push tombstones (which delete mail) or records, read a `pull`, or fake a probe |
| Client → relay | **Server-auth TLS.** The client trusts only the cluster CA and checks the certificate name against the roster name it dialled | A `store` confirmation really comes from that relay, so `sent` cannot be forged by a container that answers in its place |
| Client ↔ client | X3DH + Double Ratchet, signed acks (unchanged) | Confidentiality, authenticity, and that only the recipient may acknowledge |

**Scheduling.** TLS is blueprint step S2b, on 26 December, and it is the
first item on the cut list. The transport takes an `ssl` parameter from the
start, so adding TLS changes no caller. If S2b is cut, phase 2 ships plain
TCP on the isolated network, with phase 1's threat model stated, and this
section stays as the design.

Certificates come from a script on the host, using the `cryptography` library
already in the dependencies. The CA's private key never enters a container.
Each relay mounts only its own key and certificate plus the CA certificate,
read-only. Clients mount only the CA certificate.

**What a relay can still do, stated plainly.** A relay is trusted to store
and to forget. It is not trusted to read, and cannot: everything is
ciphertext. But **tombstones travel between relays without the
acknowledgement's signature**, so a malicious *member* relay could tombstone
records on its peers and delete mail early. ADR-0018 prevents this against
outsiders and clients, not against a member relay. The fix is to carry the
signed ack credential with each tombstone so that every relay can check it.
That is blueprint candidate X2 (about 0.5 to 1 person-day, decided at S0). A
relay keeps the 129-byte credential once per acknowledged batch, and anti-entropy
carries it with the tombstones, so the receiver runs the same `check_ack`
before applying them. Without it, the honest-but-curious assumption (A7) is
stated at the defence.

**What a relay still could do with signed tombstones.** It could claim to
store a record and not keep it, or withhold one. Three copies tolerate that
from up to two relays. Proving storage needs *storage audits*: a challenge
such as "return `H(record ‖ nonce)`". ADR-0001 and research note 06 listed
them as a contribution over Session. **They are not in this design, and this
was an omission until now.** The reason they are not needed is the trust
model: an honest-but-curious relay stores what it confirms. Audits become
necessary only with Byzantine relays, together with signed tombstones and
signed membership, a threat model this project excludes (§3.2).

**What an outsider can do: fill a mailbox (found 2026-12-21; not analysed
until now).**
- `store` needs no proof, by design, so that senders stay anonymous to
  relays.
- A mailbox id is computable by anyone who knows both user ids (ADR-0007),
  and user ids are semi-public.
- So an attacker can store up to 1 000 junk records in one mailbox on every
  relay. Each relay's quota then answers `MailboxFull` to the real sender,
  whose messages stay `pending`.
- Nothing is lost, but delivery stops for as long as the junk lasts. Junk is
  not acknowledged, because the recipient cannot decrypt it, so it lasts up
  to the TTL.

Two mitigations:
1. **The recipient deletes what it cannot authenticate** (blueprint candidate
   X3, about half a day, *after* the required hardening of §7.14). Only the
   recipient may delete from its mailbox, and it can (ADR-0018). The
   recipient's client acknowledges, and so deletes, an envelope that either:
   - carries an X3DH header whose identity key does not hash to the
     mailbox's sender, which is certainly forged; or
   - **failed AEAD authentication against every session with that sender,
     and has kept failing for at least 10 minutes over at least three receive
     rounds.**

   **Only AEAD tag failures count.** These do not count, and the envelope is
   kept: a skip of more than 1 000 messages (the library's denial-of-service
   guard), a duplicate, a database error, or any other exception.

   *Corrected after the second review.* The first version counted "three
   consecutive rounds" of any failure. Rounds can come milliseconds apart
   (see §7.14, item 3), and the receive path turns every exception into
   "cannot open" (`sessions.py`). So that rule would have deleted genuine
   messages, after a transient database error or a long gap, within
   milliseconds.

   *Remaining risk.* An envelope whose skipped message key the client already
   evicted fails AEAD for good. It would be deleted, but it was unreadable
   anyway. Every deletion is logged as `junk_deleted`.

   *Prerequisites.* Tombstones must be capped (§7.14, item 2), or X3 would let
   an attacker who keeps refilling the mailbox turn the victim's own acks into
   unbounded tombstones on every relay.

   *Effect.* This restores the mailbox quickly, but an attacker can keep
   refilling it.
2. **The full fix is ADR-0007's named successor:** derive mailbox ids from the
   X3DH shared secret, so that an outsider cannot compute the mailbox id at
   all. The same change removes the relays' ability to link a pair's traffic
   over time, the privacy limit of ADR-0007 and ADR-0015. It touches the
   session set-up, since the first message is sent before any secret exists.
   It is not scheduled in phase 2, and it is stated as a limit.

### 7.13 Observability

[ADR-0028](../decisions/0028-structured-logs-and-inspection.md):

- **Logs** are JSON lines on stdout through a stdlib `logging` formatter:
  `ts`, `node`, `epoch`, `level`, `event`, then event fields.
  Events: `probe.reachable`, `probe.unreachable`, `probe.epoch_changed`,
  `roster.mismatch`, `sync.start`, `sync.done`, `ae.round`, `ae.push`,
  `ae.drop`, `store`, `ack`, `expire`, `loop.failed`.
  **Never a mailbox id** (it links a pair over time, and logs would make
  that permanent, against R9). Envelope ids appear only as an 8-character
  prefix.
- **`status`** returns phase 1's counts plus the boot epoch, the roster
  fingerprint, the reachability view, `under_replicated`, and each loop's
  last successful round.
- **`linkchat inspect <relay>`** (run with `docker exec`) prints a relay's
  status as a table. `scripts/native/status.sh` prints all seven.
- **The UI's relay view** (`GET /api/relays`) is unchanged in shape. It now
  lists the roster, and still reports `ready`, `syncing` or `unreachable`.

### 7.14 Required hardening (found by the second adversarial review, 2026-12-21)

A second review attacked the submission report and the additions written
after the first review. It found four defects that are **not optional**. Three
of them are latent bugs in the phase 1 code that is already submitted, so they
are stated here as findings, not hidden. Each is built into a step of the
blueprint (S1, S3, S4), not offered as a candidate.

1. **Relays must verify content ids.**
   - The defect today: no relay checks that `envelope_id == BLAKE2b(envelope)`.
     Only the receiving client does (`receiver.py:90`). `fetch` is open, so
     an outsider can learn a real id and store junk bytes under it on a relay
     that lacks the record: a restarted one, or a stand-in.
   - The consequences:
     - That relay then answers "already present" for the real copy.
     - In phase 2, its digest would count as a confirmation, so the drop rule
       could remove real copies and leave a `sent` message on one relay with
       no failure at all.
     - The reader's merge keeps the first copy it sees (`merged.setdefault`),
       so a junk copy can hide the real one.
   - **Fix:**
     - `MailboxStore.store` and `absorb` refuse a record whose id is not the
       hash of its bytes (`bad_request`, and a `store.bad_id` log event). Every
       relay boundary goes through them: `store`, `push`, `pull` results,
       `fetch_ids` results.
     - The receiver drops invalid copies *before* merging.
     - A confirmation therefore always means a content-verified copy, which is
       what the rank argument (§10.1) needs.
     - Cost: one BLAKE2b over 4 KB per record.
2. **Tombstones must be capped.**
   - The defect today: quotas count records only. A user can sign
     acknowledgements for any number of made-up ids in their *own* mailbox,
     because ADR-0018 allows the recipient to ack anything there. Every relay
     then stores a tombstone per id, for 7 days, so any user can grow every
     relay's memory without bound. Seven relays running out of memory together
     is far beyond two failures.
   - **Fix:**
     - Cap tombstones at 2 000 per mailbox and 100 000 per relay, evicting the
       oldest first.
     - Evicting a tombstone early is safe for what users see: at worst a late
       copy of an acknowledged message is stored and offered again, and the
       recipient's persistent seen-set discards it.
     - Tombstones beyond the cap are therefore best effort, and exactly-once
       display never depended on them.
3. **`wait` must return only on new mail.**
   - The defect today: `wait_for_mail` returns at once whenever the mailbox
     holds any record (`relay_actor.py:257`). The receive loop only yields
     (`sleep(0)`). So one envelope the recipient cannot read, and therefore
     never acknowledges, makes the client spin: fetches without pause, for up
     to the TTL.
   - **Fix:**
     - `wait` takes a digest of the ids the client expects that relay to
       still hold: those it returned, minus those just acknowledged.
     - It returns at once only if the relay holds something else; otherwise
       it parks until a new store or push arrives, or the timeout.
     - The receiver also backs off (1 s, doubling to 25 s) when a `wait`
       reports new mail and the next round commits nothing. A `wait` that
       simply times out must not trigger it, or an idle mailbox would delay
       its next message by up to 25 s.
     - This is a port change: `wait_for_mail` gains a `known` argument (§8.1).
4. **Relays learn who talks to whom at acknowledgement time.**
   - The defect today: the ack credential carries the sender's user id in the
     clear, next to the signer's public key, whose hash is the recipient's
     id (`acks.py`, ADR-0018). The first envelopes of a session also carry the
     sender's identity key (ADR-0015).
   - So a relay can name both parties of a mailbox. The behavioural contract's
     §5 says a relay "cannot tell who they are", which has been **false since
     ADR-0018**.
   - **Fix:** correct the claim, in the contract (through ADR-0030) and in the
     reports. Hiding the parties would need secret-derived mailbox ids plus an
     ack credential that does not name the sender. That is designed in §7.12
     and not scheduled.

**Added by the third review, 2026-12-21** (of the in-depth report). Items 6
and 7 were reproduced by running the phase 1 code.

5. **Every operation that returns records must be paged.**
   - The defect was in this design: a response is one frame of at most 1 MiB,
     about 250 envelopes, but a mailbox may hold 1 000. Only `pull` had a
     cursor, so a longer backlog could never be fetched and would have expired
     as `sent`, with no failure at all.
   - **Fix:** `fetch` and `fetch_ids` return at most `CHUNK_RECORDS` (128)
     records in id order, plus the last id as a cursor. The client reads every
     page before it acknowledges. It must not fetch 128 and acknowledge to
     make room: 128 unreadable envelopes would then block the rest.
6. **Relays must check the envelope's size.** Phase 1's store accepts any
   size (900 KB was stored), so the quota did not bound memory. The check of
   item 1 becomes "exactly 4 090 bytes, and the id is their hash".
7. **Relays and clients must verify the prekey signature in a bundle.**
   - The defect today: `check_published_bundle` checks only that the identity
     key hashes to the user id. That key is public, so anyone can publish it
     with a made-up prekey, and the relay accepts it. A sender who picks that
     bundle cannot start a session (`KeyAgreementException`, which the API does
     not map), so the user is unreachable to new contacts. Nothing is exposed.
   - **Fix:** `decode_bundle` also verifies the signature. The reader skips a
     bundle that fails and tries the next relay's.
8. **Bundles, connections and waits must be capped.** At most 10 000 bundles
   and 1 500 connections per relay. A `wait` over its limit is refused, not
   queued, or queued waits would use up the connections. A connection that
   sends no complete request within 5 s is closed. An outsider can still use
   up a whole relay's quota with invented mailboxes: a stated limit.

### 7.15 Configuration and parameters

**As built, 2026-12-26.** Nothing here has been tuned yet. Blueprint step S7 measures and adjusts.

**Three kinds of number.** Those that two processes must agree on are constants in
`core/constants.py` and `native/contracts.py`, and cannot be set: two processes with different
limits would refuse each other's messages. The timings that one process uses alone can be set
from its environment, and are marked **env** below. The rest are constants next to the code that
uses them. `native/settings.py` is the only module that reads the environment. It stops the
process with one line that names the variable if a value is wrong. The variables are in the
[freeze](../design/phase-2-interface-freeze.md) §6.1.

| Parameter | Value | Why this value | Trades |
|---|---|---|---|
| Relays in the roster (**env**) | 7 | Smallest N where two failures plus any two-way split leave a side with three: N ≥ f + 2W − 1 (§7.9, ADR-0025) | Memory |
| `WRITE_COPIES` | 3 | f + 1 for f = 2 | — |
| `PROBE_INTERVAL_S` (**env**) | 1.0 | Detection in seconds, 42 probes/s in total | Load vs. detection time |
| `MISSES_TO_UNREACHABLE` (**env**) | 3 | Absorbs a pause of a busy process | Detection ≈ 3 s |
| `HITS_TO_REACHABLE` (**env**) | 2 | Stops a link that comes and goes from flipping target sets | Heal noticed ≈ 2 s |
| `SYNC_DEADLINE_S` (**env**) | 5.0 | A relay alone must not wait | Unavailability after start |
| `REPAIR_INTERVAL_S` (**env**) | 2.0, one peer each time | Each pair meets every ~12 s at N = 7, and at once after a change | Traffic vs. repair time |
| `POLL_INTERVAL_S` (**env**, client) | 1.0 | A new message shows within about a second | Load vs. delay |
| `QUARANTINE_S` (client) | 3.0 | About one detection period | — |
| `MAX_FRAME_BYTES` | 1 MiB | Bounds memory per connection | Chunking |
| `CHUNK_RECORDS` | 128 | ≈ 540 KB per frame at 4 KB envelopes | — |
| `MESSAGE_TTL_S` | 7 d, and 5 min of grace for clocks that disagree | ADR-0006 | — |
| Quotas | 1 000 per mailbox for a sender, 8 000 for repair, 50 000 in total | A relay that refused a copy of a `sent` message would leave it on fewer than three | — |
| `MAX_LOOP_FAILURES` | 10 | Long enough for a passing fault | — |

**How long a call may take** is decided in one place, the table `OPS` of `native/contracts.py`, and
applied by the transport. No caller adds a limit of its own.

| Call | Limit | Why |
|---|---|---|
| `probe` | 0.5 s | Far above a healthy round trip on one host |
| `fetch` | 2 s for each | A round of reading waits for the slowest relay |
| `status` | 2 s | The panel must show soon that a relay is gone. It was 5 s until 26 December |
| `store`, `ack`, `publish_prekeys`, `get_prekeys` | 5 s | ADR-0005 |
| Between relays | 2 s | Small, or in chunks |

Gone since 21 December: `DROP_GRACE_S`, `CONFIRM_WINDOW_S` and the lifetime of tombstones, with the
mechanisms they belonged to (ADR-0033).

---

## 8. Interface design

> **Corrected 2026-12-22 by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md).**
> Build against [`../design/phase-2-interface-freeze.md`](../design/phase-2-interface-freeze.md)
> and the code it points to, not against §8.2. It is kept as the design record,
> and S8 brings it to *as built*. §8.1 describes the code as it is.

### 8.1 The ports (`core/ports.py`)

**As built, 2026-12-26.** The exact signatures are in the code, and `tests/test_interface_freeze.py`
fails if one changes. This table says what each port is for and what changed since phase 1.

| Port | For | Changed since phase 1 |
|---|---|---|
| `RelayDirectory` | A client that needs a relay | `relay_names` is the roster, not a constant |
| `RelayGateway` | What a client can ask of one relay: `store`, `fetch`, `ack`, `publish_prekeys`, `get_prekeys`, `status` | `wait_for_mail` is gone: a client asks once a second (ADR-0033). `fetch` takes the ids to skip, and **no credential**: no relay ever checked one, and it was never sent. `status` adds the epoch, the fingerprint, what the relay can reach and `under_replicated` |
| `RelayPeers` | What a relay can ask of another: `probe`, `pull_page`, `digest`, `push`, `fetch_ids` | `pull` has pages. The last three are for repair. `handoff` is gone, and so is `Record.hint` |
| `Clock` | The time | Nothing. Tests move it by hand |
| Errors | Every one is a `RelayError` | New: `RosterMismatch`, `BadRequest`, `RelayBusy`, `Unauthenticated` |

A gateway limits the time of its calls. Code above a port therefore has no timeouts, and a caller that
asks every relay uses `ask_every_relay` in `core/ask.py`.

### 8.2 The wire protocol

[ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md). One TCP connection carries one request and one response, over TLS once blueprint step S2b lands, and plain TCP if it is cut.

```
frame    = length:u32 big-endian | body:msgpack          (length ≤ MAX_FRAME_BYTES)
request  = {"v": 1, "op": str, "id": u64, "from": str, "body": map}
response = {"v": 1, "id": u64, "epoch": u64, "ok": true,  "body": any}
         | {"v": 1, "id": u64, "epoch": u64, "ok": false, "err": code, "msg": str}
```

Frames are read with `StreamReader.readexactly`, which raises
`IncompleteReadError` on a short read, so a truncated frame is an error,
never a partial message. msgpack is used with `raw=False` and
`strict_map_key=True` (its defaults), and with `max_buffer_size` set to
`MAX_FRAME_BYTES` rather than its 100 MiB default.

| Op | Caller | Body → result | Errors |
|---|---|---|---|
| `store` | client | record → `stored` / `already_present` / `tombstoned` (all three are a confirmation) | `full`, `bad_request` (also when `expires_at` is beyond now + TTL + grace) |
| `fetch` | client | mailbox, cursor → at most 128 records, next cursor | `syncing` |
| `ack` | client | mailbox, credential, ids → removed count | `credential` |
| `wait` | client | mailbox, timeout_s → bool | `syncing` |
| `publish_prekeys` | client | user, bundle → ok | `bundle` |
| `get_prekeys` | client | user → bundle or nil | — |
| `status` | anyone | — → RelayStatus | — |
| `probe` | relay | roster fingerprint → roster fingerprint | `roster_mismatch` |
| `pull` | relay | for_relay, cursor → records, tombstones, bundles, next cursor | `roster_mismatch` |
| `digest` | relay | {mailbox: hash}, {user: hash} → differing pairs | `roster_mismatch` |
| `push` | relay | records, tombstones, bundles → per-record outcomes | `roster_mismatch` |
| `fetch_ids` | relay | mailbox, ids (at most 128) → records | `roster_mismatch` |

There is **no administrative operation**. The transport's fault table
([ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md))
is configured only through the container's environment at start. An
unauthenticated operation that can drop links would itself be an attack
surface.

Rules: an unknown `v` or `op` is `bad_request`. Peer operations without a
roster certificate are `unauthenticated`. Every field is validated into the
core's frozen dataclasses at the boundary, and nothing is ever unpickled.
Error codes map one-to-one onto the core's exceptions, so `linkchat.core`
still sees only its own errors.

### 8.3 The client HTTP API

Unchanged ([`../design/behavioral-contract.md`](../design/behavioral-contract.md) §2), except the wording of `409` (§7.10, ADR-0030).

---

## 9. Data design

**As built, 2026-12-26.**

| Where | What | Lifetime |
|---|---|---|
| Relay memory: `MailboxStore` | Envelopes by mailbox, with their expiry, and one key bundle per user | An envelope until it is acknowledged or expires. All of it is lost on restart, by design |
| Relay memory: `Reachability` | Per peer: reachable or not, answers in a row against that, last epoch | Process lifetime |
| Relay memory: `ConfirmationBook` | Which peer confirmed which envelope, and in which run. Only for `under_replicated` | What the relay no longer holds goes at each visit; what a peer confirmed goes when it restarts |
| Relay disk | **Nothing** | — |
| Any process: placement of the last 65 536 mailboxes | Calculated from the id and the roster, so it is never out of date | Process lifetime |
| Client SQLite: `History` | Identity, ratchet sessions, outbox, seen messages, history | Permanent. The only store of record |
| Client memory | The ids it could not open, relays that did not answer lately, and one task per conversation in which a message waits | Process lifetime. All of it can be calculated again |

A sent message and the ratchet step that sealed it are saved in one transaction (`queue_sealed`). So
are a received message and the step that opened it (`commit_opened`). There is no other way to write
a message, so a client that is killed at any moment never has one without the other.

---

## 10. Fault-tolerance analysis

### 10.1 The claims, and why they hold

| # | Claim | Argument |
|---|---|---|
| C1 | **Durability.** A `sent` record survives any two simultaneous failures, of relay processes, relay nodes, or one of each | At `sent` it has three holders. Copies leave a holder only by ack, by TTL, or by the drop rule, which requires three other confirmed holders, so outside acks and TTL the holder count never falls below three except by failures. Two failures leave at least one. A restart cannot hide a lost copy, because confirmations are tied to epochs (§7.8.4) |
| C2 | **Repair.** After failures, every surviving record returns to three holders, provided some holder can reach three relays | Every holder runs anti-entropy against its target set, which has three members whenever three relays are reachable. Measured as repair time in S7 |
| C3 | **Visibility.** A reader finds every record held by a `READY` relay it can reach | It asks every relay it can reach (§7.6). A relay that is `SYNCING` accepts stores but refuses reads, for at most `SYNC_DEADLINE_S`. A record held *only* there is visible after that, or through the other holders |
| C4 | **No resurrection.** An acknowledged message never reappears | Tombstones are checked first on `store` and `absorb`. They spread by ack-to-everyone and by anti-entropy. They outlive their records by the grace margin. The seen-set absorbs whatever gets through anyway |
| C5 | **Exactly once, in order, in both histories** | Unchanged client mechanisms |
| C6 | **Partition.** Every side with three reachable relays can send and receive; after the heal, both sides converge on the union with acknowledgements applied | §7.9 |
| C7 | **R9.** No relay becomes an archive | Memory only, TTL, no history operation. Anti-entropy exchanges only unexpired, unacknowledged records and tombstones, so it can delay forgetting by at most one round and never revives anything. `expires_at` is capped at store time, so no record can be given a longer life (§7.7). Prekey bundles are kept indefinitely, as public key material, not messages (§7.10) |

**Why the drop rule cannot take a record below three holders: the rank
argument.** This is the proof behind C1, and the second reason the roster is
static.

1. A relay always counts itself as reachable. So if relay `D` is not in its
   own target set, then by the definition of the target set (the first three
   *reachable* names in preference order), all three of `D`'s targets **rank
   above `D`** on the mailbox's preference list.
2. The preference list depends only on the roster, so ranks are the same for
   every relay, under any view and any partition.
3. Suppose that, with no failures, a record ends with fewer than three
   holders. Let `D` be the highest-ranked relay whose last action on the
   record was a drop. When `D` dropped, three relays ranked above `D` had
   confirmed holding it.
4. None of those three can have lost it since. A drop would make one of them a
   higher-ranked last dropper, contradicting the choice of `D`. A restart is a
   failure, and the epoch tag exposes it. So all three still hold it: a
   contradiction.

Each failure removes at most one holder, so two failures leave at least one.

Two consequences. No cycle of relays can drop by relying on each other,
because each would have to rank above the other. And the relay ranked first
on the preference list never drops. The argument does not need confirmations
to be fresh, or views to agree. The confirmation window and `DROP_GRACE_S`
exist to limit traffic and flapping, not for safety. It does need every
confirmation to be of a **content-verified** copy (§7.14, item 1): a relay
that "holds" junk under a real id is not a holder. It *does* need the shared ranking,
which is why a gossiped roster, whose two sides could rank differently, was
rejected ([ADR-0021](../decisions/0021-static-relay-roster.md)).

C1 rests on one engineering assumption: that three *distinct relays* means
three distinct failure domains. Here that holds by construction, one relay
per container. If several relays ever shared a container or a host, placement
would have to know about it.

### 10.2 Element by element

| Element that fails | What notices | What recovers | Effect on users |
|---|---|---|---|
| Relay process (`kill -9`, OOM, crash) | Peers' probes (≤ 3 s), or sooner via a changed epoch if Docker restarts it | Its targets' holders re-create its share; if restarted, it pulls and is refilled | None; calls in flight fail over by timeout |
| Relay container (`docker kill`) | Peers' probes (≤ 3 s) | Re-replication onto the next relay of each preference list | None |
| A background loop inside a relay | The loop supervisor | Restarts the loop; exits the process after 10 consecutive failures | None |
| Client process or container | The user | Restart on the same volume (unchanged) | That user is offline |
| The certificate files | The relay refuses to start | The operator remounts them | That relay is down, which is a node failure |
| Docker DNS | Names do not resolve, so every relay looks unreachable | Docker | Equivalent to a total partition, outside the fault model (as the Docker host is) |

There is no row for a head, a seed, a coordinator or a leader, because none
exists. The methodology's "identify a single point of failure" now has the
honest answer: **the Docker host and its network**, which no design in this
course removes.

### 10.3 Combinations that matter

| Combination | Outcome |
|---|---|
| Two primaries of a mailbox die | The third primary holds every confirmed record. Within one detection period the next two reachable relays enter the target set, new writes go to them, and old records are pushed to them. Three copies again |
| A primary dies, and the stand-in that covered for it dies later | After the first death the record was re-created on the next target, so the second death is a single failure against three copies |
| A relay restarts within one probe period while it was one of three holders | Its epoch changes. The confirmations it gave are void and holders push to it again. The copy count is never overstated |
| Two relays die, then the five survivors split 3/2 (the council's red-flag scenario) | The 3-side sends (`sent`) and receives. The 2-side's sends stay `pending` but are deposited and readable on that side. After the heal, union, then three copies on the unified targets |
| A writer on side A and a reader on side B, record written during the partition | Not delivered until the heal. Delivered after it, within the TTL |
| Sender's client killed mid-send, and one relay killed | Unchanged from phase 1: the outbox resends, and idempotence absorbs duplicates |
| Recipient's client killed between commit and ack, and a partition | Unchanged: the message is fetched again after restart and the seen-set drops it. The ack reaches the other side by anti-entropy after the heal |
| An asymmetric link: the client reaches A, A reaches nobody | A's confirmation counts, and A keeps its copy, since its target set has fewer than three members and it never drops. The other two copies the client placed are elsewhere |
| A misconfigured relay with a different roster | Refused for every peer operation; its own placement is wrong only for its own clients; visible in `status` and the logs |

### 10.4 Edge cases new in phase 2

Phase 1's eighteen edge cases ([`../design/fault-tolerance.md`](../design/fault-tolerance.md) §6) still apply, with these exceptions:
- Cases 7 (Ray has not noticed a death yet), 8 (no node has room to restart) and 17 (the bootstrap runs twice) were about Ray and are gone.
- Case 5 (a restarted relay is empty) still holds, and is now handled by boot epochs (P1 below).
- In case 11, quotas remain, but no memory monitor restarts an overfull relay. An out-of-memory kill is a process failure.

These are new:

| # | Case | What happens | What it costs |
|---|---|---|---|
| P1 | A restart faster than detection | The epoch changes and confirmations are voided (§7.8.4) | One immediate anti-entropy round |
| P2 | A stale confirmation from an earlier incarnation | Cannot count: confirmations are tagged with epochs | — |
| P3 | A flapping link | Hysteresis (3 misses, 2 hits) and `DROP_GRACE_S` | Extra copies held for seconds |
| P4 | An asymmetric partition | Local views; drops need three targets | More copies than needed until the heal |
| P5 | A minority side | Sends stay `pending`, deposited, deliverable on the side | The recipient can see a message its sender sees as `pending` |
| P6 | A partition longer than the TTL | The message expires on the relays | Stated limit, as in phase 1 |
| P7 | A bundle on the other side of a partition | `409`, reworded | The user waits for the heal |
| P8 | Quotas filled by foreign records in a long partition | `MailboxFull`, so the message stays `pending` | Delay, not loss |
| P9 | Clock skew between relays | Tombstone grace margin | Five minutes of memory |
| P10 | An ack that reached only one side | Tombstones cross at the heal | Records live on the other side until then; the seen-set absorbs them |
| P11 | A second pair of failures during re-replication | Copies can drop to one in that window, and a third failure there loses data | `under_replicated` and the measured repair time make the window visible. Stated limit: two *simultaneous* failures, not two pairs inside one repair window |
| P12 | A misconfigured roster | `roster_mismatch` | One relay out of service |
| P13 | A TCP connection that hangs after a network disconnect | Every call has a timeout, and a connection carries only one call | — |
| P14 | A container's IP changes on reconnect | Names are resolved per connection | — |
| P15 | A relay alone at start | `READY` after 5 s, filled later | Five seconds of `syncing` |
| P16 | A container attached to both partition networks | Bridges the split; `partition.sh` refuses to leave one attached to both | — |
| P17 | A client partitioned from every relay | Sends `pending`, nothing received; the relay view shows all `unreachable` | — |
| P18 | An event-loop stall in a relay | Looks like a short outage to its peers | Extra copies; no loss |
| P19 | A malicious member relay forging tombstones | Possible (§7.12) | Stated limit; signed tombstones designed but not scheduled |
| P20 | Every relay wiped at once | Beyond two failures. Undelivered mail is lost, and both histories are intact (unchanged) | Stated limit |
| P21 | A relay killed within ten seconds of starting, with the restart policy on | Docker does not restart it (the policy needs ten seconds of uptime) | Treated as a node failure; tolerated |
| P22 | **A persistent asymmetric view.** `X` is not in its own target set, but `Y`, which cannot see a relay ranked above `X`, counts `X` as a target. This happens, for example, in Jepsen's ring of majorities | `Y` pushes the record to `X` every sweep; `X` drops it again after `DROP_GRACE_S`. The copy oscillates and `Y`'s `under_replicated` never reaches 0 | Traffic, not safety (the rank argument holds). Stated, and visible in `status`. A drop cooldown per mailbox is the mitigation, if S7 measures it as a problem |
| P23 | **Changing the roster while mail is in flight** (churn with new relay identities, F18) | Without candidate X1: unsupported, because a naive rolling restart loses records with no failure. With X1: one relay at a time, waiting for repair in between (§7.2) | Decided at S0. Churn *under the same names* (relays killed and replaced) is always supported |
| P24 | A three-way split of the survivors (for example 2/2/1 of five) | No side reaches `sent` until a heal | Stated: the guarantee covers two-way splits (§7.9) |
| P25 | **An outsider fills a mailbox** with junk up to its quota, on every relay | Real senders get `MailboxFull` and stay `pending`; nothing is lost | Delivery blocked while the junk lasts. Candidate X3 lets the recipient delete envelopes that keep failing AEAD authentication against every session with the sender for at least 10 minutes. Secret-derived mailbox ids are the full fix, not scheduled (§7.12) |
| P26 | **A relay confirms a store but does not keep the record** (Byzantine) | Outside the honest-but-curious model (A7). Up to two such relays are absorbed by the three copies | Storage audits would detect it; not built, and not needed under A7 (§7.12) |
| P27 | **An outsider stores junk under a real envelope id** on a relay that lacks the record | **Latent in phase 1:** the relay would answer "already present" for the real copy, its confirmation could license drops, and the reader's merge could keep the junk | Fixed by required hardening: relays verify the content hash on every write path, and the reader drops invalid copies before merging (§7.14, item 1) |
| P28 | **A user signs acknowledgements for made-up ids** in their own mailbox | **Latent in phase 1:** one tombstone per id on every relay, with no cap, so relay memory grows without bound | Fixed: tombstone caps with oldest-first eviction; the client's seen-set keeps display exactly-once (§7.14, item 2) |
| P29 | **An envelope the recipient cannot read** stays until its TTL | **Latent in phase 1:** `wait` returned at once while it was held, so the receive loop spun | Fixed: `wait` takes a digest of known ids; the receiver backs off after an empty round (§7.14, item 3) |

### 10.5 What each decision gains and loses

| Decision | Gains | Loses |
|---|---|---|
| AP, sloppy three-copy quorum | Every side with three relays keeps working; no consensus | No `sent` on a side with fewer than three relays; cross-side delivery waits for the heal |
| Static roster | Identical placement everywhere, under any partition | Growing the tier needs a configuration change |
| All-to-all probing | Local truth, heals by itself, about 60 lines | O(N²) probes; a scale limit around a few dozen relays |
| Read every reachable relay | Correct with no view agreement; the syncing gate no longer matters for correctness | O(N) fetches |
| Converge-to-targets with a three-confirmation drop | One rule replaces handoff, re-replication and digest repair; copies never fall below three by our own action | More traffic and code than phase 1's handoff |
| No supervisor | Nothing new to defend | Process restart depends on Docker's policy, when enabled |
| Mutual TLS | Outsiders cannot push tombstones or fake `sent` | Certificate handling; member relays are still trusted with tombstones |
| One request per connection | No stale connections across partitions, simple code | A TLS handshake per call |
| Seven relays | Survives two failures plus any two-way split | About 0.5 GB of RAM for the tier (to be measured) |

---

## 11. Impact on the behavioural contract

The contract was frozen on 2026-11-26 with the expectation that it would need
**no change** when Ray was removed (its §6). That held for the Ray removal
itself: no operation, state or guarantee mentions Ray. **One change is
needed, and it is forced by the new partition requirement (E8), not by
removing Ray.** Its §7 says such a change is a finding to report, so it is
reported here and proposed in
[ADR-0030](../decisions/0030-behavioral-contract-amendment-for-partitions.md):

1. **§4, a new guarantee 8, partitions:** "During a network partition, a user
   whose client can reach at least three relays can send, and messages reach
   `sent`. A recipient on the same side receives them normally; a recipient
   on the other side receives them after the partition heals, within the
   TTL. Neither the partition nor its healing loses or duplicates a message."
2. **§4, guarantee 2:** "no two relays or relay nodes" gains "with no
   component exempt".
3. **§5:** the row "Partition tolerance: not promised" is replaced by two
   limits: `sent` on a side with fewer than three reachable relays (messages
   stay `pending`, and may still be delivered on that side); and delivery
   across a partition while it lasts.
4. **§2, `409`:** "no relay has this contact's prekey bundle" becomes "no
   relay this client can reach has it".

`sent`, the four delivery states, every route, and the relay view's states are
unchanged. The amendment is applied to the contract only when the team accepts
the ADR (blueprint step S0).

---

## 12. Verification

### 12.1 Test layers

**As built, 2026-12-30.**

| Layer | What | Speed |
|---|---|---|
| Structure | What each part imports, and what each program loads when it starts: `test_core_is_ray_free.py` and `test_import_boundaries.py` | seconds |
| Unit | One module through its interface: placement, the store, the order of a conversation, frames, the prober, settings | ms |
| Cluster in one process | `tests/fakes/transport.py`. **Seven real `RelayNode`s**; only the network between them is fake. It loses, delays and repeats calls, cuts single links, kills relays and restarts them empty. Time moves only when the test says so | ms |
| Seeded fuzz | Real clients on that cluster. One test has random pairs of failures. The other has partitions of four shapes, and two more failures as soon as repair says that it has finished. Every `sent` message must be shown exactly once | seconds |
| Real sockets | Servers and relays on localhost, with the fault file of the transport | seconds |
| Containers | `scripts/native/` against Docker, with real network partitions | minutes (S6) |

**Why the relays of the cluster are real.** Until 26 December the cluster was a second, simplified
relay written for the tests. A relay that kept nothing passed all 40 rounds of the fuzz, because the
fuzz never ran it. The same bug now makes all 41 fail.

The phase 1 fuzz harness caught a planted bug at seed 21. The one with
partitions gets the same check: with repair made to stop at two copies,
37 of 48 seeds fail.

The partition shapes are taken from Jepsen's nemesis library, which partitions
by `iptables` rules: halves, a single isolated node, a "bridge" node that sees
both halves, and majorities arranged in a ring. The fake transport reproduces
all four (`tests/fakes/links.py`). The Docker-network scenarios reproduce the first two, which is all
symmetric network moves can do.

### 12.2 Container scenarios, with the methodology's ids

| Scenario | F-id | Pass when |
|---|---|---|
| `baseline` | F0 | Messages sent and received, both histories equal |
| `two-processes` | F1, F2 | Two relay processes killed together; sending continues; nothing lost |
| `two-nodes` | F1 | Two relay containers killed together |
| `one-of-each` | F1 | One process and one container |
| `restart-fast` | F2 | A relay process restarted within one probe period; the epoch change triggers a refill; no copy overstated |
| `send-while-down`, `recipient-offline`, `client-mid-send` | F0, F8 | As in phase 1 |
| `minority-partition` | F5 | {2 relays + client B} split from the rest: B's sends `pending`, A's `sent`; after heal everything delivered once |
| `symmetric-partition` | F6 | 3/4 split with one client per side: both sides `sent`; after the heal each receives the other's |
| `heal-and-reconcile` | F7 | After either partition: three copies of every record, tombstones everywhere, counts in `status` |
| `two-down-then-split` | F5 + F1 | The council's red-flag scenario (§10.3) |
| `two-and-then-two` | F1 | Two relays die, the others repair, and two more die: the message is delivered from copies that only the repair made |
| `task-failure` | — | The repair of a relay always fails while another relay dies: it ends by itself, and nothing is lost |
| `long-backlog` | F16 | 1 000 messages wait for an offline user, who collects them with two relays dead |
| `duplicate-and-replay` | F9, F21 | The transport table duplicates calls; nothing is shown twice |
| `slow-and-lossy` | F3, F4 | The transport table adds delay and loss on chosen links |
| `overload` | F16, F17 | Quotas reached; messages stay `pending`; backoff observed |
| `unauthorized` | F20 | A container without a certificate calls `push`: refused (needs S2b; otherwise tested on the fake transport) |
| `wipe-all-relays` | — | Both histories intact (R7, R9) |
| `churn-same-names` | **F18** | While a client sends continuously, relays are killed and replaced by fresh containers under the same names. **Before each kill, the script waits for `under_replicated` to reach 0 on every relay**, so that each replacement is a single failure with repair finished. A fixed 20 s pace would not guarantee that, since repair can take up to 30 s (§7.8.5). The scenario runs for several minutes, never with more than two down at once. Every message reaches `sent`, both histories match, and `under_replicated` returns to 0 after each replacement. Always built (S6) |
| `churn-new-relay` | **F18** | While sending: add `linkchat-relay-7` with the scripted transition, then remove `linkchat-relay-2` the same way. Nothing lost or duplicated; placement fingerprints agree at the end. **Only if candidate X1 is built** |
| `mailbox-spam` | — (security) | An unauthenticated container fills one mailbox to its quota on every relay. Senders stay `pending` and nothing is lost; with X3, the recipient's client deletes the junk and delivery resumes |

F10 to F12 are covered at the fake-transport layer. F13 to F15 and F19 do not
apply: there are no transactions and no leader, and the merge is a set union.
That has been stated since phase 1. **F18 (churn)** was missing from this
table until 2026-12-21. It is now covered by `churn-same-names` always, and by
`churn-new-relay` if X1 is built. Without X1, churn that brings in a *new*
relay identity is a stated limit.

### 12.3 Measurements for phase 3

Taken in blueprint step S7 and recorded under `docs/experiments/`:
- detection time;
- repair time (until `under_replicated` reaches 0);
- startup time to all `READY`;
- send latency p50, p95 and p99 under a concurrent multi-client workload;
- time to converge after a partition heals;
- memory per relay;
- lines of code per mechanism.

The Ray-side counterparts are measured in blueprint step S9 (31 December), on
the Ray system rebuilt from the `phase-1-submission` tag (`3887ae9`), with the
same workload script. Phase 3 is the fallback if the rebuild fails
([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)). Recovery time
(~31 s for a node, ~1.3 s for a process) and startup time (~40 s) are already
measured.

---

## 13. Code change map

**Phase 1 to phase 2, as built on 2026-12-30.** What each module is for is in §5.4.

| File | What happened to it |
|---|---|
| `core/roster.py` | New. Replaces the constants `RELAY_COUNT` and `RELAY_NAMES` |
| `core/ring.py` | Takes the names of the relays. New `target_set`. Remembers each placement |
| `core/mailbox.py` | Takes the names and a clock. Checks the hash and the size of what arrives. Gains the key bundles, the comparison for repair, and the pages for another relay. Loses tombstones |
| `core/repair.py` | `resync` has a deadline and never ends the relay. `Repair` replaces `handoff_round` |
| `core/repair_plan.py` | New: the decisions of repair, without calls or clock |
| `core/replication.py` | Takes the roster from the directory. Counts only relays that kept the message |
| `core/ask.py` | New. Three modules had their own copy of "ask every relay at once" |
| `core/digests.py`, `core/loops.py` | New. The second was part of the Ray actor |
| `core/client/ordering.py`, `held.py` | The order is one pass over the messages, and says when it will change by itself. The waiting has a module of its own |
| `core/client/history.py` | One way to write a message sent, and one for a message received |
| `core/client/receiver.py` | Reads every relay, once a second. No parked calls |
| `core/client/channel.py`, `core/client/identity.py`, `core/mailbox_ids.py` | Moved, without changes in what they do, so that the cryptography does not import the client ([ADR-0036](../decisions/0036-the-client-uses-the-cryptography.md)) |
| `linkchat/native/` | New: everything that Ray did (§5.5) |
| `client_app/__main__.py` | Uses the native directory. Its settings come from `native/settings.py` |
| `linkchat/ray_runtime/` | Deleted. It is kept on the branch `ray-prototype` |
| `tests/fakes/` | One clock for every test, partitions by link, and real relays |
| `Dockerfile`, `docker/`, `scripts/native/` | An image without Ray, and the scripts that start, stop, kill and split |

---

## 14. Risks

| Risk | Likelihood | Effect | Mitigation | Early signal |
|---|---|---|---|---|
| F18 (churn) is graded in phase 3, and new relay identities are unsupported without X1 | Low (revised 2026-12-21): the campaign uses only disclosed scenarios, and the methodology warns against inventing elements to satisfy one | An examiner asks how to add a relay | `churn-same-names` covers the churn our design has; X1 is designed (§7.2) and explained in the defence, not built | — |
| An outsider blocks a mailbox by filling it (P25) | Low in a demo; real in a deployment | Availability, not loss | X3 (recipient deletes junk), and the limit stated; secret-derived mailbox ids named as the fix | — |
| The build is not finished in time | Low to medium (revised 2026-12-21): the report is due on 1 January, but the system is defended on 1 February | A weak campaign or defence, which are 35% of the mark | December dates kept as targets; feature freeze on 17 January; the last two weeks for the campaign and rehearsals (blueprint §4) | S5 not merged by 10 January |
| Anti-entropy has a subtle durability bug | Medium | Graded guarantee false | Pure functions, a seeded fuzz with a planted bug, a dedicated reviewer | Fuzz fails |
| Docker Desktop port publishing breaks when a client container changes networks | Unknown | The partition demo loses a client UI | Check on S6's first day; fallback: partition clients with the transport table | Spike result |
| False suspicion under laptop load | Medium | Data movement, slower sends | Hysteresis; no blocking work on the loop; tune in S7 | `probe.unreachable` with no kill |
| TLS does not fit | Medium | Weaker trust story | Scheduled on 26 Dec (S2b), and the first cut if the critical path slips. Otherwise plain TCP with phase 1's threat model stated, and F20 tested on the fake transport | S1 or S2a not merged by the end of 23 Dec |
| A holiday absence (Q1) | Unknown | A track stalls | Steps are sized to be picked up cold | — |
| The examiners read Docker's restart policy as delegated supervision | Low | Mark | Correctness never depends on it; demo with it off (ADR-0026) | Q4 answer |

---

## 15. Former decisions this design challenges

The user allowed any earlier decision to be challenged with justification.
These are, each with the reason. None is changed silently: each is a
proposed ADR, or an amendment noted in the original.

| Earlier decision | Challenge | Replaced by |
|---|---|---|
| [ADR-0005](../decisions/0005-three-copies-before-sent.md): five relays; read the first three ready; "not partition-safe" | The rule survives (three distinct confirmations); the count and the read do not | 0020, 0025 |
| [ADR-0014](../decisions/0014-phase-1-scope-cuts.md): digest comparison deferred | Partitions make divergence normal; tombstones must cross | 0024 |
| `core/client/receiver.py:30`: `READ_COPIES + WRITE_COPIES > RELAY_COUNT` | False at seven relays, and not the real phase 1 argument | 0025 |
| Phase 1's "a relay exits after failed syncs" (`relay_actor.py`) | Crash-loops an isolated relay during a partition | §7.8.1 |
| The `SYNCING` gate as a correctness requirement ([`fault-tolerance.md`](../design/fault-tolerance.md) §5) | Reading every relay makes it unnecessary for correctness | §7.1, §7.6 |
| `repair.handoff_round`: drop after one primary confirms | Unsafe once views change | 0024 |
| Middleware map: "a dead relay is gone; a new container is a new relay" | A restarted relay under the same name is cheaper and is not a distributed decision; identity (name) and incarnation (epoch) are separate | 0026 |
| ADR-0001 and the phase plan: "SWIM-style gossip" membership | Not needed at seven relays, and gossiping liveness is harmful under partitions | 0021, 0022 |
| [`architecture-options.md`](../design/architecture-options.md) §5: option D gossip flooding as the partition fallback | Sloppy writes already reach any reachable relay; flooding would blur what `sent` counts | 0020 |
| ADR-0001: "mutually distrusting relays" | Only partly delivered: relays authenticate each other, but still trust each other with tombstones | 0027 |
| ADR-0006: tombstone TTL equal to the record TTL | Needs a skew margin once tombstones cross relays | §7.7 |
| The behavioural contract §5: "partition tolerance not promised" | Required now | 0030 |
| ADR-0013: "phase 2 … then removes `ray_runtime`" | Kept, with "tag first, measure from the tag in phase 3" added | 0031 |
| Phase 1's relay refusing `store` while `SYNCING` (`_require_ready`) | A store is a real copy; refusing it only pushes the writer down the list. Reads are still refused while syncing | §7.1 |
| This document's own first draft: a rolling roster change | Lost mail with no failure (adversarial review) | §7.2: unsupported, unless the two-roster transition (X1) is built: one relay at a time, with repair in between |
| ADR-0001 and research note 06: storage audits as a contribution over Session | **Dropped silently in this document's first versions; now explicit.** Not needed while relays are honest but curious; needed only with Byzantine relays | §7.12, P26 |
| Phase 1's relay accepting any id for any bytes, keeping tombstones without a cap, and `wait_for_mail` returning at once while the mailbox holds anything | Three latent bugs in the submitted phase 1 code, found by the second review: junk under a real id, unbounded tombstone memory, and a spinning receive loop | §7.14, items 1 to 3; built in S1, S3 and S4 |
| The behavioural contract §5: a relay "cannot tell who they are" | False since ADR-0018: the ack credential names the sender, and its key hashes to the recipient | §7.14, item 4; ADR-0030, change 5 |
| ADR-0007's named successor: mailbox ids derived from the X3DH secret | Not taken in phase 2. It is also the full fix for the mailbox-filling attack found on 2026-12-21, which strengthens the case for it later | §7.12, P25 |

---

## 16. Traceability

| Requirement | Mechanism | Evidence |
|---|---|---|
| R3, R4 | Sloppy three-copy write, convergence to targets | Fuzz; `send-while-down`, `recipient-offline` |
| R5 | Vector clock (unchanged) | Existing tests; histories compared after every scenario |
| R6 | Content ids, idempotent store, seen-set, tombstones | `duplicate-and-replay` |
| R7 | SQLite (unchanged) | `wipe-all-relays` |
| R8 | E2E crypto, signed acks, TLS between nodes | `unauthorized`; existing crypto tests |
| R9 | Memory only, TTL, no history op, C7 | Relay counts after ack and expiry |
| R10 | C1, C2, epochs | `two-*`, `one-of-each`, `restart-fast`, fuzz |
| R11 | AP, union merge, tombstones, read everyone | `minority-partition`, `symmetric-partition`, `heal-and-reconcile`, `two-down-then-split` |

---

## Appendix A: assumptions and open questions register

Every assumption made, and every question this design could not answer by
reading the repository or the sources. Nothing here was guessed into the
design: each is either harmless whichever way it goes (marked so), or
blocks a step, which is named.

### A.1 Assumptions

| # | Assumption | If wrong | Checked by |
|---|---|---|---|
| A1 | Two developers, phase 1's tracks | Re-split the blueprint | **Confirmed by the team, 2026-12-21**; who takes which track is set at S0 |
| A2 | No phase 2 code yet; both developers available every day from 22 December to the end of 1 January | — | Verified from git; availability confirmed by the team, 2026-12-21 |
| A3 | Python 3.12, asyncio | — | ADR-0019 |
| A4 | One host, shared clock | Increase the tombstone grace | Topology |
| A5 | msgpack, `cryptography` and `ssl` are allowed libraries | Swap msgpack for our own codec (half a day) | Methodology wording, quoted in ADR-0019 |
| A6 | Docker DNS and the local restart policy are infrastructure | Correctness is unaffected (§7.1); only the demonstration changes | Q4 |
| A7 | Relays honest but curious | Signed tombstones are needed (§7.12) | Examiners, Q6 |
| A8 | Docker Desktop's DNS resolves container names on user-defined networks | Pass IPs from the start scripts | Docker documents it for custom networks; phase 1 already relied on it (`linkchat-head`) |
| A9 | Seven relays and two clients fit in memory without Ray | Measure; reduce to six only if forced, and lose the any-split property | S4 |
| A10 | Bundles do not change for a user's lifetime (no rotation) | Bundles need a signed version | ADR-0015 §3 |

### A.2 Open questions

| # | Question | Blocks | Owner | By |
|---|---|---|---|---|
| Q1 | ~~Two or three team members, and availability?~~ **Answered 2026-12-21:** two people, every day | — | — | Closed |
| Q2 | ~~The headings of the five-section architecture report~~ **Answered 2026-12-21:** [`../planning/methodology-phase-2-report-template.md`](../planning/methodology-phase-2-report-template.md); the report is [Report 4](Report4-Phase-2-Architecture-Report.md) | — | — | Closed |
| Q3 | Deadlines **answered**: the report by the end of 1 January 2027, the first oral defence on 1 February 2027. Is part 2 submitted again through a GitHub issue? Still open | S8's last task | Team / examiners | 31 Dec |
| Q4 | Are Docker's restart policy and DNS acceptable as infrastructure? | Nothing (§7.1); the wording of the defence | Examiners | Before the defence |
| Q5 | ~~Spanish or English deliverable~~ **Answered 2026-12-21: English is accepted** | — | — | Closed |
| Q6 | Must relays be treated as mutually distrusting? | Whether signed tombstones become required | Examiners | Before the defence |
| Q7 | Does a container keep its published port after `docker network disconnect` from the network the port was published on and a connect to another? | The partition demo with a client UI on each side | Dev B, S6 day 1 | 27 Dec |
| Q8 | If prekey rotation is ever added, what carries the version? | Nothing in phase 2 | — | Later |
| Q9 | ~~Real memory per relay without Ray~~ **Measured with `docker stats`:** 28 MiB per relay with a few messages, and 42 MiB per client | Relay count (A9): seven relays and two clients take about 280 MiB | — | Closed |
| Q10 | ~~Which commit is the phase 1 submission?~~ **Decided 2026-12-21: `3887ae9`**, the last commit on `main` on 1 December. Later commits change only docs. Tagged at S0 | — | — | Closed |
| Q12 | ~~Will the examiners change the relay set during the defence?~~ **Answered by the methodology (2026-12-21).** Evaluation "may choose a disclosed scenario with different safe parameter values or workload data, but should not depend on a secret category of failure you had no opportunity to investigate". Projects should "not invent architectural elements merely to satisfy a predefined scenario". Our design discloses a static roster, and churn under the same names. Adding a relay is a likely "compare an alternative architecture" question, answered by the designed transition (§7.2), not by building it | X1 stays designed, not built | — | Closed |
| Q13 | Which of the candidate additions X1 (two-roster transition), X2 (signed tombstones) and X3 (recipient deletes junk) are built? | Blueprint §5a; whether F18 with new identities and the member-relay deletion limit stay as stated limits | Team | S0, 22 Dec |
| Q11 | Which WSL2 kernel do the team's machines run? 5.15 has no netem; 6.x has it as a module | Nothing now (netem is not used); relevant only if real kernel-level delay is wanted for phase 3 | Team | Phase 3 |

---

## Appendix B: the council

Four decisions went to a four-voice council. Three of the designer's first
positions were reversed. The raw positions and verdicts are in
[`../design/phase-2-council-2026-12-21.md`](../design/phase-2-council-2026-12-21.md).

## Appendix C: sources

Each source below was opened and checked on 2026-12-21. Where only part of a
claim could be checked, that is said. The per-decision comparison that uses
them is [`../research/08-native-runtime-options.md`](../research/08-native-runtime-options.md).

- DeCandia et al., *Dynamo: Amazon's Highly Available Key-value Store*, SOSP 2007. <https://www.allthingsdistributed.com/files/amazon-dynamo-sosp2007.pdf>. Sloppy quorum and hinted handoff (§4.6), Merkle anti-entropy (§4.7), explicit membership (§4.8.1), local failure detection (§4.8.3).
- Das, Gupta, Motivala, *SWIM*. <https://www.cs.cornell.edu/projects/Quicksilver/public_pdfs/SWIM.pdf>. Indirect probes (§3), infection-style dissemination (§4.1), suspicion and incarnation numbers (§4.2). The PDF does not state its venue.
- Dadgar, Phillips, Currey, *Lifeguard*. <https://arxiv.org/abs/1707.00788>.
- HashiCorp memberlist. <https://github.com/hashicorp/memberlist>.
- van Renesse, Minsky, Hayden, *A Gossip-Style Failure Detection Service*, 1998. <https://www.cs.cornell.edu/home/rvr/papers/GossipFD.pdf>.
- Hayashibara et al., *The φ Accrual Failure Detector*, JAIST IS-RR-2004-010. <https://dspace.jaist.ac.jp/dspace/bitstream/10119/4784/1/IS-RR-2004-010.pdf>.
- Suresh et al., *Stable and Consistent Membership at Scale with Rapid*. <https://arxiv.org/abs/1803.03620>.
- van Renesse et al., *Efficient Reconciliation and Flow Control for Anti-Entropy Protocols* (Scuttlebutt). <https://www.cs.cornell.edu/home/rvr/papers/flowgossip.pdf>.
- Demers et al., *Epidemic Algorithms for Replicated Database Maintenance*, Xerox PARC CSL-89-1. <https://bitsavers.org/pdf/xerox/parc/techReports/CSL-89-1_Epidemic_Algorithms_for_Replicated_Database_Maintenance.pdf>. Death certificates, §2.
- Riak, *Active Anti-Entropy*. <https://docs.riak.com/riak/kv/latest/learn/concepts/active-anti-entropy/index.html>.
- Apache Cassandra, *Repair*. <https://cassandra.apache.org/doc/latest/cassandra/managing/operating/repair.html>.
- Gilbert, Lynch, *Brewer's Conjecture…*, 2002. <https://www.comp.nus.edu.sg/~gilbert/pubs/BrewersConjecture-SigAct.pdf>.
- Abadi, *Consistency Tradeoffs in Modern Distributed Database System Design*, IEEE Computer 2012. <https://www.cs.umd.edu/~abadi/papers/abadi-pacelc.pdf>.
- Karger et al., *Consistent Hashing and Random Trees*. <https://www.cs.princeton.edu/courses/archive/fall09/cos518/papers/chash.pdf>.
- Lamping, Veach, *A Fast, Minimal Memory, Consistent Hash Algorithm*. <https://arxiv.org/abs/1406.2294>.
- Thaler, Ravishankar, *Using Name-Based Mapping Schemes to Increase Hit Rates*, IEEE/ACM ToN 6(1), 1998 (rendezvous hashing). The citation was checked through <https://en.wikipedia.org/wiki/Rendezvous_hashing> only; the original's text was unreadable.
- Maymounkov, Mazières, *Kademlia*. <https://www.scs.stanford.edu/~dm/home/papers/kpos.pdf>.
- Jepsen nemesis source. <https://github.com/jepsen-io/jepsen/blob/main/jepsen/src/jepsen/nemesis.clj>.
- Docker documentation: restart policies <https://docs.docker.com/engine/containers/start-containers-automatically/>; `network connect` <https://docs.docker.com/reference/cli/docker/network/connect/> and `disconnect` <https://docs.docker.com/reference/cli/docker/network/disconnect/>; networking and embedded DNS <https://docs.docker.com/engine/network/>; `--init` <https://docs.docker.com/reference/cli/docker/container/run/>.
- WSL2 kernel configurations (netem): <https://github.com/microsoft/WSL2-Linux-Kernel>.
- Python: asyncio streams <https://docs.python.org/3/library/asyncio-stream.html>; msgpack <https://pypi.org/project/msgpack/>.
- Chandra, Toueg, *Unreliable Failure Detectors for Reliable Distributed Systems*, JACM 1996 (the ◇P class). Cited from the course literature; not re-read for this document.
- IEEE 1016-2009, *Software Design Descriptions*, for the viewpoint structure of this document. Cited, not re-read.
