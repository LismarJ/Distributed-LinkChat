"""The clock of every test that must not wait for time to pass."""

from __future__ import annotations


class FakeClock:
    """A `Clock` that only moves when a test moves it.

    `sleep` returns at once and advances the clock instead of waiting, so a
    seven-day message lifetime can be tested in microseconds.
    """

    def __init__(self, now: float = 1_000_000.0) -> None:
        self._now = now

    def now(self) -> float:
        return self._now

    def monotonic(self) -> float:
        return self._now

    async def sleep(self, seconds: float) -> None:
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        self._now += seconds
