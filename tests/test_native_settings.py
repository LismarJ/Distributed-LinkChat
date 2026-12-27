"""What each program reads from its environment, and how it refuses what is wrong."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from linkchat.core.roster import DEFAULT_RELAY_NAMES, Roster
from linkchat.native.faults import FaultTable
from linkchat.native.settings import BadSetting, for_client, for_inspect, for_relay

ME, OTHER = DEFAULT_RELAY_NAMES[:2]
RELAY = {"LINKCHAT_NODE_NAME": ME}

Read = Callable[[Mapping[str, str]], object]

ALL: tuple[Read, ...] = (for_relay, for_client, for_inspect)
BOTH: tuple[Read, ...] = (for_relay, for_client)
TIMINGS: dict[str, Read] = {
    "LINKCHAT_PROBE_INTERVAL_S": for_relay,
    "LINKCHAT_SYNC_DEADLINE_S": for_relay,
    "LINKCHAT_POLL_INTERVAL_S": for_client,
}
COUNTS = ("LINKCHAT_MISSES_TO_UNREACHABLE", "LINKCHAT_HITS_TO_REACHABLE")
PORTS: dict[str, Read] = {
    "LINKCHAT_RELAY_PORT": for_relay,
    "LINKCHAT_PORT": for_client,
}

WRONG: list[tuple[Read, str, str]] = [
    *((read, "LINKCHAT_RELAYS", text) for read in ALL for text in ("a,b", "a=b,c,d")),
    *((read, "LINKCHAT_LOG_LEVEL", "LOUD") for read in BOTH),
    *((read, "LINKCHAT_FAULTS", "no/such/file.json") for read in ALL),
    *(
        (read, name, text)
        for name, read in TIMINGS.items()
        for text in ("x", "0", "-1", "nan", "inf")
    ),
    # A count of 0.5 became 0, and one lost probe made a relay unreachable (K5).
    *((for_relay, name, text) for name in COUNTS for text in ("x", "0", "-1", "0.5")),
    *(
        (read, name, text)
        for name, read in PORTS.items()
        for text in ("x", "0", "65536", "80.5")
    ),
    (for_relay, "LINKCHAT_NODE_NAME", "nobody"),
]

EMPTY: list[tuple[Read, str]] = [
    *((read, "LINKCHAT_RELAYS") for read in ALL),
    *((read, "LINKCHAT_NODE_NAME") for read in ALL),
    *((read, "LINKCHAT_FAULTS") for read in ALL),
    *((read, "LINKCHAT_LOG_LEVEL") for read in BOTH),
    *((read, name) for name, read in {**TIMINGS, **PORTS}.items()),
    *((for_relay, name) for name in COUNTS),
    (for_client, "LINKCHAT_DATA_DIR"),
    # An empty address means every address: the page would be open to the network (K23).
    (for_client, "LINKCHAT_HOST"),
]


@pytest.mark.parametrize("read, variable, text", WRONG)
def test_a_wrong_value_is_refused_by_the_name_of_its_variable(
    read: Read, variable: str, text: str
) -> None:
    with pytest.raises(BadSetting, match=f"^{variable}: ") as refused:
        read({**RELAY, variable: text})
    assert "\n" not in str(refused.value)


@pytest.mark.parametrize("read, variable", EMPTY)
@pytest.mark.parametrize("text", ["", "  "])
def test_an_empty_value_is_never_taken_for_the_default(
    read: Read, variable: str, text: str
) -> None:
    """It is what a script passes when a variable of its own is not set."""
    with pytest.raises(BadSetting, match=f"^{variable}: "):
        read({**RELAY, variable: text})


def test_a_relay_must_know_its_name() -> None:
    with pytest.raises(BadSetting, match="LINKCHAT_NODE_NAME"):
        for_relay({})


def test_everything_else_has_a_default() -> None:
    relay = for_relay(RELAY)
    assert (relay.name, relay.roster, relay.port) == (ME, Roster.default(), 7400)
    assert (relay.probe_interval_s, relay.sync_deadline_s) == (1.0, 5.0)
    assert relay.repair_interval_s == 2.0
    assert (relay.misses_to_unreachable, relay.hits_to_reachable) == (3, 2)
    assert (relay.log_level, relay.faults) == ("INFO", None)

    client = for_client({})
    assert (client.name, client.roster) == ("client", Roster.default())
    assert (client.host, client.port) == ("127.0.0.1", 8000)
    assert (client.data_dir, client.poll_interval_s) == (Path("data"), 1.0)
    assert (client.log_level, client.faults) == ("INFO", None)

    assert for_inspect({}).roster == Roster.default()
    assert for_inspect({}).faults is None


def test_what_is_set_is_what_is_used() -> None:
    relay = for_relay(
        {
            "LINKCHAT_NODE_NAME": "b",
            "LINKCHAT_RELAYS": "a,b,c",
            "LINKCHAT_RELAY_PORT": "7500",
            "LINKCHAT_PROBE_INTERVAL_S": "0.1",
            "LINKCHAT_SYNC_DEADLINE_S": "2",
            "LINKCHAT_REPAIR_INTERVAL_S": "0.5",
            "LINKCHAT_MISSES_TO_UNREACHABLE": "5",
            "LINKCHAT_HITS_TO_REACHABLE": "4",
            "LINKCHAT_LOG_LEVEL": "DEBUG",
        }
    )
    assert (relay.name, relay.roster.names, relay.port) == ("b", ("a", "b", "c"), 7500)
    assert (relay.probe_interval_s, relay.sync_deadline_s) == (0.1, 2.0)
    assert relay.repair_interval_s == 0.5
    assert (relay.misses_to_unreachable, relay.hits_to_reachable) == (5, 4)
    assert relay.log_level == "DEBUG"

    client = for_client(
        {
            "LINKCHAT_NODE_NAME": "client-a",
            "LINKCHAT_RELAYS": "a,b,c",
            "LINKCHAT_DATA_DIR": "elsewhere",
            "LINKCHAT_HOST": "0.0.0.0",
            "LINKCHAT_PORT": "8001",
            "LINKCHAT_POLL_INTERVAL_S": "0.5",
            "LINKCHAT_LOG_LEVEL": "WARNING",
        }
    )
    assert (client.name, client.roster.names) == ("client-a", ("a", "b", "c"))
    assert (client.host, client.port) == ("0.0.0.0", 8001)
    assert (client.data_dir, client.poll_interval_s) == (Path("elsewhere"), 0.5)
    assert client.log_level == "WARNING"


# -- the fault file -------------------------------------------------------------


@pytest.fixture
def cut(tmp_path: Path) -> dict[str, str]:
    """No call of `ME` gets through."""
    path = tmp_path / "faults.json"
    path.write_text(json.dumps([{"from": [ME], "to": "*", "drop": True}]))
    return {"LINKCHAT_FAULTS": str(path)}


@pytest.mark.parametrize("read", ALL)
def test_a_process_obeys_the_rules_for_its_name(
    read: Callable[[Mapping[str, str]], object], cut: dict[str, str]
) -> None:
    def deliveries(name: str) -> int:
        faults = getattr(read({**cut, "LINKCHAT_NODE_NAME": name}), "faults", None)
        assert isinstance(faults, FaultTable)
        return faults.fate_of_call(OTHER).deliveries

    assert deliveries(ME) == 0
    assert deliveries(OTHER) == 1


@pytest.mark.parametrize("read", [for_client, for_inspect])
def test_a_process_with_faults_must_know_its_name(
    read: Read, cut: dict[str, str]
) -> None:
    """Without one it would find no rules, and run the experiment without its faults."""
    with pytest.raises(BadSetting, match="LINKCHAT_NODE_NAME"):
        read(cut)
