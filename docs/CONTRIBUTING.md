# Contributing

How to set up the project, check a change and submit it. The steps in which
phase 2 was built are in the [blueprint](planning/phase-2-blueprint.md).

## Set up

You need [uv](https://docs.astral.sh/uv/) and Python 3.11, 3.12 or 3.13 (CI uses 3.12).
Node.js is needed only to change the browser UI, and Docker only for the image.

```bash
uv venv --python 3.12
uv sync --extra dev
scripts/check.sh
```

On Windows, run the `.sh` scripts from Git Bash.

## Commands

<!-- Keep in step with scripts/, frontend/package.json and the __main__ modules -->

| Command | What it does |
|---|---|
| `scripts/check.sh` | Everything CI checks: `ruff check`, `ruff format --check`, `mypy`, `pytest` |
| `uv run ruff format .` | Formats the code |
| `uv run pytest tests/test_ring.py -k <word>` | Runs one test file, or the tests in it whose name contains a word |
| `uv run python scripts/dev_ui.py` | Several real clients on fake relays, in one process. Options: `--clients`, `--port`, `--data-dir`, `--ttl`, `--hold`, `--friends`, `--verbose` |
| `uv run python -m linkchat.native relay` | One relay. It needs at least `LINKCHAT_NODE_NAME` |
| `uv run python -m linkchat.native inspect` | The state of every relay in `LINKCHAT_RELAYS` |
| `uv run python -m linkchat.client_app` | The client. Its page is on port 8000 |
| `scripts/build.sh` | Builds the Docker image of the relays and the clients |
| `scripts/native/up.sh` | Starts seven relays and two clients in Docker, and waits until they are ready |
| `scripts/native/certs.sh` | Makes the certificates of the relays, in `certs/`, if they are missing. `up.sh` runs it |
| `scripts/native/status.sh` | Shows the state of every relay. With a number, as that relay sees it |
| `scripts/native/up-relay.sh` | Starts the seven relays in Docker, or only those listed |
| `scripts/native/up-client.sh 0 1` | Starts clients 0 and 1 in Docker, on http://localhost:8100 and 8101 |
| `scripts/native/partition.sh 0 1 linkchat-client-1` | Splits the network: those nodes on one side, the others on the other. `--network` does it with Docker networks |
| `scripts/native/heal.sh` | Ends every partition and injected fault |
| `scripts/native/kill-nodes.sh 1 3` | Kills containers at the same time: relays by number, or any by name |
| `scripts/native/kill-process.sh 1 3` | The same, but kills only the program in each one |
| `scripts/native/scenario.sh two-nodes` | Breaks a system of its own and checks that nothing was lost. `all` runs every scenario, and no name lists them. Each run leaves its log in `docs/experiments/runs/` |
| `uv run python scripts/workload.py URL URL` | Measures how long messages take between clients that are running. Options: `--messages`, `--rate` |
| `scripts/native/down.sh` | Removes those containers. The clients keep their data |
| `npm run dev` (in `frontend/`) | The UI with live reload. It needs a client to talk to, such as `dev_ui.py` |
| `npm run typecheck` (in `frontend/`) | Checks the types of the UI |
| `npm run build` (in `frontend/`) | Checks the types and writes the UI into `src/linkchat/client_app/static/` |

The environment variables of a relay and a client are in the
[interface freeze](design/phase-2-interface-freeze.md), section 6.1. Two more are only for
development, and both are optional:

| Variable | Read by | Default |
|---|---|---|
| `LINKCHAT_API_PORT` | `npm run dev`: the port of the client it talks to | `8000` |
| `LINKCHAT_IMAGE` | `scripts/build.sh` and `scripts/native/`: the name of the image | `linkchat:native` |

## Tests

Write the test first and watch it fail. A test that has never failed may not be checking
anything.

- **Time:** use `FakeClock` from `tests/fakes/clock.py`. It moves only when the test moves it, so
  a test of a seven-day expiry takes no time.
- **Relays:** use `FakeCluster` from `tests/fakes/transport.py`. It runs seven real relays, and
  only the network between them is fake. A test can kill or restart any relay, split the
  network, or delay and drop calls.
- **Real connections:** the `tests/test_native_*.py` files test our own runtime, most of them
  over real sockets on this computer.

On Windows, `test_an_answer_nobody_takes_does_not_keep_its_place` always fails, and not because
of your change ([known problems](KNOWN-ISSUES.md), K8). It passes in CI, which runs Linux.

## Rules for the code

- `ruff` formats the code, with lines of up to 90 characters. `mypy` is strict.
- `src/linkchat/core/` opens no socket and never imports Ray
  ([ADR-0013](decisions/0013-ray-free-core-for-phase-2.md)). A test checks the imports.
- `core/client/` may import `core/crypto/`, and never the other way round. A relay loads no code of
  the client, and a client loads none that only relays use
  ([ADR-0036](decisions/0036-the-client-uses-the-cryptography.md)). `tests/test_import_boundaries.py`
  checks it.
- Do not write cryptography. It comes from the libraries in `pyproject.toml`
  ([ADR-0009](decisions/0009-adopt-a-cryptography-library.md)).
- Never write a mailbox id, a user id or the content of a message to a log
  ([ADR-0028](decisions/0028-structured-logs-and-inspection.md)).
- After changing the UI, run `npm run build` and commit the result
  ([ADR-0017](decisions/0017-react-ui-with-a-committed-build.md)).

## Before you open a pull request

- [ ] The branch is named `feat/p2-<step>-<slug>`, for example `feat/p2-s3-relay-node`.
- [ ] Commit messages start with a type: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`,
      `chore:`, `perf:` or `ci:`.
- [ ] `scripts/check.sh` passes, apart from the test above.
- [ ] New behaviour has a test.
- [ ] If you changed an interface that both developers use, you followed section 10 of the
      [interface freeze](design/phase-2-interface-freeze.md).
- [ ] If you found a problem and did not fix it, or fixed one, the
      [known problems](KNOWN-ISSUES.md) say so.
- [ ] New documents have a line in the [index](README.md), and decisions have an ADR.
- [ ] The other developer reviews it.
