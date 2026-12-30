"""C4: the outbox retries until three relays confirm, and never sends twice."""

from __future__ import annotations

import asyncio
import functools
import random
import sqlite3
from pathlib import Path

import pytest

from linkchat.core.client import outbox as outbox_module
from linkchat.core.client.history import History, MessageState
from linkchat.core.client.outbox import CAP_S, Outbox
from linkchat.core.ports import Record
from linkchat.core.replication import SendResult, send_to_three
from linkchat.core.ring import primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import EnvelopeId, MailboxId, RelayName

from .fakes.clock import FakeClock
from .fakes.transport import FakeCluster
from .test_history import INBOX, MAILBOX, ME, PEER, queue

TTL = 3600.0
OK = SendResult(confirmed_relays=tuple(RelayName(f"relay-{i}") for i in range(3)))
SHORT = SendResult(confirmed_relays=(RelayName("relay-0"),))


class FakeSend:
    """Records every attempt. Fails the first `fail` calls, then confirms."""

    def __init__(self, fail: int = 0, raises: bool = False) -> None:
        self.fail = fail
        self.raises = raises
        self.calls: list[Record] = []
        self.relay: dict[EnvelopeId, bytes] = {}  # what a relay would hold

    async def __call__(self, record: Record) -> SendResult:
        self.calls.append(record)
        self.relay[record.envelope_id] = record.envelope
        if self.fail > 0:
            self.fail -= 1
            if self.raises:
                raise RuntimeError("transport exploded")
            return SHORT
        return OK


def make_history(path: Path) -> History:
    h = History(path, ME)
    h.open_conversation(PEER, send_mailbox=MAILBOX, recv_mailbox=INBOX)
    return h


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def history(tmp_path: Path):
    h = make_history(tmp_path / "client.db")
    yield h
    h.close()


def submit(outbox: Outbox, text: str, *, ttl_s: float = TTL) -> EnvelopeId:
    """Queue a message and tell the outbox, as `ChatClient.send` does."""
    now = outbox._clock.now()
    eid = queue(outbox._history, text, sent_at=now, expires_at=now + ttl_s)
    outbox.notify()
    return eid


def state(history: History) -> MessageState:
    return history.messages(PEER)[-1].state


async def test_confirmed_send_leaves_the_outbox(history, clock) -> None:
    send = FakeSend()
    outbox = Outbox(history, send, clock)

    submit(outbox, "hola")
    assert state(history) is MessageState.PENDING
    await outbox.run_once()

    assert state(history) is MessageState.SENT
    assert history.next_due() is None
    assert len(send.calls) == 1


async def test_retries_until_three_relays_confirm(history, clock) -> None:
    send = FakeSend(fail=2)
    outbox = Outbox(history, send, clock, rng=random.Random(0))
    submit(outbox, "hola")

    for _ in range(3):
        await outbox.run_once()
        due = history.next_due()
        if due is not None:
            clock.advance(due - clock.now())

    assert state(history) is MessageState.SENT
    assert len(send.calls) == 3


async def test_nothing_is_resent_before_its_backoff(history, clock) -> None:
    send = FakeSend(fail=1)
    outbox = Outbox(history, send, clock, rng=random.Random(1))
    submit(outbox, "hola")

    await outbox.run_once()
    due = history.next_due()
    assert due is not None and due > clock.now()
    await outbox.run_once()  # not due yet

    assert len(send.calls) == 1


async def test_an_exception_counts_as_a_failed_attempt(history, clock) -> None:
    send = FakeSend(fail=1, raises=True)
    outbox = Outbox(history, send, clock, rng=random.Random(0))
    submit(outbox, "hola")

    await outbox.run_once()
    assert state(history) is MessageState.PENDING

    clock.advance(CAP_S)
    await outbox.run_once()
    assert state(history) is MessageState.SENT


async def test_expired_message_is_given_up(history, clock) -> None:
    send = FakeSend(fail=99)
    outbox = Outbox(history, send, clock)
    submit(outbox, "hola", ttl_s=10.0)
    await outbox.run_once()
    calls = len(send.calls)

    clock.advance(10.0)
    await outbox.run_once()

    assert state(history) is MessageState.NOT_DELIVERED
    assert history.next_due() is None
    assert len(send.calls) == calls


def test_backoff_grows_and_is_capped(clock) -> None:
    outbox = Outbox(None, FakeSend(), clock, rng=random.Random(2))  # type: ignore[arg-type]
    ceilings = [max(outbox.backoff(n) for _ in range(200)) for n in range(12)]

    assert ceilings[0] <= 0.5
    assert ceilings[3] > ceilings[0]
    assert all(c <= CAP_S for c in ceilings)


def test_backoff_survives_any_number_of_attempts(clock) -> None:
    """Hours of failed sends must not overflow the float."""
    outbox = Outbox(None, FakeSend(), clock, rng=random.Random(2))  # type: ignore[arg-type]

    assert 0.0 <= outbox.backoff(5000) <= CAP_S


async def test_retry_sends_the_same_bytes(history, clock) -> None:
    send = FakeSend(fail=1)
    outbox = Outbox(history, send, clock, rng=random.Random(0))
    submit(outbox, "hola")

    await outbox.run_once()
    clock.advance(CAP_S)
    await outbox.run_once()

    first, second = send.calls
    assert first.envelope == second.envelope
    assert first.envelope_id == second.envelope_id


async def test_killed_mid_send_finishes_after_restart(tmp_path: Path, clock) -> None:
    """The plan's done-when: one copy at the relays, and the message ends `sent`."""
    path = tmp_path / "client.db"
    send = FakeSend()

    class Killed(BaseException):
        pass

    async def store_then_die(record: Record) -> SendResult:
        await send(record)  # the relays got it...
        raise Killed  # ...and the client died before confirm_sent

    before = make_history(path)
    outbox = Outbox(before, store_then_die, clock)
    submit(outbox, "hola")
    with pytest.raises(Killed):
        await outbox.run_once()
    before.close()

    after = make_history(path)  # restart on the same volume
    await Outbox(after, send, clock).run_once()

    assert state(after) is MessageState.SENT
    assert len(send.relay) == 1
    assert len(after.messages(PEER)) == 1
    after.close()


async def test_run_wakes_up_when_told(history) -> None:
    send = FakeSend()
    outbox = Outbox(history, send, FakeClock())
    task = asyncio.create_task(outbox.run())
    await asyncio.sleep(0)  # the loop is now waiting with an empty outbox

    submit(outbox, "hola")
    for _ in range(10):
        await asyncio.sleep(0)
    task.cancel()

    assert state(history) is MessageState.SENT


async def test_backoff_counts_from_the_end_of_a_slow_attempt(history, clock) -> None:
    async def slow_failure(record: Record) -> SendResult:
        clock.advance(10.0)  # e.g. two relay timeouts
        return SHORT

    outbox = Outbox(history, slow_failure, clock, rng=random.Random(0))
    submit(outbox, "hola")
    await outbox.run_once()

    due = history.next_due()
    assert due is not None and due > clock.now()  # not immediately due again


async def test_one_item_failing_does_not_stop_the_others(
    history, clock, monkeypatch
) -> None:
    outbox = Outbox(history, FakeSend(), clock)
    broken = submit(outbox, "a")
    submit(outbox, "b")
    real_confirm = history.confirm_sent

    def confirm(eid: EnvelopeId) -> None:
        if eid == broken:
            raise sqlite3.OperationalError("disk I/O error")
        real_confirm(eid)

    monkeypatch.setattr(history, "confirm_sent", confirm)
    await outbox.run_once()  # does not raise

    states = {m.text: m.state for m in history.messages(PEER)}
    assert states == {"a": MessageState.PENDING, "b": MessageState.SENT}


async def test_run_survives_a_database_error(history, monkeypatch) -> None:
    monkeypatch.setattr(outbox_module, "ERROR_PAUSE_S", 0.0)
    outbox = Outbox(history, FakeSend(), FakeClock())
    real_due = history.due_outbox
    failures = [sqlite3.OperationalError("database is locked")]

    def due(now: float):
        if failures:
            raise failures.pop()
        return real_due(now)

    monkeypatch.setattr(history, "due_outbox", due)
    submit(outbox, "hola")
    task = asyncio.create_task(outbox.run())
    for _ in range(20):
        await asyncio.sleep(0)
    task.cancel()

    assert not failures  # the error did happen
    assert state(history) is MessageState.SENT


async def test_with_real_three_copy_send(history) -> None:
    cluster = FakeCluster()
    send = functools.partial(send_to_three, directory=cluster.directory())
    outbox = Outbox(history, send, cluster.clock)
    cluster.kill(*primaries(MailboxId(MAILBOX), DEFAULT_RELAY_NAMES)[:2])

    submit(outbox, "hola")
    await outbox.run_once()

    assert state(history) is MessageState.SENT
    holders = [n for n, s in cluster.stores.items() if s.ids(MailboxId(MAILBOX))]
    assert len(holders) == 3


# -- its logs ------------------------------------------------------------------


async def test_logs_hold_only_the_start_of_an_envelope_id(
    history: History,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In both places that name one: a send that raised, and an item that could not
    even be marked as tried."""
    outbox = Outbox(history, FakeSend(fail=9, raises=True), clock)
    eid = submit(outbox, "hola")
    await outbox.run_once()

    def broken(*_: object) -> None:
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(history, "mark_attempt", broken)
    clock.advance(CAP_S)
    await outbox.run_once()

    lines = [record.getMessage() for record in caplog.records]
    assert f"send of {eid[:8]} failed" in lines
    assert f"outbox item {eid[:8]} failed" in lines
    assert eid not in "".join(lines)
