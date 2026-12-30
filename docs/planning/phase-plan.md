# The three phases

**Source:** the examiners' rules, in [`../research/00-problem-analysis.md`](../research/00-problem-analysis.md) section 6, and their written *Final Project Methodology*. How phase 1 meets the methodology is in [`methodology-compliance.md`](methodology-compliance.md).

---

## 1. What each phase requires

| | Phase 1 | Phase 2 | Phase 3 |
|---|---|---|---|
| Weight | **15%** | **50%** | **35%** |
| Date | **2026-12-01** (submission) | **2027-01-01** (architecture report; the system itself is defended in phase 3) | First oral defence **2027-02-01**, individual |
| Platform | Ray and Python. Use every Ray feature that applies naturally; do not reimplement what Ray offers | No Ray. Everything redesigned and implemented by us, **in Python** ([ADR-0019](../decisions/0019-python-for-every-phase.md)) | Both, side by side |
| Delivers | Working prototype, architecture diagram, behavioural contract, middleware dependency map, initial experiment | The native system and a five-section architecture report | Fault/workload campaign, guarantee analysis, Ray/native comparison, individual defence |
| Failures to tolerate | Any two elements at once | Any two, with **no exempt component** | Demonstrated under the campaign |
| Partitions | Not required | **Required** | Tested |
| Head node | Exists, is never killed | Does not exist | — |
| Constant in all three | Docker without Compose; the brief's requirements R1 to R9; **the externally visible behavioural contract**; reasoning about edge cases and tradeoffs |

The behavioural contract is the invariant the methodology cares most about: the
internal architecture is *expected* to change when Ray goes, and the contract is
what both implementations are measured against. It is in
[`../design/behavioral-contract.md`](../design/behavioral-contract.md).

The phase 1 system is kept under the tag `phase-1-submission`, because phase 3
compares the two ([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)).

## 2. What phase 2 replaces

Phase 1 hands a list of jobs to Ray. In phase 2 each one is ours.

| Job | Phase 1 (Ray) | Phase 2 (ours) | Decision |
|---|---|---|---|
| Nodes finding each other | Join through the head's address | Every process carries the same fixed list of relays | [0021](../decisions/0021-static-relay-roster.md) |
| Knowing who is alive | GCS health checks | Each relay probes all the others every second | [0022](../decisions/0022-all-to-all-reachability-probing.md) |
| Remote calls | Actor method calls | asyncio TCP with our own framing and message types | [0023](../decisions/0023-asyncio-tcp-wire-protocol.md) |
| Finding a relay | Named actors | The same fixed list: a name gives its address | [0021](../decisions/0021-static-relay-roster.md) |
| Bringing a failed relay back | `max_restarts` | Nobody of ours does. A relay that is started again comes back empty and refills from the others | [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md) |
| Retrying calls | `max_task_retries` | The client's outbox, with growing pauses | [0006](../decisions/0006-message-ttl-and-expiry.md) |
| Concurrency inside a relay | Async actor, concurrency groups | One event loop and one limit on the calls served at once | [0033](../decisions/0033-simplify-the-phase-2-design.md) |
| Access control between nodes | None enabled; network isolation only | TLS certificates | [0027](../decisions/0027-mutual-tls-between-relays.md) |
| Observability | Dashboard, state CLI | JSON logs, each relay's `status`, and `inspect` | [0028](../decisions/0028-structured-logs-and-inspection.md) |

And the assumptions that phase 1 makes do not hold in phase 2:

| Phase 1 assumption | Phase 2 reality | Consequence |
|---|---|---|
| No partitions; a silent relay is dead | A silent relay may be alive on the other side | A side with three relays keeps confirming messages, and a side with fewer keeps them `pending` ([0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)) |
| Ray restores a dead relay | A dead relay may stay dead | The other relays copy its records until there are three copies again ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) |
| A restarted relay syncs once and is correct | Two sides accept writes separately and must merge afterwards | Relays compare what they hold every two seconds and copy what is missing ([0024](../decisions/0024-repair-converges-to-the-target-set.md)) |
| Reading from three relays is enough | The copies may be on any of the relays | A client asks every relay it can reach, and there are seven ([0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)) |

**Availability under partition.** In a messenger, a user on either side of a partition should still be able to send to anyone reachable, and the messages should merge when the partition heals. That is an AP choice, and it is safe for us because envelopes never change and are named by their content: two sides can never hold conflicting versions of the same record, only different sets of records, and merging sets is a union. The full argument is in [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) and in [Report 4](../reports/Report4-Phase-2-Architecture-Report.md).

## 3. What carries over

These parts of `linkchat.core` are the same in both phases:

- identity, X3DH, Double Ratchet;
- the envelope format, the padding, the content-hash ids;
- the client: outbox, seen-set, ordering, SQLite history;
- the web UI and the client's HTTP layer;
- the fake transport and the fault-injection tests built on it.

These change, because of partitions or because nobody restarts a relay:

- `core/ring.py` also says which relays should hold a mailbox now, among the ones that can be reached;
- the mailbox store keeps no tombstones ([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md));
- the repair logic compares and copies between running relays.

**The rule that makes this work:** no module under `linkchat.core` imports Ray, and it reaches relays only through the interfaces in `core/ports.py`. A test fails the build otherwise. This is [ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md).

## 4. What phase 1 built

1. *Built:* store, fetch and acknowledge over three copies before `sent`; stand-ins; sync on restart; hinted handoff; expiry and tombstones; duplicate suppression; ordering; local history; authenticated encryption between clients; `wait_for_mail`; relay counters; an overlay view; and the scripts that kill any two elements and check that nothing is lost.
2. *Not built:* periodic comparison between relays; streaming delivery; padding to several size classes; delivery and read receipts; any direct client-to-client path. The reasons are in [ADR-0014](../decisions/0014-phase-1-scope-cuts.md).

## 5. How phase 2 is built

The steps, and who does each one, are in [`phase-2-blueprint.md`](phase-2-blueprint.md).

## 6. Phase 3 outline

| Goal | What it means |
|---|---|
| **Fault/workload campaign** (10%) | The eight scenario classes of the methodology's common minimum campaign, plus the project-specific ones, each written as an experiment record. The mapping from our scenario names to the course's F0–F21 vocabulary is in [`methodology-compliance.md`](methodology-compliance.md) §6 |
| **Correctness/guarantee analysis** (5%) | What the system guarantees under those faults, as observable histories, and the evidence for each claim |
| **Ray/native comparison** (5%) | Phase 1 against phase 2: implementation complexity, explicit mechanism count, dependencies, startup, latency percentiles, recovery time, failure behaviour, and guarantees present in one and absent in the other. **No requirement that the native version wins** |
| **Individual technical defence** (10%) | Each author alone: predict a fault before it is injected, locate where a guarantee is implemented, name an invariant, explain why an operation is idempotent, state the consistency model, identify a single point of failure, justify a timeout, modify a small part live, and explain an AI suggestion accepted or rejected |
| **Reproducibility, report, disclosure** (5%) | One command to run it, the report, and [`../../ai_use.yml`](../../ai_use.yml) |

## 7. The examiners' answers

| Question | Answer |
|---|---|
| Does phase 2 keep the two-failure requirement? | **Yes**, and for the oral defence of the native system |
| Is any element guaranteed not to fail in phase 2, as the head is in phase 1? | **No.** No exemption is given, and phase 2 has no head by design |
| Is each delivery a live defence, a submission, or both? | Parts 1 and 2 are **submissions**; part 3 is the **individual oral defence** |
| Is the written deliverable expected in Spanish? | **No, English is accepted** |
