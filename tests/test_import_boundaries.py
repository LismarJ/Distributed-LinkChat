"""Which part of the program may use which.

The client is built on the cryptography, and never the other way round. A relay and a
client are two programs: each one loads its own code and what both share, so that a
change in one cannot stop the other from starting.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"

RELAY = """
import linkchat.native.__main__
from linkchat.native.settings import for_relay
for_relay({"LINKCHAT_NODE_NAME": "linkchat-relay-0"})
"""
CLIENT = """
import linkchat.client_app.__main__
from linkchat.native.settings import for_client
for_client({})
"""
PRINT_WHAT_IS_LOADED = """
import sys
print(*sys.modules, sep="\\n")
"""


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


def importers(package: str, forbidden: str) -> dict[str, list[str]]:
    """The files of `package` that import `forbidden`, and what each one takes."""
    sources = sorted((SRC / "linkchat" / package).rglob("*.py"))
    assert sources, f"{package} is missing; update this test if it moved"
    found = {path.name: within(imports_of(path), forbidden) for path in sources}
    return {name: taken for name, taken in found.items() if taken}


def loaded_by(program: str) -> set[str]:
    """What a new process has loaded once `program` has read its settings."""
    done = subprocess.run(
        [sys.executable, "-c", program + PRINT_WHAT_IS_LOADED],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(SRC)},
        timeout=60,
    )
    return set(done.stdout.split())


@pytest.mark.parametrize(
    ("package", "forbidden"),
    [
        ("core/crypto", "linkchat.core.client"),
        ("core", "linkchat.native"),
        ("core", "linkchat.client_app"),
    ],
)
def test_a_lower_layer_does_not_import_a_higher_one(package: str, forbidden: str) -> None:
    offenders = importers(package, forbidden)

    assert not offenders, f"{package} must not import {forbidden}: {offenders}"


def test_in_native_only_the_settings_import_the_client() -> None:
    """Also inside a function, where a relay would load it only when it runs."""
    assert set(importers("native", "linkchat.core.client")) == {"settings.py"}


def test_imports_are_found_in_every_form() -> None:
    """Guard the guard: a search that finds nothing would pass the test above."""
    relay = imports_of(SRC / "linkchat" / "native" / "relay.py")
    settings = imports_of(SRC / "linkchat" / "native" / "settings.py")

    assert "linkchat.core.mailbox" in relay  # from linkchat.core.mailbox import ...
    assert "linkchat.native.visits" in relay  # from .visits import ...
    assert "linkchat.native.tls" in settings  # from . import tls


def test_a_relay_loads_nothing_of_the_client() -> None:
    loaded = loaded_by(RELAY)

    assert "linkchat.core.mailbox" in loaded  # it did start, and this is a relay
    assert within(loaded, "linkchat.core.client") == []
    assert within(loaded, "linkchat.client_app") == []
    assert "sqlite3" not in loaded, "only the history of a client needs a database"


def test_a_client_loads_nothing_of_the_relay() -> None:
    loaded = loaded_by(CLIENT)

    assert "linkchat.core.client.client" in loaded  # it did start, and this is a client
    relay_only = {
        "linkchat.native.inspection",
        "linkchat.native.peers",
        "linkchat.native.reachability",
        "linkchat.native.relay",
        "linkchat.native.server",
        "linkchat.native.visits",
        "linkchat.core.digests",
        "linkchat.core.loops",
        "linkchat.core.mailbox",
        "linkchat.core.repair",
        "linkchat.core.repair_plan",
    }
    assert loaded & relay_only == set()
