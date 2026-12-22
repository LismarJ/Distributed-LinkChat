# Review of Report 4 against the examiners' methodology

**Date:** 2026-12-21 · **Reviewed:** [Report 4](Report4-Phase-2-Architecture-Report.md) at commit `af336d0`, with the SDD, the blueprint and ADR-0020 to ADR-0031
**Source:** *Final Project Methodology · Distributed Systems 2026*, read in full from `docs/Methodolgy.rar`. The archive is git-ignored (`*.rar`), so the methodology's text is not in the repository. Quotations below are verbatim.

> **Applied 2026-12-21.** Report 4 was rewritten in depth after this review.
> Finding 2: every component now has a prose explanation. Finding 3: the
> language is justified in its §2.1. Finding 4: the report uses neither Docker
> DNS nor the restart policy, and ADR-0021 and ADR-0026 are amended to match;
> asking the examiners is still worthwhile. Section and component numbers
> below refer to the earlier version, `af336d0`.

**Verdict.** Report 4 follows the template's five sections, answers all
seventeen required decisions, and has the decision table, so the *shape* is
compliant. Six findings are not. Two of them change the plan, not just the
report:
- **what is actually due on 1 January** (§1, finding 1);
- **the methodology's rule on infrastructure features**, which affects Docker
  DNS and Docker's restart policy (§1, finding 4).

One earlier recommendation of mine is withdrawn: building the two-roster
transition for F18 (§1, finding 5).

---

## 1. Findings

### Finding 1: the 1 January deliverable is the report; the implementation is defended at the oral exam (changes the plan)

The schedule says:

> **2. Architecture report** · January 1, 2027, 11:59:59 pm UTC−04:00 ·
> "Submit a report explaining the architecture without Ray and each of its
> components in depth."
>
> **3. Final examination** · "First week (first attempt): oral defense of the
> project implemented without Ray."

What 1 January requires is **a report**. The native system is examined at
the oral defence, in the first week of the official exam timetable, a date
not yet known.

Our documents assumed otherwise:
- `phase-plan.md` §1 says phase 2 "delivers the native system and a
  five-section architecture report".
- The blueprint schedules the whole build, and the "as built" report, before
  1 January.

**What remains true.** Phase 2's 50% includes "Functional correctness 15%",
"Distributed correctness 10%", "Failure/recovery behavior 10%" and "Testing
and observability 5%". That cannot be graded without the system, so the
implementation is still graded, most plausibly at the defence.

**Consequences:**
- Report 4 *as designed*, with honest implementation status, is what
  1 January asks for. "As built" on 1 January is better, but not required by
  the text.
- The build does not have to end on 1 January. It has to be finished,
  measured and rehearsed by the first oral defence.
- **Recommendation:** keep the blueprint's order. Submit Report 4 on
  1 January in whatever state the build has reached, stated plainly. If S5,
  S6 or S7 slip past 1 January, they continue until the defence; they are not
  cut. Ask the examiners for the defence date now.

### Finding 2: "each of its components in depth". The component profiles are compact

The schedule asks for a report "explaining the architecture without Ray and
each of its components **in depth**". Report 4 §3 profiles 18 components as
nine-row tables. The core components have one or two sentences per field, and
the depth lives in the SDD, which a grader reading only Report 4 will not
see. Those are the relay server, the mailbox store, the prober and the repair
logic.

**Recommendation:**
- Add a short paragraph of explanation under the table of each core
  component (3.7 to 3.11, 3.15, 3.16): why it works, with the invariant it
  keeps.
- Name the SDD in the submission as the report's technical companion.

### Finding 3: the report never justifies Python instead of Go

> "The core implementation should normally use Go for native services.
> Another language may be justified when the project domain has a strong
> reason, but changing language cannot be used to hide the required
> distributed mechanisms behind another framework."

Report 4 never mentions the language. The permission and its reasons are in
[ADR-0019](../decisions/0019-python-for-every-phase.md):
- the examiners' consent, given 2026-11-28;
- the adopted X3DH and Double Ratchet libraries, which are Python;
- a Ray-free core that carries over;
- no framework hiding any mechanism.

A grader reading the report alone sees an unexplained deviation from
"normally Go".

**Recommendation:** two sentences at the start of §2, citing ADR-0019.

**Resolved 2026-12-21.** The team confirmed that the permission is granted
and needs no further evidence. Report 4 §2 now opens with the justification.

### Finding 4: Docker DNS and Docker's restart policy fall under the "ask first, silence means no" rule (changes the plan)

> "Any library, framework, service, or infrastructure feature that simplifies
> or hides a distributed operation your code does not manage is forbidden. …
> If you are unsure about a dependency or feature, ask the instructors before
> using it. … **If you receive no reply, the answer is no.**"

Report 4 relies on two Docker features, each on a distributed operation:

| Feature | Operation it touches | Report 4's position | Problem |
|---|---|---|---|
| Embedded DNS resolving container names (§2.2, §3.6, §3.12, §6 Discovery) | **Discovery**: how a process finds the relays | "It makes no distributed decision" (§3.12). It maps names to addresses, while the roster and the choice of relay are ours | We believe that, but we are unsure, and the rule says unsure means ask, and no answer means no. The SDD lists it as A6 and Q4, to settle "before the defence". It must be settled **before relying on it** |
| `--restart=on-failure` (§3.12, §5.3) | **Recovery**: restarting a failed relay | Optional, and correctness never depends on it | It is still an infrastructure feature performing recovery. Ray's `max_restarts` was exactly the row of the middleware map it replaces |

**Recommendation:**
1. **Ask the instructors this week, in writing**, describing both features and
   which decisions our code makes, as the rule prescribes. Archive the reply.
2. **Until a yes arrives, design as if the answer is no.**
   - **Restarts:** none. Relays are restarted only by our own scripts, as an
     operator action, and recovery is our anti-entropy. Remove the restart
     policy from §5.3's trace, or make it explicitly conditional.
   - **Addresses:** the roster already accepts `name=host:port`, so relays
     can get static addresses (`docker run --ip` on a `--subnet` network)
     with no DNS involved.
   - **The cost:** partitions by moving containers between Docker networks
     change their addresses. Without DNS, the graded partition scenarios
     would need either static addresses on *both* networks, or partitions
     inside our own transport.

     Our own transport is the honest fallback, labelled as application-level,
     but it weakens the "real partition" evidence. This is the strongest
     reason to get an answer quickly.

### Finding 5: F18 churn does not justify the two-roster transition (withdraws a recommendation)

> "F18 Churn for decentralized membership/placement systems"
>
> "A project should **not invent architectural elements merely to satisfy a
> predefined scenario**. Failure tests must follow from the design you
> actually chose and from the guarantees you claim."

Our membership is a static roster by design ([ADR-0021](../decisions/0021-static-relay-roster.md)).
The churn our design actually has is relays failing and returning under the
same names, which `churn-same-names` tests. On 2026-12-21 I recommended
building candidate X1, the two-roster transition, "because F18 is a
methodology scenario". Under the rule above, that is building an element to
satisfy a scenario.

**Recommendation:**
- X1 drops to the lowest priority of the candidates.
- F18 is covered by `churn-same-names`, with the static roster stated as a
  deliberate limit: membership changes are an operator action, as in Dynamo.
- Build X1 only if the examiners say they will add or remove relays during
  the defence (SDD Q12).

**Resolved 2026-12-21, from the methodology itself:**
- The *Public testing contract* says evaluation "may choose a disclosed
  scenario with different safe parameter values or workload data, but should
  not depend on a secret category of failure you had no opportunity to
  investigate".
- The *Individual technical defense* lists kinds of questions, among them
  "compare an alternative architecture" and "modify a small part of the
  implementation", not undisclosed scenarios.

So the relay set will not be changed in ways our design does not claim to
support. X1 stays designed, not built, as the prepared answer to an
alternative-architecture question. SDD Q12 is closed, and the blueprint is
updated.

### Finding 6: the submission mechanism is defined, and phase 1's issue is still unverified

> "Your project counts as submitted once your team opens a GitHub issue
> containing … Project topic · Full name and class group of each student,
> listed together · Link to the project solution."

The text defines one issue for the project, not one per part.
`methodology-compliance.md` §0.4 has recorded since 2026-11-28 that the
phase 1 issue was **never verified to exist**.

**Recommendation:**
- Check it today. If it is missing, the project may not count as submitted
  at all.
- For 1 January, add a comment to that issue linking the report and the
  `phase-2-submission` tag, unless the examiners ask for something else
  (SDD Q3).

---

## 2. What is compliant

| Requirement | Where it is met |
|---|---|
| The five template sections, in order | Report 4 §1 to §5 |
| "For each responsibility Ray handled, explain which component takes it over and how" | §2.2, thirteen rows |
| "Diagram the nodes, the processes on each node, and their communication paths" | §2.1 |
| "Trace one request … messages, decisions, and state changes at each step" | §4, 12 steps |
| "Why your design covers every pair of components … group pairs … justify the grouping" | §5.1: failure units mapped to components, five groups |
| "For one representative pair, trace the same request through failure and recovery … what the client observes … how you would verify" | §5.3, §5.4 |
| All seventeen required decisions; "explain why an omitted mechanism is unnecessary" | §6; scheduling omitted, with the reason |
| The decision table, "evidence that you removed abstractions intentionally" | §7, 18 rows with alternatives |
| "A partition does not imply that both sides must remain writable. You must state the consistency/availability trade-off" | §6 Partition policy: AP, with the minority side stated |
| "Silent state corruption … or … claims success without satisfying its declared durability semantics is not acceptable" | `sent` defined precisely (§1.4); the content-hash check (§6 Identity) closes the one path to it the second review found |
| Level two: "two logical processes, two entire nodes, or a process and a separate node. Losing a node takes down every process it hosts" | §5.1 groups G1 and G5 |
| The common baseline (structured logs, explicit trust model, configurable parameters, local reproducible execution, public deterministic tests) | §6 Observability and Security; SDD §7.15, §12 |
| Independent naming; third-party names used descriptively | Throughout |
| AI disclosure in the repository, in the methodology's format | `ai_use.yml` (used, tools, activities, verification). Commit counts to refresh at S8 |

---

## 3. Actions, in order of urgency

| # | Action | Who | By |
|---|---|---|---|
| 1 | ~~Verify the phase 1 GitHub issue exists (finding 6)~~ **Confirmed by the team, 2026-12-21** | Team | Done |
| 2 | Ask the instructors in writing: (a) Docker DNS and the restart policy (finding 4); (b) the date of the first oral defence, and whether the native code must be in the repository by 1 January (finding 1); (c) whether the report must be in Spanish (SDD Q5). Archive the replies | Team | 22 Dec |
| 3 | Until (2a) is answered: plan for static addresses and no restart policy (finding 4) | Dev A, Dev B | S0 |
| 4 | Report 4: ~~justify Python (finding 3)~~ done; add depth paragraphs to the core component profiles (finding 2); make the restart policy and Docker DNS explicitly conditional on the answer to (2a) | Either | Before S8 |
| 5 | Blueprint: ~~X1 to the lowest priority, F18 covered by `churn-same-names` (finding 5)~~ done: X1 designed, not built; relabel S8's "as built" as the goal for 1 January, with the build allowed to continue to the defence (finding 1) | Either | S0 |
| 6 | Optionally: commit the methodology's text as Markdown under `docs/planning/`, since the archive is git-ignored and our documents cite it constantly | Either | Any time |
