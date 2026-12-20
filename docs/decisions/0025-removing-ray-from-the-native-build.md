# ADR-0025: Removing Ray from the native build, keeping phase 1 runnable

**Index:** [`../design/native-architecture-decisions.md`](../design/native-architecture-decisions.md)

## Context

The methodology forbids Ray as a runtime dependency of the final-project
implementation. Phase 3 compares the Ray and native versions (startup,
latency, recovery, complexity), so the phase 1 system must still build and
run during phase 3.

## Decision

1. **Tag the commit submitted for phase 1** (`phase-1-submission`) before
   anything is removed. Phase 3 rebuilds it from the tag, in a separate
   worktree, with its own image tag (`linkchat:ray`).
2. **The native runtime is a new package**, `linkchat.native_runtime`, next to
   `ray_runtime` while it is being built.
3. **When the native system passes the scenarios**, `ray_runtime`, the head
   and Ray job scripts and the `ray` dependency are removed from `main`.
4. **A test fails the build** if `ray` appears in the project's dependencies or
   is importable from any module under `linkchat`, extending the existing
   Ray-free guard on `core/`.

## Consequences

- The submitted native image contains no Ray, verifiably.
- Phase 3 measures phase 1 from exactly what was submitted.
- Between steps 2 and 3 both runtimes coexist on `main`. The scripts select
  one with a variable, and nothing native imports Ray.
