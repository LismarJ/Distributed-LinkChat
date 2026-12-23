# ADR-0024: Repair converges every record onto its target set; a copy is dropped only after three confirmations

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Amended 2026-12-22 by [ADR-0033](0033-simplify-the-phase-2-design.md):** **the drop rule (point 3) and its proof no longer apply**, and neither do tombstones. A relay never deletes a copy because others have one. The rest stands: the target set, the startup pull and the anti-entropy rounds, now comparing envelope ids only.
**Applies to:** phase 2 · **Reverses:** [ADR-0014](0014-phase-1-scope-cuts.md) decision A's deferral of digest comparison · **Retires:** `core/repair.handoff_round` (R7) · **Keeps, bounded:** `core/repair.resync` (R6)
**Inputs:** SDD [§7.4, §7.8, §10](../reports/Report3-Native-Software-Design-Document.md) · research [§5](../research/08-native-runtime-options.md) · the independent architect's drop rule

## Context

Phase 1 repaired with two mechanisms: a restarted relay pulled its share from
peers (R6), and a stand-in returned a hinted copy to its primary once the
primary answered (R7). Phase 2 breaks both assumptions behind them:

- Nobody restarts a dead relay, so its share must be re-created elsewhere.
  Phase 1 had no such mechanism.
- Partitions make divergence normal. Tombstones and records must cross
  between sides after a heal, and ADR-0014 accepted that phase 1 could not do
  that.
- `handoff_round` drops a stand-in's copy after **one** primary confirms.
  Under changing reachability views that can leave fewer than three copies
  (architect, edge case 1).

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Repair, re-replication, partition merge | Ray restart + resync; hinted handoff; digests deferred | Phase 1 only · per-mailbox digests · Merkle trees · Scuttlebutt digests · full-state push-pull | **Per-mailbox digest anti-entropy, converging onto the target set, with a three-confirmation drop rule** | More traffic and code than handoff alone |

## Decision

**The target set** `T_v(m)` is the first three relays of mailbox `m`'s
preference list that are reachable in view `v`. Data should live there
(Dynamo's "first N healthy nodes", §4.6).

1. **Startup pull** (phase 1's `resync`, roster as input). Bounded by
   `SYNC_DEADLINE_S` (5 s), and **never fatal**: a relay alone goes `READY` and
   fills in later.
2. **Anti-entropy rounds.** Every 2 s, each relay `X` takes the next reachable
   peer `P` (one pass over all of them is a *sweep*, about 12 s). On any
   change in `X`'s reachability view, it runs an immediate sweep over every
   peer that entered one of its target sets or changed epoch. An unreachable
   peer ends a round normally, and is never counted as a loop failure.
   For each mailbox `X` holds anything for, with `P` in `X`'s target set, `X`
   sends a digest: BLAKE2b of the sorted `(envelope_id, is_tombstone)` pairs.
   For each digest that differs, `P` returns its pairs. `X` pushes what `P`
   lacks (records `P` has not tombstoned, and tombstones). `X` applies `P`'s
   tombstones itself. `X` fetches records it lacks only if it is itself in its
   target set. Prekey bundles take part, with every peer.
3. **The drop rule.** `X` deletes its copy without a tombstone only when (1)
   `X` is not in its own target set, (2) that set has three members, (3) all
   three confirmed holding the record or its tombstone within the last
   `CONFIRM_WINDOW_S` (15 s, a little over one sweep), each confirmation
   tagged with an epoch still current at the moment of the drop, and (4) the
   set has been unchanged for `DROP_GRACE_S` (10 s). The first draft said "in
   this round". Rounds are pairwise, so that could never have been satisfied,
   and nothing would ever have been dropped (adversarial review).
4. **Hints become display only.** A stand-in is just a target that stops being
   one when a primary returns. The drop rule moves the record home whoever
   placed it, so the client stops setting `hint`.

**The invariant this maintains:** outside acknowledgements and the TTL, no
relay's own action takes a record below three holders.

*The proof (the rank argument, SDD §10.1).* A relay counts itself as
reachable, so a relay outside its own target set has all three targets ranked
above it on the preference list, and the static roster makes that ranking the
same everywhere. Take the highest-ranked relay whose last action on a record
was a drop. The three relays above it that confirmed holding the record cannot
have dropped it since, or one of them would rank higher. So they still hold it
unless they failed. No cycle of mutual drops is possible, the first-ranked
relay never drops, and stale or inconsistent views cannot break this.

*What a confirmation must mean (added after the second review).* A
confirmation counts only for a **content-verified** copy. Phase 1's relays
accepted any bytes under any id, so a relay "holding" junk under a real id
could have licensed drops of real copies. Relays now refuse a record whose id
is not the hash of its bytes (SDD §7.14, item 1). Dynamo states the same
property for hinted handoff: the stand-in "may delete the object from its
local store without decreasing the total number of replicas" (§4.6).

## Alternatives considered

### Keep phase 1's resync + hinted handoff only
- **Pros:** built and tested (fuzz: 820 of 820 delivered).
- **Cons:** no re-replication after a permanent loss; tombstones never cross; a single-confirmation drop.
- **Why not:** each gap is a graded guarantee under phase 2's fault model.

### Merkle trees over key ranges (Dynamo §4.7, Cassandra, Riak AAE)
- **Pros:** one root comparison when nothing differs.
- **Cons:** more code. Dynamo itself notes that "many key ranges change when a node joins or leaves… requiring the tree(s) to be recalculated".
- **Why not:** a few thousand in-memory records per relay. A per-mailbox hash is already a two-level tree with the natural unit of difference.

### Scuttlebutt version digests (van Renesse et al.)
- **Pros:** sends only deltas, with flow control.
- **Cons:** needs per-writer version numbers.
- **Why not:** content-addressed records have no versions, and sets of ids are what we compare.

### Full-state push-pull
- **Pros:** the least code.
- **Cons:** sends every record every round.
- **Why not:** about 4 KB per record makes it wasteful even at our scale.

## Consequences

### Positive
- One rule replaces hinted handoff, re-replication and partition merge. The correctness argument is one sentence.
- Tombstones spread, so "deleted on acknowledgement" stops being best effort across partitions (it was best effort in ADR-0006).
- Repair time becomes measurable: `status` exposes `under_replicated`.

### Negative
- Digest traffic every round, and more code than phase 1's handoff.
- Extra copies exist for `DROP_GRACE_S` after a heal.
- Under a *persistent* asymmetric view (SDD P22), a copy can oscillate: one relay keeps pushing it to a relay that keeps dropping it. That costs traffic, not safety. It is visible as `under_replicated` never reaching 0, and a per-mailbox drop cooldown is the mitigation if S7 measures it.

### Risks
- A subtle bug here would make the durability guarantee false. Mitigated by pure functions, an extended seeded fuzz with partitions, and a planted-bug check (drop after one confirmation must make the fuzz fail), with the reviewer being the developer who did not write it.

## Assumptions and open questions
- Assumes one relay per container, so three relays are three failure domains.
- Open: the repair time under the demonstration's load, measured in S7.
