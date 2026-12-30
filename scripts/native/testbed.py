"""What the scenarios stand on: a system in Docker, its two users, and the checks.

It breaks things only through the scripts next to it, the same ones a person uses, and
sees them only as a person could: the pages of the clients and `inspect`.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

BASH = shutil.which("bash") or "bash"
"""The one on the PATH. On Windows, plain `bash` would be the one of WSL."""

PREFIX = "linkchat-test"
"""As in `scenario.sh`. Never the prefix of a system that someone uses."""

BROKEN_IMAGE = f"{PREFIX}:broken-repair"

BASE_PORT = int(os.environ.get("LINKCHAT_CLIENT_BASE_PORT", "8200"))
RELAYS = tuple(range(7))

WAIT_S = 60.0
"""How long anything may take. A client waits up to 30 s between two attempts to send."""

POLL_S = 0.25

BURST = 100
"""Messages in a burst. They take ten seconds, longer than any script takes to kill."""

HTTP_TIMEOUT_S = 10.0
COMMAND_TIMEOUT_S = 120.0

Status = Mapping[str, Any]
"""One relay's answer to `inspect --json`."""

Event = Mapping[str, Any]
"""One line of a relay's log."""


class ScenarioFailed(Exception):
    """The system did not do what it should."""


# ---------------------------------------------------------------------------
# The checks. Each returns what is wrong, or None.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Message:
    envelope_id: str
    author: str
    text: str
    state: str
    after_gap: bool = False


def history_problem(
    alice: Sequence[Message], bob: Sequence[Message], accepted: Iterable[str]
) -> str | None:
    """Both must show the same messages in the same order, each of them once.

    `accepted` are the texts a client took. There may be others: a client that dies
    while it takes a message cannot say whether it kept it.
    """
    for name, history in (("alice", alice), ("bob", bob)):
        shown = Counter(message.text for message in history)
        if twice := [text for text, times in shown.items() if times > 1]:
            return f"{name} sees twice: {_some(twice)}"
        if missing := [text for text in accepted if text not in shown]:
            return f"{name} does not have: {_some(missing)}"
        for message in history:
            right = "sent" if message.author == name else "received"
            if message.state != right:
                return f"{name} has {message.text!r} as {message.state}, not {right}"
        if gaps := [message.text for message in history if message.after_gap]:
            return f"{name} is told that something is missing before: {_some(gaps)}"

    one, other = ([(m.envelope_id, m.author, m.text) for m in h] for h in (alice, bob))
    if set(one) != set(other):
        return f"only one of them has: {_some(m[2] for m in set(one) ^ set(other))}"
    if one != other:
        return "they see the same messages in a different order"
    return None


def view_problem(statuses: Mapping[int, Status | None]) -> str | None:
    """Every relay in `statuses` must be ready and know the others as they are now.

    A relay that died and came back has a new epoch. Until the others have it, they
    still believe that it holds what it held before.
    """
    for number, status in statuses.items():
        if status is None:
            return f"relay {number} does not answer"
        if status["state"] != "ready":
            return f"relay {number} is {status['state']}"
        for peer, theirs in statuses.items():
            if peer == number or theirs is None:
                continue
            if not status["reachable"].get(relay_name(peer)):
                return f"relay {number} does not see relay {peer}"
            if status["peer_epochs"].get(relay_name(peer)) != theirs["epoch"]:
                return f"relay {number} has not noticed that relay {peer} started again"
    return None


def convergence_problem(statuses: Mapping[int, Status | None]) -> str | None:
    """As `view_problem`, and nothing may be short of copies."""
    if problem := view_problem(statuses):
        return problem
    for number, status in statuses.items():
        if status and status["under_replicated"]:
            short = status["under_replicated"]
            return f"relay {number} has {short} message(s) without three known copies"
    return None


def copies_problem(
    statuses: Mapping[int, Status | None], holders: Iterable[int], count: int
) -> str | None:
    """Each of `holders` must have at least `count` messages."""
    for number in holders:
        status = statuses.get(number)
        if status is None:
            return f"relay {number} does not answer"
        if status["records"] < count:
            return f"relay {number} has {status['records']} of the {count} messages"
    return None


def leftover_problem(statuses: Mapping[int, Status | None]) -> str | None:
    """As `convergence_problem`, and everything was delivered, so nobody keeps any."""
    if problem := convergence_problem(statuses):
        return problem
    for number, status in statuses.items():
        if status and status["records"]:
            return f"relay {number} still holds {status['records']} message(s)"
    return None


def split_problem(
    statuses: Mapping[int, Status | None], sides: Sequence[Iterable[int]]
) -> str | None:
    """Every relay must see its own side and nobody else."""
    for side in map(set, sides):
        for number in side:
            status = statuses.get(number)
            if status is None:
                return f"relay {number} does not answer"
            if (sees := _seen_by(status)) != side - {number}:
                return f"relay {number} sees {sorted(sees)}, its side is {sorted(side)}"
    return None


def _seen_by(status: Status) -> set[int]:
    return {relay_number(name) for name, seen in status["reachable"].items() if seen}


def _some(items: Iterable[str], most: int = 5) -> str:
    ordered = sorted(items)
    more = len(ordered) - most
    return ", ".join(ordered[:most]) + (f" and {more} more" if more > 0 else "")


# ---------------------------------------------------------------------------
# The system
# ---------------------------------------------------------------------------


def relay_name(number: int) -> str:
    return f"{PREFIX}-relay-{number}"


def relay_number(name: str) -> int:
    return int(name.rpartition("-")[2])


class User:
    """One client, used through the same address as its page."""

    def __init__(self, name: str, index: int) -> None:
        self.name = name
        self.index = index
        self.container = f"{PREFIX}-client-{index}"
        self.user_id = ""
        self.peer = ""

    def call(self, path: str, body: object = None) -> Any:
        """Raises `OSError` if the client does not answer or refuses."""
        request = urllib.request.Request(
            f"http://127.0.0.1:{BASE_PORT + self.index}/api{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as answer:
                return json.load(answer)
        except http.client.HTTPException as error:  # it died in the middle of the answer
            raise ConnectionError(f"{self.name}: {error}") from error

    def send(self, text: str) -> None:
        self.call(f"/conversations/{self.peer}/messages", {"text": text})

    def history(self) -> list[Message]:
        other = "bob" if self.name == "alice" else "alice"
        return [
            Message(
                envelope_id=message["envelope_id"],
                author=self.name if message["from_me"] else other,
                text=message["text"],
                state=message["state"],
                after_gap=message["after_gap"],
            )
            for message in self.call(f"/conversations/{self.peer}")["messages"]
        ]

    def preference(self) -> list[int]:
        """The seven relays, in the order in which this user's messages try them."""
        relays = self.call(f"/relays?peer={self.peer}")
        relays.sort(key=lambda relay: relay["rank"])
        return [relay_number(relay["name"]) for relay in relays]

    def primaries(self) -> list[int]:
        """The three relays where this user's messages go first."""
        return self.preference()[:3]


@dataclass
class Testbed:
    """One system, from `start` to `remove`, and everything its users were told."""

    __test__ = False  # not a test, whatever pytest makes of its name

    say: Callable[[str], None]
    alice: User = field(default_factory=lambda: User("alice", 0))
    bob: User = field(default_factory=lambda: User("bob", 1))
    accepted: list[str] = field(default_factory=list)
    """Every text that a client took. All must be on both sides at the end."""

    _numbers: Counter[str] = field(default_factory=Counter)

    # -- running it -----------------------------------------------------------

    def start(self) -> None:
        self.remove()
        self.script("up.sh")
        for user in (self.alice, self.bob):
            user.user_id = user.call("/me")["user_id"]
        self.alice.peer, self.bob.peer = self.bob.user_id, self.alice.user_id
        for user in (self.alice, self.bob):
            user.call("/contacts", {"user_id": user.peer})
        self.send(self.alice, 1)
        self.send(self.bob, 1)
        self.wait_delivered()
        self.say("seven relays and two clients are up, and alice and bob have talked")

    def remove(self) -> None:
        """The containers and the two users. Their prefix is only ever the tests'."""
        self.script("down.sh")
        volumes = [
            f"{PREFIX}-native-client-{user.index}" for user in (self.alice, self.bob)
        ]
        _run(["docker", "volume", "rm", "--force", *volumes])
        _run(["docker", "image", "rm", "--force", BROKEN_IMAGE], allowed=(0, 1))

    def script(self, name: str, *arguments: object) -> str:
        return _run([BASH, str(HERE / name), *map(str, arguments)])

    def events(self, relay: int, name: str, *, since: float = 0) -> list[Event]:
        """The lines called `name` in the log of a relay, also of a dead one."""
        lines = _run(["docker", "logs", relay_name(relay)]).splitlines()
        events = [json.loads(line) for line in lines if line[:1] == "{"]
        return [e for e in events if e["event"] == name and e["ts"] >= since]

    def missed_by(self, relay: int, *, since: float) -> list[int]:
        """The relays that wrote in their log that they lost `relay`."""
        return [
            other
            for other in RELAYS
            if other != relay
            and any(
                event["peer"] == relay_name(relay)
                for event in self.events(other, "probe.unreachable", since=since)
            )
        ]

    def outcomes(self, *, since: float = 0) -> Counter[str]:
        """What the relays did with every copy that a client offered them."""
        return Counter(
            str(event["outcome"])
            for relay in RELAYS
            for event in self.events(relay, "store", since=since)
        )

    def logs(self) -> str:
        """The last lines of every container, for when something failed."""
        found = _run(["docker", "ps", "-a", "--format", "{{.Names}}"]).split()
        parts = []
        for name in sorted(name for name in found if name.startswith(f"{PREFIX}-")):
            tail = _run(["docker", "logs", "--tail", "15", name])
            parts.append(f"--- {name}\n{tail}")
        return "\n".join(parts)

    # -- breaking it ----------------------------------------------------------

    def kill_nodes(self, *nodes: int | User) -> None:
        self.script("kill-nodes.sh", *map(_node, nodes))
        self.say(f"killed together, whole containers: {_names(nodes)}")

    def kill_processes(self, *nodes: int | User) -> None:
        self.script("kill-process.sh", *map(_node, nodes))
        self.say(f"killed together, only the programs: {_names(nodes)}")

    def kill_one_of_each(self, node: int, process: int) -> None:
        together(
            lambda: self.script("kill-nodes.sh", node),
            lambda: self.script("kill-process.sh", process),
        )
        self.say(
            f"killed together: container of relay {node}, program of relay {process}"
        )

    def write_faults(self, rules: list[dict[str, object]]) -> None:
        self._with_env('write_faults "$1"', json.dumps(rules))

    def stranger(self, *arguments: object, given: str = "") -> str:
        """Run `stranger.py` in a new container. `given` is what it reads."""
        command = """
            certs_options clients
            # Docker would create the folder, as root, if it were not there.
            forged="${CERTS_ROOT}-forged/$(relay_name 0)"
            [ ! -d "${forged}" ] || CERTS_OPTIONS+=(--volume "${forged}:/forged:ro")
            docker run --rm --interactive --label "${LABEL}" --network "${NETWORK}" \\
                --user "$(id -u):$(id -g)" "${CERTS_OPTIONS[@]}" \\
                --env "LINKCHAT_RELAYS=$(roster)" --entrypoint python "${IMAGE}" -c "$@"
        """
        program = (HERE / "stranger.py").read_text(encoding="utf-8")
        return self._with_env(command, program, *map(str, arguments), given=given)

    def start_relay_with_broken_repair(self, relay: int) -> None:
        """From an image that differs from ours only in the program it starts."""
        command = """
            docker build --quiet --tag "$2" --file - "${HERE}" <<END
FROM ${IMAGE}
COPY broken_repair.py /app/
ENTRYPOINT ["python", "/app/broken_repair.py"]
END
            LINKCHAT_IMAGE="$2" "${HERE}/up-relay.sh" "$1"
        """
        self._with_env(command, str(relay), BROKEN_IMAGE)
        self.say(f"started a new, empty relay {relay} whose repair always fails")

    def forge_certificates(self) -> None:
        """With the names of the relays, by an authority of the stranger's own."""
        self._with_env('LINKCHAT_CERTS_ROOT="${CERTS_ROOT}-forged" "${HERE}/certs.sh"')

    def start_impostor(self, relay: int) -> None:
        """A relay in all but its certificate, at the address of a dead one."""
        command = 'LINKCHAT_CERTS_ROOT="${CERTS_ROOT}-forged" "${HERE}/up-relay.sh" "$1"'
        self._with_env(command, str(relay))
        self.say(f"a stranger answers now in the place of relay {relay}")

    def exit_code(self, relay: int) -> int:
        """Waits until its program ends by itself."""
        return int(_run(["docker", "wait", relay_name(relay)]))

    def _with_env(self, command: str, *arguments: str, given: str = "") -> str:
        """Run a few lines of bash that need the names and addresses of `env.sh`."""
        lines = f'HERE="$1"; shift; source "${{HERE}}/env.sh"\n{command}'
        return _run([BASH, "-euc", lines, "bash", str(HERE), *arguments], given=given)

    def split(self, side: Sequence[int], other: Sequence[int], *, real: bool) -> None:
        """Bob and the relays of `side` on one side; alice and `other` on the other."""
        options = ["--network"] if real else []
        self.script("partition.sh", *options, *side, self.bob.container)
        how = "real, two Docker networks" if real else "simulated, by the fault file"
        self.say(f"split ({how}): bob {list(side)} | alice {list(other)}")

        def statuses() -> dict[int, Status | None]:
            # Asked from a relay of each side, because bob may be offline.
            return {**self.inspect(side[0], side), **self.inspect(other[0], other)}

        self.wait("the split", lambda: split_problem(statuses(), (side, other)))
        self.say("which relays each relay can talk to, as they report it:")
        for number, status in sorted(statuses().items()):
            if status is not None:
                self.say(f"  relay {number}: {sorted(_seen_by(status))}")

    def heal(self) -> None:
        self.script("heal.sh")
        self.say("healed")

    # -- bringing back what died ----------------------------------------------

    def start_relays(self, *numbers: int) -> None:
        self.script("up-relay.sh", *numbers)
        self.say(f"started new, empty relays: {_names(numbers)}")

    def restart_container(self, relay: int) -> None:
        """Faster than a new one. The relay is as empty: it keeps nothing on disk."""
        _run(["docker", "start", relay_name(relay)])

    def start_user(self, user: User) -> None:
        self.script("up-client.sh", user.index)

        def problem() -> str | None:
            try:
                user.call("/me")
            except OSError as error:
                return str(error)
            return None

        self.wait(f"{user.name} to come back", problem)
        self.say(f"{user.name} is back")

    # -- using it -------------------------------------------------------------

    def send(self, user: User, count: int, *, pause_s: float = 0) -> None:
        """`count` more messages from `user`. Returns when the client has taken them.

        Raises `ScenarioFailed` if it refuses one, and `OSError` if it does not answer.
        """
        for _ in range(count):
            self._numbers[user.name] += 1
            text = f"{user.name} {self._numbers[user.name]}"
            self._send_one(user, text)
            self.accepted.append(text)
            time.sleep(pause_s)

    def _send_one(self, user: User, text: str) -> None:
        """The first message needs the other's keys, which may not be published yet."""
        deadline = time.monotonic() + WAIT_S
        while True:
            try:
                user.send(text)
                return
            except urllib.error.HTTPError as error:
                if error.code not in (409, 503) or time.monotonic() > deadline:
                    raise ScenarioFailed(f"{user.name}: {error}") from error
                time.sleep(POLL_S)

    def burst(self, user: User, *, before: int = 10) -> Future[None]:
        """Send in the background. Returns once `before` messages have been taken.

        `result()` waits for the rest, and raises what `send` raised.
        """
        start = len(self.accepted)
        pool = ThreadPoolExecutor(1)
        sending = pool.submit(self.send, user, BURST, pause_s=0.1)
        pool.shutdown(wait=False)

        def problem() -> str | None:
            if sending.done():
                sending.result()
            return None if len(self.accepted) >= start + before else "too few"

        self.wait("the first messages", problem)
        return sending

    @contextmanager
    def writing(self, user: User) -> Iterator[None]:
        """`user` writes all the time that the block lasts."""
        stop = threading.Event()
        errors: list[Exception] = []

        def write() -> None:
            try:
                while not stop.is_set():
                    self.send(user, 1, pause_s=0.1)
            except Exception as error:
                errors.append(error)

        thread = threading.Thread(target=write, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
        if errors:
            raise errors[0]

    # -- waiting and checking -------------------------------------------------

    def wait(
        self, what: str, problem: Callable[[], str | None], *, limit_s: float = WAIT_S
    ) -> None:
        """Until there is no problem. Fails with the last one after `limit_s`."""
        deadline = time.monotonic() + limit_s
        while (last := problem()) is not None:
            if time.monotonic() > deadline:
                raise ScenarioFailed(f"waited {limit_s:.0f} s for {what}: {last}")
            time.sleep(POLL_S)

    def wait_sent(self, user: User, *, limit_s: float = WAIT_S) -> None:
        """Until three relays have confirmed every message of `user`."""

        def problem() -> str | None:
            waiting = self.texts(user, "pending")
            return f"still pending: {_some(waiting)}" if waiting else None

        started = time.monotonic()
        self.wait(f"{user.name}'s messages to be sent", problem, limit_s=limit_s)
        seconds = time.monotonic() - started
        self.say(f"every message of {user.name} is `sent`, after {seconds:.1f} s")

    def texts(self, user: User, state: str) -> list[str]:
        return [message.text for message in user.history() if message.state == state]

    def wait_delivered(self, *, limit_s: float = WAIT_S) -> None:
        self.wait("both to have everything", self._history_problem, limit_s=limit_s)

    def _history_problem(self) -> str | None:
        return history_problem(self.alice.history(), self.bob.history(), self.accepted)

    def inspect(
        self, seen_from: User | int, relays: Iterable[int]
    ) -> dict[int, Status | None]:
        """What those relays answer to a client or another relay. None: no answer."""
        relays = tuple(relays)
        names = [relay_name(number) for number in relays]
        program = ["python", "-m", "linkchat.native", "inspect", "--json", *names]
        # Exit code 1 only says that a relay did not answer.
        container = (
            relay_name(seen_from) if isinstance(seen_from, int) else seen_from.container
        )
        lines = _run(["docker", "exec", container, *program], allowed=(0, 1))
        answers = [json.loads(line) for line in lines.splitlines() if line[:1] == "{"]
        status = {relay_number(a["name"]): a.get("status") for a in answers}
        # Every one that was asked, or the checks would pass over a relay left out.
        return {number: status.get(number) for number in relays}

    def wait_relays(
        self,
        problem: Callable[[Mapping[int, Status | None]], str | None],
        relays: Iterable[int] = RELAYS,
    ) -> None:
        relays = tuple(relays)
        self.wait("the relays", lambda: problem(self.inspect(self.alice, relays)))

    def wait_repaired(self, alive: Sequence[int], count: int) -> None:
        """Until the relays have put `count` messages where they belong, by themselves.

        `alive` are the only ones up, and bob must be offline, or nothing would stay.
        """
        holders = [relay for relay in self.alice.preference() if relay in alive][:3]

        def problem(statuses: Mapping[int, Status | None]) -> str | None:
            return (
                split_problem(statuses, [alive])
                or copies_problem(statuses, holders, count)
                or convergence_problem(statuses)
            )

        started = time.monotonic()
        self.wait_relays(problem, alive)
        self.say(
            f"repaired in {time.monotonic() - started:.1f} s: relays {holders} have the "
            f"{count} messages, and every relay knows it"
        )

    def finish(self) -> None:
        """All must be up. Everything delivered once, and no relay left with anything."""
        started = time.monotonic()
        self.wait_delivered()
        self.say(f"all delivered after {time.monotonic() - started:.1f} s")
        self.wait_relays(leftover_problem)
        # Again: a copy that a relay still had could have been shown a second time.
        if problem := self._history_problem():
            raise ScenarioFailed(problem)
        self.say(
            f"both histories are equal: {len(self.alice.history())} messages, "
            "same order, none twice, none missing"
        )
        self.say("the seven relays are ready, see each other and hold nothing more")


def together(*actions: Callable[[], object]) -> None:
    """Run them at the same time, and fail if one fails."""
    errors: list[Exception] = []

    def run(action: Callable[[], object]) -> None:
        try:
            action()
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=run, args=(action,)) for action in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if errors:
        raise errors[0]


def _node(node: int | User) -> str:
    return node.container if isinstance(node, User) else str(node)


def _names(nodes: Iterable[int | User]) -> str:
    return ", ".join(n.name if isinstance(n, User) else f"relay {n}" for n in nodes)


def _run(command: list[str], *, allowed: Sequence[int] = (0,), given: str = "") -> str:
    """What it printed. `docker logs` prints on both outputs, so both are returned.

    `given` is what it reads.
    """
    try:
        done = subprocess.run(
            command,
            input=given,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=COMMAND_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as error:
        raise ScenarioFailed(f"{command[:3]} did not end") from error
    if done.returncode not in allowed:
        raise ScenarioFailed(f"{command[:3]} failed: {done.stdout.strip()}")
    return done.stdout
