"""Who can pass for a relay, over real TLS connections on this computer."""

from __future__ import annotations

import asyncio
import datetime
import shutil
import ssl
import stat
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import certs
import pytest

from linkchat.client_app import __main__ as client_program
from linkchat.core.ports import RelayError, RelayUnreachable, Unauthenticated
from linkchat.core.roster import CLIENT_CALLER, Address
from linkchat.core.types import RelayName
from linkchat.native import __main__ as program
from linkchat.native import inspection, server, tls
from linkchat.native.contracts import OPS, Op
from linkchat.native.peers import connect_peers
from linkchat.native.server import start_server
from linkchat.native.settings import BadSetting, for_client, for_inspect, for_relay
from linkchat.native.transport import Transport

from .test_native_server import ME, OTHER, ROSTER, Relay
from .test_native_wire import REQUESTS

RELAYS_ONLY = [op for op in Op if OPS[op].relays_only]
FOR_ANYONE = [op for op in Op if not OPS[op].relays_only]


@pytest.fixture(scope="module")
def ours(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The certificates of the relays of `ROSTER`."""
    folder = tmp_path_factory.mktemp("ours")
    certs.issue(folder, ROSTER.names)
    return folder


@pytest.fixture(scope="module")
def forged(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The same names, signed by an authority that anyone can make."""
    folder = tmp_path_factory.mktemp("forged")
    certs.issue(folder, ROSTER.names)
    return folder


@pytest.fixture
def relay() -> Relay:
    return Relay()


@asynccontextmanager
async def serving(relay: Relay, context: ssl.SSLContext | None) -> AsyncIterator[Address]:
    server = await start_server(relay, ROSTER, host="127.0.0.1", port=0, tls=context)
    try:
        yield Address("127.0.0.1", server.port)
    finally:
        await server.close()


def calling(
    address: Address, context: ssl.SSLContext | None, caller: str = CLIENT_CALLER
) -> Transport:
    return Transport(
        caller=caller,
        resolve=lambda _: [address],
        roster=ROSTER.fingerprint,
        tls=context,
    )


def with_certificate_of(folder: Path, name: str, *, trusting: Path) -> ssl.SSLContext:
    """A caller that shows what is in `folder`, and accepts the authority `trusting`."""
    context = tls.for_caller(trusting / "clients")
    context.load_cert_chain(folder / name / "relay.pem", folder / name / "relay.key")
    return context


# -- who may call -------------------------------------------------------------------


@pytest.mark.parametrize("op", Op)
async def test_a_relay_calls_another(ours: Path, relay: Relay, op: Op) -> None:
    peers = tls.for_relay(ours / OTHER, OTHER).peers
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        response = await calling(address, peers, OTHER).call(ME, op, REQUESTS[op])
    assert response.epoch == relay.epoch


@pytest.mark.parametrize("op", FOR_ANYONE)
async def test_a_client_needs_no_certificate(ours: Path, relay: Relay, op: Op) -> None:
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        client = calling(address, tls.for_caller(ours / "clients"))
        await client.call(ME, op, REQUESTS[op])
    assert len(relay.calls) == 1


@pytest.mark.parametrize("op", RELAYS_ONLY)
async def test_saying_the_name_of_a_relay_is_not_enough(
    ours: Path, relay: Relay, op: Op
) -> None:
    third = next(name for name in ROSTER.names if name not in (ME, OTHER))
    no_certificate = tls.for_caller(ours / "clients")
    of_another = tls.for_relay(ours / third, third).peers
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        for context in (no_certificate, of_another):
            with pytest.raises(Unauthenticated):
                await calling(address, context, OTHER).call(ME, op, REQUESTS[op])
    assert relay.calls == []


@pytest.mark.parametrize("op", [Op.STORE, Op.PUSH])
async def test_a_forged_certificate_opens_nothing(
    ours: Path, forged: Path, relay: Relay, op: Op
) -> None:
    context = with_certificate_of(forged, OTHER, trusting=ours)
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        with pytest.raises(RelayUnreachable):
            await calling(address, context, OTHER).call(ME, op, REQUESTS[op])
    assert relay.calls == []


# -- who may answer -----------------------------------------------------------------


@pytest.mark.parametrize("impostor", ["forged", "another relay", "no TLS"])
async def test_nobody_else_can_confirm_a_message(
    ours: Path, forged: Path, relay: Relay, impostor: str
) -> None:
    """Otherwise a message would be `sent` with copies that do not exist."""
    context = {
        "forged": tls.for_relay(forged / ME, ME).server,
        "another relay": tls.for_relay(ours / OTHER, OTHER).server,
        "no TLS": None,
    }[impostor]
    async with serving(relay, context) as address:
        client = calling(address, tls.for_caller(ours / "clients"))
        with pytest.raises(RelayUnreachable):
            await client.call(ME, Op.STORE, REQUESTS[Op.STORE])
    assert relay.calls == []


async def test_a_program_without_tls_gets_nothing(ours: Path, relay: Relay) -> None:
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        with pytest.raises(RelayError):
            await calling(address, None).call(ME, Op.STORE, REQUESTS[Op.STORE])
    assert relay.calls == []


async def test_a_connection_is_counted_before_its_handshake(
    ours: Path, relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Or a program that only connects could hold any number of them."""
    monkeypatch.setattr(server, "MAX_CONNECTIONS", 2)
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        silent = [await asyncio.open_connection(*address) for _ in range(3)]
        async with asyncio.timeout(1):  # far less than the handshake may take
            with suppress(ConnectionError):
                assert await silent[2][0].read() == b""
        for _, writer in silent:
            writer.close()


async def test_what_a_caller_sends_before_the_relay_starts_tls_is_not_lost(
    ours: Path, relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    start_tls = server._start_tls

    async def late(writer: asyncio.StreamWriter, context: ssl.SSLContext) -> None:
        await asyncio.sleep(0.1)  # the caller's first bytes have arrived by now
        await start_tls(writer, context)

    monkeypatch.setattr(server, "_start_tls", late)
    async with serving(relay, tls.for_relay(ours / ME, ME).server) as address:
        client = calling(address, tls.for_caller(ours / "clients"))
        await client.call(ME, Op.STORE, REQUESTS[Op.STORE])
    assert len(relay.calls) == 1


async def test_nothing_older_than_tls_1_3_is_spoken(ours: Path) -> None:
    contexts = tls.for_relay(ours / ME, ME)
    for context in (contexts.server, contexts.peers, tls.for_caller(ours / "clients")):
        assert context.minimum_version is ssl.TLSVersion.TLSv1_3


# -- a folder that cannot be used ---------------------------------------------------


def relay_env(folder: Path, name: RelayName = ME) -> dict[str, str]:
    return {
        "LINKCHAT_NODE_NAME": name,
        "LINKCHAT_RELAYS": ",".join(ROSTER.names),
        "LINKCHAT_CERTS_DIR": str(folder),
    }


def test_each_program_reads_its_certificates(ours: Path) -> None:
    env = relay_env(ours / ME)
    assert for_relay(env).tls is not None
    # A relay's folder also serves to run `inspect` in its container.
    for folder in (ours / ME, ours / "clients"):
        env = {"LINKCHAT_CERTS_DIR": str(folder)}
        assert for_client(env).tls is not None
        assert for_inspect(env).tls is not None


def test_without_the_variable_there_is_no_tls() -> None:
    env = {"LINKCHAT_NODE_NAME": ME, "LINKCHAT_RELAYS": ",".join(ROSTER.names)}
    assert for_relay(env).tls is None
    assert for_client({}).tls is None
    assert for_inspect({}).tls is None


def test_a_relay_listens_and_calls_with_its_certificates(
    ours: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: dict[str, object] = {}

    def spy(*arguments: Any, **options: Any) -> object:
        given["calls"] = options["tls"]
        return connect_peers(*arguments, **options)

    async def serve(_node: object, _roster: object, _port: int, context: object) -> int:
        given["listens"] = context
        return 0

    monkeypatch.setattr(program, "connect_peers", spy)
    monkeypatch.setattr(program, "_serve", serve)
    monkeypatch.setattr(program, "log_to_stdout", lambda *_: None)

    assert program.main(["relay"], relay_env(ours / ME)) == 0
    assert isinstance(given["calls"], ssl.SSLContext)
    assert isinstance(given["listens"], ssl.SSLContext)


@pytest.mark.parametrize("who", ["inspect", "the client"])
def test_a_program_that_calls_checks_who_answers(
    ours: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    class Reached(Exception):
        pass

    def connect_directory(*_: object, tls: object, **__: object) -> None:
        assert isinstance(tls, ssl.SSLContext)
        raise Reached

    env = {
        "LINKCHAT_CERTS_DIR": str(ours / "clients"),
        "LINKCHAT_DATA_DIR": str(tmp_path),
    }
    monkeypatch.setattr(inspection, "connect_directory", connect_directory)
    monkeypatch.setattr(client_program, "connect_directory", connect_directory)

    with pytest.raises(Reached):
        program.main(["inspect"], env) if who == "inspect" else client_program.main(env)


def refusal(folder: Path) -> str:
    with pytest.raises(BadSetting) as caught:
        for_relay(relay_env(folder))
    text = str(caught.value)
    assert text.startswith("LINKCHAT_CERTS_DIR: ")
    assert "\n" not in text
    return text


@pytest.mark.parametrize("file", ["ca.pem", "relay.pem", "relay.key"])
def test_a_relay_does_not_start_without_all_its_files(
    ours: Path, tmp_path: Path, file: str
) -> None:
    folder = tmp_path / ME
    shutil.copytree(ours / ME, folder)
    (folder / file).unlink()
    assert file in refusal(folder)
    (folder / file).write_text("not a certificate")
    assert file in refusal(folder)


def test_a_relay_does_not_start_with_what_nobody_would_accept(
    ours: Path, forged: Path, tmp_path: Path
) -> None:
    assert f"is of {OTHER}" in refusal(ours / OTHER)

    mixed = tmp_path / "mixed"
    shutil.copytree(ours / ME, mixed)
    shutil.copy(forged / ME / "relay.pem", mixed)
    shutil.copy(forged / ME / "relay.key", mixed)
    assert "another authority" in refusal(mixed)

    shutil.copy(ours / ME / "relay.pem", mixed)
    assert "relay.key" in refusal(mixed)

    old = tmp_path / "old"
    certs.issue(old, [ME], life=-datetime.timedelta(hours=1))
    assert "expired" in refusal(old / ME)


def test_a_client_does_not_start_without_the_authority(tmp_path: Path) -> None:
    for read in (for_client, for_inspect):
        with pytest.raises(BadSetting, match=r"^LINKCHAT_CERTS_DIR: .*ca\.pem"):
            read({"LINKCHAT_CERTS_DIR": str(tmp_path)})


# -- making them --------------------------------------------------------------------


def test_what_exists_is_kept(tmp_path: Path) -> None:
    assert certs.issue(tmp_path, ["relay-0", "relay-1"]) == ["relay-0", "relay-1"]
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert certs.issue(tmp_path, ["relay-0", "relay-1", "relay-2"]) == ["relay-2"]
    assert {path: path.read_bytes() for path in before} == before


def test_a_new_authority_signs_everything_again(tmp_path: Path) -> None:
    certs.issue(tmp_path, [ME])
    shutil.rmtree(tmp_path / "ca")
    assert certs.issue(tmp_path, [ME]) == [ME]
    tls.for_relay(tmp_path / ME, ME)


def test_only_its_owner_has_a_key(ours: Path) -> None:
    keys = {str(path.relative_to(ours)) for path in ours.rglob("*.key")}
    assert keys == {str(Path("ca/ca.key"))} | {
        str(Path(name) / "relay.key") for name in ROSTER.names
    }
    assert [path.name for path in (ours / "clients").iterdir()] == ["ca.pem"]
    if sys.platform != "win32":
        for key in keys:
            assert stat.S_IMODE((ours / key).stat().st_mode) == 0o600
