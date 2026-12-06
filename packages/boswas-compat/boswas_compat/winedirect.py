"""Direct Wine: keep the boswas-wine-direct AppArmor profile loaded or not, by policy.

Run as root by boswas-wine-policy.service (/usr/lib/boswas/compat/boswas-wine-policy):
at boot after apparmor.service and before anyone can log in, when
boswas-compat is installed or upgraded, and when the device agent applied a
signed policy. The profile is not in /etc/apparmor.d: this program is the
only thing that loads it, so removing boswas-compat (prerm unloads it) leaves
no denial behind.

  DIRECT_WINE="deny"  (default, also for a missing or invalid value)
      the profile is loaded (replaced), so the Wine loaders cannot be started
      outside the boswas-winapp sandbox;
  DIRECT_WINE="allow"
      the profile is unloaded: an administrator's opt-out, by policy.

The policy is read exactly as boswas-winapp reads it (the managed policy of
the Control Plane when present, else /etc/boswas/compat/policy.conf).
apparmor_parser is the only program run, with a fixed argument list.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass

from . import paths
from .policy import Policy

APPARMOR_PARSER = "/usr/sbin/apparmor_parser"
ENABLED = "/sys/module/apparmor/parameters/enabled"
PROFILES = "/sys/kernel/security/apparmor/profiles"


@dataclass(frozen=True)
class State:
    allowed: bool                  # DIRECT_WINE="allow"
    apparmor: bool                 # AppArmor enabled in the kernel
    loaded: str | None             # mode of the loaded profile ("enforce", "complain", ...) or None
    profile_file: bool             # /etc/apparmor.d/boswas-wine-direct exists


def read_state() -> State:
    policy = Policy.load()
    try:
        enabled = paths.system_path(ENABLED).read_text().strip() == "Y"
    except OSError:
        enabled = False
    loaded = None
    try:
        for line in paths.system_path(PROFILES).read_text().splitlines():
            name, _, mode = line.rpartition(" ")
            if name == paths.WINE_DIRECT_PROFILE:
                loaded = mode.strip("()") or "unknown"
    except OSError:
        pass
    return State(policy.direct_wine, enabled, loaded, paths.system_path(paths.WINE_DIRECT_PROFILE_FILE).is_file())


def action(state: State) -> str:
    """'load', 'unload' or 'none'."""
    if not state.apparmor or not state.profile_file:
        return "none"
    if state.allowed:
        return "unload" if state.loaded else "none"
    return "load"                  # replace as well: the file may have changed


def argv(what: str) -> list[str]:
    profile = paths.WINE_DIRECT_PROFILE_FILE
    if what == "load":
        return [APPARMOR_PARSER, "--replace", "--skip-cache", profile]
    if what == "unload":
        return [APPARMOR_PARSER, "--remove", profile]
    raise ValueError(what)


def main(argv_in: list[str] | None = None, *, run=subprocess.run) -> int:
    args = sys.argv[1:] if argv_in is None else argv_in
    state = read_state()
    what = action(state)
    if args == ["--check"]:
        print(f"DIRECT_WINE={'allow' if state.allowed else 'deny'} apparmor={'yes' if state.apparmor else 'no'} "
              f"profile={state.loaded or 'not loaded'} action={what}")
        return 0
    if args:
        sys.stderr.write("usage: boswas-wine-policy [--check]\n")
        return 2
    if os.geteuid() != 0:
        sys.stderr.write("boswas-wine-policy: must run as root (boswas-wine-policy.service)\n")
        return 4
    if what == "none":
        reason = ("AppArmor is not enabled" if not state.apparmor else
                  f"{paths.WINE_DIRECT_PROFILE_FILE} is missing" if not state.profile_file else
                  "direct Wine is allowed by policy and the profile is not loaded")
        print(f"boswas-wine-policy: nothing to do ({reason})")
        return 0
    try:
        proc = run(argv(what), capture_output=True, text=True, timeout=120, check=False,
                   env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"boswas-wine-policy: apparmor_parser could not run: {type(exc).__name__}\n")
        return 1
    if proc.returncode != 0:
        sys.stderr.write(f"boswas-wine-policy: apparmor_parser failed: {(proc.stderr or '').strip()[-300:]}\n")
        return 1
    if what == "load":
        print("boswas-wine-policy: direct Wine is denied (boswas-wine-direct profile loaded); Windows programs "
              "run through boswas-winapp")
    else:
        print("boswas-wine-policy: direct Wine is allowed by policy (DIRECT_WINE=allow; profile unloaded)")
    return 0
