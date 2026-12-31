# ADR-0002 — Python backend, React frontend

**Amended:** Python and React stand in both phases. Phase 1 runs on Ray, which the examiners require together with Python ([ADR-0010](0010-build-phase-1-on-ray.md)); a Ray node is heavier than a bare Python process, so the memory figures below describe phase 2 and not phase 1. The reason to keep Python in phase 2 is in [ADR-0019](0019-python-for-every-phase.md).

## Context

[ADR-0001](0001-two-tier-relay-overlay-architecture.md) commits us to two node types — relay nodes and client nodes — both shipped as Docker containers, orchestrated by shell scripts (Compose is forbidden), and subject to deliberate churn during the defense.

The comparative study in [`../design/architecture-options.md`](../design/architecture-options.md) §9.1 evaluated Go, TypeScript/Node, Rust, Elixir/OTP and Python. It recommended Go on container size and startup, and rated Python a "fair" fit with medium risk.

The team chose **Python for the backend with a React frontend**, on team familiarity and development velocity. That trade is reasonable: the content of this project is the distributed-systems design, and familiar ground leaves the time for exactly that work. This ADR records the decision and the concrete mitigations for the risks the study flagged.

## Decision

- **Both node types in Python 3.12+**, `asyncio` throughout. No threads for I/O, no multiprocessing.
- **React + Vite + TypeScript** for the client UI, served by the client node and opened in the examiner's host browser.
- Full component-level stack in [`../design/technology-stack.md`](../design/technology-stack.md).

## The flagged risks, and what we actually do about them

**1. "Python containers are large (~150 MB) and twenty of them won't fit on a laptop."**

Partly a misreading, and worth getting right because it affects our test topology. Image size is paid **once per image**, not per container — twenty containers from the same image share the same read-only layers on disk. What is paid per container is resident memory, roughly **40–70 MB** for an `asyncio` Python process. Twenty containers is therefore on the order of 1–1.4 GB of RAM, which is fine on a development laptop.

What image size does cost is **build and pull time**, which we feel on every iteration. Mitigations: `python:3.12-slim` as the base, dependencies installed in their own layer so that editing our code does not reinstall them, and `.dockerignore` discipline.

Phase 1 carries Ray, and Ray decides the size of its image: with its `[default]` extra it is about 237 MB unpacked on its own. Measured, the phase 1 image is about 185 MB compressed (what is pulled) and the installed packages about 390 MB unpacked, of which our own code, browser UI included, is under 2 MB. The `Dockerfile` is one stage and installs with `pip`. We do not trim Ray, because size affects only build and pull time, and removing parts of it by hand risks breaking it. Phase 2 removes Ray, and with it most of the image.

**2. "The GIL will bottleneck the crypto."**

Largely not true for our workload. The expensive operations (X25519, Ed25519, AES-CBC, HMAC, BLAKE2b) run inside C and Rust extensions, not in Python code. Our message rates are measured in tens per second, not tens of thousands. A hot spot would be moved into a thread executor; it would not be a reason to change language.

**3. "Startup time."**

A Python process starts in roughly 100–300 ms including imports. The demo involves killing and restarting containers, so this is visible but acceptable. Mitigation: keep module-level imports lean in the relay, and make the readiness signal explicit, so the scripts wait on readiness and not on a sleep.

**4. Determinism.**

`uv` with a committed `uv.lock`, pinned base image digests, and no network access at container runtime beyond the overlay itself.

## Consequences

**Positive**

- Highest team velocity, which is the scarcest resource.
- `asyncio` is a good fit for the actual workload: many idle connections, periodic timers, occasional bursts.
- Excellent libraries for every component we need, all free and open source (see [`../design/technology-stack.md`](../design/technology-stack.md)).
- Readable code: anyone can follow the repair loop and the three-copy write on screen.

**Negative**

- Larger images and slower iteration than Go or Rust. Accepted, mitigated above.
- We lose `vodozemac` (the Apache-2.0 Rust Double Ratchet) as a drop-in, since it is Rust. The Python option is the Syndace family, `X3DH` plus `DoubleRatchet`. We adopt it and do not implement the protocol ourselves ([ADR-0009](0009-adopt-a-cryptography-library.md)).
- Type safety depends on discipline rather than the compiler. Mitigation: `mypy --strict` on the protocol and state-machine modules, where a type error becomes a correctness bug, and `ruff` in CI.

## The other languages we weighed

- **Go.** The strongest alternative. Goroutines fit a relay well, a static binary of about 15 MB starts at once, and the compiler enforces the types that Python only gets from `mypy --strict`. It lost on familiarity ("Medium" against "High") and because the language does not decide what this project is about: placement, replication, repair, ordering and expiry come from the protocol design and not from the implementation language.
- **Rust and Elixir.** Both fit the problem (Rust for `vodozemac`, Elixir for its supervision trees), and the team has little experience with either. Option C already carries a high implementation risk, and an unfamiliar language on top of it is a second one.
- **TypeScript on Node.** Familiar, but nothing in it favours this problem. Its ready-made Double Ratchet library is GPL-3.0, and its single-threaded event loop has the same limits as `asyncio`.
- **Go for the relays and Python for the clients.** Relays touch no plaintext and no session cryptography, so Go would fit them. It means a second toolchain, a second test runner and a second CI path for two developers, in a project that already has two kinds of node.
