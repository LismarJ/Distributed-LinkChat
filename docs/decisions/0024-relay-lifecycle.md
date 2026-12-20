# ADR-0024: Relay lifecycle without a supervisor

**Supersedes for phase 2:** [ADR-0011](0011-relays-as-ray-supervised-actors.md), [ADR-0012](0012-head-node-policy.md)
**Index:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md)

## Context

In phase 1 Ray restarted a dead relay actor (`max_restarts=-1`), on a spare
node if its own was gone, and the restarted actor resynced before serving.
The head node was the one component nobody was allowed to kill.

Phase 2 has no head and nothing that restarts processes. The methodology's
two-failure requirement applies to every component.

## Options

1. **An automatic restarter** (Docker's restart policy, a watchdog). It is a
   supervisor that decides for us, and under the external-dependency rule it
   needs the examiners' explicit permission.
2. **A replacement relay with a new name.** Every replacement changes the
   member set and moves data.
3. **The operator restarts the relay under its old name.** Placement does not
   change; the relay comes back empty and refills itself.

## Decision

**Option 3, and the system must not need it.**

- A relay goes `SYNCING → READY`, as in phase 1. While syncing it refuses
  client calls with `RelaySyncing`, which callers already treat as "try the
  next relay".
- On start it joins through the seeds with a new incarnation, runs R6 against
  its peers, and turns `READY` only after a complete sync (at least one peer
  answered and nothing was refused). Stand-ins then hand back its hinted
  records (R7).
- Its background loops (SWIM, gossip, anti-entropy, handoff, expiry) run under
  the existing supervisor, which takes the process down after repeated
  failures instead of serving with a dead loop.
- **If a relay never comes back**, the others keep working: writes reach three
  copies through stand-ins while at least three relays are reachable, and
  hinted copies wait until the TTL. Removing it for good is `decommission`
  ([ADR-0021](0021-membership-and-placement.md)).
- Clients have no supervisor either. A client restarted on its volume resumes
  its outbox and refetches unacknowledged mail, as in phase 1.

## Consequences

- No component is exempt, and none is special: every relay is a peer, and
  any two can fail.
- Recovery time is the operator's delay plus the sync time. The two-failure
  promise does not wait for it: users keep sending and receiving meanwhile.
- The demonstration restarts relays by hand, with a script.
