# ADR-0022: Failure detection by all-to-all probing, with local views only

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** council of 2026-12-21 (unanimous); Jocdan Lismar López Mantecón, for the team
**Applies to:** phase 2 · **Replaces, for phase 2:** Ray's GCS health check ([ADR-0004](0004-discovery-through-ray.md)) · **Challenges:** "a SWIM-style failure detector" (ADR-0001, phase plan §2, middleware map)
**Inputs:** SDD [§7.3](../reports/Report3-Native-Software-Design-Document.md) · research [§3](../research/08-native-runtime-options.md) · [council Q2](../design/phase-2-council-2026-12-21.md)

## Context

Phase 1 learnt about dead relays from Ray. It took ~31 s to declare a dead
node, and clients did not wait: per-call timeouts moved them on. Phase 2 needs
its own detector for the relays' repair decisions. Earlier documents assumed
SWIM. With seven relays, SWIM's main benefit, constant load per member at
scale, is not needed. Its gossiped verdicts are harmful under partitions,
because a death rumour can cross the split.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Knowing who is reachable | GCS health check, ~31 s per node | SWIM (+ Lifeguard) · all-to-all probing · gossiped heartbeats · phi accrual | **All-to-all probing, hysteresis, local views** | O(N²) probes, 42/s at N = 7 |

## Decision

- Every relay sends `probe` to every other roster name every 1 s, with a
  0.5 s timeout, concurrently.
- A peer becomes **unreachable** after 3 consecutive misses (~3 s) and
  **reachable** after 2 consecutive successes.
- Each probe reply carries the peer's **boot epoch** and roster fingerprint. A
  changed epoch is a restart, even with no missed probe ([ADR-0026](0026-no-relay-supervisor-boot-epochs.md)).
- The view is **local and never gossiped.** Dead peers keep being probed, so a
  heal is noticed within about 2 s with no extra mechanism.
- Clients run no prober. They learn from their own calls and quarantine a
  failing relay for 3 s (speed only). The next call after that sends one `status`
  to see whether it is back, and goes on without waiting for the answer.
- **No safety decision rests on a verdict.** Writes count confirmations, reads
  ask every reachable relay, and drops need three epoch-tagged confirmations
  ([ADR-0024](0024-repair-converges-to-the-target-set.md)). A wrong verdict
  costs time and extra copies, never data.

Dynamo, §4.8.3: "a purely local notion of failure detection is entirely
sufficient: node A may consider node B failed if node B does not respond to
node A's messages." For the defence: per-call timeouts give completeness, and
reset-on-success gives eventual accuracy. That is Chandra and Toueg's ◇P,
which is all the safety argument needs.

## Alternatives considered

### SWIM, possibly with Lifeguard (the original plan; the independent architect's preference)
- **Pros:** constant load per member; indirect `ping-req` avoids false positives from one bad path; standard material for the defence.
- **Cons:** suspicion and incarnation refutation are where the bugs live. SWIM stops probing members it declared dead, so healing a partition needs extra machinery. Lifeguard documents that "slow message processing can cause SWIM to mark healthy members as failed". About 300 lines.
- **Why not:** at seven relays its benefits are unused and its risks remain. It stays the documented scale-out path. The architect agreed that the detector affects only speed, and named all-to-all as the fallback.

### Gossiped heartbeat counters (van Renesse, Minsky, Hayden 1998)
- **Pros:** simple and robust.
- **Cons:** slower to converge, and liveness verdicts travel across partitions.
- **Why not:** a gossiped verdict is the wrong signal for a sloppy quorum, which asks "can *I* reach it?".

### Phi accrual (Hayashibara et al. 2004)
- **Pros:** a continuous suspicion level, adaptive to the network.
- **Cons:** needs a heartbeat history and a threshold to tune; on one laptop the noise is load, not the network.
- **Why not:** nothing to adapt to, and harder to justify.

## Consequences

### Positive
- Detection in ~3 s instead of ~31 s: a clear line for the phase 3 comparison.
- Partitions heal on their own; under a split, each side sees exactly itself.
- About 60 lines, testable with the fake clock.

### Negative
- O(N²) probes; past a few dozen relays, SWIM.
- An event-loop stall in a relay looks like an outage to its peers, so hysteresis is needed.

### Risks
- False suspicion under laptop load. Mitigated by no blocking work on the event loop, three misses, and tuning in blueprint step S7.

## Assumptions and open questions
- Parameters are starting values, measured and tuned in S7.
- Open: none blocking.
