# The `ray-prototype` branch

## What it is for

Phase 1 of LinkChat runs on Ray. Later phases replace Ray with our own
networking code and delete it from `main`. This branch keeps a copy of phase 1
that we can run, compare against and experiment on.

It starts at the tag `phase-1-submission` (commit `3887ae9`), which is phase 1
exactly as submitted on 1 December 2026. The tag does not move. Experiments are
committed on this branch.

## What changed compared with the tag

- `uv.lock`: added (it is ignored by `.gitignore`, so it was forced in). It
  records the exact version of every Python package. It was generated on
  24 November 2026, and the dependencies did not change before the submission.
- `pyproject.toml`: Ray is pinned to `2.60.0`. Before, any version from 2.60 up
  to 3 was accepted, so a later install could behave differently.

No source code changed.

## How to run it

In a separate folder, so it does not disturb your work on other branches:

```bash
git fetch
git worktree add ../linkchat-phase1 ray-prototype
cd ../linkchat-phase1
uv venv --python 3.12
uv sync --frozen --extra dev
uv run --frozen pytest
```

Result on Windows on 25 December 2026: 507 passed, 20 skipped. The skipped tests
kill a process with `os.fork` and `SIGKILL`, which Windows does not have; CI runs
them on Linux.

## What is not checked yet

- The Docker image and the Ray cluster (`scripts/build.sh`, `scripts/up.sh`).
  The machine used here has no Docker.
- The `Dockerfile` installs with `pip` and does **not** read `uv.lock`. Ray is
  pinned through `pyproject.toml`, but other packages may be newer in a rebuilt
  image. After a successful build, keep the image with `docker save`.

## Known differences from `main`

Fixes made after the submission (relay expiry and handoff reporting, long
backlogs, forged copies, oversized prekey bundles) are not here. That is
intended: this is the system as submitted. Keep it in mind when comparing
measurements.
