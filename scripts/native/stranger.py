"""A stranger on the network: neither a relay nor one of the two users.

It runs in a container of its own, and knows what anyone could: where the relays are,
and two user ids. A relay does not ask who calls, so it lets a stranger in.

    fill <from> <to> <count> <seconds>   puts junk that lives that long in the mailbox
                                         from one to the other, on every relay
    copy <from> <to>                     prints the messages that wait in it, one a line
    replay <from> <to>                   reads those lines, and stores the messages again
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from collections.abc import Iterable

from linkchat.core.client.mailbox_ids import mailbox_for
from linkchat.core.envelope import ENVELOPE_SIZE, record_id
from linkchat.core.ports import Record, RelayDirectory, RelayError
from linkchat.core.roster import Roster
from linkchat.core.types import EnvelopeId, MailboxId, RelayName, UserId
from linkchat.native.directory import connect_directory

CALLS_AT_ONCE = 8
"""To each relay. Enough to be quick, and far from the most that a relay serves."""


def junk(mailbox: MailboxId, count: int, expires_at: float) -> list[Record]:
    """Of the right size and with the right ids, or no relay would take it."""
    envelopes = [os.urandom(ENVELOPE_SIZE) for _ in range(count)]
    return [Record(mailbox, record_id(e, expires_at), e, expires_at) for e in envelopes]


async def store_everywhere(directory: RelayDirectory, records: Iterable[Record]) -> int:
    """How many copies the relays took."""
    records = tuple(records)

    async def store_on(name: RelayName) -> int:
        limit = asyncio.Semaphore(CALLS_AT_ONCE)

        async def store(record: Record) -> bool:
            async with limit:
                try:
                    return (await directory.gateway(name).store(record)).accepted
                except RelayError:  # full, most of the time
                    return False

        return sum(await asyncio.gather(*map(store, records)))

    return sum(await asyncio.gather(*map(store_on, directory.relay_names)))


async def copy(directory: RelayDirectory, mailbox: MailboxId) -> dict[EnvelopeId, Record]:
    found: dict[EnvelopeId, Record] = {}
    for name in directory.relay_names:
        for record in await directory.gateway(name).fetch(mailbox):
            found[record.envelope_id] = record
    return found


def as_line(record: Record) -> str:
    envelope = base64.b64encode(record.envelope).decode()
    return json.dumps({"envelope": envelope, "expires_at": record.expires_at})


def from_line(mailbox: MailboxId, line: str) -> Record:
    fields = json.loads(line)
    envelope = base64.b64decode(fields["envelope"])
    expires_at = fields["expires_at"]
    return Record(mailbox, record_id(envelope, expires_at), envelope, expires_at)


async def main(what: str, sender: str, recipient: str, *numbers: str) -> None:
    directory = connect_directory(Roster.parse(os.environ["LINKCHAT_RELAYS"]))
    mailbox = mailbox_for(UserId(sender), UserId(recipient))
    if what == "copy":
        for record in (await copy(directory, mailbox)).values():
            print(as_line(record))
        return
    if what == "fill":
        count, seconds = map(int, numbers)
        records = junk(mailbox, count, time.time() + seconds)
    else:
        records = [from_line(mailbox, line) for line in sys.stdin]
    print(await store_everywhere(directory, records))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
