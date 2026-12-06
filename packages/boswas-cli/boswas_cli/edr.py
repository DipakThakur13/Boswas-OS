"""Endpoint detection and response (EDR): is the required agent installed and running?

Which agent is required comes from the signed Control Plane policy
(security.required_edr, written by the device agent to
/var/lib/boswas/agent/managed-security.conf) or, on a device without one,
from /etc/boswas/edr.conf. Both hold REQUIRED_EDR="<name>": one of the
known agents below or the name of any systemd service. Empty: none required.

  PASS     the required agent's service is installed and active
  FAIL     required, but not installed or not running (the device is
           NON_COMPLIANT: the SOC sees it in the Control Plane)
  INFO     none required (unscored); a known agent that runs is named
  UNKNOWN  systemd is not running, so service state cannot be read

The check reads unit files and asks systemd for the service state; it never
talks to the EDR product itself.
"""

from __future__ import annotations

import os
import re
import stat

from . import system

MANAGED = "/var/lib/boswas/agent/managed-security.conf"
LOCAL = "/etc/boswas/edr.conf"
UNIT_DIRS = ("/etc/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@_.-]{0,63}$")

# name -> (service, product)
KNOWN = {
    "mdatp": ("mdatp.service", "Microsoft Defender for Endpoint"),
    "wazuh-agent": ("wazuh-agent.service", "Wazuh agent"),
    "falcon-sensor": ("falcon-sensor.service", "CrowdStrike Falcon sensor"),
}


def _trusted(path: str) -> bool:
    """A root-owned regular file that nobody else may write (a test root may own it too)."""
    try:
        st = system.sysroot_path(path).lstat()
    except OSError:
        return False
    owners = {0} | ({os.geteuid()} if "BOSWAS_SYSROOT" in os.environ else set())
    return stat.S_ISREG(st.st_mode) and st.st_uid in owners and not st.st_mode & 0o022


def required() -> tuple[str | None, str]:
    """(required agent or None, where the requirement comes from)."""
    if system.sysroot_path(MANAGED).exists():
        if not _trusted(MANAGED):
            return "invalid", f"{MANAGED} (not a root-owned file only root may write)"
        return system.load_env(MANAGED).get("REQUIRED_EDR") or None, "Control Plane policy"
    return system.load_env(LOCAL).get("REQUIRED_EDR") or None, LOCAL


def service_of(name: str) -> tuple[str, str]:
    if name in KNOWN:
        return KNOWN[name]
    service = name if name.endswith(".service") else f"{name}.service"
    return service, service


def installed(service: str) -> bool:
    return any(system.sysroot_path(f"{d}/{service}").exists() for d in UNIT_DIRS)


def check():
    from .checks import FAIL, INFO, PASS, UNKNOWN, Check
    cid, title = "edr", "Endpoint detection and response"
    name, source = required()
    if name is not None and not NAME_RE.fullmatch(name):
        return Check(cid, "security", title, FAIL, f"invalid REQUIRED_EDR in {source}")
    if name is None:
        running = [product for svc, product in KNOWN.values()
                   if installed(svc) and system.unit_active(svc) == "active"]
        detail = "no EDR agent required by policy"
        detail += f"; {', '.join(running)} running" if running else ""
        return Check(cid, "security", title, INFO, detail, scored=False)
    service, product = service_of(name)
    if not installed(service):
        return Check(cid, "security", title, FAIL, f"{product} is required ({source}) but {service} is not installed")
    state = system.unit_active(service)
    if state == "active":
        return Check(cid, "security", title, PASS, f"{product} running ({service}; required by {source})")
    if state == "unknown":
        return Check(cid, "security", title, UNKNOWN, f"{product} installed; systemd not running")
    return Check(cid, "security", title, FAIL, f"{product} is required ({source}) but {service} is {state}")
