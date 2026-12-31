"""What each program reads from its environment (the freeze, section 6.1).

One function per program. Each returns values that are ready to use, or raises
`BadSetting`, whose text is one line that begins with the name of the variable. No
other module reads the environment.

A variable that is not set has its default. One that is set and empty is refused: a
script passes that when a variable of its own is missing, and nobody can tell what it
meant. An empty `LINKCHAT_HOST`, for one, would open a client's page to the network.

A default timing lives next to the code that uses it. Each function imports its own, so
that a relay does not load the client, nor a client the relay.
"""

from __future__ import annotations

import logging
import math
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from linkchat.core.roster import CLIENT_CALLER, DEFAULT_RELAY_PORT, ENV_RELAYS, Roster
from linkchat.core.types import RelayName

from . import tls
from .faults import FaultTable

ENV_NODE_NAME = "LINKCHAT_NODE_NAME"
ENV_DATA_DIR = "LINKCHAT_DATA_DIR"
ENV_CERTS_DIR = "LINKCHAT_CERTS_DIR"

DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_DATA_DIR = Path("data")
DEFAULT_CLIENT_PORT = 8000
DEFAULT_CLIENT_HOST = "127.0.0.1"
"""The page asks for no password: whoever reaches it reads and writes as the user."""

Value = TypeVar("Value")


class BadSetting(ValueError):
    """A variable cannot be used. Print this and do not start."""


@dataclass(frozen=True, slots=True)
class InspectSettings:
    roster: Roster
    tls: ssl.SSLContext | None
    faults: FaultTable | None


@dataclass(frozen=True, slots=True)
class RelaySettings:
    name: RelayName
    roster: Roster
    tls: tls.RelayTls | None
    """None: plain TCP, and anyone on the network can pass for a relay."""

    faults: FaultTable | None
    port: int
    probe_interval_s: float
    misses_to_unreachable: int
    hits_to_reachable: int
    sync_deadline_s: float
    repair_interval_s: float
    log_level: str


@dataclass(frozen=True, slots=True)
class ClientSettings:
    name: str
    """Who it is in its own logs and in the fault file. Never sent."""

    roster: Roster
    tls: ssl.SSLContext | None
    faults: FaultTable | None
    data_dir: Path
    host: str
    port: int
    poll_interval_s: float
    log_level: str


def for_relay(env: Mapping[str, str]) -> RelaySettings:
    from linkchat.core.repair import SYNC_DEADLINE_S

    from .reachability import (
        HITS_TO_REACHABLE,
        MISSES_TO_UNREACHABLE,
        PROBE_INTERVAL_S,
    )
    from .relay import REPAIR_INTERVAL_S

    name = _node_name(env)
    if name is None:
        raise BadSetting(f"{ENV_NODE_NAME}: a relay must have one")
    roster = _roster(env)
    if name not in roster.names:
        raise BadSetting(f"{ENV_NODE_NAME}: {name!r} is not in the roster")
    return RelaySettings(
        name=RelayName(name),
        roster=roster,
        tls=_certificates(env, lambda folder: tls.for_relay(folder, RelayName(name))),
        faults=_faults(env, name),
        port=_read(env, "LINKCHAT_RELAY_PORT", _port, DEFAULT_RELAY_PORT),
        probe_interval_s=_read(
            env, "LINKCHAT_PROBE_INTERVAL_S", _seconds, PROBE_INTERVAL_S
        ),
        misses_to_unreachable=_read(
            env, "LINKCHAT_MISSES_TO_UNREACHABLE", _count, MISSES_TO_UNREACHABLE
        ),
        hits_to_reachable=_read(
            env, "LINKCHAT_HITS_TO_REACHABLE", _count, HITS_TO_REACHABLE
        ),
        sync_deadline_s=_read(env, "LINKCHAT_SYNC_DEADLINE_S", _seconds, SYNC_DEADLINE_S),
        repair_interval_s=_read(
            env, "LINKCHAT_REPAIR_INTERVAL_S", _seconds, REPAIR_INTERVAL_S
        ),
        log_level=_log_level(env),
    )


def for_client(env: Mapping[str, str]) -> ClientSettings:
    from linkchat.core.client.receiver import POLL_INTERVAL_S

    name = _node_name(env)
    return ClientSettings(
        name=name or CLIENT_CALLER,
        roster=_roster(env),
        tls=_certificates(env, tls.for_caller),
        faults=_faults(env, name),
        data_dir=_read(env, ENV_DATA_DIR, Path, DEFAULT_DATA_DIR),
        host=_read(env, "LINKCHAT_HOST", str, DEFAULT_CLIENT_HOST),
        port=_read(env, "LINKCHAT_PORT", _port, DEFAULT_CLIENT_PORT),
        poll_interval_s=_read(env, "LINKCHAT_POLL_INTERVAL_S", _seconds, POLL_INTERVAL_S),
        log_level=_log_level(env),
    )


def for_inspect(env: Mapping[str, str]) -> InspectSettings:
    return InspectSettings(
        roster=_roster(env),
        tls=_certificates(env, tls.for_caller),
        faults=_faults(env, _node_name(env)),
    )


# -- settings that several programs share ---------------------------------------


def _node_name(env: Mapping[str, str]) -> str | None:
    return _read(env, ENV_NODE_NAME, str, None)


def _roster(env: Mapping[str, str]) -> Roster:
    return _read(env, ENV_RELAYS, Roster.parse, Roster.default())


def _certificates(env: Mapping[str, str], load: Callable[[Path], Value]) -> Value | None:
    return _read(env, ENV_CERTS_DIR, lambda text: load(Path(text)), None)


def _faults(env: Mapping[str, str], node: str | None) -> FaultTable | None:
    """The rules for the calls that `node` makes, or None if there is no fault file."""

    def load(path: str) -> FaultTable:
        if node is None:
            raise BadSetting(f"{ENV_NODE_NAME}: required to find the rules of a node")
        return FaultTable(Path(path), node)

    return _read(env, "LINKCHAT_FAULTS", load, None)


def _log_level(env: Mapping[str, str]) -> str:
    return _read(env, "LINKCHAT_LOG_LEVEL", _level, DEFAULT_LOG_LEVEL)


# -- one variable ---------------------------------------------------------------


def _read(
    env: Mapping[str, str], variable: str, parse: Callable[[str], Value], default: Value
) -> Value:
    text = env.get(variable)
    if text is None:
        return default
    if not text.strip():
        raise BadSetting(f"{variable}: set, but empty")
    try:
        return parse(text)
    except BadSetting:
        raise
    except ValueError as error:
        raise BadSetting(f"{variable}: {error}") from error


def _port(text: str) -> int:
    if not text.isascii() or not text.isdigit() or not 0 < int(text) < 65536:
        raise ValueError(f"{text!r} is not a port, from 1 to 65535")
    return int(text)


def _count(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) == 0:
        raise ValueError(f"{text!r} is not a whole number, 1 or more")
    return int(text)


def _seconds(text: str) -> float:
    wrong = f"{text!r} is not a positive number"
    try:
        value = float(text)
    except ValueError:
        raise ValueError(wrong) from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(wrong)
    return value


def _level(text: str) -> str:
    if text not in logging.getLevelNamesMapping():
        raise ValueError(f"{text!r} is not a level, such as INFO or DEBUG")
    return text
