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
* it runs with standard input from /dev/null, the fixed environment below, in /, in a process group of its
  own, for at most 30 minutes; its output is kept to 256 KiB each.

Every run is a line of /var/log/boswas/sysops.log (operation agent-root, the command, the exit code), as every
boswas-sysops operation is. The result is one JSON object on standard output: exit, stdout, stderr,
truncated, seconds.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time

from . import audit

POLICY_FILE = "/etc/boswas/agents.conf"
SEARCH_PATH = ("/usr/sbin", "/usr/bin", "/sbin", "/bin")
ENVIRONMENT = {"PATH": ":".join(SEARCH_PATH), "LANG": "C.UTF-8", "HOME": "/root", "TERM": "dumb",
               "DEBIAN_FRONTEND": "noninteractive"}
MAX_ARGS, MAX_ARG = 64, 4096
OUTPUT_MAX = 256 * 1024
TIMEOUT = 30 * 60
EXIT_USAGE, EXIT_DENIED, EXIT_NOT_ROOT = 64, 77, 77
_LINE = re.compile(r'^\s*([A-Z_]+)\s*=\s*"?([A-Za-z]*)"?\s*(#.*)?$')


def policy_allows(path: str = POLICY_FILE) -> bool:
    """AGENTS and ROOT_COMMANDS are both "allow"; a missing file allows (as shipped), an unreadable one does not."""
    values = {"AGENTS": "allow", "ROOT_COMMANDS": "allow"}
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read(64 * 1024)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    for line in text.splitlines():
        match = _LINE.match(line)
        if match and match.group(1) in values:
            values[match.group(1)] = match.group(2).lower()
    return values["AGENTS"] == "allow" and values["ROOT_COMMANDS"] == "allow"


def resolve(program: str, exists=os.access) -> str | None:
    """An absolute path to run: `program` itself when absolute, else found in SEARCH_PATH; None otherwise."""
    if "/" in program:
        path = os.path.normpath(program)
        return path if os.path.isabs(program) and exists(path, os.X_OK) else None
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


def run(argv: list[str], timeout: float = TIMEOUT) -> dict:
    started = time.monotonic()
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd="/", env=dict(ENVIRONMENT), start_new_session=True, close_fds=True)
    try:
        out, err = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
        code = 124
    truncated = len(out) > OUTPUT_MAX or len(err) > OUTPUT_MAX
    return {"exit": code, "stdout": out[-OUTPUT_MAX:].decode("utf-8", "replace"),
            "stderr": err[-OUTPUT_MAX:].decode("utf-8", "replace"), "truncated": truncated,
            "seconds": round(time.monotonic() - started, 2)}


def main(argv: list[str] | None = None, *, euid: int | None = None, environ=None, stdout=None,
         policy_path: str = POLICY_FILE, root=lambda path: path, runner=run, exists=os.access) -> int:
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
    result = runner([program, *argv[1:]])
    audit.record(root, uid, "agent-root", argv, f"EXIT_{result['exit']}")
    stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    return 0
