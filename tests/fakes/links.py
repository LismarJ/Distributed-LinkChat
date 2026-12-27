"""Who can call whom in the fake cluster: the shapes a network partition can take.

A link has a direction, from the caller to the relay it calls. Nodes go by name. A
client can have any name, so a shape is a rule over names and not a table of them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

Shape = Callable[[str, str], bool]
"""(caller, callee) -> whether the call gets there."""

NEIGHBOURS = 2
"""How far a relay reaches on each side in `ring_of_majorities`."""


def whole(caller: str, callee: str) -> bool:
    """Nothing is wrong."""
    return True


def partition(groups: Iterable[Iterable[str]]) -> Shape:
    """Each group reaches only itself. Nodes in no group form one more together."""
    group_of: dict[str, int] = {}
    for number, group in enumerate(groups):
        for name in group:
            if group_of.setdefault(name, number) != number:
                raise ValueError(f"{name} is in two groups")
    return lambda caller, callee: group_of.get(caller) == group_of.get(callee)


def bridge(name: str, left: Iterable[str], right: Iterable[str]) -> Shape:
    """`left` and `right` do not reach each other. `name` reaches both."""
    one, two = frozenset(left), frozenset(right)
    if one & two or name in one | two:
        raise ValueError("a node is in two places of the bridge")
    return lambda caller, callee: (
        not ((caller in one and callee in two) or (caller in two and callee in one))
    )


def ring_of_majorities(relays: Sequence[str]) -> Shape:
    """Each relay reaches the two before it and the two after it. Clients reach all."""
    place = {name: number for number, name in enumerate(relays)}

    def reaches(caller: str, callee: str) -> bool:
        if caller not in place or callee not in place:
            return True
        ahead = (place[callee] - place[caller]) % len(relays)
        return min(ahead, len(relays) - ahead) <= NEIGHBOURS

    return reaches


class Links:
    """The shape in force, and the single links that were cut on top of it."""

    def __init__(self) -> None:
        self._shape: Shape = whole
        self._cuts: frozenset[tuple[str, str]] = frozenset()

    def set_shape(self, shape: Shape) -> None:
        """Replaces everything, the cuts too."""
        self._shape = shape
        self._cuts = frozenset()

    def cut(self, caller: str, callee: str) -> None:
        self._cuts |= {(caller, callee)}

    def open(self, caller: str, callee: str) -> bool:
        return (caller, callee) not in self._cuts and self._shape(caller, callee)
