# 08 · Options for the native runtime, with sources

**Status:** research note (search-first) · **Date:** 2026-12-21
**Feeds:** [Report 3, the phase 2 SDD](../reports/Report3-Native-Software-Design-Document.md) and [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md) to [ADR-0031](../decisions/0031-retire-the-ray-runtime.md)
**Builds on:** [`06-distributed-primitives.md`](06-distributed-primitives.md) (the toolbox of 2026-11-10) and [`07-ray.md`](07-ray.md) (what Ray did)

Each major decision of phase 2 is compared here against at least three
options, with tradeoffs and sources. Every source was opened on 2026-12-21 and
the specific claim checked. Where only part of a claim could be checked, the
entry says so. The decisions themselves are in the ADRs; this note is the
evidence behind them.

## 0. Search preflight: what was searched, and what was not

| Channel | Used | Result |
|---|---|---|
| This repository | Every ADR, design document, plan, and `src/linkchat/core` | The core's assumption of five relays is narrow (SDD §13) |
| Package registry (PyPI JSON API) | Yes | §9 |
| GitHub (REST API and code pages) | Yes, without logging in | §9; Jepsen and Oxen sources |
| Papers and official documentation | Yes, opened and read | §1 to §8 |
| A live Docker host | **No.** The machine the research ran on has no Docker | Docker behaviour is from the documentation only. Two items need a live check (§10) |

## 1. Writes under partitions, and what `sent` means

| Option | For | Against | Source |
|---|---|---|---|
| **A. Sloppy quorum**: write to the first three reachable relays of the preference list, merge by union | Available on any side with three relays. Safe for immutable, content-addressed data | Copies sit outside their primaries until repaired | Dynamo §4.6: "all read and write operations are performed on the first N healthy nodes from the preference list" |
| B. Strict quorum: only the three primaries | Data is always where it belongs | A single dead primary blocks sending for its mailboxes. ADR-0005 rejected this for phase 1 already | — |
| C. Majority (5 copies, confirm at 3) | The minority side cannot diverge | The minority cannot send. It buys agreement that immutable records do not need | Gilbert & Lynch, Theorem 1 (CAP); Abadi (PACELC) |
| D. Gossip flooding (option D of `architecture-options.md`) | Survives any partition | O(N) storage; "who holds it" has no answer, so `sent` would mean nothing | [`../design/architecture-options.md`](../design/architecture-options.md) §5 |

**Evidence for A being safe here:** Abadi classifies "the default versions of
Dynamo, Cassandra, and Riak" as PA/EL. The argument that union merge is
correct comes from our data, not from them. Records never change and are named
by their content, so there is nothing to resolve but deletion, and tombstones
resolve deletion. Demers et al. §2 introduced tombstones as "death
certificates", which "carry timestamps and spread like ordinary data".

**Chosen: A.** [ADR-0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md)

## 2. Membership

| Option | For | Against | Source |
|---|---|---|---|
| **A. Static roster**, liveness tracked separately | One preference list everywhere, under any partition | Joining needs a configuration change | Dynamo §4.8.1: "A node outage rarely signifies a permanent departure and therefore should not result in rebalancing… an explicit mechanism to initiate the addition and removal of nodes" |
| B. Gossiped roster with incarnations and eviction | Live joins | The roster itself can differ between the sides of a partition; eviction needs a policy | Dynamo §4.8.1 (membership changes gossiped, reconciled every second); SWIM §4.2 |
| C. Placement over the alive members only | Re-replicates by itself | Every flap or partition moves data, and the two sides place differently | Session/Oxen: placement is a pure function, but over a node list *agreed through a blockchain* (`oxen-core` `service_node_list.cpp`, `service_node_swarm.cpp`; `oxen-storage-server` `network.cpp`). We have no such agreement |

**Chosen: A, by the council** ([record](../design/phase-2-council-2026-12-21.md)). [ADR-0021](../decisions/0021-static-relay-roster.md)

The Oxen finding is the useful one. Session's placement looks like option C,
but its node list is agreed by consensus, which is exactly the part that makes
it safe. Without consensus, a fixed roster is the equivalent.

## 3. Failure detection

| Option | For | Against | Source |
|---|---|---|---|
| SWIM: ping, k indirect `ping-req`, suspicion, incarnations, piggybacked dissemination | O(1) load per member; indirect probes avoid false positives from one bad path | Refutation logic is subtle. Never re-probes members it declared dead, so it needs extra work to heal a partition | SWIM §3, §4.1, §4.2. memberlist is "based on" it (UDP probes, TCP push/pull) |
| SWIM + Lifeguard | Fixes SWIM's false positives under slow message processing | More mechanism | Lifeguard: "slow message processing can cause SWIM to mark healthy members as failed"; adds LHA-Probe, LHA-Suspicion, the buddy system |
| **All-to-all direct probing** with local views | Each node's view is exactly what it can reach, which is what a sloppy quorum needs; keeps probing dead peers, so it heals by itself | O(N²) messages | Dynamo §4.8.3: "a purely local notion of failure detection is entirely sufficient: node A may consider node B failed if node B does not respond to node A's messages" |
| Gossiped heartbeat counters | Simple, robust | Slower; liveness verdicts cross a partition | van Renesse, Minsky, Hayden 1998: failed after `T_fail` without increase; removed after `T_cleanup = 2·T_fail` |
| Phi accrual | A continuous suspicion level, adaptive | Hard to tune on a noisy laptop; nothing to adapt to on one LAN | Hayashibara et al. 2004 (JAIST report). Cassandra's `phi_convict_threshold` default of 8: secondary source only, not verified |

The critique that weighs against gossiped verdicts is Rapid §2: gossip
membership has "weak consistency guarantees and… complex emergent behavior",
and repeated "accusations and refutations… may cause oscillations".

**Chosen: all-to-all, by the council, unanimously.** [ADR-0022](../decisions/0022-all-to-all-reachability-probing.md)

## 4. Transport and wire format

| Option | For | Against | Source |
|---|---|---|---|
| **asyncio TCP streams, length-prefixed msgpack** | Fully ours; one port; carries TLS; `readexactly` makes framing exact | We write the framing and the error mapping | Python docs: `readexactly(n)` raises `IncompleteReadError` on EOF; `open_connection`/`start_server` default buffer limit 64 KiB. msgpack 1.2.4 (Apache-2.0): `raw=False`, `strict_map_key=True` by default, `max_buffer_size` 100 MiB by default |
| HTTP/JSON (e.g. httpx + FastAPI between nodes) | Easy to inspect | Bytes must be base64-encoded; heavier; two frameworks in the data path | — |
| gRPC | Mature, typed | Its retry policies, load balancing and name resolution are exactly the distributed decisions the methodology forbids us to delegate | ADR-0019 quoting the methodology |
| UDP for probes + TCP for data (memberlist's split) | Faster dead-host detection | Two protocols; no TLS for UDP in the stdlib | memberlist godoc: "connectionless UDP for packet operations, and ad-hoc TCP connections for stream operations" |

A sub-choice inside the chosen option: **one request per connection** or **a
persistent multiplexed connection per peer**. The second saves handshakes. The
first never leaves a half-dead connection behind after a partition, which the
council warned about, and needs no request-id demultiplexer. At seven relays
the cost is about 42 short connections a second. The first is chosen, and the
second is the documented upgrade.

**Chosen.** [ADR-0023](../decisions/0023-asyncio-tcp-wire-protocol.md)

## 5. Repair and anti-entropy

| Option | For | Against | Source |
|---|---|---|---|
| Phase 1 only: sync on restart + hinted handoff | Already built and tested | Not partition-safe: `handoff_round` drops after one primary confirms; no re-replication after a permanent loss; tombstones never cross | Dynamo §4.6 (hinted handoff); ADR-0014 |
| **Per-mailbox digests** (one hash per mailbox, then id lists where they differ) | A two-level hash tree; the mailbox is the natural unit; little code | Costs one hash per mailbox per round | Riak AAE compares "level by level"; Cassandra repair uses "merkle trees, which are a hierarchy of hashes" |
| Full Merkle trees over key ranges | Optimal when nothing differs | More code; Dynamo notes "many key ranges change when a node joins or leaves… requiring the tree(s) to be recalculated" | Dynamo §4.7 |
| Scuttlebutt version digests | Sends only deltas, with flow control | Needs per-writer version numbers, which content-addressed records do not have | van Renesse et al., §3.2 |
| Full-state push-pull | Simplest | Sends everything every round | memberlist's push/pull, for small state |

**Chosen: per-mailbox digests, with every holder converging data onto the
target set and dropping only after three confirmations.** [ADR-0024](../decisions/0024-repair-converges-to-the-target-set.md)

## 6. Placement

Already decided by measurement in phase 1 (`core/ring.py`). The comparison is
recorded because phase 2 changes the input, and the choice should still hold.

| Option | For | Against | Source |
|---|---|---|---|
| **Rendezvous (HRW) hashing** | Measured within ±0.4% of ideal at five relays; arbitrary names; removing a relay moves only the keys it won | One hash per relay per lookup (seven) | Thaler & Ravishankar 1998, via Wikipedia's citation (original unreadable); jump-hash paper §1 describes HRW as allowing "arbitrary buckets being removed" |
| Consistent hashing with virtual nodes | Classic | Measured 15.8–24.8% first-primary share at five relays, against an ideal 20% | Karger et al. 1997; `core/ring.py` docstring |
| Jump consistent hash | Fast, no memory | "The buckets must be numbered sequentially", so an arbitrary relay cannot leave | Lamping & Veach, abstract and §1 |
| Kademlia XOR distance | Built for routing at scale | We need no routing: every node knows the roster | Kademlia, `d(x, y) = x ⊕ y` |

**Kept: rendezvous hashing, over the roster.**

## 7. Process supervision, and fault injection

### 7.1 Supervision

| Option | For | Against | Source |
|---|---|---|---|
| Our own supervisor as PID 1 | Keeps the process-versus-node distinction of phase 1 | One more component to defend, and nothing gained over Docker's policy | — |
| supervisord / s6-overlay | Mature | A whole process manager inside each container, for one process | supervisord docs; s6-overlay README ("a stable pid 1") |
| **The relay as `tini`'s child (`--init`), optional `--restart=on-failure`** | No code of ours; signals handled; local restarts only | Docker ignores the policy for manually stopped containers, and applies it only after 10 s of uptime | Docker docs: the policy "is ignored until the Docker daemon restarts or the container is manually restarted"; `--init` is "backed by tini"; tini "reaping zombies and performing signal forwarding" |

**Chosen, by the council.** [ADR-0026](../decisions/0026-no-relay-supervisor-boot-epochs.md)

### 7.2 Fault injection

| Option | For | Against | Source |
|---|---|---|---|
| **`docker network disconnect/connect`** | Real isolation; no privileges | Symmetric only; IPs may change on reconnect | Docker CLI reference for both commands |
| `iptables` / `tc netem` with `NET_ADMIN` | Real delay, loss, asymmetric splits; Jepsen's method (`iptables -A INPUT -s <src> -j DROP`) | **netem is absent from the WSL2 5.15 kernel config** (`# CONFIG_NET_SCH_NETEM is not set`), and only a loadable module (`=m`) on 6.6 and 6.18. Never tested live here | `microsoft/WSL2-Linux-Kernel` config files; Docker run reference on `NET_ADMIN`; Jepsen `net.clj` |
| Pumba | Ready-made chaos tool | "Windows is not supported", and it brings in tc the same way | Pumba README |
| **Fault table inside our transport** | Deterministic; asymmetric; delay and loss; CI speed | Only covers calls through our transport, so the transport must be the single chokepoint | — |

**Chosen, by the council: our transport's table for tests, Docker networks for
graded scenarios.** [ADR-0029](../decisions/0029-fault-injection-transport-and-docker-networks.md).
Partition shapes follow Jepsen's nemesis library: halves, an isolated node, a
bridge node, and a ring of majorities.

## 8. Trust between nodes, and observability

| Option (trust) | For | Against |
|---|---|---|
| Network isolation only (phase 1) | Nothing to build | Any container on the network can answer `store` and forge `sent`, or push tombstones |
| Shared-key HMAC on requests | Cheap | Proves "a member", not which. A client cannot verify a relay without holding the key, and holding it would let the client act as a relay |
| **Mutual TLS from a cluster CA (stdlib `ssl`)** | Binds a relay's name to its connection; no hand-written crypto | Certificates must be generated and mounted |
| Per-relay signing keys + signed gossip + signed tombstones | Strongest: no member trusted with deletion | Most code |

**Chosen: mutual TLS.** [ADR-0027](../decisions/0027-mutual-tls-between-relays.md)

| Option (observability) | For | Against |
|---|---|---|
| **stdlib `logging` with a JSON formatter** | No dependency | A formatter to write |
| structlog | Ergonomic | A dependency for one formatter |
| OpenTelemetry | Traces across nodes | A collector we would have to run |

**Chosen: stdlib.** [ADR-0028](../decisions/0028-structured-logs-and-inspection.md)

## 9. Adopt, extend or build: the registry search

search-first asks whether anything can be adopted before anything is built.
PyPI and GitHub were searched on 2026-12-21.

| Package | What | Licence | Last release / push | Maintained | Verdict |
|---|---|---|---|---|---|
| `pysyncobj` | Raft replication | MIT | 0.3.17, 2026-08-30 | Yes (763 stars) | **Rejected**: makes replication decisions for us (methodology rule); and consensus is the wrong guarantee for this data (§1, option C) |
| `swim-protocol` | SWIM on asyncio, UDP with TCP fallback, HMAC-signed packets | MIT | 0.6.3, 2023-08-14 | Dormant | **Rejected**: makes failure-detection decisions for us. Its design is noted: it signs packets with HMAC, the cheaper trust option of §8 |
| `raftos` | asyncio Raft | MIT | 0.2.6, 2017 | Abandoned | Rejected |
| `aioraft` | asyncio Raft | AGPLv3 | 0.1a0 | Alpha | Rejected (licence and maturity too) |
| `swimpy` | SWIM | MIT | 2016 | No | Rejected |
| `msgpack` | Serialization | Apache-2.0 | 1.2.4, 2026-10-26 | Yes | **Adopted** (already a dependency): serialization is explicitly allowed |
| `cryptography`, stdlib `ssl` | Certificates, TLS | Apache-2.0 / BSD; PSF | — | Yes | **Adopted**: cryptography is explicitly allowed |

Name collisions that are not relevant: `gossip` (a signals library),
`scuttlebutt` (Secure Scuttlebutt), `pyswim` (a Wikipedia mirror). Searching
GitHub for "anti-entropy" and "gossip membership" in Python found only
student or toy repositories.

**Decision matrix outcome: Build**, informed by Dynamo, SWIM, Lifeguard,
Demers and Jepsen. The only libraries adopted are for serialization and
cryptography, which the methodology allows.

## 10. What could not be verified

- The venues of SWIM (DSN 2002), Rapid (USENIX ATC 2018), phi accrual
  (SRDS 2004) and Karger (STOC 1997). The PDFs read do not state them, so the
  SDD cites them without venues.
- The original text of Thaler & Ravishankar; only the citation was checked.
- Cassandra's `phi_convict_threshold` default; a secondary source only.
- That several containers sharing a `--network-alias` get round-robin A
  records. Only the Docker 1.11 release note says so. Not used by the design.
- **Whether netem loads under Docker Desktop on WSL2 with a 6.x kernel.**
  Needs a live test. Not used by the design.
- **Whether a client container keeps its published port after moving
  networks.** Needs a live test, and is open question Q7 of the SDD.
- The s6-overlay licence.

## Sources

| Source | URL |
|---|---|
| Dynamo (SOSP 2007) | https://www.allthingsdistributed.com/files/amazon-dynamo-sosp2007.pdf |
| SWIM | https://www.cs.cornell.edu/projects/Quicksilver/public_pdfs/SWIM.pdf |
| Lifeguard | https://arxiv.org/abs/1707.00788 |
| memberlist | https://github.com/hashicorp/memberlist · https://pkg.go.dev/github.com/hashicorp/memberlist |
| Gossip-style failure detection | https://www.cs.cornell.edu/home/rvr/papers/GossipFD.pdf |
| φ accrual | https://dspace.jaist.ac.jp/dspace/bitstream/10119/4784/1/IS-RR-2004-010.pdf |
| Rapid | https://arxiv.org/abs/1803.03620 |
| Scuttlebutt | https://www.cs.cornell.edu/home/rvr/papers/flowgossip.pdf |
| Demers et al., Epidemic algorithms | https://bitsavers.org/pdf/xerox/parc/techReports/CSL-89-1_Epidemic_Algorithms_for_Replicated_Database_Maintenance.pdf |
| Riak AAE | https://docs.riak.com/riak/kv/latest/learn/concepts/active-anti-entropy/index.html |
| Cassandra repair | https://cassandra.apache.org/doc/latest/cassandra/managing/operating/repair.html |
| CAP (Gilbert & Lynch) | https://www.comp.nus.edu.sg/~gilbert/pubs/BrewersConjecture-SigAct.pdf |
| PACELC (Abadi) | https://www.cs.umd.edu/~abadi/papers/abadi-pacelc.pdf |
| Consistent hashing (Karger et al.) | https://www.cs.princeton.edu/courses/archive/fall09/cos518/papers/chash.pdf |
| Jump consistent hash | https://arxiv.org/abs/1406.2294 |
| Rendezvous hashing (citation) | https://en.wikipedia.org/wiki/Rendezvous_hashing |
| Kademlia | https://www.scs.stanford.edu/~dm/home/papers/kpos.pdf |
| Jepsen nemesis | https://github.com/jepsen-io/jepsen/blob/main/jepsen/src/jepsen/nemesis.clj |
| Oxen swarms | https://github.com/oxen-io/oxen-core/blob/dev/src/cryptonote_core/service_node_swarm.cpp · https://github.com/oxen-io/oxen-storage-server/blob/dev/oxenss/snode/network.cpp |
| Docker restart policies | https://docs.docker.com/engine/containers/start-containers-automatically/ |
| Docker network connect / disconnect | https://docs.docker.com/reference/cli/docker/network/connect/ · https://docs.docker.com/reference/cli/docker/network/disconnect/ |
| Docker networking, embedded DNS | https://docs.docker.com/engine/network/ |
| Docker run (`--init`, capabilities) | https://docs.docker.com/reference/cli/docker/container/run/ · https://docs.docker.com/engine/containers/run/ |
| WSL2 kernel configs | https://github.com/microsoft/WSL2-Linux-Kernel |
| Pumba | https://github.com/alexei-led/pumba |
| tini | https://github.com/krallin/tini |
| s6-overlay | https://github.com/just-containers/s6-overlay |
| supervisord | https://supervisord.org/introduction.html |
| asyncio streams | https://docs.python.org/3/library/asyncio-stream.html |
| msgpack | https://pypi.org/project/msgpack/ |
| pysyncobj | https://github.com/bakwc/PySyncObj |
| swim-protocol | https://github.com/icgood/swim-protocol |
| raftos | https://github.com/zhebrak/raftos |
