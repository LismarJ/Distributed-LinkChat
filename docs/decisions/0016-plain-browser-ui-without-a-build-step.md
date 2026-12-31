# ADR-0016: The phase 1 browser UI ships without a build step

**Replaced by [ADR-0017](0017-react-ui-with-a-committed-build.md).**
**Applied to:** phase 1 · **Relates to:** [ADR-0002](0002-python-backend-react-frontend.md), [ADR-0014](0014-phase-1-scope-cuts.md)

## Context

[ADR-0002](0002-python-backend-react-frontend.md) chose "React + Vite + TypeScript for the client UI, served by the client node and opened in the examiner's host browser". That decision was about the language and the stack, not about how the frontend is built. Three things count against a build step:

1. **There is no Node toolchain anywhere in the project.** No `package.json`, no lockfile, and nothing in the `Dockerfile`, which is a single `python:3.12-slim` stage. Adding React + Vite means a second toolchain, a second lockfile, a Node build stage in the image, and `npm install` reaching the network during `docker build`.
2. **The image must not need the network at runtime.** ADR-0002 asks for "no network access at container runtime beyond the overlay itself". Pulling React from a CDN in the browser would break that.
3. **The UI is small, and what it must show is fixed.** Four things: the identity and contact invitation, a conversation with a per-message delivery state, a composer, and the small overlay view of five relays ([ADR-0014](0014-phase-1-scope-cuts.md)). There is no routing, no shared client-side state worth a store, and no component tree deeper than two levels.

## Decision

**The phase 1 UI is a single directory of static files — `index.html`, `app.css`, `app.js` — served by the client's own FastAPI process from inside the Python package, with no build step, no framework and no third-party asset.** It is plain DOM against the client's HTTP and WebSocket API.

ADR-0002 otherwise stands: Python with `asyncio` for both node types, and the UI still served by the client node and opened in the examiner's host browser.

This is not an argument against React for a chat UI in general. It is an argument against a build toolchain for a view this small.

## What this gains

- **One toolchain and one lockfile.** `uv` already gives deterministic installs; nothing else is introduced.
- **The demonstration cannot fail on the network or on a build.** The assets are in the image, served from the package directory. There is no `npm install` in `docker build` and no CDN fetch in the browser, which removes two failure modes.
- **The image stays small.** There is no Node build stage in it.
- **It is reviewable.** Three files, roughly 600 lines in total, that a reader can follow in one sitting.

## What this costs

- **No component model.** Rendering is `replaceChildren()` over a fresh node list on every change. That is fine at this size and would become unpleasant past a few more views; it is a real ceiling, just one phase 1 does not reach.
- **No TypeScript on the frontend.** The backend keeps `mypy --strict`; the UI has no static checking at all. Mitigated by keeping it small, keeping all authority in the API, and holding no derived state in the browser: every change refetches, so the worst a bug there can do is show something stale, never commit something wrong.
- **No frontend test framework.** Covered instead from the Python side: `tests/test_client_api.py` asserts the page and both assets are served, that no `http(s)://` or CDN reference appears in them, and that every API route still wins over the static mount at `/`.

## Consequences

- `src/linkchat/client_app/static/` is part of the Python package, so `pip install .` ships the UI and the container needs nothing further.
- The static mount is registered **last**, after every route, because it is mounted at `/` with `html=True` and would otherwise shadow the API. A test pins that ordering, since it is the kind of thing a later edit breaks silently.
- The overlay view polls `GET /relays` every two seconds. A relay dying is not a conversation event, so it does not arrive on the WebSocket; polling every two seconds shows it.
