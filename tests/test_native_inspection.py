"""`python -m linkchat.native inspect`, over real relays."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest

from linkchat.core.roster import DEFAULT_RELAY_NAMES, Roster
from linkchat.native.__main__ import main
from linkchat.native.inspection import inspect

from .test_native_relay import Cluster, _closed_port, cluster, later, ready, until

__all__ = ["cluster"]  # a fixture, used by name

FIRST, SECOND, DEAD = DEFAULT_RELAY_NAMES[:3]


@pytest.fixture
async def roster(cluster: Cluster) -> AsyncIterator[Roster]:
    """Seven relays, of which only the first two run. They see each other."""
    nodes = [await cluster.start(name) for name in (FIRST, SECOND)]
    for node in nodes:
        await ready(node)
    await until(lambda: all(sum(n.view.reachable.values()) == 1 for n in nodes))
    yield Roster.parse(
        ",".join(
            f"{name}=127.0.0.1:{cluster.ports.get(name, _closed_port())}"
            for name in DEFAULT_RELAY_NAMES
        )
    )


async def test_json_is_one_object_per_relay(
    cluster: Cluster, roster: Roster, capsys: pytest.CaptureFixture[str]
) -> None:
    await cluster.nodes[FIRST].store(later())

    assert await inspect(roster, (FIRST, DEAD), as_json=True) == 1

    alive, dead = map(json.loads, capsys.readouterr().out.splitlines())
    assert dead == {"name": DEAD, "error": "unreachable"}
    assert alive["name"] == FIRST
    status = alive["status"]
    assert (status["state"], status["records"]) == ("ready", 1)
    assert status["epoch"] == f"{cluster.nodes[FIRST].epoch:016x}"
    assert status["peer_epochs"] == {SECOND: f"{cluster.nodes[SECOND].epoch:016x}"}
    assert status["reachable"][SECOND] is True
    assert status["reachable"][DEAD] is False


async def test_it_exits_0_only_if_every_relay_asked_answers(
    roster: Roster, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await inspect(roster, (FIRST, SECOND)) == 0
    assert await inspect(roster, roster.names) == 1


async def test_the_table_says_whom_each_relay_does_not_see(
    roster: Roster, capsys: pytest.CaptureFixture[str]
) -> None:
    await inspect(roster, (FIRST, DEAD))

    _, alive, dead = capsys.readouterr().out.splitlines()
    assert alive.split()[:3] == [FIRST, "ready", "1/6"]
    assert DEAD in alive
    assert SECOND not in alive
    assert dead.split() == [DEAD, "unreachable"]


async def test_the_table_says_what_is_under_replicated(
    cluster: Cluster, roster: Roster, capsys: pytest.CaptureFixture[str]
) -> None:
    await inspect(roster, (FIRST,))
    assert "under-replicated" not in capsys.readouterr().out

    await cluster.nodes[FIRST].store(later())  # two relays cannot make three copies
    await inspect(roster, (FIRST,))
    assert "1 under-replicated" in capsys.readouterr().out


async def test_the_table_marks_a_relay_with_another_roster(
    roster: Roster, capsys: pytest.CaptureFixture[str]
) -> None:
    await inspect(Roster(roster.entries[:3]), (FIRST,))
    assert "another roster" in capsys.readouterr().out


@pytest.mark.parametrize(
    "arguments, env",
    [
        (["inspect", "nobody"], {}),
        (["inspect", "--nonsense"], {}),
        (["inspect"], {"LINKCHAT_RELAYS": ""}),
    ],
)
def test_bad_arguments_are_one_line_and_exit_2(
    arguments: list[str], env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(arguments, env) == 2
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
