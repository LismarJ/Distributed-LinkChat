# ADR-0031: Tag the Ray system now, remove it from `main` in S1, measure it from the tag

**Status:** accepted 2026-12-21 · **Date:** 2026-12-21 (revised the same day after the adversarial review of the plan) · **Deciders:** Jocdan Lismar López Mantecón, for the team
**Applies to:** phase 2 and phase 3 · **Refines:** [ADR-0013](0013-ray-free-core-for-phase-2.md) ("phase 2 adds a second runtime package next to `ray_runtime` and then removes `ray_runtime`")
**Inputs:** SDD [§3.3, §12.3](../reports/Report3-Native-Software-Design-Document.md) · [`../planning/methodology-compliance.md`](../planning/methodology-compliance.md) §1.3

## Context

Phase 3's Ray/native comparison is 5% of the mark and needs the Ray system
measurable: startup, latency percentiles, recovery, mechanism counts. The
methodology audit of 2026-11-28 asked for the submitted commit to be tagged,
and for the missing numbers to be taken "while the Ray cluster is alive".

On 2026-12-21:
- **`git tag -l` is empty.**
- Latency percentiles and mechanism counts were never measured. Recovery
  (~31 s for a node, ~1.3 s for a process) and startup (~40 s) were.
- Phase 2's first code step changes core APIs that `ray_runtime` depends on.
- `client_app/__main__.py` imports `ray` and `ray_runtime`, so Ray cannot be
  deleted before the native directory exists (blueprint S4).

The first version of this ADR put the measurement before any phase 2 code. The
adversarial review showed that the calendar cannot carry that: it is ¾ of a
day on the busiest track (Dev B) in the first three days.

| Requirement | Ray, phase 1 | Native candidates | Selected | Trade-off |
|---|---|---|---|---|
| Keep phase 1 comparable for phase 3 | — | Keep it working on `main` as an optional extra · maintain a separate branch · measure now, tag, delete · tag now, delete, measure later from the tag | **Tag `3887ae9` at S0; delete Ray from `main` in S1; measure the Ray system from the tag in S9 (31 Dec), with phase 3 as fallback** | The Ray cluster must be rebuilt from the tag before measuring it |

## Decision

1. **At S0**, tag **`3887ae9`** as `phase-1-submission` (decided
   2026-12-21). It is the last commit on `main` on 1 December (10:46 −04:00),
   so the repository as it stood at the phase 1 deadline. Everything after it
   is from 21 December and changes only docs; today's merge re-applies the
   30 November UI work, so the code is identical.
2. **In S1**, after S0's tag exists, delete `src/linkchat/ray_runtime/`, the
   Ray scripts, `ray` from the dependencies, and the Ray-specific mypy
   overrides and CI comments. S1 changes the core APIs that `ray_runtime`
   uses, so keeping it compiling would be wasted work. The client's entry
   point (`client_app/__main__.py`), which imports Ray, is replaced in S1 by a
   stub that exits with "no runtime wired yet (blueprint S4)". S4 wires the
   native directory.
3. **The workload script** (`scripts/workload.py`, blueprint S6) drives any
   client's HTTP API. It is written for the native system and reused
   unchanged in phase 3 against the Ray system rebuilt from the tag.
4. **On 31 December (blueprint S9)**, rebuild from the tag in a separate
   worktree (its `uv.lock` pins Ray 2.60.0 and its Dockerfile pins
   `python:3.12-slim`). Measure p50, p95 and p99, startup, and lines per
   mechanism, side by side with S7's native numbers. **Phase 3 is the
   fallback** if the rebuild fails. *(Revised 2026-12-21 with the team's
   availability: every day to the end of 1 January gives room for this inside
   phase 2.)*

## Alternatives considered

### Measure now, before any phase 2 code (this ADR's first version)
- **Pros:** the cluster is known to work today; no rebuild risk.
- **Cons:** ¾ of a person-day, plus the workload script, on the critical track in the first three days.
- **Why not:** the reviewed calendar has no slack for it. The rebuild risk is lower than the schedule risk, since the tag pins every version.

### Keep `ray_runtime` working on `main` as an optional extra (`linkchat[ray]`)
- **Pros:** both runtimes on one core commit; the cleanest comparison.
- **Cons:** every core change in S1 to S5 must keep the Ray adapter green, which is effort spent on the 15% phase during the 50% phase.
- **Why not:** unaffordable in eleven days.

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
- `main` cannot run either system between S1 and S4. S1 temporarily stubs the client's entry point, and S4 restores it.

### Risks
- The tagged image no longer builds or starts in January (a base-image or package-index change). Mitigation: rebuild from the tag in the first days of January, before phase 3 work depends on it. If it fails, record that, and compare against November's measured numbers.

## Assumptions and open questions
- Closed (SDD Q10): the phase 1 submission is `3887ae9`.
