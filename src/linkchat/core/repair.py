"""Repair: every record back on the relays it belongs to, after any failure or split.

Two ways, both over `RelayPeers` and a `MailboxStore`, so they run the same in the
tests' cluster and over the real network:

- **`resync`, when a relay starts.** It is empty, so it asks every other relay at once
  for the records of every mailbox it is a primary of. Since every `sent` record is on
  three relays and at most two are down, at least one holder answers. It never waits
  past `SYNC_DEADLINE_S`.
- **`Repair`, while it runs.** Relays compare what they hold two by two, and copy what
  is missing. One rule covers a relay that dies, one that returns and a partition that
  heals: a record belongs on the first three relays of its preference list that can be
  reached and have room for it.

Neither ever deletes a copy (ADR-0033). `repair_plan.py` decides whom to compare with,
what to copy and what counts as safe. Which answers of a peer confirm a copy is read
here (freeze, section 4, rules 9 to 13).
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from contextlib import suppress
from dataclasses import dataclass
from itertools import zip_longest
from typing import NamedTuple, TypeVar

from .constants import CHUNK_BUNDLES, CHUNK_RECORDS, DIGEST_BATCH
from .digests import mailbox_digest
from .mailbox import MailboxStore
from .ports import (
    DigestAnswer,
    DigestQuery,
    PeerReply,
    PushBatch,
    Record,
    RelayError,
    RelayPeers,
    StoreOutcome,
)
from .repair_plan import ConfirmationBook, difference, targets, to_compare
from .types import EnvelopeId, Epoch, MailboxId, RelayName, UserId

SYNC_DEADLINE_S = 5.0
"""A relay that is alone must not wait: what it misses, anti-entropy brings later."""


class SyncOutcome(NamedTuple):
    """What one `resync` achieved, for the log."""

    peers_answered: int
    """Peers that sent every page. Zero means nothing was learned from anyone."""

    records: int
    """Records this relay did not have and now does."""


async def resync(
    this_relay: RelayName,
    store: MailboxStore,
    peers: RelayPeers,
    *,
    deadline_s: float = SYNC_DEADLINE_S,
) -> SyncOutcome:
    """Refill `store` from the peers: every mailbox `this_relay` owns, and the key
    bundles. R6.

    Every peer is asked at once, so one that hangs costs no time to the others.
    Each page is absorbed as it arrives: what came before a failure or the deadline
    is kept. It never raises because of a peer and never outlasts `deadline_s`.

    Why this is enough to survive two failures. Every acknowledged record sits on
    three relays, and at most two are down at once, so for any mailbox this relay
    owns at least one holder answers. `absorb` is idempotent, so the same record
    from two peers is stored once. A peer that is itself syncing answers with what
    it has, which only ever helps.
    """
    answered: list[RelayName] = []
    stored = 0

    async def pull(peer: RelayName) -> None:
        nonlocal stored
        cursor = None
        while True:
            try:
                page = (await peers.pull_page(peer, this_relay, cursor)).value
            except RelayError:
                return  # Another holder of each record answers.
            outcomes = store.absorb(page.records)
            stored += sum(outcome is StoreOutcome.STORED for outcome in outcomes)
            store.absorb_bundles(page.bundles)
            cursor = page.next_cursor
            if cursor is None:
                answered.append(peer)
                return

    with suppress(TimeoutError):
        async with asyncio.timeout(deadline_s):
            await asyncio.gather(*(pull(peer) for peer in peers.peer_names))
    return SyncOutcome(peers_answered=len(answered), records=stored)


@dataclass(slots=True)
class RoundReport:
    """What one round did. A round that ends early counts what was done until then."""

    compared: int = 0
    """Mailboxes the peer compared with ours."""

    differing: int = 0
    given: int = 0
    """Records the peer did not have and now does."""

    taken: int = 0
    """Records we did not have and now do."""

    bundles: int = 0
    """Key bundles sent to it."""

    failed: str | None = None
    """The kind of error that ended the round early. The name of a class, so it holds
    no id."""


class Repair:
    """Comparing with one peer at a time, and copying what is missing.

    It knows how to read an answer (freeze, section 4, rules 9 to 13), so its caller
    only says which peer, and which relays can be reached.
    """

    def __init__(
        self,
        this_relay: RelayName,
        names: Sequence[RelayName],
        store: MailboxStore,
        peers: RelayPeers,
    ) -> None:
        self._this = this_relay
        self._names = tuple(names)
        self._store = store
        self._peers = peers
        self._book = ConfirmationBook(this_relay, names)

    async def round(
        self, peer: RelayName, reachable: AbstractSet[RelayName]
    ) -> RoundReport:
        """Compare everything that belongs on `peer`, and copy both ways.

        `reachable` are the peers this relay can reach. A `peer` that fails or goes
        silent ends the round normally: the next one starts again, and every step can
        be repeated.
        """
        report = RoundReport()
        held = self._store.held()
        self._book.keep_only(held)
        try:
            await self._round(peer, reachable | {self._this}, held, report)
        except RelayError as error:
            report.failed = type(error).__name__
        return report

    def under_replicated(
        self, reachable: AbstractSet[RelayName], epochs: Mapping[RelayName, Epoch]
    ) -> int:
        """`RelayStatus.under_replicated`: how many of our records are not known to be
        on three targets. `epochs` is the run each peer is in, as last seen."""
        return self._book.under_replicated(
            self._store.held(), reachable | {self._this}, epochs
        )

    # -- one round ----------------------------------------------------------

    async def _round(
        self,
        peer: RelayName,
        reachable: AbstractSet[RelayName],
        held: Mapping[MailboxId, Sequence[EnvelopeId]],
        report: RoundReport,
    ) -> None:
        mailboxes = to_compare(peer, held, self._names, reachable, self._book.full)
        users = self._store.users()
        while mailboxes or users:
            asked = mailboxes[:DIGEST_BATCH]
            reply = await self._peers.digest(
                peer,
                DigestQuery(
                    {mailbox: mailbox_digest(held[mailbox]) for mailbox in asked},
                    users[:DIGEST_BATCH],
                ),
            )
            answer = reply.value
            # An absent mailbox was not compared, because the answer was full (rule 11).
            absent = [
                m for m in asked if m not in answer.equal and m not in answer.differing
            ]
            if asked and len(absent) == len(asked):
                report.failed = "ComparedNothing"  # it compares at least one, always
                return
            report.compared += len(asked) - len(absent)
            mailboxes = absent + mailboxes[DIGEST_BATCH:]
            users = users[DIGEST_BATCH:]
            for mailbox in asked:
                if mailbox in answer.equal:
                    # Only what the digest covered, not what arrived since (rule 10).
                    self._book.confirm(peer, reply.epoch, mailbox, held[mailbox])
                    self._book.made_room(peer, mailbox)
            await self._settle(peer, reply, asked, held, reachable, report)

    async def _settle(
        self,
        peer: RelayName,
        reply: PeerReply[DigestAnswer],
        asked: Sequence[MailboxId],
        held: Mapping[MailboxId, Sequence[EnvelopeId]],
        reachable: AbstractSet[RelayName],
        report: RoundReport,
    ) -> None:
        """Copy what one answer says is missing. First give, then take.

        `held` is what we had when we asked.
        """
        give: list[Record] = []
        ask: list[tuple[MailboxId, list[EnvelopeId]]] = []
        for mailbox in asked:
            theirs = reply.value.differing.get(mailbox)
            if theirs is None:
                continue
            report.differing += 1
            self._book.confirm(peer, reply.epoch, mailbox, theirs)  # rule 12
            chosen = targets(
                mailbox, self._names, reachable, self._book.full, trying=peer
            )
            missing = difference(
                self._store.ids(mailbox), theirs, we_belong=self._this in chosen
            )
            if not missing.give:
                self._book.made_room(peer, mailbox)
            give += self._store.records(mailbox, missing.give)
            # What we had when we asked and have no more was read or has expired, and
            # the answer was made before: it must not come back.
            had = set(held[mailbox])
            ask.append((mailbox, [e for e in missing.ask if e not in had]))

        bundles = self._store.bundles(reply.value.missing_users)
        await self._give(peer, give, bundles, report)
        for mailbox, ids in ask:
            for chunk in _chunks(ids, CHUNK_RECORDS):
                found = await self._peers.fetch_ids(peer, mailbox, chunk)
                outcomes = self._store.absorb(found.value)
                report.taken += outcomes.count(StoreOutcome.STORED)

    async def _give(
        self,
        peer: RelayName,
        records: Sequence[Record],
        bundles: Mapping[UserId, bytes],
        report: RoundReport,
    ) -> None:
        taken: set[MailboxId] = set()
        refused: set[MailboxId] = set()
        for some, users in zip_longest(
            _chunks(records, CHUNK_RECORDS),
            _chunks(list(bundles), CHUNK_BUNDLES),
            fillvalue=(),
        ):
            batch = PushBatch(
                # Not what was acknowledged while the chunks before it were on their way.
                [r for r in some if self._store.has(r.mailbox_id, r.envelope_id)],
                {user: bundles[user] for user in users},
            )
            reply = await self._peers.push(peer, batch)
            report.bundles += len(batch.bundles)
            for record, outcome in zip(batch.records, reply.value, strict=True):
                if outcome.accepted:
                    report.given += outcome is StoreOutcome.STORED
                    taken.add(record.mailbox_id)
                    self._book.confirm(
                        peer, reply.epoch, record.mailbox_id, [record.envelope_id]
                    )
                elif outcome is StoreOutcome.FULL:  # offered again at the next visit
                    refused.add(record.mailbox_id)
                    self._book.refused(peer, record.mailbox_id)
        for mailbox in taken - refused:
            self._book.made_room(peer, mailbox)


Item = TypeVar("Item")


def _chunks(items: Sequence[Item], size: int) -> Iterator[Sequence[Item]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
