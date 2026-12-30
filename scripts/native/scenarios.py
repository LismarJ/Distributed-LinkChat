"""The scenarios that `scenario.sh` runs. The first line of each says what it breaks.

Each gets a system that has just started, with alice and bob already talking, and ends
with `finish`, which checks that both have the same messages, in the same order, once.

The relays to kill are never chosen at random: they are the ones that keep the messages
under test. Killing any other two would prove nothing.
"""

from __future__ import annotations

import datetime
import json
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
    WAIT_S,
    ScenarioFailed,
    Testbed,
    User,
    relay_name,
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
    too_late = burst.done()
    burst.result()
    if too_late:
        raise ScenarioFailed("alice was not sending any more when the relays died")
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
    for _ in range(RESTART_TRIES):
        if not (missed_by := _restart(bed, relay)):
            break
        bed.say(f"too slow: relays {missed_by} called it unreachable meanwhile")
    else:
        raise ScenarioFailed("no restart was fast enough, so this would prove nothing")
    bed.say("no relay called it unreachable meanwhile")
    bed.start_user(bed.bob)
    bed.finish()


RESTART_TRIES = 3
"""A busy machine can take longer than the three seconds after which a relay is missed."""


def _restart(bed: Testbed, relay: int) -> list[int]:
    """Kill its program, start it again and check it. Returns the relays that missed it.

    Without bob the messages stay on the relays, so it must have them all again.
    """
    before = bed.inspect(bed.alice, [relay])[relay]
    killed_at = time.time()
    bed.kill_processes(relay)
    bed.restart_container(relay)
    bed.say(f"relay {relay} was away for {time.time() - killed_at:.1f} s at most")
    bed.wait_relays(view_problem)
    after = bed.inspect(bed.alice, [relay])[relay]
    if before is None or after is None:
        raise ScenarioFailed(f"relay {relay} does not answer")
    if before["epoch"] == after["epoch"]:
        raise ScenarioFailed("the epoch did not change: the relay never died")
    # Not compared with `before`: alice may have used a stand-in while it started.
    if after["records"] < 20:
        raise ScenarioFailed(f"relay {relay} has {after['records']} of the 20 messages")
    bed.say(
        f"all noticed its new epoch, and it has its {after['records']} messages again"
    )
    return bed.missed_by(relay, since=killed_at)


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
        bed.finish()


def _client_dies(bed: Testbed, user: User, *relays: int) -> None:
    """Alice's calls take a second, so that something is always half sent."""
    bed.write_faults([{"from": [bed.alice.container], "to": "*", "delay_s": 1}])
    burst = bed.burst(bed.alice)
    waiting = len(bed.texts(bed.alice, "pending"))
    if not waiting:
        raise ScenarioFailed("nothing was half sent, so this would prove nothing")
    bed.kill_nodes(user, *relays)
    error = burst.exception()
    # Only the client that was killed may stop answering.
    if error and not (user is bed.alice and isinstance(error, OSError)):
        raise error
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
    """Two relays die, the other five split, and bob comes back where his mail is not."""
    order = bed.alice.preference()
    # With the first two dead, his messages belong on the next three, and never on the
    # last two. So he gets none, however soon the relays repair.
    dead, other, side = order[:2], order[2:5], order[5:]
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 10)
    bed.wait_sent(bed.alice)
    bed.kill_nodes(*dead)
    bed.split(side, other, real=False)
    bed.start_user(bed.bob)

    def silent() -> str | None:
        # The split was checked without him. Cut off from all, he would get nothing too.
        answers = bed.inspect(bed.bob, side).items()
        unheard = [number for number, status in answers if status is None]
        return f"bob cannot reach relays {unheard}" if unheard else None

    bed.wait("bob to reach his side", silent)
    _write_on_both_sides(bed, bob_can_send=False)
    early = len(bed.texts(bed.bob, "received")) - 1  # he has the greeting
    if early:
        raise ScenarioFailed(
            f"bob already had {early} messages of alice, so this would prove nothing"
        )
    bed.say("two relays dead, a split, and 15 messages of alice still wait for bob")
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


def heal_and_reconcile(bed: Testbed) -> None:
    """Alice writes on a side with one of the three right relays, and it heals."""
    near, *far = bed.alice.primaries()
    side = [*far, next(relay for relay in RELAYS if relay not in (near, *far))]
    other = [relay for relay in RELAYS if relay not in side]
    bed.split(side, other, real=True)
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 20)
    bed.wait_sent(bed.alice)
    bed.say(f"relays {far} should have them too, and are on the other side")
    bed.heal()
    bed.wait_repaired(RELAYS, 20)
    bed.start_user(bed.bob)
    bed.finish()


# -- repair -------------------------------------------------------------------------


def two_and_then_two(bed: Testbed) -> None:
    """Two relays die, the others repair, and two of those die too. Bob is offline."""
    first, second, third = bed.alice.primaries()
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 20)
    bed.wait_sent(bed.alice)
    bed.kill_nodes(first, second)
    alive = [relay for relay in RELAYS if relay not in (first, second)]
    bed.wait_repaired(alive, 20)
    fourth = next(r for r in bed.alice.preference() if r not in (first, second, third))
    bed.kill_nodes(third, fourth)
    bed.say("the three relays that took the messages from alice are dead")
    bed.start_user(bed.bob)
    bed.wait_delivered()
    bed.say("bob has everything, from copies that only the repair made")
    bed.start_relays(first, second, third, fourth)
    bed.finish()


def task_failure(bed: Testbed) -> None:
    """The repair of a relay fails again and again, while another relay dies."""
    broken, dead, _ = bed.alice.primaries()
    bed.kill_nodes(bed.bob, broken)
    bed.start_relay_with_broken_repair(broken)
    bed.wait_relays(view_problem)
    bed.send(bed.alice, 20)
    bed.wait_sent(bed.alice)
    bed.kill_nodes(dead)
    if (code := bed.exit_code(broken)) != 1:
        raise ScenarioFailed(f"relay {broken} ended with code {code}, and not 1")
    failures = len(bed.events(broken, "loop.failed"))
    bed.say(f"relay {broken} gave up by itself, after {failures} failures in its log")
    bed.wait_repaired([relay for relay in RELAYS if relay not in (broken, dead)], 20)
    bed.start_user(bed.bob)
    bed.wait_delivered()
    bed.start_relays(broken, dead)
    bed.finish()


def churn_same_names(bed: Testbed) -> None:
    """Every relay is killed and replaced by an empty one, while alice writes."""
    order = bed.alice.preference()
    bed.kill_nodes(bed.bob)
    before = len(bed.accepted)
    for places in CHURN:
        dying = [order[place] for place in places]
        with bed.writing(bed.alice):
            time.sleep(1)
            bed.kill_nodes(*dying)
            time.sleep(NOTICED_S)
            bed.start_relays(*dying)
            time.sleep(1)
        bed.wait_sent(bed.alice)
        # One failure is over only when its copies are back (freeze, section 6.3).
        bed.wait_repaired(RELAYS, len(bed.accepted) - before)
    bed.say("no relay has lived since the start, and bob has not been here at all")
    bed.start_user(bed.bob)
    bed.finish()


CHURN = ((0,), (1, 2), (3,), (4, 5), (6,), (0, 1), (2, 3))
"""Which die together in each round, by their place in the order of bob's mailbox."""

NOTICED_S = 5.0
"""Longer than a dead relay takes to be missed by all."""


# -- bad networks and strangers ------------------------------------------------------


def slow_and_lossy(bed: Testbed) -> None:
    """Every call takes 0.2 s more, and one in five is lost, or its answer is."""
    bed.write_faults([{"from": "*", "to": "*", "delay_s": 0.2, "lose": 0.2}])
    bed.say("every call between any two programs is now slow and may be lost")
    before = bed.outcomes().total()
    each = 20
    bed.send(bed.alice, each)
    bed.send(bed.bob, each)
    # Every call lost costs five seconds, and a message may lose several.
    bed.wait_sent(bed.alice, limit_s=3 * WAIT_S)
    bed.wait_sent(bed.bob, limit_s=3 * WAIT_S)
    bed.wait_delivered()
    # A lost answer makes the client offer one more copy. Without faults it never does.
    offered, needed = bed.outcomes().total() - before, 3 * 2 * each
    if offered <= needed:
        raise ScenarioFailed("no answer was lost, so this would prove nothing")
    bed.say(
        f"the relays were given {offered} copies, and {needed} would have been enough"
    )
    bed.say("each has what the other wrote, and the network is still bad")
    bed.heal()
    bed.finish()


def duplicate_and_replay(bed: Testbed) -> None:
    """Every call arrives twice, and a stranger stores old messages again."""
    bed.write_faults([{"from": "*", "to": "*", "duplicate": 1}])
    bed.kill_nodes(bed.bob)
    started = time.time()
    bed.send(bed.alice, 20)
    bed.wait_sent(bed.alice)
    if not (twice := bed.outcomes(since=started)["already_present"]):
        raise ScenarioFailed("no call arrived twice, so this would prove nothing")
    bed.say(f"the relays were given {twice} copies that they had")
    users = (bed.alice.user_id, bed.bob.user_id)
    old = bed.stranger("copy", *users)
    bed.say(f"a stranger copied {len(old.splitlines())} messages, still encrypted")
    bed.start_user(bed.bob)
    bed.finish()

    taken = int(bed.stranger("replay", *users, given=old))
    bed.say(f"the stranger stored them again: the relays took {taken} copies")
    if not taken:
        raise ScenarioFailed("the relays took none, so this would prove nothing")
    bed.heal()
    bed.finish()


def mailbox_spam(bed: Testbed) -> None:
    """A stranger fills bob's mailbox with junk, on every relay."""
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 5)
    bed.wait_sent(bed.alice)
    filled_at = time.monotonic()
    taken = int(
        bed.stranger("fill", bed.alice.user_id, bed.bob.user_id, MAILBOX_RECORDS, JUNK_S)
    )
    bed.say(f"a stranger stored {taken} pieces of junk, which live {JUNK_S} s")
    bed.send(bed.alice, 10)
    time.sleep(SETTLE_S)
    bed.start_user(bed.bob)
    bed.wait("the 5 that were there before", lambda: _has_only(bed, 5))
    waiting = len(bed.texts(bed.alice, "pending"))
    if not waiting:
        raise ScenarioFailed("the junk stopped nothing, so this would prove nothing")
    bed.say(
        f"bob read the 5 that came before the junk. {waiting} wait, and alice sees it"
    )
    bed.wait_delivered(limit_s=2 * WAIT_S)
    bed.say(f"all delivered {time.monotonic() - filled_at:.0f} s after the junk came")
    bed.finish()


def unauthorized(bed: Testbed) -> None:
    """A stranger calls as a relay, and then answers in the place of a dead one."""
    bed.forge_certificates()
    relay = bed.alice.primaries()[0]
    bed.kill_nodes(bed.bob)
    bed.send(bed.alice, 5)
    bed.wait_sent(bed.alice)
    answers = json.loads(bed.stranger("pass-for", relay_name(relay)))
    bed.say(f"it said that it was relay {relay}: {answers}")
    # Two calls to six relays each way. The forged one does not even open a connection.
    if answers != {"no certificate: Unauthenticated": 12, "forged: RelayUnreachable": 12}:
        raise ScenarioFailed("a relay let it in, or refused for another reason")

    bed.kill_nodes(relay)
    bed.start_impostor(relay)
    bed.wait(
        "the impostor",
        lambda: None if bed.inspect(relay, [relay])[relay] else "it does not run",
    )
    time.sleep(NOTICED_S)
    bed.send(bed.alice, 10)
    bed.wait_sent(bed.alice)
    if bed.inspect(bed.alice, [relay])[relay] is not None:
        raise ScenarioFailed("alice's client believes the impostor")
    if taken := bed.events(relay, "store"):
        raise ScenarioFailed(f"the impostor was given {len(taken)} messages")
    seen = bed.inspect(relay, [relay])[relay]
    if not seen or seen["records"]:
        raise ScenarioFailed("the impostor should run, and hold nothing")
    bed.say("the impostor runs, and nobody gave it a message or took one from it")

    bed.kill_nodes(relay)
    bed.start_relays(relay)
    bed.start_user(bed.bob)
    bed.finish()


MAILBOX_RECORDS = 1000
"""The most that a relay takes for one mailbox: `core/mailbox.py`."""

JUNK_S = 45
"""Real junk could live for seven days (KNOWN-ISSUES, K15)."""


def _has_only(bed: Testbed, count: int) -> str | None:
    """Bob has at least the first `count` messages of alice after the greeting."""
    received = len(bed.texts(bed.bob, "received"))
    return None if received >= 1 + count else f"bob has {received}"


# -- many messages ------------------------------------------------------------------


def long_backlog(bed: Testbed) -> None:
    """1 000 messages wait for bob, and he comes back with two of their relays dead."""
    bed.kill_nodes(bed.bob)
    _send_many(bed, MAILBOX_RECORDS)
    bed.wait_sent(bed.alice)
    dead = bed.alice.primaries()[:2]
    bed.kill_nodes(*dead)
    bed.start_user(bed.bob)
    started = time.monotonic()
    bed.wait_delivered(limit_s=2 * WAIT_S)
    bed.say(f"bob collected them in {time.monotonic() - started:.1f} s")
    bed.start_relays(*dead)
    bed.finish()


def overload(bed: Testbed) -> None:
    """Alice writes more than all the relays together may keep for bob."""
    bed.kill_nodes(bed.bob)
    _send_many(bed, TOO_MANY)
    time.sleep(SETTLE_S)
    waiting = len(bed.texts(bed.alice, "pending"))
    if not waiting:
        raise ScenarioFailed("everything fitted, so this would prove nothing")
    bed.say(f"{waiting} messages do not fit, and alice sees them as `pending`")
    watched_from = time.time()
    time.sleep(WATCH_S)
    refused = bed.outcomes(since=watched_from)["full"]
    each = refused / waiting / len(RELAYS)
    bed.say(f"in {WATCH_S} s, alice tried each of them {each:.1f} times")
    if not refused or each > MOST_TRIES:
        raise ScenarioFailed(f"alice should try from time to time, at most {MOST_TRIES}")
    bed.start_user(bed.bob)
    bed.wait_delivered(limit_s=3 * WAIT_S)
    bed.finish()


TOO_MANY = 3 * MAILBOX_RECORDS + 100
"""The first 1 000 fill three relays, and the next 1 000 fill three more. The seventh
takes one copy of each of another 1 000, and the repair makes the copies that lack."""

WATCH_S = 20
MOST_TRIES = 5
"""The wait between two attempts doubles, up to 30 s. Without it there would be dozens."""


def _send_many(bed: Testbed, count: int) -> None:
    started = time.monotonic()
    bed.send(bed.alice, count)
    bed.say(f"alice wrote {count} messages in {time.monotonic() - started:.0f} s")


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
        heal_and_reconcile,
        two_and_then_two,
        task_failure,
        churn_same_names,
        slow_and_lossy,
        duplicate_and_replay,
        mailbox_spam,
        unauthorized,
        long_backlog,
        overload,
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
    """The commit under test, and whether the files are different from it.

    The logs of runs do not count: this run has just made one.
    """

    def git(*arguments: str) -> str:
        done = subprocess.run(
            ["git", *arguments], cwd=ROOT, capture_output=True, text=True
        )
        return done.stdout.strip()

    but_logs = f":(exclude){RUNS.relative_to(ROOT).as_posix()}"
    dirty = git("status", "--porcelain", "--", ".", but_logs)
    changed = " with uncommitted changes" if dirty else ""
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
    results = [(name, run(name, log)) for name in names]  # a name may come twice

    log.line()
    for name, passed in results:
        log.line(f"{'PASS' if passed else 'FAIL'} {name}")
    passes = sum(passed for _, passed in results)
    log.line(f"{passes} of {len(results)} passed")
    print(f"log: {log.path.relative_to(ROOT)}")
    return 0 if passes == len(results) else 1


if __name__ == "__main__":
    # So that whatever ends it, what it started is removed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
