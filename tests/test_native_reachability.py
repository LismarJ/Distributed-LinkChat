"""Who this relay can reach: the hysteresis, the epochs and one round of probes."""

from __future__ import annotations

import logging

import pytest

from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import Epoch, RelayName
from linkchat.native.reachability import Reachability, probe

from .fakes.transport import FakeCluster

PEER = RelayName("relay-b")


def watched() -> tuple[Reachability, list[RelayName]]:
    changes: list[RelayName] = []
    return Reachability([PEER], on_change=changes.append), changes


def reached() -> tuple[Reachability, list[RelayName]]:
    view, changes = watched()
    view.hit(PEER, Epoch(1))
    view.hit(PEER, Epoch(1))
    changes.clear()
    return view, changes


def test_a_peer_is_reachable_after_two_answers_in_a_row() -> None:
    view, changes = watched()
    view.hit(PEER, Epoch(1))
    view.miss(PEER)
    view.hit(PEER, Epoch(1))
    assert view.reachable == {PEER: False}
    view.hit(PEER, Epoch(1))
    assert view.reachable == {PEER: True}
    assert changes == [PEER]


def test_a_peer_is_unreachable_after_three_misses_in_a_row() -> None:
    view, changes = reached()
    view.miss(PEER)
    view.miss(PEER)
    view.hit(PEER, Epoch(1))  # one answer starts the count again
    view.miss(PEER)
    view.miss(PEER)
    assert view.reachable == {PEER: True}
    view.miss(PEER)
    assert view.reachable == {PEER: False}
    assert changes == [PEER]


def test_a_new_epoch_is_a_change_even_if_no_probe_was_missed() -> None:
    view, changes = reached()
    view.hit(PEER, Epoch(2))
    assert view.epochs == {PEER: Epoch(2)}
    assert view.reachable == {PEER: True}
    assert changes == [PEER]


def reasons(caplog: pytest.LogCaptureFixture) -> list[dict[str, str]]:
    return [r.__dict__["fields"] for r in caplog.records if r.message == "probe.failed"]


def test_why_a_peer_does_not_answer_is_logged_once_for_each_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A relay with a wrong name or certificate is never reachable. Without this line,
    neither side says anything."""
    caplog.set_level(logging.INFO)
    view, _ = watched()
    for why in ("Unauthenticated", "Unauthenticated", "RelayUnreachable"):
        view.miss(PEER, why)
    view.hit(PEER, Epoch(1))
    view.miss(PEER, "RelayUnreachable")

    assert reasons(caplog) == [
        {"peer": PEER, "error": "Unauthenticated"},
        {"peer": PEER, "error": "RelayUnreachable"},
    ]

    view.hit(PEER, Epoch(1))
    view.hit(PEER, Epoch(1))  # it can be reached: what comes next is news again
    view.miss(PEER, "RelayUnreachable")
    assert len(reasons(caplog)) == 3


async def test_a_probe_says_why_it_failed(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    cluster = FakeCluster()
    me, dead = DEFAULT_RELAY_NAMES[:2]
    cluster.kill(dead)
    peers = cluster.peers(me)

    await probe(peers, Reachability(peers.peer_names))

    assert reasons(caplog) == [{"peer": dead, "error": "RelayUnreachable"}]


async def test_a_peer_that_does_not_answer_is_a_miss_and_never_an_error() -> None:
    cluster = FakeCluster()
    me, dead = DEFAULT_RELAY_NAMES[:2]
    peers = cluster.peers(me)
    view = Reachability(peers.peer_names)
    cluster.kill(dead)

    await probe(peers, view)
    await probe(peers, view)

    assert view.reachable == {peer: peer != dead for peer in peers.peer_names}
