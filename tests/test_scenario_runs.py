"""Whole scenarios against pretended clients. If one of them fails, so must the run.

Only Docker, the scripts and the two pages are replaced. `scenarios.py` and the rest of
`testbed.py` are the real ones, with a clock that runs a hundred times faster.
"""

from __future__ import annotations

import socket
import threading
import time
import urllib.error
from collections.abc import Callable, Iterable
from email.message import Message as Headers
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import scenarios
import testbed
from testbed import Testbed, User

SPEED = 100


CLOCK = SimpleNamespace(
    time=lambda: time.perf_counter() * SPEED,
    monotonic=lambda: time.perf_counter() * SPEED,
    sleep=lambda seconds: time.sleep(seconds / SPEED),
)


@pytest.fixture(autouse=True)
def fast_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(testbed, "time", CLOCK)
    monkeypatch.setattr(scenarios, "time", CLOCK)


class World:
    """What both clients know, and who is dead."""

    def __init__(self, on_send: Callable[[int], None] = lambda _: None) -> None:
        self.on_send = on_send
        """Called with the number of each message, and may raise what the client would."""

        self.offered = 0
        self.messages: list[tuple[str, str]] = []
        self.taken_at: list[float] = []
        self.dead: set[str] = set()
        self.slow = False


class PretendedUser(User):
    def __init__(self, name: str, index: int, world: World) -> None:
        super().__init__(name, index)
        self.world = world

    def call(self, path: str, body: Any = None) -> Any:
        world = self.world
        if self.container in world.dead:
            raise ConnectionRefusedError(f"{self.name} is dead")
        if path == "/me":
            return {"user_id": self.name}
        if path.startswith("/relays"):
            return [{"name": testbed.relay_name(n), "rank": n} for n in testbed.RELAYS]
        if path == "/contacts":
            return None
        if body is not None:
            world.offered += 1
            world.on_send(world.offered)
            world.messages.append((self.name, body["text"]))
            world.taken_at.append(CLOCK.time())
            return None
        unsent = len(world.messages) - 3 if world.slow else len(world.messages)
        return {
            "messages": [
                {
                    "envelope_id": str(number),
                    "from_me": author == self.name,
                    "text": text,
                    "state": "received"
                    if author != self.name
                    else "sent"
                    if number < unsent
                    else "pending",
                    "after_gap": False,
                }
                for number, (author, text) in enumerate(world.messages)
            ]
        }


class PretendedBed(Testbed):
    """The relays are always well, and take three copies of each message."""

    __test__ = False

    def __init__(self, say: Callable[[str], None], world: World) -> None:
        super().__init__(
            say, PretendedUser("alice", 0, world), PretendedUser("bob", 1, world)
        )
        self.world = world

    def script(self, name: str, *arguments: object) -> str:
        if name == "kill-nodes.sh":
            self.world.dead |= {str(argument) for argument in arguments}
        elif name == "up-client.sh":
            user = (self.alice, self.bob)[int(str(arguments[0]))]
            self.world.dead.discard(user.container)
        elif name == "heal.sh":
            self.world.slow = False
        return ""

    def write_faults(self, rules: list[dict[str, object]]) -> None:
        self.world.slow = rules[0].get("delay_s") == 1

    def events(self, relay: int, name: str, *, since: float = 0) -> list[testbed.Event]:
        if name != "store" or relay >= 3:
            return []
        copies = sum(taken_at >= since for taken_at in self.world.taken_at)
        return [{"event": name, "outcome": "stored"}] * copies

    def inspect(
        self, seen_from: User | int, relays: Iterable[int]
    ) -> dict[int, testbed.Status | None]:
        return {number: healthy(number) for number in relays}

    def remove(self) -> None:
        pass

    def logs(self) -> str:
        return ""


def healthy(number: int) -> dict[str, Any]:
    others = [other for other in testbed.RELAYS if other != number]
    return {
        "state": "ready",
        "epoch": str(number),
        "reachable": {testbed.relay_name(other): True for other in others},
        "peer_epochs": {testbed.relay_name(other): str(other) for other in others},
        "under_replicated": 0,
        "records": 0,
    }


@pytest.fixture
def play(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Callable[..., tuple[bool, str]]:
    """Run one scenario in a world. Returns whether it passed, and its log."""

    def run(
        name: str, world: World, bed: type[PretendedBed] = PretendedBed
    ) -> tuple[bool, str]:
        monkeypatch.setattr(scenarios, "Testbed", lambda say: bed(say, world))
        log = scenarios.Log(tmp_path / "run.log")
        passed = scenarios.run(name, log)
        return passed, log.path.read_text(encoding="utf-8")

    return run


def after(count: int, error: Exception) -> Callable[[int], None]:
    """The client takes `count` messages, and from then on it raises `error`."""

    def on_send(number: int) -> None:
        if number > count:
            raise error

    return on_send


def refused() -> urllib.error.HTTPError:
    return urllib.error.HTTPError("", 500, "Internal Server Error", Headers(), None)


# -- a client that fails ------------------------------------------------------------


@pytest.mark.parametrize("name", ["baseline", "two-nodes", "client-mid-send"])
def test_a_scenario_passes_when_nothing_is_wrong(play, name: str) -> None:
    passed, log = play(name, World())
    assert passed, log


@pytest.mark.parametrize("error", [refused(), TimeoutError("timed out")])
def test_a_client_that_stops_taking_messages_fails_the_run(play, error) -> None:
    for name in ("two-nodes", "baseline"):
        passed, log = play(name, World(after(14, error)))
        assert not passed, f"{name}\n{log}"
        assert str(error) in log


def test_one_message_that_a_client_does_not_take_fails_the_run(play) -> None:
    def on_send(number: int) -> None:
        if number == 50:
            raise TimeoutError("timed out")

    passed, log = play("long-backlog", World(on_send))
    assert not passed, log


def test_the_reason_is_told_at_once_when_the_first_messages_fail(play) -> None:
    passed, log = play("two-nodes", World(after(5, TimeoutError("timed out"))))
    assert not passed
    assert "PROBLEM: timed out" in log


def test_only_the_client_that_dies_may_refuse(play) -> None:
    """Later in `relay-and-client` bob's client dies, and alice's must go on."""
    world = World()

    def on_send(number: int) -> None:
        if world.slow and testbed.PREFIX + "-client-1" in world.dead:
            raise TimeoutError("timed out")

    world.on_send = on_send
    passed, log = play("relay-and-client", world)
    assert not passed, log


def test_two_relays_that_die_after_the_sending_prove_nothing(play) -> None:
    class Late(PretendedBed):
        def script(self, name: str, *arguments: object) -> str:
            if name == "kill-nodes.sh" and arguments == ("0", "1"):
                quiet_since = len(self.accepted)
                while True:
                    time.sleep(0.2)
                    if len(self.accepted) == quiet_since:
                        break
                    quiet_since = len(self.accepted)
            return super().script(name, *arguments)

    passed, log = play("two-nodes", World(), Late)
    assert not passed
    assert "not sending any more" in log


# -- relays and faults that say nothing ---------------------------------------------


def test_a_relay_that_inspect_says_nothing_about_did_not_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bed = Testbed(print)
    monkeypatch.setattr(testbed, "_run", lambda *_, **__: "Traceback (most recent call\n")
    assert bed.inspect(bed.alice, iter([0, 4])) == {0: None, 4: None}


def test_faults_that_never_happen_fail_the_run(play) -> None:
    passed, log = play("slow-and-lossy", World())
    assert not passed
    assert "would prove nothing" in log


def test_answers_that_are_lost_are_enough_for_the_run(play) -> None:
    class Lossy(PretendedBed):
        def events(
            self, relay: int, name: str, *, since: float = 0
        ) -> list[testbed.Event]:
            again = (
                [{"event": name, "outcome": "stored"}]
                if self.world.offered > 10 and relay == 3
                else []
            )
            return [*super().events(relay, name, since=since), *again]

    passed, log = play("slow-and-lossy", World(), Lossy)
    assert passed, log


# -- the result of several ----------------------------------------------------------


def test_a_name_given_twice_counts_twice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    results = iter([False, True])
    monkeypatch.setattr(scenarios, "run", lambda *_: next(results))
    monkeypatch.setattr(scenarios, "ROOT", tmp_path)
    monkeypatch.setattr(scenarios, "RUNS", tmp_path)
    monkeypatch.setattr(scenarios, "_version", lambda: "a commit")
    monkeypatch.setenv("LINKCHAT_PREFIX", testbed.PREFIX)

    assert scenarios.main(["baseline", "baseline"]) == 1
    assert "1 of 2 passed" in capsys.readouterr().out


def test_a_client_that_dies_in_the_middle_of_an_answer_did_not_answer() -> None:
    """`urllib` has an error of its own for it, which no scenario expects."""
    with socket.create_server(("127.0.0.1", 0)) as server:

        def half_an_answer() -> None:
            connection, _ = server.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 90\r\n\r\n{")

        thread = threading.Thread(target=half_an_answer)
        thread.start()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(testbed, "BASE_PORT", server.getsockname()[1])
            with pytest.raises(OSError):
                User("alice", 0).call("/me")
        thread.join()
