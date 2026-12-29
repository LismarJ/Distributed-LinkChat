"""An outsider stores a genuine envelope again, to expire sooner than its sender said.

Whoever knows two user ids can read the mailbox between them and store in it. A copy that
goes away in a minute must not count as one of the three that make a message `sent`, and
repair must not take it for the real one.
"""

from __future__ import annotations

import contextlib
import dataclasses
from pathlib import Path

import pytest

from linkchat.core.client.mailbox_ids import mailbox_for
from linkchat.core.ports import Record, RelayError
from linkchat.core.ring import preference_list
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import RelayName

from .chats import a_pair, arrived, assert_delivered_exactly_once, confirmed
from .conftest import expiring
from .fakes.clock import FakeClock
from .fakes.transport import FakeCluster


def under_its_old_id(record: Record, expires_at: float) -> Record:
    return dataclasses.replace(record, expires_at=expires_at)


@pytest.fixture(params=[under_its_old_id, expiring])
def sooner(request):
    """How the outsider makes a copy that expires sooner."""
    return request.param


async def plant(cluster: FakeCluster, record: Record, *relays: RelayName) -> None:
    for name in relays:
        with contextlib.suppress(RelayError):  # refused is one good answer
            await cluster.directory("outsider").gateway(name).store(record)


def wait(cluster: FakeCluster, seconds: float) -> None:
    """Time goes by, and the relays drop what has expired."""
    assert isinstance(cluster.clock, FakeClock)
    cluster.clock.advance(seconds)
    for name in cluster._running():
        cluster.nodes[name]._store.expire()


async def test_a_planted_copy_does_not_make_a_message_sent(
    tmp_path: Path, sooner
) -> None:
    """Two relays have it and the third has a copy that is about to go."""
    cluster = FakeCluster()
    alice, bob = a_pair(tmp_path, cluster)
    await bob.publish()
    mailbox = mailbox_for(alice.me, bob.me)
    first, second, third, *others = preference_list(mailbox, DEFAULT_RELAY_NAMES)
    cluster.kill(third, *others)
    await alice.send(bob.me, "hello")
    await alice.outbox.run_once()
    assert not confirmed(alice, bob.me)

    [record] = await cluster.directory("outsider").gateway(first).fetch(mailbox)
    cluster.revive(third, *others)
    await plant(cluster, sooner(record, cluster.clock.now() + 60), third)
    wait(cluster, 31)
    await alice.outbox.run_once()
    assert confirmed(alice, bob.me)

    cluster.kill(first, second)
    wait(cluster, 60)
    await bob.receiver.receive_once(alice.me)
    assert_delivered_exactly_once(alice, bob)


async def test_repair_does_not_take_a_planted_copy_for_the_real_one(
    tmp_path: Path, sooner
) -> None:
    """The three relays that have it die one at a time, with a repair in between."""
    cluster = FakeCluster()
    alice, bob = a_pair(tmp_path, cluster)
    await bob.publish()
    await cluster.probe_until_settled()
    await alice.send(bob.me, "hello")
    await alice.outbox.run_once()
    mailbox = mailbox_for(alice.me, bob.me)
    first, second, third, *stand_ins = preference_list(mailbox, DEFAULT_RELAY_NAMES)
    [record] = await cluster.directory("outsider").gateway(first).fetch(mailbox)
    await plant(cluster, sooner(record, cluster.clock.now() + 3600), *stand_ins)

    for name in (first, second, third):
        cluster.kill(name)
        await cluster.probe_until_settled()
        await cluster.repair()
        await cluster.repair()
    wait(cluster, 3601)

    await bob.receiver.receive_once(alice.me)
    assert_delivered_exactly_once(alice, bob)


async def test_a_planted_copy_read_first_hides_nothing(tmp_path: Path, sooner) -> None:
    """Same message, so it has the same place in the conversation, and no copy stays."""
    cluster = FakeCluster()
    alice, bob = a_pair(tmp_path, cluster)
    await alice.publish()
    await bob.publish()
    for text in ("1", "2", "3"):
        await alice.send(bob.me, text)
        wait(cluster, 0.01)
    await alice.outbox.run_once()
    mailbox = mailbox_for(alice.me, bob.me)
    [first, *_] = (
        await cluster.directory("outsider")
        .gateway(preference_list(mailbox, DEFAULT_RELAY_NAMES)[0])
        .fetch(mailbox)
    )
    planted = sooner(first, cluster.clock.now() + 3600)
    await plant(cluster, planted, *DEFAULT_RELAY_NAMES)

    await bob.receiver.receive_once(alice.me)

    assert len(arrived(bob, alice.me)) == 3
    shown = bob.ordered_messages(alice.me)
    assert [(d.message.text, d.after_gap) for d in shown] == [
        ("1", False),
        ("2", False),
        ("3", False),
    ]
    assert not any(store.ids(mailbox) for store in cluster.stores.values())
