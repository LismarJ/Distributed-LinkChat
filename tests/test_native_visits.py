"""Whom a relay visits next, and when."""

from __future__ import annotations

import asyncio

from linkchat.core.types import RelayName
from linkchat.native.visits import Visits

A, B, C = (RelayName(f"relay-{letter}") for letter in "abc")
AT_ONCE_S = 1.0
"""Far less than `NEVER_S`, and enough for a busy computer."""
NEVER_S = 60.0


async def visited(visits: Visits, times: int) -> list[RelayName | None]:
    async with asyncio.timeout(AT_ONCE_S):
        return [await visits.next() for _ in range(times)]


async def test_every_peer_has_its_turn() -> None:
    visits = Visits({A: True, B: True, C: True}, 0.001)
    assert await visited(visits, 7) == [A, B, C, A, B, C, A]


async def test_a_peer_that_cannot_be_reached_loses_its_turn() -> None:
    reachable = {A: True, B: False, C: True}
    visits = Visits(reachable, 0.001)
    assert await visited(visits, 3) == [A, C, A]
    reachable[B] = True
    assert await visited(visits, 1) == [B]  # it has waited longest


async def test_there_is_no_one_to_visit() -> None:
    assert await visited(Visits({A: False}, 0.001), 2) == [None, None]


async def test_a_visit_waits_for_its_time() -> None:
    visits = Visits({A: True}, 0.1)
    started = asyncio.get_running_loop().time()
    await visits.next()
    await visits.next()
    assert asyncio.get_running_loop().time() - started > 0.12


async def test_after_a_change_every_peer_is_visited_at_once_and_then_it_waits() -> None:
    visits = Visits({A: True, B: False, C: True}, NEVER_S)
    visits.hurry()
    assert await visited(visits, 2) == [A, C]

    waiting = asyncio.ensure_future(visits.next())
    await asyncio.sleep(0.02)
    assert not waiting.done()
    visits.hurry()  # a change ends the pause too
    async with asyncio.timeout(AT_ONCE_S):
        assert await waiting == A


async def test_a_change_during_the_visits_starts_them_again() -> None:
    visits = Visits({A: True, B: True}, NEVER_S)
    visits.hurry()
    assert await visited(visits, 1) == [A]
    visits.hurry()
    assert await visited(visits, 2) == [B, A]


async def test_a_change_that_leaves_no_one_to_visit_does_not_spin() -> None:
    visits = Visits({A: False}, NEVER_S)
    visits.hurry()
    assert await visited(visits, 1) == [None]
    waiting = asyncio.ensure_future(visits.next())
    await asyncio.sleep(0.02)
    assert not waiting.done()
    waiting.cancel()
