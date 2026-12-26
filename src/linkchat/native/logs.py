"""One JSON object per log line (ADR-0028; the events are in the freeze, section 6.4).

Write an event as `log.info("ae.push", extra={"fields": {"peer": peer}})`. Never put
a mailbox id, a user id or content in the fields.
"""

from __future__ import annotations

import json
import logging

from linkchat.core.types import Epoch


class JsonLines(logging.Formatter):
    """Tracebacks are left out: an exception's text may hold a mailbox id."""

    def __init__(self, node: str, epoch: Epoch | None = None) -> None:
        super().__init__()
        self._who: dict[str, str] = {"node": node}
        if epoch is not None:
            self._who["epoch"] = f"{epoch:016x}"

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "ts": record.created,
            **self._who,
            "level": record.levelname.lower(),
            "event": record.getMessage(),
            **_error_type(record),
            **getattr(record, "fields", {}),
        }
        return json.dumps(line, default=str)


def _error_type(record: logging.LogRecord) -> dict[str, str]:
    """Which exception was logged, without its text."""
    kind = record.exc_info[0] if record.exc_info else None
    return {} if kind is None else {"error": kind.__name__}
