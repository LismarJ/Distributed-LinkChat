"""The ports: the only way `linkchat.core` reaches anything outside itself.

Nothing in `linkchat.core` may import Ray. Phase 1 implements these ports with
Ray actor calls in `linkchat.ray_runtime`; phase 2 replaces that implementation
and leaves this file alone (ADR-0013). A fault-injecting fake implements them
for tests.

**Frozen 2026-11-12, gate G0; amended for phase 2 at blueprint step S0.** Both
work tracks are written against these signatures, so changing one blocks the
other. `tests/test_interface_freeze.py` pins them, and
docs/design/phase-2-interface-freeze.md says how to change one.

**Phase 1 leftovers.** Some members are still here only because phase 1 code calls
them. Each goes with its last caller, and none has a wire operation. Do not write
new code against them:

- S1, with Ray: `Tombstone` and everything named after it,
  `StoreOutcome.TOMBSTONED`, `RelayStatus.tombstones`.
- S3: `RelayPeers.pull` and `PullResult`.
- S5: `RelayPeers.handoff` and `Record.hint`.

Deliberately absent from this file: Ray handles, `ObjectRef`, Ray's exception
types, actor names, namespaces, and anything about how a relay is addressed.
If one of those appears here, the phase 2 migration has already started leaking.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Generic, Protocol, TypeVar, runtime_checkable

from .types import (
    Credential,
    EnvelopeId,
    Epoch,
    IdsDigest,
    MailboxDigest,
    MailboxId,
    RelayName,
    UserId,
)

T = TypeVar("T")

# ---------------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------------


class RelayError(Exception):
    """Base of every failure of a relay operation."""


class RelayUnreachable(RelayError):
    """The relay did not answer in time, or the runtime called it unavailable.

    **The operation may already have run.** Ray's documentation is explicit
    that an actor call can raise even though the call did execute, and offers
    no way to tell which happened. Never treat this as "it did not happen".

    The correct response is to retry, or to use the next relay on the
    preference list, which is safe because every relay operation is idempotent
    on the envelope id. See docs/design/fault-tolerance.md case 1.
    """


class RelayGone(RelayError):
    """The runtime confirmed this relay is dead.

    Unlike `RelayUnreachable` this is not ambiguous about liveness, but it is
    still ambiguous about whether the call ran. Treat the call as unknown and
    the relay as unusable until a later probe succeeds.

    Phase 1 only. Without Ray nobody can confirm a death, so the native runtime
    never raises this: a dead relay is a `RelayUnreachable` one.
    """


class RelaySyncing(RelayError):
    """The relay is alive but refusing client work until it has caught up.

    A relay that Ray restarted comes back with no data, so it must copy its
    share from its peers before serving anyone. Serving while empty would make
    a reader believe a mailbox is empty when it is not. Callers treat this
    exactly like `RelayUnreachable` and move to the next relay.
    """


class MailboxFull(RelayError):
    """The mailbox is at its quota, or the relay is at its total cap.

    Unlike the errors above this one is definite: the record was not stored.
    The sender keeps it in the outbox. The quota limits senders only. Repair may go
    past it, because refusing a copy of a `sent` message would leave that message on
    fewer than three relays (ADR-0033).
    """


class CredentialRejected(RelayError):
    """The caller may not read from or delete from this mailbox.

    Definite, like `MailboxFull`. Not retryable.
    """


class BundleRejected(RelayError):
    """A published bundle is malformed, or its identity key is not the user's.

    The relay keeps whatever it held before. Definite, like `MailboxFull`: the
    same bytes will be refused again, so retrying is pointless.
    """


class RelayBusy(RelayError):
    """The relay is at its limit for this kind of call and refused at once.

    The call did not run. Use the next relay, or try again later.
    """


class BadRequest(RelayError):
    """The relay will never accept this request: a field is malformed or too big.

    Includes a `store` whose id is not the hash of its bytes, or whose expiry is
    not a finite time within the TTL. Definite; retrying is pointless.
    """


class RosterMismatch(RelayError):
    """The other relay places mail by a different roster, so neither may help.

    Definite until an operator fixes the configuration. A probe that raises this
    counts as a miss, so a misconfigured relay never enters a target set.
    """


class Unauthenticated(RelayError):
    """A relay-only operation was called by something not proven to be a relay."""


# ---------------------------------------------------------------------------
# What crosses the boundary
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Record:
    """One stored envelope, as it travels between processes.

    `envelope` is opaque bytes of a fixed size. A relay never learns anything
    from it, and `envelope_id` is its content hash, which is what makes `store`
    idempotent.
    """

    mailbox_id: MailboxId
    envelope_id: EnvelopeId
    envelope: bytes
    expires_at: float
    """Absolute time, seconds since the epoch, set by the sender.

    A relay drops the record at this time whether or not an acknowledgement
    ever arrives. This, not acknowledgement, is the guarantee requirement R9
    rests on.
    """

    hint: RelayName | None = None
    """Phase 1 only, and never on the wire. Goes with `handoff` in S5.

    It named the primary a stand-in was covering for. In phase 2 a stand-in is a
    relay that is not in its own target set, which it can compute (ADR-0024).
    """


@dataclass(frozen=True, slots=True)
class Tombstone:
    """A record that was acknowledged, remembered so it cannot come back. Phase 1.

    Phase 2 has none. A copy that comes back is offered again, the client finds its
    id in the table of seen messages, and acknowledges it again (ADR-0033).

    Needed because a copy can still arrive from a stand-in or a peer after the
    recipient acknowledged. Without the tombstone the relay would accept it and
    offer it again. Tombstones expire when the record itself would have.
    """

    mailbox_id: MailboxId
    envelope_id: EnvelopeId
    expires_at: float


class StoreOutcome(Enum):
    """What happened to one record offered to a relay. The values go on the wire."""

    STORED = "stored"

    ALREADY_PRESENT = "already_present"
    """A record with this id is here. This is how a retry succeeds."""

    TOMBSTONED = "tombstoned"
    """Phase 1. Already acknowledged, so not stored: it must not come back."""

    EXPIRED = "expired"
    """Its `expires_at` has passed, so not stored."""

    FULL = "full"
    """No room. Whoever offered it keeps its copy and tries again later.

    To a sender: the mailbox is at its quota, or the relay at its total cap. To
    another relay: the relay is at its total cap, or the mailbox at
    `MAX_LISTED_IDS`."""

    INVALID = "invalid"
    """Not a record we would ever store: see `BadRequest`."""

    @property
    def accepted(self) -> bool:
        """Whether this counts as one of the three confirmations.

        `EXPIRED` does not: nothing is held and nobody has read it. `TOMBSTONED`
        does (phase 1): the recipient already has the message.
        """
        return self in (
            StoreOutcome.STORED,
            StoreOutcome.ALREADY_PRESENT,
            StoreOutcome.TOMBSTONED,
        )


class RelayState(Enum):
    """Whether a relay will serve clients."""

    SYNCING = "syncing"
    """Started or restarted, still copying its share from peers."""

    READY = "ready"
    """Serving."""


@dataclass(frozen=True, slots=True)
class RelayStatus:
    """What a relay reports about itself, for the UI and the demonstration.

    Counts only. A relay must never put a mailbox id or any envelope content in
    anything that leaves it, because Ray forwards worker logs to the head.
    """

    name: RelayName
    state: RelayState
    records: int
    tombstones: int
    """Phase 1."""

    mailboxes: int
    hinted_records: int
    """How many records it holds for mailboxes it is not a primary of."""

    loops_last_ok: dict[str, float]
    """Per background loop, when it last completed a round.

    A loop that died silently would otherwise be invisible: an exception in an
    asyncio task does not stop the actor. See docs/design/fault-tolerance.md
    case 15.
    """

    epoch: Epoch
    """Which run of this relay is answering."""

    roster_fingerprint: str
    """`roster.roster_fingerprint` of the names this relay places by."""

    reachable: Mapping[RelayName, bool]
    """This relay's own view of every other roster relay."""

    peer_epochs: Mapping[RelayName, Epoch]
    """The last epoch it saw from each relay it has ever reached.

    Lets a script tell "repaired" from "has not noticed yet": just after a relay
    is replaced, `under_replicated` is still 0 everywhere.
    """

    under_replicated: int
    """Unexpired records held here that are not known to be on three targets.

    A target counts if it is this relay, or if it confirmed the record in its
    current epoch, however long ago. If fewer than three relays are reachable,
    every record counts.
    """


@dataclass(frozen=True, slots=True)
class PullResult:
    """What a peer sends to a relay that is catching up. Phase 1; see `PullPage`."""

    records: Sequence[Record]
    tombstones: Sequence[Tombstone]


@dataclass(frozen=True, slots=True)
class PeerReply(Generic[T]):
    """An answer from another relay, and which run of that relay gave it.

    A confirmation counts only while the relay that gave it is still the same
    process: a restarted one is empty (ADR-0026).
    """

    epoch: Epoch
    value: T


@dataclass(frozen=True, slots=True)
class PullPage:
    """One page of what the calling relay should hold."""

    records: Sequence[Record]
    bundles: Mapping[UserId, bytes]
    next_cursor: str | None
    """Pass it back for the next page. None on the last one. Opaque: only the
    relay that made it knows what is inside, and a restarted relay must accept
    one made by its predecessor or answer `BadRequest`."""


@dataclass(frozen=True, slots=True)
class DigestQuery:
    """ "Here is what I hold; tell me where you differ." At most `DIGEST_BATCH` each."""

    mailboxes: Mapping[MailboxId, MailboxDigest]
    users: Sequence[UserId] = ()
    """Users whose prekey bundle the caller has. Ids only: a relay keeps the
    bundle it already has, so there is never a difference to compare."""


@dataclass(frozen=True, slots=True)
class DigestAnswer:
    """The answer to a `DigestQuery`.

    A mailbox in neither `equal` nor `differing` was **not compared**, because the
    answer was full. Ask about it again, and do not read its absence as agreement.
    """

    equal: frozenset[MailboxId]
    """Holds exactly what the digest covered. Confirms every record the caller held
    **when it computed that digest**, not what arrived while it waited."""

    differing: Mapping[MailboxId, Sequence[EnvelopeId]]
    """Every id the answering relay holds for that mailbox, never a part of them.
    Confirms the records listed. Empty means it holds nothing."""

    missing_users: frozenset[UserId]
    """Of the users asked about, those it has no bundle for."""


@dataclass(frozen=True, slots=True)
class PushBatch:
    """What one relay gives another. Limits: the `CHUNK_*` constants."""

    records: Sequence[Record] = ()
    bundles: Mapping[UserId, bytes] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Ports
# ---------------------------------------------------------------------------


@runtime_checkable
class RelayGateway(Protocol):
    """What a client needs from **one** relay.

    Every method may raise any of the errors above. A caller must give each
    call its own timeout rather than waiting for the runtime to decide a relay
    is dead, because that verdict can take tens of seconds.
    """

    async def store(self, record: Record) -> StoreOutcome:
        """Store `record`, or do nothing if this relay already has it.

        Idempotent on `record.envelope_id`. Returns `STORED`, `ALREADY_PRESENT` or
        `EXPIRED`. **Returning is not confirming:** count the relay only if
        `outcome.accepted`.

        Accepted while the relay is syncing: the copy is real (SDD 7.1).

        Raises:
            MailboxFull, BadRequest: definite, the record was not stored.
            RelayUnreachable: unknown, retry elsewhere.
        """
        ...

    async def fetch(
        self, mailbox_id: MailboxId, credential: Credential
    ) -> Sequence[Record]:
        """Return every record this relay holds for `mailbox_id`.

        All of them, or an error. The implementation reads as many pages as it
        takes and never returns some of them: a caller that acknowledged a part
        could leave the rest behind unreadable ones for ever.

        The implementation limits each page, not the whole. Do not put one call's
        timeout around it: a full mailbox is eight pages, and on a slow link it
        would be cut off every time and never delivered.

        There is deliberately no way to ask for history: a relay can only
        return what it is currently holding, which is what makes requirement R9
        structural rather than a promise.
        """
        ...

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> None:
        """Delete these records. The only way to delete one before it expires.

        Idempotent. Acknowledging something already gone succeeds. The caller
        must have committed the messages to its own storage first, so that a
        crash between the two loses nothing.

        A relay that missed the acknowledgement still offers its copy, and may give it
        back to others through repair. The caller then acknowledges it again.

        At most `MAX_ACK_IDS` ids, or `BadRequest`. The caller splits a longer list
        **before signing**, because the signature covers the exact list. Reading
        every relay can return more than one relay's quota.

        Raises `CredentialRejected` unless `credential` is the mailbox
        recipient's signature over these ids (`core.crypto.acks`): a mailbox id
        is computable by anyone who knows both user ids, so it proves nothing.
        """
        ...

    async def wait_for_mail(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        timeout_s: float,
        known: IdsDigest | None = None,
    ) -> bool:
        """Block until this relay holds something the caller does not expect.

        `known` is `digests.ids_digest` of the records the caller expects *this*
        relay to hold: those it returned, minus those just acknowledged. If its
        unexpired records differ, the relay returns True at once. Otherwise it
        parks until a record arrives, or returns False after `timeout_s` (at most
        `MAX_WAIT_S`). None means "expect nothing", so any record returns True.

        A lost acknowledgement also makes the sets differ, so it is repeated at
        once instead of at the next message.
        """
        ...

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        """Store this user's signed prekey bundle.

        The bundle is signed by its owner, so a relay cannot substitute one.
        Republished by the owner whenever it comes online.

        Raises `BundleRejected`, keeping the bundle already held, if the bytes
        do not decode or the identity key in them does not hash to `user_id`:
        otherwise anyone could replace a user's keys with garbage and make them
        unreachable until their next republish.
        """
        ...

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        """Return a prekey bundle, or None if this relay has none for the user.

        A syncing relay that lacks it raises `RelaySyncing`, not None: None tells
        the user that their contact has never been online.
        """
        ...

    async def status(self) -> RelayStatus:
        """Report this relay's state and counters. Never raises `RelaySyncing`."""
        ...


@runtime_checkable
class RelayDirectory(Protocol):
    """Turns a relay name into something callable.

    The only object that knows how relays are addressed. In phase 1 that is a
    Ray named actor lookup; in phase 2 it is an address from the membership
    view. Nothing in the core may learn the difference.

    Not in the original design sketch, which listed three ports. It was added
    on 2026-11-12 because `RelayGateway` is per-relay and the client needs some
    way to get one, and leaving that to the caller would have put the runtime
    detail back into the core.
    """

    @property
    def relay_names(self) -> Sequence[RelayName]:
        """Every relay name in the roster, reachable or not.

        Read it once per operation and use that snapshot throughout.
        """
        ...

    def gateway(self, name: RelayName) -> RelayGateway:
        """A gateway to `name`.

        Cheap and synchronous: it resolves a name, it does not call the relay.
        Whether the returned object survives that relay being restarted is a
        runtime concern, and the implementation must handle re-resolution
        itself rather than making callers think about it.
        """
        ...


@runtime_checkable
class RelayPeers(Protocol):
    """What a relay needs from the **other** relays, to repair itself and them.

    Every method makes one call to one peer and raises the errors above. None of
    them retries, splits a batch or picks another peer: the caller decides that.
    A batch over its limit raises `ValueError` before anything is sent.
    """

    @property
    def peer_names(self) -> Sequence[RelayName]:
        """Every relay name except this one."""
        ...

    async def probe(self, peer: RelayName) -> Epoch:
        """Whether `peer` answers, has the same roster, and which run of it."""
        ...

    async def pull_page(
        self, peer: RelayName, for_relay: RelayName, cursor: str | None = None
    ) -> PeerReply[PullPage]:
        """One page of what `peer` holds that `for_relay` is a primary of.

        Also every prekey bundle. Start with no cursor and follow `next_cursor`.
        Absorb each page as it arrives, so that a deadline part way keeps what
        came before it. A syncing peer answers with what it has.
        """
        ...

    async def digest(
        self, peer: RelayName, query: DigestQuery
    ) -> PeerReply[DigestAnswer]:
        """Compare mailboxes with `peer`. Changes nothing on either side."""
        ...

    async def push(
        self, peer: RelayName, batch: PushBatch
    ) -> PeerReply[Sequence[StoreOutcome]]:
        """Give `peer` copies of records and bundles. The caller keeps its own.

        A relay never deletes a copy because another relay has one: only the
        recipient's `ack`, the expiry or a crash removes it (ADR-0033).

        One outcome per record, in the order sent. Key what you remember by
        mailbox **and** id: the same bytes can sit in two mailboxes, so an id
        alone does not say which copy was confirmed.
        """
        ...

    async def fetch_ids(
        self, peer: RelayName, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> PeerReply[Sequence[Record]]:
        """The named records, leaving out any `peer` no longer holds.

        At most `CHUNK_RECORDS` ids.
        """
        ...

    async def pull(self, peer: RelayName, for_relay: RelayName) -> PullResult:
        """Ask `peer` for everything it holds that `for_relay` should hold.

        Used by a relay that has just started or been restarted. `peer`
        computes the answer itself from the ring, which both sides know, so no
        range has to be described in the call.

        Safe to call on a peer that is itself syncing: it answers with what it
        has. Since every acknowledged record is on three relays and at most two
        can be down, at least one holder answers.
        """
        ...

    async def handoff(
        self,
        peer: RelayName,
        records: Sequence[Record],
        tombstones: Sequence[Tombstone],
    ) -> None:
        """Give `peer` records it should hold, and tombstones it may have missed.

        Used by a stand-in returning records to a primary that is back, and by
        a primary pushing to a relay that joined its set. The sender deletes its
        own copy of a handed-off record only once this call has succeeded; if it
        raises, the copy stays and the attempt is repeated. Raises `MailboxFull`
        if `peer` did not take every record.
        """
        ...


@runtime_checkable
class Clock(Protocol):
    """Time, as a port, so that expiry can be tested without waiting for it."""

    def now(self) -> float:
        """Seconds since the epoch, UTC.

        Each relay reads its own clock and compares it against the absolute
        `expires_at` the sender set, so a relay whose clock runs fast expires
        records early. Accepted for phase 1; see fault-tolerance.md case 10.
        """
        ...

    def monotonic(self) -> float:
        """A steadily increasing counter, for measuring durations.

        Unlike `now`, this is not comparable across processes and bears no
        relation to the wall clock; it only ever moves forward. Used where code
        times how long something took (a spike measurement, a backoff) and must
        not be fooled by the wall clock being adjusted. Folded in from the other
        interface draft during the 2026-11-15 reconciliation.
        """
        ...

    async def sleep(self, seconds: float) -> None:
        """Yield for `seconds`. A fake clock returns at once and advances `now`."""
        ...
