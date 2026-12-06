"""Work and school accounts: this device's membership of a domain, through realmd, SSSD and adcli.

    realm-discover DOMAIN      read-only: what the domain is (Active Directory, which also covers Samba AD
                               and Microsoft Entra Domain Services, or FreeIPA), whether it answers, and
                               which software this device still needs to join it
    realm-status               read-only: the domain this device belongs to, who may sign in, whether the
                               domain answers, whether the sign-in service (SSSD) is online, and when it
                               last refreshed what it keeps for signing in without the network
    realm-join DOMAIN USER [--computer-ou=DN] [--computer-name=NAME]
                               USER is an account of the domain that may join devices; its password is
                               the first line of standard input: never an argument, never in the
                               environment, never logged. realm turns it into a Kerberos ticket, and
                               realmd joins with adcli (Active Directory) or ipa-client-install (FreeIPA)
                               and configures SSSD, NSS and PAM
    realm-leave DOMAIN         removes this device's configuration for the domain; its computer account
                               stays in the directory (an administrator deletes it there)
    realm-permit DOMAIN all | none | listed [user:NAME | group:NAME]...
                               who may sign in: every user of the domain, nobody of it, or only the listed
                               users and members of the listed groups

After a join the helper adds what Boswas sets for every domain, and removes it when the device leaves:

    /etc/sssd/conf.d/50-boswas-DOMAIN.conf (0600)  cached credentials, so the people who signed in
                    before can sign in without the network for OFFLINE_SIGN_IN_DAYS days after they last
                    signed in with the domain answering (/etc/boswas/identity.conf, default 30; 0: no
                    limit); failed offline attempts are slowed down; home folders are always
                    /home/user@domain, whatever the directory says
    /etc/firefox-esr/boswas-sso.js (0644)           Kerberos single sign-on in Firefox ESR to the
                    domain's https web sites with the ticket from signing in
    /var/lib/boswas/identity/domain.conf (0644)     the domain's name, for the login screen ("Sign in to")
                    and Control Center, which run without privileges

Every program is started through the runner with a fixed argument list; names, the domain, the
organisational unit and the computer name are validated first. What realmd reports (from the network:
the name a domain controller gives, or from its configuration) is validated the same way before it is
used in an argument list or a file, and the domain a controller names must be the one that was typed.
"""

from __future__ import annotations

import os
import re
import stat
import time

from .context import Context
from .protocol import SysopsError, clip
from .runner import EXECUTABLES, argv

DISCOVER_TIMEOUT = 60.0
JOIN_TIMEOUT = 600.0
LEAVE_TIMEOUT = 300.0
PERMIT_TIMEOUT = 120.0
STATUS_TIMEOUT = 30.0
SERVICE_TIMEOUT = 90.0

MAX_SECRET = 1024
MAX_NAMES = 50

SSSD_DROPIN_DIR = "/etc/sssd/conf.d"
FIREFOX_PREFS = "/etc/firefox-esr/boswas-sso.js"
IDENTITY_DIR = "/var/lib/boswas/identity"
DOMAIN_FILE = "/var/lib/boswas/identity/domain.conf"
SSSD_CACHE = "/var/lib/sss/db/cache_{domain}.ldb"
MARKER = "Written by boswas-sysops"
# How long cached credentials work without the domain (days since the person last signed in while the domain
# answered): OFFLINE_SIGN_IN_DAYS in IDENTITY_CONF (boswas-identity), 0 = no limit. Read when the device joins.
IDENTITY_CONF = "/etc/boswas/identity.conf"
DEFAULT_OFFLINE_DAYS = 30
MAX_OFFLINE_DAYS = 3650

# DNS names of domains and servers: at least two labels, letters, digits and hyphens, at most 253 characters.
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN_RE = re.compile(rf"^(?=.{{3,253}}$){_LABEL}(?:\.{_LABEL})+$")
# An account: a sAMAccountName or an IPA user name, optionally with @domain (a user principal name).
USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._$-]{0,63}(@[A-Za-z0-9][A-Za-z0-9.-]{0,252})?$")
# A group may contain spaces ("Domain Users", "Boswas Laptop Users").
GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._$&()'-]{0,63}(@[A-Za-z0-9][A-Za-z0-9.-]{0,252})?$")
# A NetBIOS computer name: at most 15 characters.
COMPUTER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,14}$")
# An organisational unit's distinguished name: OU=...,OU=...,DC=...,DC=... (no escapes, no special characters).
_RDN_VALUE = r"[A-Za-z0-9][A-Za-z0-9 ._&()'/-]{0,63}"
OU_RE = re.compile(rf"^(?:OU|CN)={_RDN_VALUE}(?:,(?:OU|CN|DC)={_RDN_VALUE}){{0,15}}$", re.IGNORECASE)
# What realmd reports besides the domain's name: the Kerberos realm (upper-case DNS name) and the server software.
REALM_NAME_RE = re.compile(r"^[A-Z0-9](?:[A-Z0-9.-]{0,251}[A-Z0-9])?$")
SOFTWARE_RE = re.compile(r"^[a-z][a-z-]{0,39}$")
POLICIES = {"allow-any-login": "all", "allow-realm-logins": "all", "allow-permitted-logins": "listed",
            "deny-any-login": "none"}

AD, IPA = "active-directory", "ipa"
# realmd lists samba-common-bin for every Active Directory domain, but a join with adcli (the only membership
# software used here) never runs Samba's net: joined and signed in without it against Samba AD.
NOT_NEEDED_WITH_ADCLI = frozenset({"samba-common-bin"})
SOFTWARE_NAMES = {AD: "Active Directory", IPA: "FreeIPA"}
REQUIRED_PROGRAMS = {"realm": "realmd", "sssd": "sssd", "adcli": "adcli"}


# --- validation -----------------------------------------------------------------------------------------------

def domain_name(value: object) -> str:
    text = value.strip().lower() if isinstance(value, str) else ""
    if not DOMAIN_RE.fullmatch(text) or ".." in text:
        raise SysopsError("INVALID_ARGUMENT", "Type the domain's name, for example corp.example.com.")
    return text


def user_name(value: object) -> str:
    if not isinstance(value, str) or not USER_RE.fullmatch(value):
        raise SysopsError("INVALID_ARGUMENT", "Type the user name of an account that may join devices to the "
                                              "domain, for example admin or admin@corp.example.com.")
    return value


def join_arguments(args: list[str]) -> tuple[str, str, str | None, str | None]:
    """(domain, user, organisational unit, computer name) of realm-join."""
    if len(args) < 2:
        raise SysopsError("INVALID_ARGUMENT", "Name the domain and the account that joins this device.")
    domain, user = domain_name(args[0]), user_name(args[1])
    ou = computer = None
    for option in args[2:]:
        key, sep, value = option.partition("=") if isinstance(option, str) else ("", "", "")
        if key == "--computer-ou" and sep and ou is None:
            if len(value) > 512 or not OU_RE.fullmatch(value):
                raise SysopsError("INVALID_ARGUMENT", "The organisational unit must be written as a distinguished "
                                                      "name, for example OU=Laptops,DC=corp,DC=example,DC=com.")
            ou = value
        elif key == "--computer-name" and sep and computer is None:
            if not COMPUTER_RE.fullmatch(value) or value.isdigit():
                raise SysopsError("INVALID_ARGUMENT", "A computer name has 1 to 15 letters, digits and hyphens.")
            computer = value.upper()
        else:
            raise SysopsError("INVALID_ARGUMENT", "The only options are --computer-ou=DN and --computer-name=NAME, "
                                                  "each once.")
    return domain, user, ou, computer


def permit_arguments(args: list[str]) -> tuple[str, str, list[str], list[str]]:
    """(domain, mode, users, groups) of realm-permit."""
    if len(args) < 2:
        raise SysopsError("INVALID_ARGUMENT", "Name the domain and who may sign in (all, none or listed).")
    domain, mode, names = domain_name(args[0]), args[1], args[2:]
    if mode in ("all", "none"):
        if names:
            raise SysopsError("INVALID_ARGUMENT", f"'{mode}' takes no names.")
        return domain, mode, [], []
    if mode != "listed":
        raise SysopsError("INVALID_ARGUMENT", "Who may sign in is all, none or listed.")
    if not 1 <= len(names) <= MAX_NAMES:
        raise SysopsError("INVALID_ARGUMENT", f"List between 1 and {MAX_NAMES} users and groups.")
    users: list[str] = []
    groups: list[str] = []
    for item in names:
        kind, _, name = item.partition(":") if isinstance(item, str) else ("", "", "")
        if kind == "user" and USER_RE.fullmatch(name):
            target = users
        elif kind == "group" and GROUP_RE.fullmatch(name) and name == name.strip() and "  " not in name:
            target = groups
        else:
            raise SysopsError("INVALID_ARGUMENT", f"{clip(item, 80)!r} is not user:NAME or group:NAME.")
        if canonical(name, domain) not in (canonical(n, domain) for n in target):
            target.append(name)
    return domain, mode, users, groups


def canonical(name: str, domain: str) -> str:
    """A login or group name as realmd lists it: lower case, with @domain."""
    name = name.strip().lower()
    return name if "@" in name else f"{name}@{domain}"


# --- realm's output -------------------------------------------------------------------------------------------

def parse_realms(text: str) -> list[dict]:
    """The realms of `realm discover` and `realm list`: a name line, then indented "key: value" lines."""
    realms: list[dict] = []
    for raw in (text or "").splitlines():
        if not raw.strip():
            continue
        if not raw[:1].isspace():
            realms.append({"name": raw.strip()})
            continue
        if not realms or ":" not in raw:
            continue
        key, _, value = raw.strip().partition(":")
        key, value = key.strip(), value.strip()
        if key == "required-package":
            realms[-1].setdefault("required-package", []).append(value)
        elif key in ("permitted-logins", "permitted-groups", "login-formats"):
            realms[-1][key] = [v.strip() for v in value.split(",") if v.strip()]
        else:
            realms[-1][key] = value
    return realms


def valid_domain(value: object) -> str:
    """The domain name if it is a valid one (domain_name), else ""."""
    try:
        return domain_name(value)
    except SysopsError:
        return ""


def realm_facts(realm: dict) -> dict:
    """What a caller needs of one realm. Names come from the network (a domain controller's answer) or realmd's
    configuration: the domain, the realm and the software are kept only if valid ("" otherwise)."""
    software = realm.get("server-software", "")
    software = software if SOFTWARE_RE.fullmatch(software) else ""
    configured = realm.get("configured", "no")
    realm_name = realm.get("realm-name", "")
    return {
        "domain": valid_domain(realm.get("domain-name") or realm.get("name") or ""),
        "realm": realm_name if REALM_NAME_RE.fullmatch(realm_name) else "",
        "server_software": software,
        "server_software_name": SOFTWARE_NAMES.get(software, software or "unknown"),
        "client_software": realm.get("client-software", ""),
        "configured": configured not in ("", "no"),
        "required_packages": list(realm.get("required-package", [])),
        "login_formats": list(realm.get("login-formats", [])),
        "login_policy": POLICIES.get(realm.get("login-policy", ""), ""),
        "permitted_logins": list(realm.get("permitted-logins", [])),
        "permitted_groups": list(realm.get("permitted-groups", [])),
    }


def _reason(output: str) -> tuple[str, str, str]:
    """(result code, reason, sentence for the user) for a failed realm command."""
    text = output.lower()
    if "clock skew" in text:
        return ("FAILED", "clock", "The clock of this device and the domain's differ by more than five minutes. "
                                   "Turn on automatic time (Time & language), then try again.")
    if any(s in text for s in ("preauthentication failed", "password incorrect", "invalid password",
                               "not found in kerberos database", "client not found", "couldn't authenticate")):
        return ("FAILED", "credentials", "The user name or the password is not correct.")
    if "password has expired" in text or "password expired" in text:
        return ("FAILED", "credentials", "The password of this account has expired. Change it on a device of the "
                                         "domain, then try again.")
    if any(s in text for s in ("insufficient permissions", "insufficient access", "access denied",
                               "not authorized", "constraint violation")):
        return ("FAILED", "permission", "This account may not join devices to the domain, or to the chosen "
                                        "organisational unit. Ask the domain's administrator.")
    if "already joined" in text or "already configured" in text:
        return ("NOT_ALLOWED", "already-joined", "This device already belongs to a domain. Disconnect it first.")
    if "necessary packages" in text or "not installed" in text:
        return ("UNSUPPORTED", "packages", "Software this device needs for the domain is not installed.")
    if any(s in text for s in ("no such realm", "cannot contact any kdc", "couldn't resolve", "cannot find kdc",
                               "couldn't connect", "network is unreachable", "timed out", "no route to host",
                               "can't contact ldap server", "cannot contact")):
        return ("NETWORK", "unreachable", "The domain could not be reached. Check its name and the network "
                                          "connection: this device must reach the domain's DNS servers and "
                                          "domain controllers.")
    return ("FAILED", "other", "The domain refused the request or realmd failed. The details say what it reported.")


def _detail(*texts: str, secret: bytes | None = None) -> str:
    """The last lines of a tool's output, with the password masked should it ever appear there."""
    lines = [line.strip() for text in texts for line in (text or "").splitlines() if line.strip()]
    detail = "\n".join(lines[-12:])[-1500:]
    if secret:
        typed = secret.decode("utf-8", errors="ignore")
        if typed:
            detail = detail.replace(typed, "********")
    return detail


# --- helpers --------------------------------------------------------------------------------------------------

def _require_realmd(ctx: Context) -> None:
    if not ctx.root.executable(EXECUTABLES["realm"]):
        raise SysopsError("UNSUPPORTED", "Work and school accounts need realmd, SSSD and adcli (packages realmd, "
                                         "sssd, adcli), which are not installed on this device.")


def _realms(ctx: Context) -> list[dict]:
    """The realms this device is configured for (realm list), as facts."""
    result = ctx.runner.run(argv("realm", "list"), STATUS_TIMEOUT)
    if result.code != 0:
        raise SysopsError("FAILED", "realmd did not answer.", {"detail": _detail(result.stderr, result.stdout)})
    facts = [realm_facts(r) for r in parse_realms(result.stdout)]
    return [f for f in facts if f["configured"] and f["domain"]]


def _joined(ctx: Context, domain: str) -> dict:
    for realm in _realms(ctx):
        if realm["domain"] == domain:
            return realm
    raise SysopsError("NOT_FOUND", f"This device does not belong to {domain}.")


def _discover(ctx: Context, domain: str) -> dict | None:
    """What `realm discover` found for ``domain`` (None: nothing answered). Its "domain" is the name the domain
    controller gave, validated ("" if invalid): callers require it to be ``domain`` (_answered_as)."""
    result = ctx.runner.run(argv("realm", "discover", "--verbose", domain), DISCOVER_TIMEOUT)
    realms = [realm_facts(r) for r in parse_realms(result.stdout)] if result.code == 0 else []
    usable = [r for r in realms if r["server_software"] in (AD, IPA)]
    return (usable or realms or [None])[0]


def _answered_as(found: dict, domain: str) -> str | None:
    """None if the domain controller named the domain that was typed; otherwise the (valid) name it gave, or ""
    for a name that is not a domain name. A controller, or whoever answers in its place on the network, must
    not choose which domain this device joins."""
    return None if found["domain"] == domain else found["domain"]


def _needed(found: dict) -> list[str]:
    """The packages the domain needs, as realmd lists them, less what an adcli join does not use."""
    packages = found["required_packages"]
    if found["server_software"] == AD:
        packages = [p for p in packages if p not in NOT_NEEDED_WITH_ADCLI]
    return packages


def _installed(ctx: Context, packages: list[str]) -> list[str]:
    """The packages of ``packages`` that are not installed."""
    names = [p for p in packages if re.fullmatch(r"[a-z0-9][a-z0-9+.-]{0,99}", p)]
    if not names:
        return []
    # dpkg-query expands the \t and \n escape sequences of the format itself.
    result = ctx.runner.run(argv("dpkg-query", "-W", "-f", r"${Package}\t${db:Status-Status}\n", *names), 60.0)
    installed = set()
    for line in result.stdout.splitlines():
        name, _, status = line.partition("\t")
        if status.strip() == "installed":
            installed.add(name.strip())
    return [p for p in names if p not in installed]


def _read_secret(ctx: Context) -> bytes:
    raw = ctx.secret() if ctx.secret is not None else None
    if raw is None:
        raise SysopsError("INVALID_ARGUMENT", "No password was given on standard input.")
    secret = bytes(raw).split(b"\n", 1)[0].rstrip(b"\r")
    if not secret or len(secret) > MAX_SECRET or b"\0" in secret:
        raise SysopsError("INVALID_ARGUMENT", "Type the password of the account.")
    return secret


def sssd_dropin_path(domain: str) -> str:
    return f"{SSSD_DROPIN_DIR}/50-boswas-{domain}.conf"


def offline_days(ctx: Context) -> int:
    """OFFLINE_SIGN_IN_DAYS of IDENTITY_CONF: 0 to MAX_OFFLINE_DAYS; DEFAULT_OFFLINE_DAYS if missing or invalid."""
    text = ctx.root.read(IDENTITY_CONF, 64 * 1024) or ""
    value = None
    for line in text.splitlines():
        key, sep, raw = line.strip().partition("=")
        if sep and key.strip() == "OFFLINE_SIGN_IN_DAYS":
            value = raw.strip().strip('"')
    if value is not None and value.isdigit() and len(value) <= 4 and int(value) <= MAX_OFFLINE_DAYS:
        return int(value)
    if value is not None:
        ctx.emit.log(f"{IDENTITY_CONF}: OFFLINE_SIGN_IN_DAYS must be a number of days from 0 to {MAX_OFFLINE_DAYS}; "
                     f"using {DEFAULT_OFFLINE_DAYS}.", "warning")
    return DEFAULT_OFFLINE_DAYS


def sssd_dropin(domain: str, software: str = AD, days: int = DEFAULT_OFFLINE_DAYS) -> str:
    """Boswas's SSSD settings for a domain realmd configured (a drop-in: realmd's sssd.conf stays as it wrote it)."""
    if not 0 <= days <= MAX_OFFLINE_DAYS:
        raise ValueError(days)
    limit = (f"for {days} days after they last signed in while the domain answered" if days else
             "with no time limit (OFFLINE_SIGN_IN_DAYS=0)")
    text = (f"# {MARKER} when this device joined {domain}; removed when it leaves the domain.\n"
            "# The people who signed in before can sign in without the network (cached credentials),\n"
            f"# {limit};\n"
            "# five failed attempts without the network make the next one wait five minutes.\n"
            "# Home folders are /home/user@domain whatever the directory says (the login screen expects\n"
            "# them there, and pam_mkhomedir must never create one elsewhere).\n"
            f"[domain/{domain}]\n"
            "cache_credentials = True\n"
            "krb5_store_password_if_offline = True\n"
            "override_homedir = /home/%u@%d\n")
    if software == AD:
        # SSSD applies the domain's Group Policy logon rights (ad_gpo_access_control = enforcing) and refuses
        # PAM services it cannot map: the login screen (greetd) and the lock screen are interactive logons,
        # like the console's "login" ("Allow log on locally" of the domain's policy decides).
        text += "ad_gpo_map_interactive = +greetd, +boswas-lock\n"
    text += ("\n"
             "[pam]\n"
             f"offline_credentials_expiration = {days}\n"
             "offline_failed_login_attempts = 5\n"
             "offline_failed_login_delay = 5\n")
    if software == AD:
        # The InfoPipe responder (package sssd-dbus, root only) answers realm-status's online check (sssctl).
        text += ("\n"
                 "[sssd]\n"
                 "services = nss, pam, ifp\n")
    return text


def firefox_prefs(domain: str) -> str:
    # Firefox matches each entry as [scheme://]host[:port]: with a scheme, only that scheme; a host matches
    # itself and its subdomains. "https://DOMAIN" never offers a ticket to a plain-http site, which anyone
    # who can spoof DNS on the network could relay to another Kerberos service.
    return (f"// {MARKER} when this device joined {domain}; removed when it leaves the domain.\n"
            "// Firefox signs in to the domain's https web sites with the Kerberos ticket from signing in to\n"
            "// Boswas OS (SPNEGO); never to http sites. Credentials are never delegated to the sites.\n"
            f'pref("network.negotiate-auth.trusted-uris", "https://{domain}");\n')


def domain_file(facts: dict, now: float | None = None) -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if now is None else now))
    return (f"# {MARKER}: the work or school domain of this device, for the login screen and Control Center.\n"
            f'DOMAIN="{facts["domain"]}"\n'
            f'REALM="{facts["realm"]}"\n'
            f'SERVER_SOFTWARE="{facts["server_software"]}"\n'
            f'JOINED="{stamp}"\n')


def _remove_ours(ctx: Context, path: str) -> bool:
    """Removes a file this helper wrote (it carries the marker); a file someone else put there stays."""
    text = ctx.root.read(path, 64 * 1024)
    if text is None or MARKER not in text or not ctx.root.is_file(path):
        return False
    return ctx.root.remove_file(path)


def _write_extras(ctx: Context, facts: dict) -> list[str]:
    """The files Boswas adds for a joined domain; the problems, if any."""
    problems = []
    domain = domain_name(facts["domain"])
    days = offline_days(ctx)
    for path, text, mode in ((sssd_dropin_path(domain), sssd_dropin(domain, facts["server_software"], days), 0o600),
                             (FIREFOX_PREFS, firefox_prefs(domain), 0o644),
                             (DOMAIN_FILE, domain_file(facts), 0o644)):
        try:
            if path == DOMAIN_FILE:
                os.makedirs(ctx.root(IDENTITY_DIR), mode=0o755, exist_ok=True)
            if path == FIREFOX_PREFS and not os.path.isdir(ctx.root(os.path.dirname(FIREFOX_PREFS))):
                continue                    # no Firefox ESR on this device
            ctx.root.write_file(path, text, mode)
        except OSError as exc:
            problems.append(f"{path}: {exc.strerror or exc}")
    return problems


def _restart_sssd(ctx: Context) -> str:
    result = ctx.runner.run(argv("systemctl", "restart", "sssd.service"), SERVICE_TIMEOUT)
    return "" if result.code == 0 else _detail(result.stderr, result.stdout) or f"exit code {result.code}"


# --- operations -----------------------------------------------------------------------------------------------

def discover(ctx: Context, args: list[str]) -> tuple[str, dict]:
    if len(args) != 1:
        raise SysopsError("INVALID_ARGUMENT", "Name exactly one domain.")
    domain = domain_name(args[0])
    _require_realmd(ctx)
    ctx.emit.progress("inspect", None, f"Looking for {domain}", cancellable=False)
    found = _discover(ctx, domain)
    if found is None:
        raise SysopsError("NETWORK", f"No domain called {domain} answered. Check the name and the network "
                                     "connection: this device must reach the domain's DNS servers.",
                          {"domain": domain, "reachable": False})
    other = _answered_as(found, domain)
    if other is not None:
        return ((f"{domain} answered as the domain {other}. To join it, type {other}." if other else
                 f"{domain} answered with a name that is not a domain name. Check the name and the network."),
                {"domain": domain, "reachable": True, "supported": False, "reason": "other-name",
                 "answered_as": other, "missing_packages": []})
    software = found["server_software"]
    supported = software in (AD, IPA)
    missing = _installed(ctx, _needed(found)) if supported else []
    data = {**found, "reachable": True, "supported": supported, "missing_packages": missing}
    if not supported:
        return (f"{found['domain'] or domain} answered, but it is not an Active Directory or FreeIPA domain, which "
                "is what Boswas OS can join.", data)
    if missing:
        return (f"Found the {SOFTWARE_NAMES[software]} domain {found['domain']}. To join it, this device first "
                f"needs: {', '.join(missing)}.", data)
    return f"Found the {SOFTWARE_NAMES[software]} domain {found['domain']} ({found['realm']}).", data


def status(ctx: Context, args: list[str]) -> tuple[str, dict]:
    if args:
        raise SysopsError("INVALID_ARGUMENT", "This operation takes no arguments.")
    if not ctx.root.executable(EXECUTABLES["realm"]):
        return "Work and school accounts are not available: realmd is not installed.", {"joined": False,
                                                                                         "available": False}
    joined = _realms(ctx)
    if not joined:
        return "This device does not belong to a domain.", {"joined": False, "available": True}
    facts = joined[0]
    domain = facts["domain"]
    ctx.emit.progress("inspect", None, f"Checking {domain}", cancellable=False)
    found = _discover(ctx, domain)
    reachable = found is not None and _answered_as(found, domain) is None
    active = ctx.runner.run(argv("systemctl", "is-active", "sssd.service"), STATUS_TIMEOUT)
    sssd_active = active.stdout.strip() == "active"
    online = None
    if sssd_active and ctx.root.executable(EXECUTABLES["sssctl"]):
        state = ctx.runner.run(argv("sssctl", "domain-status", "--online", domain), STATUS_TIMEOUT)
        match = re.search(r"online status:\s*(online|offline)", state.stdout.lower())
        online = (match.group(1) == "online") if state.code == 0 and match else None
    cache = None
    try:
        st = os.stat(ctx.root(SSSD_CACHE.format(domain=domain)))
        if stat.S_ISREG(st.st_mode):
            cache = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime))
    except OSError:
        pass
    data = {**facts, "joined": True, "available": True, "reachable": reachable, "sssd_active": sssd_active,
            "online": online, "cache_updated": cache}
    if not sssd_active:
        message = f"This device belongs to {domain}, but its sign-in service (SSSD) is not running."
    elif reachable and online is not False:
        message = f"This device belongs to {domain}, and the domain answers."
    else:
        message = (f"This device belongs to {domain}, which does not answer right now. People who signed in on this "
                   "device before can still sign in.")
    return message, data


def join(ctx: Context, args: list[str]) -> tuple[str, dict]:
    domain, user, ou, computer = join_arguments(args)
    _require_realmd(ctx)
    secret = _read_secret(ctx)
    current = _realms(ctx)
    if current:
        raise SysopsError("NOT_ALLOWED", f"This device already belongs to {current[0]['domain']}. Disconnect it "
                                         "first.", {"reason": "already-joined", "domain": current[0]["domain"]})
    ctx.emit.progress("inspect", None, f"Looking for {domain}", cancellable=False)
    found = _discover(ctx, domain)
    if found is None:
        raise SysopsError("NETWORK", f"No domain called {domain} answered. Check the name and the network "
                                     "connection.", {"reason": "unreachable", "domain": domain})
    other = _answered_as(found, domain)
    if other is not None:
        raise SysopsError("NOT_ALLOWED", (f"{domain} answered as another domain, {other}. Nothing was changed; to "
                                          f"join {other}, type its name." if other else
                                          f"{domain} answered with a name that is not a domain name. Nothing was "
                                          "changed."),
                          {"reason": "other-name", "domain": domain, "answered_as": other})
    software = found["server_software"]
    if software not in (AD, IPA):
        raise SysopsError("UNSUPPORTED", f"{domain} is not an Active Directory or FreeIPA domain.",
                          {"reason": "unsupported", "domain": domain, "server_software": software})
    missing = _installed(ctx, _needed(found))
    if missing:
        raise SysopsError("UNSUPPORTED", f"To join {domain}, this device first needs: {', '.join(missing)}.",
                          {"reason": "packages", "missing_packages": missing, "domain": domain})
    if software == IPA and computer:
        raise SysopsError("INVALID_ARGUMENT", "A computer name can be chosen only for Active Directory domains; "
                                              "FreeIPA uses the device's host name.")
    words = ["join", "--verbose", "--client-software=sssd", f"--user={user}"]
    if software == AD:
        words.append("--membership-software=adcli")
        if computer:
            words.append(f"--computer-name={computer}")
    else:
        words.append("--server-software=ipa")
    if ou:
        words.append(f"--computer-ou={ou}")
    words.append(domain)                  # validated, and what the domain controller answered as
    ctx.emit.progress("configure", None, f"Joining {domain}", cancellable=False)
    result = ctx.runner.run(argv("realm", *words), JOIN_TIMEOUT, secret=secret)
    if result.code != 0:
        code, reason, sentence = _reason(result.stderr + "\n" + result.stdout)
        raise SysopsError(code, sentence, {"reason": reason, "domain": domain,
                                           "detail": _detail(result.stderr, result.stdout, secret=secret)})
    del secret
    joined = next((r for r in _realms(ctx) if r["domain"] == domain), None)
    if joined is None:
        raise SysopsError("FAILED", "realm reported success, but the device does not list the domain.",
                          {"reason": "other", "domain": domain})
    problems = _write_extras(ctx, joined)
    restart = _restart_sssd(ctx)
    data = {**joined, "warnings": problems + ([f"sssd: {restart}"] if restart else [])}
    if data["warnings"]:
        ctx.emit.log("Joined, but some of Boswas's settings for the domain could not be applied.", "warning")
    return (f"This device joined {joined['domain']}. People with an account there can now sign in to it.", data)


def leave(ctx: Context, args: list[str]) -> tuple[str, dict]:
    if len(args) != 1:
        raise SysopsError("INVALID_ARGUMENT", "Name exactly one domain.")
    domain = domain_name(args[0])
    _require_realmd(ctx)
    _joined(ctx, domain)
    ctx.emit.progress("configure", None, f"Leaving {domain}", cancellable=False)
    result = ctx.runner.run(argv("realm", "leave", "--verbose", domain), LEAVE_TIMEOUT)
    if result.code != 0:
        code, reason, sentence = _reason(result.stderr + "\n" + result.stdout)
        if reason == "already-joined":
            code, reason, sentence = "FAILED", "other", "realmd could not remove the domain's configuration."
        raise SysopsError(code, sentence, {"reason": reason, "domain": domain,
                                           "detail": _detail(result.stderr, result.stdout)})
    removed = [path for path in (sssd_dropin_path(domain), FIREFOX_PREFS, DOMAIN_FILE) if _remove_ours(ctx, path)]
    return (f"This device left {domain}. Its computer account stays in the domain until an administrator deletes "
            "it there. Accounts of the domain can no longer sign in; their home folders stay on this device.",
            {"domain": domain, "removed": removed})


def permit(ctx: Context, args: list[str]) -> tuple[str, dict]:
    domain, mode, users, groups = permit_arguments(args)
    _require_realmd(ctx)
    current = _joined(ctx, domain)
    # realm names a configured realm by its domain name, and wants logins in its login format (user@domain).
    realm_option = f"--realm={domain}"
    users = [u if "@" in u else f"{u}@{domain}" for u in users]
    commands: list[list[str]] = []
    if mode == "all":
        commands.append(argv("realm", "permit", "--all", realm_option))
    elif mode == "none":
        commands.append(argv("realm", "deny", "--all", realm_option))
    else:
        wanted_users = {canonical(u, domain) for u in users}
        wanted_groups = {canonical(g, domain) for g in groups}
        stale_users = [n for n in current["permitted_logins"] if canonical(n, domain) not in wanted_users]
        stale_groups = [n for n in current["permitted_groups"] if canonical(n, domain) not in wanted_groups]
        # Names realm lists go back into realm's argument list: the same rules as typed names (never an option).
        odd = [n for n in stale_users if not USER_RE.fullmatch(n)] + \
            [n for n in stale_groups if not GROUP_RE.fullmatch(n) or n != n.strip() or "  " in n]
        if odd:
            raise SysopsError("FAILED", "This device's list of who may sign in holds a name that cannot be changed "
                                        "here. Change it with realm permit, or allow everyone first.",
                              {"domain": domain, "names": [clip(n, 80) for n in odd[:5]]})
        if stale_users:
            commands.append(argv("realm", "permit", "--withdraw", realm_option, *stale_users))
        if stale_groups:
            commands.append(argv("realm", "permit", "--withdraw", "--groups", realm_option, *stale_groups))
        if users:
            commands.append(argv("realm", "permit", realm_option, *users))
        if groups:
            commands.append(argv("realm", "permit", "--groups", realm_option, *groups))
    ctx.emit.progress("configure", None, "Changing who may sign in", cancellable=False)
    for command in commands:
        result = ctx.runner.run(command, PERMIT_TIMEOUT)
        if result.code != 0:
            raise SysopsError("FAILED", "Who may sign in could not be changed.",
                              {"domain": domain, "detail": _detail(result.stderr, result.stdout)})
    after = _joined(ctx, domain)
    data = {"domain": domain, "login_policy": after["login_policy"], "permitted_logins": after["permitted_logins"],
            "permitted_groups": after["permitted_groups"]}
    if mode == "all":
        return f"Every user of {domain} may sign in to this device.", data
    if mode == "none":
        return f"No user of {domain} may sign in to this device; local accounts still can.", data
    return f"Only the listed users and groups of {domain} may sign in to this device.", data
