# Guide: the phase 2 design commit series

**Branch:** `docs/phase-2-native-design` · **Date:** 2026-12-21 · **Commits:** 9 (eight of design, then this guide), plus a second batch of 5 (section 8) and a third of 3 (section 9)
**Open the pull request:** https://github.com/LismarJ/Distributed-LinkChat/pull/new/docs/phase-2-native-design
**For:** anyone on the team, including someone who has not followed the phase 2 discussion. No prior knowledge of the design is assumed; the distributed-systems ideas are explained as they come up.

This series adds **no code**. It is the design for phase 2, the version of
LinkChat that runs without Ray, plus the plan to build it in the eleven days
before the deadline (end of 2027-01-01). Everything in it is *proposed*: the
team accepts, amends or rejects each decision at blueprint step S0, on
22 December.

---

## 1. The problem this series solves, in plain words

In phase 1 we built LinkChat on **Ray**, a framework that ran our relays for
us. Ray did a lot of invisible work:

- it told every process which other processes existed;
- it noticed when one died, and restarted it;
- it carried every call between processes.

Phase 2's rule is: **remove Ray and do all of that ourselves**. It adds two
requirements:

- **Two simultaneous failures, of anything, with nothing exempt.** Phase 1
  had one exempt component, Ray's head node.
- **Network partitions.** The network may split into groups that cannot talk
  to each other, and the system must keep working.

So the question for this series was: *how do relays find each other, notice
failures, keep three copies of every message, and survive a split network,
with no framework doing it for them?*

### Why we still have relays at all

People new to the project often ask this. **Relays are not part of Ray.** We
chose relays on 2026-11-10 (ADR-0001), the day before Ray was required. They
exist because the brief demands delivery to users who are **offline**: if
Bob's device is off, something that stays on must hold Alice's message until
Bob returns. Ray was only the platform the relays ran on. Phase 2 keeps the
relays and replaces the platform.

---

## 2. Ideas you need before reading the documents

| Term | What it means here | An everyday picture |
|---|---|---|
| **Relay** | A process that holds encrypted messages in memory until the recipient collects them, for at most 7 days | A post-office box that empties itself after a week |
| **Roster** | The fixed list of the seven relay names, the same on every machine | The staff list pinned on the wall |
| **Preference list** | For each mailbox, all seven relays in an order computed by hashing. Everyone computes the same order | "For mailbox 42, try boxes in this order: 4, 1, 6, 0, 2, 5, 3" |
| **Target set** | The first three relays on that list *that I can currently reach* | Where copies of that mail should live right now |
| **`sent`** | Three different relays confirmed they hold the message | The tick on the screen |
| **Sloppy quorum** | Write to the first three *reachable* relays, not necessarily the first three on the list | If a post office is closed, use the next one on the list |
| **Anti-entropy** | Relays periodically compare what they hold and copy what is missing | Two librarians comparing catalogues and photocopying gaps |
| **Tombstone** | A note that says "this message was delivered and deleted; do not accept it again" | A "returned to sender" stamp on the record |
| **Boot epoch** | A random number a relay picks every time it starts. If it changes, the relay restarted and lost its memory | A new shift number on the staff badge |
| **Partition** | The network splits into groups that cannot reach each other | A bridge closes and the city is cut in two |
| **AP (availability over consistency)** | During a partition, both sides keep accepting messages, and they are merged later | Both halves of the city keep their post offices open |

**The one sentence to remember:** *a message lives on the first three
reachable relays of its preference list. Everything else in the design is
how it gets there, how it stays there, and how we prove it never drops below
three copies.*

---

## 3. How the design was made, and why that matters

The examiners grade the *reasoning*, not only the result, so the process is
part of the deliverable:

1. **Read everything first:** all 19 earlier ADRs, the design documents, and
   the core code. This found that the code assumes exactly five relays in
   only a few places. It also found an assertion in the client that would
   crash at seven relays.
2. **Search first:** each decision was compared against at least three
   options, with real sources opened and checked. PyPI and GitHub were
   searched for existing libraries (commit 2).
3. **An independent architect** proposed its own design without seeing ours.
4. **A council** of four voices argued the four close decisions. It reversed
   three of the designer's first answers (commit 3).
5. **ADRs** record each decision (commits 4 and 5).
6. **Two adversarial reviews** tried to break the design. They found real
   problems, all fixed before this series was committed. Section 6 lists
   them.

When you read an ADR, notice its "Alternatives considered" section. The
point is not only *what* we chose, but that we can say *why not* the others.

---

## 4. The commits, one by one

Read them in this order. Some documents link to others added in later
commits, so a link may not resolve at an intermediate commit. **At the tip of
the branch, every link resolves** (checked).

### Commit 1 — `docs(planning): record the examiners' phase 2 report template`

**File:** `docs/planning/methodology-phase-2-report-template.md`

**What:** the examiners' instructions for the phase 2 report, copied word
for word: five sections, seventeen required decisions, and a decision-table
format.

**Why:** the phase 2 submission is graded against this template. Keeping
the exact text lets anyone check Report 4 against the requirement rather
than against our memory of it.

**How to review:** nothing to judge here; it is source material.

### Commit 2 — `docs(research): compare native-runtime options with checked sources`

**File:** `docs/research/08-native-runtime-options.md`

**What:** for each big question, a table of options with pros, cons and a
source. The questions are: how to write under partitions, how to know who
exists, how to detect failures, how to talk over the network, how to repair
data, where to place data, how to restart, how to inject faults, and how to
secure traffic.

**Why it matters:**
- It is the evidence behind every ADR.
- It records that we **looked for existing libraries** (a Raft library, a
  SWIM library) and rejected them for a specific reason. The examiners
  forbid libraries that make distributed decisions for us.
- It lists honestly what we **could not verify**. For example, whether the
  network-delay tool `tc netem` works on our Windows WSL2 kernel. The kernel
  config files say it is missing on version 5.15.

**Key idea to take away:** the most-cited source is Amazon's **Dynamo**
paper (2007). Several of our choices are Dynamo's: write to the first healthy
nodes, local failure detection, membership changed by an operator rather
than automatically. Citing it lets us defend each choice with a precedent.

### Commit 3 — `docs(design): record the phase 2 decision council`

**File:** `docs/design/phase-2-council-2026-12-21.md`

**What:** four decisions where the options were close, each argued by four
voices: the designer (who wrote a position first, before hearing the others),
a Skeptic, a Pragmatist and a Critic. The three voices ran independently, so
they could not copy each other.

**Why it matters:** the council **changed the design**.

| Question | Designer's first answer | Council's answer, adopted |
|---|---|---|
| How do relays know who exists? | Learn it by gossip | A fixed list (**roster**) |
| How do relays notice failures? | Every relay checks every other | Same, unanimously |
| Who restarts a crashed relay? | Our own small supervisor | Nobody; Docker's restart policy as an optional convenience |
| How do we fake network faults in tests? | Linux `tc`/`iptables` | Inside our own network code, plus real Docker network splits |

**The council's most important finding:** if a relay crashes and restarts
*faster than the others notice*, it comes back empty while the others still
count it as holding messages. That copy is silently lost. The fix is the
**boot epoch**: a random number per start, sent with every reply, so a
restart is always visible.

### Commit 4 — `docs(decisions): propose ADR-0020 to ADR-0026, the native core`

**Files:** seven ADRs in `docs/decisions/`. Each is short; read them in
order.

| ADR | The decision, in one line | Why, in one line |
|---|---|---|
| 0020 | Under a partition, every side with three relays keeps accepting messages; sides merge later | Messages never change and are named by their content, so merging is just "take the union" |
| 0021 | A fixed roster of relay names | If two relays disagreed about who exists, they would put mail in different places |
| 0022 | Each relay pings every other relay every second; 3 misses means "unreachable" | At seven relays this is cheap, and each relay's own view is exactly what it needs |
| 0023 | Plain TCP, a 4-byte length, then a msgpack message; one request per connection | No framework making decisions for us; no half-dead connections after a partition |
| 0024 | Relays keep pushing each message toward its target set; a relay deletes its own copy only after the three targets confirmed theirs | This one rule replaces three phase 1 mechanisms, and it is provably safe |
| 0025 | Seven relays; a reader asks *every* relay it can reach | Seven is the smallest number where two failures plus a network split still leave a side with three relays |
| 0026 | No supervisor of ours; a restarted relay is a new, empty process with a new boot epoch | Correctness must not depend on anything restarting |

**The proof you should be able to explain (ADR-0024, "the rank argument"):**
- A relay always counts *itself* as reachable. So if a relay is *not* in its
  own target set, its three targets are all **higher** on the preference
  list than it is.
- Every relay ranks the same way, because the roster is fixed.
- Now look at the highest-ranked relay that ever dropped a copy. When it
  dropped, three higher-ranked relays held the message. None of them can
  have dropped it since, or one of *them* would be the highest-ranked
  dropper.
- So at least three copies always remain, minus however many relays failed.

Read it twice; it is the heart of the defence.

### Commit 5 — `docs(decisions): propose ADR-0027 to ADR-0031, trust and housekeeping`

| ADR | The decision | Worth knowing |
|---|---|---|
| 0027 | Relays prove who they are to each other and to clients with TLS certificates | It is the first item on the cut list, and it states three limits honestly |
| 0028 | Logs are JSON lines; relays never log a mailbox id | A mailbox id in a log would be a permanent record of who talks to whom, which the brief forbids |
| 0029 | Network faults are injected in our own code for tests, and real Docker network splits are used for graded runs | We avoided a tool that may not work on our machines |
| 0030 | The frozen behavioural contract gets one amendment, for partitions, and one correction | The correction: the contract claimed relays "cannot tell who" is talking, but every acknowledgement names both users |
| 0031 | Tag commit `3887ae9` as the phase 1 submission, delete Ray from `main`, and measure Ray later from the tag | Phase 3 compares Ray with native, so the Ray version must stay reproducible |

**Why `3887ae9`:** it is the last commit on `main` on 1 December, the phase 1
deadline. Later commits changed only documentation.

### Commit 6 — `docs(reports): add Report 3, the native software design document`

**File:** `docs/reports/Report3-Native-Software-Design-Document.md`, the big
one. It is the full design in one place. Suggested reading path for a
newcomer:

1. **§5.1:** the design in one paragraph, and the invariant.
2. **§5.5:** a table of each job Ray did and what replaces it.
3. **§7.4 to §7.9:** placement, writing, reading, forgetting, repair and
   partitions, in that order.
4. **§10.1:** the claims and the rank argument.
5. **§7.14:** the required hardening (read the box below).
6. **Appendix A:** every assumption and open question, with an owner.

> **Important: three bugs in the phase 1 code we already submitted.**
> The second adversarial review found these. They are recorded in §7.14,
> and fixed in phase 2's plan (steps S3 and S4):
>
> 1. **Relays never check that a message's id matches its content.** Only
>    the receiving client checks. An attacker could store junk under a real
>    message's id and hide the real one.
> 2. **Tombstones have no limit.** A user can create unlimited "deleted"
>    notes by acknowledging made-up ids, and so fill relay memory.
> 3. **A message the client cannot read makes its receive loop spin.** The
>    "wait for mail" call returns instantly whenever anything is in the
>    mailbox, so the client fetches non-stop.
>
> None of these breaks the phase 1 demonstration. All three are real, and
> knowing about them before the examiners do is much better than the
> reverse.

### Commit 7 — `docs(reports): add Report 4, the phase 2 architecture report`

**File:** `docs/reports/Report4-Phase-2-Architecture-Report.md`, **the
document the examiners grade.** It follows the template from commit 1
exactly:

1. **Service and guarantees:** who the clients are, what they can do, and
   what we promise (the four delivery states, eight guarantees, and the
   limits).
2. **Architecture without Ray:** a diagram of every container and process,
   and who took over each job Ray did.
3. **Component profile:** 18 components, each answering the same nine
   questions.
4. **End-to-end operation:** one message from Alice to an offline Bob,
   traced in 12 steps: every network message, every decision, every change
   of stored state.
5. **Two failures and recovery:** why every pair of failures is covered,
   then the same message traced while two relays die at the moment of
   sending.

It then answers the template's 17 required decisions. "Scheduling" is
explicitly unnecessary, with the reason: there are no jobs to place. It
closes with the decision table.

**It is a draft "as designed".** Its §8 lists exactly what to fill in once
the system is built, in blueprint step S8.

### Commit 8 — `docs(planning): add the phase 2 blueprint and point older docs at it`

**File:** `docs/planning/phase-2-blueprint.md`, the work plan. Also small
pointer lines in ADR-0005, 0013 and 0014, `phase-plan.md`, Report 2 and the
docs index.

**What the blueprint gives you:**
- **Twelve steps**, S0 to S9, with S2 and S5 split in two. Each is one pull
  request, with context, tasks, the commands to verify it, when it is done,
  and how to undo it.
- **The split:**
  - Dev A, the relay track, has S1, S3 and S5: placement, the relay node,
    and repair.
  - Dev B, the client and infrastructure track, has S2a, S2b, S4, S5f, S6
    and S9: transport, Docker, TLS, tests and measurements.
  - Both: 10.5 person-days.
- **Equal in days, not in kind.** Dev A carries the hardest and most critical
  work, with a little slack inside it. Dev B has more, broader steps and no
  slack.
- **A cut list:** what to drop first if the schedule slips (TLS first). Each
  cut keeps the guarantees and becomes a stated limit.
- **Candidate additions X1 to X3:**
  - X1, adding or removing relays while messages are in flight;
  - X2, signed tombstones;
  - X3, the recipient deleting junk.

  There is room for about **one**. **X1 will not be built** (revised after
  reading the full methodology). The examiners test only the scenarios we
  disclose, and the methodology warns against inventing parts of the design
  just to satisfy a scenario. Our roster is fixed by design, so "churn" for
  us means relays dying and coming back, which `churn-same-names` tests. X1
  stays on paper, as the answer if the defence asks how you would add a
  relay. X3, then X2, are the candidates.

**Why the pointer lines:** we never silently change an accepted decision.
Each old document gets one line saying "for phase 2, see ADR-00xx",
and its original text stays.

### Commit 9 — this guide

---

## 5. What changed during the work, and why you should care

The design you read is not the first draft. These corrections are worth
knowing, because examiners ask exactly these questions:

| First idea | Problem found | What it became | Found by |
|---|---|---|---|
| Relays learn about each other by gossip | Both sides of a partition could disagree about who exists | A fixed roster | Council |
| Our own process supervisor | One more thing that can fail, for nothing gained | No supervisor; boot epochs | Council |
| Read the first three relays, as in phase 1 | Its justification is false at seven relays, and the code would crash | Read every reachable relay | Design reading, council, architect |
| Drop a copy "after three confirmations in this round" | Rounds talk to one peer at a time, so nothing would ever be dropped | A 15-second confirmation window | First review |
| Change the roster with a rolling restart | Loses messages with no failure at all | Unsupported, unless the two-pass transition (X1) is built | First review |
| Delete "junk" after three failed rounds | Rounds can be milliseconds apart, and real messages would be deleted | Only authentication failures, over at least 10 minutes | Second review |
| "Relays don't know who sent a message" | False: acknowledgements name both users | Stated as a limit; contract corrected | Second review |

**The lesson:** every one of these looked right on paper. That is why the
plan's step S5 includes a **planted-bug check**. We deliberately break the
deletion rule and confirm that our test catches it. A test that cannot fail
proves nothing.

---

## 6. What happens next

**At S0, on 22 December, both developers:**
1. Read SDD §5.1, §6, §7.8 and §10.1 together (about 40 minutes).
2. ~~Accept, amend or reject each of ADR-0020 to ADR-0031.~~ Done on
   2026-12-21: all accepted. Raise any objection now, before code depends on
   them.
3. Write your names next to Dev A and Dev B in the blueprint.
4. ~~Tag the phase 1 commit.~~ Done on 2026-12-21: `phase-1-submission`
   points to `3887ae9`.
5. Decide candidates X1, X2 and X3.
6. ~~Apply ADR-0030's six changes to the behavioural contract.~~ Done on
   2026-12-21.

**Still open** (SDD Appendix A):
- whether the phase 2 submission is again a GitHub issue;
- whether the examiners will add or remove relays during the defence (Q12);
- whether a client keeps its published port when moved between Docker
  networks (Q7, checked on S6's first day);
- the memory each relay needs without Ray (Q9).

---

## 7. Checking your understanding

If you can answer these, you can defend the design:

1. Why does a message need exactly three copies to survive two failures, and
   why not a majority of five?
2. What is the difference between the *preference list* and the *target set*?
   Which one can differ between two relays?
3. A relay restarts in one second. Why could that lose a copy without boot
   epochs?
4. Why does the reader ask every relay instead of three?
5. During a partition, Alice and Bob are on a side with only two relays.
   Alice sends. What does Alice see? Can Bob receive it?
6. State the rank argument in four sentences.
7. Why is "scheduling" not a mechanism in our system?
8. Name the three phase 1 bugs from SDD §7.14, and why each matters.

Answers are in Report 4 §1 and §5, and SDD §7.6, §7.8, §7.9, §7.14 and §10.1.

---

## 8. The second batch: the in-depth report and what it uncovered

These commits came later the same day, after we read the examiners' full
methodology and rewrote the report.

| Commit | What it does | Why |
|---|---|---|
| `docs(reports): review Report 4 against the methodology` | Compares the first report with the methodology, line by line | It showed that 1 January asks for the *report*, and the system is defended later, at the oral exam. It also asked for each component "in depth" |
| `docs(decisions): drop Docker DNS and restarts, correct the contract` | Amends ADR-0021, 0026, 0029 and 0030 | See below |
| `docs(reports): rewrite Report 4 in depth` | The version to submit | Each component is explained in prose, with the reasons and what happens when it fails |
| `docs(design): fix what the third review found` | Updates the SDD and the blueprint | So that the corrections get built, not only described |
| `docs(guides): extend the phase 2 guide to the second batch` | This section, and the index | |

**Why we stopped using two Docker features.** Docker can turn a container's
name into its address, and can restart a container that crashes. Both are
convenient. But finding nodes and recovering from failures are exactly what
we are asked to build, and the methodology says that if the examiners have
not approved such a feature, the answer is no. So each relay now has fixed
addresses, written in our own configuration, and nothing restarts a dead
relay except our script. If they approve, going back is easy.

**What the third review found.** An independent reviewer attacked the new
report. The main argument held: it could not find a way to lose a `sent`
message with two failures. These were the serious problems:

| Problem | In plain words | Fix |
|---|---|---|
| A long backlog could not be fetched | One network answer holds about 250 messages, but a mailbox may hold 1 000. Someone away for a week might never receive any of them | Answers come in pages of 128 |
| Fake keys were accepted | Anyone could publish Bob's public identity key together with a made-up second key, and new contacts could then not write to him. **The phase 1 code does this today** | Check the signature that links the two keys |
| Envelopes of any size were accepted | We tried 900 KB, and **the phase 1 relay stored it** | Accept exactly 4 090 bytes |
| A test would have failed on a correct system | It counted live copies at a moment when a relay may legitimately have just crashed | Check the confirmations instead |
| "Both users always see the same order" | Not after a message is lost for good. Running our own ordering code shows it | The contract gets a correction |

**The lesson of this batch:** the first problem broke the basic promise of
the project, without any failure, and nobody saw it while thinking about
failures. Try the ordinary case with large numbers too.

**More questions to check yourself:**

1. Why must the client read *all* the pages before deleting anything?
2. Why is it not enough to check that a bundle's identity key belongs to Bob?
3. In the proof in Report 4 §5.3, why may a confirmation be old?

---

## 9. The third batch: the decisions become official

| Commit | What it does |
|---|---|
| `docs(decisions): accept ADR-0020 to ADR-0031` | The twelve phase 2 decisions change from "proposed" to "accepted" |
| `docs(design): amend the behavioural contract for phase 2` | The six changes of ADR-0030 are written into the contract |
| `docs(planning): record the accepted decisions and the submission issue` | The index, the plan and the audits say the same |

**Why "accepted" matters.** An ADR is a promise to each other: from now on,
code is written assuming it. Changing one later is still possible, with a new
ADR that replaces it and says why.

**Why we changed a "frozen" contract.** Frozen means it cannot change
*silently*. Its section 7 asks for a dated entry and a reason. Four changes
exist because phase 2 asks for more than phase 1 did, such as surviving
partitions. Two correct sentences that were never true: relays do learn who
talks to whom, and the two users can see a different order after a message is
lost for good. Guarantees that only the native system gives are marked so,
because the same contract also describes the Ray version.

**What the tag is for.** A tag is a permanent name for one commit.
`phase-1-submission` is the project exactly as it was on 1 December. Phase 2
will delete Ray from `main`, and phase 3 compares both versions. To look at
the old one without touching your work:

```bash
git fetch --tags
git worktree add ../linkchat-phase1 phase-1-submission
```
