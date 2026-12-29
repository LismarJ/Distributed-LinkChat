"""What a program needs to prove who a relay is, and what it accepts (ADR-0027).

The files are made by `scripts/native/certs.py`. A relay has the three of its own
folder. A client, and `inspect`, need only the certificate of the authority.

    relay to relay     both show a certificate, and `server.py` compares the name in it
                       with the one the caller says
    client to relay    only the relay shows one, and it must carry the name that the
                       client wanted to call. Relays do not ask who a client is

A name is proved whatever address it was reached at, so a program that takes the
address of a dead relay cannot confirm a message in its place.
"""

from __future__ import annotations

import datetime
import ssl
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.x509.oid import NameOID

from linkchat.core.types import RelayName

AUTHORITY_FILE = "ca.pem"
CERTIFICATE_FILE = "relay.pem"
KEY_FILE = "relay.key"


class BadCertificates(ValueError):
    """The files are missing, or no other program would accept them."""


@dataclass(frozen=True, slots=True)
class RelayTls:
    server: ssl.SSLContext
    """For those who call it."""

    peers: ssl.SSLContext
    """For its own calls to the other relays."""


def for_relay(folder: Path, name: RelayName) -> RelayTls:
    """Raises `BadCertificates`.

    Checked here, because the others would only see a relay that does not answer.
    """
    _check_own_certificate(folder, name)
    server = _trusting(folder, ssl.Purpose.CLIENT_AUTH)
    server.verify_mode = ssl.CERT_OPTIONAL  # a client shows none
    server.num_tickets = 0  # to resume a session, and each connection is a new one
    peers = _trusting(folder, ssl.Purpose.SERVER_AUTH)
    for context in (server, peers):
        try:
            context.load_cert_chain(folder / CERTIFICATE_FILE, folder / KEY_FILE)
        except (OSError, ssl.SSLError) as error:
            raise BadCertificates(f"{folder / KEY_FILE}: {_reason(error)}") from error
    return RelayTls(server, peers)


def for_caller(folder: Path) -> ssl.SSLContext:
    """For a program that is not a relay. Raises `BadCertificates`."""
    return _trusting(folder, ssl.Purpose.SERVER_AUTH)


def _trusting(folder: Path, purpose: ssl.Purpose) -> ssl.SSLContext:
    """Trusts our authority and no other: not those that the computer trusts."""
    path = folder / AUTHORITY_FILE
    try:
        context = ssl.create_default_context(purpose, cafile=path)
    except (OSError, ssl.SSLError) as error:
        raise BadCertificates(f"{path}: {_reason(error)}") from error
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    return context


def _check_own_certificate(folder: Path, name: RelayName) -> None:
    path = folder / CERTIFICATE_FILE
    authority, own = _load(folder / AUTHORITY_FILE), _load(path)
    names = own.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if [n.value for n in names] != [name]:
        raise BadCertificates(f"{path}: is of {', '.join(str(n.value) for n in names)}")
    if own.not_valid_after_utc <= datetime.datetime.now(datetime.UTC):
        raise BadCertificates(f"{path}: expired on {own.not_valid_after_utc:%Y-%m-%d}")
    try:
        own.verify_directly_issued_by(authority)
    except (ValueError, TypeError, InvalidSignature) as error:
        raise BadCertificates(f"{path}: signed by another authority") from error


def _load(path: Path) -> x509.Certificate:
    try:
        return x509.load_pem_x509_certificate(path.read_bytes())
    except (OSError, ValueError) as error:
        raise BadCertificates(f"{path}: {_reason(error)}") from error


def _reason(error: Exception) -> str:
    """One short line. What the libraries say can be long, or can be nothing."""
    if isinstance(error, FileNotFoundError):
        return "does not exist"
    if isinstance(error, PermissionError):
        return "this user may not read it"
    return "is not what it should be"
