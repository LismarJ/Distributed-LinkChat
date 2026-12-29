"""C5: the receive loop finds every message with two relays down, exactly once."""

from __future__ import annotations

import asyncio
import dataclasses
import functools
from pathlib import Path

import pytest

from linkchat.core.client.history import History
from linkchat.core.client.mailbox_ids import mailbox_for
from linkchat.core.client.receiver import SKIP_RESET_S, Receiver
from linkchat.core.constants import CHUNK_RECORDS
from linkchat.core.crypto.acks import sign_ack
from linkchat.core.envelope import (
    ENVELOPE_SIZE,
    PAYLOAD_SIZE,
    envelope_id,
    pad_payload,
    unpad_payload,
)
from linkchat.core.mailbox import _Mailbox
from linkchat.core.payload import Clock2, Payload, decode, encode
from linkchat.core.ports import Record
from linkchat.core.ring import preference_list, primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import EnvelopeId, RelayName, UserId
from linkchat.native.logs import JsonLines

from .conftest import SENDER, make_reader
from .fakes.transport import FakeCluster

READER = make_reader()
"""This client: a real identity, because relays only accept signed acks."""
ME = READER.user_id
PEER = SENDER
INBOX = mailbox_for(PEER, ME)


def open_plain(peer: UserId, envelope: bytes) -> Payload:
    """These tests are about reading the relays, so envelopes are in the clear."""
    return decode(unpad_payload(envelope[:PAYLOAD_SIZE]))


def plain_accept(history: History, open_envelope=open_plain):
    """What `SecureChannel.receive` does, minus the cryptography."""

    async def accept(peer: UserId, eid, envelope: bytes, received_at: float) -> bool:
        if history.is_seen(eid):
            return False
        payload = open_envelope(peer, envelope)
        return history.commit_opened(
            peer, eid, payload, received_at=received_at, sessions=()
        )

    return accept


def message(cluster: FakeCluster, n: int, text: str = "hola") -> Record:
    payload = Payload(text=f"{text}-{n}", clock=Clock2(0, n), prev=None, sent_at=0.0)
    envelope = pad_payload(encode(payload)).ljust(ENVELOPE_SIZE, b"\x00")
    return Record(
        mailbox_id=INBOX,
        envelope_id=envelope_id(envelope),
        envelope=envelope,
        expires_at=cluster.clock.now() + 3600,
    )


def put(cluster: FakeCluster, record: Record, *relays: RelayName) -> None:
    for name in relays:
        cluster.stores[name].store(record)


def serve_forged(cluster: FakeCluster, record: Record, *relays: RelayName) -> None:
    """As relays that lie: an honest one refuses this record."""
    for name in relays:
        boxes = cluster.stores[name]._mailboxes
        boxes.setdefault(record.mailbox_id, _Mailbox()).records[record.envelope_id] = (
            record
        )


@pytest.fixture
def cluster() -> FakeCluster:
    return FakeCluster()


@pytest.fixture
def history(tmp_path: Path):
    h = History(tmp_path / "client.db", ME)
    h.open_conversation(PEER, send_mailbox=mailbox_for(ME, PEER), recv_mailbox=INBOX)
    yield h
    h.close()


@pytest.fixture
def receiver(history, cluster) -> Receiver:
    return Receiver(
        history,
        cluster.directory(),
        cluster.clock,
        plain_accept(history),
        sign_ack=functools.partial(sign_ack, READER),
    )


def texts(history: History) -> list[str]:
    return [m.text for m in history.messages(PEER)]


async def test_receives_and_acks_on_every_relay_read(cluster, history, receiver) -> None:
    record = message(cluster, 1)
    put(cluster, record, *primaries(INBOX, DEFAULT_RELAY_NAMES))

    assert await receiver.receive_once(PEER) == 1

    assert texts(history) == ["hola-1"]
    for name in primaries(INBOX, DEFAULT_RELAY_NAMES):
        assert not cluster.stores[name].has(INBOX, record.envelope_id)


async def test_two_relays_down_still_receives(cluster, history, receiver) -> None:
    record = message(cluster, 1)
    first, second, third = primaries(INBOX, DEFAULT_RELAY_NAMES)
    put(cluster, record, first, second, third)
    cluster.kill(first, second)

    assert await receiver.receive_once(PEER) == 1
    assert texts(history) == ["hola-1"]


async def test_finds_a_copy_held_only_by_a_stand_in(cluster, history, receiver) -> None:
    """Written while two primaries were down; now one of them is down again."""
    record = message(cluster, 1)
    order = preference_list(INBOX, DEFAULT_RELAY_NAMES)
    standin = order[3]
    put(cluster, record, order[1], order[2], standin)
    cluster.kill(order[1], order[2])  # only the stand-in still holds it

    assert await receiver.receive_once(PEER) == 1
    assert texts(history) == ["hola-1"]


async def test_the_same_envelope_on_three_relays_is_one_message(
    cluster, history, receiver
) -> None:
    put(cluster, message(cluster, 1), *primaries(INBOX, DEFAULT_RELAY_NAMES))
    put(cluster, message(cluster, 2), *primaries(INBOX, DEFAULT_RELAY_NAMES))

    assert await receiver.receive_once(PEER) == 2
    assert await receiver.receive_once(PEER) == 0
    assert sorted(texts(history)) == ["hola-1", "hola-2"]


async def test_killed_between_commit_and_ack(cluster, history, receiver) -> None:
    """fault-tolerance.md: committed locally, the ack never left. No duplicate."""
    record = message(cluster, 1)
    put(cluster, record, *primaries(INBOX, DEFAULT_RELAY_NAMES))
    payload = open_plain(PEER, record.envelope)
    history.commit_opened(PEER, record.envelope_id, payload, received_at=0.0, sessions=())

    assert await receiver.receive_once(PEER) == 0  # the seen-set drops it
    assert texts(history) == ["hola-1"]
    for name in primaries(INBOX, DEFAULT_RELAY_NAMES):  # and this time it is acknowledged
        assert not cluster.stores[name].has(INBOX, record.envelope_id)


async def test_unreadable_envelope_is_not_acked_and_does_not_block(
    cluster, history
) -> None:
    good, bad = message(cluster, 1), message(cluster, 2, text="broken")

    def picky_open(peer: UserId, envelope: bytes) -> Payload:
        payload = open_plain(peer, envelope)
        if payload.text.startswith("broken"):
            raise ValueError("cannot decrypt")
        return payload

    put(cluster, good, *primaries(INBOX, DEFAULT_RELAY_NAMES))
    put(cluster, bad, *primaries(INBOX, DEFAULT_RELAY_NAMES))
    receiver = Receiver(
        history,
        cluster.directory(),
        cluster.clock,
        plain_accept(history, picky_open),
        sign_ack=functools.partial(sign_ack, READER),
    )

    assert await receiver.receive_once(PEER) == 1
    assert texts(history) == ["hola-1"]
    first = primaries(INBOX, DEFAULT_RELAY_NAMES)[0]
    assert cluster.stores[first].has(INBOX, bad.envelope_id)  # left for its TTL


async def test_forged_envelope_id_is_ignored(cluster, history, receiver) -> None:
    real = message(cluster, 1)
    forged = dataclasses.replace(message(cluster, 2), envelope_id=real.envelope_id)
    serve_forged(cluster, forged, *primaries(INBOX, DEFAULT_RELAY_NAMES))

    assert await receiver.receive_once(PEER) == 0
    assert not history.is_seen(real.envelope_id)


async def test_syncing_relay_is_skipped(cluster, history, receiver) -> None:
    record = message(cluster, 1)
    order = preference_list(INBOX, DEFAULT_RELAY_NAMES)
    put(cluster, record, *order)
    cluster.restart(order[0])  # empty and SYNCING

    assert await receiver.receive_once(PEER) == 1
    assert not cluster.stores[order[3]].has(INBOX, record.envelope_id)


async def test_run_keeps_receiving(cluster, history, receiver) -> None:
    task = asyncio.create_task(receiver.run(PEER))
    await asyncio.sleep(0)
    put(cluster, message(cluster, 1), *primaries(INBOX, DEFAULT_RELAY_NAMES))
    for _ in range(20):
        await asyncio.sleep(0)
    task.cancel()

    assert texts(history) == ["hola-1"]


def test_mailboxes_are_per_direction() -> None:
    assert mailbox_for(ME, PEER) != mailbox_for(PEER, ME)
    assert mailbox_for(ME, PEER) == mailbox_for(ME, PEER)
    assert mailbox_for(UserId("ab"), UserId("c")) != mailbox_for(
        UserId("a"), UserId("bc")
    )
    with pytest.raises(ValueError):
        mailbox_for(ME, ME)


# -- a long backlog ------------------------------------------------------------


async def accept_anything(peer, eid, envelope, received_at) -> bool:
    return True


async def test_a_forged_copy_on_one_relay_does_not_hide_the_real_one(
    cluster, history, receiver
) -> None:
    real = message(cluster, 1)
    forged = dataclasses.replace(message(cluster, 2), envelope_id=real.envelope_id)
    first, second, third = primaries(INBOX, DEFAULT_RELAY_NAMES)
    serve_forged(cluster, forged, first)
    put(cluster, real, second, third)

    assert await receiver.receive_once(PEER) == 1
    assert texts(history) == ["hola-1"]


async def test_logs_name_no_mailbox_and_no_whole_envelope(
    cluster, history, receiver, caplog
) -> None:
    """ADR-0028: a log outlives the mail, so it must not say whose mail it was."""
    caplog.set_level("DEBUG")
    real = message(cluster, 1)
    forged = dataclasses.replace(message(cluster, 2), envelope_id=real.envelope_id)
    serve_forged(cluster, forged, *preference_list(INBOX, DEFAULT_RELAY_NAMES))
    cluster.kill(*preference_list(INBOX, DEFAULT_RELAY_NAMES)[:3])

    await receiver.receive_once(PEER)

    assert len(caplog.records) >= 2, "both warnings must have been logged"
    assert INBOX not in caplog.text
    assert real.envelope_id not in caplog.text


async def test_logs_never_hold_the_text_of_what_does_not_open(
    cluster, receiver, caplog, monkeypatch
) -> None:
    """Whoever wrote the envelope can choose part of that text."""
    said = "text that a stranger chose"

    async def refuse(*_: object) -> bool:
        raise ValueError(said)

    monkeypatch.setattr(receiver, "_accept", refuse)
    put(cluster, message(cluster, 1), primaries(INBOX, DEFAULT_RELAY_NAMES)[0])
    await receiver.receive_once(PEER)

    [record] = [r for r in caplog.records if "cannot read envelope" in r.message]
    line = JsonLines("alice").format(record)
    assert said not in line
    assert "ValueError" in line


# -- phase 2: read every relay, skip what will not open ------------------------


async def test_a_copy_on_the_least_preferred_relay_is_found(
    cluster, history, receiver
) -> None:
    """Repair and stand-ins can leave the only copy anywhere in the roster."""
    put(cluster, message(cluster, 1), preference_list(INBOX, DEFAULT_RELAY_NAMES)[-1])

    assert await receiver.receive_once(PEER) == 1


async def test_every_relay_that_answered_gets_the_ack(cluster, history, receiver) -> None:
    record = message(cluster, 1)
    put(cluster, record, *DEFAULT_RELAY_NAMES)
    cluster.kill(DEFAULT_RELAY_NAMES[0])

    assert await receiver.receive_once(PEER) == 1
    for name in DEFAULT_RELAY_NAMES[1:]:
        assert not cluster.stores[name].has(INBOX, record.envelope_id)

    cluster.revive(
        DEFAULT_RELAY_NAMES[0]
    )  # it missed the ack, so it offers the message again
    assert await receiver.receive_once(PEER) == 0
    assert texts(history) == ["hola-1"]
    assert not cluster.stores[DEFAULT_RELAY_NAMES[0]].has(INBOX, record.envelope_id)


def accept_except(
    history: History,
    unreadable: set[EnvelopeId],
    calls: list[EnvelopeId] | None = None,
):
    plain = plain_accept(history)

    async def accept(peer, eid, envelope, received_at) -> bool:
        if calls is not None:
            calls.append(eid)
        if eid in unreadable:
            raise ValueError("cannot decrypt")
        return bool(await plain(peer, eid, envelope, received_at))

    return accept


@pytest.mark.parametrize("round_s", [0, 2])
async def test_good_mail_behind_much_unreadable_mail_all_arrives(
    cluster, history, round_s
) -> None:
    junk = [message(cluster, n, "junk") for n in range(2600)]
    good = [
        dataclasses.replace(message(cluster, n), expires_at=cluster.clock.now() + 7200)
        for n in range(50)
    ]
    cluster.stores[DEFAULT_RELAY_NAMES[0]].absorb(junk + good)
    receiver = Receiver(
        history,
        cluster.directory(),
        cluster.clock,
        accept_except(history, {r.envelope_id for r in junk}),
        sign_ack=functools.partial(sign_ack, READER),
    )

    for _ in range(2650 // CHUNK_RECORDS + 2):
        await receiver.receive_once(PEER)
        cluster.clock.advance(round_s)

    assert len(texts(history)) == 50


async def test_an_envelope_is_tried_again_only_after_the_skip_list_empties(
    cluster, history
) -> None:
    record = message(cluster, 1)
    put(cluster, record, *primaries(INBOX, DEFAULT_RELAY_NAMES))
    unreadable = {record.envelope_id}
    calls: list[EnvelopeId] = []
    receiver = Receiver(
        history,
        cluster.directory(),
        cluster.clock,
        accept_except(history, unreadable, calls),
        sign_ack=functools.partial(sign_ack, READER),
    )

    await receiver.receive_once(PEER)
    await receiver.receive_once(PEER)
    assert len(calls) == 1, "skipped, so not fetched again"

    unreadable.clear()  # the message it depended on has arrived
    cluster.clock.advance(SKIP_RESET_S)
    await receiver.receive_once(PEER)  # empties the list
    await receiver.receive_once(PEER)
    assert texts(history) == ["hola-1"]


async def test_run_asks_again_at_once_after_a_full_answer(cluster, history) -> None:
    for n in range(CHUNK_RECORDS + 2):
        put(cluster, message(cluster, n), DEFAULT_RELAY_NAMES[0])
    receiver = Receiver(
        history,
        cluster.directory(),
        cluster.clock,
        plain_accept(history),
        sign_ack=functools.partial(sign_ack, READER),
        poll_interval_s=60,
    )
    task = asyncio.create_task(receiver.run(PEER))
    for _ in range(100):
        await asyncio.sleep(0)
    task.cancel()

    assert len(texts(history)) == CHUNK_RECORDS + 2


# -- a backlog that no relay holds whole --------------------------------------------


def backlog(cluster: FakeCluster, count: int) -> list[Record]:
    """Written one after another, so each expires a little after the one before."""
    start = cluster.clock.now() + 3600
    return [
        dataclasses.replace(message(cluster, n), expires_at=start + n)
        for n in range(1, count + 1)
    ]


async def test_nothing_is_opened_while_a_relay_still_has_something_older(
    cluster, history, receiver
) -> None:
    """The first relays fill up, and what follows goes to others. Opening that first
    skips the keys of all that is before, and the ratchet keeps only so many."""
    records = backlog(cluster, 2 * CHUNK_RECORDS + 20)
    full, stand_in, *_ = DEFAULT_RELAY_NAMES
    for number, record in enumerate(records):
        put(cluster, record, full if number < CHUNK_RECORDS + 10 else stand_in)

    order = [f"hola-{n}" for n in range(1, len(records) + 1)]
    for expected in (CHUNK_RECORDS, CHUNK_RECORDS + 10 + CHUNK_RECORDS, len(records)):
        await receiver.receive_once(PEER)
        assert sorted(texts(history)) == sorted(order[:expected])
    assert await receiver.receive_once(PEER) == 0


async def test_junk_that_fills_a_relay_does_not_hold_back_the_rest(
    cluster, history
) -> None:
    def junk_does_not_open(peer: UserId, envelope: bytes) -> Payload:
        payload = open_plain(peer, envelope)
        if payload.text.startswith("junk"):
            raise ValueError("junk")
        return payload

    receiver = Receiver(
        history,
        cluster.directory(),
        cluster.clock,
        plain_accept(history, junk_does_not_open),
        sign_ack=functools.partial(sign_ack, READER),
    )
    filled, other, *_ = DEFAULT_RELAY_NAMES
    for n in range(CHUNK_RECORDS + 10):
        put(cluster, message(cluster, n, "junk"), filled)
    [good] = backlog(cluster, 1)
    put(cluster, good, other)

    assert await receiver.receive_once(PEER) == 1
    assert texts(history) == ["hola-1"]
