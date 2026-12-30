"""Whole scenarios against pretended clients. If one of them fails, so must the run.

Only Docker, the scripts and the two pages are replaced. `scenarios.py` and the rest of
`testbed.py` are the real ones, with a clock that runs a hundred times faster.
"""

from __future__ import annotations

import socket
import subprocess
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


# -- a scenario that did not happen -------------------------------------------------


class Restarting(PretendedBed):
    """The first `slow_restarts` take so long that relays 2 and 3 miss the relay."""

    slow_restarts = 0

    def __init__(self, say: Callable[[str], None], world: World) -> None:
        super().__init__(say, world)
        self.restarts = 0

    def restart_container(self, relay: int) -> None:
        self.restarts += 1

    def missed_by(self, relay: int, *, since: float) -> list[int]:
        return [2, 3] if self.restarts <= self.slow_restarts else []

    def inspect(
        self, seen_from: User | int, relays: Iterable[int]
    ) -> dict[int, testbed.Status | None]:
        epoch = f"run {self.restarts}"
        epochs = {testbed.relay_name(number): epoch for number in testbed.RELAYS}
        waiting = len(self.accepted) if self.bob.container in self.world.dead else 0
        changed = {"epoch": epoch, "peer_epochs": epochs, "records": waiting}
        return {number: healthy(number) | changed for number in relays}


@pytest.mark.parametrize("slow", [0, 2])
def test_a_restart_that_was_too_slow_is_tried_again(play, slow: int) -> None:
    class Bed(Restarting):
        slow_restarts = slow

    passed, log = play("restart-fast", World(), Bed)
    assert passed, log
    assert log.count("killed together, only the programs") == slow + 1


def test_a_restart_that_is_never_fast_proves_nothing(play) -> None:
    class Bed(Restarting):
        slow_restarts = 99

    passed, log = play("restart-fast", World(), Bed)
    assert not passed
    assert "would prove nothing" in log


class SplitWorld(World):
    """Each client has what was written while it was up and on the side of the writer."""

    def __init__(self) -> None:
        super().__init__()
        self.side: set[str] = set()
        """The numbers of the relays on bob's side. Empty: there is no split."""

        self.seen: dict[str, int] = {"alice": 0, "bob": 0}
        """How many of the messages each has collected."""

        self.waiting_at_heal: list[str] = []
        """What alice wrote and bob did not have when the split ended."""

    def collect(self, name: str) -> None:
        if not self.side:
            self.seen[name] = len(self.messages)


class SplitUser(PretendedUser):
    world: SplitWorld

    def call(self, path: str, body: Any = None) -> Any:
        answer = super().call(path, body)
        if not path.startswith("/conversations") or body is not None:
            return answer
        self.world.collect(self.name)
        messages = answer["messages"]
        if self.name == "bob" and self.world.side:
            for message in messages[self.world.seen["bob"] :]:
                message["state"] = "pending"
        seen = self.world.seen[self.name]
        return {
            "messages": [
                message
                for number, message in enumerate(messages)
                if message["from_me"] or number < seen
            ]
        }


class SplitBed(PretendedBed):
    """Relays see their own side only, and a container that is dead can ask nothing."""

    world: SplitWorld

    def __init__(self, say: Callable[[str], None], world: SplitWorld) -> None:
        super().__init__(say, world)
        self.alice = SplitUser("alice", 0, world)
        self.bob = SplitUser("bob", 1, world)

    def script(self, name: str, *arguments: object) -> str:
        world = self.world
        if name == "partition.sh":
            for user in (self.alice, self.bob):  # They ask every second.
                if user.container not in world.dead:
                    world.collect(user.name)
            world.side = {str(argument) for argument in arguments}
        elif name == "heal.sh":
            missing = world.messages[world.seen["bob"] :]
            world.waiting_at_heal = [
                text for author, text in missing if author == "alice"
            ]
            world.side = set()
        elif name == "up-relay.sh":
            world.dead -= {str(argument) for argument in arguments}
        return super().script(name, *arguments)

    def inspect(
        self, seen_from: User | int, relays: Iterable[int]
    ) -> dict[int, testbed.Status | None]:
        dead, side = self.world.dead, self.world.side
        asker = seen_from.container if isinstance(seen_from, User) else str(seen_from)

        def status(number: int) -> testbed.Status | None:
            if asker in dead or str(number) in dead:
                return None
            reachable = {
                testbed.relay_name(other): str(other) not in dead
                and (str(other) in side) == (str(number) in side)
                for other in testbed.RELAYS
                if other != number
            }
            return healthy(number) | {"reachable": reachable}

        return {number: status(number) for number in relays}


def test_messages_wait_for_bob_all_through_the_split(play) -> None:
    """Two relays dead, a split, and mail that nobody has collected, all at once."""
    world = SplitWorld()
    passed, log = play("two-down-then-split", world, SplitBed)
    assert passed, log
    assert len(world.waiting_at_heal) == 10 + 5  # before the split, and during it


def test_bob_with_his_messages_before_the_heal_proves_nothing(play) -> None:
    class Leaking(SplitBed):
        def script(self, name: str, *arguments: object) -> str:
            if name == "up-client.sh":
                self.world.seen["bob"] = len(self.world.messages)
            return super().script(name, *arguments)

    passed, log = play("two-down-then-split", SplitWorld(), Leaking)
    assert not passed
    assert "would prove nothing" in log


def test_a_bob_who_reaches_no_relay_of_his_side_proves_nothing(play) -> None:
    class CutOff(SplitBed):
        def inspect(
            self, seen_from: User | int, relays: Iterable[int]
        ) -> dict[int, testbed.Status | None]:
            if seen_from is self.bob:
                return {number: None for number in relays}
            return super().inspect(seen_from, relays)

    passed, log = play("two-down-then-split", SplitWorld(), CutOff)
    assert not passed
    assert "bob cannot reach" in log


# -- the result of several ----------------------------------------------------------


def test_the_log_of_a_run_is_not_an_uncommitted_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The header of a log says if the code under test is the code of the commit."""

    def git(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True)

    git("init", "-q")
    git(
        *("-c", "user.name=t", "-c", "user.email=t@example.com"),
        *("-c", "commit.gpgsign=false"),
        *("commit", "-q", "--allow-empty", "-m", "start"),
    )
    runs = tmp_path / "runs"
    monkeypatch.setattr(scenarios, "run", lambda *_: True)
    monkeypatch.setattr(scenarios, "ROOT", tmp_path)
    monkeypatch.setattr(scenarios, "RUNS", runs)
    monkeypatch.setenv("LINKCHAT_PREFIX", testbed.PREFIX)

    def header(scenario: str) -> str:
        assert scenarios.main([scenario]) == 0
        [log] = runs.glob(f"*-{scenario}.log")
        return log.read_text(encoding="utf-8").splitlines()[0]

    assert "uncommitted" not in header("baseline")
    assert "uncommitted" not in header("two-nodes")  # the first log is still there
    (tmp_path / "code.py").write_text("", encoding="utf-8")
    assert "uncommitted changes" in header("restart-fast")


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
