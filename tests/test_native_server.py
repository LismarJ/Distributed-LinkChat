"""The server, called over real sockets, in front of a relay that answers fixed values."""

from __future__ import annotations

import asyncio
import json
import socket
import ssl
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from typing import Any
from unittest.mock import MagicMock

import msgpack
import pytest

from linkchat.core.ports import (
    BadRequest,
    CredentialRejected,
    DigestAnswer,
    DigestQuery,
    MailboxFull,
    PullPage,
    PushBatch,
    Record,
    RelayBusy,
    RelayError,
    RelayStatus,
    RelaySyncing,
    RelayUnreachable,
    RosterMismatch,
    StoreOutcome,
    Unauthenticated,
)
from linkchat.core.roster import CLIENT_CALLER, Address, Roster
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    Epoch,
    MailboxId,
    RelayName,
    UserId,
)
from linkchat.native import server, wire
from linkchat.native.bodies import Fetch
from linkchat.native.contracts import (
    LENGTH_PREFIX_BYTES,
    MAX_CALLS_AT_ONCE,
    MAX_FRAME_BYTES,
    OPS,
    Op,
)
from linkchat.native.logs import JsonLines
from linkchat.native.transport import Transport

from .test_native_wire import EPOCH, MAILBOX, RECORD, REQUESTS, RESPONSES

ROSTER = Roster.parse("relay-0,relay-1,relay-2")
ME, OTHER = RelayName("relay-0"), RelayName("relay-1")


class Relay:
    """A `RelayService` that notes each call and gives a fixed answer.

    `failure` is raised instead. While `gate` is closed, calls wait at it.
    """

    name = ME
    epoch: Epoch = EPOCH

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.failure: Exception | None = None
        self.gate = asyncio.Event()
        self.gate.set()
        self.waiting = 0
        self.cancelled = 0
        self.answers = dict(RESPONSES)

    async def _answer(self, op: Op, *arguments: object) -> Any:
        self.calls.append((op, *arguments))
        self.waiting += 1
        try:
            await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.waiting -= 1
        if self.failure:
            raise self.failure
        return self.answers[op]

    async def store(self, record: Record) -> StoreOutcome:
        return await self._answer(Op.STORE, record)  # type: ignore[no-any-return]

    async def fetch(
        self, mailbox_id: MailboxId, skip: Sequence[EnvelopeId]
    ) -> Sequence[Record]:
        return await self._answer(Op.FETCH, mailbox_id, skip)  # type: ignore[no-any-return]

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> int:
        return await self._answer(  # type: ignore[no-any-return]
            Op.ACK, mailbox_id, credential, envelope_ids
        )

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        await self._answer(Op.PUBLISH_PREKEYS, user_id, bundle)

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        return await self._answer(Op.GET_PREKEYS, user_id)  # type: ignore[no-any-return]

    async def status(self) -> RelayStatus:
        return await self._answer(Op.STATUS)  # type: ignore[no-any-return]

    async def pull_page(self, for_relay: RelayName, cursor: str | None) -> PullPage:
        return await self._answer(Op.PULL, for_relay, cursor)  # type: ignore[no-any-return]

    async def digest(self, query: DigestQuery) -> DigestAnswer:
        return await self._answer(Op.DIGEST, query)  # type: ignore[no-any-return]

    async def push(self, batch: PushBatch) -> Sequence[StoreOutcome]:
        return await self._answer(Op.PUSH, batch)  # type: ignore[no-any-return]

    async def fetch_ids(
        self, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> Sequence[Record]:
        return await self._answer(  # type: ignore[no-any-return]
            Op.FETCH_IDS, mailbox_id, envelope_ids
        )


ARGUMENTS: dict[Op, tuple[object, ...]] = {
    Op.STORE: (REQUESTS[Op.STORE],),
    Op.FETCH: (REQUESTS[Op.FETCH].mailbox_id, REQUESTS[Op.FETCH].skip),
    Op.ACK: (
        REQUESTS[Op.ACK].mailbox_id,
        REQUESTS[Op.ACK].credential,
        REQUESTS[Op.ACK].envelope_ids,
    ),
    Op.PUBLISH_PREKEYS: (
        REQUESTS[Op.PUBLISH_PREKEYS].user_id,
        REQUESTS[Op.PUBLISH_PREKEYS].bundle,
    ),
    Op.GET_PREKEYS: (REQUESTS[Op.GET_PREKEYS].user_id,),
    Op.STATUS: (),
    Op.PULL: (REQUESTS[Op.PULL].for_relay, REQUESTS[Op.PULL].cursor),
    Op.DIGEST: (REQUESTS[Op.DIGEST],),
    Op.PUSH: (REQUESTS[Op.PUSH],),
    Op.FETCH_IDS: (
        REQUESTS[Op.FETCH_IDS].mailbox_id,
        REQUESTS[Op.FETCH_IDS].envelope_ids,
    ),
}


@pytest.fixture
def relay() -> Relay:
    return Relay()


@asynccontextmanager
async def serving(relay: Relay) -> AsyncIterator[Address]:
    running = await server.start_server(relay, ROSTER, host="127.0.0.1", port=0)
    try:
        yield Address("127.0.0.1", running.port)
    finally:
        await asyncio.wait_for(running.close(), 2)


def calling(
    address: Address, caller: str = OTHER, roster: str | None = ROSTER.fingerprint
) -> Transport:
    return Transport(caller, lambda _: [address], roster)


async def raw_answer(address: Address, data: bytes) -> dict[str, Any]:
    """Send these bytes and decode whatever comes back."""
    reader, writer = await asyncio.open_connection(*address)
    writer.write(data)
    try:
        answer = msgpack.unpackb(await asyncio.wait_for(wire.read_frame(reader), 2))
        assert await asyncio.wait_for(reader.read(), 2) == b"", "one answer, then closed"
    finally:
        writer.close()
    assert isinstance(answer, dict)
    return answer


async def until(condition: Any) -> None:
    async with asyncio.timeout(3):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


# -- a call that works --------------------------------------------------------


@pytest.mark.parametrize("op", Op)
async def test_every_operation_reaches_its_method(relay: Relay, op: Op) -> None:
    async with serving(relay) as address:
        response = await calling(address).call(ME, op, REQUESTS[op])
    assert response == wire.Response(EPOCH, RESPONSES[op])
    assert relay.calls == ([] if op is Op.PROBE else [(op, *ARGUMENTS[op])])


async def test_a_client_needs_no_roster(relay: Relay) -> None:
    async with serving(relay) as address:
        client = calling(address, CLIENT_CALLER, roster=None)
        response = await client.call(ME, Op.STORE, RECORD)
    assert response.body is RESPONSES[Op.STORE]


# -- errors -------------------------------------------------------------------


@pytest.mark.parametrize("error", [MailboxFull, RelaySyncing, CredentialRejected])
async def test_the_relays_error_reaches_the_caller(
    relay: Relay, error: type[RelayError]
) -> None:
    relay.failure = error("why")
    async with serving(relay) as address:
        with pytest.raises(error, match="why"):
            await calling(address).call(ME, Op.STORE, RECORD)


async def test_a_bug_is_logged_and_the_caller_told_nothing(
    relay: Relay, caplog: pytest.LogCaptureFixture
) -> None:
    relay.failure = KeyError(MAILBOX)
    async with serving(relay) as address:
        with pytest.raises(RelayError) as caught:
            await calling(address).call(ME, Op.STORE, RECORD)
        relay.failure = None
        await calling(address).call(ME, Op.STORE, RECORD)
    assert type(caught.value) is RelayError
    assert MAILBOX not in str(caught.value)
    [entry] = [r for r in caplog.records if r.message == "server.internal"]
    line = JsonLines(ME).format(entry)
    fields = json.loads(line)
    assert (fields["op"], fields["error"]) == ("store", "KeyError")
    assert "test_native_server.py" in fields["where"]
    assert MAILBOX not in line


async def test_an_impossible_answer_is_a_bug_too(relay: Relay) -> None:
    relay.answers[Op.STORE] = None
    async with serving(relay) as address:
        with pytest.raises(RelayError) as caught:
            await calling(address).call(ME, Op.STORE, RECORD)
    assert type(caught.value) is RelayError


# -- requests that never reach the relay --------------------------------------


async def test_a_frame_that_is_too_long_is_refused_from_its_length(relay: Relay) -> None:
    prefix = (MAX_FRAME_BYTES + 1).to_bytes(LENGTH_PREFIX_BYTES, "big")
    async with serving(relay) as address:
        answer = await raw_answer(address, prefix)
    assert (answer["err"], answer["id"], answer["epoch"]) == ("bad_request", 0, EPOCH)


async def test_garbage_is_refused_and_the_server_goes_on(relay: Relay) -> None:
    async with serving(relay) as address:
        answer = await raw_answer(address, b"\x00\x00\x00\x01\xc1")
        assert (answer["err"], answer["id"]) == ("bad_request", 0)
        await calling(address).call(ME, Op.STORE, RECORD)


async def test_an_unknown_operation_is_refused_with_its_own_id(relay: Relay) -> None:
    message = {"v": 1, "op": "explode", "id": 7, "from": OTHER, "body": {}}
    payload = msgpack.packb(message)
    async with serving(relay) as address:
        answer = await raw_answer(address, len(payload).to_bytes(4, "big") + payload)
    assert (answer["err"], answer["id"]) == ("bad_request", 7)


async def test_a_bad_body_is_refused(relay: Relay) -> None:
    async with serving(relay) as address:
        with pytest.raises(BadRequest):
            await calling(address).call(ME, Op.FETCH, Fetch(MailboxId("short")))
    assert relay.calls == []


# -- who may call -------------------------------------------------------------

RELAYS_ONLY = [op for op in Op if OPS[op].relays_only]


@pytest.mark.parametrize("op", RELAYS_ONLY)
@pytest.mark.parametrize("caller", [CLIENT_CALLER, "relay-9", ME])
async def test_only_another_relay_of_the_roster_may_call_these(
    relay: Relay, op: Op, caller: str
) -> None:
    async with serving(relay) as address:
        with pytest.raises(Unauthenticated):
            await calling(address, caller).call(ME, op, REQUESTS[op])
    assert relay.calls == []


@pytest.mark.parametrize("op", RELAYS_ONLY)
async def test_a_relay_with_another_roster_is_refused(
    relay: Relay, op: Op, caplog: pytest.LogCaptureFixture
) -> None:
    async with serving(relay) as address:
        with pytest.raises(RosterMismatch):
            await calling(address, roster="0" * 5_000).call(ME, op, REQUESTS[op])
    assert relay.calls == []
    [entry] = [r for r in caplog.records if r.message == "roster.mismatch"]
    assert entry.__dict__["fields"] == {"peer": OTHER, "theirs": "0" * 32}


@pytest.mark.parametrize(
    ("certificate", "allowed"),
    [
        (None, False),
        ({}, False),
        ({"subject": ((("commonName", "relay-2"),),)}, False),
        ({"subject": ((("commonName", OTHER),),)}, True),
    ],
    ids=["none", "not verified", "of another relay", "its own"],
)
def test_with_tls_the_certificate_must_carry_the_name(
    certificate: Any, allowed: bool
) -> None:
    guard = server.Guard(ME, ROSTER, certificates=True)
    request = wire.Request(Op.PROBE, 1, OTHER, ROSTER.fingerprint, {})
    if allowed:
        guard.check(request, certificate)
    else:
        with pytest.raises(Unauthenticated):
            guard.check(request, certificate)


# -- limits -------------------------------------------------------------------


async def test_at_the_limit_the_next_call_is_busy_but_a_probe_is_not(
    relay: Relay,
) -> None:
    relay.gate.clear()
    async with serving(relay) as address:
        transport = calling(address)
        held = [
            asyncio.create_task(transport.call(ME, Op.STORE, RECORD))
            for _ in range(MAX_CALLS_AT_ONCE)
        ]
        await until(lambda: relay.waiting == MAX_CALLS_AT_ONCE)

        async with asyncio.timeout(1):
            with pytest.raises(RelayBusy):
                await transport.call(ME, Op.STORE, RECORD)
            assert (await transport.call(ME, Op.PROBE, None)).epoch == EPOCH
        assert len(relay.calls) == MAX_CALLS_AT_ONCE, "the busy one never ran"

        relay.gate.set()
        await asyncio.gather(*held)
        await transport.call(ME, Op.STORE, RECORD)


async def test_a_caller_that_hangs_up_cancels_its_call_and_frees_its_place(
    relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "MAX_CALLS_AT_ONCE", 1)
    relay.gate.clear()
    async with serving(relay) as address:
        transport = calling(address)
        call = asyncio.create_task(transport.call(ME, Op.STORE, RECORD))
        await until(lambda: relay.waiting == 1)
        call.cancel()
        await until(lambda: relay.cancelled == 1)
        relay.gate.set()
        await transport.call(ME, Op.STORE, RECORD)


@pytest.mark.parametrize("sent", [b"", b"\x00\x00\x00\x09half"])
async def test_a_request_that_never_ends_is_cut(
    relay: Relay, monkeypatch: pytest.MonkeyPatch, sent: bytes
) -> None:
    monkeypatch.setattr(server, "REQUEST_DEADLINE_S", 0.1)
    async with serving(relay) as address:
        reader, writer = await asyncio.open_connection(*address)
        writer.write(sent)
        with suppress(ConnectionResetError):
            assert await asyncio.wait_for(reader.read(), 2) == b""
        writer.close()


async def test_a_slow_relay_is_not_cut_by_the_deadline_of_the_request(
    relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "REQUEST_DEADLINE_S", 0.1)
    relay.gate.clear()
    async with serving(relay) as address:
        call = asyncio.create_task(calling(address).call(ME, Op.STORE, RECORD))
        await asyncio.sleep(0.3)
        relay.gate.set()
        await call


async def test_an_answer_nobody_takes_does_not_keep_its_place(
    relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "REQUEST_DEADLINE_S", 0.3)
    monkeypatch.setattr(server, "MAX_CALLS_AT_ONCE", 1)
    big = Record(RECORD.mailbox_id, RECORD.envelope_id, bytes(MAX_FRAME_BYTES // 2), 1.0)
    relay.answers[Op.FETCH] = [big]
    frame = wire.encode_request(
        Op.FETCH, REQUESTS[Op.FETCH], request_id=1, caller=CLIENT_CALLER
    )
    running = await server.start_server(relay, ROSTER, host="127.0.0.1", port=0)
    assert isinstance(running, server.Server) and running._listener
    # Small buffers, or the system would take the whole answer for a client that
    # reads nothing. A connection inherits them from the socket that accepted it.
    for listener in running._listener.sockets:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    loop = asyncio.get_running_loop()
    with socket.socket() as deaf:
        deaf.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        deaf.setblocking(False)
        await loop.sock_connect(deaf, ("127.0.0.1", running.port))
        await loop.sock_sendall(deaf, frame)
        await until(lambda: len(relay.calls) == 1)
        transport = calling(Address("127.0.0.1", running.port))
        with pytest.raises(RelayBusy):
            await transport.call(ME, Op.STORE, RECORD)
        await asyncio.sleep(0.5)
        await transport.call(ME, Op.STORE, RECORD)
    await asyncio.wait_for(running.close(), 2)


async def test_a_connection_cancelled_before_it_ran_is_still_closed() -> None:
    """Otherwise `close` waits for it for ever."""
    running = await server.start_server(Relay(), ROSTER, host="127.0.0.1", port=0)
    writer = MagicMock()

    running._accept(asyncio.StreamReader(), writer)
    await asyncio.wait_for(running.close(), 2)

    writer.transport.abort.assert_called()


async def test_a_connection_over_the_limit_is_closed_without_an_answer(
    relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "MAX_CONNECTIONS", 2)
    async with serving(relay) as address:
        idle = [await asyncio.open_connection(*address) for _ in range(2)]
        with pytest.raises(RelayUnreachable):
            await calling(address).call(ME, Op.STORE, RECORD)
        for _, writer in idle:
            writer.close()
        await asyncio.sleep(0.05)
        await calling(address).call(ME, Op.STORE, RECORD)


# -- closing ------------------------------------------------------------------


async def test_closing_cancels_the_calls_and_stops_listening(relay: Relay) -> None:
    relay.gate.clear()
    async with serving(relay) as address:
        transport = calling(address)
        call = asyncio.create_task(transport.call(ME, Op.STORE, RECORD))
        _, idle_writer = await asyncio.open_connection(*address)
        await until(lambda: relay.waiting == 1)
    assert relay.cancelled == 1
    with pytest.raises(RelayUnreachable):
        await call
    with pytest.raises(RelayUnreachable):
        await transport.call(ME, Op.STORE, RECORD)
    idle_writer.close()


async def test_the_handshake_has_a_deadline_too(relay: Relay) -> None:
    """Before it ends there is no connection to count or to cut."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(server, "REQUEST_DEADLINE_S", 0.1)
        running = await server.start_server(
            relay, ROSTER, host="127.0.0.1", port=0, tls=context
        )
        reader, writer = await asyncio.open_connection("127.0.0.1", running.port)
        with suppress(ConnectionResetError):
            assert await asyncio.wait_for(reader.read(), 2) == b""
        writer.close()
        await asyncio.wait_for(running.close(), 2)
