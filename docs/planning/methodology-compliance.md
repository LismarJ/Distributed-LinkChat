# Compliance with the examiners' methodology

**Status:** second audit · **Dates:** 2026-11-26 (first), 2026-11-28 (second) · **Three days to the phase 1 submission**
**Source:** *Final Project Methodology — Distributed Systems 2026*, MatCom
**Re-run:** before each of the three submissions

**Read §0 first.** It is the 2026-11-28 re-audit and replaces the action list
and verdict of the first audit (§§9–10), which are kept below as the record of
what was found on 2026-11-26.

---

## 0. Second audit — 2026-11-28

The methodology was re-read in full against the repository, and everything
that could be verified by running it was run, rather than taken from the
first audit.

### 0.1 What was verified today, by running it

| Check | Result | Evidence |
|---|---|---|
| `scripts/check.sh` (ruff, ruff format, mypy --strict, pytest) | **Green.** 507 passed, 20 skipped (the `fork`/`SIGKILL` cases, Linux only) | Run on `main` @ `b78b48f` |
| Image rebuilt from the `main` tip | **Yes.** The image on the machine was from 2026-11-26 01:22 UTC and **predated** the last merges (signed acks, bundle checks); it was rebuilt so the run below tests the code being submitted | `scripts/up.sh --build` |
| Cluster from the README instructions | **Up**: head, seven relay nodes, two clients; every relay `READY` about 40 s after the containers start | `scripts/up.sh` output |
| Level-two fault tolerance, all three shapes, plus four more | **7 of 7 PASS** in 155 s: `two-nodes`, `two-processes`, `one-of-each`, `send-while-down`, `client-mid-send`, `recipient-offline`, `wipe-all-relays` | [`../experiments/runs/2026-11-28-scenario-all.log`](../experiments/runs/2026-11-28-scenario-all.log), the **first committed container evidence** (first audit, action 8) |
| `docs/research-and-design`, the only remote branch with commits not on `main` | **Nothing lost.** All nine commits are on `main` as equivalent patches (`git cherry` shows none outstanding); the branch is safe to delete | `git cherry main origin/docs/research-and-design` |

### 0.2 What changed since the first audit

- **The Go question is closed.** The examiners allowed Python for the whole
  project ([ADR-0019](../decisions/0019-python-for-every-phase.md)). The
  largest risk of the first audit is gone, and ADR-0013's Ray-free core pays
  off as designed. **Archive the examiners' reply** in the repository or
  record who gave it and when; the methodology's rule is that unrecorded
  permission is no permission.
- **Phase 3 is planned** in [`phase-plan.md`](phase-plan.md) §6.
- **Artifact 2 is strengthened.** The methodology asks the diagram to show
  "the important Ray/runtime components on which those components depend".
  The existing diagram showed only the head's GCS. A runtime-level diagram is
  now in [`../design/ray-architecture.md`](../design/ray-architecture.md) §2.1:
  raylets, worker processes, the direct actor-call path that bypasses the
  head, the GCS health check behind the ~31 s failover, and the plasma store
  we deliberately do not use.

### 0.3 The five phase 1 artifacts, re-read against the methodology's wording

| # | Artifact | Verdict | Note |
|---|---|---|---|
| 1 | Working Ray prototype, "genuine distributed execution over multiple workers/processes" | **Meets it.** Ten containers, five relay actors on separate nodes, verified today | — |
| 2 | Diagram: logical components and the Ray/runtime components they depend on | **Meets it** since §2.1 was added today | — |
| 3 | Behavioural/API contract with no Ray internals | **Meets it.** No actor, node, task or `ObjectRef` appears; §6 checks this explicitly | — |
| 4 | Middleware dependency map in the requirement / mechanism / question shape | **Meets it**, and adds a provisional-answer column and the observed-versus-assumed table | — |
| 5 | At least one controlled failure, concurrency or workload experiment | **Exceeds it.** Four records in the methodology's ten-field format | Its "logs not committed" caveat is now answered by the run log above |

Exit gate: all five questions are answerable from written, measured evidence
(unchanged from §3).

### 0.4 What is not ready, ranked by what it costs if left

**Blocking, in the sense that the submission is not complete without it**

1. **The GitHub submission issue.** Topic, every member's full name **and
   class group**, and the repository link. The methodology is explicit: the
   project "counts as submitted once your team opens a GitHub issue". It could
   not be checked from here (the GitHub CLI is not logged in, by our own rule).
   **Still unverified after two audits.** Five minutes, binary, and worth more
   than everything else on this list.
2. **Commit and push today's changes**, so the submitted repository contains
   ADR-0019, the §2.1 diagram and the run log. Refresh the counts in
   [`../../ai_use.yml`](../../ai_use.yml) in that commit: it says 111 commits
   and 41 with an AI co-author, and `main` now has 119 and 49. The disclosure
   is graded (Phase 3, "reproducibility, report and disclosure") and should
   not be visibly stale.

**Will be read by a grader and currently contradicts the submission**

3. **Report 2 is dated 2026-11-11 and describes a design that is not yet
   built.** Its §9 says phase 2's failure requirement is "not yet stated", §14
   still calls the cluster size "the first thing we measure", and §15 says
   "the design rests on Ray behaviour we have read about and not yet run" and
   lists ADRs 0004, 0005 and 0011 as waiting for the spike. Every one of those
   was answered between 2026-11-24 and 2026-11-28. A grader scoring
   "architecture and middleware dependency analysis" (5%) who opens the report
   first sees an unverified plan. **Cheapest fix:** a dated banner at the top
   of Report 2 pointing to the five artifact documents as the current phase 1
   record, plus correcting §§9, 14 and 15.
4. **Three load-bearing ADRs still read "proposed, pending the spike":**
   [0004](../decisions/0004-discovery-through-ray.md),
   [0005](../decisions/0005-three-copies-before-sent.md),
   [0011](../decisions/0011-relays-as-ray-supervised-actors.md). They are the
   discovery, durability and supervision decisions the submitted system is
   built on, implemented and measured. Accepting them is the team's call, not
   an audit's, but leaving them "proposed" says the design is undecided.
   ADR-0006 (TTL) and ADR-0008 (relay interface, envelope format) are still
   listed as "pending" although both are implemented (`core/mailbox.py`,
   `core/crypto/wire.py`); write them or drop them from the pending list.
   [`../design/ray-architecture.md`](../design/ray-architecture.md) §14 "Open
   items" is stale in the same way.

**Not required for 1 December, but cheapest now**

5. **Rehearsal (gate G5).** The runbook still reads "to be rehearsed" and no
   rehearsal is recorded. Note what the methodology actually says: part 1 is
   a **submission** ("submit a working implementation"), and the oral defence
   is part 3. So the live demonstration is not what 1 December grades; a
   grader running it from the README is. That path was verified today. The
   rehearsal still matters, but as defence preparation, where each author
   presents the other's track.
6. **Phase 1 numbers for the phase 3 comparison**, while the Ray cluster is
   alive: send latency percentiles under a concurrent multi-client workload,
   and a mechanism and dependency count. Startup (~40 s to every relay `READY`)
   and recovery (~31 s node, ~1.3 s process) are measured.
7. **Tag the submitted commit** (for example `phase-1-submission`), so phase 3
   can rebuild exactly what was submitted.

**Carried to phase 2/3, unchanged:** structured logs; container-level delay,
loss and overload (F3, F4, F16, F17); a concurrent multi-client workload;
partitions (F5–F7); and whether the written deliverable must be in Spanish.

### 0.5 Verdict

**Phase 1 is ready to submit on the technical side.** The prototype is real,
distributed, and verified today on a fresh build of the code being submitted:
all checks are green and all seven failure scenarios pass, including every
two-failure shape the methodology names. All five artifacts exist and meet the
methodology's wording.

**The submission is not complete** until the GitHub issue exists (item 1) and
today's changes are pushed (item 2). Before 1 December the written material
should also stop contradicting the system (items 3 and 4), because a grader
reads it alongside the code. None of these is code work; together they are
about half a day.

### 0.6 Resolved the same day

- **Item 3, Report 2:** brought to the submission state. A banner points to
  the five artifact documents; §9 has the three phases; §§11, 12 and 14
  carry the measured numbers; §15 is a complete, accepted decision index.
  Report 1's revision note and its ADR-0005 reference were updated with it.
- **Item 4, the ADRs:** 0004, 0005 and 0011 are accepted, each with an
  *Accepted* section holding the measurements that settled it. 0007 and 0015
  no longer say "pending team review". **0006** (TTL and expiry) and **0008**
  (relay interface and envelope format) are written. Nothing is pending.
  `ray-architecture.md` §14 and the `ray_runtime` docstrings that said
  "pre-spike, not run against Ray" are corrected.
- **A finding the ADR work surfaced.** The frozen behavioural contract said a
  message that expires uncollected becomes `not_delivered` and "the sender is
  told". The code has never done that: `not_delivered` means the TTL passed
  *before* three relays confirmed (`core/client/outbox.py`), and a `sent`
  message that expires uncollected stays `sent`. Telling the sender would need
  a delivery receipt, which is out of phase 1. The contract, `fault-tolerance.md`,
  `technology-stack.md` and Report 2 now say what the system does. The
  contract records the change under its own change control. No guarantee in
  the contract's §4 changed.
- **A second finding: Ray token authentication was never enabled.** Five
  documents, including the middleware dependency map (artifact 4) and
  Report 2, said the cluster used it. No script, Dockerfile or entrypoint sets
  `RAY_AUTH_MODE`, and on Ray 2.60.0 it is off by default (it becomes the
  default in 2.61). The phase 1 cluster has **no authentication between
  nodes** and relies on the isolated Docker network, with only the client
  ports and the dashboard published. Every document now says that. It is a
  limit to state at the defence before being asked. Enabling it the day
  before submission would change the image and every container's start-up
  for a property phase 1 does not claim, so it is not done.
- **Configuration is documented.** The root README has a generated table of
  every `LINKCHAT_*` variable, its default and the script that reads it. The
  methodology's baseline asks for "configurable deployment parameters".

Items 1, 2, 5, 6 and 7 of §0.4 remain open, and item 1 is still the one that
decides whether the project counts as submitted.

---

## Record of the first audit, 2026-11-26

The methodology was read in full on 2026-11-26 and audited against the
repository. Until that day **no document in this project referenced it**: the
plan was built from the brief and the examiners' verbal clarifications of
2026-11-11. Most of what we built is unaffected by that, and three things are
not. Those three are in section 1.

---

## 1. What the methodology changes

### 1.1 The project is three phases, not two, and phase 1 is 15%

Everything we have written assumes two deliveries. The methodology defines
three graded phases:

| Phase | What | Weight | Date |
|---|---|---|---|
| 1 | Ray prototype + architecture/middleware analysis + initial experiment | **15%** | 2026-12-01 (submission) |
| 2 | Native system, no Ray, "normally Go" | **50%** | 2027-01-01 (architecture report) |
| 3 | Fault campaign, guarantee analysis, Ray/native comparison, **individual defence** | **35%** | Final examination |

Two consequences worth internalising:

- **85% of the mark comes after 2026-12-01.** We have been treating 1 December
  as the project's centre of gravity. It is the smallest of the three.
- **Phase 3 does not exist in our planning at all.** `phase-plan.md` ends at
  phase 2. A tenth of the whole mark is a fault/workload campaign and another
  tenth is each author defending the system alone.

### 1.2 Phase 2 "should normally use Go"

> **Resolved 2026-11-28:** the examiners allowed Python for the whole project
> ([ADR-0019](../decisions/0019-python-for-every-phase.md)). Kept below as the
> reasoning that was put to them.

> "The core implementation should normally use Go for native services. Another
> language may be justified when the project domain has a strong reason, but
> changing language cannot be used to hide the required distributed mechanisms
> behind another framework."

Our entire phase 2 strategy assumes Python.
[ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md) exists precisely so
that `linkchat.core` — about 2 000 statements of crypto, replication, repair,
ordering and history — carries over untouched. If phase 2 must be Go, that
advantage is gone and roughly half the system is rewritten in a language the
project has not used.

**This is the single largest open risk in the project**, and it is a question
for the instructors, not a decision we may take quietly. The methodology is
explicit about how to handle doubt: *ask before using it, and if you receive no
reply, the answer is no.*

The case for Python, if we make it, is a genuine domain argument and not a
convenience one:

1. **The cryptography.** [ADR-0009](../decisions/0009-adopt-a-cryptography-library.md)
   adopted maintained X3DH and Double Ratchet libraries rather than writing a
   ratchet from the specification in three weeks. Those libraries are Python.
   Rewriting in Go means either finding equivalent audited Go libraries or
   writing the ratchet ourselves — the exact risk ADR-0009 retired.
2. **It hides nothing.** The rule's purpose is that a language change must not
   conceal the distributed mechanisms behind a framework. Ours would be plain
   `asyncio` TCP with our own framing, our own membership, our own failure
   detector — no framework at all. Every mechanism stays ours and inspectable.
3. **The Ray-free boundary is already enforced in CI**, so the "native
   mechanisms" layer is genuinely separable and genuinely ours.

**Action:** ask the instructors in writing, this week, and record the answer as
an ADR. Until there is a reply, plan for Go as the default and treat the Python
continuation as the thing we are requesting.

### 1.3 The Ray implementation must survive

Phase 3 requires a **Ray/native comparison** across dimensions including
startup behaviour, latency percentiles, recovery time, implementation
complexity and "guarantees present in one implementation but absent in the
other". That is 5% of the mark, and it is impossible if phase 1 is deleted or
left unrunnable.

It also means **the measurements must be taken while the Ray system is alive**.
Recovery time we have (~31 s node, ~1.3 s process). Startup time, latency
percentiles, throughput and mechanism counts we do not. Those should be
captured before attention moves to phase 2, because reconstructing a working
Ray cluster in January to measure it will be far more expensive than measuring
it this week.

---

## 2. Phase 1 required artifacts

| # | Artifact | Status | Where |
|---|---|---|---|
| 1 | Working Ray prototype | **Done.** Genuine distributed execution: 10 containers, five relay actors across seven nodes, two clients | `src/`, `scripts/up.sh` |
| 2 | Architecture diagram | **Done**, as an ASCII cluster diagram showing our components and the Ray components they depend on | [`ray-architecture.md`](../design/ray-architecture.md) §2 |
| 3 | Behavioural/API contract | **Done 2026-11-26.** Did not exist before; now written and frozen | [`behavioral-contract.md`](../design/behavioral-contract.md) |
| 4 | Middleware dependency map | **Done 2026-11-26.** Existed only as two partial tables in two documents, in neither's required shape | [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) |
| 5 | Initial experiment | **Done 2026-11-26.** Four experiments in the required record format; the data existed as narrative, not as records | [`../experiments/2026-11-26-phase-1-initial-experiments.md`](../experiments/2026-11-26-phase-1-initial-experiments.md) |

## 3. Phase 1 exit gate

The methodology freezes the contract once these are answerable.

| Question | Answer |
|---|---|
| What problem does my application solve? | Messages reach people whose device is off, and no component becomes a permanent archive. [`behavioral-contract.md`](../design/behavioral-contract.md) §1 |
| What externally visible behaviour must survive the redesign? | [`behavioral-contract.md`](../design/behavioral-contract.md) §§2–5, frozen 2026-11-26 |
| Which behaviour comes from my code? | 14 requirements. [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) §2 |
| Which behaviour comes from Ray? | 13 requirements. [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) §1 |
| Which failure semantics did I observe rather than assume? | Five, two of which contradicted what we assumed. [`middleware-dependency-map.md`](../design/middleware-dependency-map.md) §4 |

**The gate is passable.** All five have written answers grounded in measurement.

## 4. Submission mechanics

| Requirement | Status |
|---|---|
| GitHub issue with topic, every student's full name **and class group**, and a link to the solution | **Confirmed by the team on 2026-12-21: the issue exists.** (It was unverified at both audits.) The project counts as submitted only once the issue exists. Nothing in the repository records it |
| Every member contributes and can defend the whole solution individually | On track: 111 commits across two authors, with a cross-review practice recorded in the work plan |
| Independent naming and branding; third-party marks preserved as references | **Compliant.** "LinkChat" is ours; Ray, WhatsApp, Signal, Matrix, Session, SimpleX, Briar, Jami and Tox appear only as descriptive citations in the research notes and reports |
| Local, reproducible execution; public deterministic tests | **Compliant.** `scripts/check.sh`, `scripts/up.sh`, `scripts/scenario.sh all`, CI running the same checks |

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

Plus four beyond the minimum: `send-while-down`, `client-mid-send`,
`recipient-offline`, `wipe-all-relays`. Seven of seven, verified on two
independent clean runs against real containers.

**The caveat to state out loud at the defence.** Phase 1 has one component the
examiners exempted: the head node
([ADR-0012](../decisions/0012-head-node-policy.md)). It is a genuine single
point of failure, and the methodology's defence explicitly asks candidates to
"identify a single point of failure". The honest answer is: the head is it, it
is Ray's GCS, the exemption is theirs and not ours, and phase 2 has no head at
all. Say that before being asked.

## 6. Fault and Workload Scenario Library mapping

The course keeps canonical scenario IDs "so experiments are comparable". Ours
are named after what they do; this is the mapping. Phase 3's campaign should
cite the F-IDs.

| ID | Library scenario | Our coverage | Where |
|---|---|---|---|
| F0 | Baseline | Beat 1 of the runbook; `test_three_copy_send.py` | containers + unit |
| F1 | Single process crash | `kill-relay-process.sh`; `two-processes` | containers |
| F2 | Crash and restart | Relay restart then resync before serving (R6) | containers + unit |
| F3 | Slow node | Fake-transport latency only | **unit only** |
| F4 | Packet loss | Fake-transport drop only | **unit only** |
| F5 | Minority partition | Excluded from phase 1; **required in phase 2** | — |
| F6 | Symmetric partition | Excluded from phase 1; **required in phase 2** | — |
| F7 | Heal and reconcile | Resync + hinted handoff after every scenario heals | containers |
| F8 | Lost response after successful effect | Outbox retry over an idempotent store; the message is not duplicated | unit |
| F9 | Duplicate request delivery | Content-hash ids, idempotent store, persistent seen-set; the fake transport duplicates every write | unit |
| F10 | Stale discovery | `ray.get_actor` raising mid-restart, mapped to `RelayUnreachable`, cached handle dropped | containers + unit |
| F11 | Stale replica read | A reader asks three relays and merges, so a relay that missed a write is covered | unit |
| F12 | Concurrent conflicting writes | Two-element vector clock with a deterministic tie-break; both clients show the same order | unit |
| F13/F14 | 2PC coordinator/participant | **Not applicable.** No transactions and no two-phase commit; a write is a quorum of idempotent stores |
| F15 | Leader failure | **Not applicable.** No leader and no election; placement is a hash ring every node computes identically |
| F16 | Overload | Per-mailbox and total quotas, `MailboxFull` | **unit only** |
| F17 | Retry amplification | Outbox backoff with jitter | **unit only** |
| F18 | Churn | Fixed relay set in phase 1; **a phase 2 concern** | — |
| F19 | Disconnected CRDT updates | **Not applicable** as stated, though the phase 2 merge is a set union of immutable records, which is the same argument |
| F20 | Unauthorized operation | `ack` refused unless signed by the mailbox's reader ([ADR-0018](../decisions/0018-signed-acknowledgements.md)) | **unit only** |
| F21 | Replay of authenticated mutation | A captured credential re-acknowledges the same records; `ack` is idempotent, so replay is harmless by construction | unit |

Against the methodology's **common minimum campaign** of eight classes: we are
complete on baseline, single crash, crash/restart, duplicate/lost-response
semantics and concurrency; thin on delay/loss and overload (unit only); and
absent on partitions, which phase 1 excludes by agreement and phase 2 requires.

## 7. Common distributed-systems baseline

Audited item by item. Phase 1 is a Ray prototype, so some rows are properly
phase 2's, and are marked.

| Requirement | Status |
|---|---|
| Multiple independent processes/nodes | Compliant: 10 containers |
| No implicit shared memory | Compliant: separate containers, no shared volumes between logical nodes |
| Explicit network communication | Compliant, via Ray in phase 1 |
| Concurrent clients/operations | Partial: concurrency groups and the parked-reader path are exercised; **no multi-client concurrent workload has been run** |
| Discovery / bootstrap / membership | Ray's in phase 1, by design; ours in phase 2 |
| Durable acknowledged state | Compliant and precisely stated: `sent` = three relays in memory; client history on disk with WAL and `synchronous=FULL` |
| Single-node failure behaviour | Compliant, measured |
| Latency / loss / partition behaviour | **Gap:** latency and loss are unit-only; partitions are phase 2 |
| Recovery and reconciliation | Compliant: resync before serving, hinted handoff |
| Retry and duplicate semantics | Compliant |
| Configurable deployment parameters | Compliant: every topology value is an environment variable in `scripts/env.sh`. In phase 2, the settings of a process are environment variables too ([interface freeze](../design/phase-2-interface-freeze.md), section 6.1), and `scripts/native/env.sh` holds the values of the Docker system |
| **Structured logs and stable identifiers** | **Gap.** Logging is printf-style (`log.warning("%s: ...")`). Stable identifiers exist (relay names, envelope ids) but there is no structured format a grader could filter. Phase 2/3 work |
| Explicit trust/security model | Compliant since [ADR-0018](../decisions/0018-signed-acknowledgements.md): self-certifying ids, signed acks, relays trusted only to store and forget |
| Local, reproducible execution | Compliant |
| Public deterministic tests | Compliant: 507 passing, seeded fuzz, CI |

> "A partition does not imply that both sides must remain writable. You must
> state the consistency/availability trade-off selected by the architecture."

Stated: phase 1 does not claim partition tolerance. Phase 2 chooses **AP**, and
the reason it is safe is specific rather than hand-waved — envelopes are
immutable and content-addressed, so two sides can never hold conflicting
versions of one record, only different sets, and merging sets is a union. The
only operation that could conflict is deletion. A deletion that missed one side is
repeated by the recipient, whose client recognises the message
([ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)).

## 8. The four questions phase-plan.md left open

`phase-plan.md` §6 listed four questions for the examiners. The methodology
answers three.

| Question | Answer |
|---|---|
| Does phase 2 keep the two-failure requirement? | **Yes.** "For both oral defenses" — it applies to the native system |
| Is any element guaranteed not to fail in phase 2? | **No exemption is given.** Phase 1's head exemption does not carry over, and phase 2 has no head by design |
| Is each delivery a live defence, a submission, or both? | Parts 1 and 2 are **submissions**; part 3 is the **oral defence**, individually, at the official exam timetable |
| Is the written deliverable expected in Spanish? | **No, English is accepted** (answered 2026-12-21; [ADR-0003](../decisions/0003-english-for-all-documentation.md)) |

## 9. Ranked actions

**Before 2026-12-01 (five days)**

1. **Confirm the GitHub submission issue exists** with topic, both authors'
   full names and class groups, and the repository link. Without it the project
   is not submitted, whatever the code does. *Highest value per minute of
   anything in this document.*
2. **Ask the instructors the Go question** (§1.2), in writing, and the language
   question (§8) with it. Reply time is outside our control, so the clock
   starts when we send it, not when we decide.
3. **Capture the phase 1 numbers for the phase 3 comparison** (§1.3) while the
   Ray cluster is alive: startup time, send latency percentiles under a
   concurrent workload, and mechanism/dependency counts.
4. Three clean rehearsals and the written deliverable — the existing G5.

**Phase 2 planning (from 2026-12-02)**

5. Add a **phase 3** to `phase-plan.md`: the campaign, the comparison and
   individual-defence preparation are 35% and currently unplanned.
6. Adopt the methodology's **architecture report template** (five sections) as
   the shape of the January submission, and its **ADR decision table**
   (requirement / Ray phase 1 / native candidates / selected / trade-off) as
   the shape of the phase 2 decisions.
7. Close the baseline gaps: **structured logging**, container-level delay and
   loss (F3/F4), overload (F16/F17), and a concurrent multi-client workload.
8. Commit experiment evidence under `docs/experiments/runs/` rather than
   leaving it in scratch directories.

**Standing**

9. Keep the Ray implementation runnable and tagged. Phase 3 needs it.
10. Re-run this audit before each submission.

## 10. Verdict

**Phase 1 complies.** The prototype works and is genuinely distributed, all
five required artifacts now exist, the exit gate is answerable from measurement
rather than assumption, and level-two fault tolerance is demonstrated in all
three shapes the methodology names. Against the 15% rubric — prototype 7%,
architecture and middleware analysis 5%, initial experiment 3% — the evidence
is in place for each component.

Three caveats, in order of how much they should worry us:

1. **The Go question is unresolved** and it governs half the remaining mark.
2. **Phase 3 is unplanned**, and it is 35%.
3. **The submission issue is unverified**, and it is binary.

None of the three is a code problem. The code is in better shape than the plan
around it.
