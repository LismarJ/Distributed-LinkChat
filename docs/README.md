# Distributed-LinkChat — Documentation

Project: **P08 · Mensajería segura descentralizada** — Sistemas Distribuidos 2026, Universidad de La Habana, Facultad de Matemática y Computación. Brief: [`Orientacion.pdf`](Orientacion.pdf).

Every conclusion, insight and decision in this project is written down here rather than left in conversation.

## Current state (2026-11-28)

The examiners have split the project into three graded phases (15% / 50% / 35%); the weights and the full requirement-by-requirement audit are in [`planning/methodology-compliance.md`](planning/methodology-compliance.md):

| | Phase 1 — 15% | Phase 2 — 50% | Phase 3 — 35% |
|---|---|---|---|
| Date | **2026-12-01** (submission) | **2027-01-01** (architecture report) | First oral defence **2027-02-01** (individual) |
| Platform | Ray and Python; use what Ray offers, do not reimplement it | No Ray; everything ours. **Python**, with the examiners' permission ([ADR-0019](decisions/0019-python-for-every-phase.md)) | Both, compared |
| Must survive | Any two elements failing at once (the head node is never killed) | Any two, with no exempt component, and network partitions as well | Demonstrated under a fault campaign |

Phase 1 is built, reviewed and verified. `scripts/check.sh` is green (507
passed, 20 skipped), and `scripts/scenario.sh all` passes all seven scenarios
against real Docker containers — the two-simultaneous-failure demonstration,
sending to an offline recipient, and a full relay wipe that both clients'
history survives untouched. All five of the methodology's required phase 1
artifacts exist and its exit gate is answerable from measurement rather than
assumption. Gates G0 through G3 are answered; what remains for 1 December is
G4 (the full demonstration script end to end) and G5 (three clean rehearsals
and the finished written deliverable). See
[`guides/2026-11-25-review-and-durability-fixes.md`](guides/2026-11-25-review-and-durability-fixes.md)
for the review that found and fixed three defects in the graded mechanisms, and
[`experiments/2026-11-26-phase-1-initial-experiments.md`](experiments/2026-11-26-phase-1-initial-experiments.md)
for the measured numbers.

**The three things that are not code.** Ranked in
[`planning/methodology-compliance.md`](planning/methodology-compliance.md) §9:
the submission is a **GitHub issue** that must exist for the project to count
as submitted; and **phase 3 is 35% of the mark**. The third, the methodology's
"phase 2 should normally use Go", was settled on 2026-11-28: the examiners
allowed Python for the whole project
([ADR-0019](decisions/0019-python-for-every-phase.md)).

**Phase 2, from 2026-12-21.** The native design is written, and its twelve
decisions were **accepted** the same day. Start with
[`reports/Report3-Native-Software-Design-Document.md`](reports/Report3-Native-Software-Design-Document.md)
(the SDD: one invariant, twelve decisions, the partition argument, every
assumption and open question), then
[`planning/phase-2-blueprint.md`](planning/phase-2-blueprint.md) (twelve steps,
split between the two developers, with a cut list; due at the end of
1 January, which is also the buffer). The submission itself is
[`reports/Report4-Phase-2-Architecture-Report.md`](reports/Report4-Phase-2-Architecture-Report.md),
drafted in the methodology's five-section template, with the seventeen
required decisions answered and the decision table. Twelve ADRs, 0020 to 0031,
record the decisions. Three of the designer's first positions were reversed by
a council, recorded in
[`design/phase-2-council-2026-12-21.md`](design/phase-2-council-2026-12-21.md).
The report is due on 1 January, and the system is defended on 1 February 2027.

**Before writing phase 2 code (2026-12-22):** read
[`design/phase-2-interface-freeze.md`](design/phase-2-interface-freeze.md), the
contract between the two developers. The definitions it freezes are in `src/`; no
phase 2 mechanism is written yet. Its decision,
[ADR-0032](decisions/0032-freeze-the-phase-2-interfaces-as-code.md), was accepted the
same day.

**Where to start reading (phase 1):** [`planning/phase-1-work-plan.md`](planning/phase-1-work-plan.md) for what to do next, [`design/ray-architecture.md`](design/ray-architecture.md) for the phase 1 design, [`design/fault-tolerance.md`](design/fault-tolerance.md) for failures, edge cases and tradeoffs, [`planning/phase-plan.md`](planning/phase-plan.md) for how the three phases relate, and [`design/behavioral-contract.md`](design/behavioral-contract.md) for the frozen contract both implementations are measured against.

## Reports

| Doc | What it covers |
|---|---|
| [`reports/Report1-State-of-the-Art.md`](reports/Report1-State-of-the-Art.md) | The research set merged into one argument: the brief and why it is hard, the three reference platforms studied and compared, the systems the brief does not name, the mechanism toolbox, what we take from each, and (section 9) Ray and the examiners' rules |
| [`reports/Report2-Architecture-and-Design.md`](reports/Report2-Architecture-and-Design.md) | Five candidate architectures compared and option C chosen (sections 1 to 8); the two phases, the phase 1 design on Ray, the two-failure analysis, edge cases and tradeoffs, phase 2 in outline, the stack (sections 9 to 15) |
| [`reports/Report4-Phase-2-Architecture-Report.md`](reports/Report4-Phase-2-Architecture-Report.md) | **The phase 2 submission**, in the methodology's template and in depth: service and guarantees; the architecture without Ray; 16 component profiles, each explained in prose; one message traced from sender to an offline recipient; every pair of failures, a proof that repair never removes the last copies, and a traced double failure; the seventeen decisions; the decision table. Describes the design; S8 brings it to *as built* |
| [`reports/Report4-review-against-methodology-2026-12-21.md`](reports/Report4-review-against-methodology-2026-12-21.md) | Report 4 checked against the full methodology text: compliant in shape, with six findings. The two that change the plan: 1 January requires the *report*, with the native system defended at the oral exam; and Docker DNS and the restart policy fall under "ask first; silence means no" |
| [`reports/Report3-Native-Software-Design-Document.md`](reports/Report3-Native-Software-Design-Document.md) | **Phase 2's SDD.** The Ray-free design: static roster, all-to-all probing, target sets, read-every-relay, anti-entropy with a three-confirmation drop rule, boot epochs, mutual TLS, AP under partitions. What replaced each Ray job, the fault analysis with partitions, the contract amendment, verification, the assumptions and open-questions register |

The notes below are the sources the reports are built from; they keep the full detail and citations.

## Research

| Doc | What it covers |
|---|---|
| [`research/00-problem-analysis.md`](research/00-problem-analysis.md) | The brief decomposed into nine requirements (R1–R9), the Docker/no-Compose constraint, and in section 6 the examiners' clarifications, which add R10 (two failures) and R11 (partitions, phase 2) |
| [`research/01-whatsapp.md`](research/01-whatsapp.md) | The UX contract (ticks as visible distributed state) and the "server is a queue, not an archive" principle |
| [`research/02-matrix.md`](research/02-matrix.md) | Federation mechanics from the spec: server discovery, signed transactions, the event DAG, backfill, state resolution, and why we avoid needing it |
| [`research/03-signal.md`](research/03-signal.md) | Identity, prekey bundles as the cryptographic answer to offline delivery, the Double Ratchet, sealed sender |
| [`research/04-decentralized-alternatives.md`](research/04-decentralized-alternatives.md) | Session, SimpleX, Briar, Jami, Tox: the systems that solve our problem, and where our architecture comes from |
| [`research/05-reference-platforms-comparison.md`](research/05-reference-platforms-comparison.md) | The three reference platforms compared dimension by dimension |
| [`research/06-distributed-primitives.md`](research/06-distributed-primitives.md) | The toolbox: placement, membership, clocks, replication, dedup, retry. A table at the top says which parts apply to which phase; section 9 covers how many copies and when a majority is needed |
| [`research/08-native-runtime-options.md`](research/08-native-runtime-options.md) | Phase 2's search-first note: each native decision against at least three options, with every source opened and checked; the PyPI/GitHub search for existing SWIM, Raft and anti-entropy code and why none can be adopted; what could not be verified |
| [`research/07-ray.md`](research/07-ray.md) | Ray: primitives, cluster layout, actors in depth, fault tolerance, deployment in Docker, security, **every Ray feature and whether it applies to us**, Ray's patterns and anti-patterns, the spike list |

## Planning

| Doc | What it covers |
|---|---|
| [`planning/phase-1-work-plan.md`](planning/phase-1-work-plan.md) | **What to do next.** The execution plan for phase 1: definition of done, the split between the two developers, six gates starting with the Ray spike, every task with owner, dependency and done-when check, the person-day budget, how to use Claude Code, the cut list and the risks |
| [`planning/methodology-phase-2-report-template.md`](planning/methodology-phase-2-report-template.md) | The examiners' phase 2 report template, the seventeen required decisions and the decision-table format, verbatim |
| [`planning/phase-2-blueprint.md`](planning/phase-2-blueprint.md) | **Phase 2, what to do next.** Twelve one-PR steps (S0 to S9, with S2 and S5 split), each with context, tasks, verification, exit criteria and rollback; the Dev A / Dev B split, the dependency graph, the budget, the cut list |
| [`planning/phase-plan.md`](planning/phase-plan.md) | The three phases: what each requires and delivers, what phase 2 must replace, what carries over, the phase 3 outline, the milestone schedule and the scope priorities |
| [`planning/methodology-compliance.md`](planning/methodology-compliance.md) | **Audit against the examiners' methodology.** The three phases and their weights, the five required phase 1 artifacts, the exit gate, submission mechanics, the F0–F21 scenario mapping, the common baseline item by item, and the ranked actions. Re-run before each submission |

## Design

| Doc | What it covers |
|---|---|
| [`design/behavioral-contract.md`](design/behavioral-contract.md) | **The frozen contract.** Every externally visible operation and outcome, the four delivery states, the seven guarantees and the seven things deliberately not promised. Names no Ray concept, so it should survive the redesign unchanged |
| [`design/phase-2-interface-freeze.md`](design/phase-2-interface-freeze.md) | **The contract between the two phase 2 developers** (gate S0). Where each interface is defined and tested, who owns which file, thirteen rules a signature cannot show, every message field by field, environment, commands, status and logs, the functions landing in S1, the fake's partitions, what is not frozen, and how to change what is |
| [`design/middleware-dependency-map.md`](design/middleware-dependency-map.md) | **What Ray does for us, and what we already do.** 13 requirements Ray provides and the question each poses for the native redesign, 14 that are already ours, and the five failure semantics we measured rather than assumed |
| [`design/ray-architecture.md`](design/ray-architecture.md) | **The phase 1 design.** Five named relay actors supervised by Ray, the fixed ring, send/receive/forget, repair, the client, security claims, design patterns, code structure, the demonstration |
| [`design/fault-tolerance.md`](design/fault-tolerance.md) | The fault model, why three copies and no majority, element-by-element and pair analysis, eighteen edge cases, what each decision gains and loses, how each claim is tested |
| [`design/technology-stack.md`](design/technology-stack.md) | Component-by-component stack for phase 1, with licences, and what changes in phase 2 |
| [`design/phase-2-council-2026-12-21.md`](design/phase-2-council-2026-12-21.md) | The four-voice council on phase 2's four close decisions (membership, failure detection, supervision, fault injection), with the raw positions, the dissent, and the gaps it found |
| [`design/architecture-options.md`](design/architecture-options.md) | The study that compared five architectures and chose option C. Its mechanism details are the starting point for phase 2 |

## Experiments

| Doc | What it covers |
|---|---|
| [`experiments/runs/2026-11-28-scenario-all.log`](experiments/runs/2026-11-28-scenario-all.log) | Raw evidence: `scripts/scenario.sh all` on a fresh build of `main`, 7 of 7 PASS in 155 s. The first committed container run; later runs go in the same folder |
| [`experiments/2026-11-26-phase-1-initial-experiments.md`](experiments/2026-11-26-phase-1-initial-experiments.md) | The methodology's required initial experiment, as four records in its format: two relay containers killed together; failover timing (container ~31 s versus worker process ~1.3 s); every relay wiped at once; and the concurrency experiment that found `wait_for_mail` silently inert because each Ray concurrency group is its own event loop |

## Guides

Step-by-step walkthroughs for contributors, including commit series explanations written so a junior developer can understand the purpose of every change.

| Doc | What it covers |
|---|---|
| [`guides/2026-12-22-interface-freeze-guide.md`](guides/2026-12-22-interface-freeze-guide.md) | **Read before writing phase 2 code.** What freezing the interfaces means, what each new file is for, the three design mistakes it found, and where each developer starts |
| [`guides/2026-12-21-phase-2-documents-guide.md`](guides/2026-12-21-phase-2-documents-guide.md) | **Start here for phase 2.** What to read and in what order, the system in one page, the vocabulary, the twelve decisions in one line each, what happens to the phase 1 code, its five known bugs, how the work is divided, and what to decide before coding |
| [`guides/2026-12-06-project-learning-roadmap.md`](guides/2026-12-06-project-learning-roadmap.md) | A staged path through the whole project, from the brief to the cryptography and the cluster, with a checkpoint question at each stage and the defence readiness test |
| [`guides/2026-11-25-review-and-durability-fixes.md`](guides/2026-11-25-review-and-durability-fixes.md) | The code review that found three defects in the graded mechanisms, and the fixes |
| [`guides/2026-11-24-demonstration-runbook.md`](guides/2026-11-24-demonstration-runbook.md) | Pre-flight checklist, the seven scenarios, what to say if a grader asks about a skip, resource targets |

## Decisions

ADRs live in [`decisions/`](decisions/), numbered, in the form *context → options → decision → consequences*.

| ADR | Decision | Status |
|---|---|---|
| [0001](decisions/0001-two-tier-relay-overlay-architecture.md) | Two-tier relay architecture with replicated, expiring, opaquely addressed mailboxes (option C) | Accepted, amended for the two phases |
| [0002](decisions/0002-python-backend-react-frontend.md) | Python backend, React frontend | Accepted, amended |
| [0003](decisions/0003-english-for-all-documentation.md) | English for all documentation | Accepted |
| [0004](decisions/0004-discovery-through-ray.md) | Phase 1: discovery and liveness come from Ray; clients keep no membership view | Accepted 2026-11-28, after measurement |
| [0005](decisions/0005-three-copies-before-sent.md) | Phase 1: three copies on three relays before a message counts as sent; five relays | Accepted 2026-11-28, after measurement |
| [0006](decisions/0006-message-ttl-and-expiry.md) | Seven-day TTL; tombstones outlive records; `not_delivered` means never confirmed, and a `sent` message that expires uncollected stays `sent` | Accepted for phase 1 |
| [0007](decisions/0007-mailbox-identifiers.md) | One mailbox per direction of each conversation, derived from the two user ids | Accepted for phase 1 |
| [0008](decisions/0008-relay-interface-and-envelope-format.md) | The relay interface (the ports in `core/ports.py`) and the fixed 4 090-byte envelope with a content-hash id | Accepted |
| [0009](decisions/0009-adopt-a-cryptography-library.md) | Adopt an existing library for X3DH and the Double Ratchet; do not write them ourselves | Accepted |
| [0010](decisions/0010-build-phase-1-on-ray.md) | Phase 1 is built on Ray, using what Ray offers | Accepted (examiners) |
| [0011](decisions/0011-relays-as-ray-supervised-actors.md) | Phase 1: relays are a fixed set of named actors supervised by Ray; clients are Ray drivers | Accepted 2026-11-28, after measurement |
| [0012](decisions/0012-head-node-policy.md) | Phase 1: one head node, not made fault tolerant | Accepted (examiners' scope) |
| [0013](decisions/0013-ray-free-core-for-phase-2.md) | Application logic lives in a core that does not import Ray | Accepted |
| [0014](decisions/0014-phase-1-scope-cuts.md) | Phase 1 scope: optional features deferred, and no direct client-to-client path | Accepted |
| [0015](decisions/0015-how-the-cryptography-is-used.md) | How X3DH and the Double Ratchet are used: no one-time prekeys, bundles bound to the UserId, a fixed 4090-byte envelope, ratchet state stored with each message | Accepted for phase 1 |
| [0016](decisions/0016-plain-browser-ui-without-a-build-step.md) | A plain HTML/JS browser UI with no build step | Superseded by 0017 |
| [0017](decisions/0017-react-ui-with-a-committed-build.md) | The browser UI is React + TypeScript, built in development and committed; the API lives under `/api` | Accepted |
| [0018](decisions/0018-signed-acknowledgements.md) | Only a mailbox's recipient may acknowledge it: acks carry an Ed25519 signature; reads stay open | Accepted |
| [0019](decisions/0019-python-for-every-phase.md) | Python for every phase, with the examiners' permission, instead of the methodology's default of Go | Accepted (examiners) |
| [0020](decisions/0020-ap-sloppy-quorum-under-partitions.md) | Phase 2: AP under partitions. Three distinct relays, sloppy quorum, merge by union; a side with fewer than three relays stays `pending` | Accepted 2026-12-21 |
| [0021](decisions/0021-static-relay-roster.md) | Phase 2: a static relay roster with fixed addresses, and a roster fingerprint (council) | Accepted 2026-12-21 |
| [0022](decisions/0022-all-to-all-reachability-probing.md) | Phase 2: failure detection by all-to-all probing, local views only, never gossiped (council) | Accepted 2026-12-21 |
| [0023](decisions/0023-asyncio-tcp-wire-protocol.md) | Phase 2: asyncio TCP, length-prefixed msgpack, one request per connection | Accepted 2026-12-21 |
| [0024](decisions/0024-repair-converges-to-the-target-set.md) | Phase 2: anti-entropy converges records onto the target set. Its rule for dropping copies is withdrawn | Accepted 2026-12-21, amended by 0033 |
| [0025](decisions/0025-seven-relays-and-read-every-reachable-relay.md) | Phase 2: seven relays; readers ask every relay they can reach | Accepted 2026-12-21 |
| [0026](decisions/0026-no-relay-supervisor-boot-epochs.md) | Phase 2: no supervisor of ours; a restarted relay is a new empty incarnation with a boot epoch (council) | Accepted 2026-12-21 |
| [0027](decisions/0027-mutual-tls-between-relays.md) | Phase 2: mutual TLS between relays, server-auth TLS from clients | Accepted 2026-12-21 |
| [0028](decisions/0028-structured-logs-and-inspection.md) | Phase 2: JSON-lines logs, a richer `status`, `linkchat inspect` | Accepted 2026-12-21 |
| [0029](decisions/0029-fault-injection-transport-and-docker-networks.md) | Phase 2: faults injected in our transport, and one real split with Docker networks (council) | Accepted 2026-12-21, amended by 0033 |
| [0030](decisions/0030-behavioral-contract-amendment-for-partitions.md) | Phase 2: amend the behavioural contract for partitions (forced by E8, not by removing Ray) | Accepted 2026-12-21 |
| [0031](decisions/0031-retire-the-ray-runtime.md) | Measure the Ray system, tag it, then remove it from `main` | Accepted 2026-12-21 |
| [0032](decisions/0032-freeze-the-phase-2-interfaces-as-code.md) | Freeze the phase 2 interfaces as code, with thirteen corrections to the design | Accepted 2026-12-22 |
| [0033](decisions/0033-simplify-the-phase-2-design.md) | Simplify the phase 2 design: relays never delete extra copies, no tombstones, clients ask once a second, one limit on calls, one fault file, one report | Accepted 2026-12-22 |



---

## The finding in one paragraph

WhatsApp and Signal have the **retention policy** the brief demands (the server is a transient queue that deletes on delivery) but the **centralized topology** it forbids. Matrix has the **decentralized topology** but keeps **permanent full history** on every participating server. No named reference satisfies requirement R9. The combination exists only in a fourth family the brief does not name (Session, SimpleX, Briar), and our architecture is a synthesis of it: Matrix's causal event model, WhatsApp's and Signal's amnesiac queue semantics, Signal's cryptography, Session's replicated swarms, and SimpleX's opaque addressing.

## The phase 1 design in one paragraph

Ray keeps the relays alive; we keep the data alive. Five named relay actors hold padded ciphertext in memory. Ray restarts a relay whose process or container dies, on a spare node if needed, and it comes back empty. Every message is stored on three relays before its sender sees `sent`, so any two can fail; an unreachable relay is covered by the next one on a fixed ring, and a restarted relay refills from the others before serving. Clients hold the keys, the order, the duplicates filter and the only permanent copy of the history.
