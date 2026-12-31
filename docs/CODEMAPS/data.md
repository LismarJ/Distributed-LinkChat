<!-- Generated: 2026-12-30 (a1b1959) | Files scanned: 6 | Token estimate: ~550 -->

# Data

## Client SQLite (`<DATA_DIR>/client.db`, `core/client/history.py`)

WAL, synchronous=FULL, exclusive lock (one program per folder), foreign keys on.
Each write is one transaction.

```
identity(id=1, user_id, x3dh)
conversations(peer PK, send_mailbox, recv_mailbox,
              my_count, peer_count, last_sent_id)
messages(envelope_id PK, peer FK, direction out|in, text, clock_low,
         clock_high, prev, sent_at, received_at, state)
outbox(envelope_id PK FK, mailbox_id, envelope BLOB, expires_at,
       attempts, next_attempt_at)
seen(envelope_id PK, seen_at)
sessions(peer FK, session_id, ratchet, associated_data,
         x3dh_header, initiator)          PK(peer, session_id)
```

state: `pending -> sent | not_delivered`; incoming `received`.

Atomic groups: `queue_sealed` (message + outbox + ratchet),
`commit_opened` (message + seen + ratchet).

## Migrations (`PRAGMA user_version`, SCHEMA_VERSION 3)

```
1  conversations, messages, outbox, seen
2  one mailbox per direction (send_mailbox, recv_mailbox)
3  identity, sessions
```

## Relay memory (`core/mailbox.py`), lost on exit

```
mailbox_id -> records {mailbox_id, envelope_id, envelope, expires_at}
user_id    -> prekey bundle
```

Caps: 50 000 records per relay (clients and repair); 1 000 per mailbox for
client stores, 8 000 for repair; 10 000 bundles, 512 B per bundle.

## Identifiers and formats

```
UserId      blake2b(identity public key), 64 hex
MailboxId   blake2b("linkchat-mailbox", sender, recipient)
record id   hash of envelope + expires_at (ADR-0035)
envelope    4090 B fixed: 138 header + 3952 ciphertext (core/crypto/wire.py)
payload     msgpack, padded to 3904 B (core/payload.py, core/envelope.py)
digest      per mailbox, over envelope ids (core/digests.py)
```

`core/envelope.py` and `core/payload.py` are frozen formats (gate G0).
