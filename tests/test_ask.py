"""Asking every relay the same thing at once."""

from __future__ import annotations

import asyncio

import pytest

from linkchat.core.ask import ask_every_relay
from linkchat.core.ports import RelayGateway
from linkchat.core.roster import DEFAULT_RELAY_NAMES

from .fakes.transport import FakeCluster

FIRST, SECOND, THIRD = DEFAULT_RELAY_NAMES[:3]


async def records_of(relay: RelayGateway) -> int:
    return (await relay.status()).records


async def test_the_answers_come_by_name_and_silence_leaves_no_entry() -> None:
    cluster = FakeCluster()
    cluster.kill(SECOND)
    answers = await ask_every_relay(cluster.directory(), records_of)
    assert answers == {name: 0 for name in DEFAULT_RELAY_NAMES if name != SECOND}


async def test_only_the_named_relays_are_asked() -> None:
    answers = await ask_every_relay(
        FakeCluster().directory(), records_of, among=[THIRD, FIRST]
    )
    assert list(answers) == [THIRD, FIRST]


async def test_none_is_an_answer() -> None:
    async def nothing(relay: RelayGateway) -> None:
        await relay.status()

    answers = await ask_every_relay(FakeCluster().directory(), nothing)
    assert answers == dict.fromkeys(DEFAULT_RELAY_NAMES)


async def test_a_bug_with_one_relay_is_logged_and_hides_no_other_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    asked = 0

    async def fails_once(relay: RelayGateway) -> int:
        nonlocal asked
        asked += 1
        if asked == 1:
            raise KeyError("a bug, not a relay that is down")
        return await records_of(relay)

    answers = await ask_every_relay(FakeCluster().directory(), fails_once)
    assert len(answers) == len(DEFAULT_RELAY_NAMES) - 1
    [line] = [r for r in caplog.records if r.levelname == "ERROR"]
    assert line.exc_info is not None


async def test_they_are_asked_at_the_same_time() -> None:
    together = asyncio.Barrier(len(DEFAULT_RELAY_NAMES))

    async def wait_for_the_others(relay: RelayGateway) -> int:
        async with asyncio.timeout(1):
            return await together.wait()

    answers = await ask_every_relay(FakeCluster().directory(), wait_for_the_others)
    assert len(answers) == len(DEFAULT_RELAY_NAMES)
