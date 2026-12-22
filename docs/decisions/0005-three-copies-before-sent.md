# ADR-0005: Three copies on three relays before a message counts as sent

**Status:** accepted 2026-11-28, implemented and verified (see *Accepted* below) · **Date:** 2026-11-11
**Applies to:** phase 1 · **Amends:** [ADR-0001](0001-two-tier-relay-overlay-architecture.md) (which had "write to 3, acknowledge at 2")
**Phase 2 (proposed 2026-12-21):** the rule survives; its "not partition-safe" caveat is answered by [ADR-0020](0020-ap-sloppy-quorum-under-partitions.md), and the relay count and read path change in [ADR-0025](0025-seven-relays-and-read-every-reachable-relay.md).

## Context

The examiners require phase 1 to tolerate any two elements failing at the same time, and do not require it to tolerate network partitions.

The working values until now were three replicas and a write quorum of two. With those, a message could be reported as sent while on two relays only, and those two could be the two that fail.

## Options considered

1. **Three copies, all three confirmed before `sent`, with stand-in relays when a primary is unreachable.**
2. Three copies, confirm at two (the previous values).
3. Five copies, confirm at three (a majority quorum).
4. Three copies, all three confirmed, no stand-ins: refuse the write if a primary is down.

## Decision

Option 1.

- Each record (envelope or prekey bundle) is stored on **three relays on three different nodes** before the sender's client reports `sent`.
- The three are the first three reachable relays on the mailbox's preference list. When a primary is unreachable, the next relay on the list stands in and keeps a hint naming the primary.
- A reader asks the first three ready relays on the same list and merges the answers.
- There are **five** relay actors. With two down, three remain, so writes and reads continue.
- Fewer than three reachable relays means more than two failures. Sends then stay `pending` in the client's outbox until relays return.

## Why

- To survive `f` crashes a record needs `f + 1` copies; `f = 2` gives three. They must all exist before the confirmation, or the confirmation can be a lie.
- Option 2 fails the requirement directly.
- Option 3 buys protection against partitions, which phase 1 does not ask for, at the cost of more relays and more copies. A majority is needed to tell "crashed" from "unreachable"; in phase 1 the two are the same by assumption.
- Option 4 is safe but stops sends whenever one primary of a mailbox is down, which is the system being affected by a single failure.

## Consequences

- Sending is slower than before: the confirmation waits for the slowest of three relays, or for a timeout and a stand-in.
- Stand-ins add cases to reason about: records outside their primaries, handoff, and tombstones that must stop late copies. These are analysed in [`../design/fault-tolerance.md`](../design/fault-tolerance.md).
- With exactly five relay nodes and two dead, redundancy is not restored until a node is added. Two spare relay nodes are recommended.
- **This rule is not partition-safe.** In a partition, all three holders of a record can be on the side the recipient cannot reach, and both sides would keep accepting writes with no rule for merging. Phase 2 requires partition tolerance and will replace this ADR.

## Still open

- Resolved on 2026-11-28: the client's per-call timeout is 5 s
  (`DEFAULT_CALL_TIMEOUT_S` in `ray_runtime/gateway.py`). It is well above a
  healthy call and well below the ~31 s Ray takes to declare a node dead, so a
  dead primary is covered by a stand-in long before Ray notices it.
- Resolved on 2026-11-12: periodic digest comparison is deferred from phase 1 ([ADR-0014](0014-phase-1-scope-cuts.md)). It costs promptness of deletion, not the two-failure guarantee.

## Accepted, 2026-11-28

Implemented in `core/replication.py` with `RELAY_COUNT = 5` and
`WRITE_COPIES = 3` (`core/constants.py`), and verified three ways:

- **Unit:** `tests/test_three_copy_send.py`: two primaries down falls through
  to stand-ins, three down stays `pending`, and resending is idempotent.
- **Randomized:** `tests/test_fuzz_two_failures.py`: 40 seeded scenarios, with
  two relays down together in 405 of 960 rounds; 820 of 820 confirmed messages
  were delivered exactly once. The harness caught a planted durability bug at
  seed 21, so it is known to be able to fail.
- **Containers:** `scripts/scenario.sh all`, 7 of 7 on 2026-11-28, covering two
  nodes, two processes, and one of each
  ([`../experiments/runs/2026-11-28-scenario-all.log`](../experiments/runs/2026-11-28-scenario-all.log)).

The review of 2026-11-25 found one way repair could still destroy a confirmed
message under two failures and fixed it
([`../guides/2026-11-25-review-and-durability-fixes.md`](../guides/2026-11-25-review-and-durability-fixes.md)).
The rule in this ADR was sound; the defect was in how a resyncing relay
treated hinted records.
