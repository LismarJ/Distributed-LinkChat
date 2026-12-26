# Technology Stack

**Status:** proposed, pending the spike and the library decisions noted below · **Date:** 2026-11-11, third version
**Decided by:** [ADR-0010](../decisions/0010-build-phase-1-on-ray.md) (Ray for phase 1, examiner requirement), [ADR-0002](../decisions/0002-python-backend-react-frontend.md) (Python and React), [ADR-0013](../decisions/0013-ray-free-core-for-phase-2.md) (Ray-free core). Architecture: [`ray-architecture.md`](ray-architecture.md).

Everything here is free and open source. Ray is Apache-2.0.

Sections 1 to 4 describe phase 1 (due 2026-12-01). Section 5 lists what changes in phase 2 (due 2027-01-01), where Ray is removed.

---

## 1. Component map (phase 1)

```
┌─ CLIENT NODE (container, Ray node, no CPU, no relay_slot) ─┐
│  React + Vite + TS  ──WebSocket──►  FastAPI / Uvicorn      │
│  (browser on host)                       │                 │
│                          client process = Ray driver       │
│                          linkchat.core:                    │
│                           · identity & keys                │
│                           · X3DH + ratchet                 │
│                           · outbox + retry                 │
│                           · ordering, seen-set             │
│                           · hash ring, preference lists    │
│                           · SQLite ← HISTORY               │
│                          linkchat.ray_runtime:             │
│                           · RelayGateway over actor calls  │
└───────────────────────────┬────────────────────────────────┘
                            │ Ray actor calls: store / fetch / wait / ack
┌─ RELAY NODE (container, Ray node, {"relay_slot": 1}) ──────▼┐
│  hosts at most one RelayActor (relay-0 … relay-4),          │
│  placed and restarted by Ray                                │
│   · in-memory mailbox store + TTL index (linkchat.core)     │
│   · sync on start, hinted handoff, expiry loops             │
│  NO plaintext · NO disk · NO object-store use               │
└───────────────────────────┬─────────────────────────────────┘
                            │ every node joins via linkchat-head:6379
┌─ HEAD NODE (container, never killed) ──▼────────────────────┐
│  ray start --head: GCS (membership, actor directory),       │
│  dashboard, job server. No relay, no client, no messages.   │
└─────────────────────────────────────────────────────────────┘
```

## 2. Backend

| Concern | Choice | Licence | Notes |
|---|---|---|---|
| Distributed runtime | **Ray** (`ray[default]`), one pinned 2.6x release | Apache-2.0 | The `default` extra adds the dashboard, state CLI and job submission. Version pinned after the spike |
| Language | **Python 3.11 or 3.12** | PSF | Ray supports 3.10 to 3.13 |
| Relay | Async Ray actor: named, detached, `max_restarts=-1`, small `max_task_retries`, `num_cpus=0`, `resources={"relay_slot": 1}`, three concurrency groups | n/a | [ADR-0011](../decisions/0011-relays-as-ray-supervised-actors.md) |
| Calls between processes | Ray actor method calls, awaited from asyncio | n/a | |
| Discovery and liveness | Ray: cluster join, named actors, call errors | n/a | [ADR-0004](../decisions/0004-discovery-through-ray.md). No membership code of ours |
| Supervision | Ray: `max_restarts`, `max_task_retries`, memory monitor | n/a | No supervisor of ours |
| Replication | Ours: three copies before `sent`, stand-ins, sync on restart, handoff | ours | [ADR-0005](../decisions/0005-three-copies-before-sent.md) |
| Bootstrap and load scripts | Submitted with `ray job submit` | n/a | The bootstrap is idempotent |
| Metrics | Our own relay `status()` counters (records, tombstones, mailboxes, hinted records, per-loop last success), shown at `GET /api/relays`. `ray.util.metrics` was planned and not used, so the counters survive phase 2 | n/a | Counts only; never mailbox IDs |
| Cluster view | Ray dashboard and state CLI (`ray list actors`, `ray list nodes`, `ray status`) | n/a | The CLI is stable; the Python state SDK is a developer API and is not used in application code |
| Cluster authentication | **None enabled in phase 1.** Ray token authentication (`RAY_AUTH_MODE=token`) was planned; it is the default only from Ray 2.61, we run 2.60.0, and no script sets it. Isolation comes from the user-defined Docker network | n/a | A stated limit; phase 2 signs requests between nodes |
| Envelope | Fixed-size padded `bytes`, passed by value | n/a | Far below Ray's 100 KB inline limit, so it never enters the object store; to confirm in the spike |
| Payload inside the envelope | **msgpack** | Apache-2.0 | Client-side only, before encryption |
| Client HTTP/WS server | **FastAPI** + **Uvicorn**, one worker, in the driver process | MIT / BSD | No forking after Ray starts (a documented Ray anti-pattern) |
| Crypto primitives | **`cryptography`**, through the libraries below; BLAKE2b from the standard library | Apache-2.0 or BSD-3-Clause | PyNaCl is still declared but unused, a candidate for removal ([ADR-0015](../decisions/0015-how-the-cryptography-is-used.md)) |
| KDF and AEAD | HKDF-SHA-256, HMAC-SHA-256 chains, AES-256-CBC with HMAC-SHA-256, via `cryptography` | Apache-2.0 or BSD-3-Clause | The libraries' recommended recipes ([ADR-0015](../decisions/0015-how-the-cryptography-is-used.md)) |
| X3DH and Double Ratchet | **`X3DH` 1.3.0** and **`DoubleRatchet` 1.3.0** (Syndace), pinned exactly | MIT | [ADR-0009](../decisions/0009-adopt-a-cryptography-library.md), [ADR-0015](../decisions/0015-how-the-cryptography-is-used.md). Their own suites pass. `XEdDSA` ships manylinux wheels, so the image needs no native library |
| Client persistence | **SQLite** (standard-library `sqlite3`), WAL mode, on a Docker volume | PSF | Identity, sessions, outbox, seen-set, history. `aiosqlite` is declared but unused |
| Relay persistence | Actor memory: dict plus `heapq` TTL index | stdlib | No disk and no checkpoint. Durability comes from three copies |
| Packaging | **`uv`** with a committed `uv.lock` | MIT / Apache-2.0 | |
| Lint and types | **`ruff`**, **`mypy --strict`** on `linkchat.core`, and a CI check that `core` does not import Ray | MIT | |
| Tests | **`pytest`** + **`pytest-asyncio`** on `linkchat.core` with a fault-injecting fake transport; integration tests on a local Ray cluster; scripts that kill containers and processes | MIT | [`fault-tolerance.md`](fault-tolerance.md) section 8 |

## 3. Frontend

| Concern | Choice | Notes |
|---|---|---|
| Framework | React 18 + TypeScript | |
| Build | Vite | Built assets served by FastAPI from the client container |
| Transport | WebSocket to the client process | Live messages and delivery states |
| Main view | Conversations with a delivery state per message: `pending`, `sent` (three copies confirmed), `received` (in this client's history), and `not_delivered` (never confirmed before its TTL). `delivered` and `read` would need receipts, which are out of phase 1 ([ADR-0014](../decisions/0014-phase-1-scope-cuts.md)) | The states make replication visible |
| Overlay view | The five relays, their status (`READY`, `SYNCING`, unreachable as seen by this client), and which three hold the current mailbox | From the client's own call outcomes and each relay's `status`. Ray's dashboard shows nodes and where each relay runs |

## 4. Containers and orchestration

- One image, three entrypoints: head, relay node, client. Base is either `rayproject/ray:<version>-py311-cpu` or `python:3.11-slim` with `ray[default]`; decided after measuring size and start time.
- One user-defined network: `docker network create linkchat-net`. Containers find the head by its container name through Docker's DNS.
- One `docker run` per container (Compose is forbidden):
  - head: `ray start --head --port=6379 --num-cpus=0 --dashboard-host=0.0.0.0 --block`
  - relay node: `ray start --address=linkchat-head:6379 --num-cpus=1 --resources='{"relay_slot": 1}' --block`
  - client: `ray start --address=linkchat-head:6379 --num-cpus=0`, then the client program
- Bootstrap, once, from the head container: `ray job submit -- python -m linkchat.ray_runtime.bootstrap --relays 5`.
- Every container gets `--shm-size` and a small `--object-store-memory`; values from the spike.
- Published to the host: the dashboard (8265, head) and each client's web UI port. Nothing else.
- Target topology: one head, five relay nodes plus two spares, two or three clients. Whether that fits on the demonstration laptop is the first measurement of the spike.
- Scripts in `scripts/`: `up-head.sh`, `up-relay-node.sh`, `up-client.sh`, `bootstrap.sh`, `kill-nodes.sh` (takes several names, kills them in one command), `kill-relay-process.sh`, `demo.sh`.

## 5. What changes in phase 2

Revised 2026-12-25, to match the accepted decisions. The first version of this table
guessed at gossip, SWIM and signed requests; none of them was chosen.

| Concern | Phase 1 | Phase 2 | Decision |
|---|---|---|---|
| Runtime | Ray | None. One plain Python process per container | [0031](../decisions/0031-retire-the-ray-runtime.md) |
| Calls | Actor calls | asyncio TCP, length-prefixed msgpack, one request per connection | [0023](../decisions/0023-asyncio-tcp-wire-protocol.md) |
| Discovery | Ray | A fixed list of relays, the same in every process | [0021](../decisions/0021-static-relay-roster.md) |
| Liveness | Ray | Each relay probes all the others every second | [0022](../decisions/0022-all-to-all-reachability-probing.md) |
| Supervision | Ray | None. A relay that is started again comes back empty and refills from the others | [0026](../decisions/0026-no-relay-supervisor-boot-epochs.md) |
| Placement | Rendezvous hashing over five names | The same over seven, on the first three relays that can be reached | [0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md) |
| Replication rule | Three copies, no majority | The same, and relays copy what is missing to one another | [0020](../decisions/0020-ap-sloppy-quorum-under-partitions.md), [0024](../decisions/0024-repair-converges-to-the-target-set.md) |
| Authentication between nodes | None | TLS certificates | [0027](../decisions/0027-mutual-tls-between-relays.md) |
| Observability | Ray dashboard, CLI, metrics | JSON logs, each relay's `status`, and `inspect` | [0028](../decisions/0028-structured-logs-and-inspection.md) |
| Containers | Head, relay nodes, clients | Seven relays and the clients; no head | [0025](../decisions/0025-seven-relays-and-read-every-reachable-relay.md) |
| Unchanged | | Python, FastAPI, React, SQLite, the crypto libraries, msgpack, `uv`, `ruff`, `mypy`, `pytest`, and the split that keeps `linkchat.core` free of Ray and sockets | [0013](../decisions/0013-ray-free-core-for-phase-2.md) |

The earlier estimates for bare Python containers (40 to 70 MB of memory each) apply again in phase 2 and do not apply to Ray nodes in phase 1.

## 6. Open items

1. The spike list in [`../research/07-ray.md`](../research/07-ray.md) section 12.
2. ~~Which cryptography library~~: settled, see [ADR-0015](../decisions/0015-how-the-cryptography-is-used.md).
3. ~~Licences~~: confirmed from the installed licence files, listed in ADR-0015.
4. ~~Remove PyNaCl and `aiosqlite` from `pyproject.toml`~~: removed in phase 2, step S1.

## Sources

- Ray documentation as cited in [`../research/07-ray.md`](../research/07-ray.md).
- [python-x3dh on PyPI](https://libraries.io/pypi/X3DH) · [DoubleRatchet on PyPI](https://pypi.org/project/DoubleRatchet/0.3.1/) · [ratchetkit](https://github.com/parsapoorsh/ratchetkit) · [python-axolotl](https://tgalal.com/publications/python-axolotl/)
