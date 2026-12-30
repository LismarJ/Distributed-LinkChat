"""Running a background loop for as long as the process lives.

An unhandled exception in an asyncio task does not stop the process, so a loop
that died would leave a relay that answers calls while silently doing none of its
upkeep. Every round is therefore guarded, and a loop that keeps failing raises:
a relay that restarts empty and refills is better than one that looks healthy
with a broken duty.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .ports import Clock

log = logging.getLogger(__name__)

MAX_LOOP_FAILURES = 10
"""Consecutive failed rounds before a loop gives up.

Enough to ride out a transient fault, few enough to surface a real bug during a
demonstration.
"""


async def supervise(
    name: str,
    round_fn: Callable[[], Awaitable[None]],
    interval_s: float,
    *,
    clock: Clock,
    last_ok: dict[str, float],
) -> None:
    """Run `round_fn` every `interval_s`, until cancelled or it keeps failing.

    `last_ok[name]` is when a round last completed, so `status` can show a loop
    that has stopped working. After `MAX_LOOP_FAILURES` failures in a row the
    last error is raised.
    """
    failures = 0
    while True:
        await asyncio.sleep(interval_s)
        try:
            await round_fn()
        except Exception as exc:
            failures += 1
            log.warning(
                "loop.failed",
                exc_info=exc,  # the formatter writes the type and the line, not the text
                extra={
                    "fields": {
                        "loop": name,
                        "error": type(exc).__name__,
                        "in_a_row": failures,
                    }
                },
            )
            if failures >= MAX_LOOP_FAILURES:
                raise
            continue
        failures = 0
        last_ok[name] = clock.now()
