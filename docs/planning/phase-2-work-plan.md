# Phase 2 work plan

**Design:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md) and ADR-0020 to ADR-0025
**Weight:** 50% of the project: architecture and justification 10, functional correctness 15, distributed correctness 10, failure/recovery 10, testing and observability 5

---

## 1. What has to exist at the delivery

The delivery is **the native implementation and the architecture report, together**. Neither counts without the other: the report describes the system that was submitted, and the system is checked against the report's claims.

1. **The native system**, without Ray, running from the README on one Linux
   machine: five relay containers and two or more clients, with no head.
2. **It tolerates any two failures** (two processes, two nodes, or one of
   each) and **network partitions**, with the behaviour ADR-0020 states.
3. **Public deterministic tests**: the existing suite, ported, plus transport,
   membership, partition and merge tests, plus scenario scripts on real
   containers.
4. **Structured logs** and the relay view extended with membership.
5. **The architecture report**, in the methodology's five sections, with the
   decision table.
6. **The disclosure** (`ai_use.yml`) updated, and the submission recorded on
   the GitHub issue.

The behavioural contract does not change. Every route, delivery state and
guarantee in [`../design/behavioral-contract.md`](../design/behavioral-contract.md)
is what the native system is checked against.

## 2. The split

The same tracks as phase 1, so that each author builds on code they already
know.

| | Dev A, node track | Dev B, data and client track |
|---|---|---|
| Owns | Transport, membership and failure detector, the relay process, relay-to-relay calls, image and scripts, fault injection, logs | Placement over membership, the client's native gateway, anti-entropy and merge, rebalancing, the fake transport, client configuration, UI |
| Defends first | How nodes find each other, how failure is detected, what a false suspicion costs | Why a partition cannot lose or duplicate a message, and how replicas converge |

**Both must be able to defend all of it.** Every pull request is reviewed by
the other author, and the review is where the explanation is rehearsed.

## 3. Stages and gates

Five stages, in order. Each ends at a gate: a question with a yes or no
answer. If the answer is no, the plan changes that day rather than at the end.

| Stage | What happens | Gate at the end |
|---|---|---|
| **0. Agree** | Both read and settle the design, freeze the messages, preserve phase 1, start the report | **G1** Do both agree on every ADR, and are the operations and error codes frozen? Until yes, nothing runs in parallel |
| **1. Build on the fake** | Each track builds its mechanisms against the fake transport, in parallel | **G2** Do the transport, membership, placement, partition and merge tests pass on the fake? |
| **2. First native exchange** | Relay process, client gateway, image and scripts; the two tracks meet | **G3** Do two clients exchange a message through native relays in Docker, with the recipient offline? |
| **3. Failures and partitions** | Every phase 1 scenario, the two-failure matrix and the partition scenarios on containers, each recorded as an experiment | **G4** Do the seven phase 1 scenarios and the partition scenarios pass on containers? |
| **4. Close** | Ray removed, documents brought up to date, the report finished and checked against the code, submission | **G5** Does the report describe exactly the submitted system, and is the submission tagged and linked? |

If G2 or G3 is late, apply the cuts in §6 at G3, not at the end.

## 4. Tasks

In the order to do them. *Needs* names the tasks that must be finished first;
anything without a dependency can move. **Every task includes its tests**,
which run in `scripts/check.sh`. Report tasks (`R`) sit in the stage where
their material first exists; §5 explains how they are written.

### Stage 0. Agree, both

| Id | Task | Owner | Needs | Done when |
|---|---|---|---|---|
| P1 | Read the decision index and ADR-0020 to ADR-0025 together; change what either disagrees with | Both | — | Both agree with every ADR |
| P2 | Freeze the operation list, its arguments and the error codes (decision index §4, ADR-0022) | Both | P1 | Both tracks code against the same messages |
| P3 | File the evidence of the Python permission (ADR-0019) | Either | — | The reply, or who gave it and when, is in the repository |
| P4 | Tag the commit submitted for phase 1 as `phase-1-submission` | Either | — | Tag pushed |
| P5 | Measure phase 1 while it still runs: send latency percentiles under several concurrent clients, startup time, mechanism and dependency count | A | P4 | Numbers recorded in `docs/experiments/` |
| P6 | Create the package `linkchat.native_runtime` and a setting that selects the runtime in the scripts | A | P1 | Both runtimes coexist; nothing native imports Ray |
| R0 | Create the report file with its five sections, the decision table and the Python justification, adapted from the decision index | Both | P1 | The skeleton exists and the table matches the agreed ADRs |
| R1 | Report §1, service and guarantees, from the behavioural contract and ADR-0020 | B | P1 | Every guarantee and every limit is stated, including partitions |

### Stage 1. Build on the fake

**Node track, Dev A**

| Id | Task | Needs | Done when |
|---|---|---|---|
| N1 | Transport: 4-byte length framing, msgpack codec, protocol version, request ids, one connection per peer with reconnection, per-call timeout, maximum frame size, error-code mapping to the exceptions in `core/ports.py` | P2 | Tests pass for a peer that dies mid-frame, a slow peer, an oversized frame, a version mismatch |
| N2 | Membership view: entries, merge rule (removed absorbing, higher incarnation wins, dead > suspect > alive), incarnation at startup | P2 | Merge tests: commutative, idempotent, converges after a partition |
| N3 | Discovery: seeds from `LINKCHAT_SEEDS`, join, push-pull gossip with one random member per period, `members` operation for clients | N1, N2 | A relay started with any one live seed learns every member |
| N4 | SWIM failure detector: ping, two indirect pings, suspect, dead, self-refutation | N3 | A killed relay becomes dead; a slow but live one refutes its suspicion |
| N5 | `decommission` operation and its propagation | N3 | A decommissioned name leaves the member set on every relay and never returns |
| N6 | Relay server: serves `store`, `fetch`, `ack`, `wait_for_mail`, `publish_prekeys`, `get_prekeys`, `status` over N1, wrapping the core `MailboxStore`; one semaphore per class of work (`client`, `waiters`, `repair`) | N1 | A client operation round-trips against a real relay process |
| N7 | Relay-to-relay calls: native `RelayPeers` (`pull`, `handoff`, `digest`) over N1 | N1 | R6 and R7 tests pass over real sockets |
| R3a | Report §3, profiles of the transport, membership and failure detector | N1–N4 | Each profile has every field in §5.3 |

**Data and client track, Dev B**

| Id | Task | Needs | Done when |
|---|---|---|---|
| D1 | Placement over the member set: `preference_list(mailbox, members)`, `primaries`, `stand_ins`, `is_primary` | P2 | Ring tests pass with a member set; placement does not change while relays are silent |
| D2 | Callers of placement take the member set: `send_to_three`, the receiver's read and park, bundle publish and fetch, the relay overlay, `resync`, `MailboxStore` | D1 | The existing suite passes with the new signature |
| D3 | Fake transport: partitions (groups of nodes that cannot reach each other, heal), per-node membership views | D1 | Partition tests run deterministically in milliseconds |
| D4 | Partition tests for ADR-0020: same side with three or more relays, with one or two, with none; sender and recipient on opposite sides; ack during a partition | D3 | Every row of ADR-0020's table is a passing test |
| D5 | Anti-entropy: per-mailbox digest, the round with one live member, exchange of differing id sets, `absorb` | D1, D3 | Two diverged replicas converge; a tombstoned record never returns |
| D6 | Bundle anti-entropy: bundles as one more set in the round, deterministic tie-break | D5 | A bundle published on one side of a partition is readable on the other after the heal |
| D7 | Rebalancing: records a relay holds but no longer owns go to the current primaries; the old copy is dropped only after three primaries confirmed | D5 | A record keeps three copies throughout a join and a decommission |
| R3b | Report §3, profiles of placement, replication, anti-entropy and rebalancing | D1–D7 | Each profile has every field in §5.3 |

### Stage 2. First native exchange

**Node track, Dev A**

| Id | Task | Needs | Done when |
|---|---|---|---|
| N8 | Relay lifecycle: `SYNCING → READY` through R6, refuse clients while syncing, background loops (SWIM, gossip, anti-entropy, handoff, expiry sweeper) under the existing supervisor | N4, N6, N7 | A restarted relay refills itself before serving |
| N9 | `status` extended with the membership view (liveness, incarnation, removed) | N4 | Visible through `GET /api/relays` |
| N10 | Structured JSON-lines logs on every relay and client, fields as in the decision index §5 | N6 | Every event a scenario checks can be found in `docker logs` |
| N11 | Image without Ray, with `iptables` and `iproute2` | P6 | The image builds and contains no Ray |
| N12 | Scripts: network with fixed IPs, `up`, `down`, `status`, start one relay, restart a relay under its name, `decommission`, `NET_ADMIN` on relays | N8, N11 | One command brings the native cluster up from nothing |
| R2 | Report §2, architecture without Ray: the diagram of nodes, processes and communication paths, and which component took each of Ray's jobs (from the middleware dependency map) | N12 | The diagram matches what `up` starts |
| R3c | Report §3, profile of the relay process and its lifecycle | N8 | Every field in §5.3 |

**Data and client track, Dev B**

| Id | Task | Needs | Done when |
|---|---|---|---|
| D8 | Native `RelayDirectory` and `RelayGateway` for the client: seeds, periodic `members` refresh, a gateway per relay over N1, liveness used to order attempts | N1, N3 | The client runs unchanged against native relays |
| D9 | Client configuration: `LINKCHAT_SEEDS` and the timeouts as variables; the README configuration table regenerated | D8 | Every new variable is documented |
| D10 | Relay view in the UI: liveness, incarnation and removed members | N9 | Visible during a scenario |
| D11 | `wait_for_mail` over the native transport, with a timeout and a fall-back to polling | D8, N6 | A parked reader wakes when mail arrives |
| R3d | Report §3, profile of the client (gateway, outbox, receiver, history) | D8 | Every field in §5.3 |

**Both**

| Id | Task | Needs | Done when |
|---|---|---|---|
| I1 | Vertical slice: two clients exchange a message through native relays in Docker | N12, D8 | A message reaches an offline recipient. **G3** |

### Stage 3. Failures and partitions, both

| Id | Task | Owner | Needs | Done when |
|---|---|---|---|---|
| N13 | `fault.sh`: `partition` (sets of nodes, including asymmetric), `heal`, `delay`, `loss` with `iptables` and `tc` | A | N12 | Each fault is injected and removed by script |
| I2 | The seven phase 1 scenarios on the native cluster: two nodes, two processes, one of each, send while down, client mid-send, recipient offline, wipe all relays | Both | I1 | 7 of 7 pass |
| I3 | Two-failure matrix: every pair of component kinds (relay, relay process, client, client process), grouped where they behave the same | Both | I2 | Each group has a passing run |
| I4 | Partition scenarios: minority side (F5), symmetric split (F6), heal and reconcile (F7), ack during a partition, relay restarted under its name (F2), decommission (F18) | Both | N13, D5, D7 | Each passes, or its failure is explained and recorded |
| I5 | Delay and loss scenarios (F3, F4) | A | N13 | Messages still arrive once and in order |
| I6 | Concurrent workload: several clients sending at once while a fault is injected | B | I2 | Histories complete, ordered and free of duplicates |
| I7 | Experiment records for I2 to I6 in the methodology's format; the prediction written before the run | Both | each run | Records and run logs committed in `docs/experiments/` |
| R4 | Report §4, one `send` traced end to end with a partition in the middle, built from the JSON logs of an I4 run | B | I4 | Every message, decision and state change in the trace appears in the committed log |
| R5 | Report §5, two failures and recovery: the pairs table grouped with reasons, and one pair traced with what the client sees and how it was verified | Both | I3, I4 | Every group in the table cites the run that shows it |

### Stage 4. Close, both

| Id | Task | Owner | Needs | Done when |
|---|---|---|---|---|
| I8 | Phase 2 numbers for the phase 3 comparison: startup time, send latency percentiles, recovery time, time to converge after a heal | A | I2, I4 | Recorded next to P5's numbers |
| I9 | Remove `ray_runtime`, the head and Ray job scripts and the `ray` dependency from `main`; extend the guard test to the whole package and to the dependencies | A | I2 | The guard test passes; `scripts/check.sh` is green |
| W1 | README: how to run the native cluster, the scenarios and the fault script | A | I9 | A reader brings the system up from the README alone |
| W2 | Behavioural contract change-control entry: partitions are now tolerated; no route, state or guarantee changed | B | I4 | Entry written |
| W3 | Fault-tolerance document for phase 2: fault model without a head, partitions, the pairs argument | Both | I3, I4 | Matches what the runs showed |
| W4 | Middleware dependency map: each Ray row now answered by a native component | A | I9 | Every row points to its component |
| W5 | `docs/README.md` current state and index | B | W1–W4 | Points to the phase 2 documents |
| R6 | Report pass against the code: every claim checked against the file, test or log it cites; numbers from I8; each author signs off the other's sections | Both | I8, I9, R1–R5 | No claim without evidence; nothing described that was removed or never built |
| W6 | Methodology audit re-run against the phase 2 requirements | Both | R6 | Every requirement has its evidence |
| S1 | Update `ai_use.yml` | Both | R6 | Matches what was done in phase 2 |
| S2 | Tag `phase-2-submission`; add its link to the GitHub issue | Either | S1, W6 | Tag pushed, issue updated. **G5** |
| S3 | Defence rehearsal: each author presents the other's track and answers the methodology's questions on it (predict a fault, locate a guarantee, name an invariant, explain idempotence, name the consistency model, identify a single point of failure, justify a timeout, modify a small part) | Both | S2 | Both pass a rehearsal |

## 5. How the report is written

### 5.1 Rules

1. **Written while building, not at the end.** Each section is drafted in the
   stage where its material first exists (§5.2). The last stage only checks
   and completes; it does not start anything.
2. **One file, five sections.** `docs/reports/Report3-Native-Architecture.md`,
   created in stage 0 with the methodology's five headings, so that every
   draft has a place from the first day.
3. **Every claim cites its evidence**: a file and function, a test, or a
   committed run log. A claim about failure behaviour cites a scenario run,
   never only the design.
4. **The report changes with the code.** A pull request that changes behaviour
   a section describes updates that section in the same pull request. The
   reviewer checks it.
5. **Predictions before runs.** An experiment's prediction is written before
   the run, and a run that contradicts it is reported, not rerun until it
   agrees.
6. **Whoever built a component writes its profile; the other reviews it.**
   The review is defence practice: if the reviewer cannot explain the
   section from it, it is not finished.

### 5.2 Where each section comes from

| Section | Stage | Owner | Built from |
|---|---|---|---|
| Decision table and Python justification | 0 | Both | The decision index, after P1 |
| §1 Service and guarantees | 0 | B | The behavioural contract; ADR-0020 for partitions |
| §3 Component profiles | 1 and 2, one per component as its tests pass | The component's author | The ADR, the code, the tests |
| §2 Architecture without Ray | 2 | A | The scripts as they actually start the cluster; the middleware dependency map |
| §4 End-to-end operation | 3 | B | The JSON logs of one partition run |
| §5 Two failures and recovery | 3 | Both | The two-failure matrix (I3) and the partition runs (I4) |
| Final pass | 4 | Both | The code as submitted |

### 5.3 What a component profile contains

The methodology's fields, in this order, for each component: responsibility;
where it runs; inputs and outputs; the state it owns; what it depends on; the
protocol it speaks; how it decides; why it is designed this way (pointing to
its ADR); how it handles its own failure and the failure of each dependency.

The components: transport, membership and failure detector, relay process,
placement, replication (`send_to_three`), anti-entropy and rebalancing,
client (gateway, outbox, receiver, history).

## 6. Scope

**Not negotiable:** partitions, any two failures, anti-entropy for
mailboxes, structured logs, the five report sections.

**Cut in this order if G2 or G3 is late:**

1. Rebalancing (D7): `decommission` stays manual and is explained, not demonstrated.
2. Bundle anti-entropy (D6): clients republish their bundle when they start.
3. `wait_for_mail` over the native transport (D11): clients poll, slower but correct.

A cut is recorded in the report as a limit, with what it costs.

**Out of phase 2:** authentication between relays (declared in the trust
model), delivery and read receipts, a direct client-to-client path, disk
persistence on relays.

## 7. Risks

| Risk | Signal | What we do |
|---|---|---|
| Not enough time | G2 or G3 late | The cuts in §6, decided at G3, not at the end |
| The report is left for the end | A stage closes with its report tasks open | The gate is not passed until the stage's report tasks are done |
| Placement disagrees between nodes during a join | Messages missing in I4 | Reproduce on the fake first; rebalancing (D7) or the read path is where to look |
| Partitions behave differently on Docker than on the fake | I4 fails where D4 passed | The fake is for correctness; the scenario run is the evidence. Record the difference |
| Someone cannot explain a part they did not build | Profile review, S3 | Explain it or remove it before the defence |

## 8. Cadence

- Daily, 15 minutes: done, doing, blocked.
- From G3, integrate on real containers every day.
- Push every evening.
