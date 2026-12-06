"""The programs boswas-sysops may start, and the only code that starts them.

Every process is started from an argument list whose first element is one
of the absolute paths in EXECUTABLES, with the helper's fixed environment,
no shell, stdin from /dev/null, and a timeout:

  run(command, timeout)      short commands; output captured
  run(command, timeout, secret=...)
                             only `realm join`: the administrator's password
                             is written to the child's standard input through
                             a pipe (realm reads it there and turns it into a
                             Kerberos ticket); every other command gets
                             /dev/null, and asking for a secret with any
                             other command is refused
  run(command, timeout, secret=..., keys=...)
                             disk encryption (disk.py): key material for
                             the cryptsetup and clevis commands of KEYED
                             only, never in an argument or the environment:
                             ``secret`` is the child's standard input, exactly
                             as given (no line break added), and each of
                             ``keys`` is a pipe the child inherits, named in
                             the argument list where KEY_FD_TOKEN stands
                             (/dev/fd/N); every other command is refused
  stream(command, ...)       long commands (APT, Waydroid): output lines and
                             APT Status-Fd lines are handed to callbacks as
                             they arrive; ``poll`` is asked a few times a
                             second whether to stop (cancellation)

For APT's Status-Fd the caller puts STATUS_FD_TOKEN into the option value
("APT::Status-Fd=@STATUS_FD@"); the runner substitutes the number of a pipe
it passes to the child (pass_fds) and reads that pipe. A stopped or timed-out
command's process group gets SIGINT, then SIGTERM, then SIGKILL.
"""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field

EXECUTABLES = {
    "apt-get": "/usr/bin/apt-get",
    "apt-cache": "/usr/bin/apt-cache",
    "dpkg-query": "/usr/bin/dpkg-query",
    "dpkg-deb": "/usr/bin/dpkg-deb",
    "journalctl": "/usr/bin/journalctl",
    "dmesg": "/usr/bin/dmesg",
    "flatpak": "/usr/bin/flatpak",
    "waydroid": "/usr/bin/waydroid",
    "systemctl": "/usr/bin/systemctl",
    "modprobe": "/usr/sbin/modprobe",
    "realm": "/usr/sbin/realm",
    "sssctl": "/usr/sbin/sssctl",
    "cryptsetup": "/usr/sbin/cryptsetup",
    "clevis": "/usr/bin/clevis",
    "loginctl": "/usr/bin/loginctl",
}
ALLOWED_PATHS = frozenset(EXECUTABLES.values())
STATUS_FD_TOKEN = "@STATUS_FD@"
KEY_FD_TOKEN = "@KEY_FD@"
# Commands that may receive key material (disk.py), as program and the arguments they start with; only
# `cryptsetup luksAddKey` also takes a second key through a pipe (the new key).
KEYED = (
    ("cryptsetup", ("open", "--test-passphrase")),
    ("cryptsetup", ("luksAddKey",)),
    ("cryptsetup", ("luksKillSlot",)),
    ("cryptsetup", ("token", "import")),
    ("clevis", ("luks", "bind")),
)
MAX_KEY = 4096

# The only environment children see (pkexec has already cleared the caller's).
SAFE_ENV = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "LC_ALL": "C.UTF-8",
    "LANG": "C.UTF-8",
    "DEBIAN_FRONTEND": "noninteractive",
    "APT_LISTCHANGES_FRONTEND": "none",
    "HOME": "/root",
}
MAX_OUTPUT = 8 * 1024 * 1024
TAIL_LINES = 40
SIGNAL_STEPS = ((signal.SIGINT, 10.0), (signal.SIGTERM, 10.0), (signal.SIGKILL, 10.0))


@dataclass(frozen=True)
class Completed:
    code: int
    stdout: str
    stderr: str


@dataclass
class Streamed:
    code: int | None
    cancelled: bool = False
    timed_out: bool = False
    tail: list[str] = field(default_factory=list)

    @property
    def detail(self) -> str:
        return "\n".join(self.tail[-15:])


def argv(name: str, *args: str) -> list[str]:
    """[absolute path of name, *args] after checking each argument is a plain single string."""
    path = EXECUTABLES.get(name)
    if path is None:
        raise ValueError(f"{name!r} is not an allowed program")
    for arg in args:
        if not isinstance(arg, str) or not arg or "\0" in arg or "\n" in arg or len(arg) > 4096:
            raise ValueError(f"invalid argument for {name}: {arg!r}")
    return [path, *args]


def _check(command: list[str]) -> None:
    if not isinstance(command, list) or not command or not all(isinstance(a, str) for a in command):
        raise ValueError("a command is a non-empty list of strings")
    if command[0] not in ALLOWED_PATHS:
        raise ValueError(f"{command[0]!r} is not an allowed program")


def _keyed(command: list[str]) -> bool:
    """Whether a command is one of the disk encryption commands of KEYED."""
    for name, prefix in KEYED:
        if command[:1] == [EXECUTABLES[name]] and tuple(command[1:1 + len(prefix)]) == prefix:
            return True
    return False


def _key_material(value: object) -> bytes:
    if not isinstance(value, bytes) or not value or len(value) > MAX_KEY or b"\n" in value or b"\0" in value:
        raise ValueError("key material is one non-empty line of at most 4096 bytes")
    return value


def _stdin(command: list[str], secret: bytes | None) -> dict:
    """The child's standard input: /dev/null; the secret through a pipe for `realm join`; key material for KEYED."""
    if secret is None:
        return {"stdin": subprocess.DEVNULL}
    if _keyed(command):
        return {"input": _key_material(secret)}
    if command[:2] != [EXECUTABLES["realm"], "join"]:
        raise ValueError("only realm join receives a secret on its standard input")
    if not isinstance(secret, bytes) or not secret or b"\n" in secret or b"\0" in secret:
        raise ValueError("a secret is one non-empty line")
    return {"input": secret + b"\n"}


def _key_pipes(command: list[str], keys: tuple) -> tuple[list[str], list[int], list[int]]:
    """(command with KEY_FD_TOKEN replaced by /dev/fd/N, read ends to pass, all descriptors to close).

    Only `cryptsetup luksAddKey` takes keys this way, one per KEY_FD_TOKEN argument. Each key is written
    into its own pipe before the child starts (a key is far smaller than a pipe's buffer) and the write
    end is closed, so the child reads the key and then the end of the input.
    """
    tokens = sum(arg == KEY_FD_TOKEN for arg in command)
    if not keys:
        if tokens:
            raise ValueError("a key descriptor placeholder without a key")
        return command, [], []
    if command[:2] != [EXECUTABLES["cryptsetup"], "luksAddKey"] or tokens != len(keys):
        raise ValueError("only cryptsetup luksAddKey receives keys through descriptors, one per placeholder")
    material = [_key_material(k) for k in keys]
    readers: list[int] = []
    out = list(command)
    try:
        for value in material:
            read_end, write_end = os.pipe()
            readers.append(read_end)
            try:
                os.write(write_end, value)
            finally:
                os.close(write_end)
            out[out.index(KEY_FD_TOKEN)] = f"/dev/fd/{read_end}"
    except BaseException:
        for fd in readers:
            os.close(fd)
        raise
    return out, readers, readers


def _split_lines(buffer: bytes) -> tuple[list[str], bytes]:
    """Complete lines (\\n or \\r terminated: progress bars use \\r) and the unfinished rest."""
    lines = []
    start = 0
    for index, byte in enumerate(buffer):
        if byte in (10, 13):
            if index > start:
                lines.append(buffer[start:index].decode("utf-8", errors="replace"))
            start = index + 1
    return lines, buffer[start:]


class Runner:
    def available(self, path: str) -> bool:
        return path in ALLOWED_PATHS and os.access(path, os.X_OK)

    def run(self, command: list[str], timeout: float = 60.0, *, secret: bytes | None = None,
            keys: tuple = ()) -> Completed:
        _check(command)
        if not timeout or timeout <= 0:
            raise ValueError("every command needs a timeout")
        stdin = _stdin(command, secret)
        command, pass_fds, opened = _key_pipes(command, tuple(keys))
        try:
            proc = subprocess.run(command, capture_output=True, timeout=timeout,
                                  env=dict(SAFE_ENV), check=False, close_fds=True, pass_fds=tuple(pass_fds), **stdin)
        except subprocess.TimeoutExpired:
            return Completed(124, "", f"{os.path.basename(command[0])} did not finish within {int(timeout)} seconds")
        except OSError as exc:
            return Completed(127, "", f"{os.path.basename(command[0])} could not be started ({exc.strerror or exc})")
        finally:
            for fd in opened:
                os.close(fd)
        return Completed(proc.returncode, proc.stdout[:MAX_OUTPUT].decode("utf-8", errors="replace"),
                         proc.stderr[:MAX_OUTPUT].decode("utf-8", errors="replace"))

    def stream(self, command: list[str], *, timeout: float, on_line=None, on_status=None, poll=None) -> Streamed:
        _check(command)
        if not timeout or timeout <= 0:
            raise ValueError("every command needs a timeout")
        status_r = status_w = None
        pass_fds: tuple[int, ...] = ()
        if on_status is not None:
            status_r, status_w = os.pipe()
            command = [arg.replace(STATUS_FD_TOKEN, str(status_w)) for arg in command]
            pass_fds = (status_w,)
        elif any(STATUS_FD_TOKEN in arg for arg in command):
            raise ValueError("a Status-Fd placeholder needs an on_status callback")
        tail: deque[str] = deque(maxlen=TAIL_LINES)
        try:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, env=dict(SAFE_ENV), close_fds=True,
                                    pass_fds=pass_fds, start_new_session=True)
        except OSError as exc:
            for fd in (status_r, status_w):
                if fd is not None:
                    os.close(fd)
            return Streamed(127, tail=[f"{os.path.basename(command[0])} could not be started ({exc.strerror or exc})"])
        if status_w is not None:
            os.close(status_w)
        selector = selectors.DefaultSelector()
        handlers = {proc.stdout.fileno(): on_line}
        selector.register(proc.stdout.fileno(), selectors.EVENT_READ)
        if status_r is not None:
            handlers[status_r] = on_status
            selector.register(status_r, selectors.EVENT_READ)
        buffers = {fd: b"" for fd in handlers}
        deadline = time.monotonic() + timeout
        result = Streamed(None)
        stopping = None          # (step index, time of the last signal)

        def deliver(fd: int, lines: list[str]) -> None:
            for line in lines:
                if fd == proc.stdout.fileno():
                    tail.append(line)
                handler = handlers[fd]
                if handler is not None:
                    handler(line)

        try:
            while selector.get_map():
                for key, _ in selector.select(timeout=0.2):
                    fd = key.fd
                    try:
                        data = os.read(fd, 65536)
                    except OSError:
                        data = b""
                    if not data:
                        selector.unregister(fd)
                        if buffers[fd]:
                            deliver(fd, [buffers[fd].decode("utf-8", errors="replace")])
                            buffers[fd] = b""
                        continue
                    lines, buffers[fd] = _split_lines(buffers[fd] + data)
                    deliver(fd, lines)
                now = time.monotonic()
                if stopping is None:
                    if poll is not None and poll():
                        result.cancelled = True
                        stopping = self._signal(proc, 0)
                    elif now > deadline:
                        result.timed_out = True
                        stopping = self._signal(proc, 0)
                elif now - stopping[1] > SIGNAL_STEPS[stopping[0]][1] and stopping[0] + 1 < len(SIGNAL_STEPS):
                    stopping = self._signal(proc, stopping[0] + 1)
            result.code = proc.wait(timeout=max(1.0, SIGNAL_STEPS[-1][1]))
        except subprocess.TimeoutExpired:
            self._signal(proc, len(SIGNAL_STEPS) - 1)
            result.code = proc.wait()
        finally:
            selector.close()
            proc.stdout.close()
            if status_r is not None:
                os.close(status_r)
        result.tail = list(tail)
        return result

    @staticmethod
    def _signal(proc: subprocess.Popen, step: int) -> tuple[int, float]:
        try:
            os.killpg(proc.pid, SIGNAL_STEPS[step][0])
        except (ProcessLookupError, PermissionError):
            pass
        return step, time.monotonic()
