"""What `python -m linkchat.native inspect` prints: the relays, as seen from here.

It asks as a client does, so during a partition it shows only what this side reaches.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import ssl
from collections.abc import Sequence

from linkchat.core.ports import RelayDirectory, RelayError, RelayStatus
from linkchat.core.roster import Roster
from linkchat.core.types import RelayName

from .contracts import EXCEPTIONS
from .directory import connect_directory
from .faults import FaultTable

UNREACHABLE = "unreachable"

_ERRORS = {kind: code.value for code, kind in EXCEPTIONS.items()}

_ROW = "{:<18} {:<12} {:<5} {:<9} {:<17} {}"
_HEADINGS = ("RELAY", "STATE", "SEES", "MESSAGES", "EPOCH", "NOTES")


async def inspect(
    roster: Roster,
    names: Sequence[RelayName],
    *,
    as_json: bool = False,
    tls: ssl.SSLContext | None = None,
    faults: FaultTable | None = None,
) -> int:
    """Ask `names` at once and print the answers. The exit code of the command."""
    directory = connect_directory(roster, tls=tls, faults=faults)
    answers = await asyncio.gather(*(_ask(directory, name) for name in names))
    if not as_json:
        print(_ROW.format(*_HEADINGS))
    for name, answer in zip(names, answers, strict=True):
        print(_json(name, answer) if as_json else _row(name, answer, roster))
    return 1 if any(isinstance(answer, str) for answer in answers) else 0


async def _ask(directory: RelayDirectory, name: RelayName) -> RelayStatus | str:
    """Its status, or why there is none."""
    try:
        return await directory.gateway(name).status()
    except RelayError as error:
        return _ERRORS.get(type(error), UNREACHABLE)


def _json(name: RelayName, answer: RelayStatus | str) -> str:
    if isinstance(answer, str):
        return json.dumps({"name": name, "error": answer})
    status = {
        **{f.name: getattr(answer, f.name) for f in dataclasses.fields(answer)},
        "state": answer.state.value,
        # Text, because some readers of JSON round a number this long.
        "epoch": f"{answer.epoch:016x}",
        "peer_epochs": {peer: f"{e:016x}" for peer, e in answer.peer_epochs.items()},
    }
    return json.dumps({"name": name, "status": status})


def _row(name: RelayName, answer: RelayStatus | str, roster: Roster) -> str:
    if isinstance(answer, str):
        return _ROW.format(name, answer, "", "", "", "").rstrip()
    unseen = [peer for peer, seen in answer.reachable.items() if not seen]
    notes = [f"does not see {', '.join(unseen)}"] if unseen else []
    if answer.roster_fingerprint != roster.fingerprint:
        notes.append("has another roster")
    if answer.under_replicated:
        notes.append(f"{answer.under_replicated} under-replicated")
    return _ROW.format(
        name,
        answer.state.value,
        f"{len(answer.reachable) - len(unseen)}/{len(answer.reachable)}",
        answer.records,
        f"{answer.epoch:016x}",
        "; ".join(notes),
    ).rstrip()
