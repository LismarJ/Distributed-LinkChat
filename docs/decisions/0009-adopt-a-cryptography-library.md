# ADR-0009: Adopt an existing library for X3DH and the Double Ratchet

**Applies to:** both phases · **Follows from:** [ADR-0002](0002-python-backend-react-frontend.md)

## Context

Requirement R8 needs authenticated end-to-end encryption, and R3 needs a session that can be started with someone who is offline, which is what X3DH exists for. There are two ways to have it: implement X3DH and the Double Ratchet from the published specifications, or adopt a library.

Two things decided it:

- **The cost.** We estimated that implementing the specifications takes about twice as long as integrating a library, and that time comes out of replication and repair.
- **The failure mode.** Cryptography written from a specification is the one area of this project where plausible and correct look identical from the outside. A subtly wrong ratchet passes a demonstration and is wrong anyway.

The graded content of this project is the distributed-systems design, not the cryptographic primitives. [ADR-0001](0001-two-tier-relay-overlay-architecture.md) already lists the Double Ratchet as a mechanism we take from Signal rather than invent.

## Decision

**Adopt a maintained Python implementation. Do not write X3DH or the Double Ratchet ourselves, in either phase.**

| Library | What it covers | Decision |
|---|---|---|
| `X3DH` 1.3.0 (Syndace) | The asynchronous handshake | **Adopted**, pinned exactly |
| `DoubleRatchet` 1.3.0 (Syndace) | The ratchet, over `cryptography` | **Adopted**, pinned exactly |
| `python-omemo` (Syndace) | Both of the above, configured in advance | Not used: it is built for OMEMO and not for our envelope |

Both libraries are MIT, are maintained, and pass their own test suites. How we use them is in [ADR-0015](0015-how-the-cryptography-is-used.md), and every version and licence is in [`../design/technology-stack.md`](../design/technology-stack.md).

**We do not use** `pypxcryptokit`, `0fosdc` or any other unvetted PyPI package advertising a Double Ratchet implementation. An unverified cryptography package is a supply-chain risk and carries no track record.

## What stays ours

A library gives the handshake and the ratchet. The system around them is ours:

- Identity keys, and the user ID derived from the identity public key.
- Publishing and retrieving signed prekey bundles through relays, without one-time prekeys ([`../design/fault-tolerance.md`](../design/fault-tolerance.md), case 14).
- Persisting session and ratchet state in SQLite, and restoring it correctly after a client is killed.
- The envelope: padding to a fixed size, the content-hash identifier, the msgpack payload with the vector clock and the predecessor reference.
- Deciding what the relay can see, which is the whole privacy argument.

## Consequences

**Positive**

- About half the work, and the time goes to replication and repair.
- The cryptographic core has been reviewed by people who do this for a living, which would not be true of anything we wrote.
- The libraries' own test suites run against the installed versions, so the integration is checkable.

**Negative, and stated plainly**

- **Using a library does not excuse us from knowing the protocol.** Adopting an implementation is not a reason to be unable to describe X3DH's four Diffie-Hellman exchanges or why the ratchet gives post-compromise security.
- **The honest claim is narrow.** Python has no equivalent of Signal's own `libsignal`, whose official bindings are Rust. The Syndace libraries are the real Python option and have a track record through the OMEMO ecosystem, which is a genuine one but narrower than "industry standard". We say "the maintained Python implementation used by the OMEMO ecosystem", not more.
- **A compiled dependency.** `XEdDSA` ships ready-made Linux wheels, so the image needs no native library and no compiler.
- We lose the understanding that implementing it would have produced. Mitigated by reading the specifications and by being able to explain the integration.
