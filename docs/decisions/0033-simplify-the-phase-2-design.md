# ADR-0033: Simplify the phase 2 design

**Status:** accepted 2026-12-22 · **Date:** 2026-12-22 · **Deciders:** both developers for items 1, 3a and 9; items 4, 5 and 6 delegated to Claude Code by the team
**Applies to:** phase 2 · **Amends:** [ADR-0020](0020-ap-sloppy-quorum-under-partitions.md), [ADR-0024](0024-repair-converges-to-the-target-set.md) (the drop rule goes), [ADR-0025](0025-seven-relays-and-read-every-reachable-relay.md), [ADR-0027](0027-mutual-tls-between-relays.md), [ADR-0028](0028-structured-logs-and-inspection.md), [ADR-0029](0029-fault-injection-transport-and-docker-networks.md), [ADR-0032](0032-freeze-the-phase-2-interfaces-as-code.md)
**Result:** [the interface freeze](../design/phase-2-interface-freeze.md), [Report 4](../reports/Report4-Phase-2-Architecture-Report.md), [the blueprint](../planning/phase-2-blueprint.md)

## Context

Two people build this system in a few weeks, and each must be able to explain and
change every part of it alone at the defence. The accepted design was correct, but
some mechanisms cost more to understand than they gave back. We scored nine possible
cuts against the requirements, the course lectures and the risk of each one.

## Decision

| # | Item | Decision |
|---|---|---|
| 1 | A relay never deletes an extra copy | **Yes** |
| 2 | A starting relay refuses reads until it has its share | Unchanged |
| 3a | Only the recipient's signed `ack` deletes a message. No tombstones | **Yes** |
| 3b | Drop TLS | No. TLS stays, as step S2b |
| 4 | Ask once a second, instead of parking a call | **Yes**, with the skip rule below |
| 5 | One limit on calls, instead of four classes | **Yes** |
| 6 | One fault file, and one real network split | **Yes** |
| 7 | Simplify the ordering of messages | Unchanged |
| 8 | Candidates X1, X2 and X3 | X1 was already not built. X2 has no purpose without tombstones. **X3 is still open** |
| 9 | One report | **Yes**: Report 4. Report 3 is history |

### 1. A relay never deletes an extra copy

A copy leaves a relay in three ways: the recipient acknowledges it, it expires, or the
relay fails. The drop rule goes, with its confirmation window, its grace period and
its proof.

**The mailbox limit applies to senders, not to repair.** A sender is refused at 1 000
envelopes per mailbox. A relay that receives a copy from another relay refuses it
only when it is completely full (50 000), or when the mailbox reaches 8 000. Seven
relays that took different mail during a partition merge into 7 000, and a stand-in that
restarts meanwhile can take 1 000 more. A relay that is refused keeps its copy and tries
again, and repair offers the copy to the next relay that has room.

### 3a. Only the recipient deletes

Relays no longer tell each other about deletions. A relay that missed an
acknowledgement still offers its copy, and may give it back to others through repair.
The recipient's client asks every relay, so it receives the copy, finds its id in the
table of seen messages, and acknowledges it again. The user sees nothing.

### 4. Ask once a second

The client asks every relay for each of its mailboxes once a second. A relay answers
at once with at most 128 envelopes, the oldest first. `wait` and its fingerprint go.

**The skip rule.** An envelope that the client cannot open is never acknowledged, so
it stays on the relays. The client keeps one list per contact:

1. An envelope that fails to open goes on the list. Every request carries the list, and
   relays leave those envelopes out.
2. After an answer of 128 that brought something new, read or listed, the client asks
   again at once. Otherwise it waits for the next second.
3. When no relay sent a full answer, and at least 20 seconds have passed since the list
   was last emptied, the client empties it. Everything on it is tried again.

- Without the list, 128 unreadable envelopes fill every answer and nothing behind
  them arrives.
- Without emptying it, an envelope that arrives before one it needs is lost.
- **One time for the whole list, and not one per envelope.** With one per envelope, the
  oldest ones come back before the client has got past the rest, and with 2 600
  unreadable envelopes the good ones never arrive. A review found this.

The version we discussed skipped an envelope after three failed tries. One try gives
the same result with one number less.

`fetch` gets 2 seconds instead of 5, because a round lasts as long as its slowest
relay.

### 5. One limit on calls

A relay answers at most 256 calls at once, and answers `busy` to the next. Only
`probe` is exempt: a relay that is only busy must not look dead. Connections have
their own limit, 512, as before (it was 1 500, to leave room for parked calls).

### 6. One fault file, and one real split

Every process reads the same file, which says which links are blocked, slow or lossy,
and reads it again when it changes. Before, the rules were fixed when a container
started. The file is mounted read-only, so only the operator can change it and no
network operation can.

- The 3–4 split (`symmetric-partition`) moves containers to a second Docker network,
  so that at least one partition does not depend on our own code.
- The other splits use the file.
- Every run records which pairs could talk, taken from each relay's `status`.

## Evidence

All of it comes from small simulations and one measurement, not from the real system.
None of the simulations used real sockets, Docker or prekey bundles.

| Question | Result |
|---|---|
| Do items 1 to 5 lose or repeat messages? | 320 random runs, 59 716 messages `sent`, 4 164 relays killed: none lost, none shown twice. Bugs planted on purpose were found |
| Does the sender's limit harm repair? | Yes. With it, 1 000 of 2 000 messages could not regain their copies and were lost. Without it, none |
| Does the skip rule work? | 50 good envelopes behind 0, 900, 2 600 and 6 900 unreadable ones: all 50 read every time. Five of them could only be opened from second 5 on, and the last was read by second 24. With one relay silent in every round, by second 108 |
| Does it work when calls are lost? | 120 random runs, with up to 40% of calls lost, silent relays, and each message on three relays only: all 50 read every time |
| One try or three before skipping? | The same 50 of 50. With one try, about 320 envelopes per second for 900 unreadable ones, against 528 with three |
| What does a call cost? | 0.7 ms of processor time over plain TCP and 4.7 ms with TLS, both ends together, on the development laptop. Five conversations make 35 calls a second: 2.5% of one core, or 16% with TLS |

## Consequences

### What gets simpler
- The argument that nothing is lost takes four sentences (Report 4, section 5.3). It no
  longer depends on what any relay believes about the others.
- A mistake in counting confirmations now makes a counter wrong. Before, it could
  delete the last copy.
- A relay that lies can no longer delete mail held by other relays.
- One operation, one digest, two timings and four limits fewer.

### What it costs
- **Extra copies stay** until they are acknowledged or expire. After a partition a
  message can be on all seven relays.
- **A delivered message can stay on relays for up to seven days.** This happens if a
  relay misses the acknowledgement and the recipient then goes offline.
- **A message arrives up to one second later**, and up to two more while a relay is
  silent. A parked call returned at once.
- **Online clients make calls all the time**: seven per second for each conversation.
- **One kind of call can use up the limit of another.** An outsider who keeps 256 slow
  calls open makes a relay answer `busy` to clients and to repair. Each such call is
  closed after 5 seconds, but can be opened again.
- **Only one partition scenario uses real networks.** Report 4 says which.
- **The table of seen messages is now the only thing that stops a repeat.** It must never
  lose an id while a relay could still hold a copy, so phase 2 never trims it. Nothing
  calls `History.trim_seen` today, and S1 deletes it.
- **The relay view loses its count of tombstones** (`GET /api/relays`, the browser panel
  and section 2 of the behavioural contract), in S1. No guarantee changes. Removing Ray
  did not force this.

## Assumptions and open questions

| # | Assumption or question | Owner | By |
|---|---|---|---|
| 1 | **Build X3?** The recipient would delete envelopes that nobody can open. Without it, an outsider can fill a mailbox: what is already there still arrives, but new messages wait as `pending` until the junk expires | Team | 17 Jan |
| 2 | A `fetch` of 128 envelopes (540 KB) fits in 2 seconds. True on one laptop, not on a link slower than about 270 KB per second | Dev B | S7 |
| 3 | Docker Desktop shows a changed fault file inside running containers. Mount its folder and not the file, because an editor that replaces the file breaks a mount of the file itself | Dev B | S6, first hour |
