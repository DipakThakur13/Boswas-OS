"""Access work or school: what Control Center knows about this device's domain (no Qt, no privileges).

Reading needs no privilege: ``realm list`` asks realmd over D-Bus which
domain the device belongs to and who may sign in, and
/var/lib/boswas/identity/domain.conf (written by boswas-sysops when the
device joined) says when. Everything that changes the device, and the
checks that need root (whether SSSD is online, when its cache was
refreshed), are operations of boswas-sysops started by a click:

    realm-discover DOMAIN                       find the domain (read-only)
    realm-status                                check the connection (read-only)
    realm-join DOMAIN USER [--computer-ou=DN] [--computer-name=NAME]
                                                the password goes to the helper's standard input
    realm-leave DOMAIN
    realm-permit DOMAIN all | none | listed user:NAME | group:NAME ...

The validators here mirror the helper's, so a mistake is said next to the
field before anything is started; the helper validates everything again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import probes

REALM_LIST_TIMEOUT = 20.0
DOMAIN_FILE = "/var/lib/boswas/identity/domain.conf"
MAX_NAMES = 50
MAX_PASSWORD_BYTES = 1024

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN_RE = re.compile(rf"^(?=.{{3,253}}$){_LABEL}(?:\.{_LABEL})+$")
USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._$-]{0,63}(@[A-Za-z0-9][A-Za-z0-9.-]{0,252})?$")
GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._$&()'-]{0,63}(@[A-Za-z0-9][A-Za-z0-9.-]{0,252})?$")
COMPUTER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,14}$")
_RDN_VALUE = r"[A-Za-z0-9][A-Za-z0-9 ._&()'/-]{0,63}"
OU_RE = re.compile(rf"^(?:OU|CN)={_RDN_VALUE}(?:,(?:OU|CN|DC)={_RDN_VALUE}){{0,15}}$", re.IGNORECASE)

POLICIES = {"allow-any-login": "all", "allow-realm-logins": "all", "allow-permitted-logins": "listed",
            "deny-any-login": "none"}
SOFTWARE = {"active-directory": "Active Directory", "ipa": "FreeIPA"}
MODES = ("all", "listed", "none")
MODE_LABELS = {"all": "Everyone in the domain", "listed": "Only the users and groups listed here",
               "none": "Nobody from the domain (only the accounts of this device)"}

HELP_TEXT = (
    "Boswas OS joins Active Directory domains (Windows Server, Samba AD and Microsoft Entra Domain Services) and "
    "FreeIPA domains. People then sign in with their work or school account (name@domain or DOMAIN\\name), also "
    "without the network once they have signed in here before, and Firefox signs them in to the domain's web "
    "sites with the same sign-in. Microsoft Entra ID (the cloud directory) is reached through Microsoft Entra "
    "Domain Services, the managed domain of the same accounts: join the domain it provides. Accounts that exist "
    "only in Microsoft Entra ID cannot sign in to the device directly.")
NOT_INSTALLED = ("Work and school accounts need realmd, SSSD and adcli (package boswas-identity), which are not "
                 "installed on this device.")
# The hints jobs.outcome adds to some result codes speak of downloads; a domain's answers are not downloads.
_DOWNLOAD_HINT = "A download failed. Check the network connection, then try again."


@dataclass(frozen=True)
class Domain:
    """A domain realmd knows: one block of `realm list` or `realm discover`."""
    domain: str
    realm: str = ""
    software: str = ""
    configured: bool = False
    login_policy: str = ""                    # all | listed | none | ""
    permitted_users: tuple[str, ...] = ()
    permitted_groups: tuple[str, ...] = ()
    login_formats: tuple[str, ...] = ()

    @property
    def software_name(self) -> str:
        return SOFTWARE.get(self.software, self.software or "Kerberos")


@dataclass(frozen=True)
class WorkState:
    available: bool                           # realmd is installed
    domain: Domain | None = None              # the domain this device belongs to
    joined_at: str = ""                       # from domain.conf, when boswas-sysops joined it
    problem: str = ""                         # realmd did not answer

    @property
    def joined(self) -> bool:
        return self.domain is not None


@dataclass
class Status:
    """What realm-status reported (a click on Check connection)."""
    reachable: bool | None = None
    sssd_active: bool | None = None
    online: bool | None = None
    cache_updated: str = ""
    message: str = ""
    rows: list[tuple[str, str, str]] = field(default_factory=list)      # (state, title, detail)


def parse_realms(text: str) -> list[Domain]:
    """The blocks of `realm list` / `realm discover`: a name line, then indented "key: value" lines."""
    blocks: list[dict] = []
    for raw in (text or "").splitlines():
        if not raw.strip():
            continue
        if not raw[:1].isspace():
            blocks.append({"name": raw.strip()})
            continue
        if not blocks or ":" not in raw:
            continue
        key, _, value = raw.strip().partition(":")
        key, value = key.strip(), value.strip()
        if key in ("permitted-logins", "permitted-groups", "login-formats"):
            blocks[-1][key] = tuple(v.strip() for v in value.split(",") if v.strip())
        else:
            blocks[-1].setdefault(key, value)
    domains = []
    for block in blocks:
        name = (block.get("domain-name") or block.get("name") or "").lower()
        if not DOMAIN_RE.fullmatch(name):
            continue
        domains.append(Domain(name, block.get("realm-name", ""), block.get("server-software", ""),
                              block.get("configured", "no") not in ("", "no"),
                              POLICIES.get(block.get("login-policy", ""), ""), block.get("permitted-logins", ()),
                              block.get("permitted-groups", ()), block.get("login-formats", ())))
    return domains


def parse_domain_file(text: str | None) -> dict[str, str]:
    """KEY="value" lines of domain.conf (never evaluated)."""
    values: dict[str, str] = {}
    for line in (text or "").splitlines():
        match = re.fullmatch(r'([A-Z_]{1,32})="([^"\n]{0,256})"', line.strip())
        if match:
            values[match.group(1)] = match.group(2)
    return values


def read_state(runner, root: str = "/") -> WorkState:
    """Blocking: realm list (unprivileged) and domain.conf."""
    from .commands import EXECUTABLES, argv
    if not runner.available(EXECUTABLES["realm"]):
        return WorkState(False)
    result = runner.run(argv("realm", "list"), REALM_LIST_TIMEOUT)
    if result.code != 0:
        text = " ".join((result.stderr or result.stdout or "").split())[:200]
        return WorkState(True, problem=text or f"realm exited with code {result.code}")
    joined = [d for d in parse_realms(result.stdout) if d.configured]
    if not joined:
        return WorkState(True)
    facts = parse_domain_file(probes.Root(root).read(DOMAIN_FILE))
    return WorkState(True, joined[0], facts.get("JOINED", "") if facts.get("DOMAIN") == joined[0].domain else "")


# --- what is typed --------------------------------------------------------------------------------------------

def domain_problem(text: str) -> str:
    name = text.strip().lower()
    if not name:
        return "Type the domain's name."
    if not DOMAIN_RE.fullmatch(name) or ".." in name:
        return "Type the domain's DNS name, for example corp.example.com."
    return ""


def user_problem(text: str) -> str:
    if not text:
        return "Type the user name of an account that may join devices to the domain."
    if not USER_RE.fullmatch(text):
        return "A user name is written like admin or admin@corp.example.com."
    return ""


def password_problem(text: str) -> str:
    if not text:
        return "Type the account's password."
    if len(text.encode("utf-8")) > MAX_PASSWORD_BYTES or "\n" in text or "\0" in text:
        return "This password cannot be used here."
    return ""


def ou_problem(text: str) -> str:
    if text and (len(text) > 512 or not OU_RE.fullmatch(text)):
        return "Write the organisational unit as a distinguished name, for example OU=Laptops,DC=corp,DC=example,DC=com."
    return ""


def computer_problem(text: str) -> str:
    if text and (not COMPUTER_RE.fullmatch(text) or text.isdigit()):
        return "A computer name has 1 to 15 letters, digits and hyphens."
    return ""


def split_names(text: str) -> list[str]:
    """Names typed one per line or separated by commas or semicolons, without repeats."""
    names: list[str] = []
    for part in re.split(r"[,;\n]", text or ""):
        name = " ".join(part.split())
        if name and name.lower() not in (n.lower() for n in names):
            names.append(name)
    return names


def names_problem(users: list[str], groups: list[str]) -> str:
    if not users and not groups:
        return "List at least one user or group, or choose who else may sign in."
    if len(users) + len(groups) > MAX_NAMES:
        return f"List at most {MAX_NAMES} users and groups."
    for name in users:
        if not USER_RE.fullmatch(name):
            return f"“{name[:40]}” is not a user name (a user name has no spaces)."
    for name in groups:
        if not GROUP_RE.fullmatch(name):
            return f"“{name[:40]}” is not a group name."
    return ""


def join_words(domain: str, user: str, ou: str = "", computer: str = "") -> tuple[str, ...]:
    words = ["realm-join", domain.strip().lower(), user]
    if ou:
        words.append(f"--computer-ou={ou}")
    if computer:
        words.append(f"--computer-name={computer}")
    return tuple(words)


def permit_words(domain: str, mode: str, users: list[str], groups: list[str]) -> tuple[str, ...]:
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    if mode != "listed":
        return ("realm-permit", domain, mode)
    return ("realm-permit", domain, "listed", *(f"user:{u}" for u in users), *(f"group:{g}" for g in groups))


def short_name(name: str, domain: str) -> str:
    """alice@corp.example.com -> alice, on the page of corp.example.com."""
    suffix = f"@{domain}"
    return name[:-len(suffix)] if name.lower().endswith(suffix.lower()) else name


# --- what the helper said -------------------------------------------------------------------------------------

def outcome_text(outcome) -> str:
    """The sentence of a realm operation's outcome, without the download hint of other operations."""
    text = (outcome.message or "").replace(_DOWNLOAD_HINT, "").strip()
    return text or "The operation failed."


def status_from(data: dict, message: str) -> Status:
    """Rows for the result of realm-status."""
    status = Status(data.get("reachable"), data.get("sssd_active"), data.get("online"),
                    data.get("cache_updated") or "", message)
    if not data.get("joined"):
        return status
    domain = data.get("domain", "")
    status.rows.append(("ok", "The domain answers", f"{domain}'s domain controllers can be reached.")
                       if status.reachable else
                       ("problem", "The domain does not answer",
                        "This device cannot reach the domain's DNS servers or domain controllers right now. People "
                        "who signed in here before can still sign in with their last password."))
    if status.sssd_active is False:
        status.rows.append(("problem", "The sign-in service is not running",
                            "SSSD, which checks work or school accounts, is stopped. Restart the device."))
    elif status.online is not None:
        status.rows.append(("ok", "The sign-in service is online", "Passwords are checked by the domain.")
                           if status.online else
                           ("note", "The sign-in service works without the network",
                            "Passwords are checked against what this device keeps from earlier sign-ins."))
    if status.cache_updated:
        status.rows.append(("note", "Last update from the domain", readable_time(status.cache_updated)))
    return status


def readable_time(stamp: str) -> str:
    """2026-12-06T09:14:00Z -> 6 December 2026, 09:14 (UTC)."""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):\d{2}Z", stamp or "")
    if not match:
        return stamp or ""
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December")
    year, month, day, hour, minute = match.groups()
    if not 1 <= int(month) <= 12:
        return stamp
    return f"{int(day)} {months[int(month) - 1]} {year}, {hour}:{minute} (UTC)"
