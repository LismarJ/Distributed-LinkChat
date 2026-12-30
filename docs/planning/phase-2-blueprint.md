# Phase 2 blueprint: building the native LinkChat

**Status:** plan, decisions accepted 2026-12-21 · **Written:** 2026-12-21 · **Revised:** 2026-12-21, after an adversarial review (§8), and again with the team's answers: two people, every day, due at the end of 1 January · **Due:** the report at the end of 2027-01-01, the system at the first oral defence on **2027-02-01** (§4)
**For:** the team (two developers, A1), working with Claude Code
**Executes:** [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), the [interface freeze](../design/phase-2-interface-freeze.md) and [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) to [ADR-0034](../decisions/0034-one-home-for-each-rule.md)
**Supersedes:** the day windows of [`phase-plan.md`](phase-plan.md) §5, all of whose early dates have passed

Each step below is one pull request, written so that either developer, or a
coding agent, can pick it up cold. It carries its own context, tasks,
verification commands, exit criteria and rollback. Read §1 to §5 once; after
that, each step stands alone.

---

> **Interfaces, 2026-12-22.** The freeze of S0 task 4 is written:
> [`../design/phase-2-interface-freeze.md`](../design/phase-2-interface-freeze.md),
> with the code it points to. Read it before starting any step.
> [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md)
> (accepted) moves some tasks between steps S0 to S6. Where it differs from a
> step below, the ADR wins.

> **Simplified, 2026-12-22.**
> [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md) removed the drop rule,
> tombstones, parked `wait` calls and the separate limits per kind of call. The steps
> below are already corrected. The days in §4 were **not** estimated again: S3, S4 and S5
> now have less work than their days. References to the SDD (Report 3) are background
> only. Where it disagrees with Report 4 or the freeze, it is wrong.

> **Refactored, 2026-12-26.** [ADR-0034](../decisions/0034-one-home-for-each-rule.md) gave each rule
> of the relay and the client one module. It is a pull request of its own, outside the steps, with
> its [tickets](../../.scratch/deep-modules/spec.md). It changes no guarantee and no message format.
> What it changes for the steps:
>
> | Step | What is different now |
> |---|---|
> | S1, S3 | The store holds the key bundles and makes the pages of a refill. Placement is remembered |
> | S2a, S4 | `native/settings.py` reads the environment. Only the gateway limits the time of a call. `fetch` has no credential |
> | S5f | The relays behind the fake network are the real ones. Write no rule of the relay in the fake |
> | S5 | Rules 9 to 13 of the freeze belong inside the repair module, not in the relay's loop |
> | S6 | A script that passes an empty variable now stops the process. `up-relay.sh` and `up-client.sh` pass none |
> | S7 | Measure `status` on a full relay again: the store was the slow part |

## 1. Assumptions and open questions for this plan

Nothing here is guessed. These are the facts the schedule rests on, and the
ones still missing.

| # | Assumption or question | Effect if wrong | Settled at |
|---|---|---|---|
| A1 | **Two developers (confirmed by the team, 2026-12-21)**: Dev A (relay track) and Dev B (client and infrastructure track), as in phase 1. Dev A is Jocdan and Dev B is Lianet | Re-split §3 | S0 |
| A2 | **Both available every day from 22 to 31 December, and on 1 January until the deadline at the end of that day** (team, 2026-12-21): about 10.5 to 11 person-days each | If someone is away, the cut list (§5) applies earlier | Answered |
| A3 | No phase 2 code exists today (verified from git, 2026-12-21) | — | — |
| A4 | The ADRs are accepted as proposed | — | **Done 2026-12-21**: all twelve accepted, and the contract amended |
| Q1 | Team size and availability | — | **Answered**: two people, every day |
| Q2 | The methodology's five report section headings | — | **Answered**: [`methodology-phase-2-report-template.md`](methodology-phase-2-report-template.md); the report is drafted as [Report 4](../reports/Report4-Phase-2-Architecture-Report.md) |
| Q3 | The deadlines, and the submission mechanism | Whether the submission is a GitHub issue again | **Answered:** the report by the end of 1 January; the first oral defence on 1 February 2027. The report may be in English. The mechanism for part 2 is still to be confirmed (part 1's was a GitHub issue) |
| Q14 | Who is available, and how much, between 2 and 31 January (other exams?) | The January half of §4 | **Open**, team |
| Q7 | Whether a client keeps its published port after a network move | S6's partition demo | S6: yes on Linux. Not tried on Docker Desktop |
| Q9 | Memory per relay without Ray | Relay count | S4: 28 MiB with a few messages, and 42 MiB per client |
| Q10 | Which commit is the phase 1 submission | — | **Decided: `3887ae9`**, the last commit on `main` on 1 December (10:46 −04:00). Everything after it is from 21 December and changes only docs; today's merge re-applies the 30 November UI work, so its code is identical to `3887ae9`'s |

## 2. Rules that hold for every step

**Invariants, checked at the end of every step:**

1. `scripts/check.sh` is green (ruff, ruff format, `mypy --strict`, pytest).
2. Nothing under `linkchat.core` imports Ray or opens a socket.
   `tests/test_core_is_ray_free.py` is extended to `socket` and `asyncio.open_connection`.
3. Nothing under `linkchat.native` imports Ray. Only `linkchat/native/transport.py` opens connections.
4. The client API tests (`tests/test_client_api.py`) pass. They are the
   behavioural contract in executable form. **The only change allowed in them
   is replacing `RELAY_COUNT` / `RELAY_NAMES` with the default roster**, in
   S1.

**Branches and pull requests.** One branch per step, named
`feat/p2-<step>-<slug>` (for example `feat/p2-s1-roster-placement`).
Conventional commits. The team opens pull requests by hand. The developer who
did *not* write a step reviews it, which is also how each author learns the
other's mechanisms for the individual phase 3 defence.

**Graded mechanisms are written by their owner.** Phase 1's rule
([work plan](phase-1-work-plan.md) §7) still applies. The bodies of
`target_set`, the anti-entropy plan and the read path are
written by the developer who will defend them. Agents may write tests,
plumbing and scripts.

*One exception, decided by Dev A on 2026-12-26:* an agent wrote the anti-entropy plan
(`core/repair_plan.py`, about 60 lines) and `Repair`, which uses it. Dev A defends them, so read both
before the review. The tests of the plan, one decision each, are the shortest way in
(`tests/test_repair_plan.py`).

**Model tier for agent help.** *Strongest* for S1 and S5, where the subtle
correctness lives, and for S7's analysis; *default* elsewhere.

## 3. The split, and the dependency graph

| | Dev A (Jocdan), relay track | Dev B (Lianet), client and infrastructure track |
|---|---|---|
| Owns | Core placement and repair, the relay node, reachability, anti-entropy | The transport, the client directory, image and scripts, the fake transport's partitions, fault injection, the workload and measurements, TLS if there is time |
| Steps | S1, S3, S5 | S2a, S4, S2b, S5f, S6, S9 |
| Defends at phase 3 | Why two failures plus a partition lose nothing (C1, C2, C4, C6; Report 4 §5.3) | What is on the wire, who may call what, how faults were injected and measured |
| Shared | S0, S7, S8, and reviewing each other's steps |

```mermaid
flowchart TB
    S0["<b>S0</b> decide, freeze, tag 3887ae9<br/>both · 22 Dec"]
    S1["<b>S1</b> roster, read-all, Ray removed<br/>Dev A · 22–23 Dec"]
    S2a["<b>S2a</b> wire, transport, server, fault table<br/>Dev B · 22–23 Dec"]
    S3["<b>S3</b> relay node: probes, epochs, startup pull<br/>Dev A · 24–26 Dec"]
    S4["<b>S4</b> client directory, image, scripts<br/>Dev B · 24–25 Dec"]
    S4e["<b>S4</b> end to end with S3<br/>Dev B · 27 Dec, afternoon"]
    S2b["<b>S2b</b> TLS<br/>Dev B · 26 Dec"]
    S5f["<b>S5f</b> fake link matrix<br/>Dev B · 27 Dec, morning"]
    S5["<b>S5</b> anti-entropy and partition fuzz<br/>Dev A · 27–29 Dec"]
    S6["<b>S6</b> partitions, scripts, scenarios, workload<br/>Dev B · 28–29 Dec"]
    S7["<b>S7</b> integrate, tune, measure<br/>both · 30–31 Dec"]
    S9["<b>S9</b> Ray baseline from the tag<br/>Dev B · 31 Dec, morning"]
    S8["<b>S8</b> contract, docs, report, submit<br/>both · 31 Dec – 1 Jan, the deadline"]

    S0 ==> S1 & S2a
    S1 ==> S3
    S2a ==> S3
    S2a --> S4
    S1 --> S5f
    S4 --> S2b
    S4 --> S4e
    S3 --> S4e
    S3 ==> S5
    S5f -->|for the fuzz| S5
    S4e --> S6
    S5 -.->|for the partition<br/>scenarios to pass| S6
    S5 ==> S7
    S6 --> S7
    S6 --> S9
    S7 ==> S8
    S9 --> S8

    classDef devA fill:#dbeafe,stroke:#1d4ed8,color:#111
    classDef devB fill:#dcfce7,stroke:#15803d,color:#111
    classDef both fill:#f3f4f6,stroke:#4b5563,color:#111
    class S1,S3,S5 devA
    class S2a,S4,S4e,S2b,S5f,S6,S9 devB
    class S0,S7,S8 both
```

Blue is Dev A, green is Dev B, grey is both. An arrow means "depends on what comes
before it". Thick arrows are the critical path.

**Critical path:** S0 → S2a and S1 → S3 → S5 → S7 → S8. S2a is on it,
because the relay node is built on the transport. **Parallel pairs:** S1 ‖ S2a,
S3 ‖ S4 (S4's end-to-end part waits for S3), S5 ‖ S5f and S6.

## 4. Budget

### Two deadlines, not one (revised 2026-12-21)

The first oral defence is on **1 February 2027**. The methodology asks for the
*report* on 1 January and for the running system at the defence, so the build
has six weeks and not eleven days.

| By | What must be true |
|---|---|
| **1 January** | Report 4 is submitted. It marks which times are measured |
| **17 January** | Feature freeze: S1 to S7 merged, TLS (S2b), and X3 if chosen |
| **25 January** | The phase 3 campaign is run and recorded: every scenario, the measurements, and the comparison with Ray (S9) |
| **31 January** | At least three full rehearsals. Each of you defends the whole system alone, including the other's part |
| **1 February** | First oral defence |

What this changes:
- **Keep the December order and dates below as targets.** Starting early is
  what leaves January for the campaign and the defence, which are 35% of the
  mark. A step that slips past 1 January continues. It is not cut.
- **The cut list (§5) is now judged at the feature freeze**, not in December.
- **X3 fits** in January (§5a). X1 is not built, and X2 is withdrawn.
- **S8 splits.** Only its report and submission tasks belong to 1 January. The
  rest (documents as built, the audit, the cross-explanation) moves to
  January.
- **The January dates are a proposal.** Your availability in January is not
  known (Q14).

### The December steps

| Step | Owner | Person-days | Calendar | State |
|---|---|---|---|---|
| S0 | Both | 0.25 each | 22 Dec morning | Done, except the joint reading and X3 |
| S1 | A | 1.75 | 22–23 Dec | **Merged** (pull request 24) |
| S2a | B | 1.75 | 22–23 Dec | **Merged** (pull request 22) |
| S3 | A | 3.0 | 24–26 Dec | **Merged** (pull request 25), except `inspect`, which came with S4 |
| S4 | B | 2.5 | 24–25 Dec, and the end-to-end on 27 Dec afternoon | **Merged** (pull request 26, and its corrections in 30) |
| S2b (TLS) | B | 1.0 | 26 Dec | **Merged** (pull request 32) |
| S5f | B | 0.5 | 27 Dec morning | **Merged** (pull request 28, with the refactor) |
| Refactor ([ADR-0034](../decisions/0034-one-home-for-each-rule.md)) | A | Not planned | 26 Dec | **Merged** (pull request 28) |
| S5 | A | 3.0 | 27–29 Dec | **Merged** (pull request 29, which reached `main` with 31) |
| S6 | B | 2.0 | 28–29 Dec | **Merged** (pull request 31). `unauthorized` came with S2b |
| S7 | A 1.5, B 1.0 | — | 30 Dec, and 31 Dec morning for Dev A | — |
| S9 (Ray baseline) | B | 0.5 | 31 Dec morning | — |
| S8 | Both | 1.0 each | 31 Dec afternoon, 1 Jan morning | — |
| **Total** | | **A ≈ 10.5, B ≈ 10.5** | against about 11 available each (A2) | |

**Checked arithmetic** (the second review found B's total stated wrongly):
- A = 0.25 + 1.75 + 3.0 + 3.0 + 1.5 + 1.0 = **10.5**.
- B = 0.25 + 1.75 + 2.5 + 1.0 + 0.5 + 2.0 + 1.0 + 0.5 + 1.0 = **10.5**.

**The required fixes** of SDD §7.14 fit inside steps already budgeted:
- the content-hash checks in S4, whose 2.5 days hold an estimate of about 2.

**Equal in days, not in kind.** Dev A carries the critical path and the
subtlest correctness (S3, S5), with about half a day to a day of real slack
inside them. Dev B has more, broader steps with no slack inside them.

**The buffer is the rest of 1 January**, before the deadline at the end of
that day. The slack is placed inside the two critical steps: S3 and S5 have
3 days each against estimates of 2 to 2.5. The relay node and anti-entropy
are where a surprise is most likely and costs most. The Ray baseline is back
inside phase 2 (S9), measured from the tag
([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)). Report 4 is
already drafted, so S8 updates it rather than writing it.

**Decision points:**
- **End of 23 December:** are S1 and S2a merged? If not, drop S2b (cut 1)
  and give its day to the critical path.
- **End of 27 December:** do S3 and S4 run end to end? If not, take cuts 2
  to 5, and S6 builds only the graded partition scenarios.
- **End of 29 December:** is S5's fuzz green, with the planted bug caught?
  If not, both developers work on it (§7).

## 5. The cut list, in order

**Since 2026-12-21 nothing is cut in December.** With the defence on
1 February, use this list only if a step is still not merged at the feature
freeze on 17 January (§4).

Cut from the top as soon as a decision point shows the schedule slipping.
Each cut keeps a correctness argument intact, and each is written up as a
stated limit, not hidden.

1. **TLS (S2b, scheduled 26 December) → plain TCP** on the isolated network, phase 1's threat model stated, F20 tested at the fake-transport level ([ADR-0027](../decisions/0027-mutual-tls-between-relays.md)).
2. **Bundles in anti-entropy → publish to every relay only** (phase 1's mechanism, with seven relays).
3. *(Withdrawn 2026-12-22: there is no parked call left to simplify.)*
4. **`slow-and-lossy` at container level → fake-transport level only** (as in phase 1).
5. **`linkchat inspect` → `status.sh` only.**
6. **The restart-policy demonstration** (a process killed and restarted quickly). Correctness never depended on it.
7. **Latency percentiles (native in S7, Ray in S9) → phase 3**, measured side by side from the tag.

**Never cut:** anti-entropy, read-every-relay, boot epochs,
the partition scenarios (F5, F6, F7), the churn scenario under the same names
(F18), the two-failure scenarios, the partition fuzz with its planted-bug
check, and the contract amendment.

## 5a. Candidate additions, and the spare-time rule

An honest audit on 2026-12-21 found three things the design left out under
time pressure, or did not analyse at all (SDD §7.2, §7.12, P23, P25). Each is
a **candidate**: built only if the team decides so at S0 and there is time.
Each one not built stays a stated limit.

| # | Addition | What it closes | Owner | Effort | Depends on |
|---|---|---|---|---|---|
| **X1** | **Two-roster transition** (redesigned after the second review), and the `churn-new-relay` scenario:<ul><li>certificates for the union of both rosters;</li><li>pass 1 restarts every relay with `NEXT_RELAYS`, so it accepts every peer operation from either fingerprint;</li><li>pass 2 switches each relay to the new roster;</li><li>confirmations count across fingerprints (sound in the union order);</li><li>the fingerprint hashes the sorted names;</li><li>`roster-change.sh` waits for convergence between restarts, and aborts after 120 s (SDD §7.2)</li></ul> | F18 churn with *new* relay identities, which the phase 3 campaign likely includes | Dev A | 1.5–2 d | **S5 merged** |
| ~~X2~~ | **Withdrawn 2026-12-22** (ADR-0033): there are no tombstones to sign. *It was:* **Signed tombstones.** Keep each ack's credential with its tombstones; anti-entropy carries it; the receiver runs `check_ack` before applying (SDD §7.12) | A malicious member relay deleting mail early (P19); makes ADR-0018 hold between relays | Dev A or B | 0.5–1 d | S5 |
| **X3** | **The recipient deletes junk** (corrected after the second review). Acknowledge envelopes with a forged X3DH header, or that have failed **AEAD authentication only** against every session with the sender for at least 10 minutes over at least three rounds. Other errors never count. Log `junk_deleted` (SDD §7.12) | An outsider filling a mailbox to block delivery (P25), partly: the attacker can refill | Dev A | 0.5 d | S1 (the receiver's skip list) and S4's required fixes |

**Priorities, if there is room** (the capacity paragraph below says there is
room for about one):
1. **X3. Still to be decided by the team.** Small, and the `mailbox-spam` scenario needs
   it to show recovery.
2. **X1: designed, not built** (revised 2026-12-21 after reading the
   methodology). The campaign uses only scenarios we disclose, and projects
   must "not invent architectural elements merely to satisfy a predefined
   scenario". Our roster is static by design, so F18 is covered by
   `churn-same-names`, and X1 is the prepared answer to a "compare an
   alternative architecture" question in the defence (SDD §7.2).

The required fixes of SDD §7.14 are **not** candidates: they are built in S3
and S4 regardless.

**The spare-time rule.** Dev A's estimates sit below the days given to S3
and S5 (§4). Dev B's do not.
- Time Dev A saves in **S3** goes to **X3**, if the team chooses it.
- Dev B has no slack, so no candidate is assigned to Dev B. If Dev B finishes
  early anyway, that time goes to reviewing S5.
- Spare time is never spent in advance: a candidate starts only once the step
  it depends on is merged.

**Capacity, revised 2026-12-21.** The defence on 1 February removes the limit
of one candidate. **Recommendation:** build X3 after S5 is merged and before the
feature freeze on 17 January. If it is not built, it stays a stated limit.

---

## 6. The steps

### S0 — Decide, freeze, tag

**Owner:** both · **When:** 22 Dec, morning · **Depends on:** nothing · **Model:** —

**Done on 2026-12-21:** tasks 3 (the tag), 5 and 7, and the decisions in
task 1 (all twelve ADRs accepted). **Done on 2026-12-22:** task 4, the freeze.
**Still to do:** the joint reading, and candidate X3.

**Context.** Twelve ADRs (0020 to 0031) were *proposed*. Nothing should be
built on an ADR the team has not accepted. Phase 1 froze `core/ports.py` at a
shared gate (G0) so that two tracks could work in parallel without talking;
phase 2 needs the same for the port changes, the wire protocol and the
in-process test addressing. The Ray system must be tagged before S1 deletes it
([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)).

**Tasks.**
1. Read SDD §5.1, §6, §7.8 and §10.1 together (about 40 minutes). Accept,
   amend or reject each of ADR-0020 to ADR-0031; set each status line.
2. Write the two names next to Dev A and Dev B in §3. Confirm the submission
   mechanism (Q3).
3. Tag the phase 1 submission at the commit decided in §1 (Q10):
   `git tag -a phase-1-submission 3887ae9 -m "Phase 1 as submitted, 2026-12-01"`,
   then push the tag.
4. **Done 2026-12-22**
   ([ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md)).
   Freeze, as written or amended in the SDD first:
   - the port changes (SDD §8.1);
   - the wire protocol (SDD §8.2);
   - the roster entry format `name` or `name=host:port`, with the transport
     taking an injected resolver (SDD §7.2), so that the in-process tests
     run seven relays on localhost.
5. **Done 2026-12-21.** ADR-0030's six changes are in
   [`../design/behavioral-contract.md`](../design/behavioral-contract.md), with a
   dated §7 entry.
6. Decide the candidate additions X1, X2 and X3 (§5a). For each one chosen,
   write a short ADR (0032 onwards) recording the decision. For each one not
   chosen, confirm that the SDD states it as a limit.
7. **Done 2026-12-21.** ADR-0005, ADR-0013 and ADR-0014 point to their
   accepted successors.

**Exit criteria.**
- Every ADR from 0020 to 0031 is accepted or rejected, and owners are named.
- X1, X2 and X3 are each decided (§5a).
- The tag exists.
- The port, wire and addressing decisions are frozen.
- The contract is amended, or explicitly not.

**Rollback.** Not applicable (decisions only).

---

### S1 — Core: placement over a roster, read every relay, Ray removed

**Owner:** Dev A · **When:** 22–23 Dec · **Depends on:** S0 (tag, frozen ports) · **Model:** strongest
**Parallel with:** S2a
**Merged, 2026-12-25** ([guide](../guides/2026-12-25-relay-without-ray-guide.md)). What differs from the tasks below:
- `mailboxes_not_ours` is deleted and `placement_fingerprint` moved into `tests/test_ring.py`: only tests used them;
- `LINKCHAT_POLL_INTERVAL_S` is not read yet, because the client's entry point is a stub until S4.

**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):**
- tasks 1 and 8 are mostly done;
- `ring.py` and `MailboxStore` take the relay **names**, not a `Roster`;
- `MailboxStore` gains `ids`, `mailboxes` and an `absorb` that returns outcomes (from S5);
- **already fixed on 2026-12-22, with tests:** task 6 (the TTL constants), and the limit on
  `expires_at` and the `tombstoned` outcome of task 3. `send_to_three` counts only
  `accepted` outcomes. The receiver drops invalid copies before merging (from S4).
  `handoff` raises `MailboxFull` when a record is refused, through `MailboxStore.refused`,
  which goes once `absorb` returns outcomes.
  Read these changes before you defend them: they are in the send and read paths.

**Changed by [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md) (2026-12-22):** the
receiver gets a new loop (task 5), tombstones go (task 13), and the sender's limit stops
applying to repair (task 3).

**Context.** The core assumes five fixed relay names
(`constants.RELAY_NAMES`), and so do several modules:
- `ring.py`;
- `mailbox.py`, which rejects any other name (line 150);
- `receiver.py`, whose assertion at line 30 is false at seven relays;
- `overlay.py`;
- six test files and `scripts/dev_ui.py`.

Phase 2 places over a configured roster of seven
([ADR-0021](../decisions/0021-static-relay-roster.md), [ADR-0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md)). The **target set**, the first three *reachable* relays of the preference list, is the central concept (SDD §7.4). The reader asks every relay (SDD §7.6). S1 also changes the APIs `ray_runtime` uses, so Ray is deleted here, after S0's tag. The client's entry point imports Ray, so it is stubbed until S4.

**Tasks.**
1. `core/roster.py`: `Roster` (names, optional `name=host:port` entries,
   `fingerprint()` over the **sorted** names, `from_env("LINKCHAT_RELAYS")`),
   and a default roster of seven names.
2. `core/ring.py`: `preference_list`, `primaries`, `stand_ins`, `is_primary`
   and `placement_fingerprint` take a roster. Add
   `target_set(mailbox, roster, reachable) -> tuple[RelayName, ...]`. Keep
   rendezvous hashing exactly as it is.
3. `core/mailbox.py`: `MailboxStore(relay, roster, clock)`; remove the
   `RELAY_NAMES` check; `share_for` and `mailboxes_not_ours` use the roster;
   refuse `store` when `expires_at` is beyond now + TTL + grace (done);
   `store` refuses at 1 000 records per mailbox and `absorb` does not, up to
   `MAX_LISTED_IDS`; `fetch(mailbox_id, skip)` as in the freeze §7.
4. `core/replication.py`: take the roster from the directory; stop setting `hint`.
5. `core/client/receiver.py`, the new loop (freeze §4, rules 4, 5, 7 and 8):
   - delete the assertion; read every roster relay at once; acknowledge to
     every relay that answered;
   - one round a second (`LINKCHAT_POLL_INTERVAL_S`), and at once after a full
     answer if the round read something new or added to the skip list;
   - an envelope that fails to open goes on the skip list. Empty the whole list
     when no relay sent a full answer, at most every 20 s;
   - delete `_park`, the splitting in `_ack`, and their tests: a round has at
     most 896 ids.
6. `core/client/client.py`: give `DEFAULT_TTL_S` its own constant (7 days)
   instead of `DEFAULT_TOMBSTONE_TTL_S` (done).
7. `core/client/overlay.py`; `core/crypto/bundle.py` (`publish_bundle` takes
   one snapshot of the names).
8. `core/ports.py`: the changes frozen at S0 (SDD §8.1).
9. `core/constants.py`: `MAX_FAILURES = 2`; the default roster replaces
   `RELAY_COUNT` and `RELAY_NAMES`.
10. Move the relay-count constants to the default roster in
    `tests/test_client_api.py`, `test_client.py`, `test_bundle.py`,
    `test_overlay.py`, `test_ring.py`, `test_fuzz_two_failures.py`,
    `tests/fakes/transport.py` and `scripts/dev_ui.py`.
11. **Remove Ray** (its own commit):
    - delete `src/linkchat/ray_runtime/`, `tests/test_ray_runtime.py` and the
      Ray scripts;
    - remove `ray`, and the unused PyNaCl and aiosqlite, from
      `pyproject.toml`; update `uv.lock`;
    - drop the `ray.*` and `linkchat.ray_runtime.*` mypy overrides and the
      `test_ray_runtime.py` ruff exception;
    - update the Ray comments in `.github/workflows/ci.yml`;
    - replace `client_app/__main__.py`'s Ray wiring with a stub that exits
      with "no runtime wired yet (blueprint S4)".
12. Move the loop-supervision wrapper from `ray_runtime/relay_actor.py` into a
    new Ray-free `core/loops.py` **before** deleting the file, with its tests.
13. **Remove tombstones and `wait_for_mail`** (its own commit, after Ray is gone,
    because Ray's code calls them). The list is in the freeze §3, "Phase 1
    leftovers". Phase 1's fuzz must still pass: a message that comes back after
    its `ack` is now recognised by the client and acknowledged again.
    The count also leaves `GET /api/relays`, the browser panel (rebuild the UI)
    and the behavioural contract, with a dated entry in its §7. Delete
    `History.trim_seen` too.

**Tests to add (first, and failing before the change).**
- `target_set` with 0 to 4 relays unreachable: always the first three
  reachable relays in preference order.
- Rendezvous balance at seven relays: each relay's first-primary share within
  **1.5 percentage points** of 14.3% over 20 000 mailboxes.
- Read-all: with two relays killed and the record on one survivor, the
  receiver delivers it; with a record only on a stand-in, it delivers it.
- The acknowledgement reaches every answering relay. One that missed it offers
  the message again, and the user sees it once.
- 50 good envelopes behind 2 600 unreadable ones all arrive, also when every
  round takes 2 s. One that cannot be opened at first, and can be later, arrives.
- A full mailbox refuses a `store` and still takes copies through `absorb`.
- `store` with an over-long `expires_at` is refused (done).

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_ring.py tests/test_receiver.py tests/test_mailbox.py tests/test_fuzz_two_failures.py tests/test_client_api.py
```

**Exit criteria.**
- Every invariant in §2 holds.
- The phase 1 fuzz still passes with seven relays.
- Nothing imports Ray.

**Rollback.** Revert the pull request. The Ray removal is its own commit, and
the tag keeps the Ray system.

---

### S2a — Wire protocol, transport, server, fault table

**Owner:** Dev B · **When:** 22–23 Dec · **Depends on:** S0 · **Model:** default
**On the critical path:** S3 builds on it. **Parallel with:** S1
**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):** gains
`native/peers.py` from S3.

**Context.** Ray carried every call. Phase 2 uses asyncio TCP, a 4-byte
length prefix, msgpack bodies, one request per connection
([ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md)). The transport is
the single chokepoint for sockets and fault injection
([ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md)).
It takes an `ssl` parameter from the start so that TLS (S2b) can be added
without touching callers. The protocol is in
[section 5 of the freeze document](../design/phase-2-interface-freeze.md).

**Tasks.**
1. `linkchat/native/wire.py`: encode and decode frames (≤ 1 MiB,
   `readexactly`); request and response schemas; validation into the core's
   frozen dataclasses; the error-code table to and from the core's
   exceptions.
2. `linkchat/native/transport.py`:
   `async def call(name, op, body, *, timeout, resolver, ssl=None) -> Any`.
   - It gets the relay's fixed address from its roster entry
     (`name=host:port`) through the injected resolver, connects, sends one
     frame, reads one frame and closes. Docker's DNS is not used unless the
     examiners approve it (ADR-0021).
   - A timeout or a refused connection becomes `RelayUnreachable`.
   - It consults the fault table before connecting.
3. `linkchat/native/faults.py`: per (caller, callee): drop, delay, lose some,
   duplicate. `LINKCHAT_FAULTS` is the path of a file, read again when it
   changes; off when unset. No administrative operation. A file with a mistake
   keeps the last good rules and logs an error.
4. `linkchat/native/server.py`:
   - `start_server`, and dispatch by `op` to handlers;
   - at most 256 calls at once, and `busy` for the next; `probe` is exempt;
   - at most 512 connections; one that has not sent its request, or not taken
     its answer, in 5 s is closed;
   - the responder's epoch added to every response;
   - a hook for the peer-certificate check, active once S2b lands.
5. `fetch`, `fetch_ids`, `pull` and `push` carry at most 128 records. Only `pull` has a
   cursor. **Test:** while 256 calls are held open, the next gets `busy` at once
   and a `probe` still gets its answer.
6. A roster entry may list two addresses (ADR-0021): connect to both at once
   and keep the first that succeeds.

**Tests to add.**
- Codec:
  - round trips;
  - a truncated frame → error;
  - an oversize frame → error;
  - wrong field types → `bad_request`;
  - an unknown `v` or `op` → `bad_request`.
- Localhost: a client calls every operation's frame against a stub handler,
  through the resolver, with roster entries `name=127.0.0.1:port`.
- Faults:
  - a drop → `RelayUnreachable` within the timeout;
  - a delay longer than the timeout → `RelayUnreachable`;
  - a duplicate reaches the handler twice.
- Guards: only `transport.py` opens connections; `linkchat.native` never
  imports Ray.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_native_wire.py tests/test_native_transport.py
```

**Exit criteria.** A test client and server on localhost exchange every
operation's frame; fault injection works.

**Rollback.** The package is new and nothing depends on it until S3 and S4;
revert freely.

---

### S3 — The relay node: lifecycle, probing, epochs, startup pull

**Owner:** Dev A · **When:** 24–26 Dec · **Depends on:** S1, S2a · **Model:** default (strongest for the hysteresis and epoch tests)

**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):** `native/peers.py` moves to S2a, and this step deletes the old `RelayPeers.pull`.

**Merged, 2026-12-25** ([guide](../guides/2026-12-25-relay-without-ray-guide.md)), except
`inspect` (task 6), which needs S4's `directory.py`.

**Context.** A relay is now a plain process: one event loop, a `MailboxStore`,
background loops under supervision, `SYNCING` then `READY` (SDD §7.1). While
`SYNCING` it accepts `store` and refuses `fetch`. It probes every
other relay every second, with hysteresis
([ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)). It carries a
random boot epoch in every reply ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)).
At start it pulls its share from **every roster peer**, bounded to 5 s and
never fatal (SDD §7.8.1). An unreachable peer is never a loop failure.

**Tasks.**
1. **Start with the pure parts** (24 Dec): the reachability state machine
   (3 misses, 2 hits, last epoch per peer, `on_change` callback) as a pure
   class tested with the fake clock.
2. `linkchat/native/reachability.py`: the probe loop around it (1 s, 0.5 s
   timeout), with roster fingerprint checking.
3. `linkchat/native/peers.py`: `RelayPeers` over the transport: `pull` is
   paged; `push`, `digest` and `fetch_ids` are wired, and their logic arrives
   in S5.
4. `linkchat/native/relay.py`: `RelayNode` with:
   - the client operations over `MailboxStore`, and `status` with the new
     fields;
   - the lifecycle;
   - the startup pull (`core.repair.resync` over every roster peer, bounded
     by `SYNC_DEADLINE_S`, never exiting);
   - the TTL sweep loop under `core/loops.py`.
5. A JSON-lines log formatter ([ADR-0028](../decisions/0028-structured-logs-and-inspection.md)) and the event names.
6. `python -m linkchat.native relay` and `python -m linkchat.native inspect`.

**Tests to add.**
- In process: seven `RelayNode`s on localhost ports (`name=host:port`
  roster), with short test parameters.
  - Stop one; the other six mark it unreachable within 3 s.
  - Restart it with a new epoch; the others report `epoch_changed`.
- The startup pull:
  - a restarted relay receives every record of mailboxes it is a primary of,
    from any one surviving holder, and becomes `READY`;
  - a relay started alone becomes `READY` after the deadline and does not
    exit.
- An unreachable peer does not count towards `MAX_LOOP_FAILURES`.
- A relay with a different roster is refused (`roster_mismatch`) for every
  peer operation.
- Logs never contain a 64-hex mailbox id.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_native_relay.py tests/test_native_reachability.py
```

**Exit criteria.** Seven in-process relays probe each other, detect a stop
and a restart, and refill a restarted relay.

**Rollback.** Revert; S4's end-to-end waits.

---

### S4 — Client directory, image, scripts, first end-to-end

**Owner:** Dev B · **When:** 24–25 Dec; the end-to-end on 27 Dec afternoon, once S3 is merged · **Depends on:** S2a (directory); S3 (end to end) · **Model:** default

**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):** also warns when a
relay's roster fingerprint differs. Already done on 2026-12-22: the limit on a bundle's
size, and the receiver's part of task 6.

**Context.** The client reaches relays through `RelayDirectory`. Phase 2
implements it over the transport with the static roster (SDD §5.4). S1 left
the client's entry point stubbed; this step wires it. The image must carry no
Ray. Containers start one by one, in any order, without Compose, under
`--init` (SDD §5.3).

**Tasks.**
1. `linkchat/native/directory.py`: `RelayDirectory` and `RelayGateway` over
   the transport, with a 3 s quarantine of failing relays.
2. `client_app/__main__.py`: build the `ChatClient` with the native directory
   and the roster from `LINKCHAT_RELAYS`, replacing S1's stub.
3. `Dockerfile` and `docker/entrypoint.sh`: no Ray; roles `relay` and
   `client`.
4. `scripts/native/`:
   - `env.sh`, `net-up.sh`;
   - `up-relay.sh <i>`, with `--init` and a fixed `--ip` (ADR-0021), and
     without `--restart` unless the examiners approve it (ADR-0026);
   - `up-client.sh <i>`, `up.sh`, `down.sh`, `status.sh`;
   - `kill-nodes.sh`, `kill-process.sh`.
5. Measure memory per relay (`docker stats`) and record it in the SDD (Q9).
6. **Required hardening (SDD §7.14, items 1 and 2; latent in phase 1).** In
   `core`, so that both runtimes' code paths get it:
   - `MailboxStore.store` and `absorb` refuse a record that is not exactly
     4 090 bytes or whose id is not `BLAKE2b(envelope)`, so every relay write path (`store`, `push`, `pull`
     results, `fetch_ids` results) is verified;
   - the receiver drops invalid copies before merging;
   - `decode_bundle` verifies the prekey signature, on relays and clients, and
     `fetch_bundle` skips a bundle that fails; at most 10 000 bundles per
     relay (SDD §7.14, items 7 and 8);

   Tests:
   - junk stored under a real id is refused, and the real copy is then
     accepted;
   - a reader given one junk and one real copy delivers the real one;
   - 10 000 self-signed acks for made-up ids leave nothing behind;
   - a bundle with the right identity key and a forged prekey is refused.

**Verification.**
```bash
scripts/native/up.sh            # 7 relays + 2 clients, in a shuffled order
scripts/native/status.sh        # every relay READY, every peer reachable
scripts/native/kill-nodes.sh 1 3  # two relays; sending continues; nothing lost
```

**Exit criteria.** Two users exchange messages through the browser over seven
native relays. `baseline`, `send-while-down`, `recipient-offline`,
`two-nodes` and `two-processes` pass by hand. Redundancy is restored only
after S5, but nothing confirmed is lost: read-all finds the surviving copy.

**Result.** All met, on Linux with Docker. Two users exchanged messages through the
browser. The five scenarios pass with `scripts/native/scenario.sh` of S6, which
replaces the runs by hand and checks each message: none lost, none twice, all in order.

**Rollback.** Revert; the client falls back to S1's stub.

---

### S5f — The fake transport's link matrix

**Owner:** Dev B · **When:** 27 Dec, morning · **Depends on:** S1 · **Model:** default · **Feeds:** S5's fuzz

**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):** the exact calls are in
the [freeze](../design/phase-2-interface-freeze.md) §8. `probe`, `pull_page` and epochs are done.

**Context.** `tests/fakes/transport.py` injects faults per relay. A
partition is a property of *links*, so the fake cannot express one yet.
Building it is test infrastructure, split from S5 so that Dev A can write the
pure repair functions at the same time.

**Tasks.**
1. A per-link reachability matrix, with:
   - `partition(groups)`;
   - `isolate(name)`;
   - `bridge(name, a, b)`;
   - `ring_of_majorities()` (Jepsen's four shapes);
   - `asymmetric(a, b)`;
   - `heal()`.
2. Caller-aware directories and peers, so that a client or relay sees only
   what it can reach.
3. Epochs: `restart(name)` gives a new epoch and an empty store.
4. The new peer operations (`digest`, `push`, `fetch_ids`) on the fake.

**Verification.** `pytest -q tests/test_fake_transport.py`, with new tests
for each shape.

**Exit criteria.** Every shape is tested; S5 can write its fuzz against it.

**Rollback.** Revert; S5's fuzz waits.

---

### S5 — Anti-entropy and the partition fuzz

**Owner:** Dev A · **When:** 27–29 Dec · **Depends on:** S3; S5f for the fuzz · **Model:** strongest · **Reviewer:** Dev B, line by line

**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):** `ids` and `mailboxes`
arrive earlier (S1), and this step ports `test_fuzz_two_failures.py`, which calls the
retired `handoff_round`.
**Changed by [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md) (2026-12-22):** repair only
copies. There is no drop rule, no proof about it and no tombstone.
**Written, 2026-12-26.** What differs from the tasks below:
- the pure functions are in `core/repair_plan.py`. `core/repair.py` makes the calls and hides rules
  9 to 13 of the freeze ([ADR-0034](../decisions/0034-one-home-for-each-rule.md));
- whom to visit next is a module of its own, `native/visits.py`;
- `test_fuzz_two_failures.py` had to change, because it called `handoff_round`;
- the fuzz strikes twice as soon as repair reports that it has finished, at two holders of the
  scarcest message. With random victims, repair that stopped at two copies lost nothing in 48 seeds;
- a seed now repeats its run. Until then the keys were random, so the relays that held a message
  changed every time, in the phase 1 fuzz too;
- **planted bugs:** with repair that stops at two copies, 37 of 48 seeds fail (first: 0, 2, 3).
  If the test may not count copies, 9 fail by a message that is gone (first: 2, 6, 17). With
  the sender's limit applied to repair, 47 of 48 fail (first: 0, 1, 2).

**Context.** This step is the durability guarantee
([ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md), Report 4
§3.14 and §5.3).
- Every holder copies a record to its target set, using per-mailbox digests.
- Nobody ever deletes a copy because another relay has one.
- Any change in reachability triggers an immediate sweep.
- Prekey bundles travel the same way.

**Tasks.**
1. *27 Dec, while S5f is built:*
   - `core/repair.py`, as pure functions written by Dev A: the sweep plan,
     the diff, and the confirmation book keyed by (peer, epoch), which only
     feeds `under_replicated`. Retire `handoff_round`.
2. `linkchat/native/relay.py`:
   - the anti-entropy loop (2 s per peer, round robin, and an immediate
     sweep on any reachability change);
   - the `digest`, `push` and `fetch_ids` handlers;
   - bundles exchanged with every peer;
   - the `under_replicated` count.
3. A new `tests/test_fuzz_partitions.py` (the phase 1 fuzz stays as it is).
   Seeded rounds of random sends interleaved with random pairs of failures,
   random partitions in the four shapes, and heals. **Invariants checked
   after the final heal:**
   - every `sent` message is shown exactly once to its recipient;
   - after enough rounds, every unexpired, unacknowledged record has at least
     three holders;
   - once every recipient has been online for one full sweep, no relay holds
     an acknowledged record.

   One of the shapes fills a mailbox to the sender's limit with different mail
   on each side.

**The planted-bug check (mandatory).** Temporarily make repair stop at two
copies instead of three. The fuzz must fail, because it kills two more relays
after each repair. Do the same with the sender's limit applied to repair.
Record the failing seeds in the PR description, then remove the plants. Phase 1's fuzz caught a planted bug
the same way, at seed 21.

**Verification.**
```bash
scripts/check.sh
pytest -q tests/test_repair.py tests/test_fuzz_partitions.py
```

**Exit criteria.**
- The fuzz passes over at least 40 seeds, and the planted bug is caught.
- The in-process seven-relay test shows a killed relay's share re-created on
  the next relays: `under_replicated` back to 0.

**Rollback.** Revert. The system keeps S4's guarantees (no loss under two
failures), but without restored redundancy or partition merging, so S6's
partition scenarios would fail. Do not ship without this step.

---

### S6 — Partitions, fault scripts, scenarios and the workload

**Owner:** Dev B · **When:** 28–29 Dec · **Depends on:** S4 (S5 for the partition scenarios to pass) · **Model:** default

**Changed by [ADR-0032](../decisions/0032-freeze-the-phase-2-interfaces-as-code.md) (2026-12-22):** wait for
"converged" ([freeze](../design/phase-2-interface-freeze.md) §6.3), because `under_replicated` is still 0 just after a kill.

**Context.** One partition, `symmetric-partition` (3–4), is a real Docker network move.
Every other partition, and all delay, loss and duplication, come from one fault file
that every process reads again when it changes
([ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md),
[ADR-0033](../decisions/0033-simplify-the-phase-2-design.md)).
The scenario list, with the methodology's F-ids, is SDD §12.2.

**Tasks.**
1. **First hour: does a running container see a changed fault file?** Mount its
   folder, read-only, and change the file from Windows. If not, find out before
   writing any scenario.
   **Then answer Q7.** Start a client with `-p 8100:8000` on
   `linkchat-net`, connect it to a second network, disconnect it from the
   first, and check whether the browser still reaches it. Record the answer in
   the SDD. If the port is lost, partition clients through the transport
   table instead, and say so in the report.
2. `scripts/native/partition.sh <group…>` writes the fault file for a split, and
   `heal.sh` writes `[]` in it. With `--network` it moves the containers instead:
   - create `linkchat-side-b` if needed;
   - connect each named container to it and disconnect it from
     `linkchat-net`;
   - refuse to finish if any container is attached to both.
3. Fault rules for `slow-and-lossy` and `duplicate-and-replay` in the same file.
   Every scenario records **which pairs could talk**, from `reachable` in each
   relay's status, and whether the split was real or came from the file.
4. `scripts/native/scenario.sh <name|all>`: every scenario in SDD §12.2.
   - It starts a system of its own (`LINKCHAT_PREFIX`), so that it never touches
     anyone's conversations. The scenarios are in `scenarios.py`; the system they
     use and the checks are in `testbed.py`.
   - The relays it kills are the ones that keep the messages under test.
   - Include `restart-fast`, `two-down-then-split`, and `unauthorized` (once
     S2b exists; otherwise it moves to the fake transport).
   - Include **`churn-same-names` (F18)**: while one client sends
     continuously, kill and replace a relay with a fresh container under the
     same name. **Before each kill, wait for `under_replicated` to reach 0 on
     every relay**, since repair can take up to 30 s. Run for several minutes,
     never with more than two down at once.
   - Include `relay-and-client`, `task-failure` and `long-backlog` (1 000
     messages to an offline user), which Report 4 §5.6 lists.
   - Include **`mailbox-spam`**: an unauthenticated container fills one
     mailbox to its quota on every relay. Without X3 it checks only that
     nothing is lost; with X3, that delivery resumes.
   - Include `churn-new-relay` only if X1 is built.
   - Include **`two-and-then-two`**, the promise of S5: two relays die, the others
     repair, two more die, and nothing is lost.
   - Each scenario compares both clients' histories message by message (no
     duplicates, same order) and checks the relay counters.
5. `scripts/workload.py`: drives N clients' HTTP APIs concurrently.
   - It records, per message, the time from the request to `state == "sent"`.
   - It prints p50, p95, p99 and the error counts.
   - It takes the client URLs as arguments, so that it is reused for the Ray
     system in phase 3.
6. Every run writes its log to `docs/experiments/runs/`.

**Verification.**
```bash
scripts/native/scenario.sh baseline
scripts/native/scenario.sh minority-partition
scripts/native/scenario.sh all
```

**Exit criteria.** Every scenario exists and runs; the non-partition ones pass
(the partition ones pass once S5 is merged).

**Rollback.** Scripts only; revert freely.

---

### S7 — Integrate, tune, measure

**Owner:** both · **When:** 30 Dec, and 31 Dec morning for Dev A · **Depends on:** S5, S6 · **Model:** strongest for analysis

**Context.** The first time the whole system runs under every fault.

**Tasks.**
- **Dev A:**
  - Run `scenario.sh all` until green; fix relay-side defects.
  - Tune the probe and anti-entropy parameters if false suspicion appears.
  - Measure detection time, repair time (`under_replicated` back to 0) and
    convergence after a heal.
  - Measure how many extra copies remain after a heal, and the processor time
    that asking once a second takes with TLS and without.
  - Rehearse `two-down-then-split` three times.
- **Dev B:**
  - Run the workload for p50, p95 and p99, unless cut 7 was taken.
  - Measure startup to all `READY`, memory per relay and lines per
    mechanism.
  - Write `docs/experiments/2026-12-30-native-initial-experiments.md` in
    the methodology's format.
- **If S2b was cut** and everything is green before the end of 30 Dec, Dev B builds it now.

**Verification.**
```bash
scripts/check.sh
scripts/native/scenario.sh all   # twice, on a fresh build
```

**Exit criteria.** `scenario.sh all` passes twice in a row on a fresh build;
the experiment record is written.

**Rollback.** Not applicable; defects found here are fixed in follow-up commits.

---

### S8 — Contract, documents, report, submission

**Owner:** both · **When:** 31 Dec afternoon, 1 Jan morning; the rest of 1 Jan is buffer before the deadline at the end of the day · **Depends on:** S7, S9 · **Model:** default

**Tasks, in priority order** (the first three are the submission itself; do
them first):
1. The root README: one command to run the native system, the configuration
   table, and the scenarios.
2. Update `docs/README.md`, and `ai_use.yml` (commit counts).
3. Tag `phase-2-submission`; submit as Q3 says.
4. *(Withdrawn 2026-12-22: the SDD is history. Report 4 is the only report.)*
5. Bring [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), the
   phase 2 submission already drafted in the methodology's five sections, to
   *as built*:
   - no paragraph on the status of the implementation: the report describes the
     system, and the state of each step is in section 4 of this plan;
   - replace design values with S7's measurements, next to S9's Ray baseline
     (detection, repair, convergence, sending times), and link the run logs;
   - §3.8 and §5.7: whether TLS was built, and whether X3 was;
   - §2.2 and §3.6: Docker DNS, if the examiners approved it;
   - remove any scenario from §5.6 that was cut.
6. Add a native column to `docs/design/middleware-dependency-map.md`, mapping
   each of the 13 Ray rows to the code that now does it.
7. Re-run the audit in `docs/planning/methodology-compliance.md` for phase 2.
8. **Cross-explanation rehearsal**, where phase 3's individual defence
   starts:
   - Dev B explains why a `sent` message survives (Report 4 §5.3), the read path
     with its skip list, and epochs.
   - Dev A explains the wire protocol, fault injection and the partition
     scripts.
   - Anything that cannot be explained is explained or removed.

**Exit criteria.**
- `scripts/check.sh` is green.
- `scenario.sh all` is green on a fresh build from the tag.
- The documents agree with the code, and the submission is made.

---

### S9 — The Ray baseline, from the tag

**Owner:** Dev B · **When:** 31 Dec, morning · **Depends on:** S0 (tag), S6 (workload script) · **Model:** default

**Context.** Phase 3's Ray/native comparison needs the Ray system's latency
percentiles and mechanism counts, which were never measured
([ADR-0031](../decisions/0031-retire-the-ray-runtime.md)). `main` no longer
has Ray after S1, so the measurement runs from the `phase-1-submission` tag.

**Tasks.**
1. `git worktree add ../linkchat-phase1 phase-1-submission`, then build and
   start the Ray cluster there with its own `scripts/up.sh`.
2. From `main`, run `scripts/workload.py` against the Ray clients' URLs, with
   the same parameters S7 used for the native system.
3. Record startup time, p50, p95 and p99, and lines per mechanism, side by
   side with S7's native numbers, in the experiment record.

**Exit criteria.** The comparison table exists. If the tagged system no longer
builds, record why, and keep November's numbers. Phase 3 retries.

**Rollback.** Nothing to roll back: the worktree is separate.

---

### S2b — TLS

**Owner:** Dev B · **When:** 26 Dec · **Depends on:** S2a, S4 · **Model:** default · **First item on the cut list** (§5)

**Context.** [ADR-0027](../decisions/0027-mutual-tls-between-relays.md):
- mutual TLS between relays, server-auth TLS from clients;
- certificates from a cluster CA, CN = relay name;
- the CA key never enters a container.

The transport already takes an `ssl` parameter (S2a).

**Tasks.**
1. `scripts/native/certs.py`, wrapped by `certs.sh`: a CA, plus one key and
   certificate per roster name, in `certs/<name>/`. Add `certs/` to
   `.gitignore`.
2. `linkchat/native/tls.py`: a server context, a peer client context and a
   client context.
3. Activate the server's peer-certificate check; mount the certificates in
   `up-relay.sh` and `up-client.sh`.
4. A pytest fixture that generates certificates for the seven test names.
5. The `unauthorized` container scenario.

**Exit criteria.**
- Peer operations without a roster certificate get `unauthenticated`.
- A client rejects a relay whose certificate name does not match.
- `scenario.sh all` is still green.

**Rollback.** Revert; plain TCP with the stated threat model.

---

## 7. Risks to the plan

| Risk | Early signal | Response |
|---|---|---|
| The critical path slips (S2a → S3 → S5) | S2a not merged by the end of 23 Dec; S3 not merged by the end of 27 Dec | Cuts 2 to 7 in order. Dev B takes S5f earlier, or the scenario fixes |
| The partition fuzz finds a real durability bug late | S5's fuzz red on 29 Dec | Stop feature work; both developers on it. A guarantee that fails is worse than a missing scenario |
| Q7 is "no" (the port is lost on a network move) | S6, first hour | Partition clients through the transport table; partition relays with Docker networks |
| S8 overruns | 31 Dec evening | Tasks 1 to 3 first; 1 January is the buffer, and the deadline is the end of that day |
| A holiday absence | S0 | Re-split at S0; every step is written to be picked up cold |

## 8. Adversarial review of this plan (2026-12-21)

The blueprint skill requires an adversarial review before a plan is final. A
strongest-model agent reviewed this plan, the SDD and the ADRs. It found the
following, and this revision fixes each one:

| Finding | Fix |
|---|---|
| S1 deleted Ray while `client_app/__main__.py` still imported it, so `check.sh` would be red from 23 to 27 Dec | S1 stubs the entry point (task 11), S4 wires it, and the tag moved into S0 |
| The calendar did not fit: S2 was on the critical path but not shown, and S2 and S3 did not fit their days | S2 split into S2a (critical) and S2b (TLS, only with slack); S3 starts with pure parts; the budget recomputed to about 8.0 each, with no buffer stated; the Ray measurements moved to phase 3 |
| S5 was far over two days | S5 split: the fake link matrix (S5f) goes to Dev B; Dev A writes the pure functions at the same time |
| Invariant 4 was impossible: the client API tests use the relay-count constants | Invariant 4 now allows exactly that change; S1 lists every file |
| The fault table's "admin operation" existed nowhere, and would itself be an attack surface | Environment only, at container start |
| In-process tests had no addressing plan | `name=host:port` roster entries and an injected resolver, frozen at S0 |
| Smaller: a fuzz file named two ways; the workload "on the tagged commit"; "±1.5%" ambiguous | A new `test_fuzz_partitions.py`; the workload lives on `main` and runs against any client URL; "percentage points" |

Design findings from the same review are fixed in the SDD and the ADRs, and
listed in SDD §4.

**A second adversarial review** (the same day, after Report 4 and the
candidate additions) found and fixed:
- Three latent phase 1 bugs, now required fixes inside S3 and S4 (SDD §7.14):
  - relays never verify content ids;
  - tombstones are uncapped;
  - `wait` spins on an unreadable envelope.
- X1's acceptance pointed the wrong way, and its "same fingerprint only" rule
  could deadlock it. It is redesigned as two passes, with confirmations
  counting across fingerprints.
- X3 would have deleted genuine messages within milliseconds. It now counts
  AEAD failures only, over at least 10 minutes, and needs the tombstone caps
  first.
- Dev B's total was stated as 10.5 but summed to 11.0, because S7 was booked
  at 1.5 days. It is corrected to 1.0, with the arithmetic shown in §4.
- Only about one candidate fits, not three (§5a).

**Later the same day, the team's answers relaxed the calendar**: two people,
available every day, with the deadline at the end of 1 January. TLS (S2b)
went back into the schedule as the first item on the cut list, the Ray
baseline came back into phase 2 as S9, and the budget became about 10.5
person-days each against about 11 (§4). The table above records the
revision it describes.
