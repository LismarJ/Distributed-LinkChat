# ADR-0021: A static relay roster, resolved by name on every connect

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** council of 2026-12-21; Jocdan Lismar López Mantecón, for the team
**Applies to:** phase 2 · **Replaces, for phase 2:** [ADR-0004](0004-discovery-through-ray.md) (discovery through Ray) and [ADR-0012](0012-head-node-policy.md) (the head node) · **Challenges:** ADR-0001's "SWIM-style gossip" membership
**Amended 2026-12-21, addresses:** the methodology forbids an infrastructure feature that performs a distributed operation unless the examiners approve it, and says that no reply means no. Until they approve Docker's DNS, **each roster entry lists the relay's fixed addresses** (`docker run --ip` on a network with a fixed subnet) and names are not resolved. A relay has one address on each of the two networks used in partition tests; the transport connects to both at once and keeps the first that answers. Everything below about names as *identity* and about placement is unchanged. "Resolved through Docker's DNS" applies only if approval arrives.
**Inputs:** SDD [§7.2](../reports/Report3-Native-Software-Design-Document.md) · research [§2](../research/08-native-runtime-options.md) · [council Q1](../design/phase-2-council-2026-12-21.md)

## Context

Without Ray there is no GCS to say which nodes exist, and no head to join
through. Placement (rendezvous hashing) is a pure function of the set of relay
names, so every process must agree on that set. A process that disagrees
places mail where nobody looks for it. Under partitions, anything gossiped can
differ between the two sides.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Membership: who the relays are | GCS node table; five fixed actor names | Static roster · gossiped roster with incarnations and eviction · placement over the alive members | **Static roster** | Adding a relay is a configuration change and a rolling restart |

## Decision

- The roster is an ordered list of relay names, `LINKCHAT_RELAYS`, identical on
  every relay and every client. The default is seven container names,
  `linkchat-relay-0` to `linkchat-relay-6`, all on port 7400.
- **Names, never addresses.** Each name is resolved through Docker's DNS at
  every connection attempt, because a restarted or reconnected container may
  have a new IP.
- **Any start order.** A name that does not resolve yet is an unreachable
  relay; nothing waits.
- **Liveness is separate** ([ADR-0022](0022-all-to-all-reachability-probing.md)): it decides which relays form a mailbox's target set, never which relays exist.
- **Roster fingerprint.** Every probe carries a hash of the roster's
  **sorted** names: placement does not depend on the order, so a reordered
  list must not be refused. A
  peer with a different one is refused for every peer operation
  (`roster_mismatch`) and reported in `status`.
- **Changing the roster is not supported while mail is in flight**
  (corrected after the adversarial review, 2026-12-21). The first draft
  proposed a rolling restart, which loses mail with no failure at all: a relay
  restarted under the new roster is empty, and its pulls from old-roster peers
  are refused as `roster_mismatch`. Restart each of a record's holders in
  turn and the record is gone. A roster change is maintenance: drain the tier
  (TTL or acknowledgement), then restart with the new list.
- **The two-roster transition** (blueprint candidate X1, decided at S0;
  redesigned after the second review).
  - Certificates are issued for the union of both rosters.
  - In pass 1, every relay is restarted knowing the *next* roster, so that it
    accepts every peer operation from either fingerprint.
  - In pass 2, each relay switches to the new roster.
  - One relay is restarted at a time, waiting for convergence in between and
    aborting after a timeout (SDD §7.2).
  - Confirmations count across fingerprints. This is sound because a relay's
    score depends only on the mailbox and its name, so any two rosters rank
    their common names identically, and the rank argument (SDD §10.1) holds
    in the union order. The first version's rule, "same fingerprint only",
    was unnecessary and could deadlock.

  **This matters for the methodology's F18 (churn).** Churn under the same names, relays killed and replaced, is
  always supported; churn with *new* relay identities needs X1.
- **Entry format:** `name` or `name=host:port`, so that in-process tests can
  run seven relays on localhost under their real names.

This is Dynamo's split: "A node outage rarely signifies a permanent departure
and therefore should not result in rebalancing of the partition assignment
or repair of the unreachable replicas", so "an explicit mechanism" adds and
removes nodes (§4.8.1).

## Alternatives considered

### Gossiped roster with incarnations and eviction (the designer's first position)
- **Pros:** live joins; answers the methodology's "discovery / membership" baseline more fully; Dynamo also gossips membership changes.
- **Cons:** the roster itself can differ between the sides of a partition, because a join or an eviction seen on one side only gives two preference lists. Eviction needs a policy, and a roster that never evicts is static in practice.
- **Why not:** it reintroduces the one disagreement placement must never have, to buy joins that nobody needs at seven relays. All three council voices chose the static roster, and the designer changed position.

### Placement over the alive members only (Session-style; the independent architect's recommendation)
- **Pros:** re-replicates by itself when a relay dies.
- **Cons:** every flap or partition moves data, and the two sides place differently. Session's node list is agreed through a blockchain (`oxen-core`), which is what makes this safe there.
- **Why not:** the target set of [ADR-0024](0024-repair-converges-to-the-target-set.md) gets the same re-replication from a static roster without moving placement.

### Docker `--network-alias` returning every relay (as a discovery source)
- **Pros:** zero configuration.
- **Cons:** its round-robin A records are documented only in a 2016 release note; it is a seed source, not a roster.
- **Why not:** it does not remove the need to agree on a roster.

## Consequences

### Positive
- Placement is identical on every process and on both sides of any partition. This shared ranking is also what the proof that the drop rule never loses a copy rests on (SDD §10.1, the rank argument).
- No head, no seed whose loss matters. Two dead relays are two names that do not answer.
- Phase 1's `placement_fingerprint` idea carries over directly.

### Negative
- No live joins, and no roster change while mail is in flight. Growing the tier means draining it first, The two-roster transition is designed and deliberately not built. The methodology tests only disclosed scenarios and warns against inventing elements to satisfy one (SDD Q12, closed). It is the prepared answer if the defence asks how to add or remove a relay.
- The methodology's "discovery" baseline is met by name resolution and probing, not by a gossip protocol. This is to be said at the defence, with the Dynamo citation.

### Risks
- A misconfigured relay would silently misplace mail. The fingerprint check makes it loud instead.

## Assumptions and open questions
- Assumes Docker DNS resolves container names on a user-defined network (documented; relied on since phase 1).
- Open (SDD Q4): do the examiners accept Docker DNS as infrastructure? Correctness does not depend on it: the scripts could pass IPs instead.
