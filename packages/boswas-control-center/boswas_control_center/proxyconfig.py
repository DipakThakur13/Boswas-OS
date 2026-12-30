"""The proxy a person sets for their own session: Settings > Network & internet > Proxy (no Qt).

A proxy has three forms, as in the settings of other desktops: none; manual (a proxy for HTTP, one for
HTTPS or the same, optionally a SOCKS proxy, and the hosts that are reached directly); automatic (the address
of a configuration file, PAC). It is the person's own setting and needs no administrator. Nothing here is
a secret: an address with a user name or a password is refused, because both places it is written to can be
read by every program the person runs.

Where it is written (ui/settings/connectivity.py does the writing, with these values):

  <config>/environment.d/90-boswas-proxy.conf   the setting itself, as the variables programs read:
                                               http_proxy, https_proxy, all_proxy (SOCKS), no_proxy and their
                                               upper-case forms, auto_proxy (the PAC address, which Chromium
                                               reads). systemd's user manager reads the file when the person
                                               signs in (environment.d(5)), and /etc/profile.d/boswas-proxy.sh
                                               exports it into the session and every login shell. Settings
                                               reads its own setting back from this file; removing it is "off"
  GSettings org.gnome.system.proxy             mode, autoconfig-url, ignore-hosts, and host and port of
                                               .http, .https and .socks: Firefox and Thunderbird read these
                                               while they run ("Use system proxy settings")
  the user manager and D-Bus activation        the same variables for what they start from now on

What reads what on the Boswas desktop (XDG_CURRENT_DESKTOP=Boswas) was checked against the programs' sources:
Firefox reads the GSettings keys whenever their schema is installed; Chromium and GLib's own resolver read
them only on desktops they know by name, and here take the environment variables of the moment they started.
So a change reaches Firefox at once and everything else when it next starts with the session's new
environment, which is at the next sign-in.

The environment file is written in exactly one form (render_environment) and read back strictly
(parse_environment): a file that is anything else is not this page's setting, and the page says so.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass

OFF, MANUAL, AUTO = "off", "manual", "auto"
MODES = (OFF, MANUAL, AUTO)
ENV_FILE = "environment.d/90-boswas-proxy.conf"          # below the user's config directory (userfiles)
SCHEMA = "org.gnome.system.proxy"
# The variables this page writes: the lower-case names programs agree on, their upper-case forms for the
# programs that read only those, and auto_proxy for an automatic configuration.
LOWER = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
VARIABLES = (*LOWER, *(name.upper() for name in LOWER), "auto_proxy")
DEFAULT_BYPASS = ("localhost", "127.0.0.0/8", "::1")
MAX_BYPASS = 100
MAX_URL = 2048
MAX_FILE = 64 * 1024
HEADER = ("# Boswas OS: the proxy you set in Settings > Network & internet > Proxy.\n"
          "# Settings writes this file and removes it when the proxy is turned off; your session reads it when\n"
          "# you sign in (environment.d(5), /etc/profile.d/boswas-proxy.sh). Never put a password here: every\n"
          "# program you run can read this file.\n")
CREDENTIALS = ("An address with a user name or a password is not accepted: this setting is kept where every "
               "program you run can read it. A proxy that asks for a sign-in asks in the browser.")

_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOST_RE = re.compile(rf"{_LABEL}(?:\.{_LABEL})*\.?")
_PATH_RE = re.compile(r"[A-Za-z0-9._~/?&=%+,:-]*")
_ENV_VALUE_RE = re.compile(r"[A-Za-z0-9._~:/?&=%+,\[\]-]+")
_ENV_LINE_RE = re.compile(r"([A-Za-z_]+)=(.*)")


@dataclass(frozen=True)
class Proxy:
    mode: str = OFF
    http_host: str = ""
    http_port: int = 0
    https_host: str = ""             # the proxy for HTTPS; the HTTP proxy's again for "the same"
    https_port: int = 0
    socks_host: str = ""
    socks_port: int = 0
    bypass: tuple[str, ...] = ()
    pac_url: str = ""

    @property
    def same_for_https(self) -> bool:
        return (self.https_host, self.https_port) == (self.http_host, self.http_port)


# --- what is typed ------------------------------------------------------------------------------------------

def _ip(text: str):
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def normal_host(text: object) -> str:
    """A host as it is kept: a DNS name in lower case without a final dot, an IPv4 address, or an IPv6 address
    without brackets; "" when the text is none of them."""
    if not isinstance(text, str):
        return ""
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        address = _ip(text[1:-1])
        return str(address) if address is not None and address.version == 6 else ""
    address = _ip(text)
    if address is not None:
        return str(address)
    if len(text) > 253 or not _HOST_RE.fullmatch(text) or text.rstrip(".").rsplit(".", 1)[-1].isdigit():
        return ""                    # a name whose last label is a number is a mistyped address
    return text.rstrip(".").lower()


def host_problem(text: object, what: str = "The address") -> str:
    """Why a typed proxy address cannot be used ("" when it can; an empty one is for the caller to judge)."""
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        return ""
    if "@" in text:
        return CREDENTIALS
    if normal_host(text):
        return ""
    if "://" in text or "/" in text:
        return f"{what} is a host name or an IP address only, without http:// and without a path."
    if text.count(":") == 1:
        return f"{what} is a host name or an IP address only: the port goes into the box next to it."
    return f"{what} is not a host name or an IP address."


def normal_port(text: object) -> int:
    """1 to 65535 from typed digits; 0 for anything else."""
    if isinstance(text, int) and not isinstance(text, bool):
        text = str(text)
    text = text.strip() if isinstance(text, str) else ""
    if not text.isascii() or not text.isdigit() or len(text) > 5:
        return 0
    return int(text) if 1 <= int(text) <= 65535 else 0


def port_problem(text: object) -> str:
    text = text.strip() if isinstance(text, str) else ""
    return "" if not text or normal_port(text) else "A port is a number from 1 to 65535."


def _bypass_entry(text: str) -> str:
    """One host that is reached directly, as it is kept; "" when it is none.

    A host name ("intranet", "www.example.org"), a domain with everything below it ("*.example.org", also
    written ".example.org"), an address, or a network ("10.0.0.0/8", "fe80::/10").
    """
    text = text.strip()
    if text.startswith("*.") or text.startswith("."):
        rest = normal_host(text.lstrip("*").lstrip("."))
        return f"*.{rest}" if rest and _ip(rest) is None else ""
    if "/" in text:
        try:
            return str(ipaddress.ip_network(text, strict=False))
        except ValueError:
            return ""
    return normal_host(text)


def split_bypass(text: object) -> list[str]:
    return [part for part in re.split(r"[,;\s]+", text if isinstance(text, str) else "") if part]


def normal_bypass(text: object) -> tuple[str, ...]:
    """The hosts typed, each once, in the form they are kept; entries that are none are left out."""
    found: list[str] = []
    for part in split_bypass(text):
        entry = _bypass_entry(part)
        if entry and entry not in found:
            found.append(entry)
    return tuple(found[:MAX_BYPASS])


def bypass_problem(text: object) -> str:
    parts = split_bypass(text)
    if len(parts) > MAX_BYPASS:
        return f"At most {MAX_BYPASS} hosts can be listed."
    for part in parts:
        if "@" in part:
            return CREDENTIALS
        if not _bypass_entry(part):
            return (f"“{part[:60]}” is not a host name, a domain (*.example.org), an address or a network "
                    "(10.0.0.0/8).")
    return ""


def normal_pac(text: object) -> str:
    """An http or https address of a configuration file as it is kept; "" when it is none."""
    text = text.strip() if isinstance(text, str) else ""
    match = re.fullmatch(r"(https?)://(\[[0-9A-Fa-f:.]+\]|[^/:?#\[\]@\s]+)(?::([0-9]{1,5}))?(/.*)?", text)
    if match is None or len(text) > MAX_URL:
        return ""
    scheme, host, port, path = match.groups()
    name = normal_host(host)
    if not name or (port is not None and not normal_port(port)) or not _PATH_RE.fullmatch(path or ""):
        return ""
    shown = f"[{name}]" if ":" in name else name
    return f"{scheme}://{shown}" + (f":{int(port)}" if port is not None else "") + (path or "/")


def pac_problem(text: object) -> str:
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        return ""
    if "@" in text:
        return CREDENTIALS
    if normal_pac(text):
        return ""
    if not re.match(r"https?://", text):
        return "The address of a configuration file begins with https:// or http://."
    return ("This is not an address Settings can keep: a host, optionally a port and a path, without spaces, "
            "quotes, # or $.")


def pac_warning(text: object) -> str:
    """What to know about an address that is valid."""
    return ("Over http the configuration can be changed by anyone on the network on its way here. Use https "
            "where the server offers it.") if normal_pac(text).startswith("http://") else ""


# --- a whole setting ---------------------------------------------------------------------------------------

def manual(http_host: object = "", http_port: object = "", *, same: bool = True, https_host: object = "",
           https_port: object = "", socks_host: object = "", socks_port: object = "", bypass: object = "") -> Proxy:
    """The manual setting typed into the page, normalised (see problem() for what is wrong with it)."""
    http = (normal_host(http_host), normal_port(http_port))
    https = http if same else (normal_host(https_host), normal_port(https_port))
    socks = (normal_host(socks_host), normal_port(socks_port))
    return Proxy(MANUAL, *http, *https, *socks, normal_bypass(bypass))


def problem(proxy: object) -> str:
    """Why a setting cannot be written ("" when it can). Every value is checked again, whoever built it."""
    if not isinstance(proxy, Proxy) or proxy.mode not in MODES:
        return "This is not a proxy setting."
    if proxy.mode == OFF:
        return ""
    if proxy.mode == AUTO:
        return "" if proxy.pac_url and normal_pac(proxy.pac_url) == proxy.pac_url else \
            "Type the address of the configuration file, beginning with https:// or http://."
    pairs = (("HTTP proxy", proxy.http_host, proxy.http_port), ("HTTPS proxy", proxy.https_host, proxy.https_port),
             ("SOCKS proxy", proxy.socks_host, proxy.socks_port))
    for what, host, port in pairs:
        if bool(host) != bool(port):
            return f"The {what} needs an address and a port."
        if host and (normal_host(host) != host or isinstance(port, bool) or not isinstance(port, int)
                     or not 1 <= port <= 65535):
            return f"The {what} is not a host and a port from 1 to 65535."
    if not any(host for _what, host, _port in pairs):
        return "Type the address and the port of at least one proxy."
    if len(proxy.bypass) > MAX_BYPASS or any(_bypass_entry(entry) != entry for entry in proxy.bypass):
        return "The list of hosts that are reached directly holds something that is not a host."
    return ""


def _authority(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def environment(proxy: Proxy) -> dict[str, str]:
    """The variables of a setting, {name: value}; none for "off". Raises ValueError for an invalid setting."""
    wrong = problem(proxy)
    if wrong:
        raise ValueError(wrong)
    values: dict[str, str] = {}
    if proxy.mode == AUTO:
        return {"auto_proxy": proxy.pac_url}
    if proxy.mode == MANUAL:
        if proxy.http_host:
            values["http_proxy"] = "http://" + _authority(proxy.http_host, proxy.http_port)
        if proxy.https_host:
            values["https_proxy"] = "http://" + _authority(proxy.https_host, proxy.https_port)
        if proxy.socks_host:
            values["all_proxy"] = "socks5://" + _authority(proxy.socks_host, proxy.socks_port)
        if proxy.bypass:
            # Programs that read no_proxy know a leading dot for "everything below", not "*.".
            values["no_proxy"] = ",".join(entry[1:] if entry.startswith("*.") else entry for entry in proxy.bypass)
    return {**values, **{name.upper(): value for name, value in values.items()}}


def valid_assignment(name: object, value: object) -> bool:
    """Whether NAME=value is something this page writes for a proxy (the command builders ask)."""
    if name not in VARIABLES or not isinstance(value, str) or len(value) > MAX_URL + 64 or \
            not _ENV_VALUE_RE.fullmatch(value):
        return False
    lower = name.lower()
    if lower == "auto_proxy":
        return normal_pac(value) == value
    if lower == "no_proxy":
        parts = value.split(",")
        return len(parts) <= MAX_BYPASS and all(part and _bypass_entry(part) for part in parts)
    match = re.fullmatch(r"(http|socks5)://(\[[0-9a-f:.]+\]|[^\[\]:/]+):([0-9]{1,5})", value)
    if match is None or (match.group(1) == "socks5") != (lower == "all_proxy"):
        return False
    return bool(normal_host(match.group(2))) and bool(normal_port(match.group(3)))


def render_environment(proxy: Proxy) -> bytes:
    """The environment file of a setting (never for "off": that is no file)."""
    values = environment(proxy)
    if not values:
        raise ValueError("no proxy: there is no file to write")
    lines = [f"{name}={values[name]}" for name in VARIABLES if name in values]
    return (HEADER + "\n".join(lines) + "\n").encode("utf-8")


def _host_port(value: str, scheme: str) -> tuple[str, int] | None:
    match = re.fullmatch(rf"{scheme}://(\[[0-9a-f:.]+\]|[^\[\]:/]+):([0-9]{{1,5}})", value)
    if match is None:
        return None
    host, port = normal_host(match.group(1)), normal_port(match.group(2))
    return (host, port) if host and port else None


def parse_environment(text: object) -> Proxy | None:
    """The setting an environment file holds; None unless it is a file render_environment() wrote."""
    if not isinstance(text, str) or len(text) > MAX_FILE:
        return None
    values: dict[str, str] = {}
    for line in text.split("\n"):
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE_RE.fullmatch(line)
        if match is None or match.group(1) not in VARIABLES or match.group(1) in values:
            return None
        values[match.group(1)] = match.group(2)
    if not values or any(not valid_assignment(name, value) for name, value in values.items()):
        return None
    if "auto_proxy" in values:
        proxy = Proxy(AUTO, pac_url=values["auto_proxy"]) if len(values) == 1 else None
    else:
        if any(values.get(name) != values.get(name.upper()) for name in LOWER):
            return None
        http = _host_port(values["http_proxy"], "http") if "http_proxy" in values else ("", 0)
        https = _host_port(values["https_proxy"], "http") if "https_proxy" in values else ("", 0)
        socks = _host_port(values["all_proxy"], "socks5") if "all_proxy" in values else ("", 0)
        if None in (http, https, socks):
            return None
        bypass = tuple(_bypass_entry(f"*{part}" if part.startswith(".") else part)
                       for part in values.get("no_proxy", "").split(",") if part)
        proxy = Proxy(MANUAL, *http, *https, *socks, bypass)
    # Only a file this module would write again as it is, byte for byte, is this page's setting.
    if proxy is None or problem(proxy) or render_environment(proxy).decode("utf-8") != _without_comments(text):
        return None
    return proxy


def _without_comments(text: str) -> str:
    return HEADER + "".join(line + "\n" for line in text.split("\n") if line and not line.startswith("#"))


def environment_path(config_dir: str) -> str:
    return os.path.join(config_dir, *ENV_FILE.split("/"))


@dataclass(frozen=True)
class Saved:
    proxy: Proxy = Proxy()           # the person's setting ("off" without a file)
    exists: bool = False             # there is a file at the place this page writes
    foreign: bool = False            # ... and it is not one this page wrote


def read(config_dir: str) -> Saved:
    """The person's setting, from the environment file below ``config_dir``."""
    path = environment_path(config_dir)
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE + 1)
    except FileNotFoundError:
        return Saved()
    except OSError:
        return Saved(exists=True, foreign=True)
    try:
        proxy = parse_environment(data.decode("utf-8"))
    except UnicodeDecodeError:
        proxy = None
    return Saved(proxy, True, False) if proxy is not None else Saved(exists=True, foreign=True)


# --- the desktop's settings (GSettings) -------------------------------------------------------------------------

def gsettings_values(proxy: Proxy) -> list[tuple[str, object]]:
    """(key name of commands.PROXY_KEYS, value) in the order they are written; None: the key is reset.

    Every key this page owns is written or reset each time, the mode last, so that readers never see a mode
    whose hosts are not there yet, and "off" leaves nothing of this page behind.
    """
    wrong = problem(proxy)
    if wrong:
        raise ValueError(wrong)
    manual_ = proxy.mode == MANUAL

    def host(value: str) -> object:
        # An IPv6 address in brackets: readers put ":port" behind the host as it stands.
        return (f"[{value}]" if ":" in value else value) if manual_ and value else None

    def port(value: int) -> object:
        return value if manual_ and value else None

    return [
        ("http.host", host(proxy.http_host)), ("http.port", port(proxy.http_port)),
        ("https.host", host(proxy.https_host)), ("https.port", port(proxy.https_port)),
        ("socks.host", host(proxy.socks_host)), ("socks.port", port(proxy.socks_port)),
        # ignore-hosts: the hosts as they are kept ("*.example.org" is the form its readers know).
        ("ignore-hosts", proxy.bypass if manual_ else None),
        ("autoconfig-url", proxy.pac_url if proxy.mode == AUTO else None),
        ("mode", {MANUAL: "manual", AUTO: "auto"}.get(proxy.mode)),
    ]


# --- what is in effect ---------------------------------------------------------------------------------------

def session_values(environ) -> dict[str, str]:
    """The proxy variables of an environment by their lower-case names (the lower-case form wins)."""
    found = {}
    for name in (*LOWER, "auto_proxy"):
        value = environ.get(name) or environ.get(name.upper()) or ""
        if isinstance(value, str) and value.strip():
            found[name] = value.strip()
    return found


def in_effect(saved: Saved, environ) -> str:
    """How the session's variables relate to the person's setting: "none", "yours", "elsewhere" (variables that
    did not come from this page) or "pending" (the person's setting differs from what the session started with)."""
    session = session_values(environ)
    if saved.exists and not saved.foreign and saved.proxy.mode != OFF:
        wanted = {name: value for name, value in environment(saved.proxy).items() if name in (*LOWER, "auto_proxy")}
        return "yours" if session == wanted else "pending"
    if not session:
        return "none"
    return "elsewhere"


# --- writing a setting ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Applied:
    path: str = ""                               # the environment file that was written or removed
    commands: tuple = ()                         # the commands that ran, in order
    problems: tuple[str, ...] = ()               # what could not be done, in words for the person


def planned_commands(proxy: Proxy, previous: Saved) -> list[list[str]]:
    """The commands of a change, in order: the desktop's settings (GSettings; the mode last), then the variables
    of the user manager and of D-Bus activation. ``previous``: what this page had written before.

    "Off" takes away exactly what this page wrote: its keys are reset, and of the variables only the ones its
    own earlier setting had. A new setting takes the place of every proxy variable, so that none of another
    setting is left beside it.
    """
    from . import commands
    planned = [commands.gsettings_proxy_argv("reset", name) if value is None else
               commands.gsettings_proxy_argv("set", name, value) for name, value in gsettings_values(proxy)]
    new = environment(proxy)
    old = set(environment(previous.proxy)) if previous.exists and not previous.foreign else set()
    gone = [name for name in VARIABLES if name not in new and (new or name in old)]
    if gone:
        planned.append(commands.proxy_environment_argv("systemctl", "unset", gone))
    if new:
        planned.append(commands.proxy_environment_argv("systemctl", "set", new))
    # D-Bus activation cannot forget a variable: what this page had set and sets no more is emptied there.
    activation = {name: value for name, value in new.items() if name != "auto_proxy"}
    activation.update({name: "" for name in gone if name in old and name != "auto_proxy"})
    if activation:
        planned.append(commands.proxy_environment_argv("dbus-update-activation-environment", "set", activation))
    return planned


def apply(proxy: Proxy, previous: Saved, environ, runner, timeout: float = 15.0) -> Applied:
    """Write a setting: the person's environment file first (that is the setting; an error there is raised as
    userfiles.UserFileError and nothing else is touched), then the desktop's settings and the running session,
    as far as they can be reached. What could not be reached is said, not raised: the setting itself is saved.
    Blocking: call it from a worker thread."""
    from . import commands, userfiles
    from .errors import CommandFailed, CommandUnavailable
    wrong = problem(proxy)
    if wrong:
        raise ValueError(wrong)
    path = environment_path(userfiles.config_dir(environ))
    if proxy.mode == OFF:
        userfiles.remove_config(environ, ENV_FILE)
    else:
        userfiles.write_config(environ, ENV_FILE, render_environment(proxy))
    ran: list[list[str]] = []
    failed: dict[str, str] = {}
    for command in planned_commands(proxy, previous):
        program = commands.program_name(command)
        if program in failed:
            continue                             # its first failure is the reason for the rest
        if not runner.available(command[0]):
            failed[program] = "it is not installed"
            continue
        try:
            result = runner.run(command, timeout)
        except (CommandFailed, CommandUnavailable) as exc:
            failed[program] = str(exc)[:200]
            continue
        if result.code != 0:
            detail = " ".join((result.stderr or result.stdout or "").split())[:200]
            failed[program] = detail or f"exit code {result.code}"
            continue
        ran.append(command)
    problems = []
    if "gsettings" in failed:
        problems.append("The desktop's own proxy settings could not be written, so Firefox and Thunderbird follow "
                        f"only after you sign in again (gsettings: {failed['gsettings']}).")
    if "systemctl" in failed or "dbus-update-activation-environment" in failed:
        problems.append("The running session could not be told, so what the desktop's services start keeps the "
                        "earlier proxy until you sign in again.")
    return Applied(path, tuple(ran), tuple(problems))
