# The methodology's phase 2 architecture report template

**Status:** source material from the examiners' *Final Project Methodology*, copied verbatim
**Recorded:** 2026-12-21, provided by the team in answer to the SDD's open question Q2
**Used by:** [`../reports/Report4-Phase-2-Architecture-Report.md`](../reports/Report4-Phase-2-Architecture-Report.md), the phase 2 submission

Kept word for word, as [`../Orientacion.pdf`](../Orientacion.pdf) is, so that the report can
be checked against the requirement rather than against our paraphrase of it.

---

## Architecture report template

1. **Service and guarantees.** Identify the clients, the operations they need,
   and the observable results your system promises.
2. **Architecture without Ray.** Diagram the nodes, the processes on each node,
   and their communication paths. For each responsibility Ray handled, explain
   which component takes it over and how.
3. **Component profile.** Repeat for every component: responsibility,
   placement, inputs and outputs, state owned (if any), dependencies, and
   protocol. Explain how it makes decisions, why you chose that design, and
   how it handles its own failure or a dependency's failure.
4. **End-to-end operation.** Trace one request specific to your project from
   the client to the result. Identify the messages, decisions, and state
   changes at each step.
5. **Two failures and recovery.** Explain why your design covers every pair of
   components. You may group pairs that behave alike if you justify the
   grouping. For one representative pair, trace the same request through
   failure and recovery. Describe what the client observes and how you would
   verify that the promised functionality is maintained.

## Required architectural decisions

The design must make the following questions explicit where applicable:

- **Communication:** What protocol/API connects processes?
- **Identity:** How are clients, nodes, objects, jobs, or operations identified?
- **Discovery/bootstrap:** How does a process initially find the system?
- **Membership:** How does the system represent current participants?
- **State ownership:** Which node is authoritative for each piece of state?
- **Durability:** When can an operation truthfully be acknowledged as durable?
- **Replication:** Which state is copied, where, and why?
- **Consistency:** Which histories may clients observe?
- **Retries:** Which operations are safe to repeat, and how are duplicates detected?
- **Failure detection:** How is suspicion produced and how does it affect behavior?
- **Partition policy:** Which side, if any, may continue authoritative work?
- **Recovery:** What happens when a failed/rejoining node returns?
- **Reconciliation:** How are divergent replicas/logs/metadata repaired?
- **Scheduling:** Who decides where work runs when scheduling exists?
- **Backpressure:** What prevents overload from becoming unbounded work?
- **Observability:** Which evidence reveals state transitions and failures?
- **Security:** Who is trusted to do what, and how is that decision enforced?

Not every project needs an elaborate answer to every item. Every project must
explain why an omitted mechanism is unnecessary.

## Architecture decision record

Phase 2 should include a compact decision table such as:

| Requirement | Ray Phase 1 | Native candidates | Selected design | Reason / trade-off |
|---|---|---|---|---|
| discovery | runtime | static / registry / gossip / DHT | … | … |
| state | actor | local disk / primary / replicated log / CRDT | … | … |
| retry | runtime policy | idempotency / dedup / no retry | … | … |
| failover | runtime | restart / election / reroute | … | … |

The table is evidence that you removed abstractions intentionally rather than
replacing Ray by a random collection of technologies.
