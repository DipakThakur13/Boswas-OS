"""Web apps: a website installed as an application of its own, run by Chromium (no Qt, no I/O).

A web app is a desktop entry in the user's applications folder,

    ~/.local/share/applications/com.boswas.WebApp.<id>.desktop

whose Exec runs Chromium in app mode with a profile of its own,

    chromium --app=URL --user-data-dir=~/.local/share/boswas/web-apps/<id> --class=com.boswas.WebApp.<id>
             --no-first-run --no-default-browser-check

so that each web app has its own window, its own entry in Start and on the taskbar, and its own cookies and
sign-in (signing out of one does not sign out of the others). Chromium names an app-mode window after the
address (its Wayland application ID is "chrome-HOST_PATH-Default", PATH with "/" as "_"); that is the
entry's StartupWMClass, so the taskbar puts the window under the entry. Nothing is installed without the
user asking: Control Center lists suggestions (SUGGESTIONS) and installs one when the user clicks Install.
Uninstalling removes the entry and the profile (userfiles.install_web_app() and remove_web_app() write).

The entry's icon is the one the website publishes, asked for when the user installs it (webicon.py) and kept as
<data>/boswas/web-app-icons/<id>.png or .svg; Icon= names that file. Without one (no network, no icon that can
be used) Icon= is Boswas's own boswas-web-app. Boswas OS itself ships no company's logo (ADR-0067, ADR-0074).

Addresses are https only, of a public-looking host name (no user name or password in them, no IP address
literals, no spaces or quotes), at most 512 characters; they are quoted for the Exec line as the Desktop
Entry Specification says.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

ENTRY_PREFIX = "com.boswas.WebApp."
APPLICATIONS_DIR = ".local/share/applications"            # below the home directory
PROFILES_DIR = ".local/share/boswas/web-apps"             # below the home directory
CHROMIUM = "/usr/bin/chromium"
ICON = "boswas-web-app"
ICONS_DIR = ".local/share/boswas/web-app-icons"           # below the home directory
ICON_SUFFIXES = (".png", ".svg")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
HOST_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
NAME_MAX = 60
URL_MAX = 512
# Characters an address may hold: the unreserved and reserved characters of RFC 3986 and "%", without the
# quotes, the backslash, "`", "$" and the space that a desktop entry or a shell would read specially.
URL_CHARS_RE = re.compile(r"^[A-Za-z0-9\-._~:/?#\[\]@!&()*+,;=%]+$")
MAX_ENTRY_BYTES = 64 * 1024
MARKER = "X-Boswas-WebApp"


@dataclass(frozen=True)
class Suggestion:
    id: str
    name: str
    url: str
    description: str
    group: str


# Services people sign in to; installed only when the user clicks Install. Product names name the service the
# user connects to; no logo of theirs ships with Boswas OS: the suggestions show the Boswas web-app icon, and an
# installed web app the icon its website publishes (webicon.py).
SUGGESTIONS = (
    Suggestion("outlook", "Outlook (web)", "https://outlook.office.com/mail/",
               "Mail and calendar of Microsoft 365 and Exchange Online", "Microsoft 365"),
    Suggestion("teams", "Teams (web)", "https://teams.microsoft.com/", "Chat, meetings and calls; camera and "
               "screen sharing through the desktop's portal", "Microsoft 365"),
    Suggestion("word", "Word (web)", "https://www.office.com/launch/word", "Documents in Microsoft 365",
               "Microsoft 365"),
    Suggestion("excel", "Excel (web)", "https://www.office.com/launch/excel", "Spreadsheets in Microsoft 365",
               "Microsoft 365"),
    Suggestion("powerpoint", "PowerPoint (web)", "https://www.office.com/launch/powerpoint",
               "Presentations in Microsoft 365", "Microsoft 365"),
    Suggestion("onedrive", "OneDrive (web)", "https://onedrive.live.com/", "Files in Microsoft's cloud",
               "Microsoft 365"),
    Suggestion("gmail", "Gmail", "https://mail.google.com/", "Mail of Google Workspace", "Google Workspace"),
    Suggestion("google-docs", "Google Docs", "https://docs.google.com/document/", "Documents in Google Workspace",
               "Google Workspace"),
    Suggestion("google-meet", "Google Meet", "https://meet.google.com/", "Video meetings of Google Workspace",
               "Google Workspace"),
    Suggestion("zoho-mail", "Zoho Mail", "https://mail.zoho.com/", "Mail of Zoho Workplace", "Zoho"),
    Suggestion("zoho-workplace", "Zoho Workplace", "https://workplace.zoho.com/",
               "Zoho's documents, spreadsheets and meetings", "Zoho"),
)
BY_ID = {s.id: s for s in SUGGESTIONS}


def valid_id(value: object) -> bool:
    return isinstance(value, str) and bool(ID_RE.fullmatch(value))


def check_url(url: str) -> str:
    """The address as it will be used (https, host in lower case); raises ValueError with the reason."""
    url = (url or "").strip()
    if not url:
        raise ValueError("Type the address of the website, for example https://mail.example.com.")
    if "://" not in url:
        url = "https://" + url
    if len(url) > URL_MAX or not url.isascii() or not URL_CHARS_RE.fullmatch(url):
        raise ValueError("That address has characters a web app cannot use.")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() != "https":
        raise ValueError("Web apps open secure (https) websites only.")
    if parts.username or parts.password or "@" in parts.netloc:
        raise ValueError("An address with a user name or password in it cannot be installed.")
    host = (parts.hostname or "").lower()
    if parts.port not in (None, 443) or not HOST_RE.fullmatch(host):
        raise ValueError("Type the website's name, for example https://mail.example.com.")
    path = parts.path or "/"
    rebuilt = urllib.parse.urlunsplit(("https", host, path, parts.query, parts.fragment))
    if not URL_CHARS_RE.fullmatch(rebuilt):
        raise ValueError("That address has characters a web app cannot use.")
    return rebuilt


def check_name(name: str) -> str:
    text = " ".join((name or "").split())
    if not text:
        raise ValueError("Give the web app a name.")
    if len(text) > NAME_MAX or any(not ch.isprintable() or ch in "\\;[]=" for ch in text):
        raise ValueError(f"A name has at most {NAME_MAX} characters and no \\ ; [ ] or =.")
    return text


def make_id(name: str, taken=()) -> str:
    """An id from a name ("Zoho Mail" -> "zoho-mail"), not one of ``taken``."""
    base = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:32] or "web-app"
    if not base[0].isalnum():
        base = "app-" + base
    taken = set(taken)
    candidate, number = base, 2
    while candidate in taken:
        candidate, number = f"{base}-{number}", number + 1
    return candidate


def entry_name(app_id: str) -> str:
    if not valid_id(app_id):
        raise ValueError("not a web app id")
    return f"{ENTRY_PREFIX}{app_id}.desktop"


def window_class(url: str) -> str:
    """Chromium's Wayland application ID of an app-mode window of ``url`` with the profile "Default"."""
    parts = urllib.parse.urlsplit(url)
    path = parts.path or "/"
    return f"chrome-{(parts.hostname or '').lower()}_{path.replace('/', '_')}-Default"


def _quote(argument: str) -> str:
    """An Exec argument in double quotes, with ", `, $ and \\ escaped, and % written as %%."""
    escaped = re.sub(r'(["`$\\])', r"\\\1", argument)
    return '"' + escaped.replace("%", "%%") + '"'


def exec_line(app_id: str, url: str, profile: str) -> str:
    url = check_url(url)
    if not valid_id(app_id) or not profile.startswith("/") or any(ch in profile for ch in "\n\r\t\"'`$\\%"):
        raise ValueError("not a web app")
    return " ".join([CHROMIUM, _quote(f"--app={url}"), _quote(f"--user-data-dir={profile}"),
                     _quote(f"--class={ENTRY_PREFIX}{app_id}"), "--no-first-run", "--no-default-browser-check"])


def check_icon(icon: str) -> str:
    """Icon= of a web app: boswas-web-app, or the absolute path of a PNG or SVG file that a desktop entry can
    hold without escapes."""
    if icon == ICON:
        return icon
    if (isinstance(icon, str) and icon.startswith("/") and icon.endswith(ICON_SUFFIXES) and len(icon) <= 1024
            and icon.isprintable() and not any(ch in icon for ch in "\"'`$\\%;")):
        return icon
    raise ValueError("not a web app icon")


def desktop_entry(app_id: str, name: str, url: str, profile: str, icon: str = ICON) -> str:
    """The text of a web app's desktop entry."""
    name = check_name(name)
    url = check_url(url)
    icon = check_icon(icon)
    host = urllib.parse.urlsplit(url).hostname
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.5",
        f"Name={name}",
        f"Comment=Web app: {host}",
        f"Exec={exec_line(app_id, url, profile)}",
        f"Icon={icon}",
        "Terminal=false",
        "StartupNotify=true",
        f"StartupWMClass={window_class(url)}",
        "Categories=Network;WebBrowser;",
        f"Keywords=web app;{host};",
        f"{MARKER}=true",
        f"X-Boswas-WebApp-URL={url}",
        "",
    ])


@dataclass(frozen=True)
class WebApp:
    id: str
    name: str
    url: str
    entry: str                 # the desktop entry's file name
    icon: str = ICON           # boswas-web-app, or the file of the icon the website published


def parse_entry(app_id: str, text: str) -> WebApp | None:
    """A web app from the text of its desktop entry (None when the file is not one Control Center wrote)."""
    if not valid_id(app_id) or len(text) > MAX_ENTRY_BYTES:
        return None
    keys: dict[str, str] = {}
    inside = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
            continue
        if inside and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            keys.setdefault(key.strip(), value.strip())
    if keys.get(MARKER) != "true":
        return None
    try:
        url = check_url(keys.get("X-Boswas-WebApp-URL", ""))
        name = check_name(keys.get("Name", ""))
    except ValueError:
        return None
    try:
        icon = check_icon(keys.get("Icon", ICON))
    except ValueError:
        icon = ICON
    return WebApp(app_id, name, url, entry_name(app_id), icon)


def id_of_entry(file_name: str) -> str:
    """The id of a web app's entry file name ("" when the name is not one)."""
    if not file_name.startswith(ENTRY_PREFIX) or not file_name.endswith(".desktop"):
        return ""
    app_id = file_name[len(ENTRY_PREFIX):-len(".desktop")]
    return app_id if valid_id(app_id) else ""
