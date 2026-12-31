# How phase 1 meets the methodology

**Source:** *Final Project Methodology — Distributed Systems 2026*, MatCom
**Covers:** the phase 1 system, as submitted (tag `phase-1-submission`)

---

## 1. The three phases

### 1.1 What each one is worth

| Phase | What | Weight | Date |
|---|---|---|---|
| 1 | Ray prototype, architecture and middleware analysis, initial experiment | **15%** | 2026-12-01 (submission) |
| 2 | Native system without Ray | **50%** | 2027-01-01 (architecture report) |
| 3 | Fault campaign, guarantee analysis, Ray/native comparison, **individual defence** | **35%** | Final examination |

### 1.2 The language

Phase 1 uses Python, as the methodology requires together with Ray. Why the later
phases use it too is in [ADR-0019](../decisions/0019-python-for-every-phase.md).

### 1.3 The Ray system is kept

Phase 3 compares the Ray system with the native one: startup, latency
percentiles, recovery time, complexity, and the guarantees that one has and the
other does not. So the Ray system is kept, runnable, under the tag
`phase-1-submission` ([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)).

## 2. The five required artifacts

| # | Artifact | How phase 1 meets it | Where |
|---|---|---|---|
| 1 | Working Ray prototype, with "genuine distributed execution over multiple workers/processes" | Ten containers: the head, seven relay nodes that hold five relay actors, and two clients | `src/`, `scripts/up.sh` in the tag |
| 2 | Architecture diagram: logical components, and the Ray components on which they depend | Two diagrams, one of our components and one of the Ray machinery under them | [`ray-architecture.md`](../design/ray-architecture.md) §2 and §2.1 |
| 3 | Behavioural/API contract with no Ray internals | No actor, node, task or `ObjectRef` appears in it | [`behavioral-contract.md`](../design/behavioral-contract.md) |
| 4 | Middleware dependency map: requirement, mechanism, question | 13 requirements that Ray provides and 14 that are ours | [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) |
| 5 | At least one controlled failure, concurrency or workload experiment | Four records in the methodology's ten-field format | [initial experiments](../experiments/2026-11-26-phase-1-initial-experiments.md) |

## 3. The exit gate

| Question | Answer |
|---|---|
| What problem does my application solve? | Messages reach people whose device is off, and no component becomes a permanent archive. [`behavioral-contract.md`](../design/behavioral-contract.md) §1 |
| What externally visible behaviour must survive the redesign? | [`behavioral-contract.md`](../design/behavioral-contract.md) §§2–5 |
| Which behaviour comes from my code? | 14 requirements. [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) §2 |
| Which behaviour comes from Ray? | 13 requirements. [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) §1 |
| Which failure semantics did I observe rather than assume? | Five, and some of them are not what we assumed. [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) §4 |

## 4. Submission

| Requirement | How it is met |
|---|---|
| GitHub issue with topic, every student's full name **and class group**, and a link to the solution | The issue exists |
| Every member contributes and can defend the whole solution individually | Two authors, and each one reviews the other's work |
| Independent naming and branding; third-party marks preserved as references | "LinkChat" is ours. Ray, WhatsApp, Signal, Matrix, Session, SimpleX, Briar, Jami and Tox appear only as citations |
| Local, reproducible execution; public deterministic tests | `scripts/check.sh`, `scripts/up.sh` and `scripts/scenario.sh all`, and CI runs the same checks |
| Declared use of AI | [`../../ai_use.yml`](../../ai_use.yml) |

## 5. Level-two fault tolerance

> "For both oral defenses, the system must maintain client-side functionality
> and recover when any two components fail simultaneously. This includes two
> logical processes, two entire nodes, or a process and a separate node."

All three shapes are demonstrated, each in a single kill:

| Shape | Scenario | Result |
|---|---|---|
| Two logical processes | `scenario.sh two-processes` | PASS |
| Two entire nodes | `scenario.sh two-nodes` | PASS |
| One process and one node | `scenario.sh one-of-each` | PASS |

Four more scenarios go beyond the minimum: `send-while-down`, `client-mid-send`,
`recipient-offline` and `wipe-all-relays`. All seven pass against real containers
([run log](../experiments/runs/2026-11-28-scenario-all.log)).

**The single point of failure of phase 1 is the head node**
([ADR-0012](../decisions/0012-head-node-policy.md)). It is Ray's GCS, the examiners
exempt it, and phase 2 has no head.

## 6. Fault and Workload Scenario Library mapping

The course keeps canonical scenario IDs "so experiments are comparable". Ours
are named after what they do; this is the mapping for phase 1.

| ID | Library scenario | Our coverage | Where |
|---|---|---|---|
| F0 | Baseline | The first step of the demonstration; `test_three_copy_send.py` | containers + unit |
| F1 | Single process crash | `kill-relay-process.sh`; `two-processes` | containers |
| F2 | Crash and restart | Relay restart then resync before serving (R6) | containers + unit |
| F3 | Slow node | Fake-transport latency only | unit only |
| F4 | Packet loss | Fake-transport drop only | unit only |
| F5 | Minority partition | Excluded from phase 1; required in phase 2 | — |
| F6 | Symmetric partition | Excluded from phase 1; required in phase 2 | — |
| F7 | Heal and reconcile | Resync + hinted handoff after every scenario heals | containers |
| F8 | Lost response after successful effect | Outbox retry over an idempotent store; the message is not duplicated | unit |
| F9 | Duplicate request delivery | Content-hash ids, idempotent store, persistent seen-set; the fake transport duplicates every write | unit |
| F10 | Stale discovery | `ray.get_actor` raising mid-restart, mapped to `RelayUnreachable`, cached handle dropped | containers + unit |
| F11 | Stale replica read | A reader asks three relays and merges, so a relay that missed a write is covered | unit |
| F12 | Concurrent conflicting writes | Two-element vector clock with a deterministic tie-break; both clients show the same order | unit |
| F13/F14 | 2PC coordinator/participant | **Not applicable.** No transactions and no two-phase commit; a write is a quorum of idempotent stores |
| F15 | Leader failure | **Not applicable.** No leader and no election; placement is a hash ring every node computes identically |
| F16 | Overload | Per-mailbox and total quotas, `MailboxFull` | unit only |
| F17 | Retry amplification | Outbox backoff with jitter | unit only |
| F18 | Churn | Fixed relay set | — |
| F19 | Disconnected CRDT updates | **Not applicable.** No CRDT; records never change |
| F20 | Unauthorized operation | `ack` refused unless signed by the mailbox's reader ([ADR-0018](../decisions/0018-signed-acknowledgements.md)) | unit only |
| F21 | Replay of authenticated mutation | A captured credential re-acknowledges the same records; `ack` is idempotent, so replay is harmless by construction | unit |

Against the methodology's **common minimum campaign** of eight classes, phase 1
covers baseline, single crash, crash and restart, duplicate and lost-response
semantics, and concurrency. Delay, loss and overload are covered by unit tests
only, and partitions are outside phase 1.

## 7. Common distributed-systems baseline

| Requirement | Phase 1 |
|---|---|
| Multiple independent processes/nodes | Ten containers |
| No implicit shared memory | Separate containers, with no volume shared between logical nodes |
| Explicit network communication | Through Ray |
| Concurrent clients/operations | Concurrency groups inside a relay, and two clients |
| Discovery / bootstrap / membership | Ray's |
| Durable acknowledged state | `sent` means three relays in memory; the client's history is on disk, with WAL and `synchronous=FULL` |
| Single-node failure behaviour | Measured: about 31 s for a container and about 1.3 s for a process |
| Latency / loss / partition behaviour | Latency and loss in unit tests; partitions are outside phase 1 |
| Recovery and reconciliation | A relay fills up before it serves; hinted handoff |
| Retry and duplicate semantics | Every operation can be repeated, and the client recognises a repeated message |
| Configurable deployment parameters | Every topology value is an environment variable in `scripts/env.sh`, listed in the README of the tag |
| Structured logs and stable identifiers | Plain-text logs, with stable relay names and envelope ids. Phase 2 writes JSON logs ([ADR-0028](../decisions/0028-structured-logs-and-inspection.md)) |
| Explicit trust/security model | Self-certifying ids and signed acknowledgements ([ADR-0018](../decisions/0018-signed-acknowledgements.md)); relays are trusted only to store and forget |
| Local, reproducible execution | One script starts it |
| Public deterministic tests | 507 tests, with seeded random failures, in CI |

> "A partition does not imply that both sides must remain writable. You must
> state the consistency/availability trade-off selected by the architecture."

Phase 1 does not claim partition tolerance. Phase 2 chooses **AP**
([ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)).

## 8. The limits of phase 1

- **There is no authentication between nodes.** Ray offers token authentication,
  which is on by default only from Ray 2.61, and we run 2.60.0 without it. The
  cluster relies on its isolated Docker network, with only the client ports and the
  dashboard published.
- **The head is a single point of failure** (section 5).
- **Partitions are not tolerated.**
- **Delay, packet loss and overload** are tested against the fake transport and not
  between containers.
- **The container scenarios use two clients and one conversation.** There is no run
  with many clients at once, and no latency percentiles.
