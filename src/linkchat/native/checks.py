"""Is this field what the protocol says? One small function per type on the wire.

Each takes what msgpack produced and returns it with its real type, or raises
`WireError`. The error names the field and never its value, because it ends in a log
and the value may be a mailbox id.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import TypeVar

from linkchat.core.constants import MAX_BUNDLE_BYTES
from linkchat.core.ports import RelayState, StoreOutcome
from linkchat.core.types import (
    EnvelopeId,
    Epoch,
    MailboxDigest,
    MailboxId,
    RelayName,
    UserId,
)

from .contracts import MAX_CURSOR_CHARS

T = TypeVar("T")
K = TypeVar("K")

DIGEST_BYTES = 32
MAX_U64 = 2**64 - 1

_ID = re.compile(r"[0-9a-f]{64}")


class WireError(ValueError):
    """These bytes are not a message of this protocol."""


def a_map(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise WireError(f"{name}: not a map")
    return value


def required(fields: Mapping[str, object], name: str) -> object:
    if name not in fields:
        raise WireError(f"{name}: missing")
    return fields[name]


def get(fields: Mapping[str, object], name: str, check: Callable[[object, str], T]) -> T:
    """The field `name`, which must be there and pass `check`."""
    return check(required(fields, name), name)


def text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise WireError(f"{name}: not a string")
    return value


def binary(value: object, name: str) -> bytes:
    if not isinstance(value, bytes):
        raise WireError(f"{name}: not binary")
    return value


def flag(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise WireError(f"{name}: not a boolean")
    return value


def u64(value: object, name: str) -> int:
    # In Python True is an int, and equal to 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise WireError(f"{name}: not an integer")
    if not 0 <= value <= MAX_U64:
        raise WireError(f"{name}: out of range")
    return value


def time(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise WireError(f"{name}: not a number")
    return float(value)


def _id(value: object, name: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise WireError(f"{name}: not 64 hexadecimal characters")
    return value


def mailbox_id(value: object, name: str) -> MailboxId:
    return MailboxId(_id(value, name))


def envelope_id(value: object, name: str) -> EnvelopeId:
    return EnvelopeId(_id(value, name))


def user_id(value: object, name: str) -> UserId:
    return UserId(_id(value, name))


def relay_name(value: object, name: str) -> RelayName:
    return RelayName(text(value, name))


def epoch(value: object, name: str) -> Epoch:
    return Epoch(u64(value, name))


def digest(value: object, name: str) -> MailboxDigest:
    found = binary(value, name)
    if len(found) != DIGEST_BYTES:
        raise WireError(f"{name}: not {DIGEST_BYTES} bytes")
    return MailboxDigest(found)


def bundle(value: object, name: str) -> bytes:
    found = binary(value, name)
    if not 1 <= len(found) <= MAX_BUNDLE_BYTES:
        raise WireError(f"{name}: empty or too big")
    return found


def cursor(value: object, name: str) -> str | None:
    if value is None:
        return None
    found = text(value, name)
    if len(found) > MAX_CURSOR_CHARS:
        raise WireError(f"{name}: too long")
    return found


def outcome(value: object, name: str) -> StoreOutcome:
    try:
        return StoreOutcome(value)
    except ValueError as error:
        raise WireError(f"{name}: unknown outcome") from error


def state(value: object, name: str) -> RelayState:
    try:
        return RelayState(value)
    except ValueError as error:
        raise WireError(f"{name}: unknown state") from error


def list_of(
    value: object,
    name: str,
    item: Callable[[object, str], T],
    *,
    most: int,
    least: int = 0,
) -> tuple[T, ...]:
    """The length is checked first, so a list that is too long costs nothing more."""
    if not isinstance(value, list):
        raise WireError(f"{name}: not a list")
    if not least <= len(value) <= most:
        raise WireError(f"{name}: not between {least} and {most} elements")
    return tuple(item(element, name) for element in value)


def map_of(
    value: object,
    name: str,
    key: Callable[[object, str], K],
    item: Callable[[object, str], T],
    *,
    most: int | None = None,
) -> dict[K, T]:
    entries = a_map(value, name)
    if most is not None and len(entries) > most:
        raise WireError(f"{name}: more than {most} entries")
    return {key(k, name): item(v, name) for k, v in entries.items()}
