"""Injected faults: which calls of this process are lost, delayed or repeated.

For tests and demonstrations. Off unless `LINKCHAT_FAULTS` is the path of a file,
which every process reads again before each call. There is no operation to change the
rules over the network: anyone who could call it could cut the relays off.

The file is a JSON list. The first rule that matches a call is the only one applied:

    [
      {"from": ["linkchat-relay-0"], "to": ["linkchat-relay-1"], "drop": true},
      {"from": "*", "to": ["linkchat-relay-2"], "delay_s": 0.3, "lose": 0.2}
    ]

    from, to    a list of node names, or "*" for every node
    drop        true: no call gets through
    delay_s     seconds to wait before sending
    lose        from 0 to 1, how often a call is lost: half the time before it reaches
                the relay, half the time only its answer, when it has already run
    duplicate   from 0 to 1, how often a call is delivered twice

A rule is for one direction: a split needs one each way. `[]` heals everything. An
empty file is a mistake and not a cure, because a file looks empty for a moment while
it is being written.
"""

from __future__ import annotations

import json
import logging
import math
import random
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from linkchat.core.types import RelayName

log = logging.getLogger(__name__)

ENV_FAULTS = "LINKCHAT_FAULTS"
ENV_NODE_NAME = "LINKCHAT_NODE_NAME"

EVERYONE = "*"
_EFFECTS = frozenset({"drop", "delay_s", "lose", "duplicate"})
_FIELDS = _EFFECTS | {"from", "to"}


class BadFaults(ValueError):
    """The fault file, or the configuration that points to it, cannot be used."""


@dataclass(frozen=True, slots=True)
class Fate:
    """What happens to one call. Already decided: the transport only obeys."""

    delay_s: float = 0.0
    deliveries: int = 1
    """How many times the relay receives it. 0: never."""

    answered: bool = True
    """False: the relay runs the call and the caller never hears of it."""


UNHARMED = Fate()


@dataclass(frozen=True, slots=True)
class Rule:
    callers: frozenset[str] | None
    """None: everyone."""

    callees: frozenset[str] | None
    drop: bool = False
    delay_s: float = 0.0
    lose: float = 0.0
    duplicate: float = 0.0

    def matches(self, caller: str, callee: str) -> bool:
        return (self.callers is None or caller in self.callers) and (
            self.callees is None or callee in self.callees
        )

    def draw(self, rng: random.Random) -> Fate:
        if self.drop:
            return Fate(deliveries=0)
        deliveries = 2 if rng.random() < self.duplicate else 1
        answered = True
        if rng.random() < self.lose:
            if rng.random() < 0.5:
                deliveries = 0
            else:
                answered = False
        return Fate(self.delay_s, deliveries, answered)


class FaultTable:
    """The rules of one file, as they apply to the calls made by `node`."""

    def __init__(
        self, path: Path, node: str, *, rng: random.Random | None = None
    ) -> None:
        """Raises `BadFaults` if the file is missing or wrong.

        Only at the start. An experiment must not run without the faults it is about,
        but a mistake made while it runs must not end it.
        """
        self._path = path
        self._node = node
        self._rng = rng or random.Random()
        self._problem: str | None = None
        try:
            self._text = self._read()
            self._rules = parse_rules(self._text)
        except (OSError, ValueError) as error:
            raise BadFaults(f"{path}: {error}") from error

    def fate_of_call(self, callee: RelayName) -> Fate:
        """Decide what happens to one call, by the rules in the file right now."""
        self._refresh()
        for rule in self._rules:
            if rule.matches(self._node, callee):
                return rule.draw(self._rng)
        return UNHARMED

    def _refresh(self) -> None:
        """Take the new rules if the file changed. Keep the last good ones if it is wrong.

        It compares the text and not the time of the file, which a mounted folder may
        report late or rounded.
        """
        try:
            text = self._read()
            if text != self._text:
                self._rules = parse_rules(text)
                self._text = text
                log.warning(
                    "faults.loaded", extra={"fields": {"rules": len(self._rules)}}
                )
            self._problem = None
        except (OSError, ValueError) as error:
            # Once per mistake, not once per call.
            if str(error) != self._problem:
                self._problem = str(error)
                log.error("faults.invalid", extra={"fields": {"error": self._problem}})

    def _read(self) -> str:
        return self._path.read_text(encoding="utf-8")


def from_env(env: Mapping[str, str], node: str | None = None) -> FaultTable | None:
    """The configured faults, or None if there are none.

    `node` is this process's name in the rules, by default `LINKCHAT_NODE_NAME`.
    Raises `BadFaults`.
    """
    path = env.get(ENV_FAULTS)
    if path is None:
        return None
    node = node or env.get(ENV_NODE_NAME)
    if not node:
        raise BadFaults(f"{ENV_FAULTS} is set, so {ENV_NODE_NAME} must be too")
    return FaultTable(Path(path), node)


# ---------------------------------------------------------------------------
# The format
# ---------------------------------------------------------------------------


def parse_rules(text: str) -> tuple[Rule, ...]:
    """Raises `BadFaults`, or another `ValueError` if it is not JSON at all."""
    rules = json.loads(text)
    if not isinstance(rules, list):
        raise BadFaults("not a list of rules")
    return tuple(_rule(rule, f"rule {number}") for number, rule in enumerate(rules, 1))


def _rule(value: object, where: str) -> Rule:
    if not isinstance(value, dict):
        raise BadFaults(f"{where}: not an object")
    # A misspelt fault would otherwise be a fault that silently never happens.
    if unknown := set(value) - _FIELDS:
        raise BadFaults(f"{where}: unknown fields {sorted(unknown)}")
    if not _EFFECTS & set(value):
        raise BadFaults(f"{where}: it does nothing")
    drop = value.get("drop", False)
    if not isinstance(drop, bool):
        raise BadFaults(f"{where}: drop is true or false")
    return Rule(
        callers=_nodes(value.get("from"), f"{where}: from"),
        callees=_nodes(value.get("to"), f"{where}: to"),
        drop=drop,
        delay_s=_number(value.get("delay_s", 0), f"{where}: delay_s"),
        lose=_number(value.get("lose", 0), f"{where}: lose", most=1),
        duplicate=_number(value.get("duplicate", 0), f"{where}: duplicate", most=1),
    )


def _nodes(value: object, where: str) -> frozenset[str] | None:
    if value == EVERYONE:
        return None
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(name, str) for name in value)
    ):
        raise BadFaults(f'{where} is a list of names, or "{EVERYONE}"')
    return frozenset(value)


def _number(value: object, where: str, *, most: float = math.inf) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise BadFaults(f"{where} is a number")
    if not math.isfinite(value) or not 0 <= value <= most:
        raise BadFaults(f"{where} is out of range")
    return float(value)
