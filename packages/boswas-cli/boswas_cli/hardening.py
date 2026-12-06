"""Hardening checks of the Boswas benchmark (docs/security/benchmark.md).

Each check reads configuration and kernel state only; none changes anything,
and none needs a network. The CIS Debian Linux Benchmark sections they map
to are listed in the benchmark document.

  kernel-hardening  the kernel parameters of the baseline (sysctl) are in effect
  password-policy   pam_pwquality: minimum length 12, two classes, root included
  ssh-hardening     if an SSH server is installed: no root or password logins
  core-dumps        no core dumps of set-user-ID programs
  time-sync         a time synchronisation service runs
  wine-direct       direct starts of the Wine loaders, outside the boswas-winapp sandbox, are
                    denied (against casual use; not a boundary: see the check's text)
"""

from __future__ import annotations

import glob
from pathlib import Path

from . import system

BASELINE_SYSCTL = "/usr/lib/sysctl.d/60-boswas-hardening.conf"
# The baseline's values (security/hardening/sysctl.d), for systems where the
# file is not installed. fs.suid_dumpable is the core-dumps check.
DEFAULT_SYSCTL = {
    "kernel.kptr_restrict": "2", "kernel.dmesg_restrict": "1", "kernel.unprivileged_bpf_disabled": "1",
    "net.core.bpf_jit_harden": "2", "kernel.yama.ptrace_scope": "1", "kernel.kexec_load_disabled": "1",
    "kernel.perf_event_paranoid": "3", "kernel.sysrq": "176", "fs.protected_hardlinks": "1",
    "fs.protected_symlinks": "1", "fs.protected_fifos": "2", "fs.protected_regular": "2",
    "dev.tty.ldisc_autoload": "0", "net.ipv4.conf.all.accept_redirects": "0",
    "net.ipv4.conf.default.accept_redirects": "0", "net.ipv4.conf.all.secure_redirects": "0",
    "net.ipv4.conf.default.secure_redirects": "0", "net.ipv6.conf.all.accept_redirects": "0",
    "net.ipv6.conf.default.accept_redirects": "0", "net.ipv4.conf.all.send_redirects": "0",
    "net.ipv4.conf.default.send_redirects": "0", "net.ipv4.conf.all.accept_source_route": "0",
    "net.ipv6.conf.all.accept_source_route": "0", "net.ipv4.tcp_syncookies": "1",
    "net.ipv4.icmp_echo_ignore_broadcasts": "1",
}
PWQUALITY = "/etc/security/pwquality.conf"
PWQUALITY_DIR = "/etc/security/pwquality.conf.d"
PAM_COMMON_STACK = "/etc/pam.d/common-password"
SSHD = "/usr/sbin/sshd"
SSHD_CONFIG = "/etc/ssh/sshd_config"
# OpenSSH's own defaults (sshd_config(5)) for what the baseline sets.
SSHD_DEFAULTS = {"permitrootlogin": "prohibit-password", "passwordauthentication": "yes",
                 "permitemptypasswords": "no", "kbdinteractiveauthentication": "yes", "x11forwarding": "no",
                 "maxauthtries": "6"}
TIME_SERVICES = ("systemd-timesyncd.service", "chrony.service", "ntpsec.service", "ntp.service", "openntpd.service")
WINE_LOADER = "/usr/lib/wine/wine64"
WINE_DIRECT_PROFILE = "boswas-wine-direct"
# The sandbox's runner path (boswas-compat paths.RUNNER): the boswas-winapp profile attaches there, so it must
# exist only inside the sandbox. Nothing creates it on the host; only root could.
WINAPP_RUNNER_SANDBOX_DIR = "/run/boswas-winapp"
COMPAT_POLICIES = ("/var/lib/boswas/compat/policy.conf", "/etc/boswas/compat/policy.conf")
APPARMOR_PROFILES = "/sys/kernel/security/apparmor/profiles"


def _check(*args, **kwargs):
    from .checks import Check
    return Check(*args, **kwargs)


# --- kernel parameters -------------------------------------------------------------------

def baseline_sysctl() -> dict[str, str]:
    text = system.read_text(BASELINE_SYSCTL)
    if not text:
        return dict(DEFAULT_SYSCTL)
    wanted = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        key, sep, value = line.partition("=")
        if sep and key.strip() and key.strip() != "fs.suid_dumpable":
            wanted[key.strip().lstrip("-")] = " ".join(value.split())
    return wanted


def kernel_hardening():
    from .checks import PASS, UNKNOWN, WARN
    cid, title = "kernel-hardening", "Kernel hardening"
    wanted = baseline_sysctl()
    wrong, unread = [], 0
    for key, value in sorted(wanted.items()):
        actual = system.read_text("/proc/sys/" + key.replace(".", "/"))
        if actual is None:
            unread += 1
            continue
        if " ".join(actual.split()) != value:
            wrong.append(f"{key}={actual} (baseline {value})")
    if unread == len(wanted):
        return _check(cid, "security", title, UNKNOWN, "kernel parameters not readable")
    if wrong:
        return _check(cid, "security", title, WARN, f"{len(wrong)} of {len(wanted)} differ: " + "; ".join(wrong[:4]))
    return _check(cid, "security", title, PASS, f"{len(wanted) - unread} baseline kernel parameters in effect")


# --- passwords ---------------------------------------------------------------------------

def _glob(pattern: str) -> list[str]:
    """Absolute paths (as seen on the device) matching pattern, sorted."""
    root = system.sysroot()
    return sorted("/" + str(Path(found).relative_to(root)) for found in glob.glob(str(system.sysroot_path(pattern))))


def pwquality_settings() -> dict[str, str] | None:
    files = [PWQUALITY] + _glob(f"{PWQUALITY_DIR}/*.conf")
    settings: dict[str, str] = {}
    found = False
    for path in files:
        text = system.read_text(path)
        if text is None:
            continue
        found = True
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            key, sep, value = line.partition("=")
            settings[key.strip().lower()] = value.strip() if sep else "yes"
    return settings if found else None


def password_policy():
    from .checks import PASS, WARN
    cid, title = "password-policy", "Password policy"
    settings = pwquality_settings()
    if settings is None:
        return _check(cid, "security", title, WARN, "libpwquality is not configured (no pwquality.conf)")

    def number(key, default):
        try:
            return int(settings.get(key, default))
        except ValueError:
            return default
    problems = []
    if number("minlen", 8) < 12:
        problems.append(f"minimum length {number('minlen', 8)} (baseline 12)")
    if number("minclass", 0) < 2:
        problems.append(f"{number('minclass', 0)} character classes required (baseline 2)")
    if "enforce_for_root" not in settings:
        problems.append("not enforced for root")
    pam = system.read_text(PAM_COMMON_STACK) or ""
    if not any("pam_pwquality.so" in line.split("#", 1)[0] for line in pam.splitlines()):
        problems.append("pam_pwquality is not in common-password")
    if problems:
        return _check(cid, "security", title, WARN, "; ".join(problems))
    return _check(cid, "security", title, PASS,
                  f"at least {number('minlen', 8)} characters, {number('minclass', 0)} classes, enforced for root")


# --- SSH server ----------------------------------------------------------------------------

def sshd_settings() -> dict[str, str]:
    """Effective values of the baseline's keywords: the first value wins, Include expanded, up to Match."""
    values: dict[str, str] = {}
    seen: set[str] = set()

    def read(path: str, depth: int = 0) -> bool:
        if depth > 4 or path in seen:
            return True
        seen.add(path)
        for raw in (system.read_text(path) or "").splitlines():
            parts = raw.split("#", 1)[0].split(None, 1)
            if not parts:
                continue
            key = parts[0].lower()
            value = parts[1].strip() if len(parts) > 1 else ""
            if key == "match":
                return False
            if key == "include":
                for pattern in value.split():
                    for found in _glob(pattern if pattern.startswith("/") else f"/etc/ssh/{pattern}"):
                        if not read(found, depth + 1):
                            return False
                continue
            values.setdefault(key, value.split()[0].lower() if value else "")
        return True
    read(SSHD_CONFIG)
    return {k: values.get(k, default) for k, default in SSHD_DEFAULTS.items()}


def ssh_hardening():
    from .checks import FAIL, PASS, WARN
    cid, title = "ssh-hardening", "SSH server configuration"
    if not system.sysroot_path(SSHD).exists():
        return _check(cid, "security", title, PASS, "no SSH server installed")
    s = sshd_settings()
    bad = [f"{k}={s[k]}" for k in ("permitrootlogin", "passwordauthentication", "permitemptypasswords")
           if s[k] == "yes"]
    if bad:
        return _check(cid, "security", title, FAIL, "allows " + ", ".join(bad))
    weak = []
    if s["permitrootlogin"] != "no":
        weak.append(f"PermitRootLogin {s['permitrootlogin']}")
    if s["kbdinteractiveauthentication"] == "yes":
        weak.append("KbdInteractiveAuthentication yes")
    if s["x11forwarding"] == "yes":
        weak.append("X11Forwarding yes")
    if not s["maxauthtries"].isdigit() or int(s["maxauthtries"]) > 4:
        weak.append(f"MaxAuthTries {s['maxauthtries']}")
    if weak:
        return _check(cid, "security", title, WARN, "; ".join(weak))
    return _check(cid, "security", title, PASS, "keys only: no root login, no passwords, at most "
                                                f"{s['maxauthtries']} tries")


# --- core dumps, time --------------------------------------------------------------------------

def core_dumps():
    from .checks import PASS, UNKNOWN, WARN
    cid, title = "core-dumps", "Core dumps"
    value = system.read_text("/proc/sys/fs/suid_dumpable")
    if value is None:
        return _check(cid, "security", title, UNKNOWN, "fs.suid_dumpable not readable")
    if value.strip() == "0":
        return _check(cid, "security", title, PASS, "no core dumps of set-user-ID programs (fs.suid_dumpable=0)")
    return _check(cid, "security", title, WARN, f"set-user-ID programs may dump core (fs.suid_dumpable={value})")


def time_sync():
    from .checks import PASS, UNKNOWN, WARN
    cid, title = "time-sync", "Time synchronisation"
    if not system.systemd_running():
        return _check(cid, "security", title, UNKNOWN, "systemd not running")
    for unit in TIME_SERVICES:
        if system.unit_active(unit) == "active":
            return _check(cid, "security", title, PASS, f"{unit} active")
    return _check(cid, "security", title, WARN, "no time synchronisation service is active (certificates and logs "
                                                "depend on the clock)")


# --- direct Wine -------------------------------------------------------------------------------

def direct_wine_allowed() -> bool:
    for path in COMPAT_POLICIES:
        if system.sysroot_path(path).is_file():
            return system.load_env(path).get("DIRECT_WINE", "deny").strip().lower() == "allow"
    return False


# What PASS means, and what it does not (security review, round 8): AppArmor attaches by the path executed.
WINE_DIRECT_GUARDS = ("denied: the Wine loaders started directly (wine, a script, the runner outside its sandbox) "
                      "stop at once. This stops casual use, not a determined user: Wine started through the "
                      "dynamic loader (ld.so), in a user namespace, or from a copy is not blocked")


def wine_direct():
    from .checks import INFO, PASS, UNKNOWN, WARN
    cid, title = "wine-direct", "Wine outside the sandbox"
    if not system.sysroot_path(WINE_LOADER).exists():
        return _check(cid, "security", title, INFO, "Wine is not installed", scored=False)
    if direct_wine_allowed():
        return _check(cid, "security", title, WARN, "allowed by policy (DIRECT_WINE=allow): Wine runs unconfined "
                                                    "when started directly")
    if not system.is_root():
        return _check(cid, "security", title, UNKNOWN, "run as root to check", scored=False)
    profiles = system.read_text(APPARMOR_PROFILES)
    for line in (profiles or "").splitlines():
        name, _, mode = line.strip().rpartition(" ")
        if name == WINE_DIRECT_PROFILE:
            mode = mode.strip("()")
            if mode == "enforce":
                if system.sysroot_path(WINAPP_RUNNER_SANDBOX_DIR).exists():
                    return _check(cid, "security", title, WARN, f"{WINAPP_RUNNER_SANDBOX_DIR} exists outside the "
                                                                "sandbox: a program started from there runs Wine "
                                                                "confined by boswas-winapp, not denied")
                return _check(cid, "security", title, PASS, WINE_DIRECT_GUARDS)
            return _check(cid, "security", title, WARN, f"boswas-wine-direct profile in {mode} mode (not enforcing)")
    if system.is_live_session():
        return _check(cid, "security", title, INFO, "live session: AppArmor profiles are not loaded on live media",
                      scored=False)
    return _check(cid, "security", title, WARN, "boswas-wine-direct profile not loaded: Wine started directly "
                                                "runs unconfined (systemctl start boswas-wine-policy.service)")
