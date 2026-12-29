"""What repair decides: whom to compare with, what to copy, and what counts as safe.

The graded part of blueprint S5 (Report 4, section 3.14). No calls, no clock, no
store: `repair.py` makes the calls and does what this says, and `ConfirmationBook`
remembers what the peers answered.
`tests/test_repair_plan.py` pins the behaviour, and `tests/test_fuzz_partitions.py`
says whether it is enough.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import NamedTuple

from .constants import WRITE_COPIES
from .ring import target_set
from .types import EnvelopeId, Epoch, MailboxId, RelayName

Full = Mapping[MailboxId, AbstractSet[RelayName]]
"""For each mailbox, the relays that refused a copy of it for lack of room."""

_NONE_FULL: Full = MappingProxyType({})


def targets(
    mailbox_id: MailboxId,
    names: Sequence[RelayName],
    reachable: AbstractSet[RelayName],
    full: Full = _NONE_FULL,
    *,
    trying: RelayName | None = None,
) -> tuple[RelayName, ...]:
    """The `target_set` of a mailbox, where a full relay leaves its place to the next.

    `trying` is the relay being visited. It is offered the copy even if it refused
    before, which is how it takes its place back.
    """
    out = full.get(mailbox_id, frozenset()) - {trying}
    return target_set(mailbox_id, names, reachable - out)


def to_compare(
    peer: RelayName,
    mailboxes: Iterable[MailboxId],
    names: Sequence[RelayName],
    reachable: AbstractSet[RelayName],
    full: Full = _NONE_FULL,
) -> list[MailboxId]:
    """The sweep plan: which of our `mailboxes` to compare with `peer` now.

    Those that belong on `peer`: it is in their target set, as this relay sees it.
    `reachable` includes this relay. What this relay has and does not belong here is
    compared too, because it may be the only copy left.
    """
    return [
        m for m in mailboxes if peer in targets(m, names, reachable, full, trying=peer)
    ]


class Difference(NamedTuple):
    """What to do about one mailbox in which two relays differ."""

    give: list[EnvelopeId]
    """We hold it and the peer does not."""

    ask: list[EnvelopeId]
    """The peer holds it, we do not, and we should."""


def difference(
    ours: Collection[EnvelopeId],
    theirs: Collection[EnvelopeId],
    *,
    we_belong: bool,
) -> Difference:
    """The diff of one mailbox. `theirs` is everything the peer holds of it.

    `we_belong` says whether this relay is in the mailbox's target set. If it is not,
    it gives and asks for nothing: a copy here would be one more extra copy.

    Nothing is ever deleted because of a difference (freeze, section 4, rule 2).
    """
    have, others = set(ours), set(theirs)
    return Difference(
        give=[envelope_id for envelope_id in ours if envelope_id not in others],
        ask=[e for e in theirs if e not in have] if we_belong else [],
    )


@dataclass(slots=True)
class _Run:
    """What one peer confirmed since it started. A new epoch begins an empty one."""

    epoch: Epoch
    confirmed: dict[MailboxId, set[EnvelopeId]] = field(default_factory=dict)


class ConfirmationBook:
    """Which peer said that it holds which record, in which of its runs, and which
    peer had no room.

    It feeds `under_replicated`, and `full` decides who stands in during repair. No
    copy is ever deleted because of it, so a mistake here loses nothing by itself.
    """

    def __init__(self, this_relay: RelayName, names: Sequence[RelayName]) -> None:
        self._this_relay = this_relay
        self._names = tuple(names)
        self._runs: dict[RelayName, _Run] = {}
        self.full: dict[MailboxId, set[RelayName]] = {}
        """Who refused a copy of which mailbox and has taken none since."""

    def refused(self, peer: RelayName, mailbox_id: MailboxId) -> None:
        """`peer` had no room for a copy of this mailbox."""
        self.full.setdefault(mailbox_id, set()).add(peer)

    def made_room(self, peer: RelayName, mailbox_id: MailboxId) -> None:
        """`peer` has what we offered of this mailbox, or lacks none of it."""
        if mailbox_id in self.full:
            self.full[mailbox_id].discard(peer)

    def confirm(
        self,
        peer: RelayName,
        epoch: Epoch,
        mailbox_id: MailboxId,
        envelope_ids: Iterable[EnvelopeId],
    ) -> None:
        """`peer`, in its run `epoch`, holds these records of this mailbox.

        The same envelope can be in two mailboxes, so the id alone does not say which
        copy was confirmed (rule 9).
        """
        run = self._runs.get(peer)
        if run is None or run.epoch != epoch:
            run = self._runs[peer] = _Run(epoch)
        run.confirmed.setdefault(mailbox_id, set()).update(envelope_ids)

    def keep_only(self, held: Mapping[MailboxId, Collection[EnvelopeId]]) -> None:
        """Forget every record that is not in `held`, which is what we hold now.

        Called once per round. Without it the book would grow with every message that
        ever passed through this relay.
        """
        for run in self._runs.values():
            still = {
                m: ids.intersection(held.get(m, ())) for m, ids in run.confirmed.items()
            }
            run.confirmed = {mailbox_id: ids for mailbox_id, ids in still.items() if ids}
        self.full = {m: who for m, who in self.full.items() if m in held and who}

    def __len__(self) -> int:
        """How many confirmations it remembers: one per peer and record."""
        return sum(len(ids) for r in self._runs.values() for ids in r.confirmed.values())

    def under_replicated(
        self,
        held: Mapping[MailboxId, Collection[EnvelopeId]],
        reachable: AbstractSet[RelayName],
        epochs: Mapping[RelayName, Epoch],
    ) -> int:
        """How many of the records in `held` are not known to be on three targets.

        A target of the record's mailbox counts if it is this relay, or if it confirmed
        the record in the run that `epochs` says it is in now, however long ago. A
        restarted relay is empty, so what its last run confirmed is worth nothing.

        `reachable` includes this relay. With fewer than three targets there is nowhere
        to put three copies, so every record counts.
        """
        short = 0
        for mailbox_id, ids in held.items():
            chosen = targets(mailbox_id, self._names, reachable, self.full)
            safe = set(ids) if len(chosen) == WRITE_COPIES else set()
            for relay in chosen:
                if relay != self._this_relay:
                    safe &= self._confirmed(relay, epochs.get(relay), mailbox_id)
            short += len(ids) - len(safe)
        return short

    def _confirmed(
        self, peer: RelayName, epoch: Epoch | None, mailbox_id: MailboxId
    ) -> AbstractSet[EnvelopeId]:
        run = self._runs.get(peer)
        if run is None or run.epoch != epoch:
            return frozenset()
        return run.confirmed.get(mailbox_id, frozenset())
