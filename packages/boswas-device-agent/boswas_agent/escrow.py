"""Recovery key escrow, shared by the device agent and the Control Plane.

The device's disk recovery key (boswas-sysops; 48 digits, see recoverykey.py there) is sent to the
Control Plane encrypted to the Control Plane's escrow key, over the device's mutual-TLS connection, as a
``boswas-recovery-key-escrow/1`` document. The Control Plane stores only that ciphertext; an
administrator who retrieves a key gives a reason, the retrieval is audited, and the device is told to
replace the key at its next check-in (boswas-sysops rotates it; the agent escrows the new one).

Encryption: RSA-OAEP with SHA-256 (and MGF1-SHA-256) to a 3072-bit RSA escrow key, with the OAEP label
binding the ciphertext to its context: ``boswas-recovery-key/1``, the device ID, the volume's LUKS UUID and
the key ID. A ciphertext copied to another device's or key's record does not decrypt. The agent and the
Control Plane depend on the ``openssl`` command and on nothing else for cryptography (neither depends on
python3-cryptography or PyNaCl): a sealed box on X25519 would need an AEAD cipher that neither Python's
standard library nor the openssl command line offers without putting a derived key on a command line;
RSA-OAEP is a complete public-key encryption in one ``openssl pkeyutl`` call, and the 55-byte key fits in
one block. Plaintext goes to openssl on standard input and comes back on standard output; key files are
private temporary files (public key) or the escrow key's own file (private key). Nothing here logs.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from . import policydoc
from .errors import AgentError

DOC_SCHEMA = "boswas-recovery-key-escrow/1"
STATE_SCHEMA = "boswas-recovery-key-escrow-state/1"
ROTATION_SCHEMA = "boswas-recovery-key-rotation-request/1"
KEY_RECORD_SCHEMA = "boswas-recovery-key/1"
DISK_STATE_SCHEMA = "boswas-disk-encryption-state/1"
ALGORITHM = "RSA-OAEP-256"
KEY_BITS = 3072
CIPHERTEXT_BYTES = KEY_BITS // 8
OPENSSL = "/usr/bin/openssl"
OAEP = ("-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256", "-pkeyopt", "rsa_mgf1_md:sha256")

KEY_ID_RE = re.compile(r"^[0-9a-f]{32}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
RECOVERY_KEY_RE = re.compile(r"^[0-9]{6}(?:-[0-9]{6}){7}$")
TIME_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class EscrowError(AgentError):
    """The escrow key or a document is not usable; the message never contains key material."""

    def __init__(self, message: str, code: str = "ESCROW_FAILED"):
        super().__init__(message, code=code)


def _openssl(args: list[str], data: bytes | None = None, *, timeout: float = 60) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([OPENSSL, *args], input=data if data is not None else b"", capture_output=True,
                              timeout=timeout, check=False, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError) as exc:
        raise EscrowError(f"openssl could not run: {type(exc).__name__}") from exc


def label(device_id: str, volume_uuid: str, key_id: str) -> bytes:
    """The OAEP label: what a ciphertext belongs to."""
    return f"boswas-recovery-key/1\n{device_id}\n{volume_uuid}\n{key_id}".encode("ascii")


def _label_option(value: bytes) -> tuple[str, str]:
    return ("-pkeyopt", f"rsa_oaep_label:{value.hex()}")


def generate_key(private_path: Path) -> str:
    """A new RSA-3072 escrow key (mode 0600, created that way); returns its public key PEM."""
    private_path = Path(private_path)
    old = os.umask(0o077)
    try:
        proc = _openssl(["genpkey", "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{KEY_BITS}",
                         "-out", str(private_path)], timeout=300)
    finally:
        os.umask(old)
    if proc.returncode != 0:
        raise EscrowError("openssl could not create the escrow key")
    os.chmod(private_path, 0o600)
    return public_key_pem(private_path)


def public_key_pem(private_path: Path) -> str:
    proc = _openssl(["pkey", "-in", str(private_path), "-pubout"])
    if proc.returncode != 0:
        raise EscrowError("the escrow key cannot be read")
    return proc.stdout.decode("ascii")


def key_id(public_pem: str) -> str:
    return policydoc.key_id(public_pem)


def check_public_key(public_pem: object) -> str:
    """The PEM of an RSA public key of KEY_BITS bits, or EscrowError."""
    if not isinstance(public_pem, str) or len(public_pem) > 4096:
        raise EscrowError("not an escrow public key", code="ESCROW_KEY_INVALID")
    try:
        policydoc.public_key_der(public_pem)
    except Exception as exc:
        raise EscrowError("not an escrow public key", code="ESCROW_KEY_INVALID") from exc
    with tempfile.TemporaryDirectory(prefix="boswas-escrow-") as tmp:
        pub = Path(tmp) / "escrow.pub"
        pub.write_text(public_pem, encoding="ascii")
        proc = _openssl(["pkey", "-pubin", "-in", str(pub), "-noout", "-text_pub"])
    text = proc.stdout.decode("ascii", errors="replace")
    if proc.returncode != 0 or f"Public-Key: ({KEY_BITS} bit)" not in text or "Modulus" not in text:
        raise EscrowError(f"the escrow key must be RSA {KEY_BITS}", code="ESCROW_KEY_INVALID")
    return public_pem


def encrypt(plaintext: bytes, public_pem: str, context: bytes) -> bytes:
    check_public_key(public_pem)
    with tempfile.TemporaryDirectory(prefix="boswas-escrow-") as tmp:
        pub = Path(tmp) / "escrow.pub"
        pub.write_text(public_pem, encoding="ascii")
        proc = _openssl(["pkeyutl", "-encrypt", "-pubin", "-inkey", str(pub), *OAEP, *_label_option(context)],
                        plaintext)
    if proc.returncode != 0 or len(proc.stdout) != CIPHERTEXT_BYTES:
        raise EscrowError("the recovery key could not be encrypted")
    return proc.stdout


def decrypt(ciphertext: bytes, private_path: Path, context: bytes) -> bytes:
    """Control Plane: the plaintext, or EscrowError (wrong key, wrong context, damaged ciphertext)."""
    if len(ciphertext) != CIPHERTEXT_BYTES:
        raise EscrowError("damaged ciphertext", code="ESCROW_DECRYPT_FAILED")
    proc = _openssl(["pkeyutl", "-decrypt", "-inkey", str(private_path), *OAEP, *_label_option(context)], ciphertext)
    if proc.returncode != 0:
        raise EscrowError("the recovery key could not be decrypted", code="ESCROW_DECRYPT_FAILED")
    return proc.stdout


# --- the upload document ---------------------------------------------------------------------------

def document(device_id: str, volume_uuid: str, key_id_: str, created_at: str | None, recovery_key: str,
             public_pem: str) -> dict:
    """The escrow document for a recovery key (the key itself only as ciphertext)."""
    if not RECOVERY_KEY_RE.fullmatch(recovery_key or ""):
        raise EscrowError("not a recovery key")
    ciphertext = encrypt(recovery_key.encode("ascii"), public_pem, label(device_id, volume_uuid, key_id_))
    return {"schema": DOC_SCHEMA, "device_id": device_id, "volume_uuid": volume_uuid, "key_id": key_id_,
            "created_at": created_at if isinstance(created_at, str) and TIME_RE.fullmatch(created_at) else None,
            "escrow_key_id": key_id(public_pem), "algorithm": ALGORITHM,
            "ciphertext": base64.b64encode(ciphertext).decode("ascii")}


def validate_document(doc: object) -> list[str]:
    """Problems with an escrow document (Control Plane side); empty when it is well-formed."""
    if not isinstance(doc, dict):
        return ["not an object"]
    problems = []
    expected = {"schema", "device_id", "volume_uuid", "key_id", "created_at", "escrow_key_id", "algorithm",
                "ciphertext"}
    if set(doc) != expected:
        problems.append("fields must be exactly: " + ", ".join(sorted(expected)))
    if doc.get("schema") != DOC_SCHEMA:
        problems.append(f"schema must be {DOC_SCHEMA}")
    if not isinstance(doc.get("volume_uuid"), str) or not UUID_RE.fullmatch(doc["volume_uuid"]):
        problems.append("volume_uuid: a LUKS UUID")
    if not isinstance(doc.get("key_id"), str) or not KEY_ID_RE.fullmatch(doc["key_id"]):
        problems.append("key_id: 32 lower-case hex digits")
    if not isinstance(doc.get("escrow_key_id"), str) or not KEY_ID_RE.fullmatch(doc["escrow_key_id"]):
        problems.append("escrow_key_id: 32 lower-case hex digits")
    created = doc.get("created_at")
    if created is not None and not (isinstance(created, str) and TIME_RE.fullmatch(created)):
        problems.append("created_at: a UTC time or null")
    if doc.get("algorithm") != ALGORITHM:
        problems.append(f"algorithm must be {ALGORITHM}")
    try:
        raw = base64.b64decode(doc.get("ciphertext") or "", validate=True)
    except (binascii.Error, ValueError, TypeError):
        raw = b""
    if len(raw) != CIPHERTEXT_BYTES:
        problems.append(f"ciphertext: {CIPHERTEXT_BYTES} bytes in base64")
    return problems


def ciphertext_of(doc: dict) -> bytes:
    return base64.b64decode(doc["ciphertext"], validate=True)


# --- the device's files -------------------------------------------------------------------------------

def _trusted(path: Path, private: bool = False) -> bool:
    """A regular file owned by root (or by the test's user); a private one readable by its owner only."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_uid not in (0, os.geteuid()):
        return False
    return not st.st_mode & (0o077 if private else 0o022)


def read_disk_state(path: Path) -> dict | None:
    """boswas-sysops' public state: the current recovery key's ID and the volume's UUID."""
    if not _trusted(path):
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != DISK_STATE_SCHEMA:
        return None
    volume = doc.get("volume") if isinstance(doc.get("volume"), dict) else {}
    key = ((doc.get("protectors") or {}) if isinstance(doc.get("protectors"), dict) else {}).get("recovery_key")
    if not isinstance(key, dict) or not KEY_ID_RE.fullmatch(str(key.get("key_id", ""))) or \
            not UUID_RE.fullmatch(str(volume.get("uuid", ""))):
        return None
    return {"volume_uuid": volume["uuid"], "key_id": key["key_id"],
            "created_at": key.get("created_at") if isinstance(key.get("created_at"), str) else None}


def read_key_record(path: Path, volume_uuid: str, key_id_: str) -> str | None:
    """The recovery key from boswas-sysops' root-only record, if it is the expected one."""
    if not _trusted(path, private=True):
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != KEY_RECORD_SCHEMA or \
            doc.get("volume_uuid") != volume_uuid or doc.get("key_id") != key_id_:
        return None
    key = doc.get("recovery_key")
    return key if isinstance(key, str) and RECOVERY_KEY_RE.fullmatch(key) else None
