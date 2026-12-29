"""Behaviour of repair: the refill of a relay that starts, and the rounds after that.

The rounds run between the real relays of the fake network. What each one decides is
tested alone in `test_repair_plan.py`.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence

import pytest

from linkchat.core.clock import SystemClock
from linkchat.core.constants import (
    CHUNK_BUNDLES,
    CHUNK_RECORDS,
    CLOCK_GRACE_S,
    DIGEST_BATCH,
    MAX_LISTED_IDS,
    MESSAGE_TTL_S,
)
from linkchat.core.crypto.bundle import encode_bundle
from linkchat.core.crypto.identity import user_id_of
from linkchat.core.crypto.suite import new_x3dh_state
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import (
    DigestAnswer,
    DigestQuery,
    PeerReply,
    Record,
    RelayBusy,
    RelayPeers,
)
from linkchat.core.repair import Repair, RoundReport, resync
from linkchat.core.ring import preference_list, primaries
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import MailboxId, RelayName, UserId
from linkchat.native.contracts import Op

from .conftest import make_record
from .fakes.clock import FakeClock
from .fakes.transport import FakeCluster

# -- R6: sync on restart ----------------------------------------------------

R6_MAILBOX = "mb-r6"


async def test_resync_refills_a_restarted_relay_from_peers():
    cluster = FakeCluster()
    prim = primaries(MailboxId(R6_MAILBOX), DEFAULT_RELAY_NAMES)
    record = make_record(mailbox=R6_MAILBOX, body=b"durable")
    for p in prim:
        await cluster.directory().gateway(p).store(record)

    cluster.restart(prim[0])  # empty, SYNCING
    assert not cluster.stores[prim[0]].has(MailboxId(R6_MAILBOX), record.envelope_id)

    await resync(prim[0], cluster.stores[prim[0]], cluster.peers(prim[0]))

    assert cluster.stores[prim[0]].has(MailboxId(R6_MAILBOX), record.envelope_id)


async def test_resync_survives_a_down_peer():
    cluster = FakeCluster()
    prim = primaries(MailboxId(R6_MAILBOX), DEFAULT_RELAY_NAMES)
    record = make_record(mailbox=R6_MAILBOX, body=b"from-the-survivor")
    for p in prim:
        await cluster.directory().gateway(p).store(record)

    cluster.restart(prim[0])
    cluster.kill(prim[1])  # one holder down; prim[2] still answers

    await resync(prim[0], cluster.stores[prim[0]], cluster.peers(prim[0]))

    assert cluster.stores[prim[0]].has(MailboxId(R6_MAILBOX), record.envelope_id)


async def test_resync_gives_up_on_a_peer_that_hangs_and_keeps_the_rest():
    cluster = FakeCluster(SystemClock())
    mailbox = MailboxId(R6_MAILBOX)
    first, holder, hung = primaries(mailbox, DEFAULT_RELAY_NAMES)
    record = make_record(mailbox=mailbox, expires_at=time.time() + 600)
    cluster.stores[holder].absorb([record])
    cluster.faults.latency[hung] = 60

    async with asyncio.timeout(2):
        await resync(first, cluster.stores[first], cluster.peers(first), deadline_s=0.05)

    assert cluster.stores[first].has(mailbox, record.envelope_id)


# -- one round between two relays -------------------------------------------

MAILBOX = MailboxId("ab" * 32)
FIRST, SECOND, THIRD, FOURTH, *_ = preference_list(MAILBOX, DEFAULT_RELAY_NAMES)
OTHERS = frozenset(DEFAULT_RELAY_NAMES)


def records(count: int, mailbox: str = MAILBOX) -> list[Record]:
    return [make_record(mailbox=mailbox, body=b"%d" % n) for n in range(count)]


def ids(cluster: FakeCluster, relay: RelayName, mailbox: MailboxId = MAILBOX) -> set[str]:
    return set(cluster.stores[relay].ids(mailbox))


def holders(cluster: FakeCluster, record: Record) -> set[RelayName]:
    return {
        name
        for name, store in cluster.stores.items()
        if store.has(record.mailbox_id, record.envelope_id)
    }


def with_room_for(cluster: FakeCluster, relay: RelayName, records: int) -> None:
    store = MailboxStore(
        relay, DEFAULT_RELAY_NAMES, cluster.clock, max_records_total=records
    )
    cluster.give_store(relay, store)


def repair_of(
    cluster: FakeCluster, relay: RelayName, peers: RelayPeers | None = None
) -> Repair:
    return Repair(
        relay, DEFAULT_RELAY_NAMES, cluster.stores[relay], peers or cluster.peers(relay)
    )


async def one_round(
    cluster: FakeCluster, relay: RelayName, peer: RelayName
) -> RoundReport:
    return await repair_of(cluster, relay).round(peer, OTHERS - {relay})


async def test_a_round_copies_both_ways() -> None:
    cluster = FakeCluster()
    mine, both, theirs = records(3)
    cluster.stores[FIRST].absorb([mine, both])
    cluster.stores[SECOND].absorb([both, theirs])

    report = await one_round(cluster, FIRST, SECOND)

    everything = {r.envelope_id for r in (mine, both, theirs)}
    assert ids(cluster, FIRST) == ids(cluster, SECOND) == everything
    assert report == RoundReport(compared=1, differing=1, given=1, taken=1)


async def test_two_relays_that_agree_exchange_only_the_summary() -> None:
    cluster = FakeCluster()
    for relay in (FIRST, SECOND):
        cluster.stores[relay].absorb(records(3))
    assert await one_round(cluster, FIRST, SECOND) == RoundReport(compared=1)


async def test_an_extra_copy_is_given_and_kept_and_takes_nothing_more() -> None:
    """The fourth relay stood in for another. Nobody deletes a copy (rule 2)."""
    cluster = FakeCluster()
    spare, theirs = records(2)
    cluster.stores[FOURTH].absorb([spare])
    cluster.stores[FIRST].absorb([theirs])

    await one_round(cluster, FOURTH, FIRST)

    assert ids(cluster, FIRST) == {spare.envelope_id, theirs.envelope_id}
    assert ids(cluster, FOURTH) == {spare.envelope_id}


async def test_nothing_is_offered_to_a_relay_that_should_not_hold_it() -> None:
    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(1))
    assert await one_round(cluster, FIRST, FOURTH) == RoundReport()
    assert ids(cluster, FOURTH) == set()


async def test_more_than_one_chunk_goes_each_way() -> None:
    cluster = FakeCluster()
    many = records(2 * (2 * CHUNK_RECORDS + 1))
    half = len(many) // 2
    cluster.stores[FIRST].absorb(many[:half])
    cluster.stores[SECOND].absorb(many[half:])

    report = await one_round(cluster, FIRST, SECOND)

    assert (report.given, report.taken) == (half, half)
    assert ids(cluster, FIRST) == ids(cluster, SECOND) == {r.envelope_id for r in many}


async def test_more_mailboxes_than_fit_in_one_question_are_all_compared() -> None:
    cluster = FakeCluster()
    boxes = [MailboxId(f"{n:064x}") for n in range(3 * DIGEST_BATCH)]
    theirs = [
        m for m in boxes if {FIRST, SECOND} <= set(primaries(m, DEFAULT_RELAY_NAMES))
    ]
    assert len(theirs) < DIGEST_BATCH
    many = [m for m in boxes if SECOND in primaries(m, DEFAULT_RELAY_NAMES)]
    assert len(many) > DIGEST_BATCH
    cluster.stores[FIRST].absorb([make_record(mailbox=m) for m in many])

    report = await one_round(cluster, FIRST, SECOND)

    assert (report.compared, report.given) == (len(many), len(many))


async def test_a_mailbox_that_did_not_fit_in_the_answer_is_asked_again() -> None:
    """Rule 11. The peer lists at most `MAX_LISTED_IDS` ids, so two mailboxes that
    hold more than half of that never fit in the same answer."""
    cluster = FakeCluster()
    boxes = [
        m
        for m in (MailboxId(f"{n:064x}") for n in range(200))
        if {FIRST, SECOND} <= set(primaries(m, DEFAULT_RELAY_NAMES))
    ][:3]
    for box in boxes:
        cluster.stores[SECOND].absorb(records(MAX_LISTED_IDS // 2 + 1, box))
        cluster.stores[FIRST].absorb([make_record(mailbox=box, body=b"only here")])

    report = await one_round(cluster, FIRST, SECOND)

    assert (report.compared, report.given) == (3, 3)
    for box in boxes:
        assert ids(cluster, FIRST, box) == ids(cluster, SECOND, box)


async def test_a_peer_that_compares_nothing_ends_the_round() -> None:
    """It breaks the contract, and asking it for ever would stop all repair."""

    class Silent:
        async def digest(
            self, peer: RelayName, query: DigestQuery
        ) -> PeerReply[DigestAnswer]:
            await asyncio.sleep(0)  # so that a repair that asks for ever can be stopped
            answer = DigestAnswer(frozenset(), {}, frozenset())
            return PeerReply(cluster.epochs[peer], answer)

    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(1))
    repair = repair_of(cluster, FIRST, Silent())  # type: ignore[arg-type]
    async with asyncio.timeout(1):
        report = await repair.round(SECOND, OTHERS - {FIRST})
    assert report == RoundReport(failed="ComparedNothing")


async def test_a_round_that_fails_says_why() -> None:
    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(1))

    class Busy:
        async def digest(self, peer: RelayName, query: DigestQuery) -> object:
            raise RelayBusy("too many calls at once")

    repair = repair_of(cluster, FIRST, Busy())  # type: ignore[arg-type]
    report = await repair.round(SECOND, OTHERS - {FIRST})
    assert report == RoundReport(failed="RelayBusy")


async def test_a_visit_that_fails_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Otherwise a relay that never repairs anything looks like one with nothing to do."""
    caplog.set_level(logging.INFO)
    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(1))  # with nothing held, a visit asks nothing
    await cluster.probe_until_settled()  # nor before it knows who can be reached
    cluster.kill(SECOND)
    await cluster.nodes[FIRST]._visit(SECOND)
    cluster.revive(SECOND)
    await cluster.nodes[FIRST]._visit(SECOND)

    failed, good = [r for r in caplog.records if r.message == "ae.round"]
    assert (failed.levelno, good.levelno) == (logging.WARNING, logging.INFO)
    assert failed.__dict__["fields"]["failed"] == "RelayUnreachable"
    assert "failed" not in good.__dict__["fields"]


async def test_a_record_read_during_the_round_is_not_given_back() -> None:
    """The recipient deleted it everywhere. Sending it would only bring it back."""
    cluster = FakeCluster()
    many = records(CHUNK_RECORDS + 1)
    cluster.stores[FIRST].absorb(many)
    real = cluster.peers(FIRST)

    class ReadMeanwhile:
        digest = real.digest

        read = False

        async def push(self, peer, batch):
            reply = await real.push(peer, batch)
            if not self.read:  # once: a later push must not bring anything back
                self.read = True
                for relay in (FIRST, SECOND):
                    cluster.stores[relay].ack(MAILBOX, [r.envelope_id for r in many])
            return reply

    repair = repair_of(cluster, FIRST, ReadMeanwhile())  # type: ignore[arg-type]
    await repair.round(SECOND, OTHERS - {FIRST})
    assert ids(cluster, SECOND) == set()


async def test_what_was_read_during_the_digest_is_not_asked_for() -> None:
    """The answer was made before the recipient deleted it, and still lists it."""
    cluster = FakeCluster()
    read, other = records(2)
    cluster.stores[FIRST].absorb([read])
    cluster.stores[SECOND].absorb([read, other])
    real = cluster.peers(FIRST)

    class ReadDuringDigest:
        push, fetch_ids = real.push, real.fetch_ids

        async def digest(
            self, peer: RelayName, query: DigestQuery
        ) -> PeerReply[DigestAnswer]:
            reply = await real.digest(peer, query)
            cluster.stores[FIRST].ack(MAILBOX, [read.envelope_id])
            return reply

    repair = repair_of(cluster, FIRST, ReadDuringDigest())  # type: ignore[arg-type]
    await repair.round(SECOND, OTHERS - {FIRST})

    assert ids(cluster, FIRST) == {other.envelope_id}


async def test_what_the_peer_already_had_is_not_counted_as_given() -> None:
    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(1))
    real = cluster.peers(FIRST)

    class ArrivedMeanwhile:
        digest, fetch_ids = real.digest, real.fetch_ids

        async def push(self, peer, batch):
            cluster.stores[SECOND].absorb(batch.records)
            return await real.push(peer, batch)

    repair = repair_of(cluster, FIRST, ArrivedMeanwhile())  # type: ignore[arg-type]
    report = await repair.round(SECOND, OTHERS - {FIRST})

    assert report.given == 0


@pytest.mark.parametrize("answered", range(4))
async def test_a_peer_that_goes_silent_ends_the_round_without_an_error(
    answered: int,
) -> None:
    """It dies after `answered` calls. What was copied stays, and the next round
    copies the rest."""
    cluster = FakeCluster()
    many = records(4 * CHUNK_RECORDS)
    cluster.stores[FIRST].absorb(many[: 2 * CHUNK_RECORDS])
    cluster.stores[SECOND].absorb(many[2 * CHUNK_RECORDS :])
    real, calls = cluster._transport, 0

    async def dying(caller: str, relay: RelayName, op: Op) -> None:
        nonlocal calls
        calls += 1
        if calls > answered:
            cluster.kill(SECOND)
        await real(caller, relay, op)

    cluster._transport = dying  # type: ignore[method-assign]
    report = await one_round(cluster, FIRST, SECOND)
    assert report.given == CHUNK_RECORDS * min(max(answered - 1, 0), 2)

    cluster._transport = real  # type: ignore[method-assign]
    cluster.revive(SECOND)
    await one_round(cluster, FIRST, SECOND)
    assert ids(cluster, FIRST) == ids(cluster, SECOND) == {r.envelope_id for r in many}


async def test_a_mailbox_that_was_not_compared_is_not_confirmed() -> None:
    """Rule 11: absent is not equal."""
    cluster = FakeCluster()
    one, two = records(1)[0], records(1, "cd" * 32)[0]
    both = {record.mailbox_id for record in (one, two)}
    cluster.stores[FIRST].absorb([one, two])

    class OneThenNothing:
        answered = False

        async def digest(
            self, peer: RelayName, query: DigestQuery
        ) -> PeerReply[DigestAnswer]:
            if self.answered:
                raise RelayBusy("no more")
            self.answered = True
            first = frozenset(list(query.mailboxes)[:1])
            return PeerReply(cluster.epochs[peer], DigestAnswer(first, {}, frozenset()))

    third = next(
        relay
        for relay in DEFAULT_RELAY_NAMES
        if all(relay in primaries(m, DEFAULT_RELAY_NAMES) for m in both)
        and relay != FIRST
    )
    repair = repair_of(cluster, FIRST, OneThenNothing())  # type: ignore[arg-type]
    await repair.round(third, frozenset(DEFAULT_RELAY_NAMES) - {FIRST})

    assert len(repair._book) == 1


async def test_what_is_no_longer_held_is_forgotten_at_the_next_round() -> None:
    """Or the memory would grow with every message that ever passed through."""
    cluster = FakeCluster()
    record = records(1)[0]
    cluster.stores[FIRST].absorb([record])
    repair = repair_of(cluster, FIRST)
    await repair.round(SECOND, OTHERS - {FIRST})
    assert len(repair._book) == 1

    cluster.stores[FIRST].ack(MAILBOX, [record.envelope_id])
    await repair.round(SECOND, OTHERS - {FIRST})

    assert len(repair._book) == 0


async def test_a_copy_that_a_full_relay_refused_is_not_a_confirmation() -> None:
    cluster = FakeCluster()
    with_room_for(cluster, SECOND, 0)
    cluster.stores[FIRST].absorb(records(1))
    repair = repair_of(cluster, FIRST)

    await repair.round(SECOND, OTHERS - {FIRST})

    assert len(repair._book) == 0


async def test_a_round_takes_what_is_missing_from_every_mailbox() -> None:
    cluster = FakeCluster()
    boxes = [
        m
        for m in (MailboxId(f"{n:064x}") for n in range(200))
        if {FIRST, SECOND} <= set(primaries(m, DEFAULT_RELAY_NAMES))
    ][:3]
    for box in boxes:
        ours, theirs = records(2, box)
        cluster.stores[FIRST].absorb([ours])
        cluster.stores[SECOND].absorb([ours, theirs])

    report = await one_round(cluster, FIRST, SECOND)

    assert report.taken == len(boxes)


async def test_a_visit_says_what_it_did(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    cluster = FakeCluster()
    same = next(
        m
        for m in (MailboxId(f"{n:064x}") for n in range(200))
        if {FIRST, SECOND} <= set(primaries(m, DEFAULT_RELAY_NAMES))
    )
    differing = records(5)
    cluster.stores[FIRST].absorb(differing[:2] + records(1, same))
    cluster.stores[SECOND].absorb(differing[2:] + records(1, same))
    await cluster.probe_until_settled()

    await cluster.nodes[FIRST]._visit(SECOND)

    lines = {
        r.message: r.__dict__["fields"] for r in caplog.records if r.message[:3] == "ae."
    }
    assert lines == {
        "ae.round": {"peer": SECOND, "compared": 2, "differing": 1, "taken": 3},
        "ae.push": {"peer": SECOND, "records": 2, "bundles": 0},
    }


async def test_a_bug_in_repair_reaches_the_loop() -> None:
    """Only what a relay may answer is swallowed. A bug must end the round, so that
    the loop counts it and gives up after enough of them."""
    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(1))

    class Broken:
        async def digest(self, peer: RelayName, query: DigestQuery) -> object:
            raise KeyError("a bug")

    repair = repair_of(cluster, FIRST, Broken())  # type: ignore[arg-type]
    with pytest.raises(KeyError):
        await repair.round(SECOND, OTHERS - {FIRST})


async def test_a_relay_that_is_full_refuses_and_the_copy_is_kept() -> None:
    cluster = FakeCluster()
    cluster.give_store(
        SECOND,
        MailboxStore(SECOND, DEFAULT_RELAY_NAMES, cluster.clock, max_records_total=1),
    )
    in_the_way, record = records(2)
    cluster.stores[SECOND].absorb([in_the_way])
    cluster.stores[FIRST].absorb([record])

    report = await one_round(cluster, FIRST, SECOND)

    assert report.given == 0
    assert record.envelope_id in ids(cluster, FIRST)
    assert record.envelope_id not in ids(cluster, SECOND)


async def test_the_limit_of_a_sender_does_not_apply_to_repair() -> None:
    """Rule 3. Each side of a split took other mail for the same mailbox."""
    cluster = FakeCluster()
    for relay in (FIRST, SECOND):
        cluster.give_store(
            relay,
            MailboxStore(
                relay, DEFAULT_RELAY_NAMES, cluster.clock, max_records_per_mailbox=5
            ),
        )
    many = records(10)
    for relay, half in ((FIRST, many[:5]), (SECOND, many[5:])):
        for record in half:
            cluster.stores[relay].store(record)

    await one_round(cluster, FIRST, SECOND)
    assert len(ids(cluster, FIRST)) == len(ids(cluster, SECOND)) == 10


async def test_a_record_one_relay_accepted_is_accepted_by_a_slower_clock() -> None:
    """The limit on `expires_at` is for clients. Between relays it would refuse a
    record that is already `sent`, because the clocks differ by a few minutes."""
    cluster = FakeCluster()
    latest = cluster.clock.now() + MESSAGE_TTL_S + CLOCK_GRACE_S
    record = make_record(mailbox=MAILBOX, expires_at=latest)
    await cluster.directory().gateway(SECOND).store(record)
    behind = FakeClock(cluster.clock.now() - 60)

    cluster.give_store(FIRST, MailboxStore(FIRST, DEFAULT_RELAY_NAMES, behind))
    assert (await one_round(cluster, SECOND, FIRST)).given == 1

    cluster.give_store(FIRST, MailboxStore(FIRST, DEFAULT_RELAY_NAMES, behind))
    outcome = await resync(FIRST, cluster.stores[FIRST], cluster.peers(FIRST))
    assert outcome.records == 1


# -- key bundles ------------------------------------------------------------


def bundles(count: int) -> dict[UserId, bytes]:
    states = [new_x3dh_state() for _ in range(count)]
    return {user_id_of(s.bundle.identity_key): encode_bundle(s.bundle) for s in states}


async def test_a_peer_gets_the_bundles_it_lacks_even_without_mail() -> None:
    cluster = FakeCluster()
    some = bundles(3)
    known = dict(list(some.items())[:1])
    cluster.stores[FIRST].absorb_bundles(some)
    cluster.stores[SECOND].absorb_bundles(known)

    report = await one_round(cluster, FIRST, SECOND)

    assert dict(cluster.prekeys[SECOND]) == some
    assert report == RoundReport(bundles=2)


async def test_more_bundles_than_fit_in_one_message_all_arrive() -> None:
    cluster = FakeCluster()
    some = bundles(CHUNK_BUNDLES + 1)
    cluster.stores[FIRST].absorb_bundles(some)
    await one_round(cluster, FIRST, SECOND)
    assert dict(cluster.prekeys[SECOND]) == some


# -- counting what is not safe yet ------------------------------------------


async def under_replicated(cluster: FakeCluster) -> dict[RelayName, int]:
    return {
        name: (await cluster.nodes[name].status()).under_replicated
        for name in cluster._running()
    }


async def test_every_record_counts_until_its_other_copies_are_confirmed() -> None:
    cluster = FakeCluster()
    record = make_record(mailbox=MAILBOX)
    for relay in (FIRST, SECOND, THIRD):
        await cluster.directory().gateway(relay).store(record)
    await cluster.probe_until_settled()
    assert (await under_replicated(cluster))[FIRST] == 1

    await cluster.repair()
    assert set((await under_replicated(cluster)).values()) == {0}

    cluster.kill(THIRD)
    await cluster.probe_until_settled()
    assert (await under_replicated(cluster))[FIRST] == 1
    await cluster.repair()
    assert set((await under_replicated(cluster)).values()) == {0}
    assert FOURTH in holders(cluster, record)


async def test_a_record_that_arrives_during_the_question_is_not_confirmed() -> None:
    """Rule 10: `equal` covers what the summary covered."""
    cluster = FakeCluster()
    before, meanwhile = records(2)
    for relay in (FIRST, SECOND, THIRD):
        cluster.stores[relay].absorb([before])
    real = cluster.peers(FIRST)

    class Slow:
        push, fetch_ids = real.push, real.fetch_ids

        async def digest(
            self, peer: RelayName, query: DigestQuery
        ) -> PeerReply[DigestAnswer]:
            reply = await real.digest(peer, query)
            cluster.stores[FIRST].absorb([meanwhile])
            return reply

    repair = repair_of(cluster, FIRST, Slow())  # type: ignore[arg-type]
    for peer in (SECOND, THIRD):
        await repair.round(peer, OTHERS - {FIRST})
    # The second round did cover it, so only the first target has not confirmed it.
    assert repair.under_replicated(OTHERS - {FIRST}, cluster.epochs) == 1


async def test_a_relay_that_reaches_fewer_than_two_others_counts_everything() -> None:
    """There is nowhere to put three copies, and that needs no confirmation."""
    cluster = FakeCluster()
    cluster.stores[FIRST].absorb(records(4))
    repair = repair_of(cluster, FIRST)
    assert repair.under_replicated(frozenset(), {}) == 4
    assert repair.under_replicated(frozenset({SECOND}), cluster.epochs) == 4


# -- the whole cluster ------------------------------------------------------


async def converge(cluster: FakeCluster, sweeps: int = 3) -> None:
    await cluster.probe_until_settled()
    for _ in range(sweeps):
        await cluster.repair()


def across(count: int) -> list[Record]:
    """One record in each of many mailboxes, so every relay has a share."""
    return [make_record(mailbox=f"{n:064x}", body=b"%d" % n) for n in range(count)]


async def store_all(cluster: FakeCluster, some: Sequence[Record]) -> None:
    for record in some:
        for relay in primaries(record.mailbox_id, DEFAULT_RELAY_NAMES):
            await cluster.directory().gateway(relay).store(record)


@pytest.mark.parametrize("victim", DEFAULT_RELAY_NAMES)
async def test_the_share_of_a_relay_that_dies_is_copied_again(victim: RelayName) -> None:
    """The one test that fails if repair does nothing at all: no reader misses a
    message while two more relays are up, so the client's tests do not notice."""
    cluster = FakeCluster()
    some = across(40)
    await store_all(cluster, some)
    assert any(victim in holders(cluster, record) for record in some)

    cluster.kill(victim)
    await converge(cluster)

    for record in some:
        assert len(holders(cluster, record) - {victim}) >= 3


async def test_three_failures_one_after_another_lose_nothing_with_repair_between() -> (
    None
):
    """Three wipes would lose any record that kept only its first three copies."""
    cluster = FakeCluster()
    some = across(40)
    await store_all(cluster, some)
    for victim in DEFAULT_RELAY_NAMES[:4]:
        cluster.restart(victim)
        cluster.kill(victim)
        await converge(cluster)

    alive = set(DEFAULT_RELAY_NAMES[4:])
    for record in some:
        assert holders(cluster, record) >= alive


async def test_two_failures_cannot_lose_a_confirmed_message_across_repair() -> None:
    """The guarantee the project is graded on, through a full repair cycle: a message
    is confirmed while one primary is down, the two others are wiped, and the copy of
    the stand-in is the only one left when the first comes back."""
    cluster = FakeCluster()
    record = make_record(mailbox=MAILBOX)
    for holder in (SECOND, THIRD, FOURTH):
        cluster.stores[holder].absorb([record])
    for victim in (SECOND, THIRD):
        cluster.restart(victim)
        cluster.kill(victim)
    cluster.restart(FIRST)
    await cluster.sync(FIRST)

    await converge(cluster)

    assert {FIRST, FOURTH} <= holders(cluster, record)
    assert len(holders(cluster, record)) >= 3


async def test_a_full_relay_gives_its_place_to_the_next() -> None:
    """A sender goes past a full relay. If repair did not, two copies would be all
    there ever are, and two failures would lose the message."""
    cluster = FakeCluster()
    with_room_for(cluster, FIRST, 0)
    record = make_record(mailbox=MAILBOX)
    for holder in (SECOND, THIRD):
        cluster.stores[holder].absorb([record])

    await converge(cluster)

    assert holders(cluster, record) == {SECOND, THIRD, FOURTH}
    assert set((await under_replicated(cluster)).values()) == {0}


async def test_a_relay_that_has_room_again_takes_its_place_back() -> None:
    cluster = FakeCluster()
    with_room_for(cluster, FIRST, 0)
    record = make_record(mailbox=MAILBOX)
    for holder in (SECOND, THIRD):
        cluster.stores[holder].absorb([record])
    await converge(cluster)

    cluster.stores[FIRST]._max_total = 1
    await converge(cluster)
    assert FIRST in holders(cluster, record)

    cluster.kill(FOURTH)
    await converge(cluster)
    # The three first relays hold it again, so no fifth one is asked to.
    assert holders(cluster, record) == {FIRST, SECOND, THIRD, FOURTH}


async def test_two_sides_of_a_split_end_with_the_mail_of_both() -> None:
    cluster = FakeCluster()
    left, right = (
        (FIRST, SECOND, THIRD),
        preference_list(MAILBOX, DEFAULT_RELAY_NAMES)[3:],
    )
    cluster.partition(left, right)
    one, two = records(2)
    for relay in left:
        cluster.stores[relay].absorb([one])
    for relay in right[:3]:
        cluster.stores[relay].absorb([two])
    await converge(cluster)
    assert ids(cluster, FIRST) == {one.envelope_id}

    cluster.heal()
    await converge(cluster)
    for relay in left:
        assert ids(cluster, relay) == {one.envelope_id, two.envelope_id}
