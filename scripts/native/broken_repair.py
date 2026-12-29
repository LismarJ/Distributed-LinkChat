"""A relay whose repair fails every time, for the scenario `task-failure`.

Everything else in it is the real relay.
"""

from __future__ import annotations

import asyncio

from linkchat.core.types import RelayName
from linkchat.native.__main__ import main
from linkchat.native.relay import RelayNode

PAUSE_S = 1.5
"""Before each failure. A relay gives up after ten in a row, and the scenario needs it
to live long enough to take messages."""


async def _fail(_: RelayNode, peer: RelayName) -> None:
    await asyncio.sleep(PAUSE_S)
    raise RuntimeError(f"the visit to {peer} is broken on purpose")


if __name__ == "__main__":
    RelayNode._visit = _fail  # type: ignore[method-assign, assignment]
    raise SystemExit(main(["relay"]))
