"""Random partitions and failures, with repair between them.

Two real clients write to each other while the network splits in the four shapes and
relays lose what they hold. Each seed goes through a few storms. After each one the
network heals, and the relays get a fixed number of sweeps to repair themselves. Then:

1. **Repair says when it has finished**, in the words of the freeze, section 6.3;
2. **it is right**: every record that is still somewhere is on three relays or more, and
   so is every `sent` message that has not arrived. The test counts the copies itself;
3. at the end, every `sent` message is shown exactly once and in order, and no relay
   keeps anything.

**The fault model.** At most two relays lose what they hold between two repairs. After
every storm two more do, as soon as repair says that it has finished: two holders of the
record with the fewest copies. So repair that stops at two copies loses messages here.
Links fail without any limit: that must cost time only.

Seeds are fixed and also give the keys, so a run that fails fails again.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from pathlib import Path

import pytest

from linkchat.core.client.client import ChatClient
from linkchat.core.constants import MAX_FAILURES, WRITE_COPIES
from linkchat.core.crypto.sessions import NoBundle
from linkchat.core.envelope import envelope_id
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import RelayState
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import EnvelopeId, MailboxId, RelayName

from .chats import (
    a_pair,
    arrived,
    assert_delivered_exactly_once,
    assert_shown_in_order,
    confirmed,
)
from .conftest import seed_the_keys
from .fakes.transport import FakeCluster

SEEDS = 48
STORMS = 3
STEPS = 8
"""In each storm. A step can change the shape or hit a relay, and the clients go on."""

SWEEPS = 4
"""How often every relay may visit every other before repair must have finished."""

SENDER_LIMIT = 8
"""Records a client can leave in one mailbox, instead of 1 000. Repair goes past it."""

DRAIN_ROUNDS = 40
EVERYONE = ("alice", "bob", *DEFAULT_RELAY_NAMES)


# -- the four shapes --------------------------------------------------------


def _split(cluster: FakeCluster, rng: random.Random) -> None:
    names = rng.sample(EVERYONE, len(EVERYONE))
    cut = rng.randint(2, len(names) - 2)
    cluster.partition(names[:cut], names[cut:])


def _bridge(cluster: FakeCluster, rng: random.Random) -> None:
    middle, *names = rng.sample(EVERYONE, len(EVERYONE))
    cut = rng.randint(2, len(names) - 2)
    cluster.bridge(middle, names[:cut], names[cut:])


def _ring(cluster: FakeCluster, rng: random.Random) -> None:
    cluster.ring_of_majorities()


def _one_way(cluster: FakeCluster, rng: random.Random) -> None:
    cluster.heal()
    for _ in range(rng.randint(5, 20)):
        cluster.cut(*rng.sample(EVERYONE, 2))


SHAPES: tuple[Callable[[FakeCluster, random.Random], None], ...] = (
    _split,
    _bridge,
    _ring,
    _one_way,
)


# -- the storm --------------------------------------------------------------


class _Storm:
    """One seed: the cluster, the two clients, and what happens to them."""

    def __init__(self, tmp_path: Path, rng: random.Random) -> None:
        self.rng = rng
        self.cluster = _a_cluster()
        self.alice, self.bob = a_pair(tmp_path, self.cluster)
        self._sent = 0
        self._hit: set[RelayName] = set()
        """Relays that lost what they hold since the last repair."""

    async def rage(self, first: Callable[[FakeCluster, random.Random], None]) -> None:
        first(self.cluster, self.rng)
        for _ in range(STEPS):
            if self.rng.random() < 0.3:
                self.rng.choice(SHAPES)(self.cluster, self.rng)
            await self._maybe_hit()
            await self._talk()
            await self.cluster.probe_once()
            if self.rng.random() < 0.5:
                await self.cluster.repair()
            await self.cluster.clock.sleep(self.rng.uniform(0.5, 3.0))

    async def _maybe_hit(self) -> None:
        """A relay loses everything, and often stays down until the network heals."""
        for name in sorted(self.cluster.faults.killed):
            if self.rng.random() < 0.1:
                await self._bring_back(name)
        if len(self._hit) < MAX_FAILURES and self.rng.random() < 0.4:
            self._wipe(self.rng.choice(self._victims()))

    def _wipe(self, name: RelayName) -> None:
        self._hit.add(name)
        self.cluster.restart(name)
        _limit_senders(self.cluster, name)  # The new process has the default limit.
        self.cluster.kill(name)

    def _victims(self) -> list[RelayName]:
        """Relays that hold mail nobody has read yet, or any if there is none."""
        whole = [n for n in DEFAULT_RELAY_NAMES if n not in self._hit]
        waiting = [n for n in whole if len(self.cluster.stores[n])]
        return waiting or whole

    async def _bring_back(self, name: RelayName) -> None:
        self.cluster.revive(name)
        await self.cluster.sync(name)

    async def _talk(self) -> None:
        for sender, reader in ((self.alice, self.bob), (self.bob, self.alice)):
            for _ in range(self.rng.randint(0, 3)):
                self._sent += 1
                try:
                    await sender.send(reader.me, f"{self._sent:04d}")
                except NoBundle:
                    break  # It reaches no relay that has the other's keys.
            await sender.outbox.run_once()
            # Mail that nobody reads is the only mail a failure can threaten.
            if self.rng.random() < 0.3:
                await reader.receiver.receive_once(sender.me)

    async def calm(self) -> None:
        """The network heals. The relays that are down stay down, so the others have to
        make every missing copy without them."""
        self.cluster.heal()
        await _repair_everything(self.cluster)
        self._check_copies()

        # At once, while the others are still down: a relay that starts collects its
        # share again, and that would hide a copy that repair did not make.
        self._strike()
        self._check_nothing_is_lost()

        for name in sorted(self.cluster.faults.killed):
            await self._bring_back(name)
        await _repair_everything(self.cluster)
        self._check_copies()
        self._hit = set()

    def _strike(self) -> None:
        """The worst two failures there are: two holders of the scarcest record."""
        holders = _holders(self.cluster)
        if holders:
            scarcest = min(sorted(holders), key=lambda key: len(holders[key]))
            for name in holders[scarcest][:MAX_FAILURES]:
                self._wipe(name)

    def _check_copies(self) -> None:
        holders = _holders(self.cluster)
        few = {
            key[1][:8]: len(on) for key, on in holders.items() if len(on) < WRITE_COPIES
        }
        assert not few, f"repair said it had finished, with copies missing: {few}"

    def _check_nothing_is_lost(self) -> None:
        holders = _holders(self.cluster)
        for sender, reader in ((self.alice, self.bob), (self.bob, self.alice)):
            read = {m.envelope_id for m in arrived(reader, sender.me)}
            mailbox = sender.history.send_mailbox(reader.me)
            lost = [
                m.text
                for m in confirmed(sender, reader.me)
                if m.envelope_id not in read and (mailbox, m.envelope_id) not in holders
            ]
            assert not lost, f"confirmed, not read, and on no relay: {lost}"

    async def finish(self) -> None:
        await _drain(self.cluster, self.alice, self.bob)


def _a_cluster() -> FakeCluster:
    cluster = FakeCluster()
    for name in DEFAULT_RELAY_NAMES:
        _limit_senders(cluster, name)
    return cluster


def _limit_senders(cluster: FakeCluster, name: RelayName) -> None:
    store = MailboxStore(
        name,
        DEFAULT_RELAY_NAMES,
        cluster.clock,
        max_records_per_mailbox=SENDER_LIMIT,
    )
    cluster.give_store(name, store)


def _holders(
    cluster: FakeCluster,
) -> dict[tuple[MailboxId, EnvelopeId], list[RelayName]]:
    """The live relays that hold each message, by the id its clients give it."""
    holders: dict[tuple[MailboxId, EnvelopeId], list[RelayName]] = {}
    for name, store in cluster.stores.items():
        if name not in cluster.faults.killed:
            for mailbox, ids in store.held().items():
                for record in store.records(mailbox, ids):
                    message = envelope_id(record.envelope)
                    holders.setdefault((mailbox, message), []).append(name)
    return holders


async def _repair_everything(cluster: FakeCluster) -> None:
    await cluster.probe_until_settled()
    for _ in range(SWEEPS):
        await cluster.repair()
        if await _converged(cluster):
            return
    raise AssertionError(f"not repaired after {SWEEPS} sweeps: {await _short(cluster)}")


async def _short(cluster: FakeCluster) -> dict[RelayName, int]:
    return {
        name: (await cluster.nodes[name].status()).under_replicated
        for name in DEFAULT_RELAY_NAMES
        if name not in cluster.faults.killed
    }


async def _converged(cluster: FakeCluster) -> bool:
    """What a script checks from outside (freeze, section 6.3)."""
    up = [n for n in DEFAULT_RELAY_NAMES if n not in cluster.faults.killed]
    for name in up:
        status = await cluster.nodes[name].status()
        others = [peer for peer in up if peer != name]
        if not (
            status.state is RelayState.READY
            and {p for p, seen in status.reachable.items() if seen} == set(others)
            and all(status.peer_epochs[peer] == cluster.epochs[peer] for peer in others)
            and status.under_replicated == 0
        ):
            return False
    return True


async def _drain(cluster: FakeCluster, alice: ChatClient, bob: ChatClient) -> None:
    """Both clients stay online until everything is sent, read and deleted."""
    for _ in range(DRAIN_ROUNDS):
        for client, peer in ((alice, bob), (bob, alice)):
            await client.outbox.run_once()
            await client.receiver.receive_once(peer.me)
        await cluster.probe_once()
        await cluster.repair()
        waiting = alice.history.next_due() or bob.history.next_due()
        if waiting is None and not any(map(len, cluster.stores.values())):
            break
        await cluster.clock.sleep(5.0)

    for sender, reader in ((alice, bob), (bob, alice)):
        assert confirmed(sender, reader.me), "nothing was confirmed: nothing was tested"
        assert_delivered_exactly_once(sender, reader)
        assert_shown_in_order(sender, reader)
    held = {name: len(store) for name, store in cluster.stores.items() if len(store)}
    assert not held, f"everything was read, and relays still hold mail: {held}"


@pytest.mark.parametrize("seed", range(SEEDS))
async def test_partitions_and_failures_lose_nothing_that_was_confirmed(
    tmp_path: Path, seed: int, rng: random.Random
) -> None:
    storm = _Storm(tmp_path, rng)
    await storm.alice.publish()
    await storm.bob.publish()
    await storm.cluster.probe_until_settled()

    for number in range(STORMS):
        await storm.rage(SHAPES[(seed + number) % len(SHAPES)])
        await storm.calm()
    await storm.finish()


async def test_a_seed_repeats_its_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without this, a seed that fails may pass the next time."""
    runs = []
    for number in range(2):
        seed_the_keys(0, monkeypatch)
        (folder := tmp_path / str(number)).mkdir()
        cluster = _a_cluster()
        alice, bob = a_pair(folder, cluster)
        await alice.publish()
        await bob.publish()
        for text in ("one", "two"):
            await alice.send(bob.me, text)
        await alice.outbox.run_once()
        runs.append(_holders(cluster))
    assert runs[0] == runs[1]


async def test_a_death_that_nobody_noticed_is_not_repaired() -> None:
    """The views still count the dead relay, so a script must not go on and kill
    two more."""
    cluster = FakeCluster()
    await cluster.probe_until_settled()
    assert await _converged(cluster)

    cluster.kill(DEFAULT_RELAY_NAMES[0])

    assert not await _converged(cluster)


# -- the mailbox that fills on both sides -----------------------------------


@pytest.mark.parametrize("seed", range(len(DEFAULT_RELAY_NAMES)))
async def test_a_mailbox_that_filled_on_both_sides_merges(
    tmp_path: Path, rng: random.Random
) -> None:
    """Each side takes as much of Alice's mail as a sender may leave. Together that is
    twice the limit, and every message was confirmed, so repair must bring it all to
    the three relays (rule 3)."""
    cluster = _a_cluster()
    alice, bob = a_pair(tmp_path, cluster)
    await alice.publish()
    await bob.publish()

    names = rng.sample(DEFAULT_RELAY_NAMES, len(DEFAULT_RELAY_NAMES))
    for number, side in enumerate((names[:3], names[3:])):
        cluster.partition(["alice", *side])
        for text in range(SENDER_LIMIT):
            await alice.send(bob.me, f"{number}{text:03d}")
        await alice.outbox.run_once()
    assert len(confirmed(alice, bob.me)) == 2 * SENDER_LIMIT

    cluster.heal()
    await _repair_everything(cluster)
    holders = _holders(cluster)
    assert len(holders) == 2 * SENDER_LIMIT
    assert min(map(len, holders.values())) >= WRITE_COPIES

    await bob.send(alice.me, "all of it?")
    await _drain(cluster, alice, bob)
    assert len(arrived(bob, alice.me)) == 2 * SENDER_LIMIT
