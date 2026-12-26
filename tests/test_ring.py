"""Placement: the one thing every process must compute identically.

Nothing coordinates the senders, the readers and the relays. They agree only
because they run the same function over the same roster, so these
tests are mostly about agreement and shape rather than about any single answer.
"""

from __future__ import annotations

import collections
import hashlib
import itertools
from collections.abc import Sequence

import pytest

from linkchat.core.constants import PRIMARY_COUNT
from linkchat.core.ring import (
    is_primary,
    preference_list,
    primaries,
    stand_ins,
    target_set,
)
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import MailboxId, RelayName

SAMPLE = tuple(MailboxId(f"mailbox-{index}") for index in range(2000))

PINNED_FINGERPRINT = "a1f6422eb5426f92f890f9d642c9a80e"
"""Pinned 2026-12-25, when placement moved to the seven-relay roster.

If this fails, placement changed. That is only ever correct on purpose: a
cluster running two different placement functions stores messages where the
other half does not look. Changing the hash, the relay names, the relay count or
`PRIMARY_COUNT` all move it. Update it in the same commit as the change, and
say in the message why.
"""


def placement_fingerprint(names: Sequence[RelayName]) -> str:
    """A digest of where a fixed sample of mailboxes is placed."""
    digest = hashlib.blake2b(digest_size=16)
    for index in range(64):
        probe = f"probe-{index}"
        digest.update(probe.encode())
        for relay in preference_list(MailboxId(probe), names):
            digest.update(b"\x00" + relay.encode())
    return digest.hexdigest()


def test_placement_is_pinned() -> None:
    assert placement_fingerprint(DEFAULT_RELAY_NAMES) == PINNED_FINGERPRINT, (
        "placement changed. If that was deliberate, update PINNED_FINGERPRINT "
        "in this test and explain it; if not, something broke agreement "
        "between processes."
    )


@pytest.mark.parametrize("mailbox_id", SAMPLE[:50])
def test_preference_list_is_a_permutation_of_every_relay(mailbox_id: MailboxId) -> None:
    """A sender must be able to keep falling through until three confirm."""
    listed = preference_list(mailbox_id, DEFAULT_RELAY_NAMES)
    assert len(listed) == len(DEFAULT_RELAY_NAMES)
    assert set(listed) == set(DEFAULT_RELAY_NAMES)
    assert len(set(listed)) == len(listed)


@pytest.mark.parametrize("mailbox_id", SAMPLE[:50])
def test_primaries_and_stand_ins_partition_the_list(mailbox_id: MailboxId) -> None:
    listed = preference_list(mailbox_id, DEFAULT_RELAY_NAMES)
    assert primaries(mailbox_id, DEFAULT_RELAY_NAMES) == listed[:PRIMARY_COUNT]
    assert stand_ins(mailbox_id, DEFAULT_RELAY_NAMES) == listed[PRIMARY_COUNT:]
    assert len(primaries(mailbox_id, DEFAULT_RELAY_NAMES)) == PRIMARY_COUNT


def test_the_same_mailbox_always_lands_in_the_same_place() -> None:
    for mailbox_id in SAMPLE[:200]:
        assert preference_list(mailbox_id, DEFAULT_RELAY_NAMES) == preference_list(
            mailbox_id, DEFAULT_RELAY_NAMES
        )


def test_different_mailboxes_do_not_all_land_in_the_same_place() -> None:
    """Guards against a hash that ignores its input, which would pass the
    determinism test above while putting every mailbox on the same relays."""
    distinct = {primaries(mailbox_id, DEFAULT_RELAY_NAMES) for mailbox_id in SAMPLE}
    assert len(distinct) > 10


@pytest.mark.parametrize("mailbox_id", SAMPLE[:50])
def test_is_primary_agrees_with_primaries(mailbox_id: MailboxId) -> None:
    for relay in primaries(mailbox_id, DEFAULT_RELAY_NAMES):
        assert is_primary(relay, mailbox_id, DEFAULT_RELAY_NAMES)
    for relay in stand_ins(mailbox_id, DEFAULT_RELAY_NAMES):
        assert not is_primary(relay, mailbox_id, DEFAULT_RELAY_NAMES)


def test_the_list_is_ordered_by_descending_score() -> None:
    """The ordering rule itself, checked against the scores it claims to use.

    Reaches into `_score` on purpose: the ordering is the contract, and a test
    that only checked the output was a permutation would pass on a list in any
    order at all.
    """
    from linkchat.core.ring import _score

    for mailbox_id in SAMPLE[:200]:
        listed = preference_list(mailbox_id, DEFAULT_RELAY_NAMES)
        scores = [_score(mailbox_id, relay) for relay in listed]
        pairs = list(zip(listed, scores, strict=True))
        assert scores == sorted(scores, reverse=True), (
            f"{mailbox_id} is not ordered by score: {pairs}"
        )


def test_ties_are_broken_by_name_not_by_listing_order() -> None:
    """So the result cannot depend on how DEFAULT_RELAY_NAMES happens to be ordered."""
    from linkchat.core.ring import _score

    for mailbox_id in SAMPLE[:500]:
        listed = preference_list(mailbox_id, DEFAULT_RELAY_NAMES)
        for earlier, later in itertools.pairwise(listed):
            first_score = _score(mailbox_id, earlier)
            second_score = _score(mailbox_id, later)
            if first_score == second_score:
                assert earlier < later


def test_every_relay_gets_a_fair_share_of_first_place() -> None:
    """Balance decides how evenly memory is used across relays.

    Loose bounds on purpose: this is a property of the hash, and tightening it
    would make the test fail on a sample size change rather than on a bug.
    """
    counts: collections.Counter[RelayName] = collections.Counter(
        preference_list(mailbox_id, DEFAULT_RELAY_NAMES)[0] for mailbox_id in SAMPLE
    )
    assert set(counts) == set(DEFAULT_RELAY_NAMES), "a relay is never first primary"
    ideal = len(SAMPLE) / len(DEFAULT_RELAY_NAMES)
    for relay, count in counts.items():
        assert 0.8 * ideal < count < 1.2 * ideal, f"{relay} holds {count}, ideal {ideal}"


def test_every_relay_gets_a_fair_share_of_primary_duty() -> None:
    counts: collections.Counter[RelayName] = collections.Counter()
    for mailbox_id in SAMPLE:
        counts.update(primaries(mailbox_id, DEFAULT_RELAY_NAMES))
    ideal = len(SAMPLE) * PRIMARY_COUNT / len(DEFAULT_RELAY_NAMES)
    for relay, count in counts.items():
        assert 0.9 * ideal < count < 1.1 * ideal, f"{relay} holds {count}, ideal {ideal}"


def test_losing_a_relay_only_moves_the_mailboxes_it_won() -> None:
    """The property that makes this scheme worth keeping for phase 2.

    In phase 2 the relay set changes. A placement function that reshuffled
    everything when one relay left would make every membership change a
    cluster-wide data movement.
    """
    departing = DEFAULT_RELAY_NAMES[0]
    unaffected = [m for m in SAMPLE if departing not in primaries(m, DEFAULT_RELAY_NAMES)]
    assert unaffected, "the sample should contain mailboxes relay-0 does not hold"
    for mailbox_id in unaffected:
        before = list(primaries(mailbox_id, DEFAULT_RELAY_NAMES))
        after = [
            r for r in preference_list(mailbox_id, DEFAULT_RELAY_NAMES) if r != departing
        ][:PRIMARY_COUNT]
        assert before == after, (
            f"{mailbox_id} was not held by {departing} yet its primaries moved"
        )


# -- phase 2: placement over a roster ---------------------------------------

NAMES = DEFAULT_RELAY_NAMES


def test_target_set_is_the_first_three_reachable_in_preference_order() -> None:
    for mailbox in SAMPLE[:20]:
        order = preference_list(mailbox, NAMES)
        for down in range(5):
            for gone in itertools.combinations(order, down):
                reachable = set(order) - set(gone)
                expected = tuple(name for name in order if name in reachable)[:3]
                assert target_set(mailbox, NAMES, reachable) == expected


def test_target_set_is_shorter_when_fewer_than_three_are_reachable() -> None:
    only = {NAMES[0], NAMES[4]}
    assert set(target_set(SAMPLE[0], NAMES, only)) == only


def test_first_primary_share_is_balanced_over_seven_relays() -> None:
    mailboxes = [MailboxId(f"balance-{index}") for index in range(20_000)]
    counts = collections.Counter(preference_list(m, NAMES)[0] for m in mailboxes)
    for name in NAMES:
        assert abs(counts[name] / len(mailboxes) - 1 / 7) < 0.015, name
