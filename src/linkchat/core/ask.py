"""Ask every relay the same thing at once, and keep the answers.

Most of what a client does is this, because any relay may be down and no relay knows
more than another.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

from .ports import RelayDirectory, RelayError, RelayGateway
from .types import RelayName

Answer = TypeVar("Answer")

log = logging.getLogger(__name__)


async def ask_every_relay(
    directory: RelayDirectory,
    ask: Callable[[RelayGateway], Awaitable[Answer]],
    *,
    among: Sequence[RelayName] | None = None,
) -> dict[RelayName, Answer]:
    """What each relay answered, in the order asked. One that did not has no entry.

    `among` limits it to those relays. It never raises because of a relay, and lasts as
    long as the slowest call, which the gateway limits.
    """

    async def one(name: RelayName) -> tuple[Answer] | None:
        try:
            return (await ask(directory.gateway(name)),)
        except RelayError as error:
            log.debug("%s did not answer: %s", name, type(error).__name__)
        except Exception:  # a bug with one relay must not cost the other answers
            log.exception("asking %s failed", name)
        return None

    names = tuple(directory.relay_names if among is None else among)
    answers = await asyncio.gather(*(one(name) for name in names))
    return {
        name: answer[0]
        for name, answer in zip(names, answers, strict=True)
        if answer is not None
    }
