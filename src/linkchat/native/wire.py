"""What is on the wire: frames, and the envelope of requests and responses.

A frame is a 4-byte length and a msgpack body. This module turns Python values into
frames and back. It opens no connection and knows nothing about what a relay holds.

Everything that arrives is distrusted: a field reaches the rest of the program only
after its type and size were checked, inside a frozen dataclass. A check that fails
raises `WireError`, and each side turns it into what its caller understands:

- the server refuses the request: `BadRequest`;
- the caller has no usable answer: `RelayUnreachable`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import msgpack

from linkchat.core.ports import BadRequest, RelayError, RelayUnreachable
from linkchat.core.types import Epoch

from . import checks
from .bodies import REQUESTS, RESPONSES
from .checks import WireError
from .contracts import (
    EXCEPTIONS,
    LENGTH_PREFIX_BYTES,
    MAX_FRAME_BYTES,
    OPS,
    WIRE_VERSION,
    ErrorCode,
    Op,
)

_CODES = {error: code for code, error in EXCEPTIONS.items()}
_INTERNAL_MESSAGE = "internal error"


class MalformedRequest(BadRequest):
    """A request whose envelope cannot be used. `request_id` is 0 if it had no usable id.

    The answer must repeat the id: with another one, the caller would take it for no
    answer at all and never learn that its request was wrong.
    """

    def __init__(self, message: str, *, request_id: int) -> None:
        super().__init__(message)
        self.request_id = request_id


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Request:
    """A request whose envelope was checked and whose body was not.

    The server decides who may call, and whether it has room, before it spends time
    on the body: see `decode_request_body`.
    """

    op: Op
    id: int
    caller: str
    """Only what the caller says it is."""

    roster: str | None
    body: object


@dataclass(frozen=True, slots=True)
class Response:
    epoch: Epoch
    body: Any


# ---------------------------------------------------------------------------
# Frames
# ---------------------------------------------------------------------------


async def read_frame(reader: asyncio.StreamReader) -> bytes:
    """The body of the next frame.

    Raises:
        WireError: it announces more than `MAX_FRAME_BYTES`. Nothing more was read.
        asyncio.IncompleteReadError: the other side closed before the end.
    """
    prefix = await reader.readexactly(LENGTH_PREFIX_BYTES)
    length = int.from_bytes(prefix, "big")
    if length > MAX_FRAME_BYTES:
        raise WireError("the frame is too long")
    return await reader.readexactly(length)


def _encode_frame(message: Mapping[str, object]) -> bytes:
    payload: bytes = msgpack.packb(message, use_bin_type=True)
    if len(payload) > MAX_FRAME_BYTES:
        raise WireError("the message does not fit in a frame")
    return len(payload).to_bytes(LENGTH_PREFIX_BYTES, "big") + payload


def _decode_message(payload: bytes) -> dict[str, object]:
    try:
        # Its limits default to the size of `payload`, so a list that announces
        # more elements than there are bytes is refused without reserving memory.
        message = msgpack.unpackb(payload, raw=False, strict_map_key=True)
    except (ValueError, msgpack.UnpackException) as error:
        # Not `{error}`: it can quote the bytes.
        raise WireError("the body is not valid msgpack") from error
    return checks.a_map(message, "message")


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def encode_request(
    op: Op, body: Any, *, request_id: int, caller: str, roster: str | None = None
) -> bytes:
    """A whole frame. `body` is the dataclass of `op`, or None if it has none.

    Raises `WireError`, a `ValueError`, if it does not fit in a frame.
    """
    message = {
        "v": WIRE_VERSION,
        "op": op.value,
        "id": request_id,
        "from": caller,
        "body": REQUESTS[op].encode(body),
    }
    return _encode_frame(message if roster is None else {**message, "roster": roster})


def decode_request(payload: bytes) -> Request:
    """Check the envelope of a request. Raises `MalformedRequest`."""
    request_id = 0
    try:
        message = _decode_message(payload)
        request_id = checks.get(message, "id", checks.u64)
        _check_version(message)
        op = _op(checks.required(message, "op"))
        needs_roster = OPS[op].relays_only or "roster" in message
        roster = checks.get(message, "roster", checks.text) if needs_roster else None
        return Request(
            op=op,
            id=request_id,
            caller=checks.get(message, "from", checks.text),
            roster=roster,
            body=checks.required(message, "body"),
        )
    except WireError as error:
        raise MalformedRequest(str(error), request_id=request_id) from error


def decode_request_body(op: Op, body: object) -> Any:
    """The dataclass `op` carries, checked. Raises `BadRequest`."""
    try:
        return REQUESTS[op].decode(body)
    except WireError as error:
        raise BadRequest(str(error)) from error


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------


def encode_response(op: Op, body: Any, *, request_id: int, epoch: Epoch) -> bytes:
    """A whole frame, for a call that worked."""
    return _encode_frame(
        {
            "v": WIRE_VERSION,
            "id": request_id,
            "epoch": epoch,
            "ok": True,
            "body": RESPONSES[op].encode(body),
        }
    )


def encode_error(error: Exception, *, request_id: int, epoch: Epoch) -> bytes:
    """A whole frame, for a call that raised.

    Anything without a code of its own is a bug. It is sent as `internal` and without
    its text, which could hold anything.
    """
    code = _error_code(error)
    message = _INTERNAL_MESSAGE if code is ErrorCode.INTERNAL else str(error)
    return _encode_frame(
        {
            "v": WIRE_VERSION,
            "id": request_id,
            "epoch": epoch,
            "ok": False,
            "err": code.value,
            "msg": message,
        }
    )


def decode_response(op: Op, payload: bytes, *, request_id: int) -> Response:
    """What the relay answered.

    Raises:
        RelayError: the relay answered with an error; the class says which.
        RelayUnreachable: this is not a well-formed answer to `request_id`.
    """
    try:
        message = _decode_message(payload)
        _check_version(message)
        if checks.get(message, "id", checks.u64) != request_id:
            raise WireError("the answer is to another request")
        epoch = checks.get(message, "epoch", checks.epoch)
        if checks.get(message, "ok", checks.flag):
            return Response(epoch, RESPONSES[op].decode(checks.required(message, "body")))
        failure = _exception(message)
    except WireError as error:
        raise RelayUnreachable(f"unusable answer: {error}") from error
    raise failure


def _error_code(error: Exception) -> ErrorCode:
    """The code of its class, or of the closest base that has one."""
    for kind in type(error).__mro__:
        if kind in _CODES:
            return _CODES[kind]
    return ErrorCode.INTERNAL


def _exception(message: Mapping[str, object]) -> RelayError:
    code = checks.get(message, "err", checks.text)
    text = checks.get(message, "msg", checks.text)
    try:
        return EXCEPTIONS[ErrorCode(code)](text)
    except ValueError:
        return RelayError(text)  # a code added after this version


def _check_version(message: Mapping[str, object]) -> None:
    if checks.get(message, "v", checks.u64) != WIRE_VERSION:
        raise WireError("v: not a version this process speaks")


def _op(value: object) -> Op:
    try:
        return Op(value)
    except ValueError as error:
        raise WireError("op: unknown") from error
