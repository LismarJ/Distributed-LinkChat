"""The scripts and the code must agree about where every relay is."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from linkchat.core.roster import DEFAULT_RELAY_PORT, Address, Roster

BASH = shutil.which("bash")
"""The one on the PATH. On Windows, plain `bash` would be the one of WSL."""

ENV = Path(__file__).resolve().parent.parent / "scripts" / "native" / "env.sh"

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def run(command: str, **env: str) -> str:
    assert BASH
    result = subprocess.run(
        [BASH, "-euc", f'source "$1"; {command}', "bash", str(ENV)],
        env={"PATH": "/usr/bin:/bin", **env},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_the_scripts_list_the_relays_the_code_expects() -> None:
    roster = Roster.parse(run("roster"))
    assert roster.names == Roster.default().names
    assert roster.fingerprint == Roster.default().fingerprint


def test_every_relay_has_its_own_address_on_each_network() -> None:
    entries = Roster.parse(run("roster")).entries
    assert entries[3].addresses == (
        Address("10.77.1.13", DEFAULT_RELAY_PORT),
        Address("10.77.2.13", DEFAULT_RELAY_PORT),
    )
    addresses = [address for entry in entries for address in entry.addresses]
    assert len(set(addresses)) == 2 * len(entries)


def test_the_addresses_can_be_moved_out_of_the_way() -> None:
    entries = Roster.parse(run("roster", LINKCHAT_SUBNET_PREFIX="10.99")).entries
    assert entries[0].addresses[0].host == "10.99.1.10"
