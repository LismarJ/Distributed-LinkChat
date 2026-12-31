<!-- Generated: 2026-12-30 (a1b1959) | Files scanned: pyproject, package.json, Dockerfile, ci.yml, scripts | Token estimate: ~550 -->

# Dependencies

No external services at runtime: no database server, broker or cloud API.
Docker only carries packets (ADR-0021).

## Python (`pyproject.toml`, locked in `uv.lock`)

```
msgpack              wire bodies, payload, bundle
fastapi              client API (with pydantic, starlette)
uvicorn[standard]    client server (brings websockets)
cryptography         TLS certificates (native/tls.py, scripts)
X3DH 1.3.0           key agreement  } pinned exactly (ADR-0009),
DoubleRatchet 1.3.0  ratchet        } used in core/crypto/
XEdDSA 1.2.0         signatures     }
dev: pytest, pytest-asyncio, httpx, ruff, mypy
```

## JavaScript (`frontend/package.json`)

react, react-dom 18.3.1; vite 5, typescript 5.6 (dev only, not in the image).

## Build and CI

```
Dockerfile                python:3.12-slim, non-root, uv sync --frozen
scripts/build.sh          image linkchat:native
.github/workflows/ci.yml  ruff, ruff format, mypy, pytest
scripts/check.sh          same checks locally
```

## Docker testbed (`scripts/native/`)

```
env.sh        names, ports, subnet 10.77, roster
up/down/status.sh        whole system: 7 relays + 2 clients
up-relay/up-client.sh    single nodes (client UI :8100+, localhost only)
net-up.sh     two networks
certs.sh/.py  TLS certificates -> certs/ (git-ignored)
kill-nodes/kill-process.sh  crash faults
partition/heal.sh           fault file in data/faults, or move network
scenario.sh, scenarios.py, testbed.py   end-to-end fault scenarios (:8200+)
stranger.py, broken_repair.py           adversary and failure fixtures
```

## Other scripts

```
scripts/dev_ui.py    UI development on fake relays
scripts/workload.py  latency through the client API
```
