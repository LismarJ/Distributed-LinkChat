# Distributed-LinkChat

An educational distributed-systems project: a secure, decentralized messenger.
Course project P08, *Mensajería segura descentralizada*, Sistemas Distribuidos
2026, Universidad de La Habana, Facultad de Matemática y Computación.

Messages reach people whose device is switched off, and no part of the system
is allowed to become a permanent store of anyone's conversations. Those two
requirements pull against each other, and the whole design is an answer to
that tension.

## State

**The architecture report of phase 2, the current submission, is
[Report 4](docs/reports/Report4-Phase-2-Architecture-Report.md).** The other documents are
in the [index](docs/README.md).

The examiners grade three phases. Phase 1 (15%) was submitted on 2026-12-01 and
was built on Ray. Phase 2 (50%) removes Ray entirely; its architecture report is
due **2027-01-01**. Phase 3 (35%) is the fault campaign, the Ray/native
comparison and the individual oral defence. Every phase is in Python, for
the reason in [ADR-0019](docs/decisions/0019-python-for-every-phase.md).

**Phase 2 is built.** The Ray
runtime has been removed. The relays and the clients run on our own runtime,
talk over TLS, and users can chat over it from the browser: see
[Running it](#running-it). The 23 container scenarios passed in four
complete runs ([logs](docs/experiments/runs/)). The measurements and the
comparison with Ray belong to phase 3. The known
problems are in [`docs/KNOWN-ISSUES.md`](docs/KNOWN-ISSUES.md), and the steps
in [`docs/planning/phase-2-blueprint.md`](docs/planning/phase-2-blueprint.md).

To run phase 1 as submitted, use the `ray-prototype` branch or the
`phase-1-submission` tag.

## Layout

```
src/linkchat/core/         all application logic. No sockets, no Ray (ADR-0013)
  ports.py                 the boundary: RelayGateway, RelayDirectory,
                           RelayPeers, Clock, and the errors that cross it
  client/                  outbox, ordering, SQLite history, the overlay view
  crypto/                  X3DH and the Double Ratchet (ADR-0009, ADR-0015).
                           Never imports client/ (ADR-0036)
src/linkchat/native/       our own runtime: wire format, TLS, transport, server,
                           the relay with its probes and logs, and how a client
                           reaches the relays
src/linkchat/client_app/   FastAPI, the WebSocket, and the built browser UI
                           under static/ (committed: ADR-0017)
frontend/                  React + TypeScript + Vite source for that UI.
                           `npm run build` writes into client_app/static/
scripts/                   check.sh, the image build, and dev_ui.py
  native/                  start, inspect, break and stop the system in Docker
docs/                      research, design, decisions, planning, reports,
                           guides, experiments
ai_use.yml                 the AI-assisted engineering disclosure
```

## Running it

You need Docker, and [uv](https://docs.astral.sh/uv/) to make the certificates of the relays.
On Windows, run the scripts from Git Bash.

```bash
scripts/build.sh              # the image. Again after every change in the code
scripts/native/up.sh          # seven relays and two clients
```

The first time, `up.sh` makes a key and a certificate for each relay, in `certs/`. Git
ignores that folder: whoever has its keys can pass for a relay. `up.sh` ends when all of
them are ready. The two users are on http://localhost:8100
and http://localhost:8101. To start a chat, copy the invite that one page shows and add
it in the other.

```bash
scripts/native/status.sh            # what each relay sees and holds
scripts/native/kill-nodes.sh 1 3    # kill two relays at once, and keep chatting
scripts/native/up.sh                # bring back what is missing
scripts/native/down.sh              # stop everything. The clients keep their data
```

To break it on purpose, and check that no message was lost:

```bash
scripts/native/scenario.sh            # list the scenarios
scripts/native/scenario.sh two-nodes  # run one of them
scripts/native/scenario.sh all        # run them all
```

Each scenario starts a system of its own, and removes it at the end. The one that you
started with `up.sh` is not touched.

The settings of a relay and a client are in the
[interface freeze](docs/design/phase-2-interface-freeze.md), section 6.1.

## Getting set up

```bash
uv venv --python 3.12
uv sync --extra dev
scripts/check.sh          # ruff, mypy, pytest
```

All the commands, the tests and the rules for a change are in
[`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md).

For UI work, `python scripts/dev_ui.py` runs several real clients over in-process
fake relays (`--clients alice,bob`, `--port`, `--ttl`); see its docstring.

## Licence and dependencies

Everything used here is free and open source, as the project requires. The stack
is listed with licences in
[`docs/design/technology-stack.md`](docs/design/technology-stack.md).
