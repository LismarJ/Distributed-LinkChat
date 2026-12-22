# ADR-0026: No supervisor of ours; a restarted relay is a new, empty incarnation with a boot epoch

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** council of 2026-12-21; Jocdan Lismar López Mantecón, for the team
**Applies to:** phase 2 · **Replaces, for phase 2:** [ADR-0011](0011-relays-as-ray-supervised-actors.md) (Ray-supervised actors) · **Challenges:** the middleware map's "a dead relay is gone; a new container is a new relay"
**Amended 2026-12-21, restart policy:** for the same rule (see [ADR-0021](0021-static-relay-roster.md)), **`--restart` is not used** unless the examiners approve it. A dead relay is started again only by the operator's script. Correctness never depended on the policy, so nothing else changes.
**Inputs:** SDD [§7.1, §7.8.4](../reports/Report3-Native-Software-Design-Document.md) · research [§7.1](../research/08-native-runtime-options.md) · [council Q3](../design/phase-2-council-2026-12-21.md)

## Context

Ray restarted a dead relay actor in ~1.3 s (process) or ~31 s (node), under
the same name, empty, and the relay resynced. Without Ray nobody restarts
anything. The methodology's two-failure shapes include "two logical
processes", so we must say what a process is now. The council found the
sharpest risk here. A relay that restarts *faster than the failure detector
notices* comes back empty while its peers still count it as a holder, which
silently loses a copy.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Process failure and restart | Ray restarts the actor by name | Own supervisor as PID 1 · relay as PID 1, never restarted · Docker restart policy | **Relay as tini's child (`--init`); optional `--restart=on-failure`; correctness assumes no restart; boot epochs** | Fast process restart depends on Docker when enabled |

## Decision

- Each relay container runs one relay process under `tini` (`docker run
  --init`), which forwards signals and reaps zombies. Python as PID 1 would
  otherwise ignore SIGTERM.
- **Correctness assumes no restart ever happens.** A dead relay's data is
  re-created elsewhere ([ADR-0024](0024-repair-converges-to-the-target-set.md)).
- **Optionally** `--restart=on-failure`. Killing the relay process
  (`docker exec … kill -9`) ends the container with an error and Docker
  restarts it: the "process" shape. `docker kill` stops the container, and
  Docker does not restart a manually stopped one: the "node" shape. Docker
  also applies the policy only after a container has run for 10 s.
- **Identity and incarnation are separate.** The name is the identity, kept
  across restarts. The **boot epoch**, a random 64-bit number chosen at
  process start, is the incarnation. It is carried in every reply. A peer that
  sees a new epoch voids every confirmation from the old one and runs
  anti-entropy with it at once. A restarted relay is `SYNCING` until its
  startup pull ends, never exits for lack of peers, and never answers "empty"
  as if it were authoritative.
- Background loops keep phase 1's supervision wrapper (moved to
  `core/loops.py`). After 10 consecutive failures the process exits, which is
  a tolerated process failure. **An unreachable peer is not a loop failure**:
  only an exception in our own code counts, or a long partition would make
  every relay exit. Phase 1's "exit after failed syncs" is removed for the
  same reason.
- The demonstration shows both shapes with the restart policy **off** as well as on.

## Alternatives considered

### Our own small supervisor as PID 1 (the designer's first position, and the independent architect's)
- **Pros:** keeps phase 1's process-versus-node distinction without Docker's help; about 60 lines.
- **Cons:** one more component that can fail, and "no exempt component" means it must be defended too. It offers nothing that `on-failure` does not.
- **Why not:** all three council voices rejected it; the designer changed position. The architect's dissent is recorded.

### Relay as PID 1, never restarted (the Skeptic's position)
- **Pros:** one failure model; nothing depends on Docker.
- **Cons:** no fast-restart shape to demonstrate.
- **Why not:** this *is* the correctness model; the optional policy only adds a demonstration on top, at the cost of one flag.

### supervisord / s6-overlay
- **Pros:** mature.
- **Cons:** a process manager for one process.
- **Why not:** weight with no benefit.

## Consequences

### Positive
- Nothing of ours to supervise the supervisor. Restart is recovery, not tolerance, and the design treats it that way.
- Boot epochs close the "restart faster than detection" hole, which a static roster plus probing would otherwise have.

### Negative
- The fast-restart demonstration depends on Docker's policy and on its 10-second rule (a relay killed in its first 10 s stays down).

### Risks
- An examiner may read Docker's restart policy as delegated supervision (SDD Q4). Answer: it is local, it makes no distributed decision, and correctness is demonstrated with it off.

## Assumptions and open questions
- Assumes Docker's documented restart behaviour (manual stops ignored; 10-second minimum uptime).
- Open (SDD Q4): the examiners' view of the restart policy.
