"""A background loop survives a bad round, and gives up after too many in a row."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from linkchat.core.loops import MAX_LOOP_FAILURES, supervise

from .fakes.transport import ManualClock


def rounds(*outcomes: bool) -> Callable[[], Awaitable[None]]:
    """A round that fails where `outcomes` says False, then stops the loop."""
    left = list(outcomes)

    async def one() -> None:
        if not left:
            raise asyncio.CancelledError
        if not left.pop(0):
            raise RuntimeError("bad round")

    return one


async def run(last_ok: dict[str, float], *outcomes: bool) -> None:
    await supervise("sweep", rounds(*outcomes), 0, clock=ManualClock(5), last_ok=last_ok)


async def test_a_failed_round_does_not_stop_the_loop() -> None:
    last_ok: dict[str, float] = {}
    with pytest.raises(asyncio.CancelledError):
        await run(last_ok, False, True)
    assert last_ok == {"sweep": 5}


async def test_only_a_completed_round_is_recorded() -> None:
    last_ok: dict[str, float] = {}
    with pytest.raises(asyncio.CancelledError):
        await run(last_ok, False)
    assert last_ok == {}


async def test_too_many_failures_in_a_row_raise() -> None:
    with pytest.raises(RuntimeError):
        await run({}, *[False] * MAX_LOOP_FAILURES)


async def test_a_success_resets_the_count() -> None:
    nearly = [False] * (MAX_LOOP_FAILURES - 1)
    with pytest.raises(asyncio.CancelledError):
        await run({}, *nearly, True, *nearly)
