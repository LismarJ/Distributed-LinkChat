"""The roster: which relays exist, and where. ADR-0021.

Fixed, and identical on every process. Placement depends on the names alone, so
the fingerprint covers the names alone: two processes that list different
addresses for the same relays still agree about where mail lives.

The core only ever uses the names. Addresses are here because one environment
variable carries both; only `linkchat.native` reads them.

`LINKCHAT_RELAYS` is a comma-separated list of entries:

    name                                 reached at name:7400
    name=host:port                       one address
    name=host:port+host:port             one per network (partition tests)
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import NamedTuple

from .constants import WRITE_COPIES
from .types import RelayName

ENV_RELAYS = "LINKCHAT_RELAYS"

DEFAULT_RELAY_PORT = 7400

CLIENT_CALLER = "client"
"""What every client calls itself on the wire, so no relay can have this name."""

DEFAULT_RELAY_NAMES: tuple[RelayName, ...] = tuple(
    RelayName(f"linkchat-relay-{index}") for index in range(7)
)
"""Seven: the smallest tier where two failures plus any two-way split leave a side
that can still reach `sent` (ADR-0025)."""

_NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
"""A DNS label, because a relay's name is also its container's and certificate's."""

_FINGERPRINT_DOMAIN = b"linkchat-roster-v1\x00"
_FINGERPRINT_BYTES = 16


class InvalidRoster(ValueError):
    """The configured roster cannot be used. Refuse to start; do not guess."""


class Address(NamedTuple):
    host: str
    port: int


@dataclass(frozen=True, slots=True)
class RosterEntry:
    name: RelayName
    addresses: tuple[Address, ...]
    """In the order configured. The transport tries all of them at once."""


def roster_fingerprint(names: Iterable[RelayName]) -> str:
    """32 hex characters that differ when two processes place mail differently.

    BLAKE2b-128 over the domain and the **sorted** names joined by a zero byte.
    Sorted, because placement does not depend on the order of the list.
    """
    material = _FINGERPRINT_DOMAIN + b"\x00".join(
        n.encode("ascii") for n in sorted(names)
    )
    return hashlib.blake2b(material, digest_size=_FINGERPRINT_BYTES).hexdigest()


@dataclass(frozen=True, slots=True)
class Roster:
    entries: tuple[RosterEntry, ...]

    def __post_init__(self) -> None:
        names = self.names
        if len(names) < WRITE_COPIES:
            raise InvalidRoster(
                f"{len(names)} relays listed; fewer than {WRITE_COPIES} can never confirm"
            )
        if len(set(names)) != len(names):
            raise InvalidRoster("a relay is listed twice")
        for name in names:
            if not _NAME.fullmatch(name) or name == CLIENT_CALLER:
                raise InvalidRoster(f"{name!r} cannot be a relay's name")

    @property
    def names(self) -> tuple[RelayName, ...]:
        return tuple(entry.name for entry in self.entries)

    @property
    def fingerprint(self) -> str:
        return roster_fingerprint(self.names)

    def addresses(self, name: RelayName) -> tuple[Address, ...]:
        """Where `name` listens. Raises `KeyError` if it is not in the roster."""
        for entry in self.entries:
            if entry.name == name:
                return entry.addresses
        raise KeyError(name)

    @classmethod
    def parse(cls, text: str) -> Roster:
        """Read the `LINKCHAT_RELAYS` format. Raises `InvalidRoster`."""
        return cls(tuple(_parse_entry(part.strip()) for part in text.split(",")))

    @classmethod
    def default(cls) -> Roster:
        return cls.parse(",".join(DEFAULT_RELAY_NAMES))

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Roster:
        """The configured roster, or the default one if the variable is not set.

        Set but empty is an error: it is what a broken script produces.
        """
        text = env.get(ENV_RELAYS)
        return cls.default() if text is None else cls.parse(text)


def _parse_entry(text: str) -> RosterEntry:
    name, has_addresses, addresses = text.partition("=")
    if not has_addresses:
        return RosterEntry(RelayName(name), (Address(name, DEFAULT_RELAY_PORT),))
    return RosterEntry(
        RelayName(name), tuple(_parse_address(part) for part in addresses.split("+"))
    )


def _parse_address(text: str) -> Address:
    host, _, port = text.rpartition(":")
    if not host or not port.isascii() or not port.isdigit() or not 0 < int(port) < 65536:
        raise InvalidRoster(f"{text!r} is not host:port")
    return Address(host, int(port))
