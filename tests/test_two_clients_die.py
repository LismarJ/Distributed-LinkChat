"""Both clients die at the same moment, half way through their work.

The fuzz tests only take relays down. Here the relays stay up and each client must come
back from its own disk. Whatever it was doing when it died, in the end every message is
`sent` and shown exactly once, in the same order on both sides.
"""

from __future__ import annotations

import asyncio
import random
from pathlib import Path

import pytest

from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import MessageState
from linkchat.core.types import UserId

from .chats import a_pair, assert_delivered_exactly_once
from .fakes.transport import FakeCluster

SEEDS = 40
DEATHS = 5
"""How many times both clients die in each run."""

LONGEST_LIFE = 25
"""The most turns of the event loop that a client gets before it dies."""

QUIET_ROUNDS = 20
"""Rounds with nobody dying, enough for everything to be sent, read and deleted."""


async def _work_and_die(alice: ChatClient, bob: ChatClient, rng: random.Random) -> None:
    """Both send and read at once, and are cut off together at a random point."""
    tasks = [
        asyncio.create_task(work)
        for me, peer in ((alice, bob), (bob, alice))
        for work in (me.outbox.run_once(), me.receiver.receive_once(peer.me))
    ]
    for _ in range(rng.randint(0, LONGEST_LIFE)):
        await asyncio.sleep(0)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for client in (alice, bob):
        await client.stop()  # what waits in the background dies too
        client.history.close()


def _states(client: ChatClient, peer: UserId) -> list[MessageState]:
    return [m.state for m in client.history.messages(peer) if m.outgoing]


@pytest.mark.parametrize("seed", range(SEEDS))
async def test_two_clients_that_die_together_lose_and_repeat_nothing(
    tmp_path: Path, rng: random.Random
) -> None:
    cluster = FakeCluster()
    alice, bob = a_pair(tmp_path, cluster)
    ids = (alice.me, bob.me)
    await alice.publish()
    await bob.publish()

    written = 0
    for _ in range(DEATHS):
        for sender, reader in ((alice, bob), (bob, alice)):
            for _ in range(rng.randint(1, 4)):
                written += 1
                await sender.send(reader.me, f"{written:03d}")
        await _work_and_die(alice, bob, rng)
        alice, bob = a_pair(tmp_path, cluster)  # from the same two files
        assert (alice.me, bob.me) == ids

    for _ in range(QUIET_ROUNDS):
        for me, peer in ((alice, bob), (bob, alice)):
            await me.outbox.run_once()
            await me.receiver.receive_once(peer.me)
        await cluster.clock.sleep(5.0)

    for sender, reader in ((alice, bob), (bob, alice)):
        assert set(_states(sender, reader.me)) == {MessageState.SENT}
        assert_delivered_exactly_once(sender, reader)
    shown = [
        [display.message.text for display in me.ordered_messages(peer.me)]
        for me, peer in ((alice, bob), (bob, alice))
    ]
    assert shown[0] == shown[1]
    assert len(shown[0]) == written
    held = {name: len(store) for name, store in cluster.stores.items() if len(store)}
    assert not held, f"everything was read, and relays still hold mail: {held}"
