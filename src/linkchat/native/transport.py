"""One call to one relay: connect, send a frame, read a frame, close.

The only module that opens connections, so TLS and injected faults have one place to
go and nothing can escape them.

It never retries and never tries another relay. A timeout does not say whether the
call ran, and what to do about that depends on what the call was for: the caller
decides.
"""

from __future__ import annotations

import asyncio
import secrets
import ssl
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, NoReturn

from linkchat.core.ports import RelayUnreachable
from linkchat.core.roster import Address
from linkchat.core.types import RelayName

from . import wire
from .checks import WireError
from .contracts import OPS, Op, Resolver
from .faults import UNHARMED, Fate, FaultTable

REQUEST_ID_BITS = 64

Connection = tuple[asyncio.StreamReader, asyncio.StreamWriter]


@dataclass(frozen=True, slots=True)
class Transport:
    """How this process calls relays. It holds no connection, only configuration."""

    caller: str
    """This relay's roster name, or `CLIENT_CALLER`."""

    resolve: Resolver
    roster: str | None = None
    """This relay's roster fingerprint. None in a client."""

    tls: ssl.SSLContext | None = None
    faults: FaultTable | None = None

    async def call(self, name: RelayName, op: Op, body: Any) -> wire.Response:
        """Ask `name` to do `op`. `body` is what `bodies.REQUESTS[op]` carries.

        Takes at most the timeout of `op`, which covers everything from connecting to
        the last byte of the answer.

        Raises:
            RelayUnreachable: no usable answer. The call may have run.
            RelayError: the relay answered with this error.
            ValueError: the request does not fit in a frame. Nothing was sent.
        """
        request_id = secrets.randbits(REQUEST_ID_BITS)
        frame = wire.encode_request(
            op, body, request_id=request_id, caller=self.caller, roster=self.roster
        )
        addresses = self.resolve(name)
        fate = self.faults.fate_of_call(name) if self.faults else UNHARMED
        try:
            async with asyncio.timeout(OPS[op].timeout_s):
                payload = await self._deliver(name, addresses, frame, fate)
        except TimeoutError as error:
            raise RelayUnreachable(f"{name} did not answer in time") from error
        except (OSError, asyncio.IncompleteReadError, WireError) as error:
            raise RelayUnreachable(f"{name} gave no usable answer: {error}") from error
        return wire.decode_response(op, payload, request_id=request_id)

    async def _deliver(
        self, name: RelayName, addresses: Sequence[Address], frame: bytes, fate: Fate
    ) -> bytes:
        """Send the frame as `fate` says, and return the last answer."""
        payload = None
        if fate.delay_s:
            await asyncio.sleep(fate.delay_s)
        for _ in range(fate.deliveries):
            reader, writer = await self._connect(name, addresses)
            payload = await _exchange(reader, writer, frame)
        if payload is None or not fate.answered:
            await _silence()
        return payload

    async def _connect(self, name: RelayName, addresses: Sequence[Address]) -> Connection:
        """Try every address at once and keep the first connection that opens.

        During a partition an address does not refuse, it stays silent. Tried one after
        another, the silent one would use up the time of the whole call.
        """
        attempts = [asyncio.create_task(self._open(name, a)) for a in addresses]
        waiting = set(attempts)
        winner: asyncio.Task[Connection] | None = None
        try:
            while waiting and winner is None:
                done, waiting = await asyncio.wait(
                    waiting, return_when=asyncio.FIRST_COMPLETED
                )
                winner = next((task for task in done if task.exception() is None), None)
        finally:
            for task in attempts:
                if task is not winner:
                    task.add_done_callback(_discard)
                    task.cancel()
        if winner is None:
            raise ConnectionError("no address accepted the connection")
        return winner.result()

    async def _open(self, name: RelayName, address: Address) -> Connection:
        # The certificate carries the relay's name, whatever address it is reached at.
        server_hostname = name if self.tls else None
        return await asyncio.open_connection(
            address.host, address.port, ssl=self.tls, server_hostname=server_hostname
        )


async def _exchange(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, frame: bytes
) -> bytes:
    """Send one frame, read one, and close whatever happens.

    Only the reading ends the exchange: closing our sending side earlier would tell the
    server that we hung up.
    """
    try:
        writer.write(frame)
        await writer.drain()
        payload = await wire.read_frame(reader)
    except BaseException:
        # `close` would first wait to deliver what is unsent, to a relay that may be
        # gone for good. This frees the socket now.
        writer.transport.abort()
        raise
    writer.close()
    return payload


async def _silence() -> NoReturn:
    """What a lost message sounds like. The timeout of the call ends it."""
    await asyncio.Event().wait()
    raise AssertionError("nobody sets this event")


def _discard(attempt: asyncio.Task[Connection]) -> None:
    """Close a connection that was not needed, if it opened before it was cancelled."""
    if not attempt.cancelled() and attempt.exception() is None:
        _, writer = attempt.result()
        writer.transport.abort()
