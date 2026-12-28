"""What a relay actually holds. Task R2.

Plain Python, no network, no disk. A relay process wraps one of these and
supplies the transport. Everything a relay keeps is here, envelopes and key bundles,
with the rules for what gets in, how long it stays and what another relay is given.

Four rules shape the whole thing, and each exists because of a failure we
cannot otherwise survive.

**Storing is idempotent.** A record is named by the hash of its content, so
storing it twice is indistinguishable from storing it once. This is what makes
it safe to retry a call whose answer was lost: the relay may have stored the
record, and the caller has no way to tell (fault-tolerance.md case 1).

**Only real envelopes get in.** Every one has the same size, and an id that is the
hash of its bytes. Otherwise junk stored under the id of a real record would keep
that record out, and would count as one of its copies (SDD section 7.14).

**Acknowledging deletes.** Nothing is remembered about a deleted record: a copy
that arrives later is offered again, and the reader recognises it and
acknowledges it again (ADR-0033).

**Everything expires on its own.** A record is dropped at its `expires_at`
whether or not anyone acknowledged it. Acknowledgement is best effort;
expiry is the guarantee, and it is the one requirement R9 rests on. No other
process has to be alive or reachable for it to happen.

There is deliberately no operation that returns anything already acknowledged
or expired. A relay cannot reconstruct a conversation because it cannot be
asked to.
"""

from __future__ import annotations

import heapq
import logging
import math
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace

from .constants import (
    CHUNK_BUNDLES,
    CHUNK_RECORDS,
    CLOCK_GRACE_S,
    MAX_BUNDLES,
    MAX_LISTED_IDS,
    MESSAGE_TTL_S,
)
from .crypto.bundle import check_published_bundle
from .digests import mailbox_digest
from .envelope import ENVELOPE_SIZE, envelope_id
from .ports import (
    BadRequest,
    BundleRejected,
    Clock,
    DigestAnswer,
    DigestQuery,
    MailboxFull,
    PullPage,
    Record,
    StoreOutcome,
)
from .ring import is_primary
from .types import EnvelopeId, MailboxId, RelayName, UserId

log = logging.getLogger(__name__)

DEFAULT_MAX_RECORDS_PER_MAILBOX = 1_000
"""Provisional. Caps how much one recipient's absence can cost a relay.

A sender hitting this keeps the message in its outbox and retries, so the
message is delayed rather than lost. It trades against the TTL of ADR-0006:
a longer TTL means more records per mailbox for the same traffic.
"""

DEFAULT_MAX_RECORDS_TOTAL = 50_000
"""Provisional. At the 4 KiB envelope budget this is about 200 MB of payload.

Exists so that a relay refuses work before it is killed for lack of memory. Being
refused is a delay; being killed loses every mailbox the relay held and forces
a full resync.
"""

MAX_RECORD_LIFE_S = MESSAGE_TTL_S + CLOCK_GRACE_S
"""The furthest expiry a relay accepts from a client, from now. SDD section 7.7.

The sender chooses `expires_at`, so without this a faulty or hostile client could
have a relay keep something for years, against requirement R9. Copies between
relays are not checked again: they passed this on the way in, and a second check
against a slower clock would refuse a record that is already `sent`.
"""


@dataclass(frozen=True, slots=True)
class StoreCounts:
    """A snapshot for `RelayStatus`. Counts only: never an id, never content."""

    records: int = 0
    mailboxes: int = 0
    hinted_records: int = 0


@dataclass(slots=True)
class _Mailbox:
    records: dict[EnvelopeId, Record] = field(default_factory=dict)

    def empty(self) -> bool:
        return not self.records


def _is_genuine(record: Record) -> bool:
    """Whether its envelope has the one size there is, and its id is the right one."""
    return (
        len(record.envelope) == ENVELOPE_SIZE
        and envelope_id(record.envelope) == record.envelope_id
    )


class MailboxStore:
    """One relay's memory of what it is holding.

    Not thread safe, and does not need to be: a relay process uses it from
    one event loop. Every method here is synchronous and returns without
    awaiting, so no other coroutine can observe it half way through a change.
    """

    def __init__(
        self,
        relay: RelayName,
        names: Sequence[RelayName],
        clock: Clock,
        *,
        max_records_per_mailbox: int = DEFAULT_MAX_RECORDS_PER_MAILBOX,
        max_records_total: int = DEFAULT_MAX_RECORDS_TOTAL,
    ) -> None:
        if relay not in names:
            raise ValueError(f"{relay!r} is not one of {tuple(names)}")
        self.relay = relay
        self._names = tuple(names)
        self._clock = clock
        self._max_per_mailbox = max_records_per_mailbox
        self._max_total = max_records_total

        self._mailboxes: dict[MailboxId, _Mailbox] = {}
        self._record_count = 0
        self._bundles: dict[UserId, bytes] = {}

    # -- writing ------------------------------------------------------------

    def store(self, record: Record) -> StoreOutcome:
        """Take a record from a client, or say why not. Never raises on a refusal.

        Expiry is checked before capacity, so that a relay at its cap still refuses
        junk for the honest reason.
        """
        return self._take(
            record,
            latest=self._clock.now() + MAX_RECORD_LIFE_S,
            per_mailbox=self._max_per_mailbox,
        )

    def _take(self, record: Record, *, latest: float, per_mailbox: int) -> StoreOutcome:
        if not _is_genuine(record):
            fields = {"envelope": record.envelope_id[:8]}
            log.warning("store.bad_id", extra={"fields": fields})
            return StoreOutcome.INVALID

        now = self._clock.now()
        mailbox = self._mailboxes.get(record.mailbox_id)

        # NaN and infinity would never expire. NaN also passes a ">" check, because
        # every comparison with it is false.
        if not math.isfinite(record.expires_at) or record.expires_at > latest:
            return StoreOutcome.INVALID

        if record.expires_at <= now:
            return StoreOutcome.EXPIRED

        if mailbox is not None and record.envelope_id in mailbox.records:
            return StoreOutcome.ALREADY_PRESENT

        if self._record_count >= self._max_total:
            return StoreOutcome.FULL
        if mailbox is not None and len(mailbox.records) >= per_mailbox:
            return StoreOutcome.FULL

        if mailbox is None:
            mailbox = self._mailboxes.setdefault(record.mailbox_id, _Mailbox())

        mailbox.records[record.envelope_id] = record
        self._record_count += 1
        return StoreOutcome.STORED

    def ack(self, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]) -> int:
        """Delete these records. Returns how many were actually removed.

        Idempotent: a repeated acknowledgement removes nothing and returns 0,
        which is a success.
        """
        mailbox = self._mailboxes.get(mailbox_id)
        if mailbox is None:
            return 0
        removed = sum(
            mailbox.records.pop(envelope_id, None) is not None
            for envelope_id in envelope_ids
        )
        self._record_count -= removed
        self._drop_if_empty(mailbox_id)
        return removed

    def absorb(self, records: Sequence[Record]) -> list[StoreOutcome]:
        """Take what a peer sent us. One outcome per record, in order.

        The sender's limit does not apply: a relay that refused a copy of a `sent`
        message would leave it on fewer than three relays. A mailbox still holds
        at most `MAX_LISTED_IDS`.
        """
        return [
            self._take(record, latest=math.inf, per_mailbox=MAX_LISTED_IDS)
            for record in records
        ]

    def forget_record(self, mailbox_id: MailboxId, envelope_id: EnvelopeId) -> bool:
        """Drop one record. Returns whether it was here."""
        mailbox = self._mailboxes.get(mailbox_id)
        if mailbox is None or mailbox.records.pop(envelope_id, None) is None:
            return False
        self._record_count -= 1
        self._drop_if_empty(mailbox_id)
        return True

    # -- reading ------------------------------------------------------------

    def fetch(
        self, mailbox_id: MailboxId, skip: Sequence[EnvelopeId] = ()
    ) -> list[Record]:
        """The next `CHUNK_RECORDS` records of a mailbox, oldest expiry first.

        The skipped ids are left out before counting, so records the reader cannot
        open never hide the ones behind them.
        """
        unwanted = set(skip)
        wanted = [r for r in self._live(mailbox_id) if r.envelope_id not in unwanted]
        wanted.sort(key=lambda r: (r.expires_at, r.envelope_id))
        return wanted[:CHUNK_RECORDS]

    def ids(self, mailbox_id: MailboxId) -> list[EnvelopeId]:
        """The ids of every unexpired record of a mailbox."""
        return [record.envelope_id for record in self._live(mailbox_id)]

    def mailboxes(self) -> list[MailboxId]:
        """Every mailbox with at least one unexpired record."""
        return [mailbox_id for mailbox_id in self._mailboxes if self._live(mailbox_id)]

    def _live(self, mailbox_id: MailboxId) -> list[Record]:
        """Filtered here as well as swept on a timer, so that nothing past its
        time is served just because the sweeper has not run yet."""
        mailbox = self._mailboxes.get(mailbox_id)
        if mailbox is None:
            return []
        now = self._clock.now()
        return [record for record in mailbox.records.values() if record.expires_at > now]

    def has(self, mailbox_id: MailboxId, envelope_id: EnvelopeId) -> bool:
        mailbox = self._mailboxes.get(mailbox_id)
        return mailbox is not None and envelope_id in mailbox.records

    def records(
        self, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> list[Record]:
        """The named records, leaving out any that are not here."""
        wanted = set(envelope_ids)
        return [r for r in self._live(mailbox_id) if r.envelope_id in wanted]

    # -- key bundles --------------------------------------------------------

    def put_bundle(self, user_id: UserId, bundle: bytes) -> None:
        """Keep a user's key bundle, in place of the one we had.

        Raises `BundleRejected` if it is not that user's, and `MailboxFull` for a
        new user when we keep `MAX_BUNDLES`.
        """
        check_published_bundle(user_id, bundle)
        if user_id not in self._bundles and len(self._bundles) >= MAX_BUNDLES:
            raise MailboxFull(f"{self.relay} keeps no more bundles")
        self._bundles[user_id] = bundle

    def bundle(self, user_id: UserId) -> bytes | None:
        return self._bundles.get(user_id)

    def absorb_bundles(self, bundles: Mapping[UserId, bytes]) -> None:
        """Take what a peer sent us that is genuine and that we do not have."""
        for user_id, bundle in bundles.items():
            if user_id not in self._bundles:
                with suppress(BundleRejected, MailboxFull):
                    self.put_bundle(user_id, bundle)

    # -- what other relays ask for ------------------------------------------

    def share_for(
        self,
        relay: RelayName,
        *,
        after: tuple[str, str] = ("", ""),
        limit: int | None = None,
    ) -> list[Record]:
        """What we hold that `relay` ought to hold too, by mailbox and envelope id.

        `after` is the (mailbox, envelope id) to start behind, and `limit` the most
        to return.

        This is what a relay coming back from a restart asks its peers for. The
        asking relay does not describe what it wants: both sides compute
        placement from the same fixed relay set, so the peer works out the
        answer itself.

        Includes records this relay is holding as a stand-in, because a
        stand-in is often the only copy a restarted primary can get. **The hint is
        cleared on the way out:** the record is the primary's own, and with a hint
        its handoff loop would give it away and forget it.
        """
        found: list[Record] = []
        for mailbox_id in sorted(m for m in self._mailboxes if m >= after[0]):
            if limit is not None and len(found) >= limit:
                break
            if is_primary(relay, mailbox_id, self._names):
                behind = [
                    record
                    for record in self._live(mailbox_id)
                    if (mailbox_id, record.envelope_id) > after
                ]
                found += sorted(behind, key=lambda r: r.envelope_id)
        return [replace(r, hint=None) if r.hint else r for r in found[:limit]]

    def page_for(self, relay: RelayName, cursor: str | None) -> PullPage:
        """The next records of its share, and the next bundles, after `cursor`.

        The cursor names the last key sent, not a position, so what is acknowledged
        or expires between two pages hides nothing that comes after it.

        Raises `BadRequest` for a cursor that no relay could have made.
        """
        parts = ["", "", ""] if cursor is None else cursor.split(".")
        if len(parts) != 3:
            raise BadRequest("not a cursor")
        mailbox_id, eid, user_id = parts
        records = self.share_for(relay, after=(mailbox_id, eid), limit=CHUNK_RECORDS + 1)
        users = heapq.nsmallest(
            CHUNK_BUNDLES + 1, (user for user in self._bundles if user > user_id)
        )
        more = len(records) > CHUNK_RECORDS or len(users) > CHUNK_BUNDLES
        records, users = records[:CHUNK_RECORDS], users[:CHUNK_BUNDLES]
        if records:
            mailbox_id, eid = records[-1].mailbox_id, records[-1].envelope_id
        if users:
            user_id = users[-1]
        return PullPage(
            records=records,
            bundles={user: self._bundles[user] for user in users},
            next_cursor=f"{mailbox_id}.{eid}.{user_id}" if more else None,
        )

    def compare(self, query: DigestQuery) -> DigestAnswer:
        """What we hold of what a peer holds. Changes nothing.

        A mailbox is listed whole or left out, and the first always fits: no mailbox
        holds more than `MAX_LISTED_IDS`.
        """
        equal: set[MailboxId] = set()
        differing: dict[MailboxId, Sequence[EnvelopeId]] = {}
        room = MAX_LISTED_IDS
        for mailbox_id, theirs in query.mailboxes.items():
            held = self.ids(mailbox_id)
            if mailbox_digest(held) == theirs:
                equal.add(mailbox_id)
            elif len(held) <= room:
                differing[mailbox_id] = held
                room -= len(held)
        missing = frozenset(query.users).difference(self._bundles)
        return DigestAnswer(frozenset(equal), differing, missing)

    # -- standing in for a primary (phase 1, goes in S5) --------------------

    def clear_hint(self, mailbox_id: MailboxId, envelope_id: EnvelopeId) -> bool:
        """Keep a record, but stop treating it as held for someone else.

        For a record hinted at *this* relay, which is a record we are a primary
        of and should hold as our own. The handoff loop calls this instead of
        handing the record over, so that it stops rescanning it every round.
        Returns whether a hint was actually cleared.
        """
        mailbox = self._mailboxes.get(mailbox_id)
        if mailbox is None:
            return False
        record = mailbox.records.get(envelope_id)
        if record is None or record.hint is None:
            return False
        mailbox.records[envelope_id] = replace(record, hint=None)
        return True

    def hinted_for(self, primary: RelayName) -> list[Record]:
        """Records we are holding on behalf of `primary`, to hand back."""
        now = self._clock.now()
        return [
            record
            for mailbox in self._mailboxes.values()
            for record in mailbox.records.values()
            if record.hint == primary and record.expires_at > now
        ]

    def hinted_primaries(self) -> set[RelayName]:
        """Which primaries we are currently covering for.

        The handoff loop walks these rather than every mailbox, so a relay with
        nothing hinted does no work.
        """
        return {
            record.hint
            for mailbox in self._mailboxes.values()
            for record in mailbox.records.values()
            if record.hint is not None
        }

    # -- forgetting ---------------------------------------------------------

    def expire(self) -> int:
        """Drop everything past its time. Returns how many records.

        Called on a timer by the relay. Nothing else has to be alive for this to
        work, which is what makes the retention promise structural.
        """
        now = self._clock.now()
        # A scan, not an index: an index would keep an entry for every record that
        # was acknowledged. At `DEFAULT_MAX_RECORDS_TOTAL` it takes about 4 ms.
        due = [
            (mailbox_id, eid)
            for mailbox_id, mailbox in self._mailboxes.items()
            for eid, record in mailbox.records.items()
            if record.expires_at <= now
        ]
        for mailbox_id, eid in due:
            self.forget_record(mailbox_id, eid)
        return len(due)

    def _drop_if_empty(self, mailbox_id: MailboxId) -> None:
        mailbox = self._mailboxes.get(mailbox_id)
        if mailbox is not None and mailbox.empty():
            del self._mailboxes[mailbox_id]

    # -- reporting ----------------------------------------------------------

    def counts(self) -> StoreCounts:
        return StoreCounts(
            records=self._record_count,
            mailboxes=len(self._mailboxes),
            # What we hold as a stand-in. A phase 2 sender sets no hint.
            hinted_records=sum(
                len(mailbox.records)
                for mailbox_id, mailbox in self._mailboxes.items()
                if not is_primary(self.relay, mailbox_id, self._names)
            ),
        )

    def __len__(self) -> int:
        return self._record_count
