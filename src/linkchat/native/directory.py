"""Every relay, as a client sees it: `RelayDirectory` over the transport.

A client runs no detector. What it knows about the relays is how its own last calls
went: one that did not answer is skipped for `QUARANTINE_S`, and then tried again, so
that a burst of messages does not wait for the same dead relay each time.

That only saves time. A relay skipped by mistake is one more relay that did not
answer, which every caller already handles.
"""

from __future__ import annotations

import asyncio
import logging
import os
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
    IdsDigest,
    MailboxId,
    RelayName,
    UserId,
)

from . import faults
from .bodies import Ack, Fetch, GetPrekeys, PublishPrekeys
from .contracts import ConnectDirectory, Op, Resolver
from .transport import Transport

log = logging.getLogger(__name__)

QUARANTINE_S = 3.0
"""How long a relay that did not answer is skipped."""

SILENT_S = 1.0
"""A call abandoned by its caller counts as a failure if it had waited this long.

Several callers have a limit of their own, as long as the transport's or shorter. When
theirs ends first, the call is cancelled and nobody says that the relay was silent. A
call abandoned sooner says nothing: its caller may have the answer from another relay.
"""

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
        fault_table: faults.FaultTable | None = None,
    ) -> None:
        self._names = roster.names
        self._fingerprint = roster.fingerprint
        self._clock = clock
        self._transport = Transport(
            caller=CLIENT_CALLER, resolve=resolve, tls=tls, faults=fault_table
        )
        self._skip_until: dict[RelayName, float] = {}
        self._reported: dict[RelayName, str] = {}

    @property
    def relay_names(self) -> Sequence[RelayName]:
        return self._names

    def gateway(self, name: RelayName) -> RelayGateway:
        if name not in self._names:
            raise ValueError(f"{name!r} is not in the roster")
        return Gateway(name, self)

    async def call(self, name: RelayName, op: Op, body: Any) -> Any:
        """One call, unless `name` failed a moment ago. What it returned, or raises."""
        started = self._clock.monotonic()
        if started < self._skip_until.get(name, started):
            raise RelayUnreachable(f"{name} did not answer a moment ago")
        try:
            response = await self._transport.call(name, op, body)
        except RelayUnreachable:
            self._skip(name)
            raise
        except asyncio.CancelledError:
            if self._clock.monotonic() - started >= SILENT_S:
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
        credential: Credential,
        skip: Sequence[EnvelopeId] = (),
    ) -> Sequence[Record]:
        """`credential` is not sent: reading needs no proof."""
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

    async def wait_for_mail(
        self,
        mailbox_id: MailboxId,
        credential: Credential,
        timeout_s: float,
        known: IdsDigest | None = None,
    ) -> bool:
        """Phase 1 only. It goes with the port's own."""
        raise NotImplementedError("use fetch")

    async def _call(self, op: Op, body: Any) -> Any:
        return await self._directory.call(self._name, op, body)


def connect_directory(
    roster: Roster,
    *,
    resolve: Resolver | None = None,
    tls: ssl.SSLContext | None = None,
) -> RelayDirectory:
    """Every relay, as a client sees it. Opens nothing until called.

    Raises `BadFaults`, a `ValueError`, if a fault file is configured and wrong.
    """
    return Directory(
        roster,
        resolve or roster.addresses,
        SystemClock(),
        tls=tls,
        fault_table=faults.from_env(os.environ),
    )


if TYPE_CHECKING:
    _: ConnectDirectory = connect_directory
