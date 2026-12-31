<!-- Generated: 2026-12-30 (a1b1959) | Files scanned: 56 src+scripts .py, 15 frontend | Token estimate: ~650 -->

# Architecture

Decentralized E2E-encrypted messaging. Python 3.11-3.13, one image, two roles.
No Ray (ADR-0031), no coordinator, no leader, no relay disk.

```
browser --HTTP+WS /api--> client process (1 per user; SQLite = only permanent copy)
                             | framed msgpack over TCP (TLS)
                             v
              7 relays (in memory) <--probe/pull/digest/push (mTLS)--> each other
```

TLS is on when `LINKCHAT_CERTS_DIR` is set (the testbed sets it); else plain TCP.

## Layers (`src/linkchat/`)

```
client_app/  HTTP/WS API, client entry point, built UI
native/      sockets, TLS, wire, relay process, settings, faults, logs
core/        rules; reaches outside only through core/ports.py
  client/    history, outbox, receiver, ordering
  crypto/    X3DH, Double Ratchet, signed acks
```

Enforced by `tests/test_import_boundaries.py`:
- `core` imports neither `native` nor `client_app`
- `core/crypto` does not import `core/client`
- in `native`, only `settings.py` imports `core.client`
- a relay process loads no client code, and the reverse

## Entry points

```
python -m linkchat.native relay                     native/__main__.py
python -m linkchat.native inspect [--json] [NAME..] native/inspection.py
python -m linkchat.client_app                       client_app/__main__.py
docker run <image> relay|client                     docker/entrypoint.sh
```

## Send

```
ChatClient.send -> SecureChannel.send (lock per peer)
  -> Sessions.seal -> History.queue_sealed (1 txn) => pending
Outbox -> send_to_three: first 3 of preference_list, stand-ins on failure
  -> 3 confirms => sent; else backoff; past TTL => not_delivered
```

## Receive (poll per contact)

```
Receiver: fetch from ALL relays -> merge, drop forged
  -> SecureChannel.receive -> History.commit_opened (1 txn)
  -> signed ack to the relays that answered
EventBus -> WS hint -> browser refetches the conversation
```

## Relay lifecycle (`native/relay.py`)

SYNCING (takes store/ack/publish, refuses fetch) -> `resync` (<= 5 s) -> READY.
Loops: prober 1 s, repair one peer every 2 s, TTL sweep 1 s.

## Invariants (`core/constants.py`, `core/ring.py`)

- MAX_FAILURES 2, WRITE_COPIES 3, PRIMARY_COUNT 3, 7 relays
- TTL 7 days; `ack` is the only early delete; repair never deletes
- Placement: rendezvous hash of (mailbox, relay)
- Mailbox: blake2b(sender, recipient), one per direction
- AP under partitions: sloppy quorum (ADR-0020)

Terms: `GLOSSARY.md`. Decisions: `docs/decisions/`.
