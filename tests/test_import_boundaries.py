"""Which part of the program may use which.

The client is built on the cryptography, and never the other way round.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"


def imports_of(path: Path) -> set[str]:
    """Every module that `path` names in an import, wherever the import is.

    `from a import b` gives both `a` and `a.b`, because `b` can be a module.
    """
    package = path.relative_to(SRC).parent.parts
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            above = package[: len(package) - node.level + 1] if node.level else ()
            base = ".".join([*above, *([node.module] if node.module else [])])
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names)
    return found


def within(modules: set[str], package: str) -> list[str]:
    return sorted(m for m in modules if m == package or m.startswith(f"{package}."))


@pytest.mark.parametrize(
    ("package", "forbidden"),
    [
        ("core/crypto", "linkchat.core.client"),
        ("core", "linkchat.native"),
        ("core", "linkchat.client_app"),
    ],
)
def test_a_lower_layer_does_not_import_a_higher_one(package: str, forbidden: str) -> None:
    sources = sorted((SRC / "linkchat" / package).rglob("*.py"))
    assert sources, f"{package} is missing; update this test if it moved"

    offenders = {
        path.name: wrong
        for path in sources
        if (wrong := within(imports_of(path), forbidden))
    }

    assert not offenders, f"{package} must not import {forbidden}: {offenders}"


def test_imports_are_found_in_every_form() -> None:
    """Guard the guard: a search that finds nothing would pass the test above."""
    relay = imports_of(SRC / "linkchat" / "native" / "relay.py")
    settings = imports_of(SRC / "linkchat" / "native" / "settings.py")

    assert "linkchat.core.mailbox" in relay  # from linkchat.core.mailbox import ...
    assert "linkchat.native.visits" in relay  # from .visits import ...
    assert "linkchat.native.tls" in settings  # from . import tls
