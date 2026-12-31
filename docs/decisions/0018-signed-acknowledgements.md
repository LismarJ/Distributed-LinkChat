# ADR-0018: Only a mailbox's recipient may acknowledge it, by signature

**Applies to:** phase 1 and phase 2 · **Relates to:** [ADR-0007](0007-mailbox-identifiers.md), how a mailbox id is derived

## Context

A mailbox id is `mailbox_for(sender, recipient)`, a hash of two user ids, so anyone who knows both ids of a conversation can compute it. With that alone, if relays checked nothing, they could:

- **`fetch`** the mailbox, and get fixed-size ciphertext they cannot open;
- **`ack`** its records, which turns them into tombstones: the recipient never receives them. An attack on availability, not on confidentiality or authenticity, but the only relay call whose misuse loses mail.

## Decision

**`ack` requires the recipient's signature; `fetch` and `wait_for_mail` stay open.**

The credential for an ack is 129 bytes: a version byte, the sender's user id, the signer's Ed25519 identity public key, and a signature by the identity key over `"linkchat-ack" ‖ mailbox id ‖ sorted envelope ids`. The relay accepts it only if:

1. `user_id_of(public key)` is the signer: user ids are self-certifying, so no lookup is needed;
2. `mailbox_for(sender, signer)` is the mailbox being acknowledged: only its reader may empty it;
3. the signature is valid for exactly this mailbox and these ids.

Otherwise it raises `CredentialRejected` and deletes nothing. The check (`linkchat.core.crypto.acks`) is Ray-free, and the same function runs in the real relay actor and in the fake used by the tests.

## Why this shape

- **Nothing on the relay is consulted.** The alternative is to verify against the key bundle that the relay has stored. A restarted relay has no bundles until clients republish them (up to 60 s), and during that window it would refuse every ack. Carrying the public key, and checking it against the self-certifying id, avoids that window and that state.
- **The identity key is the right key.** It is already Ed25519, it already signs the signed prekey, and the user id is its hash. No new key, no new exchange, no lookup.
- **Replay is harmless.** A captured credential only acknowledges the same records again, and `ack` is idempotent. It covers no other mailbox and no other ids.
- **Why `fetch` stays open.** It returns only ciphertext of one fixed size, which reveals nothing the relay itself does not already see. Signing every read would add a signature per poll for no confidentiality gained.

## Consequences

- An unsigned or wrongly signed ack is refused on every relay. A client acknowledges its own mail without any step of the user; the signing is inside `Receiver`.
- `ChatClient` builds the signer from its identity through the X3DH library's public API (`IdentityKeyPair.from_json(...).seed`).
- Relay-to-relay repair (resync, handoff) carries tombstones between relays and is unaffected: it does not go through `ack`.
- The tests sign real acknowledgements (`tests/conftest.py`: `make_reader`, `inbox`, `ack_credential`).
