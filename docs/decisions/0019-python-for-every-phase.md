# ADR-0019: Python for every phase, with the examiners' permission

**Status:** accepted · **Date:** 2026-11-28
**Resolves:** [`../planning/methodology-compliance.md`](../planning/methodology-compliance.md) §1.2, the project's largest open risk

## Context

The examiners' *Final Project Methodology* says the native (Ray-free)
implementation "should normally use Go", and that another language "may be
justified when the project domain has a strong reason". Its rule for anything
uncertain is to ask the instructors first and treat silence as no.

Everything after phase 1 assumed Python. [ADR-0013](0013-ray-free-core-for-phase-2.md)
keeps all application logic in `linkchat.core`, a Ray-free package, so that
phase 2 replaces one runtime package and keeps the rest. That package holds
the cryptography, replication, repair, ordering and history, about 2 000
statements. A move to Go would have meant rewriting all of it, plus finding Go
replacements for the X3DH and Double Ratchet libraries adopted in
[ADR-0009](0009-adopt-a-cryptography-library.md).

## Decision

**The whole project stays in Python, in every phase.** The examiners have
given permission, as reported by the team on 2026-11-28.

The condition attached to that permission is the methodology's own: changing
language "cannot be used to hide the required distributed mechanisms behind
another framework". Phase 2 therefore uses plain `asyncio` TCP with our own
framing, membership, failure detection, retries and supervision. It uses no
framework that makes a distributed decision for us. The methodology's
*External infrastructure and libraries* rule applies unchanged: serialization
and cryptography libraries are fine, and anything that picks replicas, detects
failures or reroutes clients is not.

## Consequences

- ADR-0013 pays off as designed. `linkchat.core`, its tests and the fake
  transport carry into phase 2 unchanged; phase 2 adds a native runtime next to
  `ray_runtime` and then removes `ray_runtime`.
- The Ray/native comparison in phase 3 compares the same language on both
  sides, so differences in latency, startup and complexity come from the
  architecture and not from the language. That makes the comparison cleaner.
- We give up what Go would have brought to the relay node: a small static
  binary, fast container start and compiler-checked types. ADR-0002 weighed
  this, and `mypy --strict` partly covers the types.
- **Keep the evidence.** The permission must be on file. Archive the
  examiners' written reply (email or issue comment), or note the date and the
  examiner if it was given orally, so the question cannot be reopened at the
  defence.
