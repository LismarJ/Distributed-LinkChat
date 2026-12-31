# ADR-0019: Python for every phase

**Applies to:** every phase · **Follows from:** [ADR-0002](0002-python-backend-react-frontend.md), [ADR-0013](0013-ray-free-core-for-phase-2.md)

## Context

The examiners' *Final Project Methodology* says the native (Ray-free)
implementation "should normally use Go", and that another language "may be
justified when the project domain has a strong reason". So the choice needs a
reason from the domain, written where the examiners read it.

[ADR-0013](0013-ray-free-core-for-phase-2.md)
keeps all application logic in `linkchat.core`, a Ray-free package, so that
phase 2 replaces one runtime package and keeps the rest. That package holds
the cryptography, replication, repair, ordering and history, about 2 000
statements. A move to Go means rewriting all of it, plus finding Go
replacements for the X3DH and Double Ratchet libraries adopted in
[ADR-0009](0009-adopt-a-cryptography-library.md).

## Decision

**The whole project stays in Python, in every phase.** The domain reason is the
end-to-end encryption. The client core already integrates and tests maintained
Python libraries for X3DH and the Double Ratchet, together with the storage that
keeps their state consistent. Writing that again in another language is the
riskier choice, because an error in it would not show in a demonstration.

The methodology sets one condition: changing
language "cannot be used to hide the required distributed mechanisms behind
another framework". Phase 2 therefore uses plain `asyncio` TCP with our own
framing, membership, failure detection, retries and supervision. It uses no
framework that makes a distributed decision for us. The methodology's
*External infrastructure and libraries* rule applies unchanged: serialization
and cryptography libraries are fine, and anything that picks replicas, detects
failures or reroutes clients is not.

## Consequences

- `linkchat.core`, its tests and the fake transport carry into phase 2, which
  replaces the runtime package and changes placement and repair in the core.
- The Ray/native comparison in phase 3 compares the same language on both
  sides, so differences in latency, startup and complexity come from the
  architecture and not from the language. That makes the comparison cleaner.
- We give up what Go would have brought to the relay node: a small static
  binary, fast container start and compiler-checked types. ADR-0002 weighed
  this, and `mypy --strict` partly covers the types.
