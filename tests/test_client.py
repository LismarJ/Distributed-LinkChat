"""Two clients exchange end-to-end encrypted messages through the (fake) relays."""

from __future__ import annotations

import asyncio
import functools
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from linkchat.core.client import client as client_module
from linkchat.core.client.client import ChatClient
from linkchat.core.client.history import History, MessageState
from linkchat.core.clock import SystemClock
from linkchat.core.constants import CHUNK_RECORDS
from linkchat.core.crypto import suite
from linkchat.core.crypto.acks import identity_signer, sign_ack
from linkchat.core.crypto.sessions import NoBundle, RelaysUnavailable
from linkchat.core.envelope import ENVELOPE_SIZE, envelope_id, record_id
from linkchat.core.mailbox_ids import mailbox_for
from linkchat.core.payload import Clock2, Payload
from linkchat.core.ports import CredentialRejected, Record
from linkchat.core.replication import SendResult, send_to_three
from linkchat.core.ring import primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import EnvelopeId, UserId

from .fakes.clock import FakeClock
from .fakes.transport import FakeCluster


class Relays:
    """The fake cluster, plus a log of every record a client stored on it."""

    def __init__(self) -> None:
        self.cluster = FakeCluster()
        self.stored: list[Record] = []

    async def naive_send(self, record: Record) -> SendResult:
        """Stores on the three primaries only. Enough until R5 exists."""
        self.stored.append(record)
        directory = self.cluster.directory()
        names = primaries(record.mailbox_id, DEFAULT_RELAY_NAMES)
        await asyncio.gather(*(directory.gateway(n).store(record) for n in names))
        return SendResult(confirmed_relays=tuple(names))

    async def hold_only(self, record: Record) -> SendResult:
        """Confirms without storing: the test places the record itself."""
        self.stored.append(record)
        return SendResult(
            confirmed_relays=tuple(primaries(record.mailbox_id, DEFAULT_RELAY_NAMES))
        )


def make_client(path: Path, relays: Relays, send=None) -> ChatClient:
    return ChatClient(
        History(path),
        relays.cluster.directory(),
        relays.cluster.clock,
        send=send or relays.naive_send,
    )


async def two_friends(tmp_path: Path, relays: Relays) -> tuple[ChatClient, ChatClient]:
    alice = make_client(tmp_path / "alice.db", relays)
    bob = make_client(tmp_path / "bob.db", relays)
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    await alice.publish()
    await bob.publish()
    return alice, bob


async def until(condition: Callable[[], bool], limit_s: float = 5.0) -> None:
    deadline = time.monotonic() + limit_s
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting"
        await asyncio.sleep(0.01)


def texts(client: ChatClient, peer) -> list[str]:
    return [m.text for m in client.history.messages(peer)]


# -- the ordinary path --------------------------------------------------------------


def test_the_contacts_are_whom_the_user_added(tmp_path) -> None:
    client = make_client(tmp_path / "alice.db", Relays())
    assert client.contacts() == []

    client.add_contact(UserId("b" * 64))

    assert client.contacts() == ["b" * 64]


def test_a_closed_client_leaves_its_folder_to_the_next(tmp_path) -> None:
    client = make_client(tmp_path / "alice.db", Relays())
    me = client.me

    client.close()

    with pytest.raises(sqlite3.ProgrammingError):
        client.contacts()
    again = make_client(tmp_path / "alice.db", Relays())
    assert again.me == me
    again.close()


async def test_contacts_use_one_mailbox_per_direction(tmp_path) -> None:
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)

    eid = await alice.send(bob.me, "hola")

    [item] = alice.history.due_outbox(now=1e12)
    assert item.envelope_id == eid
    assert item.mailbox_id == mailbox_for(alice.me, bob.me)
    assert alice.history.recv_mailbox(bob.me) == mailbox_for(bob.me, alice.me)


async def test_full_encrypted_exchange_through_relays(tmp_path) -> None:
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)
    await alice.start()
    await bob.start()

    await alice.send(bob.me, "hola bob")
    await until(lambda: texts(bob, alice.me) == ["hola bob"])
    await bob.send(alice.me, "hola alice")
    await until(lambda: texts(alice, bob.me) == ["hola bob", "hola alice"])
    await until(lambda: alice.history.next_due() is None)
    await alice.stop()
    await bob.stop()

    states = {m.text: m.state for m in alice.history.messages(bob.me)}
    assert states == {"hola bob": MessageState.SENT, "hola alice": MessageState.RECEIVED}


async def test_relays_only_ever_see_fixed_size_ciphertext(tmp_path) -> None:
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)
    secrets = ["short", "a much longer message " * 20, "hola bob"]

    for text in secrets:
        await alice.send(bob.me, text)
    await alice.outbox.run_once()

    assert len(relays.stored) == len(secrets)
    for record in relays.stored:
        assert len(record.envelope) == ENVELOPE_SIZE
        assert not any(text.encode()[:8] in record.envelope for text in secrets)


async def test_the_first_message_needs_the_peers_bundle(tmp_path) -> None:
    relays = Relays()
    alice = make_client(tmp_path / "alice.db", relays)
    bob = make_client(tmp_path / "bob.db", relays)  # has not published yet
    alice.add_contact(bob.me)

    with pytest.raises(NoBundle):
        await alice.send(bob.me, "anyone?")
    assert texts(alice, bob.me) == []

    await bob.publish()
    await alice.send(bob.me, "now")
    assert texts(alice, bob.me) == ["now"]


async def test_no_relay_answering_is_not_mistaken_for_no_bundle(tmp_path) -> None:
    """Every relay down: still a `NoBundle` to old callers, but a distinct one."""
    relays = Relays()
    alice = make_client(tmp_path / "alice.db", relays)
    bob = make_client(tmp_path / "bob.db", relays)
    alice.add_contact(bob.me)
    await bob.publish()
    relays.cluster.kill(*DEFAULT_RELAY_NAMES)

    with pytest.raises(RelaysUnavailable) as raised:
        await alice.send(bob.me, "anyone?")
    assert isinstance(raised.value, NoBundle)
    assert texts(alice, bob.me) == []

    relays.cluster.revive(*DEFAULT_RELAY_NAMES)
    await alice.send(bob.me, "now")
    assert texts(alice, bob.me) == ["now"]


# -- restarts and backlogs ------------------------------------------------------------


async def test_a_restart_mid_conversation(tmp_path) -> None:
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)
    await alice.send(bob.me, "before")
    await alice.outbox.run_once()
    await bob.receiver.receive_once(alice.me)
    await bob.send(alice.me, "reply")
    await bob.outbox.run_once()
    await alice.receiver.receive_once(bob.me)

    alice.history.close()
    alice = make_client(tmp_path / "alice.db", relays)  # same file, new process

    await alice.send(bob.me, "after")
    await alice.outbox.run_once()
    await bob.receiver.receive_once(alice.me)
    assert texts(bob, alice.me) == ["before", "reply", "after"]
    assert len(alice.channel.sessions.sessions_with(bob.me)) == 1


async def test_a_backlog_is_read_in_ratchet_order(tmp_path) -> None:
    """Bob was offline for 30 messages, and the relays hand them back newest first."""
    relays = Relays()
    alice = make_client(tmp_path / "alice.db", relays, send=relays.hold_only)
    bob = make_client(tmp_path / "bob.db", relays)
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    await bob.publish()
    for n in range(30):
        await alice.send(bob.me, f"m{n:02d}")
    await alice.outbox.run_once()

    directory = relays.cluster.directory()
    for record in reversed(relays.stored):
        for name in primaries(record.mailbox_id, DEFAULT_RELAY_NAMES):
            await directory.gateway(name).store(record)

    assert await bob.receiver.receive_once(alice.me) == 30
    assert texts(bob, alice.me) == [f"m{n:02d}" for n in range(30)]


async def test_a_held_message_is_announced_again_when_released(tmp_path) -> None:
    """A message held behind a lost one shows by itself later: the UI must hear of it."""
    relays = Relays()
    alice = make_client(tmp_path / "alice.db", relays, send=relays.hold_only)
    # A real clock: the manual one would jump the hold the moment anyone sleeps.
    bob = ChatClient(
        History(tmp_path / "bob.db"),
        relays.cluster.directory(),
        SystemClock(),
        send=relays.naive_send,
        hold_timeout_s=0.3,
    )
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    await bob.publish()
    await alice.send(bob.me, "lost")
    await alice.send(bob.me, "held")
    await alice.outbox.run_once()
    held = relays.stored[1]  # "lost" never reaches a relay
    for name in primaries(held.mailbox_id, DEFAULT_RELAY_NAMES):
        await relays.cluster.directory().gateway(name).store(held)
    events = bob.events.subscribe()

    assert await bob.receiver.receive_once(alice.me) == 1
    assert bob.ordered_messages(alice.me) == []  # held, waiting for "lost"
    first = events.get_nowait()

    second = await asyncio.wait_for(events.get(), 2.0)
    shown = bob.ordered_messages(alice.me)
    assert (first.envelope_id, second.envelope_id) == (envelope_id(held.envelope),) * 2
    assert [(d.message.text, d.after_gap) for d in shown] == [("held", True)]


async def test_a_message_held_when_the_client_stopped_is_announced_after_it_starts(
    tmp_path,
) -> None:
    relays = Relays()
    alice = make_client(tmp_path / "alice.db", relays, send=relays.hold_only)

    def bobs_client() -> ChatClient:
        client = ChatClient(
            History(tmp_path / "bob.db"),
            relays.cluster.directory(),
            SystemClock(),
            send=relays.naive_send,
            hold_timeout_s=0.5,
        )
        client.add_contact(alice.me)
        return client

    bob = bobs_client()
    alice.add_contact(bob.me)
    await bob.publish()
    await alice.send(bob.me, "lost")
    await alice.send(bob.me, "held")
    await alice.outbox.run_once()
    held = relays.stored[1]
    for name in primaries(held.mailbox_id, DEFAULT_RELAY_NAMES):
        await relays.cluster.directory().gateway(name).store(held)
    assert await bob.receiver.receive_once(alice.me) == 1
    await bob.stop()
    bob.history.close()

    again = bobs_client()
    events = again.events.subscribe()
    assert again.ordered_messages(alice.me) == []
    await again.start()

    released = await asyncio.wait_for(events.get(), 2.0)
    shown = [d.message.envelope_id for d in again.ordered_messages(alice.me)]
    assert released.envelope_id == envelope_id(held.envelope)
    assert shown == [envelope_id(held.envelope)]
    await again.stop()
    again.history.close()


# -- someone else in the mailbox ---------------------------------------------------------


async def test_mallory_cannot_write_as_alice(tmp_path) -> None:
    """Mallory puts a valid envelope, sealed for Bob, in Alice's mailbox to him."""
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)
    mallory = make_client(tmp_path / "mallory.db", relays)
    mallory.add_contact(bob.me)
    forged = await mallory.channel.sessions.seal(
        bob.me, Payload(text="it's alice", clock=Clock2(1, 0), prev=None, sent_at=0.0)
    )
    mailbox = mailbox_for(alice.me, bob.me)
    expiry = relays.cluster.clock.now() + 60
    record = Record(mailbox, record_id(forged, expiry), forged, expiry)
    for name in primaries(mailbox, DEFAULT_RELAY_NAMES):
        await relays.cluster.directory().gateway(name).store(record)

    assert await bob.receiver.receive_once(alice.me) == 0
    assert texts(bob, alice.me) == []
    first = primaries(mailbox, DEFAULT_RELAY_NAMES)[0]
    assert relays.cluster.stores[first].has(mailbox, record.envelope_id)  # not acked


async def test_mallory_knows_both_ids_but_cannot_delete_bobs_mail(tmp_path) -> None:
    """The attack ADR-0007 left open: compute the mailbox, then ack it early."""
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)
    mallory = make_client(tmp_path / "mallory.db", relays)
    await alice.send(bob.me, "for Bob only")
    await alice.outbox.run_once()
    mailbox = mailbox_for(alice.me, bob.me)  # public: both ids are enough
    eids = [record.envelope_id for record in relays.stored]
    forged = sign_ack(identity_signer(mallory.identity), alice.me, mailbox, eids)

    for name in primaries(mailbox, DEFAULT_RELAY_NAMES):
        with pytest.raises(CredentialRejected):
            await relays.cluster.directory().gateway(name).ack(mailbox, forged, eids)

    assert await bob.receiver.receive_once(alice.me) == 1
    assert texts(bob, alice.me) == ["for Bob only"]
    for name in primaries(
        mailbox, DEFAULT_RELAY_NAMES
    ):  # and Bob's own, signed ack did clear it
        assert await relays.cluster.directory().gateway(name).fetch(mailbox) == []


# -- lifecycle ---------------------------------------------------------------


async def test_stop_cancels_every_task(tmp_path) -> None:
    relays = Relays()
    alice, _bob = await two_friends(tmp_path, relays)
    await alice.start()
    carol = make_client(tmp_path / "carol.db", relays)
    alice.add_contact(carol.me)  # added while running: listened to at once
    tasks = list(alice._tasks.values())
    assert len(tasks) == 4  # outbox, republisher, two receivers
    assert alice._held.watching

    await alice.stop()
    assert all(t.done() for t in tasks)
    assert not alice._held.watching


@pytest.mark.parametrize("up_first", [0, 2])
async def test_a_client_that_starts_before_the_relays_publishes_its_keys_soon(
    tmp_path, monkeypatch, up_first: int
) -> None:
    """Fewer than three relays with the keys could all die, and nobody new could write
    to this user until the next regular round, a minute later."""
    monkeypatch.setattr(client_module, "REPUBLISH_RETRY_S", 0.01)
    relays = Relays()
    late = DEFAULT_RELAY_NAMES[up_first:]
    relays.cluster.kill(*late)
    alice = make_client(tmp_path / "alice.db", relays)

    def holders() -> int:
        return sum(alice.me in keys for keys in relays.cluster.prekeys.values())

    await alice.start()
    await until(lambda: holders() == up_first)
    await asyncio.sleep(0.05)  # several failed rounds
    relays.cluster.revive(*late)
    await until(lambda: holders() == len(DEFAULT_RELAY_NAMES), limit_s=2)
    await alice.stop()


async def test_a_client_whose_keys_are_safe_waits_for_the_next_round(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(client_module, "REPUBLISH_RETRY_S", 0.01)
    relays = Relays()
    relays.cluster.kill(*DEFAULT_RELAY_NAMES[3:])
    alice = make_client(tmp_path / "alice.db", relays)
    rounds: list[int] = []
    publish = alice.publish

    async def counted() -> int:
        rounds.append(await publish())
        return rounds[-1]

    monkeypatch.setattr(alice, "publish", counted)
    await alice.start()
    await asyncio.sleep(0.1)
    await alice.stop()
    assert rounds == [3]


async def test_a_message_that_lands_while_stopping_leaves_nothing_running(
    tmp_path, monkeypatch
) -> None:
    relays = Relays()
    alice, _bob = await two_friends(tmp_path, relays)

    async def receive_until_cancelled(peer: UserId) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            alice._received(peer, EnvelopeId("ab" * 32))

    monkeypatch.setattr(alice.receiver, "run", receive_until_cancelled)
    await alice.start()
    await asyncio.sleep(0)
    await alice.stop()
    assert not alice._held.watching


async def test_exchange_with_two_relays_down(tmp_path) -> None:
    """With the real three-copy send: two relays down, still delivered and `sent`."""
    relays = Relays()
    send = functools.partial(send_to_three, directory=relays.cluster.directory())
    alice = make_client(tmp_path / "alice.db", relays, send=send)
    bob = make_client(tmp_path / "bob.db", relays, send=send)
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    await bob.publish()
    holders = primaries(mailbox_for(alice.me, bob.me), DEFAULT_RELAY_NAMES)
    relays.cluster.kill(*holders[:2])

    await alice.send(bob.me, "hola")
    await alice.outbox.run_once()
    await bob.receiver.receive_once(alice.me)

    assert texts(bob, alice.me) == ["hola"]
    assert alice.history.messages(bob.me)[0].state is MessageState.SENT


@pytest.mark.parametrize(
    ("junk", "keys"), [(0, CHUNK_RECORDS + 10), (2 * CHUNK_RECORDS, 2 * CHUNK_RECORDS)]
)
async def test_a_long_backlog_spread_over_the_relays_can_all_be_opened(
    tmp_path, monkeypatch, junk, keys
) -> None:
    """More messages than one relay keeps for a user go to the relays that follow. If
    bob opened what those hold first, he would skip more keys than the ratchet keeps,
    and never be able to open the messages that are before. Junk that hides the oldest
    ones must not make him do it."""
    monkeypatch.setattr(suite, "MAX_SKIPPED_MESSAGE_KEYS", keys)
    relays = Relays()
    alice = make_client(tmp_path / "alice.db", relays, relays.hold_only)
    bob = make_client(tmp_path / "bob.db", relays)
    alice.add_contact(bob.me)
    bob.add_contact(alice.me)
    await alice.publish()
    await bob.publish()

    clock = relays.cluster.clock
    assert isinstance(clock, FakeClock)
    each = CHUNK_RECORDS + 72
    for n in range(3 * each):
        await alice.send(bob.me, str(n))
        clock.advance(0.01)  # a relay gives the oldest first
    await alice.outbox.run_once()
    written = {envelope_id(record.envelope): record for record in relays.stored}
    for n, sent in enumerate(alice.history.messages(bob.me)):
        relays.cluster.stores[DEFAULT_RELAY_NAMES[n // each]].store(
            written[sent.envelope_id]
        )
    mailbox = mailbox_for(alice.me, bob.me)
    for n in range(junk):
        envelope, expires_at = os.urandom(ENVELOPE_SIZE), clock.now() + 1 + n
        relays.cluster.stores[DEFAULT_RELAY_NAMES[0]].store(
            Record(mailbox, record_id(envelope, expires_at), envelope, expires_at)
        )

    for _ in range((3 * each + junk) // CHUNK_RECORDS + 2):
        await bob.receiver.receive_once(alice.me)
    assert texts(bob, alice.me) == [str(n) for n in range(3 * each)]


async def test_starting_twice_adds_no_tasks(tmp_path: Path) -> None:
    alice, _ = await two_friends(tmp_path, Relays())
    await alice.start()
    running = asyncio.all_tasks()

    await alice.start()
    extra = asyncio.all_tasks() - running
    await alice.stop()

    assert not extra
