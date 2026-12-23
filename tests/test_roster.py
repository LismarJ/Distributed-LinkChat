"""The roster: one environment variable that every process must read the same way."""

from __future__ import annotations

import pytest

from linkchat.core.roster import (
    DEFAULT_RELAY_NAMES,
    Address,
    InvalidRoster,
    Roster,
    roster_fingerprint,
)
from linkchat.core.types import RelayName


def test_the_default_is_seven_relays_reached_by_name() -> None:
    roster = Roster.from_env({})
    assert roster.names == DEFAULT_RELAY_NAMES
    assert len(roster.names) == 7
    first = roster.names[0]
    assert roster.addresses(first) == (Address("linkchat-relay-0", 7400),)


def test_an_entry_may_list_no_one_or_two_addresses() -> None:
    roster = Roster.parse("a, b=10.0.0.1:7400 ,c=10.0.0.2:7400+10.1.0.2:7401")
    assert roster.names == ("a", "b", "c")
    assert roster.addresses(RelayName("a")) == (Address("a", 7400),)
    assert roster.addresses(RelayName("b")) == (Address("10.0.0.1", 7400),)
    assert roster.addresses(RelayName("c")) == (
        Address("10.0.0.2", 7400),
        Address("10.1.0.2", 7401),
    )


@pytest.mark.parametrize(
    "text",
    [
        "",  # what an unset shell variable passes
        "a,b",  # fewer than three can never confirm
        "a,b,c,",
        "a,b,b",
        "a,b,C",
        "a,b,client",  # what clients call themselves on the wire
        "a,b,c=",
        "a,b,c=10.0.0.1",
        "a,b,c=10.0.0.1:0",
        "a,b,c=10.0.0.1:99999",
        "a,b,c=:7400",
        "a,b,c=10.0.0.1:7400+",
        "a,b,c=10.0.0.1:7400=x",
    ],
)
def test_a_roster_that_cannot_be_right_is_refused(text: str) -> None:
    with pytest.raises(InvalidRoster):
        Roster.parse(text)


def test_an_unknown_relay_has_no_address() -> None:
    with pytest.raises(KeyError):
        Roster.default().addresses(RelayName("relay-0"))


def test_the_fingerprint_is_the_agreed_one() -> None:
    assert Roster.default().fingerprint == "2175cb24cb30363773ba8fb4bdc3bc2f"


def test_only_the_set_of_names_changes_the_fingerprint() -> None:
    """Order and addresses do not move mail, so they must not cause a refusal."""
    here = Roster.parse("a,b,c")
    assert Roster.parse("c,a,b").fingerprint == here.fingerprint
    assert Roster.parse("a=10.0.0.1:1,b,c").fingerprint == here.fingerprint
    assert Roster.parse("a,b,d").fingerprint != here.fingerprint
    assert roster_fingerprint(here.names) == here.fingerprint
