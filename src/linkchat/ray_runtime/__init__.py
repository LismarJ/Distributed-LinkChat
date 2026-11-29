"""The Ray implementation of the core's ports. Phase 1 only.

This is the package phase 2 deletes (ADR-0013). Everything that imports Ray
lives here: the relay actor, the gateway and directory built on actor calls,
the bootstrap script and the metrics.

Holds tasks R3 (`relay_actor.py`, `bootstrap.py`) and R4 (`gateway.py`),
written pre-spike on 2026-11-15 and since verified on real containers: the
restart assumption held (ADR-0011, accepted 2026-11-28). The repair
orchestration (R5-R7) and the supervised loops (R8) run in `relay_actor.py`;
counters are exposed through `status()` rather than Ray metrics (R9).
"""
