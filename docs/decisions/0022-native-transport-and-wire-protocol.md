# ADR-0022: Native transport and wire protocol

**Index:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md)

## Context

Ray actor calls carried every client-to-relay and relay-to-relay operation,
serialized our dataclasses, retried calls across restarts and ran four
concurrency groups per relay. Phase 2 does all of that itself.

The interfaces in `core/ports.py` (`RelayGateway`, `RelayDirectory`,
`RelayPeers`) already say what crosses the network and which of our
exceptions a failure becomes. The transport implements them; it does not
change them.

## Options

1. **gRPC.** Generated stubs, HTTP/2, built-in retries and load balancing:
   the retries and channel management are distributed behaviour we would not
   control.
2. **HTTP + JSON.** Easy to inspect, heavier, one request per connection
   unless we manage keep-alive.
3. **asyncio TCP with our own framing.** Everything visible, nothing hidden.

## Decision

**Option 3.**

- **Frame:** a 4-byte big-endian length, then a msgpack map. Frames above
  1 MiB are refused and the connection is closed.
- **Request:** `{v, id, op, from, args}`. **Response:** `{v, id, ok, result}`
  or `{v, id, ok: false, error: {code, message}}`. `v` is the protocol
  version; a mismatch is an error, never a guess.
- **One connection per peer**, reused and multiplexed by request id, reopened
  on the next call after it breaks.
- **Error mapping:** a refused or broken connection or a timeout becomes
  `RelayUnreachable`; error codes map one to one onto `RelayGone`,
  `RelaySyncing`, `MailboxFull`, `CredentialRejected` and `BundleRejected`.
  Callers keep catching the same exceptions they catch today.
- **No retries in the transport.** The caller sets the timeout and decides
  what to do: the outbox retries with backoff, `send_to_three` falls through to
  stand-ins, the repair loops try again next round. Every operation is
  idempotent (decision index §4).
- **Backpressure:** one event loop per relay; a semaphore per class of work
  (`client`, `waiters`, `repair`), sized like phase 1's concurrency groups; a
  request over its class limit waits, and the caller's timeout bounds the
  wait. Mailbox quotas stay (`MailboxFull`).

## Consequences

- One place per retry policy, so a slow relay is not hit by nested retries
  (F17, retry amplification).
- Each relay runs one event loop, which removes the cross-thread wake-up bug
  Ray's concurrency groups caused (middleware dependency map §4).
- We write reconnection, timeouts and framing ourselves, and test them against
  a peer that dies mid-frame.
- No encryption or authentication on the link. Messages are end-to-end
  encrypted and acks are signed; what remains unauthenticated is declared in
  the trust model.
