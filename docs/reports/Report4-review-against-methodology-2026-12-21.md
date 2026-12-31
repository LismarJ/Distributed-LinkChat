# Review of Report 4 against the examiners' methodology

**Reviewed:** an early version of [Report 4](Report4-Phase-2-Architecture-Report.md), at commit `af336d0`, with the SDD, the blueprint and ADR-0020 to ADR-0031. Section and component numbers below refer to that version
**Source:** *Final Project Methodology · Distributed Systems 2026*. Its text is not in the repository. Quotations below are verbatim

**Verdict.** Report 4 follows the template's five sections, answers all
seventeen required decisions, and has the decision table. Six points needed a
change, and each one is applied.

---

## 1. Findings, and what was done

| # | What the methodology says | What the first version did | What was done |
|---|---|---|---|
| 1 | "**2. Architecture report** · January 1, 2027, 11:59:59 pm UTC−04:00 · Submit a report explaining the architecture without Ray and each of its components in depth." The system is examined at the oral defence | The plan treated both as due on the same day | The report is delivered on 2027-01-01, and the running system is defended on 2027-02-01 |
| 2 | "each of its components **in depth**" | One or two sentences per field in the core components | Every component has an explanation in prose |
| 3 | "The core implementation should normally use Go for native services. Another language may be justified when the project domain has a strong reason, but changing language cannot be used to hide the required distributed mechanisms behind another framework" | It did not mention the language | Section 2.1 justifies Python: the end-to-end encryption needs X3DH and the Double Ratchet, and no framework hides any mechanism ([ADR-0019](../decisions/0019-python-for-every-phase.md)) |
| 4 | "Any library, framework, service, or infrastructure feature that simplifies or hides a distributed operation your code does not manage is forbidden. … **If you receive no reply, the answer is no.**" | It relied on Docker's DNS (discovery) and on its restart policy (recovery) | The design uses neither. The roster has fixed addresses ([ADR-0021](../decisions/0021-static-relay-roster.md)), and a relay is started again only by our scripts ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)) |
| 5 | "A project should **not invent architectural elements merely to satisfy a predefined scenario**. Failure tests must follow from the design you actually chose and from the guarantees you claim" | It planned the two-roster transition because of F18 (churn) | The transition is designed and not built. `churn-same-names` tests the churn that a static roster has |
| 6 | "Your project counts as submitted once your team opens a GitHub issue containing … Project topic · Full name and class group of each student, listed together · Link to the project solution" | It did not say how the report is submitted | One issue for the whole project, which links the solution |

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
| "Silent state corruption … or … claims success without satisfying its declared durability semantics is not acceptable" | `sent` defined precisely (§1.4); the content-hash check (§6 Identity) closes the one path to it |
| Level two: "two logical processes, two entire nodes, or a process and a separate node. Losing a node takes down every process it hosts" | §5.1 groups G1 and G5 |
| The common baseline (structured logs, explicit trust model, configurable parameters, local reproducible execution, public deterministic tests) | §6 Observability and Security; SDD §7.15, §12 |
| Independent naming; third-party names used descriptively | Throughout |
| AI disclosure in the repository, in the methodology's format | `ai_use.yml` (used, tools, activities, verification) |
