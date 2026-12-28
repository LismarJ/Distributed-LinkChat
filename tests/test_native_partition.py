"""Seven relays on localhost, split and healed through the fault file. No Docker.

Run it with `-s` to see who reaches whom:

    pytest tests/test_native_partition.py -s
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import AsyncExitStack
from pathlib import Path

import pytest

from linkchat.core.ports import RelayPeers, RelayUnreachable
from linkchat.core.roster import Address, Roster
from linkchat.core.types import RelayName
from linkchat.native.faults import FaultTable
from linkchat.native.peers import connect_peers
from linkchat.native.server import start_server

from .test_native_server import Relay

ROSTER = Roster.default()
NAMES = ROSTER.names
Links = frozenset[tuple[RelayName, RelayName]]


@pytest.fixture
def faults(tmp_path: Path) -> Path:
    path = tmp_path / "faults.json"
    path.write_text("[]")
    return path


@pytest.fixture
async def tier(faults: Path) -> AsyncIterator[Mapping[RelayName, RelayPeers]]:
    """Each relay's view of the others, with a real server behind every name."""
    where: dict[RelayName, Address] = {}
    async with AsyncExitStack() as stack:
        for name in NAMES:
            relay = Relay()
            relay.name = name
            server = await start_server(relay, ROSTER, host="127.0.0.1", port=0)
            stack.push_async_callback(server.close)
            where[name] = Address("127.0.0.1", server.port)
        yield {
            name: connect_peers(
                name,
                ROSTER,
                resolve=lambda peer: [where[peer]],
                faults=FaultTable(faults, name),
            )
            for name in NAMES
        }


async def links(tier: Mapping[RelayName, RelayPeers], title: str) -> Links:
    """Every (caller, callee) that works, tried for real and all at once."""

    async def reaches(caller: RelayName, callee: RelayName) -> bool:
        try:
            await tier[caller].probe(callee)
        except RelayUnreachable:
            return False
        return True

    pairs = [(a, b) for a in NAMES for b in NAMES if a != b]
    answers = await asyncio.gather(*(reaches(a, b) for a, b in pairs))
    working = frozenset(pair for pair, ok in zip(pairs, answers, strict=True) if ok)

    print(f"\n{title}\n     " + " ".join(name[-1] for name in NAMES))
    for a in NAMES:
        row = ("-" if a == b else "o" if (a, b) in working else "." for b in NAMES)
        print(f"  {a[-1]}  " + " ".join(row))
    return working


def cut(callers: Iterable[RelayName], callees: Iterable[RelayName]) -> dict[str, object]:
    return {"from": list(callers), "to": list(callees), "drop": True}


def write_rules(faults: Path, *rules: dict[str, object]) -> None:
    faults.write_text(json.dumps(rules))


EVERY_LINK = frozenset((a, b) for a in NAMES for b in NAMES if a != b)


async def test_a_split_leaves_two_working_sides_and_heals(
    tier: Mapping[RelayName, RelayPeers], faults: Path
) -> None:
    assert await links(tier, "together") == EVERY_LINK

    left, right = NAMES[:3], NAMES[3:]
    write_rules(faults, cut(left, right), cut(right, left))
    expected = {(a, b) for a, b in EVERY_LINK if (a in left) == (b in left)}
    assert await links(tier, "split 3-4") == expected

    write_rules(faults)
    assert await links(tier, "healed") == EVERY_LINK


async def test_a_link_can_be_cut_in_one_direction(
    tier: Mapping[RelayName, RelayPeers], faults: Path
) -> None:
    """What two Docker networks cannot do."""
    write_rules(faults, cut(NAMES[:1], NAMES[1:2]))
    working = await links(tier, "0 cannot call 1, but 1 can call 0")
    assert working == EVERY_LINK - {(NAMES[0], NAMES[1])}
