"""The phase 2 interface freeze, as a test (blueprint step S0).

Two developers build against these names at the same time. If a test here fails, an
interface moved: agree on it with the other developer, follow "How to change
something frozen" in docs/design/phase-2-interface-freeze.md, then update the
expected value in the same commit. Never update it just to make the build pass.
"""

from __future__ import annotations

import dataclasses
import inspect
import os
from enum import Enum
from types import ModuleType

import msgpack
import pytest

from linkchat.core import constants, ports, roster
from linkchat.core.crypto.acks import ACK_CREDENTIAL_SIZE
from linkchat.core.envelope import ENVELOPE_SIZE
from linkchat.core.mailbox import DEFAULT_MAX_RECORDS_PER_MAILBOX
from linkchat.core.ports import RelayError, RelayUnreachable, StoreOutcome
from linkchat.native import contracts
from linkchat.native.contracts import (
    CLASS_LIMITS,
    EXCEPTIONS,
    MAX_FRAME_BYTES,
    OPS,
    ErrorCode,
    Op,
    WorkClass,
    call_timeout_s,
)

# -- signatures --------------------------------------------------------------

FROZEN_SIGNATURES = {
    ports.RelayGateway: {
        "store": "(self, record: Record) -> StoreOutcome",
        "fetch": "(self, mailbox_id: MailboxId, credential: Credential,"
        " skip: Sequence[EnvelopeId] = ()) -> Sequence[Record]",
        "ack": "(self, mailbox_id: MailboxId, credential: Credential,"
        " envelope_ids: Sequence[EnvelopeId]) -> None",
        "wait_for_mail": "(self, mailbox_id: MailboxId, credential: Credential,"
        " timeout_s: float, known: IdsDigest | None = None) -> bool",
        "publish_prekeys": "(self, user_id: UserId, bundle: bytes) -> None",
        "get_prekeys": "(self, user_id: UserId) -> bytes | None",
        "status": "(self) -> RelayStatus",
    },
    ports.RelayDirectory: {
        "relay_names": "(self) -> Sequence[RelayName]",
        "gateway": "(self, name: RelayName) -> RelayGateway",
    },
    ports.RelayPeers: {
        "peer_names": "(self) -> Sequence[RelayName]",
        "probe": "(self, peer: RelayName) -> Epoch",
        "pull_page": "(self, peer: RelayName, for_relay: RelayName,"
        " cursor: str | None = None) -> PeerReply[PullPage]",
        "digest": "(self, peer: RelayName, query: DigestQuery)"
        " -> PeerReply[DigestAnswer]",
        "push": "(self, peer: RelayName, batch: PushBatch)"
        " -> PeerReply[Sequence[StoreOutcome]]",
        "fetch_ids": "(self, peer: RelayName, mailbox_id: MailboxId,"
        " envelope_ids: Sequence[EnvelopeId]) -> PeerReply[Sequence[Record]]",
        # Phase 1. Delete the line with the method: `pull` in S3, `handoff` in S5.
        "pull": "(self, peer: RelayName, for_relay: RelayName) -> PullResult",
        "handoff": "(self, peer: RelayName, records: Sequence[Record],"
        " tombstones: Sequence[Tombstone]) -> None",
    },
    ports.Clock: {
        "now": "(self) -> float",
        "monotonic": "(self) -> float",
        "sleep": "(self, seconds: float) -> None",
    },
    contracts.RelayService: {
        "name": "(self) -> RelayName",
        "epoch": "(self) -> Epoch",
        "store": "(self, record: Record) -> StoreOutcome",
        "fetch": "(self, mailbox_id: MailboxId, skip: Sequence[EnvelopeId])"
        " -> Sequence[Record]",
        "ack": "(self, mailbox_id: MailboxId, credential: Credential,"
        " envelope_ids: Sequence[EnvelopeId]) -> int",
        "wait_for_mail": "(self, mailbox_id: MailboxId, timeout_s: float,"
        " known: IdsDigest) -> bool",
        "publish_prekeys": "(self, user_id: UserId, bundle: bytes) -> None",
        "get_prekeys": "(self, user_id: UserId) -> bytes | None",
        "status": "(self) -> RelayStatus",
        "pull_page": "(self, for_relay: RelayName, cursor: str | None) -> PullPage",
        "digest": "(self, query: DigestQuery) -> DigestAnswer",
        "push": "(self, batch: PushBatch) -> Sequence[StoreOutcome]",
        "fetch_ids": "(self, mailbox_id: MailboxId,"
        " envelope_ids: Sequence[EnvelopeId]) -> Sequence[Record]",
    },
    contracts.StartServer: {
        "__call__": "(self, service: RelayService, roster: Roster, *, host: str,"
        " port: int, tls: ssl.SSLContext | None = None) -> RunningServer",
    },
    contracts.ConnectPeers: {
        "__call__": "(self, name: RelayName, roster: Roster, *,"
        " resolve: Resolver | None = None, tls: ssl.SSLContext | None = None)"
        " -> RelayPeers",
    },
    contracts.ConnectDirectory: {
        "__call__": "(self, roster: Roster, *, resolve: Resolver | None = None,"
        " tls: ssl.SSLContext | None = None) -> RelayDirectory",
    },
}

FROZEN_FIELDS = {
    ports.Record: "mailbox_id envelope_id envelope expires_at hint",
    ports.Tombstone: "mailbox_id envelope_id expires_at",
    ports.RelayStatus: "name state records tombstones mailboxes hinted_records"
    " loops_last_ok epoch roster_fingerprint reachable peer_epochs under_replicated",
    ports.PeerReply: "epoch value",
    ports.PullPage: "records bundles next_cursor",
    ports.DigestQuery: "mailboxes users",
    ports.DigestAnswer: "equal differing missing_users",
    ports.PushBatch: "records bundles",
}


SYNCHRONOUS = {
    "relay_names",
    "gateway",
    "peer_names",
    "now",
    "monotonic",
    "name",
    "epoch",
}
"""Every other method is `async`. `signature()` cannot show the difference."""


def signatures_of(protocol: type[object]) -> dict[str, str]:
    found = {}
    for name, member in vars(protocol).items():
        if name.startswith("_") and name != "__call__":
            continue
        function = member.fget if isinstance(member, property) else member
        if inspect.isfunction(function):
            # Annotations are strings here, and signature() prints their quotes.
            found[name] = str(inspect.signature(function)).replace("'", "")
    return found


@pytest.mark.parametrize("protocol", FROZEN_SIGNATURES, ids=lambda p: p.__name__)
def test_signatures_are_the_agreed_ones(protocol: type[object]) -> None:
    assert signatures_of(protocol) == FROZEN_SIGNATURES[protocol]


@pytest.mark.parametrize(
    "protocol",
    [p for p in FROZEN_SIGNATURES if "__call__" not in FROZEN_SIGNATURES[p]],
    ids=lambda p: p.__name__,
)
def test_the_same_methods_are_async(protocol: type[object]) -> None:
    for name in FROZEN_SIGNATURES[protocol]:
        is_async = inspect.iscoroutinefunction(getattr(protocol, name))
        assert is_async is (name not in SYNCHRONOUS), name


def test_only_the_server_factory_is_async() -> None:
    assert inspect.iscoroutinefunction(contracts.StartServer.__call__)
    assert not inspect.iscoroutinefunction(contracts.ConnectPeers.__call__)
    assert not inspect.iscoroutinefunction(contracts.ConnectDirectory.__call__)


@pytest.mark.parametrize("record", FROZEN_FIELDS, ids=lambda r: r.__name__)
def test_fields_are_the_agreed_ones(record: type) -> None:
    fields = getattr(record, "_fields", None) or [
        field.name for field in dataclasses.fields(record)
    ]
    assert list(fields) == FROZEN_FIELDS[record].split()


# -- what counts as a confirmation -------------------------------------------


def test_the_outcomes_that_confirm_are_exactly_these_three() -> None:
    """`sent` rests on this set. `TOMBSTONED` is phase 1's, and goes in S1."""
    assert {outcome for outcome in StoreOutcome if outcome.accepted} == {
        StoreOutcome.STORED,
        StoreOutcome.ALREADY_PRESENT,
        StoreOutcome.TOMBSTONED,
    }


# -- values and numbers -------------------------------------------------------

FROZEN_VALUES = {
    StoreOutcome: "stored already_present tombstoned expired full invalid",
    ports.RelayState: "syncing ready",
    ErrorCode: "full bad_request syncing busy credential bundle roster_mismatch"
    " unauthenticated internal",
}

FROZEN_OPS = {
    # op: (class, seconds, relays only, its own errors)
    "store": ("client", 5.0, False, {"full"}),
    "fetch": ("client", 2.0, False, {"syncing"}),
    "ack": ("client", 5.0, False, {"credential"}),
    "wait": ("waiters", 5.0, False, {"syncing"}),
    "publish_prekeys": ("client", 5.0, False, {"bundle", "full"}),
    "get_prekeys": ("client", 5.0, False, {"syncing"}),
    "status": ("control", 5.0, False, set()),
    "probe": ("control", 0.5, True, set()),
    "pull": ("peer", 2.0, True, set()),
    "digest": ("peer", 2.0, True, set()),
    "push": ("peer", 2.0, True, set()),
    "fetch_ids": ("peer", 2.0, True, set()),
}

FROZEN_CLASSES = {
    # class: (at once, refuse when full)
    "client": (256, False),
    "waiters": (1_000, True),
    "peer": (16, False),
    "control": (16, False),
}

FROZEN_NUMBERS = {
    contracts: {
        "WIRE_VERSION": 1,
        "LENGTH_PREFIX_BYTES": 4,
        "MAX_FRAME_BYTES": 1_048_576,
        "MAX_CURSOR_CHARS": 256,
        "MAX_CONNECTIONS": 1_500,
        "REQUEST_DEADLINE_S": 5.0,
    },
    constants: {
        "WRITE_COPIES": 3,
        "MESSAGE_TTL_S": 604_800,
        "CLOCK_GRACE_S": 300,
        "CHUNK_RECORDS": 128,
        "CHUNK_BUNDLES": 256,
        "DIGEST_BATCH": 1_000,
        "MAX_LISTED_IDS": 8_000,
        "MAX_ACK_IDS": 1_000,
        "MAX_WAIT_S": 30.0,
        "MAX_BUNDLE_BYTES": 512,
        "MAX_BUNDLES": 10_000,
    },
}


@pytest.mark.parametrize("values", FROZEN_VALUES, ids=lambda v: v.__name__)
def test_the_values_on_the_wire_are_the_agreed_ones(values: type[Enum]) -> None:
    assert [member.value for member in values] == FROZEN_VALUES[values].split()


def test_the_operation_table_is_the_agreed_one() -> None:
    assert set(OPS) == set(Op)
    assert {
        op.value: (
            spec.work.value,
            spec.timeout_s,
            spec.relays_only,
            {error.value for error in spec.errors},
        )
        for op, spec in OPS.items()
    } == FROZEN_OPS


def test_the_class_limits_are_the_agreed_ones() -> None:
    assert set(CLASS_LIMITS) == set(WorkClass)
    assert {
        work.value: (limit.at_once, limit.refuse_when_full)
        for work, limit in CLASS_LIMITS.items()
    } == FROZEN_CLASSES


@pytest.mark.parametrize("module", FROZEN_NUMBERS, ids=lambda m: m.__name__)
def test_the_numbers_are_the_agreed_ones(module: ModuleType) -> None:
    expected = FROZEN_NUMBERS[module]
    assert {name: getattr(module, name) for name in expected} == expected


# -- rules between them -------------------------------------------------------


def test_error_codes_and_exceptions_match_one_to_one() -> None:
    assert set(EXCEPTIONS) == set(ErrorCode)
    assert len(set(EXCEPTIONS.values())) == len(EXCEPTIONS)
    assert all(issubclass(error, RelayError) for error in EXCEPTIONS.values())
    assert RelayUnreachable not in EXCEPTIONS.values(), "no relay can send this"


def test_a_probe_never_queues_behind_bulk_repair() -> None:
    """Otherwise a relay busy refilling a peer would look dead to the others."""
    assert OPS[Op.PROBE].work is not OPS[Op.PUSH].work


def test_a_wait_gets_its_own_time_on_top_of_the_call() -> None:
    assert call_timeout_s(Op.WAIT, 25.0) == 30.0
    assert call_timeout_s(Op.STORE) == 5.0
    with pytest.raises(ValueError):
        call_timeout_s(Op.WAIT, constants.MAX_WAIT_S + 1)


def test_a_silent_relay_delays_a_round_less_than_a_failed_store() -> None:
    """A round of reading lasts as long as its slowest relay."""
    assert OPS[Op.FETCH].timeout_s < OPS[Op.STORE].timeout_s


def test_one_acknowledgement_covers_a_whole_round() -> None:
    """So the client never has to split one, which it must do before signing."""
    most_in_a_round = len(roster.DEFAULT_RELAY_NAMES) * constants.CHUNK_RECORDS
    assert most_in_a_round <= constants.MAX_ACK_IDS


# -- every message fits in one frame -----------------------------------------
#
# Field names as in section 5 of the freeze document. Each body is the largest one
# the limits allow, so a limit raised without doing the arithmetic fails here.


def ids(count: int) -> list[str]:
    return [f"{number:064x}" for number in range(count)]


ID = "f" * 64
RECORDS = [
    {
        "mailbox_id": ID,
        "envelope_id": ID,
        "envelope": os.urandom(ENVELOPE_SIZE),
        "expires_at": 1.8e9,
    }
] * constants.CHUNK_RECORDS
BUNDLES = {
    user: os.urandom(constants.MAX_BUNDLE_BYTES) for user in ids(constants.CHUNK_BUNDLES)
}
BATCH_IDS = ids(constants.DIGEST_BATCH)
LISTED_IDS = ids(constants.MAX_LISTED_IDS)
CURSOR = "c" * contracts.MAX_CURSOR_CHARS

LARGEST_BODIES: dict[str, object] = {
    "store request": RECORDS[0],
    "fetch request": {"mailbox_id": ID, "skip": LISTED_IDS},
    "fetch response": RECORDS,
    "ack request": {
        "mailbox_id": ID,
        "credential": os.urandom(ACK_CREDENTIAL_SIZE),
        "envelope_ids": ids(constants.MAX_ACK_IDS),
    },
    "pull response": {
        "records": RECORDS,
        "bundles": BUNDLES,
        "next_cursor": CURSOR,
    },
    "digest request": {
        "mailboxes": {mailbox: os.urandom(32) for mailbox in BATCH_IDS},
        "users": BATCH_IDS,
    },
    "digest response": {
        "equal": BATCH_IDS,
        "differing": {ID: LISTED_IDS},
        "missing_users": BATCH_IDS,
    },
    "push request": {
        "records": RECORDS,
        "bundles": BUNDLES,
    },
}


@pytest.mark.parametrize("name", LARGEST_BODIES)
def test_the_largest_message_fits_in_a_frame(name: str) -> None:
    frame = {
        "v": 1,
        "op": "publish_prekeys",
        "id": 2**64 - 1,
        "epoch": 2**64 - 1,
        "from": "r" * 63,
        "roster": "f" * 32,
        "ok": True,
        "body": LARGEST_BODIES[name],
    }
    assert len(msgpack.packb(frame, use_bin_type=True)) <= MAX_FRAME_BYTES


def test_the_limits_leave_room_to_merge_every_relays_full_mailbox() -> None:
    """The worst partition: no two relays took the same message. With less room, repair
    would have to refuse some of it. That `absorb` really uses this limit is S1's test."""
    relays = len(roster.DEFAULT_RELAY_NAMES)
    merged = relays * DEFAULT_MAX_RECORDS_PER_MAILBOX
    assert merged <= constants.MAX_LISTED_IDS
