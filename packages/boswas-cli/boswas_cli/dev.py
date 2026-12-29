"""`boswas dev`: the developer's and the AI agent's ready-made basics (ADR-0092).

    boswas dev doctor              what is ready for development here, and how to fix what is not
    boswas dev setup [PRESET...]   install a language's tools (only the missing packages), with the administrator's
                                   password, through boswas-sysops' apt-install; no preset: the list
    boswas dev test [--project DIR] [--sandbox] [--no-network] [--dry-run]
                                   find how the project is tested, run it, and say how it went

`--json` (every command) gives agents one document to read instead of a terminal to scrape.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time

from . import agents, sandbox

PKEXEC = "/usr/bin/pkexec"
SYSOPS = "/usr/libexec/boswas/sysops"
VERSION_TIMEOUT = 5.0
TEST_TIMEOUT = 3600.0
OUTPUT_TAIL_LINES = 200
OUTPUT_TAIL_BYTES = 32 * 1024
INOTIFY_WANTED = 524288

# Debian 13 packages, checked against trixie main. Kept apart from Boswas Store's "For developers" collection,
# which offers them one by one; a preset is a language's whole kit.
PRESETS = {
    "c": ("C and C++: GCC, Clang, CMake, pkg-config", ("build-essential", "clang", "cmake", "pkgconf")),
    "python": ("Python: environments, pip and pipx", ("python3-venv", "python3-pip", "pipx")),
    "web": ("JavaScript: Node.js and npm", ("nodejs", "npm")),
    "rust": ("Rust: rustc and cargo (1.85, Debian 13's)", ("rustc", "cargo", "pkgconf")),
    "go": ("Go: the compiler and tools", ("golang-go",)),
    "java": ("Java: OpenJDK", ("default-jdk",)),
    "containers": ("Containers: Podman, as you, without a daemon", ("podman",)),
    "ai": ("Local AI models: the tools boswas ai setup builds llama.cpp with (Vulkan)",
           ("build-essential", "cmake", "git", "glslc", "libvulkan-dev")),
}

# (id, what, command printing its version, preset that brings it)
TOOLS = (
    ("git", "Git", ("git", "--version"), None),
    ("gcc", "C compiler", ("gcc", "--version"), "c"),
    ("python3", "Python", ("python3", "--version"), "python"),
    ("node", "Node.js", ("node", "--version"), "web"),
    ("npm", "npm", ("npm", "--version"), "web"),
    ("cargo", "Rust (cargo)", ("cargo", "--version"), "rust"),
    ("go", "Go", ("go", "version"), "go"),
    ("java", "Java", ("java", "-version"), "java"),
    ("podman", "Podman", ("podman", "--version"), "containers"),
)
AGENT_PROGRAMS = (("claude", "Claude Code"), ("gemini", "Gemini CLI"), ("codex", "Codex"))


def _path(environ) -> str:
    home = environ.get("HOME") or os.path.expanduser("~")
    return os.pathsep.join([environ.get("PATH") or os.defpath, os.path.join(home, ".local", "bin")])


def _version(command: tuple[str, ...], environ) -> str | None:
    """The first line of what `command` prints (stdout or stderr), None when it is not installed or fails."""
    program = shutil.which(command[0], path=_path(environ))
    if program is None:
        return None
    try:
        proc = subprocess.run([program, *command[1:]], capture_output=True, text=True, timeout=VERSION_TIMEOUT,
                              env={**environ, "LC_ALL": "C"}, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = (proc.stdout.strip() or proc.stderr.strip()).splitlines()
    return lines[0][:120] if proc.returncode == 0 and lines else None


def _git_config(key: str, environ) -> str:
    if shutil.which("git", path=_path(environ)) is None:
        return ""
    try:
        proc = subprocess.run(["git", "config", "--global", "--get", key], capture_output=True, text=True,
                              timeout=VERSION_TIMEOUT, env=environ, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip()


def _check(ident: str, ok: bool, detail: str, fix: str = "", *, warn: bool = False) -> dict:
    return {"id": ident, "state": "ok" if ok else ("warn" if warn else "missing"), "detail": detail,
            "fix": "" if ok else fix}


def doctor(environ, *, version=_version, git_config=_git_config, read=None) -> list[dict]:
    """The checks, in the order shown. `version`, `git_config` and `read` are replaced in the tests."""
    read = read or _read
    home = environ.get("HOME") or os.path.expanduser("~")
    checks = []
    for ident, what, command, preset in TOOLS:
        found = version(command, environ)
        fix = f"boswas dev setup {preset}" if preset else "boswas dev setup c   (git comes with it)"
        if ident == "git":
            fix = "Boswas Store > For developers > Git"
        checks.append(_check(ident, found is not None, found or f"{what} is not installed.", fix))
    name, email = git_config("user.name", environ), git_config("user.email", environ)
    checks.append(_check("git-identity", bool(name and email),
                         f"Commits are signed as {name} <{email}>." if name and email
                         else "Git does not know who you are; commits would fail.",
                         'git config --global user.name "Your Name"; git config --global user.email you@example.com',
                         warn=True))
    ssh = os.path.join(home, ".ssh")
    keys = sorted(n for n in _listdir(ssh) if n.endswith(".pub"))
    checks.append(_check("ssh-key", bool(keys), f"SSH keys: {', '.join(keys)}." if keys else "No SSH key.",
                         'ssh-keygen -t ed25519 -C "you@example.com"', warn=True))
    for program, what in AGENT_PROGRAMS:
        found = version((program, "--version"), environ)
        checks.append(_check(f"agent-{program}", found is not None, found or f"{what} is not installed.",
                             "Boswas Store > AI agents", warn=True))
    access = agents.access(environ)
    checks.append(_check("agent-access", access.level != "off",
                         f"AI agents may: {access.level} (boswas agents)." if access.level != "off"
                         else "AI agents get nothing from Boswas OS (off).",
                         "boswas agents read   (or interact, admin; Settings > Privacy & security > AI agents)", warn=True))
    checks.append(_check("sandbox", os.access(sandbox.BWRAP, os.X_OK),
                         "boswas sandbox can run agents shut in with one project."
                         if os.access(sandbox.BWRAP, os.X_OK) else "bubblewrap is not installed.",
                         "Boswas Store: bubblewrap, or boswas dev setup containers", warn=True))
    watches = read("/proc/sys/fs/inotify/max_user_watches")
    count = int(watches) if watches and watches.strip().isdigit() else 0
    checks.append(_check("file-watches", count >= INOTIFY_WANTED,
                         f"{count} files can be watched (editors, dev servers and test watchers).",
                         f"Large projects need {INOTIFY_WANTED}: a file in /etc/sysctl.d with "
                         f"fs.inotify.max_user_watches = {INOTIFY_WANTED}", warn=True))
    return checks


def _listdir(path: str) -> list[str]:
    try:
        return os.listdir(path)
    except OSError:
        return []


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(4096)
    except OSError:
        return None


# --- setup --------------------------------------------------------------------------------------------

def missing_packages(preset_names: list[str], installed=None) -> list[str]:
    unknown = [n for n in preset_names if n not in PRESETS]
    if unknown:
        raise ValueError(f"no preset {unknown[0]!r}; presets: {', '.join(PRESETS)}")
    installed = installed or _installed
    wanted = []
    for name in preset_names:
        for package in PRESETS[name][1]:
            if package not in wanted:
                wanted.append(package)
    return [p for p in wanted if not installed(p)]


def _installed(package: str) -> bool:
    try:
        proc = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status}", package], capture_output=True,
                              text=True, timeout=VERSION_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and proc.stdout.strip() == "installed"


def setup_argv(packages: list[str]) -> list[str]:
    """boswas-sysops' apt-install, through pkexec: the administrator's password, Debian's packages only."""
    return [PKEXEC, SYSOPS, "apt-install", *packages]


# --- test ---------------------------------------------------------------------------------------------

_MAKE_TEST = re.compile(r"^test\s*:", re.M)
_NPM_NO_TEST = "no test specified"


def detect_tests(project: str, which=shutil.which) -> tuple[str, list[str]] | None:
    """(runner, command) for the project, the first that fits; None when nothing says how it is tested."""
    def has(name: str) -> bool:
        return os.path.exists(os.path.join(project, name))

    def text(name: str) -> str:
        try:
            with open(os.path.join(project, name), encoding="utf-8", errors="replace") as handle:
                return handle.read(256 * 1024)
        except OSError:
            return ""

    for name in ("Makefile", "makefile", "GNUmakefile"):
        if _MAKE_TEST.search(text(name)):
            return "make", ["make", "test"]
    for name in ("test.sh", "run-tests.sh", "scripts/test.sh"):
        if os.access(os.path.join(project, name), os.X_OK) and os.path.isfile(os.path.join(project, name)):
            return "script", [f"./{name}"]
    if has("Cargo.toml"):
        return "cargo", ["cargo", "test"] + (["--locked"] if has("Cargo.lock") else [])
    if has("package.json"):
        try:
            script = (json.loads(text("package.json")).get("scripts") or {}).get("test", "")
        except (ValueError, AttributeError):
            script = ""
        if script and _NPM_NO_TEST not in script:
            return "npm", ["npm", "test"]
    if has("go.mod"):
        return "go", ["go", "test", "./..."]
    if has("gradlew"):
        return "gradle", ["./gradlew", "test"]
    if has("pom.xml"):
        return "maven", ["mvn", "-q", "test"]
    pytest_config = has("pytest.ini") or has("tox.ini") or "[tool.pytest" in text("pyproject.toml") \
        or "[tool:pytest]" in text("setup.cfg") or has("conftest.py")
    if pytest_config or (has("pyproject.toml") and which("pytest")):
        return "pytest", ["python3", "-m", "pytest", "-q"]
    if os.path.isdir(os.path.join(project, "tests")) and any(
            n.startswith("test") and n.endswith(".py") for n in _listdir(os.path.join(project, "tests"))):
        return "unittest", ["python3", "-m", "unittest", "discover", "-s", "tests"]
    return None


def tail(text: str) -> str:
    lines = text.splitlines()[-OUTPUT_TAIL_LINES:]
    out = "\n".join(lines)
    return out[-OUTPUT_TAIL_BYTES:]


def run_tests(environ, project: str, command: list[str], *, in_sandbox: bool = False, network: bool = True,
              capture: bool = True, call=subprocess.run) -> dict:
    """Run the tests; a summary (and the output's tail when captured)."""
    argv = sandbox.bwrap_argv(environ, project, command, network=network) if in_sandbox else command
    started = time.monotonic()
    try:
        proc = call(argv, cwd=project, capture_output=capture, text=True, timeout=TEST_TIMEOUT,
                    stdin=subprocess.DEVNULL)
        code, output = proc.returncode, ((proc.stdout or "") + (proc.stderr or "")) if capture else ""
    except FileNotFoundError:
        code, output = 127, f"{command[0]} is not installed; see boswas dev doctor."
    except subprocess.TimeoutExpired:
        code, output = 124, f"The tests did not finish within {int(TEST_TIMEOUT)} seconds."
    return {"project": project, "command": command, "sandbox": in_sandbox, "exit_code": code, "passed": code == 0,
            "seconds": round(time.monotonic() - started, 2), "output_tail": tail(output)}
