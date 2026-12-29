# ADR-0008: The relay interface and the envelope format

**Status:** accepted · **Date:** 2026-11-28 (records the interface frozen at gate G0 on 2026-11-12 and the envelope layout fixed on 2026-11-24)
**Applies to:** both phases · **Reserved by:** [ADR-0001](0001-two-tier-relay-overlay-architecture.md) · **Follows from:** [ADR-0013](0013-ray-free-core-for-phase-2.md)

## Context

ADR-0001 reserved this number for "wire protocol encoding and framing". At
that point we expected to write the transport ourselves. Then phase 1 moved
onto Ray ([ADR-0010](0010-build-phase-1-on-ray.md)), so in phase 1 Ray
serializes the calls and there is no framing of ours. What remained to decide
was what crosses the boundary: the operations a client and a relay can perform,
and the bytes a relay stores.

Both were frozen at gate G0 so the two work tracks could proceed in parallel,
and documented in the code (`core/ports.py`, `core/envelope.py`,
`core/crypto/wire.py`). This ADR records them as decisions, because the
architecture and both reports cite them as such.

## Decision

### The interface: four ports in `core/ports.py`

| Port | Operations | Who uses it |
|---|---|---|
| `RelayGateway`, one relay | `store`, `fetch`, `ack`, `wait_for_mail`, `publish_prekeys`, `get_prekeys`, `status` | Clients |
| `RelayDirectory` | `relay_names`, `gateway(name)` | Clients, to get a gateway without knowing how relays are addressed |
| `RelayPeers` | `pull`, `handoff` | Relays, to repair each other (R6, R7) |
| `Clock` | `now`, `monotonic`, `sleep` | Everything that expires or waits, so tests can control time |

Rules that hold for every operation:

- **Idempotent.** `store` is keyed on `envelope_id`, and `ack` succeeds on
  something already gone. A call whose outcome is unknown can always be
  repeated, which is what makes Ray's ambiguous failures harmless.
- **No history operation.** `fetch` returns only what a relay currently holds.
  Nothing lets anyone ask for older mail, so R9 holds by construction.
- **Failures are ours.** `RelayUnreachable`, `RelayGone`, `RelaySyncing`,
  `MailboxFull`, `CredentialRejected`, `BundleRejected`. No Ray type crosses
  the boundary, and a test fails the build if `core` imports Ray.
- **Only the recipient may `ack`.** The credential is an Ed25519 signature
  over the acknowledged ids ([ADR-0018](0018-signed-acknowledgements.md)).
  `fetch` and `wait_for_mail` take no proof, because records are ciphertext.
- **`digest` is deliberately absent.** Periodic comparison is deferred
  ([ADR-0014](0014-phase-1-scope-cuts.md)); its signature is recorded in the
  `RelayPeers` docstring for when it arrives.

### The envelope: 4 090 bytes, always

Every envelope has the same length, whether or not it starts a session, so its
size tells a relay nothing. The plaintext is padded to 3 904 bytes *before*
encryption, so the padding cannot leak the true length.

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | version |
| 1 | 1 | flags (bit 0: X3DH header present) |
| 2 | 96 | X3DH header slot: identity, ephemeral and signed-prekey keys; zeros when unused |
| 98 | 40 | ratchet header: public key and two chain counters |
| 138 | 3 952 | ciphertext (AES-CBC + HMAC-SHA-256) |

The first 98 bytes are authenticated as associated data, so a relay that edits
them breaks decryption. The details are in `core/crypto/wire.py` and
[ADR-0015](0015-how-the-cryptography-is-used.md).

> **Amended by [ADR-0035](0035-relays-name-a-copy-by-its-expiry-too.md) (proposed):** in
> phase 2 the id that relays use also covers the expiry.

**`envelope_id` is the BLAKE2b hash of the envelope bytes.** Identity is
content, which gives idempotent storage, duplicate suppression across relays,
and a client seen-set that needs no coordination.

## Consequences

- Phase 2 replaces the implementation behind these ports and keeps the ports.
  The wire framing of phase 2's own transport is a phase 2 decision and gets
  its own ADR. This one covers what is sent, not how it is framed.
- What a relay can still observe: that an envelope exists, its mailbox, its
  expiry, and the ratchet header in the clear (it can tell sessions apart and
  see message numbers). Signal hides the header with header encryption, which
  the adopted library does not offer. Stated as a limit in ADR-0015.
- A fixed size wastes space on short messages. One size class rather than
  several was a scope cut ([ADR-0014](0014-phase-1-scope-cuts.md)).
- Changing a port blocks both tracks, so a change is proposed first and
  recorded in `ports.py`.
