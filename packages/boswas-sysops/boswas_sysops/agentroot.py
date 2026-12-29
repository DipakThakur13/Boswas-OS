"""agent-root: a command as root that an AI agent asked for and the person allowed (ADR-0078).

Started only as `pkexec /usr/libexec/boswas/agent-root -- PROGRAM [ARGUMENTS...]` by the Boswas Agent
Connector (`boswas mcp`, run_root_command). polkit's action com.boswas.agent.root-command asks for the
administrator's password every time (auth_admin, never kept) and its prompt shows the whole command; remote and
inactive sessions get nothing. Here, as root, before anything runs:

* it must be root through pkexec (PKEXEC_UID set), or it refuses (exit 77);
* the device policy /etc/boswas/agents.conf must allow it: AGENTS="allow" and ROOT_COMMANDS="allow"
  (checked here again: the person's own settings are theirs to change, the policy is root's);
* the command is a program and its arguments, never a shell line: an absolute path, or a name found in
  /usr/sbin, /usr/bin, /sbin or /bin; at most 64 arguments of 4096 bytes, no NUL;
* the program is root's own (ADR-0100): on the way from / to it, as the path was given and through every link
  on that way, each folder and the file itself belong to root and nobody else may write them. A script in a
  home folder or in /tmp is not run as root, and neither is a link there to a program of the system: the
  prompt shows the path, and anyone could have made that one point elsewhere. The file found on that way is
  the one that runs, under the name it was asked for by (reboot, mkfs.ext4 and others are links to one
  program that does what its name says);
* it runs with standard input from /dev/null, the fixed environment below, in /, in a session of its own, for
  at most 30 minutes, after which it and everything in that session is stopped; of its output the last 256 KiB
  of each stream are kept, read as they come, so a command that prints without end fills no memory. What it
  leaves running with its output still open is stopped when it ends. (Something it started that left the
  session and closed the output is not seen here: this is no confinement.)

A command that runs can be stopped (ADR-0101). The one who started agent-root holds its standard input: a line
"cancel" there stops the command and everything in its session (the connector writes it when the person turns
AI agents off, or the agent takes its request back; the end of input is not a cancel). And the device's policy
is read again every two seconds while the command runs: once it no longer allows commands as root, the command
is stopped. Stopping is asked for by someone who could not have started anything with it, so it needs no
check.

Every run is a line of /var/log/boswas/sysops.log (operation agent-root, the command, the exit code), as every
boswas-sysops operation is. The result is one JSON object on standard output: exit (the command's own; 124
at the time limit, 130 when it was stopped), stdout, stderr, truncated, timed_out, stopped ("" or why: "asked",
"policy"), seconds. agent-root itself ends with 0 once the command ran, whatever the command's exit: the
connector reads `exit` and reports a failure as one.

The password is consent, not a limit: what an allowed command does as root is not restricted here. That is
why the device's policy ships with ROOT_COMMANDS="deny".
"""

from __future__ import annotations

import json
import os
import select
import signal
import stat
import subprocess
import sys
import threading
import time

from . import audit
from .agentpolicy import POLICY_FILE, policy_allows  # noqa: F401  (agent-root's check)
from .context import CancelRequest, watch_stdin

SEARCH_PATH = ("/usr/sbin", "/usr/bin", "/sbin", "/bin")
ENVIRONMENT = {"PATH": ":".join(SEARCH_PATH), "LANG": "C.UTF-8", "HOME": "/root", "TERM": "dumb",
               "DEBIAN_FRONTEND": "noninteractive"}
MAX_ARGS, MAX_ARG = 64, 4096
OUTPUT_MAX = 256 * 1024
TIMEOUT = 30 * 60
# After the command ended or was stopped: how long its output is still waited for (something it started may
# hold the pipes open).
DRAIN = 5.0
EXIT_USAGE, EXIT_DENIED, EXIT_NOT_ROOT = 64, 77, 77
EXIT_TIMEOUT, EXIT_STOPPED = 124, 130
# While a command runs: how often it is looked at (was it asked to stop), and how often the policy is read again.
LOOK, POLICY_EVERY = 0.25, 2.0


def resolve(program: str, exists=os.access) -> str | None:
    """An absolute path to run: `program` itself when absolute, else found in SEARCH_PATH; None otherwise. The
    path is taken as it was given (the prompt shows it that way): `..` and links are followed where they are,
    by `roots_own`, never worked out from the text."""
    if "/" in program:
        return program if os.path.isabs(program) and exists(program, os.X_OK) else None
    if not program or program in (".", ".."):
        return None
    for directory in SEARCH_PATH:
        path = os.path.join(directory, program)
        if exists(path, os.X_OK):
            return path
    return None


def check_argv(argv: list[str]) -> str | None:
    """Why `argv` cannot run, or None."""
    if not argv:
        return "no command"
    if len(argv) > MAX_ARGS:
        return f"more than {MAX_ARGS} arguments"
    if any("\0" in a or len(a.encode("utf-8", "replace")) > MAX_ARG for a in argv):
        return "an argument is too long or holds a NUL"
    return None


def roots_own(path: str, lstat=os.lstat, readlink=os.readlink) -> str | None:
    """The file that `path` (absolute) names, when root alone decides what that is: walking from / as the
    kernel would, every folder passed belongs to root and can be written by nobody else, so every link met on
    the way was put there by root and is followed; the file at the end is root's and nobody else may write it.
    None otherwise. What comes back holds no link and no `..`: it is the file to run."""
    def roots(info, kind) -> bool:
        return kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
    try:
        if not path.startswith("/") or not roots(lstat("/"), stat.S_ISDIR):
            return None
        here, todo, links = "/", [part for part in path.split("/") if part], 0
        while todo:
            part = todo.pop(0)
            if part == ".":
                continue
            if part == "..":                      # `here` holds no link: its parent is the folder above it
                here = os.path.dirname(here)
                continue
            there = os.path.join(here, part)
            info = lstat(there)
            if stat.S_ISLNK(info.st_mode):        # in a folder only root writes: root's link
                links += 1
                target = readlink(there)
                if links > 40 or not target:
                    return None
                if target.startswith("/"):
                    here = "/"
                todo = [piece for piece in target.split("/") if piece] + todo
            elif todo:                            # a folder on the way
                if not roots(info, stat.S_ISDIR):
                    return None
                here = there
            else:
                return there if roots(info, stat.S_ISREG) else None
        return None                               # it named a folder
    except OSError:
        return None


class Tail:
    """The end of a pipe, read as it comes: at most `limit` bytes are kept, and at most twice that held. The
    reader owns the pipe: it closes it when the other end is closed, and nothing else does (a pipe closed under
    a waiting reader could be another file by then)."""

    def __init__(self, stream, limit: int):
        self.limit, self.total, self.data = limit, 0, bytearray()
        self.thread = threading.Thread(target=self._read, args=(stream,), daemon=True)
        self.thread.start()

    def _read(self, stream) -> None:
        try:
            with stream:
                while True:
                    chunk = os.read(stream.fileno(), 65536)
                    if not chunk:
                        break
                    self.total += len(chunk)
                    self.data += chunk
                    if len(self.data) > 2 * self.limit:
                        del self.data[:-self.limit]
        except (OSError, ValueError):
            pass                                  # the pipe went away under the reader: what came is kept

    def text(self, wait: float) -> str:
        self.thread.join(wait)
        return bytes(self.data[-self.limit:]).decode("utf-8", "replace")


def run(argv: list[str], timeout: float = TIMEOUT, limit: int = OUTPUT_MAX, drain: float = DRAIN,
        executable: str | None = None, stop=None, allowed=None) -> dict:
    """Runs the command and returns its result. `executable` is the file to run when it is not `argv[0]` itself:
    the program keeps the name it was asked for by. Its output is read from the pipes themselves (no buffer of
    Python's in between, so a reader that is still waiting never holds anything up at the end). While it runs,
    `stop()` says whether it was asked to stop, and `allowed()` whether the policy still allows it."""
    started = time.monotonic()
    if stop is not None and stop():               # asked to stop before it began: nothing is started
        return {"exit": EXIT_STOPPED, "stdout": "", "stderr": "", "truncated": False, "timed_out": False,
                "stopped": "asked", "seconds": 0.0}
    proc = subprocess.Popen(argv, executable=executable, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, cwd="/", env=dict(ENVIRONMENT), start_new_session=True,
                            close_fds=True, bufsize=0)
    out, err = Tail(proc.stdout, limit), Tail(proc.stderr, limit)
    why, code, policy_due = "", None, started + POLICY_EVERY
    while code is None:
        try:
            code = proc.wait(timeout=min(LOOK, max(0.0, started + timeout - time.monotonic())))
            break
        except subprocess.TimeoutExpired:
            pass
        now = time.monotonic()
        if now - started >= timeout:
            why, code = "time", EXIT_TIMEOUT
        elif stop is not None and stop():
            why, code = "asked", EXIT_STOPPED
        elif allowed is not None and now >= policy_due:
            policy_due = now + POLICY_EVERY
            if not allowed():
                why, code = "policy", EXIT_STOPPED
        if why:
            _stop(proc)
    timed_out = why == "time"
    result = {"exit": code, "stdout": out.text(drain), "stderr": err.text(drain)}
    if out.thread.is_alive() or err.thread.is_alive():
        # Something the command started in its session still holds its output open: it is stopped too, and
        # the result does not wait for it.
        _stop(proc)
        out.thread.join(1)
        err.thread.join(1)
    result.update(truncated=out.total > limit or err.total > limit, timed_out=timed_out,
                  stopped="" if timed_out else why, seconds=round(time.monotonic() - started, 2))
    return result


def _listen(source, asked: CancelRequest) -> None:
    """Listens on `source` (agent-root's standard input) for the line "cancel" from whoever started it. Not on a
    terminal: started by hand in the background of one, reading it would stop agent-root itself, and nobody
    writes "cancel" there. What already waits is read first, so that a command that was taken back while the
    password was asked for is never started."""
    if source is None or source is False:
        return
    try:
        if source.isatty():
            return
    except (AttributeError, ValueError, OSError):
        pass
    stream = getattr(source, "buffer", source)
    try:
        descriptor = stream.fileno()
    except (AttributeError, ValueError, OSError):
        watch_stdin(stream, asked).join(0.5)      # lines given by a test: read at once
        return
    try:
        if select.select([descriptor], [], [], 0)[0]:
            waiting = os.read(descriptor, 4096)
            if any(line.strip() == b"cancel" for line in waiting.split(b"\n")):
                asked.request()
            if not waiting:                       # the end of input: nothing more will come
                return
    except (OSError, ValueError):
        return
    watch_stdin(stream, asked)


def _stop(proc) -> None:
    """Ends the command and everything it started in its session."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def main(argv: list[str] | None = None, *, euid: int | None = None, environ=None, stdout=None,
         policy_path: str = POLICY_FILE, root=lambda path: path, runner=run, exists=os.access,
         roots_own=roots_own, stdin=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if environ is None else environ
    stdout = stdout or sys.stdout
    uid_text = environ.get("PKEXEC_UID", "")
    uid = int(uid_text) if uid_text.isdigit() else None
    if (os.geteuid() if euid is None else euid) != 0 or uid is None:
        sys.stderr.write("agent-root: started only through pkexec by the Boswas Agent Connector\n")
        return EXIT_NOT_ROOT
    if argv[:1] == ["--"]:
        argv = argv[1:]
    problem = check_argv(argv)
    if problem:
        audit.record(root, uid, "agent-root", argv, "INVALID")
        sys.stderr.write(f"agent-root: {problem}\n")
        return EXIT_USAGE
    if not policy_allows(policy_path):
        audit.record(root, uid, "agent-root", argv, "DENIED_BY_POLICY")
        sys.stderr.write("agent-root: this device's policy does not allow commands as root from AI agents\n")
        return EXIT_DENIED
    program = resolve(argv[0], exists)
    if program is None:
        audit.record(root, uid, "agent-root", argv, "NOT_FOUND")
        sys.stderr.write(f"agent-root: {argv[0]}: no such program\n")
        return EXIT_USAGE
    found = roots_own(program)                    # the file itself: what is checked is what runs
    if found is None:
        audit.record(root, uid, "agent-root", argv, "NOT_ROOTS_PROGRAM")
        sys.stderr.write(f"agent-root: {argv[0]}: not run as root: the program, a link to it or a folder on the "
                         "way to it does not belong to root or can be written by others\n")
        return EXIT_DENIED
    asked = CancelRequest()
    _listen(sys.stdin if stdin is None else stdin, asked)
    try:
        result = runner([program, *argv[1:]], executable=found, stop=asked.requested,
                        allowed=lambda: policy_allows(policy_path))
    except OSError as exc:                        # not a program the kernel can start (no #! line, no interpreter)
        audit.record(root, uid, "agent-root", argv, "NOT_STARTED")
        sys.stderr.write(f"agent-root: {argv[0]} could not be started: {exc.strerror or exc}\n")
        return EXIT_USAGE
    stopped = result.get("stopped")
    audit.record(root, uid, "agent-root", argv, f"STOPPED_{stopped.upper()}" if stopped else f"EXIT_{result['exit']}")
    stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    return 0
