# ADR-0034: One home for each rule of the relay and the client

**Status:** proposed 2026-12-26. All eight items are built, in one pull request. The other developer accepts them by approving it · **Date:** 2026-12-26 · **Deciders:** both developers
**Applies to:** phase 2 · **Refines:** [ADR-0013](0013-ray-free-core-for-phase-2.md) (the core and its ports), [ADR-0032](0032-freeze-the-phase-2-interfaces-as-code.md) (the freeze)
**Changes no guarantee and no message format.** One thing is new on the network: relays now answer the
three operations of repair (`digest`, `push`, `fetch_ids`), which they refused until now.
[K12](../KNOWN-ISSUES.md) says what a stranger can do with that until there is TLS.
**Tickets:** [`.scratch/deep-modules/`](../../.scratch/deep-modules/spec.md)

## Context

Two reviews of the code on 26 December looked for modules whose caller has to know almost as
much as the module itself. They found the same places, and most of them hid a defect:

- **The tests' cluster was a second relay.** It repeated by hand what a relay accepts, pages
  and refuses. A relay that kept nothing passed all 40 rounds of the two-failure fuzz, because
  the fuzz never ran it.
- **The mailbox store left half of its work to its callers.** They held the key bundles and
  built the pages of a refill, and each page read the whole store again (K3, K7).
- **The order of a conversation was calculated again for every message**, and the client kept
  one timer per held message (K6, K27, K28).
- **The history had two ways to write a message.** Only tests used one of them, and the test
  that kills the client at random points checked that one.

## Decision

| # | Rule | Its one home |
|---|---|---|
| 1 | What a relay accepts, keeps, gives and refuses | `RelayNode`. The tests' cluster runs seven real ones, and only the network between them is fake |
| 2 | What a relay holds and what another relay is given of it, page by page | `MailboxStore`, key bundles included. Placement is remembered in `core/ring.py` |
| 3 | What the user sees, and when time alone will change it | `timeline` in `core/client/ordering.py`, a pure function that returns both |
| 4 | Telling the browser that a held message is now visible | `HeldMessages`, with one task per conversation that holds something |
| 5 | Writing a message into the history | `queue_sealed` and `commit_opened`, always in one transaction with the ratchet |
| 6 | Reading a setting and refusing a bad one | `native/settings.py`, with one function per program |
| 7 | How long a call to a relay may take | The gateway, from `contracts.OPS`. No caller adds a limit of its own. `status` goes from 5 to 2 seconds. Asking every relay is one function, `core/ask.py` |
| 8 | Reading a mailbox needs no credential | `RelayGateway.fetch` takes a mailbox and what to skip, as the wire always did |

**The repair of step S5 follows the same rule.** Rules 9 to 13 of the freeze say how to count
confirmations. `Repair` in `core/repair.py` hides them, and its callers see two operations: do one
round with a relay, and say how many records are under-replicated. What to compare and what to copy
is decided in `core/repair_plan.py`, which makes no calls and can be tested one decision at a time.

## Alternatives

- **Keep the fake relay and add the missing checks to it.** Every rule would still be written
  twice, and the two copies had already drifted.
- **Run the cluster of the tests over real sockets.** `test_native_*.py` does that. It is too
  slow for thousands of random steps, and it cannot repeat a failure from its seed.
- **Calculate the order of a conversation step by step as messages arrive.** That is faster
  still, but the result would depend on what was seen before. A pure function gives the same
  answer after a restart, and 5 000 messages take 12 ms.
- **An index of the store for each relay that asks.** It is one more thing to keep correct on
  every write and every expiry. Remembering the placements was enough.

## Evidence

Measured on one Windows laptop, without a network.

| Question | Before | Now |
|---|---|---|
| Do the fuzz tests notice a relay that keeps nothing? | 0 of 40 fail | 41 of 41 fail |
| A full relay (50 000 records, 10 000 mailboxes) sends a share | 13.6 s | 0.09 s |
| The same relay counts what it holds, for `status` | 79 ms | 3.6 ms, and 70 ms the first time |
| Order a conversation of 1 000 messages | 210 ms | 2 ms |
| Collect 1 000 waiting messages | 38.8 s | 0.6 s |
| Do the old and the new order agree? | — | Yes, in 40 000 random conversations |

## Consequences

- A fault that a relay can have now shows in every test that uses the cluster.
- The cluster of the tests depends on `native/relay.py`. A test of the client can therefore fail
  because of a mistake in the relay.
- A process remembers the placement of the last 65 536 mailboxes. A full relay needs 50 000.
- The task that waits for held messages looks again 50 ms after a message arrives, so that a
  burst is read once.

## Assumptions and open questions

| # | Assumption or question | Owner | By |
|---|---|---|---|
| 1 | Items 6, 7 and 8 change frozen text: item 6 removes `Roster.from_env`. Freeze §10 asks for a pull request with only that change. The team put the whole refactor in one, so the review has to agree to these three explicitly | Both | The review |
| 2 | Item 6 is also in files of the client and infrastructure track | Dev B | The review |
