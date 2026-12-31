# Four close decisions of phase 2, from four points of view

**Feeds:** [ADR-0021](../decisions/0021-static-relay-roster.md), [ADR-0022](../decisions/0022-all-to-all-reachability-probing.md), [ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md), [ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md), and the SDD ([`../reports/Report3-Native-Software-Design-Document.md`](../reports/Report3-Native-Software-Design-Document.md))

Four phase 2 decisions had several credible answers and no obvious winner.
Each one was argued from four points of view: the first design, and three
critical readings of the question (Skeptic, Pragmatist, Critic). They are
points of view, not people.

The value of this record is the disagreement, so the positions are kept
before the verdicts.

## The question's context

Relays are Docker containers holding immutable, content-addressed,
fixed-size ciphertext records in memory with a seven-day TTL. A message is
`sent` once three distinct relays confirm. Placement is rendezvous hashing
of the mailbox id over the relay names. The first three on the preference
list are primaries; the rest are stand-ins holding hinted copies. Phase 1 ran
on Ray, which provided discovery, liveness, RPC and restarts. Phase 2 removes
Ray. It must tolerate any two simultaneous failures with no exempt
component, and it must tolerate partitions (AP, with merge by set union).
The setting is about seven relays and two clients on one laptop running
Docker Desktop on WSL2, with no Compose. There are two developers.

## Q1. Membership model

Options: (a) a static roster of relay names, identical on every node, with
liveness tracked separately; (b) a gossip-discovered roster with incarnation
numbers, where dead relays stay until a long eviction timeout; (c) placement
computed over the currently-alive relays only.

| Point of view | Position | Main reason |
|---|---|---|
| First design | **(b)** | Dynamo separates membership from failure detection. Gossip gives live joins, and a dead relay staying in the roster keeps placement stable |
| Skeptic | **(a)** | (b) without eviction collapses into (a); the only thing it adds is joins, "and nobody asked for joins" |
| Pragmatist | **(a)** | Phase 1's model minus Ray: the team already knows how to defend it, and (b) adds joins, incarnations, eviction timers and convergence bugs for nothing at seven containers |
| Critic | **(a)** | Under (b) the roster itself can diverge during a partition: a join or eviction seen on one side gives two preference lists. (c) moves data on every flap |

**Verdict: (a).** The Critic's argument settled it. The one disagreement
placement must never have is two processes computing different preference
lists. A gossiped roster reintroduces exactly that under partition.

- **Consensus:** reject (c). Moving data on every failure or partition is
  the wrong behaviour for an AP store that merges by union.
- **Strongest argument against:** the methodology's
  baseline lists "discovery / bootstrap / membership", and a static list is
  the thinnest answer to it. Answer adopted: the list also has the fixed
  addresses, relays can start in any order, and probing says who is there.
  Membership *changes* are an operator action, as in Dynamo,
  and a gossiped roster is the documented extension.
- **Also added:** every node advertises a fingerprint of its roster
  in probes, so a misconfigured node is detected, not silently placing data
  elsewhere. The Pragmatist's point: the name is the identity, never the IP.

## Q2. Failure detection

Options: (a) SWIM; (b) all-to-all direct probing, with only the roster
shared; (c) gossiped heartbeats or phi accrual.

| Point of view | Position | Main reason |
|---|---|---|
| First design | **(b)** | At seven relays each node's own reachability view is exactly what placement needs |
| Skeptic | **(b)** | SWIM's benefits are load per member and indirect probes, which matter at scale; its refutation logic is where the bugs live |
| Pragmatist | **(b)** | About 60 lines and a day of testing. "Can I reach it?" is the question a sloppy quorum asks, and SWIM's indirect probe can say a node is alive when I cannot reach it |
| Critic | **(b)** | Gossiping liveness verdicts is harmful under partitions: a death rumour crosses the split and wrongly excludes nodes |

**Verdict: (b), unanimous.** SWIM is documented as the scale-out path, with
the reason it was not needed here.

- **Also added:** require several consecutive misses before calling
  a peer unreachable, because asyncio loop stalls and a CPU-starved Docker
  Desktop cause false suspicions (Pragmatist, Skeptic, Critic). The Skeptic's
  framing: per-call timeouts give completeness, and
  reset-on-success gives eventual accuracy, a ◇P-like detector in
  Chandra–Toueg terms. The Critic's constraint: a detector verdict must never
  authorize deleting a hinted copy. Only an explicit confirmation from the
  receiving relay may.

## Q3. "Two processes failing" without Ray

Options: (a) the relay as PID 1, never restarted, so a process crash is a
node loss; (b) our own supervisor as PID 1; (c) Docker's restart policy.

| Point of view | Position | Main reason |
|---|---|---|
| First design | **(b)** | Restores the "two processes" demonstration shape without delegating to Docker |
| Skeptic | **(a)**, no restart policy | Restarting is recovery, not tolerance. A supervisor is one more component that can fail, and "no exempt component" means it must be defended too |
| Pragmatist | **(a)** plus **(c)** as a free extra | Whole-node loss and rejoin-empty paths must exist anyway; one failure model instead of two |
| Critic | **(a)** for correctness, **(c)** as a convenience | Two dead nodes are never restarted, so correctness cannot lean on restarts |

**Verdict: (a).** Correctness assumes that nothing restarts a relay, and the
restart policy is not used either: a tool outside our code would do part of
the recovery ([ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)).

- **The most important finding, raised by all three:** a
  relay that restarts *faster than the failure detector's threshold* comes
  back empty while its peers still count it as one of three holders. That is
  silent loss of a copy. Fix: a random **boot epoch** chosen at process
  start and carried in every probe reply and response. A changed epoch means
  "new, empty process": peers treat it as such and push data to it. Until it
  has resynced, it answers `syncing` and never "not found".
- **Also raised:** Python as PID 1 ignores SIGTERM by default, so use
  `docker run --init`; and `docker kill` does not trigger a restart policy.

## Q4. Injecting partitions, delay and loss

Options: (a) `docker network disconnect/connect`; (b) `iptables` and `tc
netem` with `NET_ADMIN`; (c) a fault table inside our own transport.

| Point of view | Position |
|---|---|
| First design | (a) for partitions, (b) optionally for delay and loss after a check |
| Skeptic | (a) for what examiners see, (c) for tests, skip (b) |
| Pragmatist | (c) for tests, (a) for the live demo, skip (b) |
| Critic | (c) for tests, (a) for the demo, drop (b) |

**Verdict: (c) for automated tests and (a) for every graded container
scenario; (b) is not used.** The Docker Desktop WSL2 kernel may not have
netem. [ADR-0033](../decisions/0033-simplify-the-phase-2-design.md) later kept (a) for one
scenario, and (c) for the rest.

- **Strongest argument against:** (c) alone can be dismissed as simulation. Answer:
  one split runs through (a), so the evidence does not depend only on our code;
  (c) is needed for asymmetric partitions, delay and loss, which (a) cannot produce.
- **Practical hazards recorded for the scripts:**
  - Established TCP connections can hang after a disconnect, so every await
    needs a timeout.
  - A reconnected container can get a new IP, so each relay has a fixed
    address on both networks.
  - A container attached to both networks bridges the partition.
  - Client containers must be placed in the partition groups deliberately,
    and their published ports checked.
  - Every RPC must go through one network chokepoint, or injection misses
    it.

## Other gaps it found

| Gap | Raised by | Where it is answered |
|---|---|---|
| A side with fewer than three reachable relays can never reach `sent` | Skeptic, Critic | [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md); SDD §7.9 |
| Old records of a permanently dead primary stay at fewer copies unless something re-replicates them | Skeptic, Pragmatist | [ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md) |
| Readers should take the union over every reachable holder, not three | Skeptic, Critic | [ADR-0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md) |
| The scenario to rehearse above all: two relays killed, then a 3/2 split of the survivors, then heal | Critic | Blueprint step S7; SDD §12 |
