"""The body of each operation: how it is written on the wire and how it is read.

`REQUESTS` and `RESPONSES` hold one `Codec` per operation. Reading checks the type and
the size of every field and gives back a frozen dataclass. It says nothing about what
a value means: that is for the relay.

A field on the wire has the name of the Python field it carries. The format is
section 5 of docs/design/phase-2-interface-freeze.md.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from linkchat.core.constants import (
    CHUNK_BUNDLES,
    CHUNK_RECORDS,
    DIGEST_BATCH,
    MAX_ACK_IDS,
    MAX_LISTED_IDS,
)
from linkchat.core.ports import (
    DigestAnswer,
    DigestQuery,
    PullPage,
    PushBatch,
    Record,
    RelayStatus,
    StoreOutcome,
)
from linkchat.core.types import Credential, EnvelopeId, MailboxId, RelayName, UserId

from . import checks
from .checks import WireError
from .contracts import Op

# The request bodies that are not already a type of the core. `store` carries a
# `Record`, `digest` a `DigestQuery`, `push` a `PushBatch`; `status` and `probe`
# carry None.


@dataclass(frozen=True, slots=True)
class Fetch:
    mailbox_id: MailboxId
    skip: Sequence[EnvelopeId] = ()


@dataclass(frozen=True, slots=True)
class Ack:
    mailbox_id: MailboxId
    credential: Credential
    envelope_ids: Sequence[EnvelopeId]


@dataclass(frozen=True, slots=True)
class PublishPrekeys:
    user_id: UserId
    bundle: bytes


@dataclass(frozen=True, slots=True)
class GetPrekeys:
    user_id: UserId


@dataclass(frozen=True, slots=True)
class Pull:
    for_relay: RelayName
    cursor: str | None = None


@dataclass(frozen=True, slots=True)
class FetchIds:
    mailbox_id: MailboxId
    envelope_ids: Sequence[EnvelopeId]


@dataclass(frozen=True, slots=True)
class Codec:
    """How one body is written and read. `decode` raises only `WireError`."""

    encode: Callable[[Any], object]
    decode: Callable[[object], Any]


def _encode_record(record: Record) -> dict[str, object]:
    return {
        "mailbox_id": record.mailbox_id,
        "envelope_id": record.envelope_id,
        "envelope": record.envelope,
        "expires_at": record.expires_at,
    }


def _decode_record(value: object, name: str = "record") -> Record:
    fields = checks.a_map(value, name)
    return Record(
        mailbox_id=checks.get(fields, "mailbox_id", checks.mailbox_id),
        envelope_id=checks.get(fields, "envelope_id", checks.envelope_id),
        envelope=checks.get(fields, "envelope", checks.binary),
        expires_at=checks.get(fields, "expires_at", checks.time),
    )


def _encode_records(records: Iterable[Record]) -> list[object]:
    return [_encode_record(record) for record in records]


def _decode_records(value: object) -> tuple[Record, ...]:
    return checks.list_of(value, "records", _decode_record, most=CHUNK_RECORDS)


def _decode_bundles(value: object) -> dict[UserId, bytes]:
    return checks.map_of(
        value, "bundles", checks.user_id, checks.bundle, most=CHUNK_BUNDLES
    )


def _encode_nothing(_: object) -> dict[str, object]:
    return {}


def _decode_nothing(value: object) -> None:
    checks.a_map(value, "body")


def _decode_nil(value: object) -> None:
    if value is not None:
        raise WireError("body: not nil")


def _encode_fetch(body: Fetch) -> object:
    return {"mailbox_id": body.mailbox_id, "skip": list(body.skip)}


def _decode_fetch(value: object) -> Fetch:
    fields = checks.a_map(value, "body")
    return Fetch(
        mailbox_id=checks.get(fields, "mailbox_id", checks.mailbox_id),
        skip=checks.list_of(
            checks.required(fields, "skip"),
            "skip",
            checks.envelope_id,
            most=MAX_LISTED_IDS,
        ),
    )


def _encode_ack(body: Ack) -> object:
    return {
        "mailbox_id": body.mailbox_id,
        "credential": body.credential,
        "envelope_ids": list(body.envelope_ids),
    }


def _decode_ack(value: object) -> Ack:
    fields = checks.a_map(value, "body")
    return Ack(
        mailbox_id=checks.get(fields, "mailbox_id", checks.mailbox_id),
        credential=Credential(checks.get(fields, "credential", checks.binary)),
        envelope_ids=checks.list_of(
            checks.required(fields, "envelope_ids"),
            "envelope_ids",
            checks.envelope_id,
            least=1,
            most=MAX_ACK_IDS,
        ),
    )


def _encode_publish_prekeys(body: PublishPrekeys) -> object:
    return {"user_id": body.user_id, "bundle": body.bundle}


def _decode_publish_prekeys(value: object) -> PublishPrekeys:
    fields = checks.a_map(value, "body")
    return PublishPrekeys(
        user_id=checks.get(fields, "user_id", checks.user_id),
        bundle=checks.get(fields, "bundle", checks.bundle),
    )


def _encode_get_prekeys(body: GetPrekeys) -> object:
    return {"user_id": body.user_id}


def _decode_get_prekeys(value: object) -> GetPrekeys:
    fields = checks.a_map(value, "body")
    return GetPrekeys(user_id=checks.get(fields, "user_id", checks.user_id))


def _encode_pull(body: Pull) -> object:
    return {"for_relay": body.for_relay, "cursor": body.cursor}


def _decode_pull(value: object) -> Pull:
    fields = checks.a_map(value, "body")
    return Pull(
        for_relay=checks.get(fields, "for_relay", checks.relay_name),
        cursor=checks.get(fields, "cursor", checks.cursor),
    )


def _encode_page(page: PullPage) -> object:
    return {
        "records": _encode_records(page.records),
        "bundles": dict(page.bundles),
        "next_cursor": page.next_cursor,
    }


def _decode_page(value: object) -> PullPage:
    fields = checks.a_map(value, "body")
    return PullPage(
        records=_decode_records(checks.required(fields, "records")),
        bundles=_decode_bundles(checks.required(fields, "bundles")),
        next_cursor=checks.get(fields, "next_cursor", checks.cursor),
    )


def _encode_query(query: DigestQuery) -> object:
    return {"mailboxes": dict(query.mailboxes), "users": list(query.users)}


def _decode_query(value: object) -> DigestQuery:
    fields = checks.a_map(value, "body")
    return DigestQuery(
        mailboxes=checks.map_of(
            checks.required(fields, "mailboxes"),
            "mailboxes",
            checks.mailbox_id,
            checks.digest,
            most=DIGEST_BATCH,
        ),
        users=checks.list_of(
            checks.required(fields, "users"), "users", checks.user_id, most=DIGEST_BATCH
        ),
    )


def _encode_answer(answer: DigestAnswer) -> object:
    return {
        "equal": sorted(answer.equal),
        "differing": {
            mailbox: list(envelopes) for mailbox, envelopes in answer.differing.items()
        },
        "missing_users": sorted(answer.missing_users),
    }


def _decode_listed_ids(value: object, name: str) -> tuple[EnvelopeId, ...]:
    return checks.list_of(value, name, checks.envelope_id, most=MAX_LISTED_IDS)


def _decode_answer(value: object) -> DigestAnswer:
    fields = checks.a_map(value, "body")
    differing = checks.map_of(
        checks.required(fields, "differing"),
        "differing",
        checks.mailbox_id,
        _decode_listed_ids,
        most=DIGEST_BATCH,
    )
    if sum(len(envelopes) for envelopes in differing.values()) > MAX_LISTED_IDS:
        raise WireError(f"differing: more than {MAX_LISTED_IDS} ids in all")
    return DigestAnswer(
        equal=frozenset(
            checks.list_of(
                checks.required(fields, "equal"),
                "equal",
                checks.mailbox_id,
                most=DIGEST_BATCH,
            )
        ),
        differing=differing,
        missing_users=frozenset(
            checks.list_of(
                checks.required(fields, "missing_users"),
                "missing_users",
                checks.user_id,
                most=DIGEST_BATCH,
            )
        ),
    )


def _encode_push(batch: PushBatch) -> object:
    return {"records": _encode_records(batch.records), "bundles": dict(batch.bundles)}


def _decode_push(value: object) -> PushBatch:
    fields = checks.a_map(value, "body")
    return PushBatch(
        records=_decode_records(checks.required(fields, "records")),
        bundles=_decode_bundles(checks.required(fields, "bundles")),
    )


def _encode_fetch_ids(body: FetchIds) -> object:
    return {"mailbox_id": body.mailbox_id, "envelope_ids": list(body.envelope_ids)}


def _decode_fetch_ids(value: object) -> FetchIds:
    fields = checks.a_map(value, "body")
    return FetchIds(
        mailbox_id=checks.get(fields, "mailbox_id", checks.mailbox_id),
        envelope_ids=checks.list_of(
            checks.required(fields, "envelope_ids"),
            "envelope_ids",
            checks.envelope_id,
            least=1,
            most=CHUNK_RECORDS,
        ),
    )


def _encode_status(status: RelayStatus) -> object:
    # `tombstones` stays behind: a relay of this runtime has none.
    return {
        "name": status.name,
        "state": status.state.value,
        "records": status.records,
        "mailboxes": status.mailboxes,
        "hinted_records": status.hinted_records,
        "loops_last_ok": dict(status.loops_last_ok),
        "epoch": status.epoch,
        "roster_fingerprint": status.roster_fingerprint,
        "reachable": dict(status.reachable),
        "peer_epochs": dict(status.peer_epochs),
        "under_replicated": status.under_replicated,
    }


def _decode_status(value: object) -> RelayStatus:
    fields = checks.a_map(value, "body")

    def count(name: str) -> int:
        return checks.get(fields, name, checks.u64)

    return RelayStatus(
        name=checks.get(fields, "name", checks.relay_name),
        state=checks.get(fields, "state", checks.state),
        records=count("records"),
        tombstones=0,
        mailboxes=count("mailboxes"),
        hinted_records=count("hinted_records"),
        loops_last_ok=checks.map_of(
            checks.required(fields, "loops_last_ok"),
            "loops_last_ok",
            checks.text,
            checks.time,
        ),
        epoch=checks.get(fields, "epoch", checks.epoch),
        roster_fingerprint=checks.get(fields, "roster_fingerprint", checks.text),
        reachable=checks.map_of(
            checks.required(fields, "reachable"),
            "reachable",
            checks.relay_name,
            checks.flag,
        ),
        peer_epochs=checks.map_of(
            checks.required(fields, "peer_epochs"),
            "peer_epochs",
            checks.relay_name,
            checks.epoch,
        ),
        under_replicated=count("under_replicated"),
    )


def _encode_outcomes(outcomes: Iterable[StoreOutcome]) -> object:
    return [outcome.value for outcome in outcomes]


def _decode_outcomes(value: object) -> tuple[StoreOutcome, ...]:
    return checks.list_of(value, "outcomes", checks.outcome, most=CHUNK_RECORDS)


def _as_is(value: Any) -> object:
    return value


_NOTHING = Codec(_encode_nothing, _decode_nothing)
_NIL = Codec(_as_is, _decode_nil)
_RECORDS = Codec(_encode_records, _decode_records)

REQUESTS: Mapping[Op, Codec] = MappingProxyType(
    {
        Op.STORE: Codec(_encode_record, _decode_record),
        Op.FETCH: Codec(_encode_fetch, _decode_fetch),
        Op.ACK: Codec(_encode_ack, _decode_ack),
        Op.PUBLISH_PREKEYS: Codec(_encode_publish_prekeys, _decode_publish_prekeys),
        Op.GET_PREKEYS: Codec(_encode_get_prekeys, _decode_get_prekeys),
        Op.STATUS: _NOTHING,
        Op.PROBE: _NOTHING,
        Op.PULL: Codec(_encode_pull, _decode_pull),
        Op.DIGEST: Codec(_encode_query, _decode_query),
        Op.PUSH: Codec(_encode_push, _decode_push),
        Op.FETCH_IDS: Codec(_encode_fetch_ids, _decode_fetch_ids),
    }
)

RESPONSES: Mapping[Op, Codec] = MappingProxyType(
    {
        Op.STORE: Codec(lambda o: o.value, lambda v: checks.outcome(v, "body")),
        Op.FETCH: _RECORDS,
        Op.ACK: Codec(_as_is, lambda v: checks.u64(v, "body")),
        Op.PUBLISH_PREKEYS: _NIL,
        Op.GET_PREKEYS: Codec(
            _as_is, lambda v: None if v is None else checks.bundle(v, "body")
        ),
        Op.STATUS: Codec(_encode_status, _decode_status),
        Op.PROBE: _NIL,
        Op.PULL: Codec(_encode_page, _decode_page),
        Op.DIGEST: Codec(_encode_answer, _decode_answer),
        Op.PUSH: Codec(_encode_outcomes, _decode_outcomes),
        Op.FETCH_IDS: _RECORDS,
    }
)
