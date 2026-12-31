# ADR-0004: Discovery and liveness come from Ray; clients keep no membership view

**Applies to:** phase 1 only · **Follows from:** [ADR-0010](0010-build-phase-1-on-ray.md)

## Context

Relays and clients have to find each other, and know which relays are alive.

Ray provides node discovery and liveness (the GCS), and a directory of actors by name. The examiners' rule for phase 1 is not to reimplement what Ray offers.

With [ADR-0011](0011-relays-as-ray-supervised-actors.md) the relays are a fixed set of named actors that Ray keeps alive, so clients and relays need no list of live nodes of their own.

## Decision

- **Joining.** Every container runs `ray start --address=linkchat-head:6379`. The head's container name, resolved by Docker's DNS on our network, is the only address configured anywhere.
- **Finding relays.** By name: `ray.get_actor("relay-<i>", namespace="linkchat")` for `i` in `0 .. R-1`. `R` is a configuration constant shared by clients and relays.
- **Liveness.** Ray is the authority and Ray acts on it (it restarts relays). The application does not track which nodes are alive.
- **Reacting to failure.** A caller learns that a relay is unusable from the call itself: a timeout, `ActorUnavailableError`, `ActorDiedError`, or the relay's own "still syncing" answer. It skips that relay for a short time and tries it again later, as Ray's documentation advises.

We do not call `ray.nodes()` or the `ray.util.state` Python SDK from application code. The overlay view in the UI and the demonstration use the state CLI and the dashboard.

## Consequences

- No discovery or failure-detection code in phase 1, and no membership view that could disagree between processes.
- Failure handling in the client is driven by call outcomes and timeouts. The timeout value trades failover speed against false suspicion ([`../design/fault-tolerance.md`](../design/fault-tolerance.md), cases 6 and 7).
- Phase 2 has no Ray. There, the relays are a fixed list ([ADR-0021](0021-static-relay-roster.md)) and probe each other ([ADR-0022](0022-all-to-all-reachability-probing.md)).

## What we measured

- **Handles across a restart.** The gateway caches one handle per relay and
  drops it on any failure, so the next call looks the name up again
  (`ray_runtime/gateway.py`). Between a kill and the restart
  being registered, `ray.get_actor` raises a plain `ValueError`, not a Ray
  exception. The lookup is inside the error mapping, so it surfaces as
  `RelayUnreachable`.
- **How a call to a killed relay fails.** Within the gateway's own per-call
  timeout (5 s), as `RelayUnreachable` or `RelayGone`. The caller never waits
  for Ray's verdict, which takes ~31 s for a dead node and ~1.3 s for a dead
  worker process ([`../experiments/2026-11-26-phase-1-initial-experiments.md`](../experiments/2026-11-26-phase-1-initial-experiments.md), E2).

Verified end to end by `scripts/scenario.sh all`, 7 of 7
([`../experiments/runs/2026-11-28-scenario-all.log`](../experiments/runs/2026-11-28-scenario-all.log)).
