"""Make the certificates that let relays prove who they are (ADR-0027).

    certs.sh                          for the seven relays, in certs/
    python certs.py FOLDER NAME...    for others

    FOLDER/ca/          the authority that signs all of them. Its key never leaves
                        this machine: whoever has it can pass for any relay.
    FOLDER/<relay>/     what one relay needs: its key, its certificate, and the
                        certificate of the authority
    FOLDER/clients/     what a client needs: only the certificate of the authority

What exists is kept, so it is safe to run again. To replace everything, stop the
system and delete the folder.
"""

from __future__ import annotations

import datetime
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

LIFE = datetime.timedelta(days=365)
CLOCK_GRACE = datetime.timedelta(days=1)
"""A container whose clock is a little behind must not find them "not valid yet"."""

AUTHORITY = "LinkChat relays"


def issue(
    folder: Path, names: Sequence[str], *, life: datetime.timedelta = LIFE
) -> list[str]:
    """Make what is missing for the relays `names`. Returns the names it was made for."""
    ca = folder / "ca"
    new_authority = not ((ca / "ca.key").exists() and (ca / "ca.pem").exists())
    if new_authority:
        _make_authority(ca, life)
    key = serialization.load_pem_private_key((ca / "ca.key").read_bytes(), None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    certificate = x509.load_pem_x509_certificate((ca / "ca.pem").read_bytes())
    public = (ca / "ca.pem").read_bytes()

    _write(folder / "clients" / "ca.pem", public)
    made = []
    for name in names:
        theirs = folder / name
        complete = (theirs / "relay.key").exists() and (theirs / "relay.pem").exists()
        if complete and not new_authority:
            continue
        _make_relay(theirs, name, key, certificate, life)
        _write(theirs / "ca.pem", public)
        made.append(name)
    return made


def _make_authority(folder: Path, life: datetime.timedelta) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    name = _name(AUTHORITY)
    usage = _usage(signs_certificates=True)
    certificate = (
        _builder(name, name, key.public_key(), life)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(usage, critical=True)
        .sign(key, hashes.SHA256())
    )
    _write_pair(folder / "ca.key", key, folder / "ca.pem", certificate)


def _make_relay(
    folder: Path,
    name: str,
    ca_key: ec.EllipticCurvePrivateKey,
    ca: x509.Certificate,
    life: datetime.timedelta,
) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    # Who calls a relay looks for its name in one place, and a relay that is called
    # looks for the caller's in the other.
    both_ends = [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]
    authority_id = x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key())
    certificate = (
        _builder(_name(name), ca.subject, key.public_key(), life)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_usage(signs_certificates=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage(both_ends), critical=False)
        .add_extension(authority_id, critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    _write_pair(folder / "relay.key", key, folder / "relay.pem", certificate)


def _builder(
    subject: x509.Name,
    issuer: x509.Name,
    public_key: ec.EllipticCurvePublicKey,
    life: datetime.timedelta,
) -> x509.CertificateBuilder:
    now = datetime.datetime.now(datetime.UTC)
    key_id = x509.SubjectKeyIdentifier.from_public_key(public_key)
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - CLOCK_GRACE)
        .not_valid_after(now + life)
        .add_extension(key_id, critical=False)
    )


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _usage(*, signs_certificates: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=not signs_certificates,
        key_cert_sign=signs_certificates,
        crl_sign=signs_certificates,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        encipher_only=False,
        decipher_only=False,
    )


def _write_pair(
    key_path: Path,
    key: ec.EllipticCurvePrivateKey,
    certificate_path: Path,
    certificate: x509.Certificate,
) -> None:
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _write(key_path, pem, mode=0o600)
    _write(certificate_path, certificate.public_bytes(serialization.Encoding.PEM))


def _write(path: Path, content: bytes, *, mode: int = 0o644) -> None:
    """Never readable by others, not even for a moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "wb") as file:
        file.write(content)


def main(arguments: Sequence[str]) -> int:
    if len(arguments) < 2:
        print("usage: python certs.py FOLDER NAME [NAME...]", file=sys.stderr)
        return 64
    folder = Path(arguments[0])
    names = arguments[1:]
    made = issue(folder, names)
    print(f"certificates in {folder}: {len(made)} made, {len(names) - len(made)} kept")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
