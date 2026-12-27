"""Every relay, as a client sees it: `RelayDirectory` over the transport.

A client runs no detector. What it knows about the relays is how its own last calls
went: one that did not answer is skipped for `QUARANTINE_S`. The next call after that
sends a question to see whether it is back, and does not wait for the answer. So only
the messages sent when a relay dies wait for it.

That only saves time. A relay skipped by mistake is one more relay that did not
answer, which every caller already handles.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import ssl
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from linkchat.core.clock import SystemClock
from linkchat.core.ports import (
    Clock,
    Record,
    RelayDirectory,
    RelayError,
    RelayGateway,
    RelayStatus,
    RelayUnreachable,
    StoreOutcome,
)
from linkchat.core.roster import CLIENT_CALLER, Roster
from linkchat.core.types import (
    Credential,
    EnvelopeId,
    MailboxId,
    RelayName,
    UserId,
)

from .bodies import Ack, Fetch, GetPrekeys, PublishPrekeys
from .contracts import ConnectDirectory, Op, Resolver
from .faults import FaultTable
from .transport import Transport

log = logging.getLogger(__name__)

QUARANTINE_S = 3.0
"""How long a relay that did not answer is skipped."""

_LOGGED_ROSTER_CHARS = 32


class Directory:
    """A `RelayDirectory`. Made by `connect_directory`."""

    def __init__(
        self,
        roster: Roster,
        resolve: Resolver,
        clock: Clock,
        *,
        tls: ssl.SSLContext | None = None,
        faults: FaultTable | None = None,
    ) -> None:
        self._names = roster.names
        self._fingerprint = roster.fingerprint
        self._clock = clock
        self._transport = Transport(
            caller=CLIENT_CALLER, resolve=resolve, tls=tls, faults=faults
        )
        self._skip_until: dict[RelayName, float] = {}
        self._reported: dict[RelayName, str] = {}
        self._looks: set[asyncio.Task[None]] = set()

    @property
    def relay_names(self) -> Sequence[RelayName]:
        return self._names

    def gateway(self, name: RelayName) -> RelayGateway:
        if name not in self._names:
            raise ValueError(f"{name!r} is not in the roster")
        return Gateway(name, self)

    async def call(self, name: RelayName, op: Op, body: Any) -> Any:
        """One call, unless `name` failed a moment ago. What it returned, or raises.

        After the pause the relay may still be dead, and a dead machine does not refuse:
        it stays silent. So a question of our own goes to look, and this call fails at
        once instead of making a message wait.
        """
        if name in self._skip_until:
            if self._clock.monotonic() >= self._skip_until[name]:
                self._skip(name)  # nobody else goes to look meanwhile
                look = asyncio.create_task(self._look(name))
                self._looks.add(look)  # asyncio alone would let it be collected
                look.add_done_callback(self._looks.discard)
            raise RelayUnreachable(f"{name} did not answer a moment ago")
        return await self._ask(name, op, body)

    async def _look(self, name: RelayName) -> None:
        with contextlib.suppress(RelayError):
            await self._ask(name, Op.STATUS, None)

    async def _ask(self, name: RelayName, op: Op, body: Any) -> Any:
        """One call, and what it says about the relay."""
        try:
            response = await self._transport.call(name, op, body)
        except RelayUnreachable:
            self._skip(name)
            raise
        except RelayError:
            self._skip_until.pop(name, None)  # it refused, so it is alive
            raise
        self._skip_until.pop(name, None)
        return response.body

    def check_roster(self, name: RelayName, theirs: str) -> None:
        """Warn when a relay places mail by another roster. Once, until it changes.

        A client still reads every relay, so nothing it can reach is hidden. But its
        messages may go to relays where the others do not expect them.
        """
        if theirs != self._fingerprint and theirs != self._reported.get(name):
            fields = {"peer": name, "theirs": theirs[:_LOGGED_ROSTER_CHARS]}
            log.warning("roster.mismatch", extra={"fields": fields})
        self._reported[name] = theirs

    def _skip(self, name: RelayName) -> None:
        self._skip_until[name] = self._clock.monotonic() + QUARANTINE_S


class Gateway:
    """A `RelayGateway`: one relay. It holds nothing, so it survives any restart."""

    def __init__(self, name: RelayName, directory: Directory) -> None:
        self._name = name
        self._directory = directory

    async def store(self, record: Record) -> StoreOutcome:
        outcome: StoreOutcome = await self._call(Op.STORE, record)
        return outcome

    async def fetch(
        self,
        mailbox_id: MailboxId,
        skip: Sequence[EnvelopeId] = (),
    ) -> Sequence[Record]:
        records: Sequence[Record] = await self._call(Op.FETCH, Fetch(mailbox_id, skip))
        return records

    async def ack(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        envelope_ids: Sequence[EnvelopeId],
    ) -> None:
        await self._call(Op.ACK, Ack(mailbox_id, credential, envelope_ids))

    async def publish_prekeys(self, user_id: UserId, bundle: bytes) -> None:
        await self._call(Op.PUBLISH_PREKEYS, PublishPrekeys(user_id, bundle))

    async def get_prekeys(self, user_id: UserId) -> bytes | None:
        bundle: bytes | None = await self._call(Op.GET_PREKEYS, GetPrekeys(user_id))
        return bundle

    async def status(self) -> RelayStatus:
        status: RelayStatus = await self._call(Op.STATUS, None)
        self._directory.check_roster(self._name, status.roster_fingerprint)
        return status

    async def _call(self, op: Op, body: Any) -> Any:
        return await self._directory.call(self._name, op, body)


def connect_directory(
    roster: Roster,
    *,
    resolve: Resolver | None = None,
    tls: ssl.SSLContext | None = None,
    faults: FaultTable | None = None,
) -> RelayDirectory:
    """Every relay, as a client sees it. Opens nothing until called."""
    return Directory(
        roster, resolve or roster.addresses, SystemClock(), tls=tls, faults=faults
    )


if TYPE_CHECKING:
    _: ConnectDirectory = connect_directory
