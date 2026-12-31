# ADR-0027: Mutual TLS between relays, server-authenticated TLS from clients

**Amended by [ADR-0033](0033-simplify-the-phase-2-design.md):** relays no longer send each other tombstones, so the stated limit about them is gone, and so is candidate X2. TLS itself is unchanged.
**Applies to:** phase 2 · **Extends:** [ADR-0018](0018-signed-acknowledgements.md) (signed acks between client and relay) · **Partly delivers:** ADR-0001's "mutually distrusting relays"
**Inputs:** SDD [§7.12](../reports/Report3-Native-Software-Design-Document.md) · research [§8](../research/08-native-runtime-options.md) · the independent architect

## Context

Phase 1 had **no** authentication between nodes: Ray token authentication was
not enabled, and the cluster relied on an isolated Docker network
([`../planning/methodology-compliance.md`](../planning/methodology-compliance.md) §8). Phase 2 adds relay-to-relay operations that change state. `push` can carry
tombstones, which delete mail. Any container on the network that could call
them, or answer `store` in a relay's place, could delete mail or forge a
`sent`. The methodology's baseline asks for an explicit trust model.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Who may talk to whom | Nothing enabled; network isolation | Isolation only · shared-key HMAC · mutual TLS from a cluster CA · per-node signing keys with signed gossip and tombstones | **Mutual TLS between relays; server-auth TLS from clients** | A certificate script and mounted keys; member relays are still trusted with tombstones |

## Decision

- A host script (`scripts/native/certs.py`, using the `cryptography` library
  already in our dependencies, wrapped by `certs.sh`) creates a cluster CA and
  one key and certificate per relay, with CN = relay name.
- The transport takes an `ssl` parameter, so the same code runs with TLS and
  without it. **The CA key never enters a container.**
- Relays mount their own key and certificate plus the CA certificate,
  read-only. Clients mount only the CA certificate.
- **Relay ↔ relay: mutual TLS** (stdlib `ssl`). `probe`, `pull`, `digest`,
  `push` and `fetch_ids` require a client certificate whose CN is in the
  roster; otherwise `unauthenticated`.
- **Client → relay: server-auth TLS.** The client trusts only the cluster CA
  and checks that the certificate's name is the roster name it dialled, so a
  `store` confirmation provably comes from that relay. Client operations need
  no client certificate. They are already authorized where it matters (`ack`
  by signature, ADR-0018), or return only fixed-size ciphertext.
- **Stated limit:** tombstones travel between relays *without* the ack's
  signature, so a malicious member relay could delete mail early. Relays are
  honest but curious (SDD A7).
- **Also stated:**
  - TLS authenticates *relays*, not *senders*. `store` stays unauthenticated
    so that senders are anonymous to relays, which leaves an outsider able to
    fill a mailbox to its quota and delay delivery (SDD P25; candidate X3 lets
    the recipient delete the junk).
  - Relays are not audited for keeping what they confirm (SDD P26), which is
    unnecessary under the honest-but-curious model.

**As built.** The files are `ca.pem`, `relay.pem` and `relay.key`, in one folder per relay
under `certs/`, and `clients/` has only the first. The name is also in the certificate as a DNS
name, because that is where Python looks when it checks a server. The certificate that a caller
shows is optional for the server, and the operations that are only for relays demand it. Only TLS
1.3 is spoken. `unauthorized` (SDD §12.2) tries to pass for a relay in both directions, and it
fails when TLS is off.

## Alternatives considered

### Network isolation only (phase 1's posture)
- **Pros:** nothing to build.
- **Cons:** any container on the network can push tombstones or forge `sent`.
- **Why not:** phase 2 adds state-changing peer operations, and the stronger threat model was promised for phase 2.

### Shared-key HMAC on every request
- **Pros:** cheap; replay is harmless because every operation is idempotent.
- **Cons:** proves "a member", not which one. A client cannot verify a relay's reply without the key, and a client holding it could act as a relay.
- **Why not:** it cannot stop a forged `sent`. (`swim-protocol` on PyPI takes this route.)

### Per-relay signing keys, signed gossip, signed tombstones
- **Pros:** no member trusted with deletion; the full "mutually distrusting" claim.
- **Cons:** the most code; every tombstone carries a 129-byte credential plus its id list.
- **Why not:** relays are honest but curious in our threat model, so it would protect against a case we do not claim. Recorded as the next step.

## Consequences

### Positive
- Outsiders can neither delete mail nor forge `sent`. F20 becomes a container-level test: a container without a certificate calls `push` and is refused.
- No hand-written cryptography: stdlib `ssl` and `cryptography`.

### Negative
- Certificates to generate, mount and rotate; one more failure mode (missing files mean the relay refuses to start, a node failure).
- A TLS handshake per call ([ADR-0023](0023-asyncio-tcp-wire-protocol.md)).

### Risks
- A missing or expired certificate keeps a relay from starting, or cuts it off from the others. To make them again, delete `certs/` and run `scripts/native/certs.sh`.

## Assumptions

- `ssl` and `cryptography` are cryptography libraries, which the methodology allows (SDD A5).
- Relays are honest but curious (SDD A7). If they had to distrust each other, each would also have to sign what it sends.
