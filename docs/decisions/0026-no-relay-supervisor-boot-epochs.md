# ADR-0026: No supervisor of ours; a restarted relay is a new, empty incarnation with a boot epoch

**Applies to:** phase 2 · **Replaces, for phase 2:** [ADR-0011](0011-relays-as-ray-supervised-actors.md) (Ray-supervised actors) · **Challenges:** the middleware map's "a dead relay is gone; a new container is a new relay"
**Inputs:** SDD [§7.1, §7.8.4](../reports/Report3-Native-Software-Design-Document.md) · research [§7.1](../research/08-native-runtime-options.md) · [comparison, Q3](../design/phase-2-council-2026-12-21.md)

## Context

Ray restarted a dead relay actor in ~1.3 s (process) or ~31 s (node), under
the same name, empty, and the relay resynced. Without Ray nobody restarts
anything. The methodology's two-failure shapes include "two logical
processes", so we must say what a process is now. The sharpest
risk is here. A relay that restarts *faster than the failure detector
notices* comes back empty while its peers still count it as a holder, which
silently loses a copy.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Process failure and restart | Ray restarts the actor by name | Own supervisor as PID 1 · relay as PID 1, never restarted · Docker restart policy | **Relay as tini's child (`--init`); no restart policy; correctness assumes no restart; boot epochs** | A dead relay stays down until the operator starts it |

## Decision

- Each relay container runs one relay process under `tini` (`docker run
  --init`), which forwards signals and reaps zombies. Python as PID 1 would
  otherwise ignore SIGTERM.
- **Correctness assumes no restart ever happens.** A dead relay's data is
  re-created elsewhere ([ADR-0024](0024-repair-converges-to-the-target-set.md)).
- **No restart policy** (`--restart`). A dead relay is started again only by the
  operator's script, `scripts/native/up-relay.sh`. The two shapes of failure are
  a killed process (`scripts/native/kill-process.sh`), which ends its container,
  and a killed container (`docker kill`): the "process" and the "node".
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

## Alternatives considered

### Our own small supervisor as PID 1
- **Pros:** keeps phase 1's process-versus-node distinction without Docker's help; about 60 lines.
- **Cons:** one more component that can fail, and "no exempt component" means it must be defended too.
- **Why not:** correctness cannot lean on a restart, so it would add risk and no guarantee.

### Docker's restart policy (`--restart=on-failure`)
- **Pros:** one flag gives a fast process restart, as Ray did in phase 1.
- **Cons:** Docker would do part of the recovery, and the methodology does not let an infrastructure feature do that. It also applies only after a container has run for 10 s.
- **Why not:** the design does not need it. Two dead relays may never come back.

### supervisord / s6-overlay
- **Pros:** mature.
- **Cons:** a process manager for one process.
- **Why not:** weight with no benefit.

## Consequences

### Positive
- Nothing of ours to supervise the supervisor. Restart is recovery, not tolerance, and the design treats it that way.
- Boot epochs close the "restart faster than detection" hole, which a static roster plus probing would otherwise have.

### Negative
- After a failure there is one relay less until the operator starts it again. Its records are copied elsewhere meanwhile.
