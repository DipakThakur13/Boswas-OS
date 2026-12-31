# Package manifest: what Boswas adds and why

The image is built from Debian's `debootstrap` base (priority
required/important) plus the **top-level** packages below. APT resolves their
dependencies and Debian "Recommends". The complete resolved list is written
per build to `build/output/Boswas-OS-v3-alpha-amd64.manifest.txt`, and the
same packages with their licences to the SBOM next to it (about 1,400
packages in the Plasma-based 1.0~alpha3 image; 1,641 in the first image of
the native desktop, `BOS-3.0~alpha1-20261206T190105Z`, Debian 13.8, whose
SBOM has 2,028 components with the Boswas packages and the Rust crates;
ADR-0072).

Source of truth: `config/live-build/config/package-lists/*.list.chroot`.
This page must be updated whenever a list changes.

## Base (`boswas-base.list.chroot`)

| Package | Why |
|---------|-----|
| systemd-timesyncd | Correct time for certificates, logs, audit |
| dbus-user-session | Per-user D-Bus, required by modern desktops |
| locales, console-setup, keyboard-configuration, tzdata | Localisation |
| bash-completion, less, man-db | Usable shell and documentation |
| network-manager | Network management (Wi-Fi, VPN, wired). Used by the shell's quick settings and network state (`boswas-services`, ADR-0035), Control Center and the device agent. `nmtui` and `nmcli` stay available in a terminal |
| ca-certificates, curl, wget | TLS trust store and HTTP clients |
| openssh-client | Outbound SSH for engineers. No server |
| sudo | Explicit, auditable administration |
| git, vim, nano, rsync, unzip, htop | Baseline admin and engineering tools |
| pciutils, usbutils, dmidecode, lshw | Hardware inventory and support (future agent) |
| gnupg | Signature verification |
| python3 | Runtime of the `boswas` CLI |
| cryptsetup, cryptsetup-initramfs, lvm2 | LUKS2 + LVM full-disk encryption, unlocked at boot |
| efibootmgr, mokutil | UEFI boot entries; Secure Boot state and MOK management |
| tpm2-tools | TPM 2.0 inspection; also in the device-encryption list, where clevis uses it to seal the disk key (ADR-0070) |
| fwupd | Firmware updates from LVFS |

## Desktop (`boswas-desktop.list.chroot`)

The desktop itself is Boswas software: the compositor, the shell, the lock
screen and the login screen are the package `boswas-desktop`, the boot
screen is `boswas-bootsplash` and the system applications are
`boswas-apps` (all three in `boswas-components.list.chroot`; ADR-0026 to
ADR-0030, ADR-0033 to ADR-0040). This list holds what they need around
them and the browser. KDE Plasma is not installed, and neither are KDE's
applications any more (see [Replaced by the Boswas
applications](#replaced-by-the-boswas-applications)); they still run as
ordinary Wayland clients when someone installs them.

| Package | Why |
|---------|-----|
| greetd | Login daemon (ADR-0030). `boswas-desktop` points it at `/etc/boswas/greetd.toml` with a systemd drop-in; it runs the Boswas greeter and, as a fallback, its own text login (`agreety`). If greetd fails for good, `boswas-login-fallback.service` starts getty on the first console (ADR-0044) |
| xwayland | The X server for X11 applications (ADR-0034). `boswas-compositor` starts it and manages its windows like any other (`[xwayland] enabled`) |
| xdg-desktop-portal-gtk | Portal back end for file dialogues and settings of Flatpak and other sandboxed applications (`XDG_CURRENT_DESKTOP=Boswas`, `boswas-portals.conf`). It has no screen-capture portal |
| xdg-desktop-portal-wlr | Portal back end for screen sharing and screenshots (browsers, meetings, sandboxed applications). It asks the compositor for pictures through wlr-screencopy; the compositor asks the user first (ADR-0037). Its chooser is the shell (`/etc/xdg/xdg-desktop-portal-wlr/Boswas`: `chooser_type=dmenu`, `boswas-shell --choose-output`), which asks which monitor to share; version 0.7.1 shares whole monitors only (ADR-0066). Not tested in this build environment |
| pipewire-bin, wireplumber | `pw-dump` and `wpctl`: how the shell and Settings read and set sound devices and volumes (`boswas-services`) |
| upower | Battery state for the taskbar, quick settings and Settings |
| power-profiles-daemon | The power modes (power saver, balanced, performance) in quick settings and Settings |
| accountsservice | User accounts in Settings (name, picture, password, adding and removing users), authorised through polkit |
| xdg-user-dirs | Standard user folders (Documents, Pictures, ...), which Files, Photos, the Media Player, the Camera and the shell's screen capture use |
| xdg-utils | `xdg-open` and its companions: how other programs, and the Qt toolkit where there is no portal, open files and web addresses with the default application. The shell opens its own files (a screenshot, Start's folders) itself by the same rules and uses `xdg-open` only when it finds no application (ADR-0054). No package of the image installed it before, so the shell's `xdg-open` did nothing; `boswas-desktop` now depends on it |
| qt6-wayland | Qt 6 platform plugin for Wayland: Control Center, the Compatibility Manager and the KDE applications draw on the compositor directly. The session asks Qt for Wayland first and X11 second (`QT_QPA_PLATFORM=wayland;xcb`) |
| breeze-icon-theme | Fallback for icons the Boswas Prism pack does not draw: the generic icons of other programs and the icons of programs that bring none of their own. A program's own icon in `hicolor` comes before Breeze's drawing of it (ADR-0052). Data only; it is the one KDE package left on the image (ADR-0043) |
| pipewire-audio | Audio stack |
| pavucontrol-qt | Per-application volumes; the shell's quick settings and Settings cover devices and the main volume |
| firefox-esr | Browser on Debian's long-term security-supported channel |
| fonts-hack | Monospace font of Boswas Terminal (also a Recommends of `boswas-apps`); Plasma used to pull it in |
| fonts-inter | Inter, the Boswas UI typeface (ADR-0031, ADR-0033): shell, window titles, lock and login screens and the Boswas Qt applications. Also a build dependency of `boswas-bootsplash`, which embeds the outlines of its glyphs (ADR-0038, ADR-0050) |
| fonts-lato | The fallback for secondary text in Boswas artwork (the brand's lettering is Inter; Orbitron, the display typeface of the earlier brand, is not in Debian and ships in `boswas-branding`) |
| fonts-liberation2 | Metric-compatible with common Windows fonts (documents, Wine) |
| fonts-noto-core | Broad Unicode coverage |
| fonts-noto-color-emoji | Colour emoji: the shell's emoji and symbols panel (Super+., ADR-0058) and the applications. Also a recommendation of `boswas-desktop` and `boswas-apps`; without it the text fonts draw what they can |
| fcitx5, fcitx5-m17n | The input method (ADR-0103): typing languages a keyboard layout alone cannot type. `fcitx5` (Debian 13: 5.1.12-2) is the program the compositor starts for a person who turned it on in Settings > Bluetooth & devices > Keyboard; `fcitx5-m17n` (5.1.3-1) gives it m17n's tables: Hindi, Bengali, Tamil, Telugu, Marathi, Gujarati, Kannada, Malayalam, Punjabi, Odia, Assamese, Urdu, Nepali, Sinhala and some forty more languages, as text tables without dictionaries. They bring along `fcitx5-data` (11 MiB), `fcitx5-modules` (4 MiB), `libfcitx5core7`, `libfcitx5utils2`, `libfcitx5config6`, `m17n-db` (8 MiB: the tables), `libm17n-0`, `libotf1`, `libxcb-imdkit1`, `libxcb-ewmh2`, `libxcb-xinerama0`, `libenchant-2-2` and `libaspell15`: about 30 MiB installed in 15 packages, worked out from Debian 13's package index against what the lists already bring, not yet measured in an image build. What fcitx5 recommends is pinned out (below); with it the same two names would bring 161 MiB in 62 packages, Qt 5 among them. Not on the image for their size: the engines for Chinese, Japanese and Korean (`fcitx5-chinese-addons` about 49 MiB, `fcitx5-mozc` 46 MiB, `fcitx5-hangul` 6 MiB) and the fonts for those scripts (`fonts-noto-cjk`, 89 MiB); Settings lists an engine once it is installed |

### Replaced by the Boswas applications

These were the "core applications" of the list until the Boswas
applications landed (ADR-0040). They are not pinned out, and they run on
the desktop when someone installs them.

| Package | Replaced by (`boswas-apps`) |
|---------|-----------------------------|
| konsole | Boswas Terminal (`boswas-terminal`), which also provides `x-terminal-emulator` |
| dolphin | Boswas Files (`boswas-files`) |
| kwrite | Boswas Text Editor (`boswas-text-editor`) |
| ark | Boswas Archive Manager (`boswas-archive-manager`) |
| okular | Boswas Document Viewer (`boswas-document-viewer`), for PDF only |
| gwenview | Boswas Photos (`boswas-photos`) |
| kcalc | Boswas Calculator (`boswas-calculator`) |

### Removed with the native desktop

These were in the list up to 1.0~alpha3. `polkit-kde-agent-1`, which the
first version of the native desktop added, is gone again: the shell is
the polkit agent (ADR-0035).

| Package | Why removed |
|---------|-------------|
| kde-plasma-desktop | The Plasma metapackage. Replaced by `boswas-desktop`; pinned out |
| kwin-wayland | KDE's compositor. Replaced by `boswas-compositor` (ADR-0026); pinned out |
| sddm, sddm-theme-breeze, kde-config-sddm | Login manager, its theme and its settings module. Replaced by greetd with the Boswas greeter (ADR-0030); `sddm` is pinned out |
| systemsettings | Plasma's settings application. It configures Plasma and KWin, which are gone; pinned out. Control Center is the settings hub |
| kinfocenter | Built on System Settings and the Plasma workspace. Control Center's Hardware and About pages cover it |
| plasma-nm, plasma-pa, bluedevil | Plasma applets and settings modules for network, audio and Bluetooth; they live in the Plasma shell and System Settings. NetworkManager, PipeWire and BlueZ themselves stay. The shell's quick settings take their place (ADR-0035) |
| powerdevil | Plasma's power management service. systemd-logind handles the lid and the power key; idle locking is the compositor's (ADR-0028), which also turns the screens off after a time without input (ADR-0036); the power mode is set in quick settings through `power-profiles-daemon`. Display dimming is open |
| kscreen | Display configuration through KWin's interface, which the new compositor does not have. Monitors are set per connector in the compositor's configuration (ADR-0036) |
| xdg-desktop-portal-kde | Portal back end that needs KWin and the Plasma session. Replaced by `xdg-desktop-portal-gtk` |
| kde-spectacle | Screenshot tool. The shell's screen capture (the Print key) takes its place; other capture tools go through the compositor's consent question (ADR-0037) |
| plasma-systemmonitor | Depends on the Plasma libraries and services. Boswas Task Manager (`boswas-apps`) takes its place; `htop` stays in the base list |

## Work and school accounts (`boswas-identity.list.chroot`)

ADR-0065. Checked against the Debian 13 indices (versions of 2026-12-06).

| Package | Why |
|---------|-----|
| boswas-identity | Built from `packages/boswas-identity`: realmd's settings (`/etc/realmd.conf`), the pam-auth-update profile `boswas-mkhomedir` (homes of domain accounts created at the first sign-in, 0700, only below `/home`) and `/etc/pam.d/boswas-password` (expired domain passwords at the login and lock screens). Depends on the rest of this list, `libpam-modules`, `libpam-runtime` and `boswas-sysops`; suggests `freeipa-client` |
| realmd (0.17.1) | Discovers and joins domains; driven only by `boswas-sysops`'s realm operations |
| sssd, sssd-tools, sssd-dbus, libnss-sss, libpam-sss (2.10.1) | The domain's users and groups (NSS), sign-in and cached credentials (PAM), `sssctl` and the InfoPipe responder for the online check |
| adcli (0.9.2) | Joins Active Directory, Samba AD and Microsoft Entra Domain Services; `samba-common-bin`, which realmd lists, is not needed for an adcli join and not installed |
| krb5-user (1.21.3) | Kerberos tools; the ticket from signing in opens intranet sites and file shares |

`freeipa-client` (FreeIPA domains) is not in the list: Control Center
offers to install it when a domain needs it. `boswas-identity` is not yet
in `boswas-os`'s dependencies or in `boswas-components.list.chroot`.
Since the internal security review of round 8 `boswas-identity` also
ships the conffile `/etc/boswas/identity.conf` (`OFFLINE_SIGN_IN_DAYS`,
30 by default: how long cached domain credentials work without the
domain), and its mkhomedir profile skips any home whose path contains
`/..`.

## Device encryption (`boswas-disk.list.chroot`)

ADR-0070. Checked against the Debian 13 indices.

| Package | Why |
|---------|-----|
| cryptsetup, cryptsetup-initramfs (2:2.7.5-2) | LUKS2 and the initramfs unlock (also in the base list) |
| clevis, clevis-luks, clevis-tpm2 (20-1) | The TPM protector: a key sealed by the TPM 2.0 (PCR 7 by default) in a LUKS2 token, bound and checked by `boswas-sysops` |
| clevis-initramfs (20-1) | clevis in the initramfs (initramfs-tools, the image's generator); `boswas-security`'s `local-top/boswas-tpm-unlock` uses it before cryptroot asks for a passphrase |
| tpm2-tools (5.7-1) | What clevis-tpm2 runs |

`jose` (14-2) and `luksmeta` (9-4+deb13u1) come as dependencies.
`clevis-dracut` and `clevis-systemd` are not needed: the image uses
initramfs-tools. `boswas-sysops` recommends `cryptsetup-bin`,
`clevis-luks` and `clevis-tpm2`; `boswas-security` recommends
`clevis-initramfs` and `clevis-tpm2`.

## Connections (`boswas-connect.list.chroot`)

ADR-0066.

| Package | Why |
|---------|-----|
| wpasupplicant | 802.1X for Wi-Fi (WPA2/WPA3-Enterprise) and Ethernet; NetworkManager only recommends it |
| network-manager-openvpn (1.12.3) | OpenVPN profiles |
| network-manager-openconnect, openconnect (9.12) | OpenConnect (Cisco AnyConnect and compatible servers, GlobalProtect, Pulse, Fortinet, F5); the shell signs in with `openconnect --authenticate` |
| network-manager-vpnc | Cisco IPsec |
| network-manager-l2tp | L2TP/IPsec (brings strongSwan or Libreswan and xl2tpd) |

WireGuard is built into NetworkManager. The GNOME parts of the plugins
(`network-manager-*-gnome`) are not installed: they bring GTK 3, GTK 4,
libnma and, for OpenConnect, WebKit; the shell asks for the secrets
itself. `openconnect` and `wpasupplicant` are not (yet) in
`boswas-desktop`'s Recommends.

## Office: printing, scanning, tokens, office suite, mail, web (`boswas-office.list.chroot`)

ADR-0067. Every name was checked against the trixie indices. The office
worker's estimate from the index (Installed-Size over the dependency
closure with Recommends, as live-build installs them): about 317 packages
and 1,543 MiB installed, of which Chromium 381 MiB, Thunderbird 302,
LibreOffice 299, CUPS and drivers 41, SANE 20, smart cards 13; about
1,377 MiB with every pin the worker suggested, of which only those listed
under [Deliberately excluded](#deliberately-excluded) were applied.
Compressed on the ISO, an estimated +500 to 600 MB. Not measured on a
built image.

| Package | Why |
|---------|-----|
| cups, cups-client, cups-bsd | The print service, its clients (`lpstat`, `lpinfo`, `lpoptions`) and `lpq` (the queue with document names) for Control Center. CUPS 2.4 makes temporary queues for driverless printers itself, so `cups-browsed` stays pinned out |
| cups-pk-helper | Debian's polkit-checked D-Bus service through which Control Center adds and removes printers and cancels jobs; activated only when called |
| ipp-usb | Driverless printing and scanning over USB (IPP over USB) |
| avahi-daemon, libnss-mdns | Printer and scanner discovery (DNS-SD) and `.local` names; the firewall accepts only the answers, from the local link |
| printer-driver-hpcups, printer-driver-postscript-hp, printer-driver-brlaser, printer-driver-splix, printer-driver-foo2zjs, printer-driver-escpr, printer-driver-gutenprint, openprinting-ppds, foomatic-db-compressed-ppds | Office lasers and inkjets that are not driverless (HP, Brother, Samsung/Xerox, ZjStream lasers, Epson, Gutenprint) and makers' PostScript descriptions (Kyocera, Ricoh, Sharp, Lexmark, Xerox and others) |
| printer-driver-ptouch, printer-driver-dymo | Label printers: Brother P-touch and QL, DYMO LabelWriter. Zebra (ZPL, EPL2, CPCL) needs no package: CUPS's `rastertolabel` with the Zebra descriptions of `sample.drv` |
| sane-utils, sane-airscan, libsane1 | Scanning: `scanimage` (Boswas Scanner drives it), driverless eSCL and WSD, SANE's own backends |
| pcscd, libccid, opensc, opensc-pkcs11, p11-kit, p11-kit-modules, pcsc-tools, libnss3-tools | Smart cards and USB signing tokens: the PC/SC daemon, the CCID reader driver, OpenSC (PIV, PKCS#15 tokens such as the ePass2003), p11-kit's proxy module for Firefox ESR, LibreOffice and Thunderbird, `pcsc_scan`, `modutil` and `certutil` |
| libreoffice-writer, libreoffice-calc, libreoffice-impress, libreoffice-draw, libreoffice-gtk3, libreoffice-style-colibre | The office suite with its GTK 3 integration (no KDE Frameworks, no Qt style of its own; the package stage keeps the KF and Qt variants out); Office formats as defaults through `boswas-branding` |
| fonts-crosextra-carlito, fonts-crosextra-caladea | Metric equivalents of Calibri and Cambria, so Office documents break where they did |
| thunderbird | Mail and calendars |
| hunspell-en-us, hunspell-en-gb, hunspell-hi, hyphen-en-us, hyphen-hi, mythes-en-us | Spelling, hyphenation and a thesaurus for English and Hindi |
| chromium | Web apps (Control Center > Apps > Web apps); updated by Debian's security team. Managed policy from `boswas-branding` |

## Screen reader (`boswas-a11y.list.chroot`)

ADR-0068.

| Package | Why |
|---------|-----|
| orca (48.1) | The screen reader; Super+Ctrl+Enter, Settings > Accessibility > Narrator. Its dependency `xkbset` recommends `perl-tk`, which arrives with Recommends |
| speech-dispatcher, speech-dispatcher-espeak-ng, espeak-ng, espeak-ng-data, python3-speechd | Speech, with English and Hindi voices among about a hundred |
| at-spi2-core | The accessibility bus and registry |
| libatk-adaptor | The bridge through which GTK 3 programs reach it |

`brltty` (braille displays) is not on the image: a root service started at
every boot that probes USB devices; it is installed from the Software
Center where a display is used.

## Security (`boswas-security.list.chroot`)

| Package | Why |
|---------|-----|
| apparmor, apparmor-utils | Mandatory access control and its tooling |
| auditd | Security audit trail |
| nftables | Host firewall |
| polkitd, pkexec | Least-privilege authorisation of desktop actions. `polkitd` is also what logind asks before it activates the login screen's session, so `boswas-desktop` depends on it (ADR-0044) |
| libpam-pwquality | Password quality enforcement |
| unattended-upgrades | Automatic Debian security updates |

## Compatibility (`boswas-compat.list.chroot`)

| Package | Why |
|---------|-----|
| wine, wine64 | Windows application compatibility (Wine 10, 64-bit programs), run only through `boswas-winapp` sandboxes |
| wine32:i386 | 32-bit Windows programs (ADR-0022). Debian 13's wine64 has no 32-bit Windows modules; `:i386` makes live-build enable i386 as the only foreign dpkg architecture (about 1 GB installed with its i386 libraries). The system stays amd64 |
| libfuse2t64 | FUSE 2 library for AppImages built with the older AppImage runtime (fuse3 is already installed) |
| flatpak, bubblewrap | Application sandboxing. bubblewrap isolates every Windows application (boswas-compat); Flatpak has no remote configured until an administrator enables an approved one (`boswas-sysops flatpak-remote-enable`) |

## Hardware (`boswas-hardware.list.chroot`)

The selected redistributable firmware is listed in
`docs/deployment/hardware-compatibility.md`. `bluez`, the Bluetooth
service the shell's quick settings talk to, and `bluez-firmware` are in
this list too. firmware-cirrus (laptop
speaker amplifiers), firmware-bnx2/bnx2x (Broadcom NetXtreme II),
firmware-libertas and firmware-zd1211 (older Wi-Fi) were added with the
installer firmware work (ADR-0023). Independently, the **installer medium**
carries every Debian firmware package in `/firmware` (`lb config
--firmware-binary true`), so the installer can load firmware before any
network exists; `config/boswas/firmware-required.list` is the build gate.

## Boswas (`boswas-components.list.chroot`)

| Package | Why |
|---------|-----|
| boswas-os | Release identity, `/etc/boswas`, login banner; depends on the others, `boswas-apps` included. Since ADR-0069 also `boswas-apt-sources` and its unit, which write the APT source of the Boswas repository, and the public archive keyring once it exists (`/usr/share/keyrings/boswas-archive-keyring.pgp`; not yet) |
| boswas-cli | `boswas`, `boswas-info`, `boswas-status`; since ADR-0069 also the conffile `/etc/boswas/edr.conf` (the required EDR agent of an unmanaged device, empty). Recommends `boswas-os`, and since ADR-0072 `ethtool` (1:6.14.2-1: the network adapters' firmware versions in `boswas hwreport`) and `pci.ids` (0.0~2025.06.09-1: device names in the report), both in Debian 13 |
| boswas-branding | Visual identity: artwork, the Boswas UI tokens, the Prism colour schemes and icon pack, the eleven presets, defaults for KDE applications, and the Qt toolkit `boswas_fluent` in `/usr/lib/boswas/python` (ADR-0039). Because of the toolkit it depends on PySide6: `python3-pyside6.qtcore`, `qtgui`, `qtwidgets`, `qtsvg`, `qtdbus` and `qtnetwork`. Also depends on `python3`; recommends `breeze-icon-theme`, `fonts-inter` and `fonts-lato`. `libkf6config-bin` (KDE's `kwriteconfig6`) is gone from its relations, as `konsole` was before: `boswas-preset` writes the user's files itself and starts no program (ADR-0042). Its build no longer needs `netpbm`. Since ADR-0067 it also installs the browser and office defaults: Firefox ESR's policy loads p11-kit's proxy module (`SecurityDevices`) and since ADR-0077 makes DuckDuckGo the default search engine, Chromium's managed policy (`/etc/chromium/policies/managed/boswas.json`) and since ADR-0077 its recommended policy with DuckDuckGo as the default search engine (`/etc/chromium/policies/recommended/boswas-search.json`, which each person may change), LibreOffice's registry layer (`/usr/lib/libreoffice/share/registry/boswas-defaults.xcd`, Office formats by default) |
| boswas-security | Security baseline configuration; since ADR-0070 also the initramfs script that lets the TPM unlock the system disk (`/usr/share/initramfs-tools/scripts/local-top/boswas-tpm-unlock`); recommends `clevis-initramfs` and `clevis-tpm2`. The firewall's discovery rules were narrowed by the security review of round 8 |
| boswas-compat | WinCompat: `boswas-winapp`, Wine AppArmor profile, compatibility catalog and policy. Depends on `wine`, `wine64`, `bubblewrap`, `apparmor` (all already in the manifest). Since ADR-0069 also the `boswas-wine-direct` profile (in `/usr/share/boswas/compat/apparmor`), `boswas-wine-policy` and its unit, and a prerm that unloads the profile; since ADR-0067 `boswas-compat-report`; since the security review of round 8 the runner is bound to `/run/boswas-winapp/winapp-exec` inside the sandbox, and drop-ins make `systemd-user-sessions`, `cron` and `atd` wait for `boswas-wine-policy.service` |
| boswas-device-agent | Device agent service, per-user session agent, `boswas-device`. Depends on `boswas-compat`, `openssl` (device key, policy signatures) and `systemd` |
| boswas-compat-manager | Compatibility Manager GUI. Depends on PySide6 (`python3-pyside6.qtcore`, `qtgui`, `qtwidgets`, Debian's LGPL Qt bindings, about 30 MB with their Qt libraries), on `boswas-branding` for the toolkit and on `boswas-device-agent`. It ships an "Open with" entry for Windows installers and, with it, `/usr/share/applications/boswas-mimeapps.list`, which keeps "Run with Boswas" (`boswas-compat`) their default application (ADR-0042); nothing is installed for Dolphin any more |
| boswas-sysops | The only privileged helper (ADR-0024): fixed operations started with pkexec, one polkit action each; since ADR-0078 also `agent-root` (a command as root an AI agent asked for, its own polkit action with the administrator's password every time; off as shipped since ADR-0100) and the device policy for AI agents, the conffile `/etc/boswas/agents.conf` (`ROOT_COMMANDS="deny"` since ADR-0100: on an upgrade, a file the administrator did not change is replaced, and commands as root stop until they are allowed again). Depends on `apt`, `pkexec`, `polkitd`; suggests `flatpak` and, since ADR-0065, `realmd`. Since ADR-0070 also `/usr/libexec/boswas/disk-encryption`, the conffile `/etc/boswas/disk-encryption.conf`, the units `boswas-disk-encryption.service` and `boswas-recovery-key-rotate.service` and the installer's `/usr/lib/boswas/installer/disk-protect`, and recommends `cryptsetup-bin`, `clevis-luks` and `clevis-tpm2`; since ADR-0071 the `switch-user` operation. For Boswas Update's pause: the operations `update-pause` and `update-resume`, `/usr/libexec/boswas/update-resume` and the units `boswas-update-resume.service` (enabled, at every start) and `boswas-update-resume.timer` (enabled and started on installation, daily), which end a pause on its day; no new dependency |
| boswas-control-center | Control Center with native settings (ADR-0041), laid out like Windows 11's Settings (ADR-0049), Security Center and Software Center (PySide6, on the toolkit of `boswas-branding`). Depends on `python3-pyside6.qtcore`, `qtgui`, `qtwidgets`, `qtnetwork` and `qtdbus`, `qt6-svg-plugins`, `boswas-branding`, `boswas-cli`, `boswas-device-agent`, `libglib2.0-bin` (`gio launch`, and `gsettings` for the proxy a person sets: the schema `org.gnome.system.proxy` and the dconf backend are in the image as `boswas-desktop`'s dependencies `gsettings-desktop-schemas` and `dconf-gsettings-backend`), `systemd` (`timedatectl`, `localectl`, `hostnamectl`, `systemctl`, `busctl`), `passwd` (the own password), `tzdata` and `xkb-data` (the time zones and keyboard layouts it offers). Recommends `boswas-desktop` (the service bridge), `boswas-apps`, `fontconfig` (the Fonts page: `fc-list`, `fc-cache`), `accountsservice` (the Users page), `boswas-compat-manager`, `boswas-sysops`, `boswas-android`, `network-manager`, `iproute2`, `locales`, `flatpak`, `pci.ids`, `usb.ids`, `udisks2` (`udisksctl`, the USB page's Eject) and `dbus-bin` (`dbus-update-activation-environment`, the pointer size for D-Bus activation; ADR-0061), and since ADR-0067 `cups-client`, `cups-bsd`, `cups-pk-helper`, `sane-utils`, `opensc`, `p11-kit` and `chromium`. `kde-cli-tools`, `libkf6kcmutils-bin`, `dolphin` and `kinfocenter` are gone from its relations. It also installs the conffile `/etc/profile.d/boswas-proxy.sh`, which exports a proxy the person set in Settings into their session and login shells (read from `~/.config/environment.d/90-boswas-proxy.conf`, never run) |
| boswas-apps | The system applications (ADR-0040): Files, Terminal, Text Editor, Calculator, Task Manager, Photos, Media Player, Camera, Document Viewer, Archive Manager, Clock, Calendar, Boswas AI's window and the reminders service. Python, `all`. **Depends** on `python3` (3.11 or later), `python3-pyside6.qtcore`, `qtgui`, `qtwidgets`, `qtsvg`, `qtdbus`, `qtnetwork`, `qtmultimedia` (Media Player, Camera), `qtpdf` (Document Viewer) and `qtprintsupport` (printing), `qt6-image-formats-plugins` (picture formats), `shared-mime-info` (file types), `tzdata` (Clock, Calendar), `boswas-branding` (the toolkit) and `boswas-cli` (the engine of Boswas AI's window: the assistant and the Agent Connector, in the same private module directory). **Recommends** `7zip` (7z archives), `boswas-desktop`, `fonts-hack`, `fonts-noto-color-emoji`, `python3-pypdf` (Document Viewer writes highlights and notes into PDF files with it, ADR-0103: Qt PDF cannot write; pure Python, about 1.3 MB installed, 5.4.0-1 in trixie's package index on 2026-12-29; a Recommends and not a Depends because the viewer reads without it and says what is missing, and because one package holds every system application: whoever does not want a second PDF parser on a device can remove it and keep the applications), `sane-airscan` and `sane-utils` (Scanner, ADR-0067), `udisks2` (mounting and ejecting drives in Files) and `xdg-user-dirs`; of these `7zip`, `python3-pypdf` and `udisks2` are not in a package list and reach the image as Recommends (ADR-0003), and `python3-pypdf` brings its own Recommends `python3-pil` and `python3-pycryptodome` (AES, without which a PDF encrypted with AES is shown and not written into); `fonts-noto-color-emoji` is in the desktop list since ADR-0058. **Suggests**, which are not installed: `7zip-rar` (RAR), `kimageformat6-plugins` (AVIF, HEIF, JPEG XL), `libreoffice-writer`, `-calc` and `-impress` (office documents Document Viewer hands over; they come with the office list), `python3-zstandard`, `sound-theme-freedesktop` (the Camera's shutter sound). **Provides** `x-terminal-emulator`: the maintainer scripts register `/usr/bin/boswas-terminal` as an alternative for it with priority 40 and remove it again. `debian/rules` installs the reminders service's desktop entry as `/etc/xdg/autostart/com.boswas.Reminders.desktop` (for the Boswas session only), not among the applications, the system's default applications as `/usr/share/applications/mimeapps.list` (pictures in Photos, folders in Files, the web in Firefox ESR and the rest; ADR-0054), and the systemd user units `boswas-weather-update.service` and `.timer` in `/usr/lib/systemd/user/`, the half-hourly update of the lock screen's weather; the postinst enables the timer for every user (ADR-0051) |
| boswas-android | Android runtime manager and APK inspection (ADR-0025). The Android runtime (Waydroid) itself is **not** in the image: it is installed on request after installation |
| boswas-desktop | The native desktop (ADR-0026 to ADR-0028, ADR-0030, ADR-0033 to ADR-0037): `boswas-compositor`, `boswas-shell` (taskbar, Start, quick settings, notifications, the polkit agent, lock screen, greeter), `boswas-services-bridge` (the same service backends for Settings), the session, the greetd drop-in and the lock screen's PAM service. Rust, `amd64`. Depends on `greetd`, `dbus-user-session`, `libegl1`, `libgles2`, `libgl1-mesa-dri`, `libpam-runtime`, `xkb-data`, `xdg-utils` (`xdg-open`, the shell's last resort for opening a file, ADR-0054), `libglib2.0-bin` (`gsettings`), `dconf-gsettings-backend` (so that the values are stored where other programs read them) and `gsettings-desktop-schemas` (the schema `org.gnome.desktop.interface`), with which the shell passes dark mode and the accent colour to GTK programs and Firefox (ADR-0062) and the title bar's buttons, minimize, maximize and close, to the programs that draw their own (`/usr/share/glib-2.0/schemas/90_boswas-desktop.gschema.override` makes them the default; GLib's trigger compiles it) ( none of the three is in a package list, they reach the image as these dependencies), on what the login screen cannot start without (ADR-0044: `polkitd`, which logind asks before it activates the session; `fontconfig-config` and `fonts-inter` for text; `libpam-systemd` for the login session) and, through its shared libraries, on libseat, libinput, libudev, GBM, pixman, xkbcommon and PAM. Recommends `boswas-branding` (which holds the pointer theme, `Boswas-Cursors`), `fonts-noto-color-emoji` (the emoji panel's colour emoji, ADR-0058), `qt6-wayland`, `xwayland`, `xdg-desktop-portal-gtk`, `xdg-desktop-portal-wlr`, `network-manager`, `bluez`, `pipewire-bin`, `wireplumber`, `upower`, `power-profiles-daemon` (all in the manifest): each is optional at run time, and what it serves shows as not available without it. Since ADR-0071 it also installs the Switch user login screen's greetd configuration (`/usr/share/boswas/greetd-switch.toml`) and unit (`/usr/lib/systemd/system/boswas-switch-greeter@.service`, started only by `boswas-sysops switch-user`), and `/usr/lib/modprobe.d/boswas-nvidia-drm.conf`, which turns on kernel mode setting of NVIDIA's own driver (`nvidia-drm` and `nvidia-current-drm`, `modeset=1 fbdev=1`) where an administrator installs it; the driver (`nvidia-driver`, non-free) and `libnvidia-egl-gbm1` (contrib) are not in any list |
| boswas-bootsplash | The boot, disk-unlock and shutdown screens (ADR-0029, ADR-0038). Rust, `amd64`. Depends on `initramfs-tools`; conflicts with `plymouth`. Build-depends on `fonts-inter`: the glyphs of the typeface are built into the program, and the font itself is not installed by this package |

The Control Plane (`boswas-control-plane`, a server package), the Android
runtime (`waydroid`, `lxc`, `python3-gbinder`) and any Google Play / Google
Mobile Services component are deliberately not part of the image; the
verify hook fails the build if they appear. The only foreign dpkg
architecture is i386, for wine32 (ADR-0022).

## Deliberately excluded

Pinned out in `config/live-build/config/archives/boswas-exclude.pref.chroot`;
the build fails if anything requires them.

| Package | Why excluded |
|---------|--------------|
| kdeconnect | Opens LAN ports and pairs personal phones |
| plasma-discover (+ backends), packagekit | Unmanaged software installation path |
| libpam-fprintd, fprintd | Biometric PAM is a policy decision |
| openssh-server | No inbound remote access by default |
| fcitx5-frontend-all, fcitx5-frontend-gtk3, fcitx5-frontend-gtk4, fcitx5-frontend-qt5, fcitx5-frontend-qt6 (and -gtk2, -fbterm, -tmux), fcitx5-config-qt, kde-config-fcitx5, im-config | Recommended by `fcitx5` (ADR-0103). The toolkit modules are a second way from every GTK and Qt program into the input method, beside the compositor's text-input protocol, and bring Qt 5; the configuration programs are a second place to set up what Settings sets up, with KDE's framework libraries; `im-config` starts input methods at sign-in through its autostart entry and login profile, outside the compositor and whatever the person's switch says |
| cups-browsed | Network-listening print discovery (UDP 631); CUPS 2.4 makes queues for driverless printers itself (ADR-0067) |
| system-config-printer, system-config-printer-udev, system-config-printer-common | Recommended by `chromium-common`: a second printer administration program beside Settings, whose udev part adds USB printers as root without asking (ADR-0067) |
| notification-daemon | Recommended by `chromium-common`: a second notification server; the shell owns `org.freedesktop.Notifications` (ADR-0067). **Not enough on its own:** with the package pinned out, APT satisfied the Recommends with `xfce4-notifyd` 0.9.7-2, which provides `notification-daemon`, and the round-8 image has it (ADR-0072). Its autostart entry is for Xfce only, but it is D-Bus-activatable as `org.freedesktop.Notifications`. Fixed in the tree by the next row (ADR-0073), not yet in an image build |
| xfce4-notifyd, dunst, mako-notifier, lxqt-notificationd, mate-notification-daemon, notify-osd, awesome, cinnamon, gnome-flashback, gnome-shell, lomiri, phosh, python3-jarabe | Every Debian 13 package that provides `notification-daemon` (with `plasma-workspace`, below): a second server for `org.freedesktop.Notifications`, which the shell owns. Pinned out and refused by `boswas-sysops`; the image check also fails on any installed package that provides `notification-daemon`, so one added to Debian later stops the build (ADR-0073) |
| plasma-welcome | Upstream first-login wizard ("Welcome to Debian", KDE community and donation links); Boswas onboarding comes later |
| plasma-workspace, plasma-desktop, kde-plasma-desktop, kwin-wayland, kwin-x11, sddm, systemsettings | Replaced by the native Boswas desktop (ADR-0026). The Plasma shell and session, KWin, SDDM and System Settings must not come back through a dependency or a Recommends |
| plymouth, plymouth-themes, plymouth-label | Replaced by `boswas-bootsplash` (ADR-0029), which conflicts with Plymouth: two boot screens in one initramfs would both answer the disk passphrase request |

Not selected: the KDE PIM suite, games, `task-kde-desktop`, `brltty`,
the GNOME parts of the VPN plugins, `samba-common-bin`. (LibreOffice and
CUPS were here until ADR-0067.)

`xwayland` is the only X server the manifest names (ADR-0034, which
supersedes the "no X server" of ADR-0026). `xserver-xorg` is not named
and not pinned.

**Not checked against Debian 13.** The build environment has no Debian
trixie package index. The names of the PySide6 module packages
(`python3-pyside6.qtmultimedia`, `python3-pyside6.qtpdf`,
`python3-pyside6.qtprintsupport`, `python3-pyside6.qtdbus`,
`python3-pyside6.qtnetwork`, `python3-pyside6.qtsvg`) and of the
packages this round added (`xwayland`, `xdg-desktop-portal-wlr`,
`pipewire-bin`, `wireplumber`, `upower`, `power-profiles-daemon`,
`accountsservice`, `7zip`, `udisks2`, `qt6-image-formats-plugins`) could
not be verified there, and the manifest has not been resolved by APT.
Nor could `boswas-desktop`'s `dconf-gsettings-backend` and
`gsettings-desktop-schemas` (ADR-0062), nor whether Debian 13's schemas
have `accent-color`, which GNOME added in version 47.
The first image build will show which of them need another name.
The four lists of round 8 (identity, connect, office, a11y) were checked
name by name against the downloaded Debian 13 indices; APT has not
resolved them either. *(Since ADR-0072: the first image of the native
desktop was built from Debian 13's mirrors on 2026-12-06, and APT resolved
every list, these names included, without a change; the image check
passed. Whether Debian 13's schemas have `accent-color` was not looked
at.)*

## Build-time only: Rust crates

`boswas-desktop` and `boswas-bootsplash` are compiled from the crates named
in `packages/boswas-desktop/Cargo.lock` and
`packages/boswas-bootsplash/Cargo.lock`, downloaded from crates.io during
the package build (ADR-0032). They are linked into the programs and are
not Debian packages on the device, so they do not appear in the image's
package manifest. The direct dependencies:

| Crate | Used by | Why |
|-------|---------|-----|
| smithay 0.7 | compositor | Wayland server protocols (with `wayland-protocols`' `ext-background-effect-v1` for live blur, ADR-0063), DRM/KMS, GBM, EGL/GLES, libinput and libseat bindings, the software (pixman) renderer, the X11 window manager for Xwayland |
| smithay-client-toolkit 0.19, wayland-client, wayland-protocols | shell (and the compositor's tests) | Wayland client side: layer shell, session lock, `wp_alpha_modifier` for the fades the compositor runs (ADR-0056), `ext-background-effect-v1` for the blur behind the shell's glass (ADR-0063), `wp_single_pixel_buffer_v1` for the surfaces of one colour behind flyouts and dialogs (ADR-0064) |
| wayland-protocols-wlr 0.3 (`client`) | shell; the compositor's tests | Clipboard control (`zwlr_data_control_v1`) for the clipboard history (ADR-0058); already in the lock file, which grew by one line. The compositor's end-to-end tests use its layer shell as a client (ADR-0064) |
| tiny-skia 0.11 | boswas-ui, compositor, shell | Software 2D drawing; built without overflow checks in release builds, as its own releases are (ADR-0064) |
| cosmic-text 0.12 | boswas-ui | Text shaping and font fallback |
| resvg 0.45 | boswas-ui, bootsplash (build time) | SVG icons; the boot screen reads the mark's paths and gradients with its usvg at build time, and renders a reference picture of the mark for its tests (ADR-0050) |
| image 0.25, png 0.17 | boswas-ui, compositor | Wallpaper decoding (PNG, JPEG); PNG application icons, in the shell and since ADR-0052 in the compositor (`boswas-ui`'s `images` feature); screenshots and window thumbnails |
| xcursor 0.3 | compositor | Cursor themes |
| toml 0.8, serde, serde_json | compositor, shell, services, bridge | Configuration; the control socket; the bridge's JSON lines |
| rustix 1, libc 0.2, bitflags 2 | compositor, shell, bootsplash; `libc` also services (`O_NOFOLLOW` for certificate files, ADR-0066) | System calls (the shell uses rustix's `fs` feature too, for the desktop icons' file operations, ADR-0060) |
| zeroize 1 | shell, services, bridge, bootsplash | Wiping passwords, Wi-Fi passphrases and the disk passphrase from memory |
| chrono 0.4 | shell, compositor | The clock and the calendar; the schedule of night light; the widgets board's agenda (ADR-0059) |
| zbus 5, async-io 2, async-executor 1, async-channel 2, futures-lite 2 | services | D-Bus (NetworkManager, BlueZ, UPower, logind, polkit, notifications, tray, media players) on a small executor per service; no tokio |
| tracing, tracing-subscriber | compositor, shell | Logging |
| drm 0.14 | bootsplash | DRM/KMS ioctls (no libdrm) |
| landlock 0.4 | bootsplash | The daemon's sandbox |
| ttf-parser 0.21 | bootsplash (build time) | Reading the glyph outlines, advances and kerning of Inter (`fonts-inter` on the build machine); it replaced fontdue (ADR-0050) |
| tempfile 3 | compositor, services, bridge (tests only) | Scratch directories |
| accesskit 0.25, accesskit_unix 0.23 (with accesskit_atspi_common, accesskit_consumer, atspi, atspi-common, atspi-proxies, zbus_xml, zbus-lockstep and others) | shell | The accessibility tree over AT-SPI for screen readers (ADR-0068); 18 new packages in the lock file, MIT, Apache-2.0 or Zlib, building with Rust 1.85 (newer accesskit releases need 1.87) |
