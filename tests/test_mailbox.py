"""The relay's memory: idempotence, expiry, quotas, resync.

These are the four behaviours the fault-tolerance argument leans on, so most of
these tests are written as the failure they protect against rather than as the
feature they exercise.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import replace

import pytest

from linkchat.core import ring
from linkchat.core.constants import (
    CHUNK_RECORDS,
    CLOCK_GRACE_S,
    MAX_LISTED_IDS,
    MESSAGE_TTL_S,
)
from linkchat.core.crypto.bundle import encode_bundle
from linkchat.core.crypto.identity import user_id_of
from linkchat.core.crypto.suite import new_x3dh_state
from linkchat.core.digests import mailbox_digest
from linkchat.core.envelope import ENVELOPE_SIZE, record_id
from linkchat.core.mailbox import MailboxStore
from linkchat.core.ports import (
    BadRequest,
    BundleRejected,
    DigestQuery,
    MailboxFull,
    PullPage,
    Record,
    StoreOutcome,
)
from linkchat.core.ring import is_primary, primaries, stand_ins
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import MailboxId, RelayName, UserId
from tests.conftest import make_record
from tests.fakes.clock import FakeClock

MAILBOX = MailboxId("mailbox-1")
RELAYS = DEFAULT_RELAY_NAMES


def a_store(clock: FakeClock, **kwargs: object) -> MailboxStore:
    """A store on whichever relay is actually a primary for MAILBOX.

    Placement is a real function, so a test that picked a relay by hand would
    be testing a relay that is not responsible for the mailbox and would get
    confusing answers from `share_for`.
    """
    first = primaries(MAILBOX, DEFAULT_RELAY_NAMES)[0]
    return MailboxStore(first, DEFAULT_RELAY_NAMES, clock, **kwargs)  # type: ignore[arg-type]


# -- idempotence -------------------------------------------------------------


def test_storing_the_same_record_twice_holds_one_copy(clock: FakeClock) -> None:
    """The property that makes retrying a failed call safe."""
    store = a_store(clock)
    record = make_record()

    assert store.store(record) is StoreOutcome.STORED
    assert store.store(record) is StoreOutcome.ALREADY_PRESENT
    assert len(store) == 1
    assert len(store.fetch(MAILBOX)) == 1


def test_already_present_counts_as_accepted(clock: FakeClock) -> None:
    """A sender retrying after an ambiguous failure must be able to count it.

    Ray cannot tell a caller whether a failed call ran. If a retry reported
    anything the sender read as a refusal, a message already safely stored
    three times would never reach `sent`.
    """
    store = a_store(clock)
    record = make_record()
    store.store(record)
    assert store.store(record).accepted


def test_two_records_with_the_same_content_are_the_same_record(clock: FakeClock) -> None:
    store = a_store(clock)
    store.store(make_record(body=b"identical"))
    store.store(make_record(body=b"identical"))
    assert len(store) == 1


# -- acknowledging -----------------------------------------------------------


def test_acknowledging_removes_the_record(clock: FakeClock) -> None:
    store = a_store(clock)
    record = make_record()
    store.store(record)

    assert store.ack(MAILBOX, [record.envelope_id]) == 1
    assert store.fetch(MAILBOX) == []


def test_acknowledging_twice_is_harmless(clock: FakeClock) -> None:
    store = a_store(clock)
    record = make_record()
    store.store(record)

    assert store.ack(MAILBOX, [record.envelope_id]) == 1
    assert store.ack(MAILBOX, [record.envelope_id]) == 0


# -- expiry ------------------------------------------------------------------


def test_records_expire_without_anyone_acknowledging(clock: FakeClock) -> None:
    """Expiry is the retention guarantee; acknowledgement is only an optimisation."""
    store = a_store(clock)
    store.store(make_record(expires_at=clock.now() + 60))

    clock.advance(61)
    assert store.expire() == 1
    assert store.fetch(MAILBOX) == []
    assert len(store) == 0


def test_an_expired_record_is_not_served_before_the_sweep_runs(
    clock: FakeClock,
) -> None:
    """The sweeper is on a timer, so reads must filter as well."""
    store = a_store(clock)
    store.store(make_record(expires_at=clock.now() + 60))

    clock.advance(61)
    assert store.fetch(MAILBOX) == []


def test_a_record_already_past_its_time_is_refused(clock: FakeClock) -> None:
    store = a_store(clock)
    assert store.store(make_record(expires_at=clock.now() - 1)) is (StoreOutcome.EXPIRED)
    assert len(store) == 0


def test_sweeping_is_safe_when_a_record_was_acknowledged_first(
    clock: FakeClock,
) -> None:
    store = a_store(clock)
    record = make_record(expires_at=clock.now() + 60)
    store.store(record)
    store.ack(MAILBOX, [record.envelope_id])

    clock.advance(61)
    assert store.expire() == 0
    assert len(store) == 0


def test_nothing_is_left_of_a_record_once_it_is_acknowledged(clock: FakeClock) -> None:
    """The quotas count records only, so anything else left would grow unbounded."""
    store = a_store(clock)
    record = make_record()
    store.store(record)
    store.ack(MAILBOX, [record.envelope_id])

    assert not any(v for v in vars(store).values() if isinstance(v, dict | list))


def test_an_empty_mailbox_is_dropped(clock: FakeClock) -> None:
    """A relay should not keep a per-mailbox entry for every conversation it
    has ever seen: that alone would be a record of who talks to whom."""
    store = a_store(clock)
    record = make_record(expires_at=clock.now() + 5)
    store.store(record)
    store.ack(MAILBOX, [record.envelope_id])

    clock.advance(11)
    store.expire()

    assert store.counts().mailboxes == 0


# -- quotas ------------------------------------------------------------------


def test_a_mailbox_at_its_quota_refuses_more(clock: FakeClock) -> None:
    store = a_store(clock, max_records_per_mailbox=2)
    for index in range(2):
        assert store.store(make_record(body=f"m{index}".encode())) is StoreOutcome.STORED
    assert store.store(make_record(body=b"m2")) is StoreOutcome.FULL


def test_a_full_refusal_is_not_accepted(clock: FakeClock) -> None:
    """The sender must keep the message rather than count the relay."""
    store = a_store(clock, max_records_per_mailbox=1)
    store.store(make_record(body=b"first"))
    assert not store.store(make_record(body=b"second")).accepted


def test_the_relay_total_cap_applies_across_mailboxes(clock: FakeClock) -> None:
    store = a_store(clock, max_records_total=2)
    assert store.store(make_record(mailbox="a", body=b"1")) is StoreOutcome.STORED
    assert store.store(make_record(mailbox="b", body=b"2")) is StoreOutcome.STORED
    assert store.store(make_record(mailbox="c", body=b"3")) is StoreOutcome.FULL


def test_capacity_frees_up_after_expiry(clock: FakeClock) -> None:
    store = a_store(clock, max_records_total=1)
    store.store(make_record(body=b"first", expires_at=clock.now() + 60))
    clock.advance(61)
    store.expire()
    assert store.store(make_record(body=b"second", expires_at=clock.now() + 60)) is (
        StoreOutcome.STORED
    )


# -- what a peer sends and gets ------------------------------------------------------


def test_share_for_gives_a_peer_what_it_should_hold(clock: FakeClock) -> None:
    """What a relay coming back from a restart receives."""
    store = a_store(clock)
    record = make_record()
    store.store(record)

    other_primary = primaries(MAILBOX, DEFAULT_RELAY_NAMES)[1]
    records = store.share_for(other_primary)
    assert [r.envelope_id for r in records] == [record.envelope_id]


def test_share_for_gives_nothing_to_a_relay_that_should_not_hold_it(
    clock: FakeClock,
) -> None:
    store = a_store(clock)
    store.store(make_record())

    outsider = stand_ins(MAILBOX, DEFAULT_RELAY_NAMES)[-1]
    assert store.share_for(outsider) == []


def test_share_for_leaves_out_what_has_expired(clock: FakeClock) -> None:
    store = a_store(clock)
    store.store(make_record(expires_at=clock.now() + 60))
    clock.advance(61)

    records = store.share_for(primaries(MAILBOX, DEFAULT_RELAY_NAMES)[1])
    assert records == []


def test_a_resyncing_relay_can_absorb_what_a_peer_sends(clock: FakeClock) -> None:
    source = a_store(clock)
    record = make_record()
    source.store(record)

    replacement = MailboxStore(
        primaries(MAILBOX, DEFAULT_RELAY_NAMES)[1], DEFAULT_RELAY_NAMES, clock
    )
    records = source.share_for(replacement.relay)
    outcomes = replacement.absorb(records=records)

    assert outcomes == [StoreOutcome.STORED]
    assert [r.envelope_id for r in replacement.fetch(MAILBOX)] == [record.envelope_id]


def test_absorbing_the_same_batch_twice_changes_nothing(clock: FakeClock) -> None:
    """Resync may be retried after a failure that may or may not have landed."""
    store = MailboxStore(
        primaries(MAILBOX, DEFAULT_RELAY_NAMES)[1], DEFAULT_RELAY_NAMES, clock
    )
    record = make_record()

    assert store.absorb(records=[record]) == [StoreOutcome.STORED]
    assert store.absorb(records=[record]) == [StoreOutcome.ALREADY_PRESENT]
    assert len(store) == 1


def test_a_stand_in_serves_the_record_while_it_holds_it(clock: FakeClock) -> None:
    """A reader must find a record even when a primary was unreachable."""
    covering = stand_ins(MAILBOX, DEFAULT_RELAY_NAMES)[0]
    store = MailboxStore(covering, DEFAULT_RELAY_NAMES, clock)
    record = make_record()
    store.store(record)

    assert [r.envelope_id for r in store.fetch(MAILBOX)] == [record.envelope_id]


def test_what_is_held_is_a_copy_without_what_has_expired(clock: FakeClock) -> None:
    store = a_store(clock)
    lasting = make_record(body=b"lasts", expires_at=clock.now() + 600)
    store.absorb(
        [
            lasting,
            make_record(body=b"brief", expires_at=clock.now() + 60),
            make_record(mailbox="other", expires_at=clock.now() + 60),
        ]
    )
    clock.advance(61)

    held = store.held()
    assert held == {MAILBOX: [lasting.envelope_id]}

    store.ack(MAILBOX, [lasting.envelope_id])
    assert held == {MAILBOX: [lasting.envelope_id]}
    assert store.held() == {}


# -- reporting ---------------------------------------------------------------


def test_counts_describe_the_store(clock: FakeClock) -> None:
    store = a_store(clock)
    first = make_record(body=b"one")
    store.store(first)
    store.store(make_record(body=b"two"))
    store.ack(MAILBOX, [first.envelope_id])

    counts = store.counts()
    assert counts.records == 1
    assert counts.mailboxes == 1


def test_a_store_must_belong_to_a_real_relay(clock: FakeClock) -> None:
    with pytest.raises(ValueError):
        MailboxStore("relay-99", DEFAULT_RELAY_NAMES, clock)  # type: ignore[arg-type]


# -- an expiry nobody should accept --------------------------------------------

FAR_TOO_LATE = 2 * MESSAGE_TTL_S


@pytest.mark.parametrize("lifetime", [float("nan"), float("inf"), FAR_TOO_LATE])
def test_a_record_that_would_outlive_the_ttl_is_refused(
    clock: FakeClock, lifetime: float
) -> None:
    """R9: relays forget. `NaN` was stored, never swept, and held its place for ever."""
    store = a_store(clock)
    record = make_record(expires_at=clock.now() + lifetime)

    assert store.store(record) is StoreOutcome.INVALID
    assert store.counts().records == 0


def test_a_sender_whose_clock_is_a_little_ahead_is_accepted(clock: FakeClock) -> None:
    latest = clock.now() + MESSAGE_TTL_S + CLOCK_GRACE_S
    assert a_store(clock).store(make_record(expires_at=latest)) is StoreOutcome.STORED


@pytest.mark.parametrize("expiry", [float("nan"), float("inf")])
def test_nothing_from_a_peer_is_kept_for_ever(clock: FakeClock, expiry: float) -> None:
    store = a_store(clock)
    record = make_record(body=b"record", expires_at=expiry)

    assert store.absorb([record]) == [StoreOutcome.INVALID]
    assert store.counts().records == 0


# -- only what a client could have made ----------------------------------------


def test_an_id_is_good_for_one_expiry_only(clock: FakeClock) -> None:
    """Or a copy that is about to go would pass for the real one."""
    store, record = a_store(clock), make_record(expires_at=clock.now() + 600)
    sooner = replace(record, expires_at=clock.now() + 60)
    assert store.store(sooner) is StoreOutcome.INVALID
    assert store.absorb([sooner]) == [StoreOutcome.INVALID]
    assert store.counts().records == 0


def of_size(size: int) -> Record:
    record, envelope = make_record(), bytes(size)
    right_id = record_id(envelope, record.expires_at)
    return replace(record, envelope=envelope, envelope_id=right_id)


NOT_RECORDS = {
    "another id": lambda: replace(
        make_record(), envelope=make_record(body=b"x").envelope
    ),
    "short": lambda: of_size(ENVELOPE_SIZE - 1),
    "long": lambda: of_size(ENVELOPE_SIZE + 1),
    "empty": lambda: replace(make_record(), envelope=b""),
}


@pytest.mark.parametrize("junk", NOT_RECORDS.values(), ids=NOT_RECORDS)
def test_what_is_not_an_envelope_is_refused_from_anyone(
    clock: FakeClock, junk: Callable[[], Record]
) -> None:
    store = a_store(clock)
    assert store.store(junk()) is StoreOutcome.INVALID
    assert store.absorb([junk(), make_record()]) == [
        StoreOutcome.INVALID,
        StoreOutcome.STORED,
    ]


def test_junk_under_a_real_id_does_not_keep_the_real_record_out(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    store = a_store(clock)
    real = make_record()
    junk = replace(real, envelope=bytes(ENVELOPE_SIZE))

    assert store.store(junk) is StoreOutcome.INVALID
    assert store.store(real) is StoreOutcome.STORED
    assert store.store(junk) is StoreOutcome.INVALID  # and it confirms nothing
    assert store.fetch(MAILBOX) == [real]

    events = [r for r in caplog.records if r.message == "store.bad_id"]
    assert [r.__dict__["fields"] for r in events] == [
        {"envelope": real.envelope_id[:8]}
    ] * 2


# -- phase 2: what repair and the new read path need ------------------------


def test_fetch_leaves_out_skipped_ids_before_counting_to_the_chunk() -> None:
    store = a_store(FakeClock())
    records = [make_record(body=f"m{i}".encode()) for i in range(CHUNK_RECORDS + 5)]
    for record in records:
        store.store(record)
    in_order = sorted(records, key=lambda r: (r.expires_at, r.envelope_id))

    first = store.fetch(MAILBOX)
    rest = store.fetch(MAILBOX, skip=[r.envelope_id for r in first])

    assert first == in_order[:CHUNK_RECORDS]
    assert rest == in_order[CHUNK_RECORDS:]


def test_ids_and_mailboxes_list_only_what_has_not_expired() -> None:
    clock = FakeClock()
    store = a_store(clock)
    short = make_record(body=b"short", expires_at=clock.now() + 10)
    long = make_record(body=b"long", expires_at=clock.now() + 1000)
    store.store(short)
    store.store(long)
    clock.advance(11)

    assert store.ids(MAILBOX) == [long.envelope_id]
    assert store.mailboxes() == [MAILBOX]
    clock.advance(1000)
    assert store.ids(MAILBOX) == []
    assert store.mailboxes() == []


def test_absorb_answers_for_each_record_in_order() -> None:
    clock = FakeClock()
    store = a_store(clock)
    held = make_record(body=b"held")
    store.store(held)
    fresh = make_record(body=b"fresh")
    dead = make_record(body=b"dead", expires_at=clock.now() - 1)

    assert store.absorb([held, fresh, dead]) == [
        StoreOutcome.ALREADY_PRESENT,
        StoreOutcome.STORED,
        StoreOutcome.EXPIRED,
    ]


def test_the_senders_limit_does_not_apply_to_repair() -> None:
    store = a_store(FakeClock(), max_records_per_mailbox=2)
    records = [make_record(body=f"m{i}".encode()) for i in range(3)]

    assert [store.store(r) for r in records][-1] is StoreOutcome.FULL
    assert store.absorb(records[2:]) == [StoreOutcome.STORED]


def test_repair_stops_at_the_listed_ids_limit() -> None:
    store = a_store(FakeClock())
    records = [make_record(body=f"m{i}".encode()) for i in range(MAX_LISTED_IDS + 1)]

    assert store.absorb(records)[-1] is StoreOutcome.FULL
    assert len(store) == MAX_LISTED_IDS


def test_a_mailbox_at_the_most_it_may_hold_is_still_compared(clock: FakeClock) -> None:
    """One that was left out would never be repaired again."""
    store = a_store(clock)
    store.absorb([make_record(body=f"m{i}".encode()) for i in range(MAX_LISTED_IDS)])

    answer = store.compare(DigestQuery({MAILBOX: mailbox_digest([])}, []))

    assert len(answer.differing[MAILBOX]) == MAX_LISTED_IDS


def test_a_stand_in_counts_what_it_holds_for_others_without_a_hint(
    clock: FakeClock,
) -> None:
    covering = stand_ins(MAILBOX, DEFAULT_RELAY_NAMES)[0]
    store = MailboxStore(covering, DEFAULT_RELAY_NAMES, clock)
    store.store(make_record())
    assert store.counts().hinted_records == 1


# -- what one relay gives another ----------------------------------------------


def pages(store: MailboxStore, relay: RelayName) -> list[PullPage]:
    found, cursor = [], None
    while True:
        found.append(store.page_for(relay, cursor))
        cursor = found[-1].next_cursor
        if cursor is None:
            return found


def test_pages_hold_the_whole_share_once_and_only_the_share(clock: FakeClock) -> None:
    store = MailboxStore(RELAYS[0], RELAYS, clock)
    records = [
        make_record(mailbox=f"mb-{n % 40}", body=str(n).encode()) for n in range(400)
    ]
    store.absorb(records)

    for relay in RELAYS[1:]:
        found = pages(store, relay)
        given = [record for page in found for record in page.records]
        assert all(len(page.records) <= CHUNK_RECORDS for page in found)
        assert given == sorted(given, key=lambda r: (r.mailbox_id, r.envelope_id))
        assert set(given) == {
            r for r in records if is_primary(relay, r.mailbox_id, RELAYS)
        }
        assert len(given) == len(set(given))


def test_what_goes_or_arrives_between_two_pages_hides_nothing_else(
    clock: FakeClock,
) -> None:
    store = MailboxStore(RELAYS[0], RELAYS, clock)
    peer = primaries(MailboxId("mb"), RELAYS)[0]
    records = [make_record(mailbox="mb", body=str(n).encode()) for n in range(300)]
    store.absorb(records)

    first = store.page_for(peer, None)
    store.ack(MailboxId("mb"), [first.records[-1].envelope_id])  # where it stopped
    store.absorb([make_record(mailbox="mb", body=b"new")])
    rest: list[Record] = []
    cursor = first.next_cursor
    while cursor is not None:
        page = store.page_for(peer, cursor)
        rest += page.records
        cursor = page.next_cursor

    assert set(records) <= {*first.records, *rest}
    assert not set(first.records) & set(rest)


@pytest.mark.parametrize("cursor", ["nonsense", "a.b", "a.b.c.d"])
def test_a_cursor_no_relay_made_is_refused(clock: FakeClock, cursor: str) -> None:
    with pytest.raises(BadRequest):
        MailboxStore(RELAYS[0], RELAYS, clock).page_for(RELAYS[1], cursor)


def test_a_store_keeps_its_users_bundles_and_no_more_than_the_limit(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("linkchat.core.mailbox.MAX_BUNDLES", 2)
    store = MailboxStore(RELAYS[0], RELAYS, clock)
    (one, a), (two, b), (three, c) = (new_bundle() for _ in range(3))

    store.put_bundle(one, a)
    store.absorb_bundles({three: b"junk", two: b, one: b"junk"})
    with pytest.raises(MailboxFull):
        store.put_bundle(three, c)
    store.absorb_bundles({three: c})
    store.put_bundle(one, a)  # one it already has needs no room

    assert [store.bundle(user) for user in (one, two, three)] == [a, b, None]


def test_a_bundle_that_is_not_the_users_is_refused(clock: FakeClock) -> None:
    store = MailboxStore(RELAYS[0], RELAYS, clock)
    owner, raw = new_bundle()
    with pytest.raises(BundleRejected):
        store.put_bundle(UserId("d" * 64), raw)
    assert store.bundle(owner) is None


def test_each_mailbox_is_placed_once_however_often_it_is_asked_about(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K3 and K7: every page and every count worked out all the places again."""
    store = MailboxStore(RELAYS[0], RELAYS, clock)
    store.absorb([make_record(mailbox=f"placed-{n}") for n in range(300)])
    hashed: list[str] = []
    score = ring._score

    def counted(mailbox_id: str, relay: str) -> int:
        hashed.append(mailbox_id)
        return score(mailbox_id, relay)

    monkeypatch.setattr(ring, "_score", counted)

    for relay in RELAYS[1:]:
        pages(store, relay)
        store.counts()

    assert max(Counter(hashed).values()) == len(RELAYS)


def new_bundle() -> tuple[UserId, bytes]:
    bundle = new_x3dh_state().bundle
    return user_id_of(bundle.identity_key), encode_bundle(bundle)
