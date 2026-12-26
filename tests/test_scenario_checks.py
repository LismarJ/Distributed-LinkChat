"""The scenarios are worth what their checks notice. So: do they notice?"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from typing import Any

import pytest
import scenarios
import testbed
from testbed import (
    Message,
    convergence_problem,
    history_problem,
    split_problem,
    view_problem,
)

TEXTS = ["alice 1", "bob 1", "alice 2"]


def history(reader: str) -> list[Message]:
    """Three messages that arrived well, as `reader` sees them."""
    return [
        Message(
            envelope_id=f"id of {text}",
            author=text.split()[0],
            text=text,
            state="sent" if text.startswith(reader) else "received",
        )
        for text in TEXTS
    ]


def test_two_equal_histories_have_no_problem() -> None:
    assert history_problem(history("alice"), history("bob"), TEXTS) is None


def test_a_lost_message_is_noticed() -> None:
    assert (
        history_problem(history("alice"), history("bob")[:2], TEXTS)
        == "bob does not have: alice 2"
    )


def test_a_message_lost_by_both_is_noticed() -> None:
    problem = history_problem(history("alice")[:2], history("bob")[:2], TEXTS)
    assert problem == "alice does not have: alice 2"


def test_a_message_that_nobody_promised_must_still_be_on_both_sides() -> None:
    problem = history_problem(history("alice"), history("bob")[:2], TEXTS[:2])
    assert problem == "only one of them has: alice 2"


def test_a_message_shown_twice_is_noticed() -> None:
    bob = history("bob")
    again = dataclasses.replace(bob[0], envelope_id="another")
    problem = history_problem(history("alice"), [*bob, again], TEXTS)
    assert problem == "bob sees twice: alice 1"


def test_another_order_is_noticed() -> None:
    problem = history_problem(history("alice"), history("bob")[::-1], TEXTS)
    assert problem == "they see the same messages in a different order"


@pytest.mark.parametrize("state", ["pending", "not_delivered"])
def test_a_message_that_is_not_sent_is_noticed(state: str) -> None:
    alice = history("alice")
    alice[2] = dataclasses.replace(alice[2], state=state)
    problem = history_problem(alice, history("bob"), TEXTS)
    assert problem == f"alice has 'alice 2' as {state}, not sent"


def test_a_gap_is_noticed() -> None:
    bob = history("bob")
    bob[2] = dataclasses.replace(bob[2], after_gap=True)
    problem = history_problem(history("alice"), bob, TEXTS)
    assert problem == "bob is told that something is missing before: alice 2"


# -- the relays ---------------------------------------------------------------------


def statuses(**changes: Any) -> dict[int, Any]:
    """Three healthy relays, with `changes` in relay 0."""
    healthy = {
        number: {
            "state": "ready",
            "epoch": f"epoch {number}",
            "reachable": {testbed.relay_name(p): True for p in range(3) if p != number},
            "peer_epochs": {
                testbed.relay_name(p): f"epoch {p}" for p in range(3) if p != number
            },
            "under_replicated": 0,
        }
        for number in range(3)
    }
    healthy[0].update(changes)
    return healthy


def test_healthy_relays_have_converged() -> None:
    assert convergence_problem(statuses()) is None


@pytest.mark.parametrize(
    "changes, problem",
    [
        ({"state": "syncing"}, "relay 0 is syncing"),
        ({"reachable": {}}, "relay 0 does not see relay 1"),
        ({"epoch": "new"}, "relay 1 has not noticed that relay 0 started again"),
    ],
)
def test_a_relay_out_of_step_is_noticed(changes: dict[str, Any], problem: str) -> None:
    assert view_problem(statuses(**changes)) == problem
    assert convergence_problem(statuses(**changes)) == problem


def test_a_silent_relay_is_noticed() -> None:
    assert view_problem({**statuses(), 0: None}) == "relay 0 does not answer"


def test_missing_copies_prevent_convergence_only() -> None:
    short = statuses(under_replicated=2)
    assert view_problem(short) is None
    assert convergence_problem(short) == (
        "relay 0 has 2 message(s) without three known copies"
    )


def test_a_split_is_exact() -> None:
    whole = statuses()
    assert split_problem(whole, [[0, 1, 2]]) is None
    assert split_problem(whole, [[0], [1, 2]]) == "relay 0 sees [1, 2], its side is [0]"
    alone = statuses(reachable={testbed.relay_name(1): False})
    assert split_problem(alone, [[0]]) is None


# -- the command --------------------------------------------------------------------


def test_it_does_not_run_on_a_system_that_someone_uses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scenarios, "run", lambda *_: pytest.fail("it ran"))
    monkeypatch.delenv("LINKCHAT_PREFIX", raising=False)
    assert scenarios.main(["baseline"]) == 64


def test_a_wrong_name_runs_nothing() -> None:
    result = subprocess.run(
        [sys.executable, scenarios.__file__, "baseline", "no-such"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 64
    assert "no scenario is called no-such" in result.stderr
