# ADR-0025: Seven relays, and readers ask every relay they can reach

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Amended 2026-12-22 by [ADR-0033](0033-simplify-the-phase-2-design.md):** clients ask every relay once a second instead of parking a call, and a `fetch` has 2 s instead of 5 s. Seven relays and reading from all of them are unchanged.
**Applies to:** phase 2 · **Amends:** [ADR-0005](0005-three-copies-before-sent.md) (five relays; "a reader asks the first three ready relays") · **Corrects:** `core/client/receiver.py:30`
**Inputs:** SDD [§7.6, §7.9](../reports/Report3-Native-Software-Design-Document.md) · the council (Skeptic, Critic) · the independent architect

## Context

Phase 1 ran five relay actors (on seven nodes). Its reader fetched from the
first three ready relays on the preference list. The code justifies that with
an assertion, `READ_COPIES + WRITE_COPIES > RELAY_COUNT` (3 + 3 > 5). Two
problems:

- **At seven relays the assertion is false** (3 + 3 > 7), so the client would
  fail at import.
- **It was never the real argument.** Phase 1's argument was about order
  along a shared preference list: with at most two relays skipped, both a
  writer's three and a reader's three lie within the first five positions,
  and any two triples within five positions intersect. That needs the writer
  and the reader to skip for the same reasons, which partitions and
  asymmetric reachability break.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Relay count | 5 relay actors (7 nodes) | 5 · 6 · 7 · 9 | **7** | About 200 MiB of RAM, measured with a few messages |
| Read path | First 3 ready on the preference list | First 3 reachable · N−W+1 (5 of 7) · every reachable relay | **Every reachable relay, merged; park on the client's target set** | O(N) fetches per read |

## Decision

- **Seven relays.** With two failed, five remain, and any **two-way** split of
  five leaves one side with at least three, which can still reach `sent`. In
  general a two-way split of `N − f` survivors leaves a side with `W` relays
  when `N − f ≥ 2W − 1`, that is `N ≥ f + 2W − 1`, which is 7 for f = 2 and
  W = 3. The first draft wrote `N = 2f + 3`, which agrees only at f = 2
  (adversarial review). A three-way split (2/2/1) leaves no side with three;
  that is stated as a limit.
- **Read every reachable relay.** `fetch` on every roster relay at once, each
  with a 5 s timeout; merge by `envelope_id`. A `sent` record has at least
  one holder after two failures. If it is reachable, the reader asks it. If
  none is reachable, the reader is across a partition from every holder, and
  no design delivers before the heal.
- **Acknowledge to every relay that answered**, so tombstones land everywhere
  the reader can reach, including relays that never held the record.
- **Park on the client's target set** (the first three relays reachable from
  this client), and wake on the first to return. A writer on the same side
  writes to the same set. The first draft parked on the three *primaries*.
  On a side of a partition without them, that stalls each message for the
  25 s timeout or falls into the receive loop's one-second error pause
  (adversarial review).
- **The assertion is removed.** It is replaced by a test of the real property:
  reading every reachable relay finds every record any reachable holder has.

## Alternatives considered

### Five relays (phase 1)
- **Pros:** less memory.
- **Cons:** two dead leave three; any further split (2 + 1) stops `sent` on both sides; no spare for re-replication.
- **Why not:** fails "two failures plus a partition".

### Six relays
- **Pros:** one spare.
- **Cons:** two dead plus a 2 + 2 split stops everyone.
- **Why not:** same failure, one level later.

### Nine relays
- **Pros:** more margin.
- **Cons:** memory on one laptop; more probes.
- **Why not:** buys nothing the requirement asks for.

### Read the first three reachable (phase 1, generalised)
- **Pros:** fewer fetches.
- **Cons:** depends on reader and writer views agreeing; misses copies on stand-ins until anti-entropy runs.
- **Why not:** under partitions the views do not agree.

### Read N − W + 1 = five of seven (arbitrary-set intersection)
- **Pros:** intersects any write set without view agreement.
- **Cons:** still blind to partitions; only two fetches fewer than reading all.
- **Why not:** reading all is simpler and strictly stronger.

## Consequences

### Positive
- Read correctness needs no agreement between views. The `SYNCING` gate becomes a display matter, not a correctness requirement.
- Acknowledging to everyone spreads tombstones faster than anti-entropy alone.

### Negative
- Seven fetches per round per conversation. A round happens on wake, at most every 25 s while idle. Above about fifteen relays, read the target set plus the holders that digests reveal; documented, not built.

### Risks
- Memory grows with the messages held. Measured with a few: 28 MiB per relay and 42 MiB per client (SDD Q9).

## Assumptions and open questions
- Memory per relay without Ray (SDD Q9): measured, see Risks.
