"""Recovery keys of encrypted volumes, like BitLocker's numerical recovery password.

A recovery key is 48 decimal digits in 8 groups of 6, separated by dashes:

    123456-789012-345678-901234-567890-123456-789012-345678

drawn uniformly from 0 .. 10**48 - 1 with the kernel's random number
generator (``secrets``: getrandom), which is log2(10**48) = 159.4 bits. The
dashed form is the LUKS passphrase of the key's own keyslot, so it is typed
exactly as it is shown; the boot screen inserts the dashes itself while digits
are typed.

Each key has a key ID: 32 random hex digits (128 bits, not derived from the
key), stored next to the keyslot in a LUKS2 token and with the escrowed copy.
The boot screen and the Control Plane show its first 8 digits in upper case
("Recovery key ID: 1A2B3C4D"), like BitLocker, so the helpdesk finds the
right key. The ID is not secret.

Nothing here logs, prints or stores a key: callers decide where a key goes.
"""

from __future__ import annotations

import re
import secrets

GROUPS = 8
GROUP_DIGITS = 6
DIGITS = GROUPS * GROUP_DIGITS
KEY_RE = re.compile(r"^[0-9]{6}(?:-[0-9]{6}){7}$")
KEY_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SHORT_ID_RE = re.compile(r"^[0-9A-F]{8}$")
# Characters someone might type between groups when reading a key out loud or from paper.
_SEPARATORS = re.compile(r"[\s\-.]+")


def generate() -> str:
    """A new recovery key in its dashed form."""
    value = secrets.randbelow(10 ** DIGITS)
    return format_digits(f"{value:0{DIGITS}d}")


def format_digits(digits: str) -> str:
    if len(digits) != DIGITS or not digits.isascii() or not digits.isdigit():
        raise ValueError("a recovery key has 48 digits")
    return "-".join(digits[i:i + GROUP_DIGITS] for i in range(0, DIGITS, GROUP_DIGITS))


def normalize(text: str) -> str | None:
    """The dashed form of what someone typed (spaces, dots or dashes between digits), or None."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    digits = _SEPARATORS.sub("", text.strip())
    if len(digits) != DIGITS or not digits.isascii() or not digits.isdigit():
        return None
    return format_digits(digits)


def is_valid(key: str) -> bool:
    return isinstance(key, str) and KEY_RE.fullmatch(key) is not None


def new_key_id() -> str:
    return secrets.token_hex(16)


def short_id(key_id: str) -> str:
    """The 8-digit form shown at boot and in the dashboard."""
    if not isinstance(key_id, str) or not KEY_ID_RE.fullmatch(key_id):
        raise ValueError("invalid key ID")
    return key_id[:8].upper()
