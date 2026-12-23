"""One call to one relay, over real sockets on localhost."""

from __future__ import annotations

import ast
import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

import linkchat.native
from linkchat.core.ports import MailboxFull, PushBatch, Record, RelayUnreachable
from linkchat.core.roster import Address, Roster
from linkchat.core.types import RelayName
from linkchat.native import wire
from linkchat.native.contracts import LENGTH_PREFIX_BYTES, MAX_FRAME_BYTES, OPS, Op
from linkchat.native.transport import Transport

from .test_native_wire import EPOCH, RECORD, RELAY, REQUESTS, RESPONSES, ROSTER

PEER = RelayName("relay-2")
Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


@asynccontextmanager
async def listening(handler: Handler) -> AsyncIterator[Address]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    try:
        yield Address("127.0.0.1", server.sockets[0].getsockname()[1])
    finally:
        server.close()


async def unused_address() -> Address:
    async with listening(answering()) as address:
        pass
    return address


def to(*addresses: Address) -> Transport:
    return Transport(caller=RELAY, resolve=lambda _: addresses, roster=ROSTER)


async def request_from(reader: asyncio.StreamReader) -> wire.Request:
    return wire.decode_request(await wire.read_frame(reader))


def answering(responses: dict[Op, Any] = RESPONSES) -> Handler:
    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await request_from(reader)
        writer.write(
            wire.encode_response(
                request.op, responses[request.op], request_id=request.id, epoch=EPOCH
            )
        )
        writer.close()

    return handler


def sending(data: bytes) -> Handler:
    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await wire.read_frame(reader)
        writer.write(data)
        writer.close()

    return handler


# -- a call that works --------------------------------------------------------


@pytest.mark.parametrize("op", Op)
async def test_every_operation_goes_and_comes_back(op: Op) -> None:
    seen: list[wire.Request] = []

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await request_from(reader)
        seen.append(request)
        writer.write(
            wire.encode_response(op, RESPONSES[op], request_id=request.id, epoch=EPOCH)
        )
        writer.close()

    async with listening(handler) as address:
        response = await to(address).call(PEER, op, REQUESTS[op])

    assert response == wire.Response(EPOCH, RESPONSES[op])
    [request] = seen
    assert (request.op, request.caller, request.roster) == (op, RELAY, ROSTER)
    assert wire.decode_request_body(op, request.body) == REQUESTS[op]


async def test_the_address_comes_from_the_roster() -> None:
    async with listening(answering()) as address:
        entries = [f"relay-{n}=127.0.0.1:{address.port}" for n in range(3)]
        roster = Roster.parse(",".join(entries))
        transport = Transport(RELAY, roster.addresses, roster.fingerprint)
        assert (await transport.call(PEER, Op.PROBE, None)).epoch == EPOCH


async def test_a_large_answer_arrives_whole() -> None:
    """Larger than the 64 KiB that a stream buffers by default."""
    record = Record(
        RECORD.mailbox_id, RECORD.envelope_id, bytes(MAX_FRAME_BYTES // 2), 1.0
    )
    handler = answering({Op.FETCH: (record,)})
    async with listening(handler) as address:
        response = await to(address).call(PEER, Op.FETCH, REQUESTS[Op.FETCH])
    assert response.body == (record,)


async def test_every_call_asks_for_the_address_again_and_has_its_own_id() -> None:
    asked: list[RelayName] = []
    ids: list[int] = []

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await request_from(reader)
        ids.append(request.id)
        writer.write(
            wire.encode_response(Op.PROBE, None, request_id=request.id, epoch=EPOCH)
        )
        writer.close()

    async with listening(handler) as address:

        def resolve(name: RelayName) -> list[Address]:
            asked.append(name)
            return [address]

        transport = Transport(RELAY, resolve, ROSTER)
        await transport.call(PEER, Op.PROBE, None)
        await transport.call(PEER, Op.PROBE, None)

    assert asked == [PEER, PEER]
    assert len(set(ids)) == 2


async def test_the_sending_side_stays_open_until_the_answer() -> None:
    """The server reads an end of stream as "hung up", and would cancel the call."""
    hung_up: list[bool] = []

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await request_from(reader)
        await asyncio.sleep(0.05)
        hung_up.append(reader.at_eof())
        writer.write(
            wire.encode_response(Op.PROBE, None, request_id=request.id, epoch=EPOCH)
        )
        hung_up.append(await reader.read() == b"")
        writer.close()
        closed.set()

    closed = asyncio.Event()
    async with listening(handler) as address:
        await to(address).call(PEER, Op.PROBE, None)
        await asyncio.wait_for(closed.wait(), 1)
    assert hung_up == [False, True], "open while waiting, closed after the answer"


# -- a call that does not -----------------------------------------------------


async def test_the_relays_own_error_is_raised_as_it_is() -> None:
    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await request_from(reader)
        writer.write(
            wire.encode_error(MailboxFull("full"), request_id=request.id, epoch=EPOCH)
        )
        writer.close()

    async with listening(handler) as address:
        with pytest.raises(MailboxFull):
            await to(address).call(PEER, Op.STORE, RECORD)


async def test_a_refused_connection_is_unreachable() -> None:
    with pytest.raises(RelayUnreachable):
        await to(await unused_address()).call(PEER, Op.STORE, RECORD)


async def test_a_relay_without_addresses_is_unreachable() -> None:
    with pytest.raises(RelayUnreachable):
        await to().call(PEER, Op.STORE, RECORD)


async def test_a_silent_relay_is_unreachable_in_time_and_the_connection_closed() -> None:
    hung_up = asyncio.Event()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await wire.read_frame(reader)
        await reader.read()
        hung_up.set()
        writer.close()

    loop = asyncio.get_running_loop()
    async with listening(handler) as address:
        started = loop.time()
        with pytest.raises(RelayUnreachable):
            await to(address).call(PEER, Op.PROBE, None)
        limit = OPS[Op.PROBE].timeout_s
        assert limit * 0.9 <= loop.time() - started < limit + 1
        await asyncio.wait_for(hung_up.wait(), 1)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00\x00",
        b"\x00\x00\x00\x09half",
        b"\x00\x00\x00\x01\xc1",
        (MAX_FRAME_BYTES + 1).to_bytes(LENGTH_PREFIX_BYTES, "big"),
        wire.encode_response(Op.PROBE, None, request_id=0, epoch=EPOCH),
    ],
    ids=["nothing", "half a prefix", "half a body", "garbage", "too long", "other id"],
)
async def test_an_unusable_answer_is_unreachable(data: bytes) -> None:
    async with listening(sending(data)) as address:
        with pytest.raises(RelayUnreachable):
            await to(address).call(PEER, Op.PROBE, None)


async def test_a_request_that_does_not_fit_opens_no_connection() -> None:
    def resolve(_: RelayName) -> list[Address]:
        raise AssertionError("nothing should be opened")

    record = Record(RECORD.mailbox_id, RECORD.envelope_id, bytes(MAX_FRAME_BYTES), 1.0)
    with pytest.raises(ValueError):
        await Transport(RELAY, resolve, ROSTER).call(
            PEER, Op.PUSH, PushBatch(records=(record,))
        )


async def test_cancelling_a_call_is_not_an_unreachable_relay() -> None:
    received = asyncio.Event()
    hung_up = asyncio.Event()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await wire.read_frame(reader)
        received.set()
        await reader.read()
        hung_up.set()
        writer.close()

    async with listening(handler) as address:
        call = asyncio.create_task(to(address).call(PEER, Op.STORE, RECORD))
        await asyncio.wait_for(received.wait(), 1)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        await asyncio.wait_for(hung_up.wait(), 1)


# -- a relay with two addresses -----------------------------------------------


@pytest.mark.parametrize("dead_first", [True, False])
async def test_one_dead_address_does_not_matter(dead_first: bool) -> None:
    dead = await unused_address()
    async with listening(answering()) as alive:
        addresses = (dead, alive) if dead_first else (alive, dead)
        response = await to(*addresses).call(PEER, Op.PROBE, None)
    assert response.epoch == EPOCH


async def test_an_address_that_never_answers_does_not_delay_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a partition does: no refusal, only silence."""
    gone = Address("gone", 1)
    abandoned = asyncio.Event()
    really_open = asyncio.open_connection

    async def open_connection(host: str, port: int, **options: Any) -> Any:
        if host != gone.host:
            return await really_open(host, port, **options)
        try:
            await asyncio.Event().wait()
        finally:
            abandoned.set()

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    async with listening(answering()) as alive:
        response = await to(gone, alive).call(PEER, Op.PROBE, None)
        assert response.epoch == EPOCH
        await asyncio.wait_for(abandoned.wait(), 1)


async def test_two_live_addresses_get_one_request_between_them() -> None:
    """Sent to both, every call would run twice."""
    requests = 0
    closed_unused = asyncio.Event()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal requests
        try:
            request = await request_from(reader)
        except asyncio.IncompleteReadError:
            closed_unused.set()
            writer.close()
            return
        requests += 1
        writer.write(
            wire.encode_response(Op.PROBE, None, request_id=request.id, epoch=EPOCH)
        )
        writer.close()

    async with listening(handler) as one, listening(handler) as other:
        for _ in range(20):
            await to(one, other).call(PEER, Op.PROBE, None)
        await asyncio.wait_for(closed_unused.wait(), 1)
    assert requests == 20


# -- the only door ------------------------------------------------------------

OPENS_CONNECTIONS = {
    "open_connection",
    "open_unix_connection",
    "create_connection",
    "create_datagram_endpoint",
    "sock_connect",
    "socket",
}


def test_only_the_transport_opens_connections() -> None:
    """A connection opened anywhere else would escape TLS and fault injection."""
    package = Path(linkchat.native.__path__[0])
    offenders = set()
    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Attribute):
                names = [node.attr]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or "", *(alias.name for alias in node.names)]
            if OPENS_CONNECTIONS & set(names):
                offenders.add(path.name)
    assert offenders == {"transport.py"}
