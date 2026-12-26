"""The scenarios that `scenario.sh` runs. The first line of each says what it breaks.

Each gets a system that has just started, with alice and bob already talking, and ends
with `finish`, which checks that both have the same messages, in the same order, once.

The relays to kill are never chosen at random: they are the ones that keep the messages
under test. Killing any other two would prove nothing.
"""

from __future__ import annotations

import datetime
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from testbed import (
    PREFIX,
    RELAYS,
    ScenarioFailed,
    Testbed,
    User,
    convergence_problem,
    view_problem,
)

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "docs" / "experiments" / "runs"

SETTLE_S = 5.0
"""How long to watch that something does not happen."""

Scenario = Callable[[Testbed], None]


def baseline(bed: Testbed) -> None:
    """Nothing breaks."""
    bed.send(bed.alice, 10)
    bed.send(bed.bob, 10)
    bed.finish()


# -- two failures at once -----------------------------------------------------------


def two_nodes(bed: Testbed) -> None:
    """Two relay containers die together while alice sends and bob is offline."""
    _two_failures(bed, lambda one, two: bed.kill_nodes(one, two))


def two_processes(bed: Testbed) -> None:
    """Two relay programs die together while alice sends and bob is offline."""
    _two_failures(bed, lambda one, two: bed.kill_processes(one, two))


def one_of_each(bed: Testbed) -> None:
    """A relay container and a relay program die together, in the same conditions."""
    _two_failures(bed, bed.kill_one_of_each)


def _two_failures(bed: Testbed, kill: Callable[[int, int], None]) -> None:
    """Bob is offline, so that the relays are the only ones with his messages."""
    first, second, third = bed.alice.primaries()
    bed.say(f"alice's messages go to relays {first}, {second} and {third}")
    bed.kill_nodes(bed.bob)
    burst = bed.burst(bed.alice)
    kill(first, second)
    burst.join()
    bed.wait_sent(bed.alice)
    bed.start_user(bed.bob)
    bed.wait_delivered()
    bed.say("bob has everything, with two relays still dead")
    bed.start_relays(first, second)
    bed.finish()


def send_while_down(bed: Testbed) -> None:
    """Two relays are dead, and then both users write."""
    dead = bed.alice.primaries()[:2]
    bed.kill_nodes(*dead)
    bed.send(bed.alice, 10)
    bed.send(bed.bob, 10)
    bed.wait_sent(bed.alice)
    bed.wait_sent(bed.bob)
    bed.wait_delivered()
    bed.say("each has what the other wrote, with two relays still dead")
    bed.start_relays(*dead)
    bed.finish()


def restart_fast(bed: Testbed) -> None:
    """A relay program dies and is back, empty, before the others can miss it."""
    relay = bed.alice.primaries()[0]
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 20)
    bed.wait_sent(bed.alice)
    before = bed.inspect(bed.alice, [relay])[relay]
    killed_at = time.time()
    bed.kill_processes(relay)
    bed.restart_container(relay)
    bed.say(f"relay {relay} was away for {time.time() - killed_at:.1f} s at most")
    # Without bob the messages stay on the relays, so they cannot be at zero yet.
    bed.wait_relays(view_problem)
    after = bed.inspect(bed.alice, [relay])[relay]
    if before is None or after is None:
        raise ScenarioFailed(f"relay {relay} does not answer")
    if before["epoch"] == after["epoch"]:
        raise ScenarioFailed("the epoch did not change: the relay never died")
    if after["records"] != before["records"]:
        raise ScenarioFailed(
            f"relay {relay} held {before['records']} messages, now {after['records']}"
        )
    # On a slow machine some may miss it. It must work then too, but it is another test.
    missed_by = bed.missed_by(relay, since=killed_at)
    bed.say(f"relays that called it unreachable meanwhile: {missed_by or 'none'}")
    bed.say(
        f"all noticed its new epoch, and it has its {after['records']} messages again"
    )
    bed.start_user(bed.bob)
    bed.finish()


def wipe_all_relays(bed: Testbed) -> None:
    """The seven relays die together and come back empty."""
    bed.send(bed.alice, 10)
    bed.send(bed.bob, 10)
    bed.wait_delivered()
    bed.kill_nodes(*RELAYS)
    bed.send(bed.alice, 5)
    bed.say("alice wrote 5 more with no relay alive")
    bed.start_relays(*RELAYS)
    bed.finish()


# -- the clients --------------------------------------------------------------------


def recipient_offline(bed: Testbed) -> None:
    """Bob is offline while alice writes."""
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 20)
    bed.wait_sent(bed.alice)
    bed.start_user(bed.bob)
    bed.finish()


def client_mid_send(bed: Testbed) -> None:
    """Alice's client dies with messages half sent."""
    _client_dies(bed, bed.alice)
    bed.finish()


def relay_and_client(bed: Testbed) -> None:
    """A relay and a client die together during a burst: alice's client, then bob's."""
    for user in (bed.alice, bed.bob):
        relay = bed.alice.primaries()[0]
        _client_dies(bed, user, relay)
        bed.start_relays(relay)
        bed.wait_delivered()
        bed.wait_relays(convergence_problem)
    bed.finish()


def _client_dies(bed: Testbed, user: User, *relays: int) -> None:
    """Alice's calls take a second, so that something is always half sent."""
    bed.write_faults([{"from": [bed.alice.container], "to": "*", "delay_s": 1}])
    burst = bed.burst(bed.alice)
    waiting = len(bed.texts(bed.alice, "pending"))
    if not waiting:
        raise ScenarioFailed("nothing was half sent, so this would prove nothing")
    bed.kill_nodes(user, *relays)
    burst.join()
    bed.say(f"{waiting} messages of alice were `pending` just before")
    bed.heal()
    bed.start_user(user)


# -- partitions ---------------------------------------------------------------------


def minority_partition(bed: Testbed) -> None:
    """Bob is left with two relays, and alice with five."""
    side, other = RELAYS[:2], RELAYS[2:]
    bed.split(side, other, real=False)
    _write_on_both_sides(bed, bob_can_send=False)
    bed.heal()
    bed.finish()


def symmetric_partition(bed: Testbed) -> None:
    """Bob is left with three relays, and alice with four, on two real networks."""
    side, other = RELAYS[:3], RELAYS[3:]
    bed.split(side, other, real=True)
    _write_on_both_sides(bed, bob_can_send=True)
    bed.heal()
    bed.finish()


def two_down_then_split(bed: Testbed) -> None:
    """Two relays die, and then the other five split: two for bob, three for alice."""
    dead = bed.alice.primaries()[:2]
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 10)
    bed.wait_sent(bed.alice)
    bed.kill_nodes(*dead)
    bed.start_user(bed.bob)
    alive = [relay for relay in RELAYS if relay not in dead]
    bed.split(alive[:2], alive[2:], real=False)
    _write_on_both_sides(bed, bob_can_send=False)
    bed.heal()
    bed.wait_delivered()
    bed.say("everything crossed, with two relays still dead")
    bed.start_relays(*dead)
    bed.finish()


def _write_on_both_sides(bed: Testbed, *, bob_can_send: bool) -> None:
    received = {
        user.name: len(bed.texts(user, "received")) for user in (bed.alice, bed.bob)
    }
    bed.send(bed.alice, 5)
    bed.send(bed.bob, 5)
    bed.wait_sent(bed.alice)
    if bob_can_send:
        bed.wait_sent(bed.bob)
    time.sleep(SETTLE_S)
    if not bob_can_send:
        if (waiting := len(bed.texts(bed.bob, "pending"))) != 5:
            raise ScenarioFailed(f"bob has {waiting} messages `pending`, and not 5")
        bed.say("the 5 messages of bob are `pending`: two relays are not enough")
    for user in (bed.alice, bed.bob):
        if len(bed.texts(user, "received")) != received[user.name]:
            raise ScenarioFailed(f"{user.name} received something through the split")
    bed.say("nothing crossed")


SCENARIOS: dict[str, Scenario] = {
    function.__name__.replace("_", "-"): function
    for function in (
        baseline,
        two_nodes,
        two_processes,
        one_of_each,
        send_while_down,
        restart_fast,
        wipe_all_relays,
        recipient_offline,
        client_mid_send,
        relay_and_client,
        minority_partition,
        symmetric_partition,
        two_down_then_split,
    )
}


# ---------------------------------------------------------------------------
# Running them
# ---------------------------------------------------------------------------


class Log:
    """Prints each line and keeps it in the file of this run."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("w", encoding="utf-8", newline="\n")
        self._started = time.monotonic()

    def restart_clock(self) -> None:
        self._started = time.monotonic()

    def line(self, text: str = "") -> None:
        print(text, flush=True)
        self.only_file(text)

    def step(self, text: str) -> None:
        self.line(f"  {time.monotonic() - self._started:6.1f} s  {text}")

    def only_file(self, text: str) -> None:
        self._file.write(text + "\n")
        self._file.flush()


def run(name: str, log: Log) -> bool:
    scenario = SCENARIOS[name]
    log.line(f"\n=== {name}: {(scenario.__doc__ or '').strip()}")
    log.restart_clock()
    bed = Testbed(log.step)
    try:
        bed.start()
        scenario(bed)
    # OSError: a client that should be there does not answer.
    except (ScenarioFailed, OSError) as error:
        log.step(f"PROBLEM: {error}")
        log.only_file(bed.logs())
        log.line(f"FAIL {name}")
        return False
    finally:
        bed.remove()
    log.line(f"PASS {name}")
    return True


def _version() -> str:
    """The commit under test, and whether the files are different from it."""

    def git(*arguments: str) -> str:
        done = subprocess.run(
            ["git", *arguments], cwd=ROOT, capture_output=True, text=True
        )
        return done.stdout.strip()

    changed = " with uncommitted changes" if git("status", "--porcelain") else ""
    return f"commit {git('rev-parse', '--short', 'HEAD')}{changed}"


def main(arguments: list[str]) -> int:
    names = list(SCENARIOS) if arguments == ["all"] else arguments
    unknown = [name for name in names if name not in SCENARIOS]
    if not names or unknown:
        if unknown:
            print(f"no scenario is called {', '.join(unknown)}\n", file=sys.stderr)
        print("usage: scenario.sh <name> [name...] | all\n")
        for name, scenario in SCENARIOS.items():
            print(f"  {name:<20} {(scenario.__doc__ or '').strip()}")
        return 64 if unknown else 0

    if os.environ.get("LINKCHAT_PREFIX") != PREFIX:
        # The scripts would act on the system that `up.sh` started, and end it.
        print("run it with scripts/native/scenario.sh", file=sys.stderr)
        return 64

    now = datetime.datetime.now(datetime.UTC)
    what = "all" if arguments == ["all"] else "-".join(names)[:60]
    log = Log(RUNS / f"{now:%Y-%m-%d-%H%M%S}-native-{what}.log")
    log.line(f"{now:%Y-%m-%d %H:%M:%S} UTC, {_version()}")
    results = {name: run(name, log) for name in names}

    log.line()
    for name, passed in results.items():
        log.line(f"{'PASS' if passed else 'FAIL'} {name}")
    log.line(f"{sum(results.values())} of {len(results)} passed")
    print(f"log: {log.path.relative_to(ROOT)}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    # So that whatever ends it, what it started is removed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
