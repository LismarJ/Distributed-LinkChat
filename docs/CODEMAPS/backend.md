<!-- Generated: 2026-12-30 (a1b1959) | Files scanned: 49 src .py | Token estimate: ~750 -->

# Backend

## HTTP API (`client_app/api.py` -> `core/client/client.py`)

```
GET  /api/me                              ChatClient.me
GET  /api/contacts                        ChatClient.contacts
POST /api/contacts                        ChatClient.add_contact
POST /api/conversations/{peer}/messages   ChatClient.send   409|413|503
GET  /api/conversations/{peer}            ChatClient.ordered_messages
GET  /api/relays?peer=                    ChatClient.relays -> overlay()
WS   /api/ws                              EventBus: {kind, peer, envelope_id}
/*                                        static UI
```

Middleware: TrustedHost (localhost, 127.0.0.1, bind host); WS checks Origin.
No authentication: the page trusts whoever reaches it.

## Relay ops (`native/contracts.py` Op)

```
client  store fetch ack publish_prekeys get_prekeys status
relays  probe pull digest push fetch_ids
```

Path: `transport.Transport.call` (one connection per call) -> `server.Server`
(Guard on relay ops: roster name, cert CN, roster fingerprint) -> `relay.RelayNode`
-> `core/mailbox.MailboxStore` / `core/repair.Repair`.

Limits: 1 MiB frame, 512 connections, 256 calls (`probe` exempt), 5 s deadline.

## Ports (`core/ports.py`)

```
RelayDirectory/RelayGateway  native/directory.py  (tests/fakes/transport.py)
RelayPeers                   native/peers.py
Clock                        core/clock.py        (tests/fakes/clock.py)
```

## Key files (lines)

```
core/mailbox.py          relay store, caps, TTL          430
core/repair.py           resync + anti-entropy           295
core/repair_plan.py      targets, difference, confirms   190
core/client/history.py   SQLite                          580
core/client/receiver.py  fetch/merge/open/ack            249
core/client/client.py    client facade, bg tasks         222
core/client/ordering.py  causal display, gap hold        155
core/client/outbox.py    retry with jitter, 30 s cap     124
core/crypto/sessions.py  seal/open per peer              402
core/envelope.py         fixed-size envelope, ids        187
native/bodies.py         per-op body codec               421
native/contracts.py      ops, errors, timeouts           340
native/server.py         accept, check, dispatch         299
native/relay.py          relay node + loops              273
native/wire.py           frames, request/response        256
native/settings.py       all env variables               226
```

## Settings (env, read by `native/settings.py`; prefix `LINKCHAT_`)

```
all           RELAYS NODE_NAME CERTS_DIR FAULTS   (relay, client, inspect)
relay+client  LOG_LEVEL
client  DATA_DIR(data) HOST(127.0.0.1) PORT(8000) POLL_INTERVAL_S
relay   RELAY_PORT(7400) PROBE_INTERVAL_S SYNC_DEADLINE_S
        REPAIR_INTERVAL_S MISSES_TO_UNREACHABLE HITS_TO_REACHABLE
```

Set but empty = refused.

## Errors

`core/ports.py` RelayError subclasses <-> `contracts.ErrorCode`, one to one.
`RelayUnreachable` is raised by the caller's transport only.
