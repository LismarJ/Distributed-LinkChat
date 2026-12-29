"""`python -m linkchat.client_app`: its settings, then two of them over real relays."""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from linkchat.client_app.__main__ import main
from linkchat.core.client.history import History
from linkchat.core.crypto.bundle import fetch_bundle
from linkchat.core.crypto.identity import load_or_create_identity
from linkchat.core.envelope import record_id
from linkchat.core.ports import Record
from linkchat.core.roster import DEFAULT_RELAY_NAMES
from linkchat.native.logs import JsonLines

from .test_client import Relays, two_friends, until
from .test_native_relay import Cluster, _closed_port, cluster, ready

__all__ = ["cluster"]  # a fixture, used by name

TEXT = "a text that no log may hold"


@pytest.fixture
def in_this_process(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`main` sets the handlers of the whole process: put pytest's back. And it must
    not serve, or a test in which it should have stopped would never end."""
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: pytest.fail("it started"))
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.mark.usefixtures("in_this_process")
@pytest.mark.parametrize(
    "wrong",
    [
        {"LINKCHAT_RELAYS": ""},
        {"LINKCHAT_PORT": "x"},
        {"LINKCHAT_PORT": "0"},
        {"LINKCHAT_POLL_INTERVAL_S": "0"},
        {"LINKCHAT_POLL_INTERVAL_S": "nan"},
        {"LINKCHAT_LOG_LEVEL": "LOUD"},
        {"LINKCHAT_DATA_DIR": str(Path(__file__) / "data")},
        {"LINKCHAT_HOST": ""},
        {"LINKCHAT_FAULTS": "no/such/file.json", "LINKCHAT_NODE_NAME": "client-a"},
    ],
)
def test_bad_configuration_is_one_line_and_exit_2(
    wrong: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main({"LINKCHAT_DATA_DIR": str(tmp_path), **wrong}) == 2
    [line] = capsys.readouterr().err.strip().splitlines()
    assert line.startswith(f"linkchat client: {next(iter(wrong))}: ")


@pytest.mark.usefixtures("in_this_process")
def test_two_programs_cannot_use_the_same_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both would encrypt with the same keys, and the other user could not read it."""
    first = History(tmp_path / "client.db")
    assert main({"LINKCHAT_DATA_DIR": str(tmp_path)}) == 2
    said = capsys.readouterr().err
    assert "locked" in said
    assert str(tmp_path) in said
    first.close()


@pytest.mark.usefixtures("in_this_process")
@pytest.mark.parametrize(
    "damage",
    [
        "x3dh = '{'",
        """x3dh = '{"identity_key": "a private key"}'""",
        "user_id = 'of another key'",
    ],
)
def test_a_damaged_history_is_one_line_and_exit_2(
    damage: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    history = History(tmp_path / "client.db")
    load_or_create_identity(history)
    history.close()
    with closing(sqlite3.connect(tmp_path / "client.db")) as db, db:
        db.execute(f"UPDATE identity SET {damage}")

    assert main({"LINKCHAT_DATA_DIR": str(tmp_path)}) == 2
    [line] = capsys.readouterr().err.strip().splitlines()
    assert line.startswith("linkchat client: LINKCHAT_DATA_DIR: ")
    assert str(tmp_path) in line
    assert "a private key" not in line  # nor would it say a real one


@pytest.mark.usefixtures("in_this_process")
@pytest.mark.parametrize(
    "env, host", [({}, "127.0.0.1"), ({"LINKCHAT_HOST": "0.0.0.0"}, "0.0.0.0")]
)
def test_only_this_machine_reaches_the_page_unless_told_otherwise(
    env: dict[str, str], host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whoever reaches it reads and writes as the user, without a password."""
    served: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: served.update(options))
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    assert main({"LINKCHAT_DATA_DIR": str(tmp_path), **env}) == 0
    assert served["host"] == host


@pytest.mark.usefixtures("in_this_process")
@pytest.mark.parametrize(
    "env, name, allowed",
    [
        ({}, "localhost:8100", True),
        ({}, "127.0.0.1:8100", True),
        ({}, "evil.example:8100", False),
        ({}, "192.168.1.5:8100", False),
        ({"LINKCHAT_HOST": "0.0.0.0"}, "localhost:8100", True),
        ({"LINKCHAT_HOST": "0.0.0.0"}, "evil.example:8100", False),
        ({"LINKCHAT_HOST": "192.168.1.5"}, "192.168.1.5:8100", True),
        ({"LINKCHAT_HOST": "192.168.1.5"}, "evil.example:8100", False),
        ({"LINKCHAT_HOST": "::1"}, "[::1]:8100", True),
    ],
)
def test_the_page_answers_only_to_its_own_names(
    env: dict[str, str],
    name: str,
    allowed: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A web site can point its own name at this machine. The browser then takes our
    page for a part of that site, and the name in `Host` is all that tells them apart."""
    answers: list[int] = []
    listened: list[bool] = []

    def browse(app: Any, **_: object) -> None:
        browser = TestClient(app, base_url=f"http://{name}")
        answers.extend(browser.get(path).status_code for path in ("/", "/api/me"))
        try:
            headers = {"host": name, "origin": f"http://{name}"}
            with browser.websocket_connect("/api/ws", headers=headers):
                listened.append(True)
        except (WebSocketDenialResponse, WebSocketDisconnect):
            listened.append(False)

    monkeypatch.setattr(uvicorn, "run", browse)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    assert main({"LINKCHAT_DATA_DIR": str(tmp_path), **env}) == 0
    assert answers == ([200, 200] if allowed else [400, 400])
    assert listened == [allowed]


def test_a_port_in_use_is_exit_3(tmp_path: Path) -> None:
    with closing(socket.create_server(("127.0.0.1", 0))) as taken:
        result = subprocess.run(
            [sys.executable, "-m", "linkchat.client_app"],
            env={
                **os.environ,
                "LINKCHAT_DATA_DIR": str(tmp_path),
                "LINKCHAT_PORT": str(taken.getsockname()[1]),
            },
            capture_output=True,
            timeout=30,
        )
    assert result.returncode == 3


async def test_failures_are_logged_without_saying_who(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    relays = Relays()
    alice, bob = await two_friends(tmp_path, relays)
    caplog.set_level(logging.DEBUG)

    # An envelope with the right size and id that does not open.
    now = relays.cluster.clock.now()
    await alice.channel.send(bob.me, TEXT, sent_at=now, expires_at=now + 60)
    [item] = alice.history.due_outbox(now)
    broken = item.envelope[:-1] + bytes([item.envelope[-1] ^ 1])
    record = Record(
        item.mailbox_id, record_id(broken, item.expires_at), broken, item.expires_at
    )
    store = relays.cluster.directory().gateway(DEFAULT_RELAY_NAMES[0]).store
    assert (await store(record)).accepted
    await bob.receiver.receive_once(alice.me)

    # Relays that serve the bundle of somebody else, and a history that is closed.
    for keys in relays.cluster.prekeys.values():
        keys[bob.me] = keys[alice.me]
    assert await fetch_bundle(relays.cluster.directory(), bob.me) is None
    await alice.start()
    alice.history.close()
    await until(lambda: "a round of reading failed" in caplog.text)
    await alice.stop()

    lines = [JsonLines("alice").format(record) for record in caplog.records]
    assert any("cannot read envelope" in line for line in lines)
    assert any("invalid bundle" in line for line in lines)
    failures = [json.loads(line) for line in lines if "ProgrammingError" in line]
    assert failures and all(".py:" in failure["where"] for failure in failures)
    assert not [s for s in (alice.me, bob.me) if s in "".join(lines)]
    bob.history.close()


class Program:
    """One client in a process of its own, driven as a browser does."""

    def __init__(self, data_dir: Path, relays: str) -> None:
        port = _closed_port()
        self.http = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}")
        self._process = subprocess.Popen(
            [sys.executable, "-m", "linkchat.client_app"],
            env={
                **os.environ,
                "LINKCHAT_RELAYS": relays,
                "LINKCHAT_NODE_NAME": data_dir.name,
                "LINKCHAT_DATA_DIR": str(data_dir),
                "LINKCHAT_PORT": str(port),
                "LINKCHAT_POLL_INTERVAL_S": "0.1",
                "LINKCHAT_LOG_LEVEL": "DEBUG",
            },
            stdout=subprocess.PIPE,
            text=True,
        )

    async def me(self) -> str:
        """Its user id, once it answers."""
        deadline = time.monotonic() + 10
        while True:
            try:
                return str((await self.http.get("/api/me")).json()["user_id"])
            except httpx.TransportError:
                assert self._process.poll() is None, "it stopped"
                assert time.monotonic() < deadline, "it never answered"

    async def befriend(self, peer: str) -> None:
        answer = await self.http.post("/api/contacts", json={"user_id": peer})
        answer.raise_for_status()

    async def send(self, peer: str, text: str) -> None:
        """Again until the relays have the keys of `peer`, as the user would."""
        path = f"/api/conversations/{peer}/messages"
        deadline = time.monotonic() + 10
        while (await self.http.post(path, json={"text": text})).status_code != 201:
            assert time.monotonic() < deadline, "never accepted"

    async def messages(self, peer: str) -> list[dict[str, Any]]:
        answer = await self.http.get(f"/api/conversations/{peer}")
        return list(answer.json()["messages"])

    async def shows(self, peer: str, text: str, state: str) -> None:
        deadline = time.monotonic() + 10
        while (text, state) not in [
            (m["text"], m["state"]) for m in await self.messages(peer)
        ]:
            assert time.monotonic() < deadline, "never shown"

    async def stop(self) -> tuple[int, str]:
        """(exit code, everything it logged)."""
        await self.http.aclose()
        self._process.send_signal(signal.SIGTERM)
        logs, _ = self._process.communicate(timeout=10)
        return self._process.returncode, logs

    def kill(self) -> None:
        self._process.kill()
        self._process.communicate()


@pytest.fixture
async def relays(cluster: Cluster) -> AsyncIterator[str]:
    """Seven real relays, as `LINKCHAT_RELAYS` lists them."""
    for name in DEFAULT_RELAY_NAMES:
        await ready(await cluster.start(name))
    yield ",".join(f"{n}=127.0.0.1:{cluster.ports[n]}" for n in DEFAULT_RELAY_NAMES)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGTERM")
async def test_two_programs_talk_with_two_relays_down(
    cluster: Cluster, relays: str, tmp_path: Path
) -> None:
    started: list[Program] = []

    def start(name: str) -> Program:
        (tmp_path / name).mkdir(exist_ok=True)
        started.append(Program(tmp_path / name, relays))
        return started[-1]

    try:
        alice, bob = start("alice"), start("bob")
        her, him = await alice.me(), await bob.me()
        await alice.befriend(him)
        await bob.befriend(her)
        for name in DEFAULT_RELAY_NAMES[:2]:
            await cluster.stop(name)

        await alice.send(him, TEXT)
        await alice.shows(him, TEXT, "sent")
        await bob.shows(her, TEXT, "received")

        for program in (alice, bob):
            code, logs = await program.stop()
            assert code == 0
            assert [json.loads(line)["node"] for line in logs.splitlines()]
            assert not [s for s in (her, him, TEXT) if s in logs]

        again = start("alice")
        assert await again.me() == her
        await again.shows(him, TEXT, "sent")
    finally:
        for program in started:
            program.kill()
