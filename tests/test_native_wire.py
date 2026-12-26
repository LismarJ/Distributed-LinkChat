"""The wire codec: what goes out comes back, and nothing malformed gets in."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import random
from typing import Any

import msgpack
import pytest

from linkchat.core import constants
from linkchat.core.ports import (
    BadRequest,
    DigestAnswer,
    DigestQuery,
    MailboxFull,
    PullPage,
    PushBatch,
    Record,
    RelayError,
    RelayState,
    RelayStatus,
    RelayUnreachable,
    StoreOutcome,
)
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    Epoch,
    MailboxDigest,
    MailboxId,
    RelayName,
    UserId,
)
from linkchat.native import bodies, wire
from linkchat.native.checks import WireError
from linkchat.native.contracts import (
    EXCEPTIONS,
    LENGTH_PREFIX_BYTES,
    MAX_CURSOR_CHARS,
    MAX_FRAME_BYTES,
    OPS,
    ErrorCode,
    Op,
)

MAILBOX = MailboxId("a" * 64)
ENVELOPE = EnvelopeId("b" * 64)
USER = UserId("c" * 64)
RELAY = RelayName("relay-1")
ROSTER = "f" * 32
REQUEST_ID = 2**64 - 1
EPOCH = Epoch(2**63 + 5)
RECORD = Record(MAILBOX, ENVELOPE, b"\x00\xff" * 100, 1.8e9)

STATUS = RelayStatus(
    name=RELAY,
    state=RelayState.SYNCING,
    records=3,
    tombstones=0,
    mailboxes=2,
    hinted_records=1,
    loops_last_ok={"probe": 12.5},
    epoch=EPOCH,
    roster_fingerprint=ROSTER,
    reachable={RelayName("relay-2"): True, RelayName("relay-3"): False},
    peer_epochs={RelayName("relay-2"): Epoch(7)},
    under_replicated=4,
)

REQUESTS: dict[Op, Any] = {
    Op.STORE: RECORD,
    Op.FETCH: bodies.Fetch(MAILBOX, (ENVELOPE,)),
    Op.ACK: bodies.Ack(MAILBOX, Credential(b"signature"), (ENVELOPE,)),
    Op.PUBLISH_PREKEYS: bodies.PublishPrekeys(USER, b"bundle"),
    Op.GET_PREKEYS: bodies.GetPrekeys(USER),
    Op.STATUS: None,
    Op.PROBE: None,
    Op.PULL: bodies.Pull(RELAY, "cursor"),
    Op.DIGEST: DigestQuery({MAILBOX: MailboxDigest(b"d" * 32)}, (USER,)),
    Op.PUSH: PushBatch((RECORD,), {USER: b"bundle"}),
    Op.FETCH_IDS: bodies.FetchIds(MAILBOX, (ENVELOPE,)),
}

RESPONSES: dict[Op, Any] = {
    Op.STORE: StoreOutcome.ALREADY_PRESENT,
    Op.FETCH: (RECORD,),
    Op.ACK: 1,
    Op.PUBLISH_PREKEYS: None,
    Op.GET_PREKEYS: b"bundle",
    Op.STATUS: STATUS,
    Op.PROBE: None,
    Op.PULL: PullPage((RECORD,), {USER: b"bundle"}, None),
    Op.DIGEST: DigestAnswer(
        frozenset({MAILBOX}), {MailboxId("d" * 64): (ENVELOPE,)}, frozenset({USER})
    ),
    Op.PUSH: (StoreOutcome.STORED, StoreOutcome.FULL),
    Op.FETCH_IDS: (RECORD,),
}


def request_payload(op: Op) -> bytes:
    frame = wire.encode_request(
        op, REQUESTS[op], request_id=REQUEST_ID, caller=RELAY, roster=ROSTER
    )
    return frame[LENGTH_PREFIX_BYTES:]


def response_payload(op: Op) -> bytes:
    frame = wire.encode_response(op, RESPONSES[op], request_id=REQUEST_ID, epoch=EPOCH)
    return frame[LENGTH_PREFIX_BYTES:]


def changed(payload: bytes, **fields: object) -> bytes:
    return bytes(msgpack.packb({**msgpack.unpackb(payload), **fields}))


def without(payload: bytes, field: str) -> bytes:
    message = msgpack.unpackb(payload)
    return bytes(msgpack.packb({k: v for k, v in message.items() if k != field}))


def ids(count: int) -> list[str]:
    return [f"{number:064x}" for number in range(count)]


# -- frames -------------------------------------------------------------------


async def read(data: bytes) -> bytes:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return await wire.read_frame(reader)


def test_a_frame_is_its_length_and_then_its_body() -> None:
    frame = wire.encode_request(Op.STATUS, None, request_id=1, caller=RELAY)
    length = int.from_bytes(frame[:LENGTH_PREFIX_BYTES], "big")
    assert length == len(frame) - LENGTH_PREFIX_BYTES


async def test_a_frame_is_put_back_together_however_tcp_cuts_it() -> None:
    frame = wire.encode_request(Op.STORE, RECORD, request_id=1, caller=RELAY, roster=None)
    reader = asyncio.StreamReader()
    reading = asyncio.create_task(wire.read_frame(reader))
    for byte in frame:
        reader.feed_data(bytes([byte]))
        await asyncio.sleep(0)
    assert await reading == frame[LENGTH_PREFIX_BYTES:]


async def test_reading_stops_at_the_end_of_the_frame() -> None:
    assert await read(b"\x00\x00\x00\x02abNEXT") == b"ab"


@pytest.mark.parametrize("data", [b"", b"\x00\x00", b"\x00\x00\x00\x05abc"])
async def test_a_truncated_frame_is_an_error(data: bytes) -> None:
    with pytest.raises(asyncio.IncompleteReadError):
        await read(data)


async def test_an_oversize_frame_is_refused_before_its_body_arrives() -> None:
    """No body is ever sent here: a reader that waited for it would time out."""
    reader = asyncio.StreamReader()
    reader.feed_data((MAX_FRAME_BYTES + 1).to_bytes(LENGTH_PREFIX_BYTES, "big"))
    with pytest.raises(WireError):
        await asyncio.wait_for(wire.read_frame(reader), 1)


async def test_the_largest_frame_is_accepted() -> None:
    body = bytes(MAX_FRAME_BYTES)
    prefix = len(body).to_bytes(LENGTH_PREFIX_BYTES, "big")
    assert await read(prefix + body) == body


def test_an_oversize_message_is_never_sent() -> None:
    record = dataclasses.replace(RECORD, envelope=bytes(MAX_FRAME_BYTES))
    with pytest.raises(ValueError):
        wire.encode_request(Op.STORE, record, request_id=1, caller=RELAY)


# -- round trips --------------------------------------------------------------


@pytest.mark.parametrize("op", Op)
def test_a_request_comes_back_as_it_went(op: Op) -> None:
    request = wire.decode_request(request_payload(op))
    assert (request.op, request.id) == (op, REQUEST_ID)
    assert (request.caller, request.roster) == (RELAY, ROSTER)
    assert wire.decode_request_body(op, request.body) == REQUESTS[op]


@pytest.mark.parametrize("op", Op)
def test_a_response_comes_back_as_it_went(op: Op) -> None:
    response = wire.decode_response(op, response_payload(op), request_id=REQUEST_ID)
    assert response == wire.Response(EPOCH, RESPONSES[op])


def test_no_bundle_is_a_normal_answer() -> None:
    frame = wire.encode_response(Op.GET_PREKEYS, None, request_id=1, epoch=EPOCH)
    payload = frame[LENGTH_PREFIX_BYTES:]
    assert wire.decode_response(Op.GET_PREKEYS, payload, request_id=1).body is None


def test_a_hint_never_goes_on_the_wire() -> None:
    record = dataclasses.replace(RECORD, hint=RELAY)
    frame = wire.encode_request(Op.STORE, record, request_id=1, caller=RELAY)
    body = msgpack.unpackb(frame[LENGTH_PREFIX_BYTES:])["body"]
    assert set(body) == {"mailbox_id", "envelope_id", "envelope", "expires_at"}


def test_a_client_sends_no_roster() -> None:
    frame = wire.encode_request(Op.STATUS, None, request_id=1, caller="client")
    payload = frame[LENGTH_PREFIX_BYTES:]
    assert "roster" not in msgpack.unpackb(payload)
    assert wire.decode_request(payload).roster is None


# -- malformed requests -------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"v": 2},
        {"v": True},
        {"op": "wait"},
        {"op": 7},
        {"from": None},
        {"roster": 5},
    ],
    ids=str,
)
def test_a_bad_envelope_is_refused_and_keeps_its_id(fields: dict[str, object]) -> None:
    """With another id the caller would see an unreachable relay, not its own error."""
    with pytest.raises(BadRequest) as caught:
        wire.decode_request(changed(request_payload(Op.STORE), **fields))
    assert isinstance(caught.value, wire.MalformedRequest)
    assert caught.value.request_id == REQUEST_ID


@pytest.mark.parametrize("bad_id", [-1, True, "1", 1.0, None])
def test_an_unusable_id_is_answered_as_zero(bad_id: object) -> None:
    with pytest.raises(wire.MalformedRequest) as caught:
        wire.decode_request(changed(request_payload(Op.STORE), id=bad_id))
    assert caught.value.request_id == 0


@pytest.mark.parametrize("field", ["v", "op", "id", "from", "body"])
def test_every_envelope_field_is_required(field: str) -> None:
    with pytest.raises(BadRequest):
        wire.decode_request(without(request_payload(Op.STORE), field))


@pytest.mark.parametrize("op", Op)
def test_only_relays_must_send_their_roster(op: Op) -> None:
    payload = without(request_payload(op), "roster")
    if OPS[op].relays_only:
        with pytest.raises(BadRequest):
            wire.decode_request(payload)
    else:
        assert wire.decode_request(payload).roster is None


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"\xc1",
        msgpack.packb([1, 2]),
        msgpack.packb({1: 2}),
        msgpack.packb({}) + b"extra",
        b"\x81\xa1v\xa1\xff",
        b"\xdd\xff\xff\xff\xff",
        b"\x91" * 5_000,
    ],
    ids=[
        "empty",
        "no such type",
        "not a map",
        "integer key",
        "trailing bytes",
        "not utf-8",
        "huge announced list",
        "deep nesting",
    ],
)
def test_bytes_that_are_not_a_message_are_refused(payload: bytes) -> None:
    with pytest.raises(BadRequest):
        wire.decode_request(payload)


def test_unknown_fields_are_ignored() -> None:
    request = wire.decode_request(changed(request_payload(Op.STORE), later=1))
    body = {**request.body, "later": 1}  # type: ignore[dict-item]
    assert wire.decode_request_body(Op.STORE, body) == RECORD


BAD_FIELDS: list[tuple[Op, str, object]] = [
    (Op.STORE, "mailbox_id", "a" * 63),
    (Op.STORE, "mailbox_id", "A" * 64),
    (Op.STORE, "mailbox_id", "a" * 64 + "\n"),
    (Op.STORE, "mailbox_id", b"a" * 64),
    (Op.STORE, "envelope", "text"),
    (Op.STORE, "expires_at", True),
    (Op.STORE, "expires_at", "1"),
    (Op.FETCH, "skip", ids(constants.MAX_LISTED_IDS + 1)),
    (Op.FETCH, "skip", {}),
    (Op.FETCH, "skip", [1]),
    (Op.ACK, "credential", "text"),
    (Op.ACK, "envelope_ids", []),
    (Op.ACK, "envelope_ids", ids(constants.MAX_ACK_IDS + 1)),
    (Op.PUBLISH_PREKEYS, "bundle", b""),
    (Op.PUBLISH_PREKEYS, "bundle", bytes(constants.MAX_BUNDLE_BYTES + 1)),
    (Op.GET_PREKEYS, "user_id", None),
    (Op.PULL, "for_relay", 1),
    (Op.PULL, "cursor", "c" * (MAX_CURSOR_CHARS + 1)),
    (Op.PULL, "cursor", 1),
    (Op.DIGEST, "mailboxes", {MAILBOX: b"d" * 31}),
    (Op.DIGEST, "mailboxes", {"short": b"d" * 32}),
    (Op.DIGEST, "mailboxes", []),
    (
        Op.DIGEST,
        "mailboxes",
        dict.fromkeys(ids(constants.DIGEST_BATCH + 1), b"d" * 32),
    ),
    (Op.DIGEST, "users", ids(constants.DIGEST_BATCH + 1)),
    (Op.PUSH, "records", [{}]),
    (Op.PUSH, "records", [None]),
    (Op.PUSH, "bundles", {USER: b""}),
    (Op.PUSH, "bundles", dict.fromkeys(ids(constants.CHUNK_BUNDLES + 1), b"b")),
    (Op.FETCH_IDS, "envelope_ids", []),
    (Op.FETCH_IDS, "envelope_ids", ids(constants.CHUNK_RECORDS + 1)),
]


@pytest.mark.parametrize(
    ("op", "field", "value"),
    BAD_FIELDS,
    ids=[f"{op.value}-{field}-{n}" for n, (op, field, _) in enumerate(BAD_FIELDS)],
)
def test_a_bad_field_is_a_bad_request(op: Op, field: str, value: object) -> None:
    body = msgpack.unpackb(request_payload(op))["body"]
    with pytest.raises(BadRequest) as caught:
        wire.decode_request_body(op, {**body, field: value})
    assert MAILBOX not in str(caught.value), "the message goes to a log"


def test_too_many_records_are_a_bad_request() -> None:
    body = msgpack.unpackb(request_payload(Op.PUSH))["body"]
    records = body["records"] * (constants.CHUNK_RECORDS + 1)
    with pytest.raises(BadRequest):
        wire.decode_request_body(Op.PUSH, {**body, "records": records})


@pytest.mark.parametrize("op", Op)
def test_every_body_field_is_required(op: Op) -> None:
    body = msgpack.unpackb(request_payload(op))["body"]
    for field in body:
        with pytest.raises(BadRequest):
            wire.decode_request_body(op, {k: v for k, v in body.items() if k != field})


@pytest.mark.parametrize("op", Op)
def test_a_body_that_is_not_a_map_is_refused(op: Op) -> None:
    with pytest.raises(BadRequest):
        wire.decode_request_body(op, None)


# -- errors -------------------------------------------------------------------


def error_payload(error: Exception) -> bytes:
    frame = wire.encode_error(error, request_id=REQUEST_ID, epoch=EPOCH)
    return frame[LENGTH_PREFIX_BYTES:]


@pytest.mark.parametrize("code", ErrorCode)
def test_an_error_is_raised_again_on_the_other_side(code: ErrorCode) -> None:
    payload = error_payload(EXCEPTIONS[code]("why"))
    assert msgpack.unpackb(payload)["err"] == code.value
    assert msgpack.unpackb(payload)["epoch"] == EPOCH
    with pytest.raises(RelayError) as caught:
        wire.decode_response(Op.STORE, payload, request_id=REQUEST_ID)
    assert type(caught.value) is EXCEPTIONS[code]


def test_a_malformed_request_travels_as_a_bad_request() -> None:
    payload = error_payload(wire.MalformedRequest("why", request_id=1))
    assert msgpack.unpackb(payload)["err"] == "bad_request"


@pytest.mark.parametrize("bug", [KeyError(MAILBOX), RelayUnreachable(MAILBOX)])
def test_a_bug_says_nothing_about_itself(bug: Exception) -> None:
    payload = error_payload(bug)
    assert msgpack.unpackb(payload)["err"] == "internal"
    assert MAILBOX.encode() not in payload


def test_an_unknown_error_code_is_a_plain_relay_error() -> None:
    payload = changed(error_payload(MailboxFull("why")), err="invented_later")
    with pytest.raises(RelayError) as caught:
        wire.decode_response(Op.STORE, payload, request_id=REQUEST_ID)
    assert type(caught.value) is RelayError


# -- malformed responses ------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"v": 2},
        {"id": 1},
        {"epoch": -1},
        {"epoch": None},
        {"ok": 1},
        {"body": "invented"},
        {"body": None},
    ],
    ids=str,
)
def test_a_malformed_answer_is_no_answer(fields: dict[str, object]) -> None:
    payload = changed(response_payload(Op.STORE), **fields)
    with pytest.raises(RelayUnreachable):
        wire.decode_response(Op.STORE, payload, request_id=REQUEST_ID)


def test_a_digest_answer_may_not_list_too_many_ids_in_all() -> None:
    """Each mailbox is within the limit; together they are not."""
    half = ids(constants.MAX_LISTED_IDS // 2 + 1)
    body = {"equal": [], "differing": {"1" * 64: half, "2" * 64: half}}
    payload = changed(response_payload(Op.DIGEST), body={**body, "missing_users": []})
    with pytest.raises(RelayUnreachable):
        wire.decode_response(Op.DIGEST, payload, request_id=REQUEST_ID)


# -- anything at all ----------------------------------------------------------


@pytest.mark.parametrize("op", Op)
def test_damaged_bytes_never_raise_anything_unexpected(op: Op) -> None:
    """The server and the client only catch `RelayError`."""
    rng = random.Random(op.value)
    for payload in (request_payload(op), response_payload(op)):
        for _ in range(500):
            damaged = bytearray(payload)
            for _ in range(rng.randint(1, 4)):
                damaged[rng.randrange(len(damaged))] = rng.randrange(256)
            with contextlib.suppress(BadRequest):
                request = wire.decode_request(bytes(damaged))
                wire.decode_request_body(request.op, request.body)
            with contextlib.suppress(RelayError):
                wire.decode_response(op, bytes(damaged), request_id=REQUEST_ID)
