"""Whom a relay visits next, and when."""

from __future__ import annotations

import asyncio

from linkchat.core.roster import DEFAULT_RELAY_NAMES, Roster
from linkchat.core.types import Epoch, RelayName
from linkchat.native.relay import RelayNode
from linkchat.native.visits import Visits

from .fakes.transport import FakeCluster

A, B, C = (RelayName(f"relay-{letter}") for letter in "abc")
AT_ONCE_S = 1.0
"""Far less than `NEVER_S`, and enough for a busy computer."""
NEVER_S = 60.0


async def visited(visits: Visits, times: int) -> list[RelayName | None]:
    async with asyncio.timeout(AT_ONCE_S):
        return [await visits.next() for _ in range(times)]


def a_patient_relay(cluster: FakeCluster) -> RelayNode:
    """With a pause between visits far longer than a test waits."""
    first = DEFAULT_RELAY_NAMES[0]
    return RelayNode(
        first,
        Roster.default(),
        cluster.peers(first),
        clock=cluster.clock,
        repair_interval_s=NEVER_S,
    )


async def a_relay_that_sees_one_peer() -> tuple[RelayNode, RelayName, FakeCluster]:
    cluster = FakeCluster()
    peer = DEFAULT_RELAY_NAMES[1]
    cluster.kill(*DEFAULT_RELAY_NAMES[2:])
    node = a_patient_relay(cluster)
    for _ in range(2):
        await node._probe_round()
    return node, peer, cluster


async def test_a_relay_waits_after_it_has_visited_everyone() -> None:
    node, _, _ = await a_relay_that_sees_one_peer()
    async with asyncio.timeout(AT_ONCE_S):
        await node._repair_round()  # it came into view: at once

    waiting = asyncio.ensure_future(node._repair_round())
    await asyncio.sleep(0.02)

    assert not waiting.done()
    waiting.cancel()


async def test_a_peer_that_restarted_is_visited_at_once() -> None:
    """It is empty, and may have to hold what we have."""
    node, peer, cluster = await a_relay_that_sees_one_peer()
    async with asyncio.timeout(AT_ONCE_S):
        await node._repair_round()

    cluster.restart(peer)
    await node._probe_round()

    async with asyncio.timeout(AT_ONCE_S):
        await node._repair_round()


async def test_no_visit_begins_until_the_whole_probe_round_has_answered() -> None:
    """A relay that starts would otherwise repair with one peer in view, and copy its
    mail to a relay that should not hold it."""
    node = a_patient_relay(FakeCluster())
    held = asyncio.Event()
    real, last = node._peers.probe, DEFAULT_RELAY_NAMES[-1]

    async def one_is_slow(peer: RelayName) -> Epoch:
        if peer == last:
            await held.wait()
        return await real(peer)

    node._peers.probe = one_is_slow  # type: ignore[method-assign]
    held.set()
    await node._probe_round()  # one answer each: nobody can be reached yet
    held.clear()
    visiting = asyncio.ensure_future(node._repair_round())
    probing = asyncio.ensure_future(node._probe_round())
    await asyncio.sleep(0.02)

    assert not visiting.done()
    held.set()
    async with asyncio.timeout(AT_ONCE_S):
        await probing
        await visiting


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
