"""The other end of `transport.py`: listens, checks each request and asks the relay.

One connection carries one request and one answer. The checks go from the cheapest to
the dearest, so that a request to be refused costs as little as possible:

    its length, its envelope, who is calling, is there room, its body, the relay

A request that fails one never reaches the next. This module does not know what a
relay holds: it gives the relay a request that is well formed and allowed, and turns
what the relay returns or raises into an answer.
"""

from __future__ import annotations

import asyncio
import logging
import ssl
import sys
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, assert_never

from linkchat.core.ports import (
    BadRequest,
    RelayBusy,
    RelayError,
    RosterMismatch,
    Unauthenticated,
)
from linkchat.core.roster import Roster
from linkchat.core.types import RelayName

from . import wire
from .checks import WireError
from .contracts import (
    MAX_CALLS_AT_ONCE,
    MAX_CONNECTIONS,
    NEVER_BUSY,
    OPS,
    REQUEST_DEADLINE_S,
    Op,
    RelayService,
    StartServer,
)

log = logging.getLogger(__name__)

_LOGGED_ROSTER_CHARS = 32
"""The length of a fingerprint. What arrives may be anything."""


class Guard:
    """Who may call the operations that are only for relays."""

    def __init__(self, me: RelayName, roster: Roster, *, certificates: bool) -> None:
        self._peers = frozenset(roster.names) - {me}
        self._fingerprint = roster.fingerprint
        self._certificates = certificates

    def check(self, request: wire.Request, certificate: Mapping[str, Any] | None) -> None:
        """Raises `Unauthenticated` or `RosterMismatch`.

        Without TLS the name is only what the caller says, and proves nothing.
        """
        if not OPS[request.op].relays_only:
            return
        if request.caller not in self._peers:
            raise Unauthenticated("not another relay of this roster")
        if self._certificates and _common_name(certificate) != request.caller:
            raise Unauthenticated("the certificate is not of that relay")
        if request.roster != self._fingerprint:
            theirs = (request.roster or "")[:_LOGGED_ROSTER_CHARS]
            fields = {"peer": request.caller, "theirs": theirs}
            log.warning("roster.mismatch", extra={"fields": fields})
            raise RosterMismatch("this relay has another roster")


class Server:
    """A `RunningServer`. Made by `start_server`."""

    def __init__(
        self, service: RelayService, roster: Roster, tls: ssl.SSLContext | None
    ) -> None:
        self._service = service
        self._guard = Guard(service.name, roster, certificates=tls is not None)
        self._tls = tls
        self._connections: set[asyncio.Task[None]] = set()
        self._calls = 0
        self._listener: asyncio.Server | None = None
        self._port = 0

    async def listen(self, host: str, port: int) -> None:
        # No `ssl=`: asyncio would give us a connection only after its handshake, and
        # one that never sends a byte would not be counted.
        self._listener = await asyncio.start_server(
            self._accept, host, port, backlog=MAX_CONNECTIONS
        )
        self._port = self._listener.sockets[0].getsockname()[1]

    @property
    def port(self) -> int:
        return self._port

    async def close(self) -> None:
        if self._listener is None:
            return
        self._listener.close()
        for connection in self._connections:
            connection.cancel()
        await asyncio.gather(*self._connections, return_exceptions=True)
        await self._listener.wait_closed()

    # -- one connection -------------------------------------------------------

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(self._connections) >= MAX_CONNECTIONS:
            writer.transport.abort()
            return
        if self._tls:
            # What the caller sends now is the handshake: it must wait in the system
            # until `_serve` starts TLS, or the plain reader would take it.
            writer.transport.pause_reading()  # type: ignore[attr-defined]
        connection = asyncio.create_task(self._serve(reader, writer))
        self._connections.add(connection)
        connection.add_done_callback(self._connections.discard)

        def close_if_never_ran(done: asyncio.Task[None]) -> None:
            # A task cancelled before it first ran never reaches the abort in
            # `_serve`, and a connection left open keeps `close` waiting for ever.
            if done.cancelled():
                writer.transport.abort()

        connection.add_done_callback(close_if_never_ran)

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            if self._tls:
                await _start_tls(writer, self._tls)
            # So that `drain` waits until everything was handed to the system, and
            # not only until little is left. After TLS, which changes the transport.
            writer.transport.set_write_buffer_limits(high=0)
            await self._converse(reader, writer)
        except (OSError, asyncio.IncompleteReadError):
            # Too slow, or gone. There is nobody to answer. `TimeoutError` is here too.
            writer.transport.abort()
        except BaseException:
            writer.transport.abort()
            raise
        else:
            writer.close()

    async def _converse(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            async with asyncio.timeout(REQUEST_DEADLINE_S):
                payload = await wire.read_frame(reader)
            request = wire.decode_request(payload)
        except WireError as error:
            await self._send(writer, self._refusal(BadRequest(str(error)), 0))
            return
        except wire.MalformedRequest as error:
            await self._send(writer, self._refusal(error, error.request_id))
            return

        counted = request.op not in NEVER_BUSY
        try:
            self._guard.check(request, writer.get_extra_info("peercert"))
            if counted and self._calls >= MAX_CALLS_AT_ONCE:
                raise RelayBusy("too many calls at once")
        except RelayError as error:
            await self._send(writer, self._refusal(error, request.id))
            return

        # No `await` since the check, so no other call can have taken the place.
        self._calls += counted
        try:
            await self._send(writer, await self._answer_unless_gone(request, reader))
        finally:
            self._calls -= counted

    async def _send(self, writer: asyncio.StreamWriter, frame: bytes) -> None:
        async with asyncio.timeout(REQUEST_DEADLINE_S):
            writer.write(frame)
            await writer.drain()

    def _refusal(self, error: Exception, request_id: int) -> bytes:
        return wire.encode_error(error, request_id=request_id, epoch=self._service.epoch)

    # -- one call -------------------------------------------------------------

    async def _answer_unless_gone(
        self, request: wire.Request, reader: asyncio.StreamReader
    ) -> bytes:
        """The answer, or `ConnectionResetError` as soon as the caller hangs up.

        A caller sends nothing after its request, so the only thing left to read is
        the end of the stream.
        """
        answer = asyncio.create_task(self._answer(request))
        hung_up = asyncio.create_task(reader.read(1))
        try:
            await asyncio.wait({answer, hung_up}, return_when=asyncio.FIRST_COMPLETED)
            if answer.done():
                return answer.result()
            raise ConnectionResetError("the caller hung up")
        finally:
            answer.cancel()
            hung_up.cancel()
            await asyncio.gather(answer, hung_up, return_exceptions=True)

    async def _answer(self, request: wire.Request) -> bytes:
        try:
            body = wire.decode_request_body(request.op, request.body)
            result = await self._ask_relay(request.op, body)
            return wire.encode_response(
                request.op, result, request_id=request.id, epoch=self._service.epoch
            )
        except RelayError as error:
            return self._refusal(error, request.id)
        except Exception as error:
            _log_bug(request.op, error)
            return self._refusal(error, request.id)

    async def _ask_relay(self, op: Op, body: Any) -> object:
        relay = self._service
        match op:
            case Op.STORE:
                return await relay.store(body)
            case Op.FETCH:
                return await relay.fetch(body.mailbox_id, body.skip)
            case Op.ACK:
                return await relay.ack(
                    body.mailbox_id, body.credential, body.envelope_ids
                )
            case Op.PUBLISH_PREKEYS:
                await relay.publish_prekeys(body.user_id, body.bundle)
                return None
            case Op.GET_PREKEYS:
                return await relay.get_prekeys(body.user_id)
            case Op.STATUS:
                return await relay.status()
            case Op.PROBE:
                return None  # The epoch, in every answer, is all it asks for.
            case Op.PULL:
                return await relay.pull_page(body.for_relay, body.cursor)
            case Op.DIGEST:
                return await relay.digest(body)
            case Op.PUSH:
                return await relay.push(body)
            case Op.FETCH_IDS:
                return await relay.fetch_ids(body.mailbox_id, body.envelope_ids)
            case _:
                assert_never(op)


async def _start_tls(writer: asyncio.StreamWriter, context: ssl.SSLContext) -> None:
    """The handshake, then TLS on this connection. Each step of it has a deadline."""
    if sys.version_info >= (3, 12):
        await writer.start_tls(
            context,
            ssl_handshake_timeout=REQUEST_DEADLINE_S,
            ssl_shutdown_timeout=REQUEST_DEADLINE_S,
        )
    else:  # 3.11 cannot shorten the shutdown.
        await writer.start_tls(context, ssl_handshake_timeout=REQUEST_DEADLINE_S)


async def start_server(
    service: RelayService,
    roster: Roster,
    *,
    host: str,
    port: int,
    tls: ssl.SSLContext | None = None,
) -> Server:
    """Serve `service` until closed. Returns once it is listening."""
    server = Server(service, roster, tls)
    await server.listen(host, port)
    return server


def _common_name(certificate: Mapping[str, Any] | None) -> str | None:
    """The name a verified certificate carries. None without one."""
    for part in (certificate or {}).get("subject", ()):
        for key, value in part:
            if key == "commonName":
                return str(value)
    return None


def _log_bug(op: Op, error: Exception) -> None:
    """`native/logs.py` writes what failed and where, but not the message."""
    log.error("server.internal", exc_info=error, extra={"fields": {"op": op.value}})


if TYPE_CHECKING:
    _: StartServer = start_server
