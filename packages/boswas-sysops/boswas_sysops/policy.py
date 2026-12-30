"""Boswas policy: excluded and protected packages, and /etc/boswas/apps.conf.

EXCLUDED: never installed through boswas-sysops. The same list the image
build pins to -1 (config/live-build/config/archives/boswas-exclude.pref.chroot);
those pins exist only while the image is built, so the helper enforces the
decision on installed devices.

PROTECTED: never removed through boswas-sysops, directly or as a side effect
of another change (the Boswas components, the kernel and boot chain, the
desktop core, the security baseline, the package manager), plus every
package dpkg marks Essential or Priority required.
"""

from __future__ import annotations

import fnmatch

from . import conffile
from .protocol import SysopsError

APPS_CONF = "/etc/boswas/apps.conf"

EXCLUDED = frozenset({
    "kdeconnect",
    "plasma-discover", "plasma-discover-common", "plasma-discover-backend-fwupd",
    "plasma-discover-backend-flatpak", "packagekit", "packagekit-tools",
    "libpam-fprintd", "fprintd",
    "plasma-welcome",
    "openssh-server",
    "cups-browsed",
    # Recommended by chromium-common: a second printer administration program with a
    # root udev hook, and a second notification server.
    "system-config-printer", "system-config-printer-udev", "system-config-printer-common",
    "notification-daemon",
    # Everything in trixie that provides notification-daemon (plasma-workspace is listed below).
    "xfce4-notifyd", "dunst", "mako-notifier", "lxqt-notificationd", "mate-notification-daemon", "notify-osd",
    "awesome", "cinnamon", "gnome-flashback", "gnome-shell", "lomiri", "phosh", "python3-jarabe",
    # Replaced by the native Boswas desktop (boswas-desktop) and the Boswas
    # boot screen (boswas-bootsplash); never installed beside them.
    "plasma-workspace", "plasma-desktop", "kde-plasma-desktop", "kwin-wayland", "kwin-x11", "sddm",
    "systemsettings",
    "plymouth", "plymouth-themes", "plymouth-label",
    # Recommended by fcitx5 (ADR-0103). The input method is started by the compositor for a person who turned
    # it on, and reaches programs through the compositor, which keeps password fields and the locked session
    # from it. Its modules for the toolkits are a second way into every GTK and Qt program that the compositor
    # does not see; its own configuration program is a second place to set it up beside Settings; Debian's
    # input method chooser starts input methods at sign-in, whatever the person's switch says.
    "fcitx5-frontend-all", "fcitx5-frontend-gtk2", "fcitx5-frontend-gtk3", "fcitx5-frontend-gtk4",
    "fcitx5-frontend-qt5", "fcitx5-frontend-qt6", "fcitx5-frontend-fbterm", "fcitx5-frontend-tmux",
    "fcitx5-config-qt", "kde-config-fcitx5", "im-config",
})

PROTECTED_EXACT = frozenset({
    "systemd", "systemd-sysv", "greetd", "network-manager",
    "apparmor", "nftables", "auditd", "lvm2", "sudo", "polkitd", "pkexec", "dbus", "apt", "dpkg",
})
PROTECTED_PATTERNS = ("boswas-*", "linux-image-*", "grub-*", "shim-*", "cryptsetup*")

DEFAULTS = {"LOCAL_DEB": "allow", "FLATPAK_REMOTES": "flathub", "ANDROID_RUNTIME": "allow"}


def excluded(package: str) -> bool:
    return package.split(":", 1)[0] in EXCLUDED


def protected_by_name(package: str) -> bool:
    name = package.split(":", 1)[0]
    return name in PROTECTED_EXACT or any(fnmatch.fnmatchcase(name, p) for p in PROTECTED_PATTERNS)


def apps_conf(root) -> dict[str, str]:
    values = dict(DEFAULTS)
    values.update(conffile.parse(root.read(APPS_CONF, 65536)))
    return values


def require_allowed(root, key: str, what: str) -> None:
    """allow / deny switches; any other value counts as deny (fail closed)."""
    value = apps_conf(root).get(key, "").strip().lower()
    if value != "allow":
        raise SysopsError("NOT_ALLOWED", f"{what} is turned off by the device policy ({key} in {APPS_CONF}).")


def flatpak_remotes(root) -> list[str]:
    return apps_conf(root).get("FLATPAK_REMOTES", "").split()
