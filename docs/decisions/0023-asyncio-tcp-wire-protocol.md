# ADR-0023: asyncio TCP with length-prefixed msgpack frames, one request per connection

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Applies to:** phase 2 · **Completes:** [ADR-0008](0008-relay-interface-and-envelope-format.md), which fixed *what* crosses the boundary and left "the wire framing of phase 2's own transport" to its own ADR · **Follows:** [ADR-0019](0019-python-for-every-phase.md) ("plain asyncio TCP with our own framing")
**Inputs:** SDD [§8.2](../reports/Report3-Native-Software-Design-Document.md) · research [§4](../research/08-native-runtime-options.md)

## Context

Ray carried every call and serialized our dataclasses. Phase 2 needs its own
remote calls, client to relay and relay to relay. The methodology allows
serialization libraries and forbids anything that retries, load-balances or
resolves names for us. Partitions make stale connections a real hazard: after
`docker network disconnect`, an established TCP connection can hang rather
than fail.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Remote calls; wire format | Actor method calls; Ray serialization | asyncio TCP + msgpack · HTTP/JSON · gRPC · UDP probes + TCP data | **asyncio TCP, 4-byte length prefix, msgpack body, one request and one response per connection, over TLS** | A TCP and TLS handshake per call |

## Decision

- Frame: `length:u32 big-endian | body:msgpack`, at most `MAX_FRAME_BYTES`
  (1 MiB). Read with `StreamReader.readexactly`, which raises
  `IncompleteReadError` on a short read, so a truncated frame is an error,
  never half a message.
- Request `{v, op, id, from, body}`; response `{v, id, epoch, ok, body | err,
  msg}`. The responder's boot epoch is in every response
  ([ADR-0026](0026-no-relay-supervisor-boot-epochs.md)).
- msgpack with `raw=False`, `strict_map_key=True`, and `max_buffer_size` set to
  the frame limit (its default is 100 MiB). Every field is validated into the
  core's frozen dataclasses at the boundary. Nothing is unpickled, ever.
- **One request per connection:** connect (resolving the name), send, read one
  response, close. Every call has its own timeout: 5 s for client
  operations, 2 s for peer operations, 0.5 s for probes. `wait` holds its
  connection up to its own timeout.
- Bulk transfers (`pull`, `push`) are chunked to `CHUNK_RECORDS` (128)
  records, about 540 KB.
- Error codes map one-to-one onto the core's exceptions (`syncing` →
  `RelaySyncing`, `full` → `MailboxFull`, and so on); a timeout or refused
  connection → `RelayUnreachable`. The core sees only its own errors.
- `linkchat.native.transport` is the **only** module that opens sockets: the
  chokepoint for TLS ([ADR-0027](0027-mutual-tls-between-relays.md)) and for
  fault injection ([ADR-0029](0029-fault-injection-transport-and-docker-networks.md)).

## Alternatives considered

### HTTP/JSON between nodes (httpx and FastAPI, both already dependencies)
- **Pros:** easy to inspect with `curl`; familiar.
- **Cons:** 4090-byte binary envelopes must be base64-encoded; two frameworks in the data path; heavier per call.
- **Why not:** it saves little code and makes the wire format less ours to explain.

### gRPC
- **Pros:** typed, mature, multiplexed.
- **Cons:** its retry policies, load balancing and name resolution are distributed decisions the methodology forbids delegating. Disabling them all leaves a heavy framing layer.
- **Why not:** the rule, and the weight.

### Persistent multiplexed connection per peer (the independent architect's preference)
- **Pros:** no handshake per call; less load.
- **Cons:** needs a demultiplexer by request id, a reader task per connection, and reconnection logic. A connection silently hung by a partition stalls every call on it until detected.
- **Why not:** at 42 probes/s plus traffic, handshakes are affordable. It is the documented upgrade if S7 measures otherwise.

### UDP for probes, TCP for data (memberlist's split)
- **Pros:** faster dead-host detection; no connection state.
- **Cons:** two protocols; the stdlib has no TLS for UDP.
- **Why not:** one authenticated protocol is simpler to secure and to defend.

## Consequences

### Positive
- No stale connection survives a partition, and every failure surfaces as a timeout the core already handles.
- One module to read for "what is on the wire", a question the methodology asks.

### Negative
- A TLS handshake per call. Measured in S7.

### Risks
- A malformed frame from a buggy peer. Mitigated by the size limit, validation into frozen types, and codec property tests (truncation, oversize, wrong types).

## Assumptions and open questions
- Assumes msgpack counts as an allowed serialization library (SDD A5). If not, a small codec of our own (half a day).
