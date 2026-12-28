"""One JSON object per log line (ADR-0028; the events are in the freeze, section 6.4).

Write an event as `log.info("ae.push", extra={"fields": {"peer": peer}})`. Never put
a mailbox id, a user id or content in the fields.
"""

from __future__ import annotations

import json
import logging
import sys
import traceback

from linkchat.core.types import Epoch


def log_to_stdout(node: str, level: str, epoch: Epoch | None = None) -> None:
    """Every line of this process, of every library, in this form."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines(node, epoch))
    logging.basicConfig(level=level, handlers=[handler], force=True)


class JsonLines(logging.Formatter):
    """Of an exception, only its type and its line: its text may hold a mailbox id."""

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
            **_failure(record),
            **getattr(record, "fields", {}),
        }
        return json.dumps(line, default=str)


def _failure(record: logging.LogRecord) -> dict[str, str]:
    """Which exception was logged and the line that raised it, without its text."""
    kind, _, trace = record.exc_info or (None, None, None)
    if kind is None:
        return {}
    where = [f"{f.filename}:{f.lineno}" for f in traceback.extract_tb(trace)[-1:]]
    return {"error": kind.__name__, **({"where": where[0]} if where else {})}
