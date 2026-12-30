"""The only files Control Center writes or deletes, all in the user's own home folder.

  ~/Applications/<name>.AppImage                         AppImages the user added
  ~/.local/share/applications/boswas-appimage-<id>.desktop  their menu entries
  ~/.cache/thumbnails/                                   the thumbnail cache (cleanup)
  <config>/boswas/compositor.toml                        the user layer of the compositor's settings (accent too)
  <config>/boswas/compositor.toml.bak                    its previous content (kept while a change is tried)
  <config>/boswas/appearance.toml                        [appearance] scheme and wallpaper (boswas-preset's file)
  <config>/mimeapps.list                                 default applications
  <config>/autostart/<id>.desktop                        start-up applications and their overrides
  <config>/environment.d/90-boswas-proxy.conf            the proxy the user set for their own session, as
                                                         environment variables (proxyconfig.py; removed for "off")
  <config>/fcitx5/profile                                the user's list of input methods, in fcitx5's own form
                                                         (fcitx5profile.py; only while fcitx5 does not run)
  ~/.face                                                the account picture
  <data>/recently-used.xbel                              the list of recently used files (emptied)
  <state>/<app id>/<file>                                the recent lists of the Boswas applications (emptied;
                                                         APP_HISTORIES)
  <cache>/<item>                                         items of the cache folder the user picked (deleted)
  <data>/Trash/files, <data>/Trash/info                  the user's Trash (emptied; downloads moved into it)
  <Downloads>/<item>                                     items the user picked, moved to the Trash
  <data>/fonts/<file>                                    fonts the user installed (added, removed)
  <data>/applications/com.boswas.WebApp.<id>.desktop     web apps the user installed (webapps.py)
  <data>/boswas/web-apps/<id>/                           their Chromium profiles (created empty; removed with them)
  ~/.config/pkcs11/modules/<name>.module                 token makers' PKCS#11 modules registered for this user
  <removable drive>/Boswas recovery key <ID>.txt         the disk's recovery key, saved on a USB drive mounted
                                                         for this user that the person picked (deviceencryption.py):
                                                         created only, never replaced, mode 0600

<config> is $XDG_CONFIG_HOME when that is an absolute path, else ~/.config;
<data> is $XDG_DATA_HOME when that is an absolute path, else ~/.local/share;
<cache> is $XDG_CACHE_HOME when that is an absolute path, else ~/.cache;
<state> is $XDG_STATE_HOME when that is an absolute path, else ~/.local/state;
<Downloads> is the Downloads folder of xdg-user-dirs (cleanup.downloads_dir).
The storage cleanup and the fonts take names the person picked from a list
this program showed, and each name is checked again here: one component, a
direct child of its folder, never followed through a symbolic link.
The settings files are written by write_config() and deleted by
remove_config(), which accept the names of CONFIG_FILES (and
autostart/<id>.desktop) only: the content replaces the file atomically (a
temporary file in the same directory, then a rename), with mode 0600, and
nothing is written through a symbolic link below <config>.

Every path is built here from a validated name and checked to stay inside
its directory (no symlinks are followed out of it). Nothing here runs a
program, and nothing outside these locations is touched. AppImages run
unsandboxed with the user's permissions: the window says so before adding one.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
from dataclasses import dataclass

APPIMAGE_DIR = "Applications"
ENTRY_DIR = ".local/share/applications"
ENTRY_PREFIX = "boswas-appimage-"
THUMBNAIL_DIR = ".cache/thumbnails"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_SCAN = 200000


class UserFileError(Exception):
    """A message for the user."""


def _home(environ) -> str:
    home = environ.get("HOME") or ""
    if not home or not os.path.isabs(home) or not os.path.isdir(home):
        raise UserFileError("Your home folder could not be found.")
    return os.path.realpath(home)


def _inside(path: str, directory: str) -> bool:
    real_dir = os.path.realpath(directory)
    real = os.path.realpath(path)
    return real == real_dir or real.startswith(real_dir + os.sep)


def appimage_id(file_name: str) -> str:
    """A safe identifier from a file name: "Krita-5.2.6-x86_64.AppImage" -> "krita-5-2-6-x86-64"."""
    base = os.path.basename(file_name)
    if base.lower().endswith(".appimage"):
        base = base[:-len(".appimage")]
    ident = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:63].strip("-")
    return ident or "appimage"


def _display_name(ident: str) -> str:
    words = [w for w in ident.split("-") if w and not re.fullmatch(r"[0-9]+|x86|64|amd64|x86_64|linux", w)]
    return " ".join(w.capitalize() for w in words) or ident


@dataclass(frozen=True)
class AppImage:
    ident: str
    name: str
    path: str
    entry: str
    size: int


def _desktop_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", " ").replace("\r", " ").replace("\t", " ")


def _exec_quote(path: str) -> str:
    """A path quoted for the Exec key (Desktop Entry Specification: double quotes, escapes)."""
    escaped = path.replace("\\", "\\\\\\\\").replace('"', '\\\\"').replace("`", "\\\\`").replace("$", "\\\\$")
    return f'"{escaped}"'


def list_appimages(environ) -> list[AppImage]:
    home = _home(environ)
    entries = os.path.join(home, ENTRY_DIR)
    found = []
    try:
        names = sorted(os.listdir(entries))
    except OSError:
        return []
    for name in names:
        if not (name.startswith(ENTRY_PREFIX) and name.endswith(".desktop")):
            continue
        ident = name[len(ENTRY_PREFIX):-len(".desktop")]
        if not ID_RE.fullmatch(ident):
            continue
        target = os.path.join(home, APPIMAGE_DIR, f"{ident}.AppImage")
        try:
            size = os.stat(target).st_size
        except OSError:
            size = 0
        display = _display_name(ident)
        try:
            with open(os.path.join(entries, name), encoding="utf-8", errors="replace") as handle:
                for line in handle.read(65536).splitlines():
                    if line.startswith("Name="):
                        display = line[5:].strip()[:120] or display
                        break
        except OSError:
            pass
        found.append(AppImage(ident, display, target, os.path.join(entries, name), size))
    return found


def add_appimage(environ, source: str, name: str | None = None) -> AppImage:
    """Copy an AppImage (already checked by filetypes.detect) to ~/Applications and add a menu entry."""
    home = _home(environ)
    ident = appimage_id(source)
    app_dir = os.path.join(home, APPIMAGE_DIR)
    entry_dir = os.path.join(home, ENTRY_DIR)
    target = os.path.join(app_dir, f"{ident}.AppImage")
    entry = os.path.join(entry_dir, f"{ENTRY_PREFIX}{ident}.desktop")
    for directory in (app_dir, entry_dir):
        if os.path.islink(directory):
            raise UserFileError(f"{directory} is a symbolic link; refusing to write through it.")
        os.makedirs(directory, mode=0o755, exist_ok=True)
    if not _inside(target, app_dir) or not _inside(entry, entry_dir):
        raise UserFileError("The AppImage cannot be stored safely.")
    if os.path.lexists(target) and os.path.realpath(target) != os.path.realpath(source):
        raise UserFileError(f"An AppImage named {ident}.AppImage is already in your Applications folder. Remove it "
                            "first.")
    if os.path.realpath(target) != os.path.realpath(source):
        temporary = target + ".part"
        try:
            shutil.copyfile(source, temporary, follow_symlinks=True)
            os.chmod(temporary, 0o755)
            os.replace(temporary, target)
        except OSError as exc:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise UserFileError(f"The AppImage could not be copied ({exc.strerror or exc}).") from None
    else:
        os.chmod(target, 0o755)
    display = (name or _display_name(ident))[:120]
    text = ("[Desktop Entry]\nType=Application\n"
            f"Name={_desktop_escape(display)}\n"
            "Comment=AppImage added with Boswas Control Center (runs without a sandbox)\n"
            f"Exec={_exec_quote(target)} %U\n"
            "Icon=application-x-executable\nTerminal=false\nCategories=Utility;\n"
            f"X-Boswas-AppImage={ident}\n")
    try:
        with open(entry + ".part", "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(entry + ".part", 0o644)
        os.replace(entry + ".part", entry)
    except OSError as exc:
        raise UserFileError(f"The menu entry could not be written ({exc.strerror or exc}).") from None
    return AppImage(ident, display, target, entry, os.stat(target).st_size)


def remove_appimage(environ, ident: str) -> None:
    if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
        raise UserFileError("Unknown AppImage.")
    home = _home(environ)
    for directory, name in ((os.path.join(home, APPIMAGE_DIR), f"{ident}.AppImage"),
                            (os.path.join(home, ENTRY_DIR), f"{ENTRY_PREFIX}{ident}.desktop")):
        path = os.path.join(directory, name)
        if not os.path.lexists(path):
            continue
        if os.path.islink(directory) or not _inside(os.path.dirname(path), directory):
            raise UserFileError("The AppImage cannot be removed safely.")
        try:
            os.unlink(path)
        except OSError as exc:
            raise UserFileError(f"{name} could not be removed ({exc.strerror or exc}).") from None


# --- thumbnail cache -------------------------------------------------------------------------------------------

def _thumbnail_root(environ) -> str:
    return os.path.join(_home(environ), THUMBNAIL_DIR)


def thumbnail_usage(environ) -> tuple[int, int]:
    """(files, bytes) in ~/.cache/thumbnails (symbolic links are not followed)."""
    root = _thumbnail_root(environ)
    files = size = 0
    if os.path.islink(root) or not os.path.isdir(root):
        return 0, 0
    for current, dirs, names in os.walk(root, followlinks=False):
        for name in names:
            try:
                info = os.lstat(os.path.join(current, name))
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                files += 1
                size += info.st_size
            if files >= MAX_SCAN:
                return files, size
    return files, size


def clean_thumbnails(environ) -> int:
    """Delete the regular files below ~/.cache/thumbnails; return the bytes freed."""
    root = _thumbnail_root(environ)
    if os.path.islink(root) or not os.path.isdir(root):
        return 0
    freed = 0
    for current, dirs, names in os.walk(root, followlinks=False):
        if not _inside(current, root):
            continue
        for name in names:
            path = os.path.join(current, name)
            try:
                info = os.lstat(path)
                if stat.S_ISREG(info.st_mode):
                    os.unlink(path)
                    freed += info.st_size
            except OSError:
                continue
    return freed


# --- settings files in the user's config directory -------------------------------------------------------------

# The files write_config() and remove_config() accept, relative to the config directory; besides these,
# autostart/<id>.desktop with an id of AUTOSTART_RE.
CONFIG_FILES = ("boswas/compositor.toml", "boswas/compositor.toml.bak", "boswas/appearance.toml", "mimeapps.list",
                "environment.d/90-boswas-proxy.conf", "fcitx5/profile")
AUTOSTART_RE = re.compile(r"^autostart/[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}\.desktop$")
MAX_CONFIG = 256 * 1024
FACE_FILE = ".face"
MAX_FACE = 2 * 1024 * 1024
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC


def config_dir(environ) -> str:
    """The user's config directory: $XDG_CONFIG_HOME when it is an absolute path, else ~/.config."""
    base = environ.get("XDG_CONFIG_HOME") or ""
    if isinstance(base, str) and os.path.isabs(base) and "\0" not in base:
        return os.path.normpath(base)
    return os.path.join(_home(environ), ".config")


def _config_name(name: object) -> tuple[list[str], str]:
    """(directories, file name) of an allow-listed name; UserFileError for anything else."""
    if not isinstance(name, str) or not (name in CONFIG_FILES or AUTOSTART_RE.fullmatch(name)):
        raise UserFileError("Control Center does not write this settings file.")
    parts = name.split("/")
    return parts[:-1], parts[-1]


def _reason(exc: OSError) -> str:
    return exc.strerror or str(exc)


def _kind(name: str, dir_fd: int) -> str:
    """missing, link, dir, file or other: what `name` in the open directory is (symlinks are not followed)."""
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return "missing"
    if stat.S_ISLNK(info.st_mode):
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    return "file" if stat.S_ISREG(info.st_mode) else "other"


def _open_config_dir(environ, directories: list[str], create: bool) -> int | None:
    """An open descriptor of <config>/<directories...>, or None when it does not exist and create is False.

    Every directory below <config> is opened without following a symbolic
    link; missing ones are created with mode 0700 when ``create`` is set.
    """
    base = config_dir(environ)
    try:
        if create:
            os.makedirs(base, mode=0o700, exist_ok=True)
        current = os.open(base, _DIR_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise UserFileError(f"Your settings folder {base} cannot be used ({_reason(exc)}).") from None
    shown = base
    try:
        for part in directories:
            shown = os.path.join(shown, part)
            kind = _kind(part, current)
            if kind == "missing":
                if not create:
                    os.close(current)
                    return None
                os.mkdir(part, mode=0o700, dir_fd=current)
            elif kind == "link":
                raise UserFileError(f"{shown} is a symbolic link; refusing to write through it.")
            elif kind != "dir":
                raise UserFileError(f"{shown} is not a folder.")
            following = os.open(part, _DIR_FLAGS | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = following
    except UserFileError:
        os.close(current)
        raise
    except OSError as exc:
        os.close(current)
        raise UserFileError(f"The folder {shown} cannot be used ({_reason(exc)}).") from None
    return current


def _replace_file(dir_fd: int, file_name: str, data: bytes, mode: int, shown: str) -> None:
    """Atomically replace `file_name` in the open directory with `data` (temporary file, fsync, rename)."""
    kind = _kind(file_name, dir_fd)
    if kind == "link":
        raise UserFileError(f"{shown} is a symbolic link; refusing to write through it.")
    if kind not in ("missing", "file"):
        raise UserFileError(f"{shown} is not a regular file; it was not replaced.")
    temporary = f".{file_name}.{secrets.token_hex(8)}.tmp"
    descriptor = None
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600,
                             dir_fd=dir_fd)
        os.fchmod(descriptor, mode)
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = None
        os.replace(temporary, file_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except OSError as exc:
        if descriptor is not None:
            os.close(descriptor)
        try:
            os.unlink(temporary, dir_fd=dir_fd)
        except OSError:
            pass
        raise UserFileError(f"{shown} could not be written ({_reason(exc)}).") from None
    try:
        os.fsync(dir_fd)                  # the rename itself; not every file system can
    except OSError:
        pass


def write_config(environ, name: str, data: bytes) -> str:
    """Replace the settings file `name` (a name of CONFIG_FILES or autostart/<id>.desktop) with `data`.

    Returns the absolute path written. Missing directories are created with
    mode 0700 and the file gets mode 0600. Raises UserFileError, in words
    for the user, when the name is not allow-listed, the content is not bytes
    or larger than MAX_CONFIG, a directory below the config directory or
    the file itself is a symbolic link, the target is not a regular file, or
    writing fails; the previous file is then left as it was.
    """
    directories, file_name = _config_name(name)
    if not isinstance(data, bytes):
        raise UserFileError("The settings could not be saved (the content is not bytes).")
    if len(data) > MAX_CONFIG:
        raise UserFileError(f"The settings file would be larger than {MAX_CONFIG // 1024} KiB; it was not saved.")
    path = os.path.join(config_dir(environ), name)
    dir_fd = _open_config_dir(environ, directories, create=True)
    try:
        _replace_file(dir_fd, file_name, data, 0o600, path)
    finally:
        os.close(dir_fd)
    return path


def remove_config(environ, name: str) -> None:
    """Delete the settings file `name` if it exists (the same names and symlink rules as write_config)."""
    directories, file_name = _config_name(name)
    path = os.path.join(config_dir(environ), name)
    dir_fd = _open_config_dir(environ, directories, create=False)
    if dir_fd is None:
        return
    try:
        kind = _kind(file_name, dir_fd)
        if kind == "missing":
            return
        if kind != "file":
            raise UserFileError(f"{path} is not a regular file; it was not removed.")
        os.unlink(file_name, dir_fd=dir_fd)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise UserFileError(f"{path} could not be removed ({_reason(exc)}).") from None
    finally:
        os.close(dir_fd)


def write_face(environ, data: bytes) -> str:
    """Replace the account picture ~/.face with `data` (an encoded image); returns its path.

    The file gets mode 0644: the sign-in screen and the accounts service
    read it as another user. A ~/.face that is a symbolic link or not a
    regular file is refused.
    """
    if not isinstance(data, bytes) or not data:
        raise UserFileError("The picture could not be saved (there is no image data).")
    if len(data) > MAX_FACE:
        raise UserFileError("The picture is too large to be saved as the account picture.")
    home = _home(environ)
    path = os.path.join(home, FACE_FILE)
    try:
        dir_fd = os.open(home, _DIR_FLAGS)
    except OSError as exc:
        raise UserFileError(f"Your home folder cannot be used ({_reason(exc)}).") from None
    try:
        _replace_file(dir_fd, FACE_FILE, data, 0o644, path)
    finally:
        os.close(dir_fd)
    return path


# --- the list of recently used files ------------------------------------------------------------------------------

RECENT_FILE = "recently-used.xbel"
MAX_RECENT = 16 * 1024 * 1024
EMPTY_RECENT = (b'<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0"\n'
                b'      xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"\n'
                b'      xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info"\n></xbel>\n')


def data_dir(environ) -> str:
    """The user's data directory: $XDG_DATA_HOME when it is an absolute path, else ~/.local/share."""
    base = environ.get("XDG_DATA_HOME") or ""
    if isinstance(base, str) and os.path.isabs(base) and "\0" not in base:
        return os.path.normpath(base)
    return os.path.join(_home(environ), ".local", "share")


def recent_files_count(environ) -> int:
    """How many files the freedesktop list of recently used files (recently-used.xbel) names; 0 without one."""
    path = os.path.join(data_dir(environ), RECENT_FILE)
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return 0
        with open(path, "rb") as handle:
            return handle.read(MAX_RECENT).count(b"<bookmark ")
    except OSError:
        return 0


def clear_recent_files(environ) -> int:
    """Empty recently-used.xbel (it stays, as a list without entries); returns how many entries it had.

    Applications that follow the freedesktop convention read this list for
    their "recent files". A list that is a symbolic link or not a regular
    file is refused; no list at all is nothing to clear.
    """
    directory = data_dir(environ)
    path = os.path.join(directory, RECENT_FILE)
    count = recent_files_count(environ)
    try:
        dir_fd = os.open(directory, _DIR_FLAGS)
    except FileNotFoundError:
        return 0
    except OSError as exc:
        raise UserFileError(f"{directory} cannot be used ({_reason(exc)}).") from None
    try:
        if _kind(RECENT_FILE, dir_fd) == "missing":
            return 0
        _replace_file(dir_fd, RECENT_FILE, EMPTY_RECENT, 0o600, path)
    finally:
        os.close(dir_fd)
    return count


# --- the recent lists of the Boswas applications ----------------------------------------------------------------

@dataclass(frozen=True)
class AppHistory:
    """One list an application keeps of what was opened, in the format the application writes."""

    app_id: str              # the state directory below <state>
    file: str
    app: str                 # the application's name, for the page
    what: str                # what the list holds, for the page
    kind: str                # "list": the file is a JSON list; "dict": a JSON object; "keys": `keys` of an object
    keys: tuple[str, ...] = ()


# Every list of recently opened things the Boswas applications keep (packages/boswas-apps): Text Editor's
# settings.py, Document Viewer's store.py, Media Player's model.py (Recents, ResumePositions), Archive Manager's
# state.py. Files, Photos and the other applications keep none.
APP_HISTORIES = (
    AppHistory("com.boswas.TextEditor", "recent.json", "Text Editor", "Recent files", "list"),
    AppHistory("com.boswas.DocumentViewer", "documents.json", "Document Viewer",
               "Recent documents, and the page and zoom each was left at", "keys", ("recent", "views")),
    AppHistory("com.boswas.MediaPlayer", "recent.json", "Media Player", "Recently played", "list"),
    AppHistory("com.boswas.MediaPlayer", "resume.json", "Media Player", "Where each video was stopped", "dict"),
    AppHistory("com.boswas.ArchiveManager", "state.json", "Archive Manager", "Recent archives", "keys", ("recent",)),
)
MAX_HISTORY = 2 * 1024 * 1024


def state_dir(environ) -> str:
    """The user's state directory: $XDG_STATE_HOME when it is an absolute path, else ~/.local/state."""
    base = environ.get("XDG_STATE_HOME") or ""
    if isinstance(base, str) and os.path.isabs(base) and "\0" not in base:
        return os.path.normpath(base)
    return os.path.join(_home(environ), ".local", "state")


def _open_app_state(environ, app_id: str) -> int | None:
    """An open descriptor of <state>/<app_id>, None when it is missing; UserFileError for a symbolic link."""
    base = state_dir(environ)
    try:
        base_fd = os.open(base, _DIR_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise UserFileError(f"{base} cannot be used ({_reason(exc)}).") from None
    try:
        kind = _kind(app_id, base_fd)
        if kind == "missing":
            return None
        if kind == "link":
            raise UserFileError(f"{os.path.join(base, app_id)} is a symbolic link; it was not followed.")
        if kind != "dir":
            return None
        return os.open(app_id, _DIR_FLAGS | os.O_NOFOLLOW, dir_fd=base_fd)
    except OSError as exc:
        raise UserFileError(f"{os.path.join(base, app_id)} cannot be used ({_reason(exc)}).") from None
    finally:
        os.close(base_fd)


def _read_history(dir_fd: int, name: str) -> object:
    """The parsed JSON of a list file; None when it is missing; "" when it is not JSON or too large."""
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return ""
        data = os.read(descriptor, MAX_HISTORY + 1)
    finally:
        os.close(descriptor)
    if len(data) > MAX_HISTORY:
        return ""
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return ""


def _history_entries(history: AppHistory, data: object) -> int:
    """How many things a list names (for a document with several lists, the different paths in them)."""
    if history.kind == "list":
        return len(data) if isinstance(data, list) else 0
    if history.kind == "dict":
        return len(data) if isinstance(data, dict) else 0
    if not isinstance(data, dict):
        return 0
    names: set[str] = set()
    for key in history.keys:
        value = data.get(key)
        if isinstance(value, dict):
            names.update(str(item) for item in value)
        elif isinstance(value, list):
            names.update(str(item.get("path")) if isinstance(item, dict) else str(item) for item in value)
    return len(names)


def _emptied(history: AppHistory, data: object) -> object:
    """``data`` with the list emptied and every other setting of the file kept."""
    if history.kind == "list":
        return []
    if history.kind == "dict":
        return {}
    kept = dict(data) if isinstance(data, dict) else {}
    for key in history.keys:
        kept[key] = {} if isinstance(kept.get(key), dict) or key == "views" else []
    return kept


def app_history_counts(environ) -> list[tuple[AppHistory, int]]:
    """Each list of APP_HISTORIES with the number of things it names (0 when it is missing or unreadable)."""
    found = []
    for history in APP_HISTORIES:
        count = 0
        try:
            dir_fd = _open_app_state(environ, history.app_id)
        except UserFileError:
            dir_fd = None
        if dir_fd is not None:
            try:
                count = _history_entries(history, _read_history(dir_fd, history.file))
            except OSError:
                count = 0
            finally:
                os.close(dir_fd)
        found.append((history, count))
    return found


def clear_app_histories(environ) -> int:
    """Empty the recent lists of the Boswas applications (APP_HISTORIES); returns how many things they named.

    Each file is rewritten in its application's format with the list empty
    and its other settings kept (atomically, mode 0600); a missing file or
    folder is nothing to clear, and a file that is not JSON is replaced by
    an empty list. Nothing is followed through a symbolic link: such a list
    is left as it is, the others are emptied, and UserFileError names it
    afterwards. An application that is open keeps its list in memory and
    writes it again when it next saves it.
    """
    cleared, problems = 0, []
    for history in APP_HISTORIES:
        try:
            dir_fd = _open_app_state(environ, history.app_id)
        except UserFileError as exc:
            problems.append(str(exc))
            continue
        if dir_fd is None:
            continue
        shown = os.path.join(state_dir(environ), history.app_id, history.file)
        try:
            kind = _kind(history.file, dir_fd)
            if kind == "missing":
                continue
            if kind != "file":
                problems.append(f"{shown} is {'a symbolic link' if kind == 'link' else 'not a regular file'}; "
                                "it was not changed.")
                continue
            data = _read_history(dir_fd, history.file)
            count = _history_entries(history, data)
            text = json.dumps(_emptied(history, data), ensure_ascii=False, indent=1) + "\n"
            _replace_file(dir_fd, history.file, text.encode("utf-8"), 0o600, shown)
            cleared += count
        except UserFileError as exc:
            problems.append(str(exc))
        except OSError as exc:
            problems.append(f"{shown} could not be read ({_reason(exc)}).")
        finally:
            os.close(dir_fd)
    if problems:
        raise UserFileError(" ".join(problems))
    return cleared


# --- storage cleanup ------------------------------------------------------------------------------------------------

def _remove_tree(path: str) -> int:
    """Delete a file, a symbolic link (itself) or a folder with everything in it; returns the bytes freed."""
    from . import cleanup
    info = os.lstat(path)
    if stat.S_ISDIR(info.st_mode):
        size, _files = cleanup.measure(path)
        shutil.rmtree(path)                   # the descriptor-based rmtree does not follow symbolic links
        return size
    os.unlink(path)
    return info.st_size if stat.S_ISREG(info.st_mode) else 0


def _child(directory: str | None, name: object) -> str:
    """``directory``/``name`` for a name of one component that exists there; UserFileError otherwise."""
    from . import cleanup
    if directory is None or not cleanup.valid_name(name):
        raise UserFileError("This item cannot be removed here.")
    if os.path.islink(directory) or not os.path.isdir(directory):
        raise UserFileError(f"{directory} is not a folder.")
    path = os.path.join(directory, name)
    if os.path.dirname(path) != directory or not os.path.lexists(path):
        raise UserFileError(f"{name} is no longer there.")
    if not _inside(os.path.dirname(path), directory):
        raise UserFileError(f"{name} cannot be removed safely.")
    return path


def clear_cache_items(environ, names: list[str]) -> int:
    """Delete the picked items of the cache folder; returns the bytes freed."""
    from . import cleanup
    directory = cleanup.cache_dir(environ)
    if directory is not None:
        directory = os.path.normpath(directory)
    freed = 0
    for name in names:
        path = _child(directory, name)
        try:
            freed += _remove_tree(path)
        except OSError as exc:
            raise UserFileError(f"{name} could not be cleared ({_reason(exc)}).") from None
    return freed


def empty_trash(environ) -> int:
    """Empty the user's Trash (files/, info/ and the size cache of the specification); returns the bytes freed."""
    from . import cleanup
    trash = cleanup.trash_dir(environ)
    if trash is None or not os.path.isdir(trash):
        return 0
    if os.path.islink(trash):
        raise UserFileError(f"{trash} is a symbolic link; it was not emptied.")
    freed = 0
    for part in ("files", "info"):
        folder = os.path.join(trash, part)
        if os.path.islink(folder):
            raise UserFileError(f"{folder} is a symbolic link; it was not emptied.")
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            if name in (".", ".."):
                continue
            try:
                freed += _remove_tree(os.path.join(folder, name))
            except OSError as exc:
                raise UserFileError(f"The Trash could not be emptied completely ({_reason(exc)}).") from None
    sizes = os.path.join(trash, "directorysizes")
    if os.path.isfile(sizes) and not os.path.islink(sizes):
        try:
            os.unlink(sizes)
        except OSError:
            pass
    return freed


def _trashinfo(original: str, when: float) -> bytes:
    from urllib.parse import quote
    import time as _time
    stamp = _time.strftime("%Y-%m-%dT%H:%M:%S", _time.localtime(when))
    return f"[Trash Info]\nPath={quote(original)}\nDeletionDate={stamp}\n".encode("utf-8")


def trash_downloads(environ, names: list[str]) -> int:
    """Move the picked items of the Downloads folder to the Trash (freedesktop Trash specification).

    Each item gets its .trashinfo (original path, time) first, then is renamed into Trash/files; an item
    whose name is taken there gets a number. Nothing is deleted. Returns how many were moved."""
    import time as _time
    from . import cleanup
    downloads = cleanup.downloads_dir(environ)
    trash = cleanup.trash_dir(environ)
    if downloads is None or trash is None:
        raise UserFileError("The Downloads folder or the Trash could not be found.")
    files, info = os.path.join(trash, "files"), os.path.join(trash, "info")
    for folder in (trash, files, info):
        if os.path.islink(folder):
            raise UserFileError(f"{folder} is a symbolic link; nothing was moved.")
        os.makedirs(folder, mode=0o700, exist_ok=True)
    moved = 0
    for name in names:
        path = _child(os.path.normpath(downloads), name)
        target_name, number = name, 1
        while True:
            try:
                descriptor = os.open(os.path.join(info, f"{target_name}.trashinfo"),
                                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                break
            except FileExistsError:
                number += 1
                stem, dot, suffix = name.rpartition(".")
                target_name = f"{stem}.{number}.{suffix}" if dot and stem else f"{name}.{number}"
                if number > 999:
                    raise UserFileError(f"{name} could not be moved to the Trash.") from None
            except OSError as exc:
                raise UserFileError(f"{name} could not be moved to the Trash ({_reason(exc)}).") from None
        info_path = os.path.join(info, f"{target_name}.trashinfo")
        try:
            os.write(descriptor, _trashinfo(path, _time.time()))
        finally:
            os.close(descriptor)
        try:
            if os.path.lexists(os.path.join(files, target_name)):
                raise OSError(17, "an item of that name is already in the Trash")
            os.rename(path, os.path.join(files, target_name))
        except OSError as exc:
            try:
                os.unlink(info_path)
            except OSError:
                pass
            raise UserFileError(f"{name} could not be moved to the Trash ({_reason(exc)}).") from None
        moved += 1
    return moved


# --- fonts the user installs ------------------------------------------------------------------------------------------

FONT_DIR = "fonts"                      # below <data>
MAX_FONT = 64 * 1024 * 1024
FONT_MAGIC = {b"\x00\x01\x00\x00": (".ttf",), b"true": (".ttf",), b"OTTO": (".otf",), b"ttcf": (".ttc",)}
FONT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,126}\.(ttf|otf|ttc|TTF|OTF|TTC)$")


def font_dir(environ) -> str:
    """The user's own font folder: <data>/fonts (fontconfig reads it)."""
    return os.path.join(data_dir(environ), FONT_DIR)


def font_kind(head: bytes) -> str:
    """".ttf", ".otf" or ".ttc" from the first bytes of a font file; "" when it is none of them."""
    suffixes = FONT_MAGIC.get(bytes(head[:4]))
    return suffixes[0] if suffixes else ""


def install_font(environ, source: str) -> str:
    """Copy a TrueType, OpenType or collection file the user chose into the user's font folder; returns its path.

    The file is opened without following a symbolic link, must be a regular file of at most MAX_FONT bytes
    whose header is a font's, and keeps its name (with the suffix of its kind)."""
    if not isinstance(source, str) or not os.path.isabs(source):
        raise UserFileError("Choose a font file.")
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise UserFileError(f"The file could not be opened ({_reason(exc)}).") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise UserFileError("This is not a regular file.")
        if info.st_size > MAX_FONT:
            raise UserFileError(f"This file is larger than {MAX_FONT // (1024 * 1024)} MB; it is not a font.")
        data = b""
        while len(data) < info.st_size + 1 and len(data) <= MAX_FONT:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(descriptor)
    kind = font_kind(data[:4])
    if not kind or len(data) < 64:
        raise UserFileError("This file is not a TrueType or OpenType font (.ttf, .otf, .ttc).")
    stem = os.path.splitext(os.path.basename(source))[0]
    name = re.sub(r"[^A-Za-z0-9 ._+()-]+", "-", stem).strip(" .-")[:120] or "font"
    name = f"{name}{kind}"
    if not FONT_NAME_RE.fullmatch(name):
        name = f"font{kind}"
    directory = font_dir(environ)
    parent = os.path.dirname(directory)
    for folder in (parent, directory):
        if os.path.islink(folder):
            raise UserFileError(f"{folder} is a symbolic link; refusing to write through it.")
        os.makedirs(folder, mode=0o755, exist_ok=True)
    try:
        dir_fd = os.open(directory, _DIR_FLAGS | os.O_NOFOLLOW)
    except OSError as exc:
        raise UserFileError(f"Your font folder cannot be used ({_reason(exc)}).") from None
    try:
        if _kind(name, dir_fd) != "missing":
            raise UserFileError(f"A font file named {name} is already installed. Remove it first.")
        _replace_file(dir_fd, name, data, 0o644, os.path.join(directory, name))
    finally:
        os.close(dir_fd)
    return os.path.join(directory, name)


def user_font(environ, path: object) -> bool:
    """Whether ``path`` is a font file the user installed (below the user's font folder, not through a link)."""
    if not isinstance(path, str) or not os.path.isabs(path) or "\0" in path:
        return False
    directory = os.path.normpath(font_dir(environ))
    normal = os.path.normpath(path)
    return (normal.startswith(directory + os.sep) and not os.path.islink(normal) and os.path.isfile(normal)
            and _inside(normal, directory) and not os.path.islink(directory))


def remove_font(environ, path: str) -> None:
    """Delete a font the user installed (never a font of the system)."""
    if not user_font(environ, path):
        raise UserFileError("Only fonts you installed can be removed here; fonts of the system come with packages.")
    try:
        os.unlink(path)
    except OSError as exc:
        raise UserFileError(f"The font could not be removed ({_reason(exc)}).") from None


# --- web apps (webapps.py) and PKCS#11 modules registered for this user (securitykeys.py) ------------------------

def _open_below(base: str, parts: list[str], create: bool) -> int | None:
    """An open descriptor of base/<parts...> (no part a symbolic link), or None when missing and not ``create``.

    Missing folders are created with mode 0700 (0755 for applications/, which other programs read)."""
    try:
        if create:
            os.makedirs(base, mode=0o700, exist_ok=True)
        current = os.open(base, _DIR_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise UserFileError(f"The folder {base} cannot be used ({_reason(exc)}).") from None
    shown = base
    try:
        for part in parts:
            shown = os.path.join(shown, part)
            kind = _kind(part, current)
            if kind == "missing":
                if not create:
                    os.close(current)
                    return None
                os.mkdir(part, mode=0o755 if part == "applications" else 0o700, dir_fd=current)
            elif kind == "link":
                raise UserFileError(f"{shown} is a symbolic link; refusing to write through it.")
            elif kind != "dir":
                raise UserFileError(f"{shown} is not a folder.")
            following = os.open(part, _DIR_FLAGS | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = following
    except UserFileError:
        os.close(current)
        raise
    except OSError as exc:
        os.close(current)
        raise UserFileError(f"The folder {shown} cannot be used ({_reason(exc)}).") from None
    return current


def web_app_profile(environ, app_id: str) -> str:
    """The Chromium profile folder of a web app: <data>/boswas/web-apps/<id>."""
    from . import webapps
    if not webapps.valid_id(app_id):
        raise UserFileError("Unknown web app.")
    return os.path.join(data_dir(environ), "boswas", "web-apps", app_id)


def list_web_apps(environ) -> list:
    """The web apps Control Center installed (entries in <data>/applications it wrote, read with a size cap)."""
    from . import webapps
    dir_fd = _open_below(data_dir(environ), ["applications"], create=False)
    if dir_fd is None:
        return []
    found = []
    try:
        for name in sorted(os.listdir(dir_fd))[:MAX_SCAN]:
            app_id = webapps.id_of_entry(name)
            if not app_id or _kind(name, dir_fd) != "file":
                continue
            try:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
                with os.fdopen(descriptor, "rb") as handle:
                    text = handle.read(webapps.MAX_ENTRY_BYTES + 1).decode("utf-8", errors="replace")
            except OSError:
                continue
            app = webapps.parse_entry(app_id, text)
            if app is not None:
                found.append(app)
    finally:
        os.close(dir_fd)
    return found


WEB_APP_ICONS = ["boswas", "web-app-icons"]                # below the data directory


def _write_web_app_icon(environ, app_id: str, icon) -> str:
    """Keep the icon the website published (("png" or "svg", bytes), mode 0644) as <data>/boswas/web-app-icons/
    <id>.png or .svg; its path, or webapps.ICON when there is none or it cannot be written: a web app is
    installed with the Boswas icon rather than not at all."""
    from . import webapps
    if (not isinstance(icon, tuple) or len(icon) != 2 or icon[0] not in ("png", "svg")
            or not isinstance(icon[1], bytes) or not webapps.valid_id(app_id)):
        return webapps.ICON
    suffix, data = icon
    shown = os.path.join(data_dir(environ), *WEB_APP_ICONS, f"{app_id}.{suffix}")
    try:
        path = webapps.check_icon(shown)
        folder = _open_below(data_dir(environ), WEB_APP_ICONS, create=True)
        try:
            _remove_web_app_icons(folder, app_id)
            _replace_file(folder, f"{app_id}.{suffix}", data, 0o644, shown)
        finally:
            os.close(folder)
    except (UserFileError, ValueError, OSError):
        return webapps.ICON
    return path


def _remove_web_app_icons(folder: int, app_id: str) -> None:
    from . import webapps
    for suffix in webapps.ICON_SUFFIXES:
        if _kind(f"{app_id}{suffix}", folder) in ("file", "link"):
            os.unlink(f"{app_id}{suffix}", dir_fd=folder)


def install_web_app(environ, app_id: str, name: str, url: str, icon=None):
    """Write the desktop entry of a web app (mode 0644) and create its empty profile folder (mode 0700).
    ``icon``: ("png" or "svg", bytes), the icon the website published (webicon.find_icon()), or None."""
    from . import webapps
    profile = web_app_profile(environ, app_id)
    try:
        webapps.desktop_entry(app_id, name, url, profile)
    except ValueError as exc:
        raise UserFileError(str(exc)) from None
    entries = _open_below(data_dir(environ), ["applications"], create=True)
    try:
        file_name = webapps.entry_name(app_id)
        if _kind(file_name, entries) != "missing":
            raise UserFileError(f"A web app named {name} is installed already.")
        icon_value = _write_web_app_icon(environ, app_id, icon)
        text = webapps.desktop_entry(app_id, name, url, profile, icon_value)
        profiles = _open_below(data_dir(environ), ["boswas", "web-apps"], create=True)
        try:
            if _kind(app_id, profiles) == "missing":
                os.mkdir(app_id, mode=0o700, dir_fd=profiles)
            elif _kind(app_id, profiles) != "dir":
                raise UserFileError(f"{profile} is in the way; remove it first.")
        except OSError as exc:
            raise UserFileError(f"The web app's folder could not be made ({_reason(exc)}).") from None
        finally:
            os.close(profiles)
        _replace_file(entries, file_name, text.encode("utf-8"), 0o644,
                      os.path.join(data_dir(environ), "applications", file_name))
    finally:
        os.close(entries)
    return webapps.WebApp(app_id, webapps.check_name(name), webapps.check_url(url), webapps.entry_name(app_id),
                          icon_value)


def store_downloads(environ, create: bool = True) -> str | None:
    """Boswas Store's download folder, ~/Downloads/Boswas Store (made 0700 when missing, never through a link); None
    when it is missing and not ``create``."""
    from . import storefront
    home = environ.get("HOME") or os.path.expanduser("~")
    folder = _open_below(home, list(storefront.DOWNLOADS), create=create)
    if folder is None:
        return None
    os.close(folder)
    return storefront.downloads_dir(environ)


def remove_store_download(environ, path: str) -> None:
    """Delete one file the Store downloaded: a regular file directly in its download folder, never a link."""
    from . import storefront
    folder_path = storefront.downloads_dir(environ)
    name = os.path.basename(path)
    if os.path.dirname(os.path.abspath(path)) != folder_path or name in ("", ".", ".."):
        raise UserFileError(f"{path} is not in {folder_path}.")
    home = environ.get("HOME") or os.path.expanduser("~")
    folder = _open_below(home, list(storefront.DOWNLOADS), create=False)
    if folder is None:
        raise UserFileError(f"{folder_path} does not exist.")
    try:
        if _kind(name, folder) != "file":
            raise UserFileError(f"{name} is not a downloaded file.")
        os.unlink(name, dir_fd=folder)
    except OSError as exc:
        raise UserFileError(f"{name} could not be deleted ({_reason(exc)}).") from None
    finally:
        os.close(folder)


def remove_web_app(environ, app_id: str) -> None:
    """Delete a web app's desktop entry and its profile (cookies, sign-in, cache): never through a link."""
    from . import webapps
    profile = web_app_profile(environ, app_id)
    entries = _open_below(data_dir(environ), ["applications"], create=False)
    if entries is not None:
        try:
            file_name = webapps.entry_name(app_id)
            kind = _kind(file_name, entries)
            if kind in ("file", "link"):
                os.unlink(file_name, dir_fd=entries)
        except OSError as exc:
            raise UserFileError(f"The web app's entry could not be removed ({_reason(exc)}).") from None
        finally:
            os.close(entries)
    icons = _open_below(data_dir(environ), WEB_APP_ICONS, create=False)
    if icons is not None:
        try:
            _remove_web_app_icons(icons, app_id)
        except OSError as exc:
            raise UserFileError(f"The web app's icon could not be removed ({_reason(exc)}).") from None
        finally:
            os.close(icons)
    profiles = _open_below(data_dir(environ), ["boswas", "web-apps"], create=False)
    if profiles is None:
        return
    try:
        kind = _kind(app_id, profiles)
        if kind == "link" or kind == "file":
            os.unlink(app_id, dir_fd=profiles)
        elif kind == "dir":
            shutil.rmtree(app_id, dir_fd=profiles)           # descriptor-based: no symbolic link is followed
    except OSError as exc:
        raise UserFileError(f"The web app's data in {profile} could not be removed ({_reason(exc)}).") from None
    finally:
        os.close(profiles)


PKCS11_USER_DIR = (".config", "pkcs11", "modules")          # p11-kit reads ~/.config/pkcs11/modules (not XDG)


def pkcs11_user_dir(environ) -> str:
    """The folder of this user's PKCS#11 module files (~/.config/pkcs11/modules)."""
    return os.path.join(_home(environ), *PKCS11_USER_DIR)


def list_pkcs11_modules(environ) -> list[tuple[str, str]]:
    """(name, library) of the module files Control Center registered for this user."""
    dir_fd = _open_below(_home(environ), list(PKCS11_USER_DIR), create=False)
    if dir_fd is None:
        return []
    found = []
    try:
        for name in sorted(os.listdir(dir_fd))[:200]:
            if not name.endswith(".module") or _kind(name, dir_fd) != "file":
                continue
            try:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
                with os.fdopen(descriptor, "rb") as handle:
                    text = handle.read(8192).decode("utf-8", errors="replace")
            except OSError:
                continue
            if "Registered in Boswas Control Center" not in text:
                continue
            library = next((line.split(":", 1)[1].strip() for line in text.splitlines()
                            if line.startswith("module:")), "")
            found.append((name[:-len(".module")], library[:400]))
    finally:
        os.close(dir_fd)
    return found


def register_pkcs11_module(environ, library: str) -> str:
    """Register a token maker's PKCS#11 library for this user (~/.config/pkcs11/modules/NAME.module, mode 0644);
    the library is checked by securitykeys.check_module_path. Returns the module's name."""
    from . import securitykeys
    try:
        library = securitykeys.check_module_path(library)
    except ValueError as exc:
        raise UserFileError(str(exc)) from None
    name = securitykeys.module_name_for(library)
    dir_fd = _open_below(_home(environ), list(PKCS11_USER_DIR), create=True)
    try:
        file_name = f"{name}.module"
        if _kind(file_name, dir_fd) != "missing":
            raise UserFileError(f"A module named {name} is registered already. Remove it first.")
        _replace_file(dir_fd, file_name, securitykeys.module_file_text(library).encode("utf-8"), 0o644,
                      os.path.join(_home(environ), *PKCS11_USER_DIR, file_name))
    finally:
        os.close(dir_fd)
    return name


def unregister_pkcs11_module(environ, name: str) -> None:
    """Delete a module file Control Center registered for this user."""
    from . import securitykeys
    if not isinstance(name, str) or not securitykeys.MODULE_NAME_RE.fullmatch(name):
        raise UserFileError("Unknown module.")
    if name not in [found for found, _library in list_pkcs11_modules(environ)]:
        raise UserFileError("Only modules registered here can be removed here.")
    dir_fd = _open_below(_home(environ), list(PKCS11_USER_DIR), create=False)
    if dir_fd is None:
        return
    try:
        os.unlink(f"{name}.module", dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise UserFileError(f"The module could not be removed ({_reason(exc)}).") from None
    finally:
        os.close(dir_fd)


def save_recovery_key(directory: str, file_name: str, text: str) -> str:
    """Create file_name (one plain component) in a removable drive's folder; never replace or follow anything."""
    if not file_name or "/" in file_name or file_name in (".", "..") or not file_name.endswith(".txt"):
        raise ValueError("a plain .txt file name is needed")
    if not os.path.isdir(directory) or os.path.islink(directory):
        raise OSError("the drive is not mounted")
    path = os.path.join(directory, file_name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    return path
