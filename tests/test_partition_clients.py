"""Real clients on two sides of a split, over the fake relays."""

from __future__ import annotations

from pathlib import Path

import pytest

from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import History, MessageState
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import UserId

from .fakes.transport import FakeCluster


def states(client: ChatClient, peer: UserId) -> list[tuple[str, MessageState]]:
    return [(m.text, m.state) for m in client.history.messages(peer)]


@pytest.mark.parametrize("small", [2, 3])
async def test_a_side_confirms_only_with_three_relays_and_healing_delivers_all(
    tmp_path: Path, small: int
) -> None:
    cluster = FakeCluster()
    alice, bob = (
        ChatClient(
            History(tmp_path / f"{name}.db"), cluster.directory(name), cluster.clock
        )
        for name in ("alice", "bob")
    )
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    await alice.publish()
    await bob.publish()

    cluster.partition(["alice", *DEFAULT_RELAY_NAMES[:small]])
    await alice.send(bob.me, "from the small side")
    await bob.send(alice.me, "from the large side")
    await alice.outbox.run_once()
    await bob.outbox.run_once()

    on_small = MessageState.SENT if small >= 3 else MessageState.PENDING
    assert states(alice, bob.me) == [("from the small side", on_small)]
    assert states(bob, alice.me) == [("from the large side", MessageState.SENT)]
    assert await alice.receiver.receive_once(bob.me) == 0
    assert await bob.receiver.receive_once(alice.me) == 0

    cluster.heal()
    await cluster.clock.sleep(60)  # past the wait before the next attempt
    await alice.outbox.run_once()

    assert states(alice, bob.me) == [("from the small side", MessageState.SENT)]
    assert await alice.receiver.receive_once(bob.me) == 1
    assert await bob.receiver.receive_once(alice.me) == 1
    alice.history.close()
    bob.history.close()
