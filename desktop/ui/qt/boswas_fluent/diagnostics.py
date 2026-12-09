"""Where an application's last words go: the journal, when the desktop gave it no standard error.

The desktop starts applications with standard error on /dev/null. A Python exception in a callback, a fatal
message of Qt ("The Wayland connection broke", a protocol error) or a crash (SIGSEGV, SIGABRT) then left no
trace at all, and nobody could tell why a window had closed. ``keep(app_id)``, which ``run`` calls first:

  * when standard error is /dev/null (or closed) and systemd-journald listens on its stream socket, standard
    error becomes a journal stream with the application's ID as its identifier, as ``systemd-cat`` makes one
    (read with ``journalctl --user -t <app_id>`` or ``journalctl -b -t <app_id>``);
  * Python's fault handler is then turned on: on SIGSEGV, SIGFPE, SIGABRT, SIGBUS and SIGILL it writes the
    Python stack of every thread there before the program ends.

Nothing changes when standard error is a terminal, a file or a pipe (whoever started the program reads it).
Nothing leaves the device: the journal is the local one, readable by the user and the administrators.
"""

from __future__ import annotations

import faulthandler
import os
import re
import socket
import stat
import sys

JOURNAL_STREAM = "/run/systemd/journal/stdout"
PRIORITY_WARNING = 4
_IDENTIFIER = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def stderr_discarded(fd: int = 2) -> bool:
    """Whether ``fd`` is closed or /dev/null (what nobody will ever read)."""
    try:
        info = os.fstat(fd)
    except OSError:
        return True
    try:
        null = os.stat(os.devnull)
    except OSError:
        return False
    return stat.S_ISCHR(info.st_mode) and info.st_rdev == null.st_rdev


def journal_stream(identifier: str, path: str = JOURNAL_STREAM, priority: int = PRIORITY_WARNING) -> socket.socket:
    """A connected journal stream (journald's native stream protocol, as sd_journal_stream_fd opens one)."""
    if not _IDENTIFIER.match(identifier):
        raise ValueError(f"not a journal identifier: {identifier!r}")
    stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        stream.settimeout(2)
        stream.connect(path)
        # identifier, unit ID, priority, level prefix, forward to syslog, kmsg, console
        stream.sendall(f"{identifier}\n\n{priority}\n0\n0\n0\n0\n".encode("ascii"))
        stream.shutdown(socket.SHUT_RD)
        stream.settimeout(None)
    except OSError:
        stream.close()
        raise
    return stream


def keep(identifier: str, *, path: str = JOURNAL_STREAM, fd: int = 2) -> bool:
    """Send standard error to the journal when nobody would read it, and turn the fault handler on there.

    True when standard error now goes to the journal. Never raises: without a journal nothing changes.
    """
    if not stderr_discarded(fd):
        return False
    try:
        stream = journal_stream(identifier, path)
    except (OSError, ValueError):
        return False
    try:
        os.dup2(stream.fileno(), fd)
    except OSError:
        return False
    finally:
        stream.close()
    if fd == 2:
        try:
            ok = sys.stderr is not None and sys.stderr.fileno() == 2
        except (OSError, ValueError, AttributeError):
            ok = False
        if not ok:                          # started with standard error closed: Python has no sys.stderr
            sys.stderr = open(2, "w", buffering=1, closefd=False, errors="backslashreplace")
    if not faulthandler.is_enabled():
        faulthandler.enable(file=fd, all_threads=True)
    return True
