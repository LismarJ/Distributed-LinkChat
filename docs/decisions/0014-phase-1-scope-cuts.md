# ADR-0014: Phase 1 scope: what it does not build, and no direct client-to-client path

**Applies to:** phase 1 · **Relates to:** [ADR-0005](0005-three-copies-before-sent.md), [ADR-0011](0011-relays-as-ray-supervised-actors.md)
**Phase 2:** relays do compare their contents periodically ([ADR-0024](0024-repair-converges-to-the-target-set.md)), because with partitions they often hold different records. The rest of this record stands.

## Context

Phase 1 has to show that the system keeps every confirmed message when any two elements fail at once. Some features make a messenger more complete and do not help with that. A feature left out with a reason is worth more than the same feature half-built.

## Decision A: what phase 1 does not build

| Not built | What we lose |
|---|---|
| **Periodic digest comparison between relays** (repair mechanism 3, [`../design/ray-architecture.md`](../design/ray-architecture.md) section 6) | Deletion becomes less prompt, not less certain. See the analysis below |
| **Several envelope padding size classes** | One fixed size for every message. Simpler, and it leaks nothing; a message that is too long is refused rather than padded to a bigger class |
| **Streaming delivery to clients** (Ray generators) | A parked `wait_for_mail` call plus a fetch does the same with less risk |
| **Delivery and read receipts** | The sender's states stop at `sent` (three copies confirmed). The sender is not told when the recipient has the message |

**The digest comparison is the only one of these that touches correctness, so here is the argument.** Leaving it out does not weaken the two-failure guarantee. Every confirmed record is on three relays; sync on restart restores a replaced relay from its peers, and hinted handoff returns records to a primary that was unreachable when they were written. Digest comparison would catch the divergence that those two do not: mainly a tombstone that reached only two of the three holders, because the client acknowledged while one relay was unreachable. Without it, that relay keeps the envelope until its TTL and offers it again, and the recipient's seen-set discards it. So nothing is lost and nothing is delivered twice; an acknowledged envelope can simply outlive its acknowledgement on one relay for up to one TTL. Requirement R9 is unaffected, because the guarantee there has always been expiry rather than acknowledgement ([`../design/fault-tolerance.md`](../design/fault-tolerance.md), case 3). Expiry is the backstop for any divergence we did not foresee, which is weaker than having both mechanisms.

**The UI has a small overlay view.** It shows which three relays hold a mailbox and the relay statuses that the client learns from its own calls, which makes the replication visible. Ray's dashboard shows the rest: the nodes, and where each relay actor runs.

## Decision B: no direct client-to-client path

Two users who are both online do not send to each other directly. Every message goes through the relays. The direct path is the optional mechanism 11 of option C in [`../design/architecture-options.md`](../design/architecture-options.md).

Why:

1. **In phase 1 a client has no address other processes can call.** Each client runs as a Ray driver. A driver holds actor handles and calls actors; nothing we read in Ray's documentation offers a way to call into a driver. Ray's own out-of-band communication page reaches a process from outside by running a server **inside an actor**, not inside a driver.
2. **So a direct path needs one of two things, and both are bad here.** Either every client gets its own inbox actor, which is a new component with its own failure semantics (Ray restarts an actor empty, so anything sitting in a client's inbox actor is lost on restart, and the relay path must exist as a fallback anyway), or clients open their own sockets between containers, which is the hand-written transport that phase 1 rules out.
3. **"Both online" is not a knowable state.** It is only ever "was reachable a moment ago", and the moment that guess is wrong is exactly the moment of sending. Every direct send therefore needs its own timeout and fallback, which adds a second copy of the ambiguous-failure problem that [`../design/fault-tolerance.md`](../design/fault-tolerance.md) case 1 already deals with once.
4. **Every cross-cutting mechanism would have to work twice.** Ordering, duplicate suppression, the outbox, delivery states, acknowledgement and expiry all assume one delivery path. Two paths do not add one case to the failure analysis; they multiply the interactions.
5. **It earns nothing against the requirements.** R3 and R4 are about the recipient being offline, which is the opposite situation. The two-failure requirement is about relays.
6. **It would hide what we want to show.** The main result is that messages keep flowing with two relays dead. With a second path around the relays, nobody could tell which one carried them.

## Consequences

- Every message goes through the relay tier, with no exceptions and no second path. That uniformity is a property of the design.
- Phase 2 has no direct path either. Clients have their own transport there, but the presence problem of point 3 is the same.
