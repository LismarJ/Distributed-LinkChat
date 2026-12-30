# ADR-0029: Inject faults in our transport for tests, and with Docker networks for graded scenarios

**Amended by [ADR-0033](0033-simplify-the-phase-2-design.md):** `LINKCHAT_FAULTS` is now the path of a file, mounted read-only, that every process reads again when it changes. Only the 3–4 split uses real Docker networks. The other partition scenarios use the file.
**Applies to:** phase 2 and the phase 3 campaign
**Inputs:** SDD [§12](../reports/Report3-Native-Software-Design-Document.md) · research [§7.2](../research/08-native-runtime-options.md) · [comparison, Q4](../design/phase-2-council-2026-12-21.md)

## Context

Phase 2 must show partitions (F5, F6, F7), and the first methodology audit
flagged delay, loss and overload (F3, F4, F16, F17) as tested only in unit
tests. Phase 1 injected faults by killing containers and processes, and by a
fake transport whose fault controller is per relay. A per-relay controller
cannot express a partition, which is a property of links.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Inject partitions, delay, loss | Kill scripts; per-relay fake | Docker networks · iptables/tc netem · a fault table in our transport | **Transport table for automated tests and asymmetric cases; Docker networks for every graded partition scenario** | Delay and loss are injected by our code, not the kernel |

## Decision

1. **The fake transport** (`tests/fakes/transport.py`) gains a per-link
   reachability matrix: partitions in Jepsen's shapes (halves, an isolated
   node, a bridge node, a ring of majorities), asymmetric links, epochs. It
   drives the seeded fuzz.
2. **The real transport** (`linkchat.native.transport`) is the single
   chokepoint for every socket, and consults a link-filter table (`faults.py`):
   drop, delay, duplicate, per (caller, callee). The table is off unless
   `LINKCHAT_FAULTS` holds a rule list, and it is set **only through the
   environment at container start**. There is no administrative operation: an
   unauthenticated operation that can drop links would itself be an attack
   surface. A scenario that needs different rules
   restarts the container with them. The table is labelled
   "application-level injection" in every report that uses it.
3. **Graded partitions** use real Docker networks. `partition.sh` connects a
   group of containers to `linkchat-side-b` and disconnects them from
   `linkchat-net`. `heal.sh` reverses it. The script refuses to leave a
   container attached to both networks, because such a container would bridge
   the split.
4. `iptables` and `tc netem` are **not used**.

Hazards that the scripts and the code take care of:
- Every call has a timeout. After a disconnect, *new* connections fail fast,
  because the name stops resolving or the host becomes unreachable. A
  connection already open, such as a parked `wait`, can hang instead.
- Each relay has a second fixed address, which the roster also lists
  ([ADR-0021](0021-static-relay-roster.md)). `partition.sh` attaches it to the
  second network with that address (`docker network connect --ip`). A call to an
  address that no longer exists may take the full timeout to fail.
- Client containers are placed in the partition groups deliberately.

## Alternatives considered

### iptables and tc netem with `--cap-add NET_ADMIN` (for delay and loss)
- **Pros:** real kernel-level delay, loss and asymmetric splits; Jepsen's own method (`iptables -A INPUT -s <src> -j DROP`).
- **Cons:** the WSL2 5.15 kernel config has `# CONFIG_NET_SCH_NETEM is not set`, and 6.x kernels have netem only as a module. It also needs extra packages and a capability.
- **Why not:** the scenarios would run only on machines whose kernel has the module, and the fault table covers the same cases on any of them.

### Pumba
- **Pros:** ready-made chaos tool.
- **Cons:** "Windows is not supported"; it uses tc the same way.
- **Why not:** same kernel dependency, plus a host-platform problem.

### Docker networks only
- **Pros:** everything visibly real.
- **Cons:** symmetric only; no delay or loss. New connections fail fast after a disconnect, so the timeout path is exercised only by connections already open.
- **Why not:** it cannot cover F3, F4, asymmetric links or silent drops.

## Consequences

### Positive
- Deterministic, CI-speed partition tests, plus real partitions for the examiners.
- Covers F3 to F7, F9, F16, F17 and F21 without privileges or kernel modules.

### Negative
- Delay and loss come from our code. A reviewer may call them simulated; the report says so plainly.

### Risks
- A socket opened outside the transport escapes injection. Mitigated by a test asserting that `linkchat.native` opens connections only in `transport.py`.
- A client could lose its published port when it changes networks. It keeps it on Linux. On Docker Desktop, the alternative is to partition the client with the fault file.
