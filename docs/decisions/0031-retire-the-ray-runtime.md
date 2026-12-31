# ADR-0031: Tag the Ray system, remove it from `main`, and measure it from the tag

**Applies to:** phase 2 and phase 3 · **Refines:** [ADR-0013](0013-ray-free-core-for-phase-2.md) ("phase 2 adds a second runtime package next to `ray_runtime` and then removes `ray_runtime`")
**Inputs:** SDD [§3.3, §12.3](../reports/Report3-Native-Software-Design-Document.md) · [`../planning/methodology-compliance.md`](../planning/methodology-compliance.md) §1

## Context

Phase 3's Ray/native comparison is 5% of the mark and needs the Ray system
measurable: startup, latency percentiles, recovery, mechanism counts. Phase 1
measured recovery (~31 s for a node, ~1.3 s for a process) and startup (~40 s),
but not latency percentiles or mechanism counts.

Phase 2 changes the core APIs that `ray_runtime` depends on, so both systems
cannot run from the same commit without extra work on every change.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Keep phase 1 comparable for phase 3 | — | Keep it working on `main` as an optional extra · maintain a separate branch · measure now, tag, delete · tag now, delete, measure later from the tag | **Tag `3887ae9`, delete Ray from `main`, and measure the Ray system from the tag in phase 3** | The Ray cluster must be rebuilt from the tag before measuring it |

## Decision

1. **The tag `phase-1-submission`** is commit `3887ae9`, the last one on `main`
   at the phase 1 deadline, 2026-12-01. The branch `ray-prototype` has the same
   system.
2. **`main` has no Ray.** `src/linkchat/ray_runtime/`, the Ray scripts, `ray` in
   the dependencies and its exceptions for mypy and CI were deleted in step S1,
   the first one that changes the core APIs. The client reaches the relays through
   `linkchat.native` since step S4.
3. **One workload script** (`scripts/workload.py`) drives any client through its
   HTTP API, so that the same script measures both systems.
4. **The Ray system is measured in phase 3**, rebuilt from the tag in a separate
   worktree. Its `uv.lock` pins Ray 2.60.0 and its Dockerfile pins
   `python:3.12-slim`. Both systems give p50, p95 and p99, startup, and lines per
   mechanism.

## Alternatives considered

### Measure before any phase 2 code
- **Pros:** the cluster is known to work; no rebuild risk.
- **Cons:** the workload script has to exist before the system it was written for.
- **Why not:** it delays the whole of phase 2 for a comparison that belongs to phase 3. The tag pins every version, so the rebuild risk is low.

### Keep `ray_runtime` working on `main` as an optional extra (`linkchat[ray]`)
- **Pros:** both runtimes on one core commit; the cleanest comparison.
- **Cons:** every core change in S1 to S5 must keep the Ray adapter green, which is effort spent on the 15% phase during the 50% phase.
- **Why not:** the comparison needs two running systems, not one shared commit.

### A long-lived Ray branch
- **Pros:** Ray stays runnable without burdening `main`.
- **Cons:** an unmerged branch drifts; it is a tag with upkeep.
- **Why not:** a tag gives the same reproducibility with none of the upkeep.

## Consequences

### Positive
- `main` has no Ray from S1 on, which is the phase 2 requirement made visible.
- The phase 3 baseline is preserved and reproducible.

### Negative
- Phase 3 must rebuild the Ray cluster first.
- `main` could not run either system between S1 and S4.

### Risks
- The tagged image no longer builds or starts (a base-image or package-index change). Then the comparison uses the numbers measured in phase 1, and says so.
