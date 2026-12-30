"""What a link in the guide may open. No Qt.

    topic:ID, topic:ID#anchor, #anchor      a place in the guide
    settings:PAGE, settings:PAGE/SECTION    Boswas Control Center at that page (its --page and --section)
    app:DESKTOP-ID                          one of APPLICATIONS, started by its fixed absolute path

Nothing else: no web address, no file, no command line. The guide is part of the package, yet its links are
checked like text from outside all the same: a target that is none of the above is refused, and a program is only
ever started from the table below, as an argument list, never through a shell.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CONTROL_CENTER = "/usr/bin/boswas-control-center"

# What "app:" may name: the desktop entry's ID, the name the guide's messages use, and the program.
APPLICATIONS: dict[str, tuple[str, str]] = {
    "com.boswas.Files": ("Files", "/usr/bin/boswas-files"),
    "com.boswas.Terminal": ("Terminal", "/usr/bin/boswas-terminal"),
    "com.boswas.TextEditor": ("Text Editor", "/usr/bin/boswas-text-editor"),
    "com.boswas.Calculator": ("Calculator", "/usr/bin/boswas-calculator"),
    "com.boswas.Photos": ("Photos", "/usr/bin/boswas-photos"),
    "com.boswas.Camera": ("Camera", "/usr/bin/boswas-camera"),
    "com.boswas.SnippingTool": ("Snipping Tool", "/usr/bin/boswas-snipping-tool"),
    "com.boswas.MediaPlayer": ("Media Player", "/usr/bin/boswas-media-player"),
    "com.boswas.DocumentViewer": ("Document Viewer", "/usr/bin/boswas-document-viewer"),
    "com.boswas.Scanner": ("Scanner", "/usr/bin/boswas-scanner"),
    "com.boswas.ArchiveManager": ("Archive Manager", "/usr/bin/boswas-archive-manager"),
    "com.boswas.Clock": ("Clock", "/usr/bin/boswas-clock"),
    "com.boswas.Calendar": ("Calendar", "/usr/bin/boswas-calendar"),
    "com.boswas.Weather": ("Weather", "/usr/bin/boswas-weather"),
    "com.boswas.TaskManager": ("Task Manager", "/usr/bin/boswas-task-manager"),
    "com.boswas.Assistant": ("Boswas AI", "/usr/bin/boswas-assistant"),
    "com.boswas.ControlCenter": ("Settings", CONTROL_CENTER),
    "com.boswas.SoftwareCenter": ("Boswas Store", "/usr/bin/boswas-store"),
    "com.boswas.CompatibilityManager": ("Compatibility Manager", "/usr/bin/boswas-compat-manager"),
}

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")        # a chapter, a page or a section of Settings
_ANCHOR = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")   # a heading in lower case with dashes (guide.slug)


class LinkError(ValueError):
    """A target that is not one of the three kinds, or names what does not exist."""


@dataclass(frozen=True)
class Link:
    kind: str               # "topic", "settings" or "app"
    chapter: str = ""       # topic: the chapter ("" in a "#anchor" link: the chapter it stands in)
    anchor: str = ""        # topic
    page: str = ""          # settings
    section: str = ""       # settings
    app: str = ""           # app: the desktop entry's ID


def parse(target: str) -> Link:
    """The link ``target`` names. Raises LinkError for anything that is not a topic, a Settings page or one of
    APPLICATIONS (whether the topic or the page exists is for the caller to say: see ``guide.Guide.place``)."""
    if not isinstance(target, str) or len(target) > 120:
        raise LinkError("not a link of the guide")
    if target.startswith("#"):
        if not _ANCHOR.match(target[1:]):
            raise LinkError(f"{target!r} is not #anchor")
        return Link("topic", anchor=target[1:])
    scheme, colon, rest = target.partition(":")
    if not colon:
        raise LinkError(f"{target!r} has no kind (topic:, settings: or app:)")
    if scheme == "topic":
        chapter, hash_mark, anchor = rest.partition("#")
        if not _NAME.match(chapter) or (hash_mark and not _ANCHOR.match(anchor)):
            raise LinkError(f"{target!r} is not topic:ID or topic:ID#anchor")
        return Link("topic", chapter=chapter, anchor=anchor)
    if scheme == "settings":
        page, slash, section = rest.partition("/")
        if not _NAME.match(page) or (slash and not _NAME.match(section)):
            raise LinkError(f"{target!r} is not settings:PAGE or settings:PAGE/SECTION")
        return Link("settings", page=page, section=section)
    if scheme == "app":
        if rest not in APPLICATIONS:
            raise LinkError(f"{target!r} is not an application the guide opens")
        return Link("app", app=rest)
    raise LinkError(f"{target!r}: the guide has no links of the kind {scheme!r}")


def command(link: Link) -> list[str]:
    """The argument list that opens a ``settings`` or ``app`` link."""
    if link.kind == "settings":
        return [CONTROL_CENTER, "--page", link.page] + (["--section", link.section] if link.section else [])
    if link.kind == "app":
        return [APPLICATIONS[link.app][1]]
    raise LinkError("a place in the guide is shown, not started")


def describe(link: Link) -> str:
    """What the link opens, for a tool tip and for the message when it could not be opened."""
    if link.kind == "settings":
        return "Settings"
    if link.kind == "app":
        return APPLICATIONS[link.app][0]
    return "this guide"
