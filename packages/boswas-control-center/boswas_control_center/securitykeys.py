"""Smart cards, card readers and USB signing tokens (PKCS#11): what OpenSC and p11-kit report (no Qt, no I/O).

  opensc-tool --list-readers   the card readers PC/SC (pcscd) sees, and whether a card or token is in each:
                               "Nr.  Card  Features  Name" then one line per reader ("%-5d%-6s%-10s%s")
  p11-kit list-modules         the PKCS#11 modules registered with p11-kit (OpenSC's and a token maker's) and
                               the tokens each one sees, with label, maker and model. Serial numbers are read
                               past and never shown.

Firefox ESR (its SecurityDevices policy loads p11-kit's proxy module), LibreOffice (through the browser's NSS
store) and Thunderbird use every module registered with p11-kit. OpenSC drives smart cards, PIV cards and
PKCS#15 tokens such as the Feitian ePass2003; tokens that need their maker's module (Watchdata ProxKey,
Longmai mToken and others) work once that module is installed and registered: system-wide by the package
that installs it or the administrator (/etc/pkcs11/modules), or for this user from Control Center
(~/.config/pkcs11/modules/NAME.module, written by userfiles.register_pkcs11_module()).
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field

from . import viewmodel as vm

MAX_READERS = 32
MAX_MODULES = 32
MAX_TOKENS = 64
# The trust module of p11-kit holds the system's certificate authorities, not a key: it is not listed.
TRUST_MODULES = ("p11-kit-trust",)
USER_MODULES_DIR = ".config/pkcs11/modules"           # below the home directory
MODULE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
# Where a token maker's module may be: the system's library directories and /opt (a maker's own folder).
MODULE_PREFIXES = ("/usr/lib/", "/usr/lib64/", "/usr/local/lib/", "/opt/")
MODULE_PATH_RE = re.compile(r"^/[A-Za-z0-9._+/-]{1,400}\.so(\.[0-9]{1,4}){0,3}$")
PCSCD_SOCKET = "/run/pcscd/pcscd.comm"


@dataclass(frozen=True)
class Reader:
    index: int
    name: str
    card: bool                 # a card or token is in it
    pin_pad: bool


_READER_LINE = re.compile(r"^([0-9]{1,3})\s+(Yes|No|\?)\s+(PIN pad\s+)?(\S.*)$")


def parse_readers(text: str) -> list[Reader]:
    """The readers of `opensc-tool --list-readers`; "No smart card readers found." gives none."""
    readers = []
    for line in (text or "").splitlines()[:MAX_READERS + 4]:
        match = _READER_LINE.match(line.rstrip())
        if match is None:
            continue
        readers.append(Reader(int(match.group(1)), vm.one_line(match.group(4), 120), match.group(2) == "Yes",
                              bool(match.group(3))))
        if len(readers) >= MAX_READERS:
            break
    return readers


@dataclass(frozen=True)
class Token:
    label: str
    manufacturer: str
    model: str

    @property
    def title(self) -> str:
        return self.label or self.model or "Token"


@dataclass(frozen=True)
class Module:
    name: str                  # p11-kit's name of the module (its .module file)
    path: str                  # the library
    description: str
    manufacturer: str
    tokens: tuple[Token, ...] = field(default_factory=tuple)


def parse_modules(text: str) -> list[Module]:
    """The modules and tokens of `p11-kit list-modules`, without p11-kit's trust module."""
    modules: list[dict] = []
    token: dict | None = None
    for raw in (text or "").splitlines()[:4000]:
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        key, sep, value = raw.strip().partition(": ")
        if not sep:
            key, value = raw.strip().rstrip(":"), ""
        if indent == 0 and key == "module":
            if len(modules) >= MAX_MODULES:
                break
            modules.append({"name": vm.one_line(value, 60), "path": "", "description": "", "manufacturer": "",
                            "tokens": []})
            token = None
        elif not modules or indent == 0:
            continue
        elif indent <= 4:                      # a line of the module
            token = None
            if key == "token":
                token = {"label": vm.one_line(value, 80), "manufacturer": "", "model": ""}
                if len(modules[-1]["tokens"]) < MAX_TOKENS:
                    modules[-1]["tokens"].append(token)
            elif key == "path":
                modules[-1]["path"] = vm.one_line(value, 300)
            elif key == "library-description":
                modules[-1]["description"] = vm.one_line(value, 120)
            elif key == "library-manufacturer":
                modules[-1]["manufacturer"] = vm.one_line(value, 120)
        elif token is not None and key in ("manufacturer", "model"):   # a line of the token (serial-number: skipped)
            token[key] = vm.one_line(value, 80)
    found = []
    for module in modules:
        if module["name"] in TRUST_MODULES or not module["name"]:
            continue
        tokens = tuple(Token(t["label"], t["manufacturer"], t["model"]) for t in module["tokens"])
        found.append(Module(module["name"], module["path"], module["description"], module["manufacturer"], tokens))
    return found


def no_readers_reason(text: str, code: int) -> str:
    """Why opensc-tool listed no reader, in words ("" when it simply found none)."""
    lowered = (text or "").casefold()
    if "establish" in lowered or "service not available" in lowered or "no service" in lowered:
        return "The smart card service (pcscd) is not running."
    if code not in (0, 1):
        return vm.one_line(text, 200) or f"opensc-tool ended with exit code {code}."
    return ""


# --- a token maker's module, registered for this user ----------------------------------------------------------

def module_name_for(path: str) -> str:
    """A name for the module file of a library: "/opt/WatchData/libwdpkcs.so" -> "libwdpkcs"."""
    base = os.path.basename(path).split(".so", 1)[0].casefold()
    name = re.sub(r"[^a-z0-9_-]+", "-", base).strip("-_")[:48]
    return name if MODULE_NAME_RE.fullmatch(name or "") else "token-module"


def check_module_path(path: str, lstat=os.lstat, stat_follow=os.stat, realpath=os.path.realpath) -> str:
    """The library a user may register: an absolute path below MODULE_PREFIXES ending in .so, a regular file owned
    by root and writable by nobody else (the file and its folders), so that what every program that loads
    PKCS#11 modules will run cannot be swapped by the user or another program. Returns the library's resolved
    path (no symbolic link in it), which is what gets registered: the folders checked are the resolved path's,
    and a link elsewhere (in a folder someone else may write) can be re-pointed later. Raises ValueError with
    the reason otherwise."""
    if not isinstance(path, str) or not MODULE_PATH_RE.fullmatch(path) or ".." in path.split("/") \
            or os.path.normpath(path) != path:
        raise ValueError("Choose the token maker's PKCS#11 library: a file ending in .so.")
    if not path.startswith(MODULE_PREFIXES):
        raise ValueError("The library must be installed in the system (below /usr/lib or /opt), not in a home "
                         "folder.")
    try:
        lstat(path)
    except OSError:
        raise ValueError(f"{path} does not exist.") from None
    target = realpath(path)
    if not isinstance(target, str) or not MODULE_PATH_RE.fullmatch(target) or os.path.normpath(target) != target \
            or not target.startswith(MODULE_PREFIXES):
        raise ValueError(f"{path} points outside the system's library folders.")
    try:
        info = stat_follow(target)
        link = lstat(target)
    except OSError:
        raise ValueError(f"{path} does not exist.") from None
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(link.st_mode):
        raise ValueError(f"{path} is not a library file.")
    if info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"{path} is not a protected system file (owned by root, writable only by root).")
    folder = os.path.dirname(target)
    while folder not in ("/", ""):
        try:
            folder_info = stat_follow(folder)
        except OSError:
            raise ValueError(f"{folder} cannot be read.") from None
        if folder_info.st_uid != 0 or folder_info.st_mode & 0o022:
            raise ValueError(f"The folder {folder} is not protected (owned by root, writable only by root).")
        folder = os.path.dirname(folder)
    return target


def module_file_text(path: str) -> str:
    """The text of a p11-kit module file (pkcs11.conf(5)) for a checked library."""
    return f"# Registered in Boswas Control Center (Security keys & smart cards)\nmodule: {path}\n"
