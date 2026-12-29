"""The three decisions of repair, one by one (`core/repair_plan.py`, blueprint S5).

`test_fuzz_partitions.py` says whether the three are enough together.
"""

from __future__ import annotations

import pytest

from linkchat.core.repair_plan import ConfirmationBook, difference, to_compare
from linkchat.core.ring import preference_list
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.core.types import EnvelopeId, Epoch, MailboxId, RelayName

NAMES = DEFAULT_RELAY_NAMES
EVERYONE = frozenset(NAMES)
MAILBOX = MailboxId("ab" * 32)
OTHER = MailboxId("cd" * 32)
ORDER = preference_list(MAILBOX, NAMES)
ONE, TWO, THREE = (EnvelopeId(digit * 64) for digit in "123")

# -- the sweep plan ---------------------------------------------------------


@pytest.mark.parametrize("place", range(len(NAMES)))
def test_a_mailbox_is_compared_with_the_first_three_relays(place: int) -> None:
    assert to_compare(ORDER[place], [MAILBOX], NAMES, EVERYONE) == (
        [MAILBOX] if place < 3 else []
    )


def test_a_relay_that_cannot_be_reached_leaves_its_place_to_the_next() -> None:
    reachable = EVERYONE - {ORDER[0], ORDER[2]}
    chosen = [r for r in ORDER if to_compare(r, [MAILBOX], NAMES, reachable)]
    assert chosen == [ORDER[1], ORDER[3], ORDER[4]]


def test_every_mailbox_is_judged_by_itself() -> None:
    mailboxes = [MailboxId(f"{n:064x}") for n in range(50)]
    peer = NAMES[0]
    expected = [m for m in mailboxes if peer in preference_list(m, NAMES)[:3]]
    assert 0 < len(expected) < 50
    assert to_compare(peer, iter(mailboxes), NAMES, EVERYONE) == expected


# -- the diff ---------------------------------------------------------------


def test_each_side_gets_what_only_the_other_has() -> None:
    assert difference([ONE, TWO], [TWO, THREE], we_belong=True) == ([ONE], [THREE])


def test_two_equal_sides_exchange_nothing() -> None:
    assert difference([ONE, TWO], [TWO, ONE], we_belong=True) == ([], [])


def test_an_empty_peer_gets_everything() -> None:
    assert difference([ONE, TWO], [], we_belong=True) == ([ONE, TWO], [])


def test_a_relay_that_is_not_a_target_gives_and_asks_for_nothing() -> None:
    assert difference([ONE], [TWO, THREE], we_belong=False) == ([ONE], [])


# -- the confirmation book --------------------------------------------------

ME, SECOND, THIRD, FOURTH = ORDER[:4]
EPOCHS = {name: Epoch(number) for number, name in enumerate(NAMES)}
HELD = {MAILBOX: [ONE]}


def a_book(*confirmed_by: RelayName, me: RelayName = ME) -> ConfirmationBook:
    book = ConfirmationBook(me, NAMES)
    for peer in confirmed_by:
        book.confirm(peer, EPOCHS[peer], MAILBOX, [ONE])
    return book


def test_a_record_is_safe_when_the_other_two_targets_confirmed_it() -> None:
    assert a_book().under_replicated(HELD, EVERYONE, EPOCHS) == 1
    assert a_book(SECOND).under_replicated(HELD, EVERYONE, EPOCHS) == 1
    assert a_book(SECOND, THIRD).under_replicated(HELD, EVERYONE, EPOCHS) == 0


def test_a_relay_that_is_not_a_target_does_not_count() -> None:
    assert a_book(SECOND, FOURTH).under_replicated(HELD, EVERYONE, EPOCHS) == 1


def test_two_relays_can_never_hold_three_copies() -> None:
    assert a_book(SECOND).under_replicated(HELD, {ME, SECOND}, EPOCHS) == 1


def test_a_holder_that_is_not_a_target_needs_all_three() -> None:
    holder = ORDER[5]
    two = a_book(ME, SECOND, me=holder)
    three = a_book(ME, SECOND, THIRD, me=holder)
    assert two.under_replicated(HELD, EVERYONE, EPOCHS) == 1
    assert three.under_replicated(HELD, EVERYONE, EPOCHS) == 0


def test_a_target_that_is_lost_needs_another_in_its_place() -> None:
    book = a_book(SECOND, THIRD)
    reachable = EVERYONE - {THIRD}
    assert book.under_replicated(HELD, reachable, EPOCHS) == 1
    book.confirm(FOURTH, EPOCHS[FOURTH], MAILBOX, [ONE])
    assert book.under_replicated(HELD, reachable, EPOCHS) == 0


def test_what_a_relay_confirmed_before_it_restarted_is_worth_nothing() -> None:
    book = a_book(SECOND, THIRD)
    now = EPOCHS | {THIRD: Epoch(99)}
    assert book.under_replicated(HELD, EVERYONE, now) == 1
    book.confirm(THIRD, Epoch(99), MAILBOX, [ONE])
    assert book.under_replicated(HELD, EVERYONE, now) == 0


def test_a_target_whose_run_is_not_known_does_not_count() -> None:
    unseen = {name: epoch for name, epoch in EPOCHS.items() if name != THIRD}
    assert a_book(SECOND, THIRD).under_replicated(HELD, EVERYONE, unseen) == 1


def test_a_new_run_starts_with_nothing_confirmed() -> None:
    """A restarted relay is empty. What its last run confirmed must not be carried
    over by the first thing the new one confirms."""
    book = a_book(SECOND, THIRD)
    book.confirm(THIRD, Epoch(99), MAILBOX, [TWO])
    now = EPOCHS | {THIRD: Epoch(99)}
    assert book.under_replicated(HELD, EVERYONE, now) == 1


def test_a_confirmation_in_one_mailbox_says_nothing_of_another() -> None:
    """Rule 9, where only the mailbox tells the two records apart: the same three
    relays are the targets of both."""
    twin = next(
        mailbox
        for n in range(10_000)
        if (mailbox := MailboxId(f"{n:064x}")) != MAILBOX
        and set(preference_list(mailbox, NAMES)[:3]) == {ME, SECOND, THIRD}
    )
    held = {MAILBOX: [ONE], twin: [ONE]}
    assert a_book(SECOND, THIRD).under_replicated(held, EVERYONE, EPOCHS) == 1


def test_the_same_envelope_in_another_mailbox_is_another_record() -> None:
    """Rule 9: the id alone does not say which copy was confirmed."""
    held = {MAILBOX: [ONE], OTHER: [ONE]}
    assert a_book(SECOND, THIRD).under_replicated(held, EVERYONE, EPOCHS) == 1


def test_every_record_is_counted_not_every_mailbox() -> None:
    held = {MAILBOX: [ONE, TWO, THREE]}
    assert a_book(SECOND, THIRD).under_replicated(held, EVERYONE, EPOCHS) == 2


def test_a_record_we_no_longer_hold_is_forgotten() -> None:
    book = a_book(SECOND, THIRD)
    book.confirm(SECOND, EPOCHS[SECOND], MAILBOX, [TWO])
    assert len(book) == 3

    book.keep_only({MAILBOX: [TWO]})
    assert len(book) == 1
    book.keep_only({})
    assert len(book) == 0
    assert book.under_replicated(HELD, EVERYONE, EPOCHS) == 1


def test_a_refusal_is_forgotten_with_the_mailbox() -> None:
    """Or the memory of them would grow with every mailbox that ever met a full relay."""
    book = a_book()
    book.refused(SECOND, MAILBOX)
    book.refused(SECOND, OTHER)

    book.keep_only({OTHER: [ONE]})

    assert book.full == {OTHER: {SECOND}}
    book.made_room(SECOND, OTHER)
    assert not book.full.get(OTHER)


def test_a_confirmation_that_is_repeated_is_kept_once() -> None:
    assert len(a_book(SECOND, SECOND)) == 1
