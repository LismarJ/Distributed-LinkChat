"""What the two developers build against inside `linkchat.native`. Frozen at S0.

One line divides the package. **Below it is bytes** (Dev B): frames, msgpack,
timeouts, TLS, limits, who is allowed to call. **Above it is meaning** (Dev A):
what a relay holds, when it is ready, how it repairs. Neither side needs to read
the other's code, only this file and `core/ports.py`.

    Dev A                                Dev B
    RelayNode    implements RelayService      server.py       calls it
    repair loops use RelayPeers (the port)    peers.py        implements it

The tables are data so that code reads them and tests check them, instead of two
people copying them out of a document. The body of each message, field by field,
is in docs/design/phase-2-interface-freeze.md, section 5. One rule gives most of
it: a field on the wire has the name of the Python parameter or field it carries.
"""

from __future__ import annotations

import ssl
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Protocol

from linkchat.core.constants import MAX_WAIT_S
from linkchat.core.ports import (
    BadRequest,
    BundleRejected,
    CredentialRejected,
    DigestAnswer,
    DigestQuery,
    MailboxFull,
    PullPage,
    PushBatch,
    Record,
    RelayBusy,
    RelayDirectory,
    RelayError,
    RelayPeers,
    RelayStatus,
    RelaySyncing,
    RosterMismatch,
    StoreOutcome,
    Unauthenticated,
)
from linkchat.core.roster import Address, Roster
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    Epoch,
    IdsDigest,
    MailboxId,
    RelayName,
    UserId,
)

# ---------------------------------------------------------------------------
# The wire
# ---------------------------------------------------------------------------

WIRE_VERSION = 1
"""Goes up only if an old and a new process could misunderstand each other.

A new optional field does not do that: decoders ignore fields they do not know.
"""

LENGTH_PREFIX_BYTES = 4
MAX_FRAME_BYTES = 1024 * 1024
"""The largest body, not counting the prefix. Checked before reading it."""

MAX_CURSOR_CHARS = 256

CLIENT_CALL_TIMEOUT_S = 5.0
PEER_CALL_TIMEOUT_S = 2.0
PROBE_TIMEOUT_S = 0.5
"""Each covers the whole call: connect, TLS, send and receive."""


class WorkClass(Enum):
    """Calls that share a limit, so that one kind cannot starve another."""

    CLIENT = "client"
    WAITERS = "waiters"
    PEER = "peer"
    CONTROL = "control"
    """`status` and `probe`. A probe must never queue behind a bulk `push`: it would
    miss its half second, and a relay that is only busy would be called dead."""


@dataclass(frozen=True, slots=True)
class ClassLimit:
    at_once: int
    refuse_when_full: bool
    """True: answer `busy` at once. False: wait for a place until the caller gives
    up. A parked `wait` must be refused, or queued ones use up the connections."""


CLASS_LIMITS: Mapping[WorkClass, ClassLimit] = MappingProxyType(
    {
        WorkClass.CLIENT: ClassLimit(256, refuse_when_full=False),
        WorkClass.WAITERS: ClassLimit(1_000, refuse_when_full=True),
        WorkClass.PEER: ClassLimit(16, refuse_when_full=False),
        WorkClass.CONTROL: ClassLimit(16, refuse_when_full=False),
    }
)

MAX_CONNECTIONS = 1_500
REQUEST_DEADLINE_S = 5.0
"""A connection that has not sent a whole request by then is closed."""


class ErrorCode(Enum):
    FULL = "full"
    BAD_REQUEST = "bad_request"
    SYNCING = "syncing"
    BUSY = "busy"
    CREDENTIAL = "credential"
    BUNDLE = "bundle"
    ROSTER_MISMATCH = "roster_mismatch"
    UNAUTHENTICATED = "unauthenticated"
    INTERNAL = "internal"
    """A bug in the relay. The message says nothing more; the log does."""


EXCEPTIONS: Mapping[ErrorCode, type[RelayError]] = MappingProxyType(
    {
        ErrorCode.FULL: MailboxFull,
        ErrorCode.BAD_REQUEST: BadRequest,
        ErrorCode.SYNCING: RelaySyncing,
        ErrorCode.BUSY: RelayBusy,
        ErrorCode.CREDENTIAL: CredentialRejected,
        ErrorCode.BUNDLE: BundleRejected,
        ErrorCode.ROSTER_MISMATCH: RosterMismatch,
        ErrorCode.UNAUTHENTICATED: Unauthenticated,
        ErrorCode.INTERNAL: RelayError,
    }
)
"""One to one, both ways. `RelayUnreachable` has no code because no relay sends it:
the caller's transport raises it when there is no usable answer at all."""


class Op(Enum):
    STORE = "store"
    FETCH = "fetch"
    ACK = "ack"
    WAIT = "wait"
    PUBLISH_PREKEYS = "publish_prekeys"
    GET_PREKEYS = "get_prekeys"
    STATUS = "status"
    PROBE = "probe"
    PULL = "pull"
    DIGEST = "digest"
    PUSH = "push"
    FETCH_IDS = "fetch_ids"


@dataclass(frozen=True, slots=True)
class OpSpec:
    work: WorkClass
    timeout_s: float
    relays_only: bool = False
    """The caller must be a roster relay with the same roster fingerprint."""

    errors: frozenset[ErrorCode] = frozenset()
    """What the relay itself may answer. Any operation may also answer
    `bad_request`, `busy` or `internal`, and a relays-only one `roster_mismatch` or
    `unauthenticated`."""


OPS: Mapping[Op, OpSpec] = MappingProxyType(
    {
        Op.STORE: OpSpec(
            WorkClass.CLIENT, CLIENT_CALL_TIMEOUT_S, errors=frozenset({ErrorCode.FULL})
        ),
        Op.FETCH: OpSpec(
            WorkClass.CLIENT, CLIENT_CALL_TIMEOUT_S, errors=frozenset({ErrorCode.SYNCING})
        ),
        Op.ACK: OpSpec(
            WorkClass.CLIENT,
            CLIENT_CALL_TIMEOUT_S,
            errors=frozenset({ErrorCode.CREDENTIAL}),
        ),
        Op.WAIT: OpSpec(
            # On top of the wait the caller asked for, which is at most MAX_WAIT_S.
            WorkClass.WAITERS,
            CLIENT_CALL_TIMEOUT_S,
            errors=frozenset({ErrorCode.SYNCING}),
        ),
        Op.PUBLISH_PREKEYS: OpSpec(
            WorkClass.CLIENT,
            CLIENT_CALL_TIMEOUT_S,
            errors=frozenset({ErrorCode.BUNDLE, ErrorCode.FULL}),
        ),
        Op.GET_PREKEYS: OpSpec(
            WorkClass.CLIENT, CLIENT_CALL_TIMEOUT_S, errors=frozenset({ErrorCode.SYNCING})
        ),
        Op.STATUS: OpSpec(WorkClass.CONTROL, CLIENT_CALL_TIMEOUT_S),
        Op.PROBE: OpSpec(WorkClass.CONTROL, PROBE_TIMEOUT_S, relays_only=True),
        Op.PULL: OpSpec(WorkClass.PEER, PEER_CALL_TIMEOUT_S, relays_only=True),
        Op.DIGEST: OpSpec(WorkClass.PEER, PEER_CALL_TIMEOUT_S, relays_only=True),
        Op.PUSH: OpSpec(WorkClass.PEER, PEER_CALL_TIMEOUT_S, relays_only=True),
        Op.FETCH_IDS: OpSpec(WorkClass.PEER, PEER_CALL_TIMEOUT_S, relays_only=True),
    }
)


# ---------------------------------------------------------------------------
# Dev A implements, Dev B calls
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RecordPage:
    records: Sequence[Record]
    """At most `CHUNK_RECORDS`, in id order."""

    next_cursor: str | None
    """The last id returned, or None if there is nothing after it."""


class RelayService(Protocol):
    """One relay, as the server sees it. Implemented by `RelayNode`.

    When a method is called, the server has already checked everything that does not
    need the relay's state: the frame, the types and sizes of every field, the
    limits, and that the caller of a relay-only operation is a relay with our
    roster. The relay checks the rest: whether it is ready, whether an
    acknowledgement is signed, whether a record is one.

    A `RelayError` becomes its error code. Anything else becomes `internal` and is
    logged. All methods run on the relay's one event loop. If the caller hangs up,
    the method is **cancelled**, so one that parks must clean up in `finally`.

    `probe` has no method: the server answers it with `epoch` alone.
    """

    @property
    def name(self) -> RelayName:
        """Its roster name. The server refuses a relay-only call that claims it."""
        ...

    @property
    def epoch(self) -> Epoch:
        """Chosen once, when the process starts. Stamped on every response."""
        ...

    async def store(self, record: Record) -> StoreOutcome:
        """As `RelayGateway.store`: raises for `FULL` and `INVALID`. Syncing: yes."""
        ...

    async def fetch_page(self, mailbox_id: MailboxId, cursor: str | None) -> RecordPage:
        """Unexpired records with an id after `cursor`. Syncing: `RelaySyncing`."""
        ...

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> int:
        """How many records were removed. While syncing: yes."""
        ...

    async def wait_for_mail(
        self, mailbox_id: MailboxId, timeout_s: float, known: IdsDigest
    ) -> bool:
        """As `RelayGateway.wait_for_mail`. Syncing: `RelaySyncing`."""
        ...

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        """Raises `BundleRejected`, or `MailboxFull` at `MAX_BUNDLES`. Syncing: yes."""
        ...

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        """Syncing: the bundle if it is here, otherwise `RelaySyncing`."""
        ...

    async def status(self) -> RelayStatus:
        """Always answers."""
        ...

    async def pull_page(self, for_relay: RelayName, cursor: str | None) -> PullPage:
        """While syncing: yes, with whatever is here."""
        ...

    async def digest(self, query: DigestQuery) -> DigestAnswer:
        """While syncing: yes. An honest "I hold nothing" is what gets it refilled."""
        ...

    async def push(self, batch: PushBatch) -> Sequence[StoreOutcome]:
        """One outcome per record, in order. Never raises for one bad record, and
        ignores a bad tombstone or bundle. While syncing: yes."""
        ...

    async def fetch_ids(
        self, mailbox_id: MailboxId, envelope_ids: Sequence[EnvelopeId]
    ) -> Sequence[Record]:
        """The ones still here. While syncing: yes."""
        ...


# ---------------------------------------------------------------------------
# Dev B implements, Dev A calls
#
# Written as protocols so that mypy checks the real functions. In `server.py`:
#     if TYPE_CHECKING:
#         _: StartServer = start_server
# ---------------------------------------------------------------------------

Resolver = Callable[[RelayName], Sequence[Address]]
"""Where to find a relay, asked on every connection and never cached.

`Roster.addresses` is one. Tests that let the system choose ports pass their own.
"""


class RunningServer(Protocol):
    @property
    def port(self) -> int:
        """The port actually bound, for tests that ask for port 0."""
        ...

    async def close(self) -> None:
        """Stop accepting, cancel every call in progress, and return when done."""
        ...


class StartServer(Protocol):
    """`server.start_server`."""

    async def __call__(
        self,
        service: RelayService,
        roster: Roster,
        *,
        host: str,
        port: int,
        tls: ssl.SSLContext | None = None,
    ) -> RunningServer:
        """Serve `service` until closed. Returns once it is listening."""
        ...


class ConnectPeers(Protocol):
    """`peers.connect_peers`."""

    def __call__(
        self,
        name: RelayName,
        roster: Roster,
        *,
        resolve: Resolver | None = None,
        tls: ssl.SSLContext | None = None,
    ) -> RelayPeers:
        """The other relays, as seen from `name`. Opens nothing until called."""
        ...


class ConnectDirectory(Protocol):
    """`directory.connect_directory`. Used by the client, and by `inspect`."""

    def __call__(
        self,
        roster: Roster,
        *,
        resolve: Resolver | None = None,
        tls: ssl.SSLContext | None = None,
    ) -> RelayDirectory:
        """Every relay, as a client sees it. Opens nothing until called."""
        ...


def call_timeout_s(op: Op, wait_s: float = 0.0) -> float:
    """How long a caller gives `op`. `wait_s` is what it asked `wait` to park for."""
    if not 0.0 <= wait_s <= MAX_WAIT_S:
        raise ValueError(f"a wait lasts 0 to {MAX_WAIT_S} s, not {wait_s}")
    return OPS[op].timeout_s + (wait_s if op is Op.WAIT else 0.0)
