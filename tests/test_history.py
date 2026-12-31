"""C3: the client's history survives being killed at any point."""

from __future__ import annotations

import multiprocessing
import random
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from linkchat.core.client.history import (
    History,
    MessageState,
    UnknownConversation,
)
from linkchat.core.crypto.sessions import SessionRow
from linkchat.core.envelope import ENVELOPE_SIZE, pad_payload
from linkchat.core.mailbox_ids import mailbox_for
from linkchat.core.payload import Clock2, Payload, encode
from linkchat.core.types import EnvelopeId, MailboxId, UserId

ME = UserId("aaaa")
PEER = UserId("bbbb")
MAILBOX = MailboxId("mb-1")
INBOX = MailboxId("mb-in")


def seal(payload: Payload) -> bytes:
    """In place of encryption, which is `test_channel.py`'s."""
    return pad_payload(encode(payload)).ljust(ENVELOPE_SIZE, b"\x00")


def queue(
    history: History,
    text: str,
    *,
    sent_at: float = 1.0,
    expires_at: float = 99.0,
    sessions: Sequence[SessionRow] = (),
) -> EnvelopeId:
    """Queue a message to PEER, as `SecureChannel.send` does."""
    payload = history.next_payload(PEER, text, sent_at=sent_at)
    return history.queue_sealed(
        PEER,
        payload,
        envelope=seal(payload),
        expires_at=expires_at,
        sessions=sessions,
    )


def ratchet(step: object) -> SessionRow:
    return SessionRow("session", ME, str(step), b"", None)


@pytest.fixture
def history(tmp_path: Path):
    h = History(tmp_path / "client.db", ME)
    h.open_conversation(PEER, send_mailbox=MAILBOX, recv_mailbox=INBOX)
    yield h
    h.close()


def incoming(n: int) -> tuple[EnvelopeId, Payload]:
    payload = Payload(text=f"in-{n}", clock=Clock2(low=0, high=n), prev=None, sent_at=0.0)
    return EnvelopeId(f"in-{n}"), payload


# -- sending ----------------------------------------------------------------


def test_queue_writes_message_and_outbox_together(history: History) -> None:
    eid = queue(history, "hola")

    [msg] = history.messages(PEER)
    assert msg.envelope_id == eid and msg.state is MessageState.PENDING
    assert [item.envelope_id for item in history.due_outbox(now=1.0)] == [eid]


def test_clock_and_prev_advance_per_message(history: History) -> None:
    first = queue(history, "1")
    queue(history, "2", sent_at=2.0)

    a, b = history.messages(PEER)
    assert (a.clock, b.clock) == (Clock2(1, 0), Clock2(2, 0))  # ME is the "low" slot
    assert (a.prev, b.prev) == (None, first)


def test_a_transaction_that_fails_leaves_nothing_behind(history: History) -> None:
    queue(history, "before", sessions=[ratchet(1)])
    broken = replace(ratchet(2), ratchet=None)  # type: ignore[arg-type]
    with pytest.raises(sqlite3.IntegrityError):
        queue(history, "x", sessions=[broken])

    assert [m.text for m in history.messages(PEER)] == ["before"]
    assert len(history.due_outbox(now=1e9)) == 1
    assert history.load_sessions(PEER) == [ratchet(1)]
    queue(history, "y")
    assert history.messages(PEER)[-1].clock == Clock2(2, 0)  # the counter did not move


def test_confirm_clears_outbox_and_is_idempotent(history: History) -> None:
    eid = queue(history, "hola")

    history.confirm_sent(eid)
    history.confirm_sent(eid)

    assert history.due_outbox(now=1e9) == []
    assert history.messages(PEER)[0].state is MessageState.SENT


def test_retry_resends_the_same_bytes(history: History) -> None:
    eid = queue(history, "hola")
    [before] = history.due_outbox(now=1.0)

    history.mark_attempt(eid, next_attempt_at=5.0)

    assert history.due_outbox(now=4.0) == []
    [after] = history.due_outbox(now=5.0)
    assert after.envelope == before.envelope and after.attempts == 1


def test_unknown_peer_is_refused(history: History) -> None:
    with pytest.raises(UnknownConversation):
        history.next_payload(UserId("zzzz"), "?", sent_at=1)


# -- receiving --------------------------------------------------------------


def test_duplicate_incoming_is_stored_once(history: History) -> None:
    eid, payload = incoming(1)

    assert not history.is_seen(eid)
    assert history.commit_opened(
        PEER, eid, payload, received_at=1.0, sessions=[ratchet(1)]
    )
    assert history.is_seen(eid)
    assert not history.commit_opened(
        PEER, eid, payload, received_at=2.0, sessions=[ratchet(2)]
    )

    assert len(history.messages(PEER)) == 1
    assert history.load_sessions(PEER) == [ratchet(1)]


def test_incoming_advances_the_peer_slot_of_the_next_send(history: History) -> None:
    eid, payload = incoming(3)
    history.commit_opened(PEER, eid, payload, received_at=1.0, sessions=[])

    queue(history, "reply", sent_at=2.0)

    assert history.messages(PEER)[-1].clock == Clock2(low=1, high=3)


def test_reopening_keeps_everything(tmp_path: Path) -> None:
    path = tmp_path / "client.db"
    h = History(path, ME)
    h.open_conversation(PEER, send_mailbox=MAILBOX, recv_mailbox=INBOX)
    queue(h, "hola")
    h.close()

    reopened = History(path, ME)
    assert [m.text for m in reopened.messages(PEER)] == ["hola"]
    reopened.close()


# -- killed at a random point -----------------------------------------------


def _worker(path: str, seed: int, done, ready) -> None:
    """Writes forever. done[0] / done[1] count sends / receipts whose commit returned.

    The ratchet it stores is the number of messages, so the two can be compared.
    """
    rng = random.Random(seed)
    h = History(path, ME)
    h.open_conversation(PEER, send_mailbox=MAILBOX, recv_mailbox=INBOX)
    ready.set()
    while True:
        roll = rng.random()
        now, step = time.time(), [ratchet(done[0] + done[1] + 1)]
        if roll < 0.5:
            queue(h, "m", sent_at=now, expires_at=1e12, sessions=step)
            done[0] += 1
        elif roll < 0.7:
            for item in h.due_outbox(now=1e12)[:1]:
                h.confirm_sent(item.envelope_id)
        else:
            eid, payload = incoming(done[1] + 1)
            h.commit_opened(PEER, eid, payload, received_at=now, sessions=step)
            replayed = [ratchet("replayed")]
            h.commit_opened(PEER, eid, payload, received_at=now, sessions=replayed)
            done[1] += 1


def _check_invariants(path: Path) -> None:
    db = sqlite3.connect(path)
    q = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731

    assert q("PRAGMA integrity_check") == "ok"
    assert (
        q(
            "SELECT COUNT(*) FROM outbox o LEFT JOIN messages m USING (envelope_id)"
            " WHERE m.state IS NOT 'pending'"
        )
        == 0
    ), "outbox row without a pending message"
    assert (
        q(
            "SELECT COUNT(*) FROM messages m LEFT JOIN outbox o USING (envelope_id)"
            " WHERE m.state = 'pending' AND o.envelope_id IS NULL"
        )
        == 0
    ), "pending lost"
    assert q("SELECT my_count FROM conversations") == q(
        "SELECT COUNT(*) FROM messages WHERE direction = 'out'"
    ), "clock drifted"
    assert q("SELECT COUNT(*) FROM seen") == q(
        "SELECT COUNT(*) FROM messages WHERE direction = 'in'"
    ), "seen-set out of step"
    written = q("SELECT COUNT(*) FROM messages")
    assert written == 0 or q("SELECT ratchet FROM sessions") == str(written), (
        "the ratchet and the messages were not stored together"
    )
    db.close()


START = "fork" if "fork" in multiprocessing.get_all_start_methods() else "spawn"
"""Windows cannot fork. Starting a new Python there takes a second, so fewer seeds."""


@pytest.mark.parametrize("seed", range(20 if START == "fork" else 4))
def test_killed_at_any_point_reopens_consistent(tmp_path: Path, seed: int) -> None:
    path = tmp_path / "client.db"
    # `Any`: typeshed types this as BaseContext, which declares neither Process
    # nor Array.
    ctx: Any = multiprocessing.get_context(START)
    done = ctx.Array("i", 2, lock=False)  # only the child writes
    ready = ctx.Event()
    child = ctx.Process(target=_worker, args=(str(path), seed, done, ready))
    child.start()
    assert ready.wait(timeout=30), "worker never started"

    time.sleep(random.Random(seed).uniform(0.05, 0.3))
    child.kill()  # no chance to finish a transaction, as with `docker kill`
    child.join()

    _check_invariants(path)
    h = History(path, ME)  # and it still opens through the normal path
    stored = h.messages(PEER)
    h.close()
    outgoing = sum(m.outgoing for m in stored)
    # Nothing whose commit returned is lost; at most the one in flight is extra.
    assert done[0] <= outgoing <= done[0] + 1
    assert done[1] <= len(stored) - outgoing <= done[1] + 1


def test_a_version_1_file_migrates_to_two_mailboxes(tmp_path: Path) -> None:
    """A database written before ADR-0007 opens, keeping its conversation."""
    from linkchat.core.client.history import _SCHEMA_V1

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(_SCHEMA_V1)
    db.execute("INSERT INTO conversations (peer, mailbox_id) VALUES ('bbbb', 'mb-old')")
    db.execute("PRAGMA user_version = 1")
    db.commit()
    db.close()

    h = History(path, ME)
    queue(h, "hola")

    assert h.peers() == [PEER]
    [item] = h.due_outbox(now=1.0)
    assert item.mailbox_id == "mb-old"  # the old mailbox became send_mailbox

    # The receive mailbox did not exist before ADR-0007, and the v2 migration
    # can only add the column with an empty default: it cannot fill it, because
    # the value depends on this client's own id, which is not known until the
    # identity is loaded (and on a v1 file there is no identity table at all).
    # So it is derived on first read instead. Without that, a conversation
    # carried over from v1 would silently never receive again.
    assert h.recv_mailbox(PEER) == mailbox_for(PEER, ME)
    h.close()


def test_a_derived_receive_mailbox_is_written_back(tmp_path: Path) -> None:
    """Deriving it once persists it, so later reads do not depend on `me`."""
    path = tmp_path / "derived.db"
    h = History(path, ME)
    h.open_conversation(PEER, send_mailbox=MAILBOX, recv_mailbox=INBOX)
    # Force the pre-ADR-0007 state that a v1 migration leaves behind.
    with h._tx() as db:
        db.execute("UPDATE conversations SET recv_mailbox = ''")
    assert h.recv_mailbox(PEER) == mailbox_for(PEER, ME)
    h.close()

    conn = sqlite3.connect(path)
    stored = conn.execute(
        "SELECT recv_mailbox FROM conversations WHERE peer = ?", (PEER,)
    ).fetchone()[0]
    conn.close()
    assert stored == mailbox_for(PEER, ME)
