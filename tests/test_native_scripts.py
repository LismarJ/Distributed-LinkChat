"""The scripts and the code must agree about where every relay is."""

from __future__ import annotations

import itertools
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from linkchat.core.roster import (
    DEFAULT_RELAY_NAMES,
    DEFAULT_RELAY_PORT,
    Address,
    Roster,
)
from linkchat.native.faults import FaultTable

BASH = shutil.which("bash")
"""The one on the PATH. On Windows, plain `bash` would be the one of WSL."""

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts" / "native"
ENV = SCRIPTS / "env.sh"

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


def test_the_certificates_are_made_when_called_by_an_absolute_path(
    tmp_path: Path,
) -> None:
    """`pwd` in Git Bash prints /c/..., which Python on Windows cannot open."""
    assert BASH
    subprocess.run(
        [BASH, "-c", 'exec bash "$(cd "$1" && pwd)/certs.sh"', "bash", str(SCRIPTS)],
        env={**os.environ, "LINKCHAT_CERTS_ROOT": tmp_path.as_posix()},
        check=True,
    )
    assert (tmp_path / "clients" / "ca.pem").is_file()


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


def test_another_prefix_is_a_system_with_nothing_in_common() -> None:
    """The scenarios rely on it: they delete the users of the system they start."""
    names = '"$LABEL" "$(relay_name 0)" "$(client_name 0)"'
    command = f'printf "%s\\n" {names}'
    ours = run(command).splitlines()
    tests = run(command, LINKCHAT_PREFIX="other").splitlines()
    assert len(ours) == len(tests) == 3
    assert not set(ours) & set(tests)
    assert "${PREFIX}-native-client-" in (SCRIPTS / "up-client.sh").read_text()


# -- partition.sh, with the fault file ------------------------------------------

CLIENTS = ("linkchat-client-0", "linkchat-client-1")


def partition(folder: Path, *nodes: str) -> subprocess.CompletedProcess[str]:
    assert BASH
    return subprocess.run(
        [BASH, str(SCRIPTS / "partition.sh"), *nodes],
        env={"PATH": "/usr/bin:/bin", "LINKCHAT_FAULTS_DIR": str(folder)},
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "arguments, side",
    [
        (["0", "1", CLIENTS[1]], {*DEFAULT_RELAY_NAMES[:2], CLIENTS[1]}),
        ([DEFAULT_RELAY_NAMES[3]], {DEFAULT_RELAY_NAMES[3]}),
        ([CLIENTS[0]], {CLIENTS[0]}),
        ([str(n) for n in range(7)], set(DEFAULT_RELAY_NAMES)),
    ],
)
def test_partition_cuts_every_call_between_the_sides_and_no_other(
    tmp_path: Path, arguments: list[str], side: set[str]
) -> None:
    result = partition(tmp_path, *arguments)
    assert result.returncode == 0, result.stderr

    everyone = (*DEFAULT_RELAY_NAMES, *CLIENTS)
    for caller, relay in itertools.product(everyone, DEFAULT_RELAY_NAMES):
        fate = FaultTable(tmp_path / "faults.json", caller).fate_of_call(relay)
        assert bool(fate.deliveries) == ((caller in side) == (relay in side))


def test_every_container_may_read_the_fault_file(tmp_path: Path) -> None:
    """The programs in them do not run as the user who writes it."""
    assert partition(tmp_path, "0").returncode == 0
    assert (tmp_path / "faults.json").stat().st_mode & 0o004


def test_healing_leaves_no_rule(tmp_path: Path) -> None:
    partition(tmp_path, "0")
    run("write_faults '[]'", LINKCHAT_FAULTS_DIR=str(tmp_path))
    assert (tmp_path / "faults.json").read_text().strip() == "[]"


@pytest.mark.parametrize("nodes", [[], ["7"], ["linkchat-relay-9"], ["0", "nobody"]])
def test_a_wrong_name_changes_nothing(tmp_path: Path, nodes: list[str]) -> None:
    assert partition(tmp_path, *nodes).returncode == 64
    assert not (tmp_path / "faults.json").exists()
