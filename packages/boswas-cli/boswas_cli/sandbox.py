"""`boswas sandbox`: an AI agent (or any program) shut in with one project, which can be put back (ADR-0091).

    boswas sandbox run [--project DIR] [--no-network] [--keep PATH]... [--no-snapshot] -- PROGRAM [ARGS...]
    boswas sandbox list [--project DIR]
    boswas sandbox undo [SNAPSHOT] [--project DIR]

run: bubblewrap, as the person. The whole system is read-only; the home folder is empty but for the project
(read and write) and the agents' own settings and programs (KEEP_WRITABLE, KEEP_READ_ONLY, those that exist, and
--keep paths). No root: bubblewrap sets no_new_privs, so sudo and pkexec cannot gain it. No session: the runtime
directory (the session bus, Wayland, PipeWire, the keyring's socket) and the system bus are not there, so the
program cannot start anything outside or ask polkit. Its own process, IPC and host-name namespaces; the network is
the host's unless --no-network.

Before a run, the project is copied (cp --reflink=auto: nearly free on file systems that share blocks) into the
person's state directory. undo puts a snapshot back (the newest by default); the state it replaces becomes a
snapshot itself, so undo can be undone. Snapshots of a project beyond KEEP_SNAPSHOTS are removed, the oldest first.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import time

BWRAP = "/usr/bin/bwrap"
CP = "/usr/bin/cp"
MAX_SNAPSHOT = 4 * 1024 ** 3                     # bytes of a project copied before a run
KEEP_SNAPSHOTS = 20
# The agents' own settings and sign-in (they refresh them) and where their makers' installers put them.
KEEP_WRITABLE = (".claude", ".claude.json", ".gemini", ".codex", ".config/claude", ".cache")
KEEP_READ_ONLY = (".local/bin", ".local/share/claude", ".nvm", ".npm-global", ".local/lib/node_modules",
                  ".gitconfig", ".config/git")
HIDDEN_ENV = ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK",
              "GPG_AGENT_INFO", "XAUTHORITY", "SUDO_ASKPASS", "SSH_ASKPASS")


class SandboxError(Exception):
    pass


def state_dir(environ) -> str:
    base = environ.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "boswas", "sandbox")


def check_project(environ, project: str) -> str:
    """The project's real path: a directory inside the home folder (not the home folder itself), that does not
    hold the snapshots."""
    home = os.path.realpath(environ.get("HOME") or os.path.expanduser("~"))
    path = os.path.realpath(project)
    if not os.path.isdir(path):
        raise SandboxError(f"{project} is not a directory.")
    if path == home or not path.startswith(home + os.sep):
        raise SandboxError("The project must be a folder inside your home folder (not the home folder itself).")
    store = os.path.realpath(state_dir(environ))
    if store == path or store.startswith(path + os.sep):
        raise SandboxError("The project holds the sandbox's snapshots; choose a folder below it.")
    return path


def bwrap_argv(environ, project: str, command: list[str], *, network: bool = True,
               keep: tuple[str, ...] = (), exists=os.path.lexists) -> list[str]:
    """The bubblewrap command line for a run (pure: `exists` decides which kept paths are bound)."""
    if not command:
        raise SandboxError("Name the program to run after --.")
    home = os.path.realpath(environ.get("HOME") or os.path.expanduser("~"))
    argv = [BWRAP, "--die-with-parent", "--new-session", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
            "--unshare-cgroup-try"]
    if not network:
        argv.append("--unshare-net")
    argv += ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/var/tmp",
             "--tmpfs", "/run/user", "--tmpfs", "/run/dbus", "--tmpfs", home]
    for name in KEEP_READ_ONLY:
        path = os.path.join(home, name)
        if exists(path):
            argv += ["--ro-bind", path, path]
    for path in [os.path.join(home, n) for n in KEEP_WRITABLE] + [os.path.abspath(p) for p in keep]:
        if exists(path):
            argv += ["--bind", path, path]
    argv += ["--bind", project, project, "--chdir", project]
    for name in HIDDEN_ENV:
        argv += ["--unsetenv", name]
    argv += ["--setenv", "HOME", home, "--setenv", "BOSWAS_SANDBOX", project, "--", *command]
    return argv


# --- snapshots ------------------------------------------------------------------------------------------

def _tree_bytes(path: str, limit: int) -> int:
    total = 0
    for current, dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(current, name)).st_size
            except OSError:
                continue
            if total > limit:
                return total
    return total


def snapshots(environ, project: str | None = None) -> list[dict]:
    """The snapshots (of one project, or all), newest first."""
    base = state_dir(environ)
    found = []
    try:
        names = os.listdir(base)
    except OSError:
        return []
    for name in names:
        try:
            with open(os.path.join(base, name, "snapshot.json"), encoding="utf-8") as handle:
                meta = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and (project is None or meta.get("project") == project):
            found.append({**meta, "id": name})
    return sorted(found, key=lambda m: m["id"], reverse=True)


def _new_slot(environ, project: str, reason: str) -> tuple[str, str]:
    base = state_dir(environ)
    os.makedirs(base, mode=0o700, exist_ok=True)
    os.chmod(base, 0o700)
    now = time.time_ns()                               # ids sort in the order they were taken
    ident = f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime(now / 1e9))}-{now % 10 ** 9:09d}-{secrets.token_hex(2)}"
    slot = os.path.join(base, ident)
    os.mkdir(slot, 0o700)
    with open(os.path.join(slot, "snapshot.json"), "w", encoding="utf-8") as handle:
        json.dump({"project": project, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "reason": reason[:300]}, handle)
    return ident, slot


def _copy(source: str, destination: str, run=subprocess.run) -> None:
    """source's contents into destination (which does not exist yet), keeping modes, times and links."""
    result = run([CP, "-a", "--reflink=auto", "--", source, destination], capture_output=True, text=True,
                 timeout=3600)
    if result.returncode != 0:
        raise SandboxError(f"Copying {source} failed: {result.stderr.strip()[-300:]}")


def _copy_into(source: str, destination: str, run=subprocess.run) -> None:
    """The entries of source into the existing folder destination, keeping modes, times and links."""
    result = run([CP, "-a", "--reflink=auto", "--", source + "/.", destination], capture_output=True, text=True,
                 timeout=3600)
    if result.returncode != 0:
        raise SandboxError(f"Copying {source} failed: {result.stderr.strip()[-300:]}")


def take(environ, project: str, reason: str, *, run=subprocess.run, limit: int = MAX_SNAPSHOT) -> str:
    """Copy the project into a new snapshot; its id."""
    size = _tree_bytes(project, limit)
    if size > limit:
        raise SandboxError(f"{project} is larger than {limit // 1024 ** 3} GB; run with --no-snapshot, or sandbox a "
                           "smaller folder.")
    ident, slot = _new_slot(environ, project, reason)
    try:
        _copy(project, os.path.join(slot, "tree"), run)
    except BaseException:
        shutil.rmtree(slot, ignore_errors=True)
        raise
    prune(environ, project)
    return ident


def prune(environ, project: str, keep: int = KEEP_SNAPSHOTS) -> None:
    for meta in snapshots(environ, project)[keep:]:
        shutil.rmtree(os.path.join(state_dir(environ), meta["id"]), ignore_errors=True)


def undo(environ, project: str, ident: str | None = None, *, run=subprocess.run) -> tuple[str, str]:
    """Put the project back as snapshot `ident` (the newest by default). Returns (restored id, id of the snapshot
    that now holds the state it replaced)."""
    known = snapshots(environ, project)
    if not known:
        raise SandboxError(f"There is no snapshot of {project}.")
    chosen = known[0] if ident is None else next((m for m in known if m["id"] == ident), None)
    if chosen is None:
        raise SandboxError(f"{ident} is not a snapshot of {project}; see boswas sandbox list.")
    tree = os.path.join(state_dir(environ), chosen["id"], "tree")
    if not os.path.isdir(tree):
        raise SandboxError(f"Snapshot {chosen['id']} is incomplete.")
    # The project folder stays (shells and editors inside it keep working): its entries are moved aside (renames,
    # nothing copied or lost), the snapshot's copied in, and the old entries kept as a snapshot of their own. If
    # the copy fails, what was copied is removed and the entries are moved back.
    aside = os.path.join(os.path.dirname(project), f".{os.path.basename(project)}.boswas-undo-{os.getpid()}")
    os.mkdir(aside, 0o700)
    original, moved = set(os.listdir(project)), []
    try:
        for name in sorted(original):
            os.rename(os.path.join(project, name), os.path.join(aside, name))
            moved.append(name)
        _copy_into(tree, project, run)
    except BaseException:
        for name in os.listdir(project):
            if name not in original or name in moved:       # copied in, not an entry never moved
                path = os.path.join(project, name)
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    os.unlink(path)
        for name in moved:
            os.rename(os.path.join(aside, name), os.path.join(project, name))
        os.rmdir(aside)
        raise
    before, slot = _new_slot(environ, project, f"before undo to {chosen['id']}")
    shutil.move(aside, os.path.join(slot, "tree"))
    return chosen["id"], before


def run(environ, project: str, command: list[str], *, network: bool = True, keep: tuple[str, ...] = (),
        snapshot: bool = True, call=subprocess.call) -> tuple[int, str | None]:
    """Run the command in the sandbox; (its exit status, the snapshot taken before or None)."""
    if not os.access(BWRAP, os.X_OK):
        raise SandboxError("bubblewrap is not installed (apt install bubblewrap).")
    argv = bwrap_argv(environ, project, command, network=network, keep=keep)
    ident = take(environ, project, "before " + " ".join(command)) if snapshot else None
    return call(argv), ident
