# ADR-0028: Structured JSON-lines logs, a richer `status`, and `linkchat inspect`

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Amended 2026-12-22 by [ADR-0033](0033-simplify-the-phase-2-design.md):** the `ae.drop` event is gone, and so are the tombstone counts.
**Applies to:** phase 2 · **Closes:** the methodology audit's gap "structured logs and stable identifiers" ([`../planning/methodology-compliance.md`](../planning/methodology-compliance.md) §7)
**Inputs:** SDD [§7.13](../reports/Report3-Native-Software-Design-Document.md) · research [§8](../research/08-native-runtime-options.md)

## Context

Phase 1 leaned on Ray's dashboard and state CLI to show nodes and placement,
and logged printf-style. The methodology's baseline asks for structured logs
and stable identifiers, and the phase 3 campaign needs evidence that a grader
can filter. Logs are also a privacy surface: a relay that logged mailbox ids
would turn its logs into a record of who talks to whom, against R9.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Seeing what the tier is doing | Dashboard, state CLI, printf logs | stdlib `logging` + JSON formatter · structlog · OpenTelemetry | **stdlib JSON lines; `status`; `linkchat inspect`** | No central log collection |

## Decision

- One JSON object per line on stdout: `ts`, `node`, `epoch`, `level`,
  `event`, then fields. Event names are stable: `probe.reachable`,
  `probe.unreachable`, `probe.epoch_changed`, `roster.mismatch`, `sync.start`,
  `sync.done`, `ae.round`, `ae.push`, `ae.drop`, `store`, `ack`, `expire`,
  `loop.failed`.
- **Never a mailbox id, never content.** Envelope ids only as an 8-character
  prefix. This keeps phase 1's rule for a new reason: logs persist, and R9
  forbids an archive.
- `status` adds the boot epoch, the roster fingerprint, the reachability
  view, `under_replicated` and the loops' last successful round.
- `python -m linkchat.native inspect` prints a relay's status
  (`docker exec`). `scripts/native/status.sh` prints all seven.
- Run logs from scenarios go under `docs/experiments/runs/`, as in phase 1.

## Alternatives considered

### structlog
- **Pros:** ergonomic structured logging.
- **Cons:** a dependency for what is one formatter class.
- **Why not:** the stdlib suffices.

### OpenTelemetry (traces and metrics)
- **Pros:** traces across nodes; standard.
- **Cons:** needs a collector container, which is one more component to run and to fail.
- **Why not:** disproportionate for seven relays and eleven days.

### Keep printf logs
- **Pros:** nothing to do.
- **Cons:** not filterable; the audit flagged it.
- **Why not:** it fails the baseline.

## Consequences

### Positive
- Scenario evidence can be filtered with `jq`; event names are stable for phase 3.
- Closes a flagged methodology gap.

### Negative
- No central view across relays beyond `status.sh`.

### Risks
- Someone logs a mailbox id while debugging. Mitigated by a test that scans log output in the native tests for 64-hex mailbox ids.

## Assumptions and open questions
- None blocking.
