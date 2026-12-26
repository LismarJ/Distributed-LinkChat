# Distributed-LinkChat

An educational distributed-systems project: a secure, decentralized messenger.
Course project P08, *Mensajería segura descentralizada*, Sistemas Distribuidos
2026, Universidad de La Habana, Facultad de Matemática y Computación.

Messages reach people whose device is switched off, and no part of the system
is allowed to become a permanent store of anyone's conversations. Those two
requirements pull against each other, and the whole design is an answer to
that tension.

## State

The examiners grade three phases. Phase 1 (15%) was submitted on 2026-12-01 and
was built on Ray. Phase 2 (50%) removes Ray entirely; its architecture report is
due **2027-01-01**. Phase 3 (35%) is the fault campaign, the Ray/native
comparison and the individual oral defence. Every phase is in Python, with the
examiners' permission ([ADR-0019](docs/decisions/0019-python-for-every-phase.md)).

**Phase 2 is being built.** The Ray runtime has been removed. A relay now runs on
our own runtime (`python -m linkchat.native relay`, configured as in the
[interface freeze](docs/design/phase-2-interface-freeze.md), section 6), but the
client is not wired to it yet. What is done and what is next is in
[`docs/planning/phase-2-blueprint.md`](docs/planning/phase-2-blueprint.md).

To run phase 1 as submitted, use the `ray-prototype` branch or the
`phase-1-submission` tag.

## Layout

```
src/linkchat/core/         all application logic. No sockets, no Ray (ADR-0013)
  ports.py                 the boundary: RelayGateway, RelayDirectory,
                           RelayPeers, Clock, and the errors that cross it
  client/                  outbox, ordering, SQLite history, the overlay view
  crypto/                  X3DH and the Double Ratchet (ADR-0009, ADR-0015)
src/linkchat/native/       our own runtime: wire format, transport, server, and
                           the relay with its probes and logs
src/linkchat/client_app/   FastAPI, the WebSocket, and the built browser UI
                           under static/ (committed: ADR-0017)
frontend/                  React + TypeScript + Vite source for that UI.
                           `npm run build` writes into client_app/static/
scripts/                   check.sh, the image build, and dev_ui.py
docs/                      research, design, decisions, planning, reports,
                           guides, experiments
ai_use.yml                 the AI-assisted engineering disclosure
```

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
