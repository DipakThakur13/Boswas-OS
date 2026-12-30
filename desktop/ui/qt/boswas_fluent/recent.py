"""The list of recently used files that applications share: an application says what it opened.

Start shows the files a person opened last (Recommended), from the freedesktop list every desktop application
may add to, ``$XDG_DATA_HOME/recently-used.xbel``. GTK programs, LibreOffice and Firefox write it themselves;
a Boswas application says so here when it has opened or saved a file of the person's::

    from boswas_fluent import recent
    recent.note(path, app_name="Text Editor", program="boswas-text-editor")

``note`` never raises and never asks: it returns whether the file is on the list now. It adds nothing

- when the person turned "Show recently opened files" off (Settings > Personalization > Start: ``[start]
  recent_files`` in the desktop's configuration; one switch for showing and for remembering);
- for what is not an ordinary file of the person's to find again: a folder, a file in a hidden folder or in
  the Trash, a file under the temporary or the runtime folder;
- when the list is not the person's own ordinary file, is larger than the shell reads, or is not in a form
  this module is sure of. A list somebody else wrote in another form is left exactly as it is.

The list is XML as GLib's GBookmarkFile writes it (one ``<bookmark href="file://...">`` for each file, with
its type and the applications that opened it). This module does not parse XML in general and builds none with
a library: it finds the ``<bookmark>`` elements of a list in that form by their text, takes the file's own
earlier entry out, puts the new one at the end and writes the whole list to a new file that then takes the
old one's place (0600, never through a link). A list with a comment, a document type, character data or a
folder in it is another program's form and is not touched. At most ``MAX_ITEMS`` files are kept: the ones
opened longest ago go. Clearing the list is Settings' (Privacy & security > Activity history), removing one
file from it is Start's.
"""

from __future__ import annotations

import mimetypes
import os
import re
import stat
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape, unescape

from . import appearance

LIST_NAME = "recently-used.xbel"
MAX_BYTES = 16 * 1024 * 1024        # what the shell reads at most (boswas-shell, recent.rs)
MAX_ITEMS = 300                     # files kept; Start shows twenty
MAX_PATH = 4096
_TRIES = 3                          # another program wrote the list in the same moment: read it again

_HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0"\n'
         '      xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"\n'
         '      xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info"\n>\n')
_TAIL = "</xbel>"
_NAMESPACES = ('xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"',
               'xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info"')
_ENTITIES = {"&apos;": "'", "&quot;": '"'}
_QUOTES = {"'": "&apos;", '"': "&quot;"}
# One entry as GLib writes it: no element of that name inside another, attributes in double or single quotes.
_BOOKMARK = re.compile(r"[ \t]*<bookmark\s(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*(?:/>|>.*?</bookmark\s*>)[ \t]*\n?", re.S)
_ATTRIBUTE = r"""\s{name}\s*=\s*(?:"([^"<]*)"|'([^'<]*)')"""
_ROOT = re.compile(r"\A\ufeff?(?:<\?xml[^<>]*\?>\s*)?<xbel\s(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*>", re.S)
_FOREIGN = ("<!--", "<![CDATA[", "<!DOCTYPE", "<!ENTITY", "<folder", "<?xml-stylesheet")
_NAME = re.compile(r"[^\x00-\x1f\x7f<>]{1,80}")
_PROGRAM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")
_MIME = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}")


def list_path() -> Path:
    """Where the list is: ``recently-used.xbel`` in the person's data folder."""
    base = os.environ.get("XDG_DATA_HOME", "")
    folder = Path(base) if base.startswith("/") else Path.home() / ".local" / "share"
    return folder / LIST_NAME


def enabled(system_files: tuple[Path, ...] | None = None, user: Path | None = None) -> bool:
    """Whether recently opened files are remembered and shown: ``[start] recent_files`` of the desktop's
    configuration (the shipped defaults, the administrator's file, the person's; on unless a file says no)."""
    layers = list(appearance.SYSTEM_FILES if system_files is None else system_files)
    layers.append((user if user is not None else appearance.user_dir()) / "compositor.toml")
    wanted = True
    for path in layers:
        document = appearance._document(path)
        table = document.get("start") if isinstance(document, dict) else None
        if isinstance(table, dict) and isinstance(table.get("recent_files"), bool):
            wanted = table["recent_files"]
    return wanted


def _private(path: str) -> bool:
    """Whether ``path`` is no file to offer again: hidden, in the Trash, or of the moment only."""
    parts = Path(path).parts[1:]
    if any(part.startswith(".") for part in parts[:-1]) or parts[-1:] and parts[-1].startswith("."):
        return True
    for fleeting in (tempfile.gettempdir(), os.environ.get("XDG_RUNTIME_DIR", ""), "/run", "/dev", "/proc"):
        if fleeting.startswith("/") and (path == fleeting or path.startswith(fleeting.rstrip("/") + "/")):
            return True
    return False


def file_uri(path: str) -> str:
    """``path`` as the address GLib writes for it (``g_filename_to_uri``)."""
    return "file://" + quote(path, safe="/!$&'()*+,:=@~-._")


def _attribute(text: str, name: str) -> str | None:
    found = re.search(_ATTRIBUTE.format(name=re.escape(name)), text)
    if found is None:
        return None
    return unescape(found.group(1) if found.group(1) is not None else found.group(2), _ENTITIES)


def _stamp(when: float) -> str:
    return datetime.fromtimestamp(when, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _entries(text: str) -> tuple[str, list[tuple[str, str | None, str]]] | None:
    """(the list's own beginning up to its first entry, [(entry's text, its address, when it was used)]);
    None for a list in a form this module does not write into."""
    root = _ROOT.match(text)
    body_end = text.rstrip().rfind(_TAIL)
    if root is None or body_end < root.end() or text.rstrip()[body_end:] != _TAIL \
            or any(mark in text for mark in _FOREIGN):
        return None
    declared = root.group(0).replace("'", '"')
    if any(namespace not in declared for namespace in _NAMESPACES):
        return None                           # the names an entry of ours uses would mean nothing in this list
    begin, end = root.end(), body_end
    if text[begin:begin + 1] == "\n":
        begin += 1
    found, at = [], begin
    for match in _BOOKMARK.finditer(text, begin, end):
        if text[at:match.start()].strip():
            return None                       # something between two entries that is not an entry
        entry = match.group(0)
        opening = entry[:entry.index(">") + 1]
        if entry.count("<bookmark ") + entry.count("<bookmark\t") + entry.count("<bookmark\n") != 1:
            return None                       # an entry inside an entry: not GLib's form
        used = max(filter(None, (_attribute(opening, "visited"), _attribute(opening, "modified"),
                                 _attribute(opening, "added"))), default="")
        found.append((entry if entry.endswith("\n") else entry + "\n", _attribute(opening, "href"), used))
        at = match.end()
    if text[at:end].strip():
        return None
    head = text[:begin]
    return (head if head.endswith("\n") else head + "\n"), found


def _render(uri: str, mime: str, app_name: str, program: str, now: str, added: str, count: int) -> str:
    def quoted(value: str) -> str:
        return escape(value, _QUOTES)
    command = quoted(f"'{program} %u'")           # GLib writes the command between single quotes
    return (f'  <bookmark href="{quoted(uri)}" added="{quoted(added)}" modified="{now}" visited="{now}">\n'
            '    <info>\n      <metadata owner="http://freedesktop.org">\n'
            f'        <mime:mime-type type="{quoted(mime)}"/>\n        <bookmark:applications>\n'
            f'          <bookmark:application name="{quoted(app_name)}" exec="{command}" modified="{now}"'
            f' count="{count}"/>\n'
            '        </bookmark:applications>\n      </metadata>\n    </info>\n  </bookmark>\n')


def _read(path: Path) -> tuple[str, tuple] | None:
    """(the list's text, what identifies this state of the file); ("", ()) without a list; None for one that
    is not the person's own ordinary file, is too large or is not UTF-8."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return "", ()
    except OSError:
        return None
    try:
        status = os.fstat(descriptor)
        if not stat.S_ISREG(status.st_mode) or status.st_uid != os.geteuid() or status.st_size > MAX_BYTES:
            return None
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            raw = handle.read(MAX_BYTES + 1)
    except OSError:
        return None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(raw) > MAX_BYTES:
        return None
    try:
        return raw.decode("utf-8"), (status.st_ino, status.st_size, status.st_mtime_ns)
    except UnicodeDecodeError:
        return None


def _unchanged(path: Path, state: tuple) -> bool:
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        return state == ()
    except OSError:
        return False
    return stat.S_ISREG(status.st_mode) and (status.st_ino, status.st_size, status.st_mtime_ns) == state


def _replace(path: Path, text: str, state: tuple) -> bool:
    """Put ``text`` in the list's place if the list is still as it was read; never through a link."""
    folder = path.parent
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix="." + LIST_NAME + ".", dir=folder)
    except OSError:
        return False
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        if not _unchanged(path, state):
            return False
        os.replace(name, path)
        name = ""
        return True
    except OSError:
        return False
    finally:
        if name:
            try:
                os.unlink(name)
            except OSError:
                pass


def note(path: str | os.PathLike, *, app_name: str, program: str, mime: str = "", now: float | None = None,
         list_file: Path | None = None, wanted: bool | None = None) -> bool:
    """Say that the person opened (or saved) the file ``path`` in this application.

    ``app_name`` is the application's name as the person knows it ("Text Editor"), ``program`` the command
    that starts it ("boswas-text-editor"); ``mime`` the file's type where the application knows it better than
    the file's name tells. Returns whether the file is on the list now; see the module text for when it is
    not put there. Safe to call from the thread that opened the file: it reads and writes one small file.
    """
    try:
        return _note([(os.fspath(path), mime)], app_name, program, now, list_file, wanted) == 1
    except Exception:                     # noqa: BLE001  opening a file never fails because of this list
        return False


def note_many(paths, *, app_name: str, program: str, limit: int = 10, now: float | None = None,
              list_file: Path | None = None, wanted: bool | None = None) -> int:
    """Say that the person opened these files in this application (what a command line, a drop or a file
    dialog named): the first ``limit`` of them that are files, in one writing of the list; the last one named
    is the one used last. An address (``https://...``) and a folder are passed over. Returns how many files
    were put on the list."""
    try:
        files = [(os.path.abspath(os.fspath(path)), "") for path in list(paths)[:1000]
                 if isinstance(path, (str, os.PathLike)) and os.fspath(path) and "://" not in os.fspath(path)]
        return _note(files[:max(0, limit)], app_name, program, now, list_file, wanted)
    except Exception:                     # noqa: BLE001
        return 0


def _wanted(path: str, mime: str) -> tuple[str, str] | None:
    """(the normal form of the path, its type) for a file that goes on the list; None for what does not."""
    if not isinstance(path, str) or not path.startswith("/") or len(path) > MAX_PATH or "\0" in path \
            or any(ord(character) < 32 or ord(character) == 127 for character in path):
        return None
    path = os.path.normpath(path)
    if _private(path):
        return None
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
    except OSError:
        return None
    if not _MIME.fullmatch(mime or ""):
        mime = mimetypes.guess_type(path, strict=False)[0] or "application/octet-stream"
        if not _MIME.fullmatch(mime):
            mime = "application/octet-stream"
    return path, mime


def _note(files: list[tuple[str, str]], app_name: str, program: str, now: float | None, list_file: Path | None,
          wanted: bool | None) -> int:
    if not _NAME.fullmatch(app_name or "") or not _PROGRAM.fullmatch(program or ""):
        return 0
    new: dict[str, str] = {}                   # address: type, in the order the files were named
    for path, mime in files:
        checked = _wanted(path, mime)
        if checked is not None:
            new.pop(file_uri(checked[0]), None)
            new[file_uri(checked[0])] = checked[1]
    if not new or not (enabled() if wanted is None else wanted):
        return 0
    start = time.time() if now is None else now
    target = list_file if list_file is not None else list_path()
    for _try in range(_TRIES):
        read = _read(target)
        if read is None:
            return 0
        text, state = read
        head, kept = _HEAD, []
        if text.strip():
            parsed = _entries(text)
            if parsed is None:
                return 0
            head, kept = parsed
        earlier: dict[str, tuple[str, int]] = {}      # address: (when it was added, how often this application)
        others = []
        for entry, href, used in kept:
            if href in new:
                opening = entry[:entry.index(">") + 1]
                mine = re.search(r"<bookmark:application\s[^<>]*?/>", entry)
                count = 0
                if mine and _attribute(mine.group(0), "name") == app_name:
                    number = _attribute(mine.group(0), "count") or ""
                    count = int(number) if number.isdigit() and len(number) < 7 else 0
                added = _attribute(opening, "added") or ""
                earlier[href] = (added if re.fullmatch(r"[0-9T:.Z+-]{10,40}", added) else "", count)
            else:
                others.append((entry, used))
        room = max(0, MAX_ITEMS - len(new))
        if len(others) > room:                    # the ones used longest ago go; equal times: the earlier entry
            order = sorted(range(len(others)), key=lambda index: (others[index][1], index))
            gone = set(order[:len(others) - room])
            others = [item for index, item in enumerate(others) if index not in gone]
        body = "".join(entry for entry, _used in others)
        for position, (uri, mime) in enumerate(new.items()):
            # One after the other by a thousandth of a second, so that the last one named is the newest.
            stamp = _stamp(start + position / 1000)
            added, count = earlier.get(uri, ("", 0))
            body += _render(uri, mime, app_name, program, stamp, added or stamp, count + 1)
        if len(head) + len(body) + len(_TAIL) + 1 > MAX_BYTES:
            return 0
        if _replace(target, head + body + _TAIL + "\n", state):
            return len(new)
    return 0
