# Distributed-LinkChat

An educational distributed-systems project: a secure, decentralized messenger.
Course project P08, *Mensajería segura descentralizada*, Sistemas Distribuidos
2026, Universidad de La Habana, Facultad de Matemática y Computación.

Messages reach people whose device is switched off, and no part of the system
is allowed to become a permanent store of anyone's conversations. Those two
requirements pull against each other, and the whole design is an answer to
that tension.

## State

The examiners grade three phases. Phase 1 (15%) is due **2026-12-01** and is
built on Ray. Phase 2 (50%) removes Ray entirely; its architecture report is
due **2027-01-01**. Phase 3 (35%) is the fault campaign, the Ray/native
comparison and the individual oral defence. Every phase is in Python, with the
examiners' permission ([ADR-0019](docs/decisions/0019-python-for-every-phase.md)).

Phase 1 is implemented and verified on real containers: encryption, ordering,
local history, replicated writes, sync-on-restart, hinted handoff, the browser
UI, and the fault-injection scenarios. `scripts/check.sh` is green (507
passed, 20 skipped — the skips need `fork`/`SIGKILL` and run on Linux CI and
in the containers). `scripts/scenario.sh all` passes 7 for 7 against real
Docker containers, including every two-simultaneous-failure case the
examiners added and a full wipe of every relay with both clients keeping
their history; the latest run, on a fresh build of `main`, is committed at
[`docs/experiments/runs/2026-11-28-scenario-all.log`](docs/experiments/runs/2026-11-28-scenario-all.log).
The readiness audit for the submission is
[`docs/planning/methodology-compliance.md`](docs/planning/methodology-compliance.md) §0. See
[`docs/guides/2026-11-25-review-and-durability-fixes.md`](docs/guides/2026-11-25-review-and-durability-fixes.md)
for the measured recovery times and
[`docs/planning/phase-1-work-plan.md`](docs/planning/phase-1-work-plan.md)
for what is still open before the 2026-12-01 delivery (rehearsal, the written
deliverable, and two small decisions — no implementation work remains).

## Read first

| | |
|---|---|
| [`docs/README.md`](docs/README.md) | Index of everything |
| [`docs/planning/phase-1-work-plan.md`](docs/planning/phase-1-work-plan.md) | What to do next, who does it, and the gates |
| [`docs/design/ray-architecture.md`](docs/design/ray-architecture.md) | The phase 1 design |
| [`docs/design/fault-tolerance.md`](docs/design/fault-tolerance.md) | Failures, edge cases, and what each decision costs |
| [`docs/planning/methodology-compliance.md`](docs/planning/methodology-compliance.md) | How this project measures up against the examiners' methodology, and what is still missing |

The design in one line: **Ray keeps the relays alive; we keep the data alive.**

## Layout

```
src/linkchat/core/         all application logic. Never imports Ray (ADR-0013)
  ports.py                 the frozen boundary: RelayGateway, RelayDirectory,
                           RelayPeers, Clock, and the errors that cross it
  mailbox.py               the in-memory store: TTL, tombstones, quotas
  ring.py                  rendezvous hashing: which relays hold a mailbox
  repair.py                sync on restart (R6) and hinted handoff (R7)
  replication.py           three-copy send with stand-ins (R5)
  envelope.py              fixed-size padding, content-hash identifiers
  payload.py               what is inside an envelope: clock, predecessor, text
  constants.py             five relays, three copies, and why
  client/                  outbox, ordering, SQLite history, the overlay view
  crypto/                  X3DH and the Double Ratchet (ADR-0009, ADR-0015)
src/linkchat/ray_runtime/  the Ray implementation of those ports. Phase 2 deletes it
src/linkchat/client_app/   FastAPI, the WebSocket, and the built browser UI
                           under static/ (committed — ADR-0017)
frontend/              React + TypeScript + Vite source for that UI.
                       `npm run build` writes into client_app/static/
spike/                 the Ray behaviour the design assumed, now measured
scripts/               one shell script per operation. No Docker Compose
tests/                 including the check that core stays Ray-free
docs/                  research, design, decisions, planning, reports,
                       guides, experiments
ai_use.yml             the AI-assisted engineering disclosure the methodology
                       requires of every assessed repository
```

## Getting set up

The system Python on the development machines is 3.14, and **Ray does not
support it**. The virtual environment has to be 3.12:

```bash
uv venv --python 3.12
uv sync --extra dev
scripts/check.sh          # ruff, mypy, pytest
```

## Running a cluster

Every container is started on its own, by the course rule that forbids Docker
Compose. On a user-defined network, containers find each other by name through
Docker's own DNS, so the head's container name is the only address configured
anywhere.

The whole thing in one command, waiting at each step rather than guessing:

```bash
scripts/up.sh                      # network, image, head, 7 relay nodes, 2 clients
scripts/up.sh --build              # rebuild the image first
scripts/status.sh                  # what Ray thinks is alive
```

Or the individual steps `up.sh` runs, useful when something needs to come up
on its own:

```bash
scripts/net-up.sh                  # create the network
scripts/build.sh                   # one image, three roles
scripts/up-head.sh                 # the cluster directory, never killed
scripts/up-relay-node.sh           # seven nodes: five for relays, two spare
scripts/up-client.sh 0 1           # two users
scripts/bootstrap.sh               # create the five relay actors
```

Nodes may start in any order, before or after the head.

To break things on purpose, which is the point — a scripted run of the
delivery checklist's two-simultaneous-failure demonstration:

```bash
scripts/scenario.sh --list                 # the seven scenarios
scripts/scenario.sh two-nodes               # one of them
scripts/scenario.sh all                     # all seven, with a pass/fail summary
```

Or by hand:

```bash
scripts/kill-nodes.sh linkchat-relay-1 linkchat-relay-3   # two at once
scripts/kill-relay-process.sh linkchat-relay-0            # process, not node
scripts/down.sh
```

## Configuration

Every deployment value is an environment variable with a default, so the
topology changes without editing a script.

<!-- AUTO-GENERATED: from scripts/env.sh, scripts/up.sh, scripts/scenario.sh,
     scripts/kill-relay-process.sh, docker/entrypoint.sh and
     src/linkchat/client_app/__main__.py. Regenerate with /update-docs. -->
| Variable | Default | Read by | Purpose |
|---|---|---|---|
| `LINKCHAT_IMAGE` | `linkchat:dev` | every script (`env.sh`) | Image all three roles run |
| `LINKCHAT_NETWORK` | `linkchat-net` | every script | User-defined Docker network; containers find each other by name |
| `LINKCHAT_HEAD_NAME` | `linkchat-head` | every script | Head container name, the only address configured anywhere |
| `LINKCHAT_RELAY_PREFIX` | `linkchat-relay` | every script | Relay node container names, `-0` upwards |
| `LINKCHAT_CLIENT_PREFIX` | `linkchat-client` | every script | Client container names, `-0` upwards |
| `LINKCHAT_RELAY_NODES` | `7` | every script | Relay node containers: five for relays, two spare for Ray's re-placement |
| `LINKCHAT_DASHBOARD_PORT` | `8265` | every script | Ray dashboard on the host |
| `LINKCHAT_CLIENT_BASE_PORT` | `8100` | every script | Client *i*'s UI is on this port plus *i* |
| `LINKCHAT_SHM_SIZE` | `1g` | every script | `--shm-size` per container, for Ray's object store |
| `LINKCHAT_OBJECT_STORE_MEMORY` | `134217728` | every script | Ray object store size per node, in bytes |
| `LINKCHAT_CLIENTS` | `2` | `up.sh` | Client containers to start |
| `LINKCHAT_HEAD_TIMEOUT_S` | `120` | `up.sh` | Wait for the head to answer |
| `LINKCHAT_NODE_TIMEOUT_S` | `120` | `up.sh` | Wait for every node to join |
| `LINKCHAT_RELAY_TIMEOUT_S` | `180` | `up.sh` | Wait for all five relays to be `READY` |
| `LINKCHAT_CLIENT_TIMEOUT_S` | `120` | `up.sh` | Wait for each client's API |
| `LINKCHAT_POLL_INTERVAL_S` | `2` | `up.sh` | Polling interval for those waits |
| `LINKCHAT_SENDER_INDEX` | `0` | `scenario.sh` | Which client sends in a scenario |
| `LINKCHAT_RECIPIENT_INDEX` | `1` | `scenario.sh` | Which client receives |
| `LINKCHAT_DELIVER_TIMEOUT_S` | `90` | `scenario.sh` | Wait for delivery before a scenario fails |
| `LINKCHAT_HEAL_TIMEOUT_S` | `150` | `scenario.sh` | Wait for every relay to be `READY` again |
| `LINKCHAT_ACTOR_PATTERN` | `ray::RelayActor` | `scenario.sh`, `kill-relay-process.sh` | Process name matched when killing a relay's worker |
| `LINKCHAT_HEAD_HOST` | `linkchat-head` | `docker/entrypoint.sh` | Head address a node joins |
| `LINKCHAT_HEAD_PORT` | `6379` | `docker/entrypoint.sh` | Head GCS port |
| `LINKCHAT_DATA_DIR` | `data` | client process | Client's SQLite history directory (a Docker volume in containers) |
| `LINKCHAT_PORT` | `8000` | client process | Client's HTTP port inside its container |
<!-- END AUTO-GENERATED -->

For UI work without Ray or Docker, `python scripts/dev_ui.py` runs several
real clients over in-process fake relays (`--clients alice,bob`, `--port`,
`--ttl`); see its docstring.

## The spike, and what it answered

The design rested on Ray behaviour taken from its documentation and not
observed firsthand: whether a lost relay actor restarts on another node with a
free slot, how long that takes, what a caller sees meanwhile, and how many Ray
nodes fit on one laptop. [`spike/README.md`](spike/README.md) has the
procedure, and [`docs/research/07-ray.md`](docs/research/07-ray.md) section 12
has the measured answers: yes, a killed relay container's actor is re-placed
onto a spare node (~31s); a killed worker process restarts on the same node
(~1.3s); the design's load-bearing assumption held, and ADR-0011 stands.

```bash
scripts/spike.sh
```

## Licence and dependencies

Everything used here is free and open source, as the project requires. Ray is
Apache-2.0. The stack is listed with licences in
[`docs/design/technology-stack.md`](docs/design/technology-stack.md).
