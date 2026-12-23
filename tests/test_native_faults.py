"""Injected faults: what the file says, and what a call then suffers."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from linkchat.core.ports import RelayUnreachable
from linkchat.core.types import RelayName
from linkchat.native import wire
from linkchat.native.contracts import OPS, Op
from linkchat.native.faults import UNHARMED, BadFaults, Fate, FaultTable, from_env
from linkchat.native.transport import Transport

from .test_native_transport import PEER, listening
from .test_native_wire import EPOCH, RELAY, ROSTER

ONE, TWO, THREE = (RelayName(f"relay-{n}") for n in (1, 2, 3))
SILENCE = Fate(deliveries=0)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "faults.json"


def table(path: Path, rules: object, node: str = ONE) -> FaultTable:
    path.write_text(json.dumps(rules), encoding="utf-8")
    return FaultTable(path, node, rng=random.Random(1))


# -- which calls a rule touches -----------------------------------------------


def test_no_rules_no_faults(path: Path) -> None:
    assert table(path, []).fate_of_call(TWO) == UNHARMED


def test_a_rule_is_for_one_direction(path: Path) -> None:
    rules = [{"from": [ONE], "to": [TWO], "drop": True}]
    assert table(path, rules, node=ONE).fate_of_call(TWO) == SILENCE
    assert table(path, rules, node=ONE).fate_of_call(THREE) == UNHARMED
    assert table(path, rules, node=TWO).fate_of_call(ONE) == UNHARMED


def test_a_star_is_everyone(path: Path) -> None:
    rules = [{"from": "*", "to": [TWO], "drop": True}]
    assert table(path, rules, node="linkchat-client-a").fate_of_call(TWO) == SILENCE


def test_the_first_rule_that_matches_is_the_only_one(path: Path) -> None:
    rules = [
        {"from": [ONE], "to": [TWO], "delay_s": 1},
        {"from": "*", "to": "*", "drop": True},
    ]
    faults = table(path, rules)
    assert faults.fate_of_call(TWO) == Fate(delay_s=1.0)
    assert faults.fate_of_call(THREE) == SILENCE


def test_a_duplicate_is_delivered_twice(path: Path) -> None:
    faults = table(path, [{"from": "*", "to": "*", "duplicate": 1}])
    assert faults.fate_of_call(TWO) == Fate(deliveries=2)


def test_a_lost_call_loses_the_request_or_the_answer(path: Path) -> None:
    faults = table(path, [{"from": "*", "to": "*", "lose": 0.5}])
    fates = Counter(faults.fate_of_call(TWO) for _ in range(4_000))
    assert set(fates) == {UNHARMED, SILENCE, Fate(answered=False)}
    assert fates[UNHARMED] == pytest.approx(2_000, rel=0.1)
    assert fates[SILENCE] == pytest.approx(1_000, rel=0.15)


# -- reading the file ---------------------------------------------------------


def test_a_change_is_seen_by_the_next_call(path: Path) -> None:
    faults = table(path, [])
    table(path, [{"from": "*", "to": "*", "drop": True}])
    assert faults.fate_of_call(TWO) == SILENCE
    table(path, [])
    assert faults.fate_of_call(TWO) == UNHARMED


def test_a_mistake_keeps_the_last_good_rules_and_is_logged_once(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    faults = table(path, [{"from": "*", "to": "*", "drop": True}])
    for broken in ("", '[{"from": "*"'):
        caplog.clear()
        path.write_text(broken, encoding="utf-8")
        assert faults.fate_of_call(TWO) == SILENCE
        assert faults.fate_of_call(TWO) == SILENCE
        errors = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert [r.message for r in errors] == ["faults.invalid"]


def test_a_file_that_disappears_keeps_the_last_good_rules(path: Path) -> None:
    faults = table(path, [{"from": "*", "to": "*", "drop": True}])
    path.unlink()
    assert faults.fate_of_call(TWO) == SILENCE


@pytest.mark.parametrize(
    "rules",
    [
        {},
        [1],
        [{}],
        [{"from": "*", "to": "*"}],
        [{"from": "*", "drop": True}],
        [{"from": "relay-1", "to": "*", "drop": True}],
        [{"from": [], "to": "*", "drop": True}],
        [{"from": [1], "to": "*", "drop": True}],
        [{"from": "*", "to": "*", "dorp": True}],
        [{"from": "*", "to": "*", "drop": 1}],
        [{"from": "*", "to": "*", "lose": 1.5}],
        [{"from": "*", "to": "*", "lose": True}],
        [{"from": "*", "to": "*", "duplicate": -0.1}],
        [{"from": "*", "to": "*", "delay_s": -1}],
        [{"from": "*", "to": "*", "delay_s": float("inf")}],
        [{"from": "*", "to": "*", "delay_s": float("nan")}],
        [{"from": "*", "to": "*", "delay_s": "1"}],
    ],
    ids=str,
)
def test_a_process_does_not_start_with_a_bad_file(path: Path, rules: object) -> None:
    """It would run an experiment without the faults the experiment is about."""
    with pytest.raises(BadFaults):
        table(path, rules)


def test_a_process_does_not_start_without_its_file(path: Path) -> None:
    with pytest.raises(BadFaults):
        FaultTable(path, ONE)


# -- the environment ----------------------------------------------------------


def test_faults_are_off_unless_configured() -> None:
    assert from_env({}) is None
    assert from_env({"LINKCHAT_NODE_NAME": ONE}) is None


def test_a_node_must_know_its_name_to_find_its_rules(path: Path) -> None:
    table(path, [{"from": [ONE], "to": "*", "drop": True}])
    env = {"LINKCHAT_FAULTS": str(path)}
    with pytest.raises(BadFaults):
        from_env(env)

    named = from_env({**env, "LINKCHAT_NODE_NAME": ONE})
    given = from_env({**env, "LINKCHAT_NODE_NAME": TWO}, node=ONE)
    assert named is not None and named.fate_of_call(TWO) == SILENCE
    assert given is not None and given.fate_of_call(TWO) == SILENCE


# -- through the real transport -----------------------------------------------


class Relay:
    """Counts the requests that really reached it."""

    def __init__(self) -> None:
        self.ids: list[int] = []

    async def __call__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        request = wire.decode_request(await wire.read_frame(reader))
        self.ids.append(request.id)
        writer.write(
            wire.encode_response(Op.PROBE, None, request_id=request.id, epoch=EPOCH)
        )
        writer.close()


async def probe(relay: Relay, faults: Any) -> wire.Response:
    async with listening(relay) as address:
        transport = Transport(RELAY, lambda _: [address], ROSTER, faults=faults)
        return await transport.call(PEER, Op.PROBE, None)


class Always:
    """Every call has this fate."""

    def __init__(self, fate: Fate) -> None:
        self.fate = fate

    def fate_of_call(self, callee: RelayName) -> Fate:
        assert callee == PEER
        return self.fate


@pytest.mark.parametrize(
    ("fate", "arrived"),
    [
        (SILENCE, 0),
        (Fate(delay_s=60), 0),
        (Fate(answered=False), 1),
    ],
    ids=["dropped", "delayed too long", "answer lost"],
)
async def test_a_lost_call_is_unreachable_after_the_timeout(
    fate: Fate, arrived: int
) -> None:
    """Silence, as in a real partition. A quick error would hide slow timeouts."""
    relay = Relay()
    loop = asyncio.get_running_loop()
    started = loop.time()
    with pytest.raises(RelayUnreachable):
        await probe(relay, Always(fate))
    limit = OPS[Op.PROBE].timeout_s
    assert limit * 0.9 <= loop.time() - started < limit + 1
    assert len(relay.ids) == arrived


async def test_a_short_delay_only_delays() -> None:
    relay = Relay()
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert (await probe(relay, Always(Fate(delay_s=0.1)))).epoch == EPOCH
    assert loop.time() - started >= 0.09
    assert len(relay.ids) == 1


async def test_a_duplicate_reaches_the_relay_twice_as_the_same_request() -> None:
    relay = Relay()
    assert (await probe(relay, Always(Fate(deliveries=2)))).epoch == EPOCH
    assert len(relay.ids) == 2
    assert len(set(relay.ids)) == 1


async def test_a_split_written_in_the_file_stops_real_calls_and_heals(
    path: Path,
) -> None:
    relay = Relay()
    faults = table(path, [{"from": [RELAY], "to": [PEER], "drop": True}])
    with pytest.raises(RelayUnreachable):
        await probe(relay, faults)
    table(path, [])
    assert (await probe(relay, faults)).epoch == EPOCH
    assert len(relay.ids) == 1
