# Boswas OS

**Boswas OS v3** is a desktop operating system for everyone, made by
Boswas Group and built on **Debian 13 "trixie"**, with the **native Boswas
desktop**: its own Wayland compositor, shell, lock and login screens and
boot screen, written in Rust, its own system applications and settings,
all in the Fluent design language with Boswas's own colours, icons and
typeface. It began as Boswas Group's company workstation and is now meant
for **public use**: anyone can try it from a USB stick and install it on
their own computer; organisations can still manage their devices with the
optional Boswas Control Plane. It has run on a real laptop, a **Dell G15
5520** (see [Tested hardware](#tested-hardware)).

> **Status: v3 alpha (3.0~alpha1). Not production-ready.**
> This release contains:
> - **the native Boswas desktop** (unreleased, see
>   [Status of the native desktop](#status-of-the-native-desktop)):
>   `boswas-compositor` (Rust, on Smithay) in place of KWin, `boswas-shell`
>   (taskbar, Start, quick settings, notifications, lock screen, login
>   screen) in place of Plasma and SDDM, and `boswas-bootsplash` in place
>   of Plymouth. Wayland applications run on it as ordinary clients, and
>   X11 applications run through Xwayland
> - **the Boswas system applications** (`boswas-apps`, unreleased): Files,
>   Terminal, Text Editor, Calculator, Photos, Document Viewer, Archive
>   Manager, Media Player, Camera, Clock, Calendar, Snipping Tool, Weather,
>   Scanner and Task Manager, in
>   place of KDE's applications; beside them LibreOffice, Thunderbird and
>   Chromium for web apps
> - **printing and scanning** (CUPS, driverless and with drivers, SANE),
>   smart cards and USB signing tokens, a **screen reader** (Orca) for the
>   whole desktop and contrast themes, **work and school accounts**
>   (Active Directory, Samba AD, Microsoft Entra Domain Services, FreeIPA)
>   and network sign-in (802.1X, VPN passwords and one-time codes,
>   Bluetooth PIN pairing)
> - **native settings** in Boswas Control Center, in place of Plasma's
>   settings modules, laid out like the Settings of Windows 11 (eleven
>   categories, search, Home): network and VPN, Bluetooth, printers and
>   scanners, security keys, web apps, work or school accounts,
>   sound, power, display, input, personalization (accent colour,
>   taskbar, Start, fonts), notifications, multitasking, storage cleanup,
>   troubleshooters, installed apps and optional features, date and time,
>   user accounts, privacy and accessibility
> - the Boswas OS experience: Boswas OS identity, Boswas UI (the Fluent
>   design language with the Prism colours, in one token file), the Boswas
>   Prism icon pack (other programs keep their own icons), the
>   Boswas-Cursors pointer theme, ten presets, Boswas
>   Control Center (with the Security, Software and Update Centers) and a
>   branded terminal, on a Debian 13 base
> - a Live USB that boots straight to a usable desktop; installation only
>   by explicit choice
> - **search beside Start** as on Windows 11, with **DuckDuckGo** as the web
>   search and the browsers' default search engine; nothing typed leaves
>   the computer until the web search is chosen (ADR-0077)
> - **AI agents, opt-in:** Claude Code, Gemini CLI, Codex and other MCP
>   agents can read the device's state and, when allowed, do admin work,
>   each change behind the administrator's password (`boswas agents`,
>   `boswas mcp`; ADR-0078)
> - security baseline and an encrypted installer: the TPM unlocks the disk,
>   with a 48-digit recovery key shown once and, on managed devices, escrowed
>   to the Control Plane
> - **hardware certification kit:** `boswas hwreport` and a test plan for
>   certifying a laptop model
> - `boswas` status tools
> - **WinCompat:** Windows applications in isolated, AppArmor-confined Wine
>   sandboxes (`boswas-winapp`); **64-bit and 32-bit Windows applications**
>   (32-bit through Debian's `wine32:i386`, ADR-0022)
> - **Android applications (opt-in):** the Android runtime manager
>   (`boswas-android`, Waydroid installed on request after installation),
>   APK inspection; Google Play is not offered (ADR-0025)
> - **Applications and system management:** Control Center installs, updates
>   and removes software and reports hardware, firmware, storage and network
>   state through one narrowly scoped privileged helper (`boswas-sysops`)
> - **Installer firmware:** every Debian firmware package on the medium, so
>   the installer loads e.g. Realtek RTL8125B firmware without a network;
>   installation needs no internet connection (ADR-0023)
> - **Compatibility Manager:** the graphical application manager
> - **Device agent:** persistent identity, state, inventory, a local
>   management API; standalone unless a Control Plane is configured
> - **Boswas Control Plane** (a separate server package): device registry,
>   typed remote management (no remote shell), signed policies, the
>   application catalog, the audit trail with signed checkpoints,
>   certificate renewal, and a web dashboard with single sign-on (OpenID
>   Connect)
> - reproducible, script-driven builds
>
> The tooling for signed releases exists (a signed repository per update
> channel, signed release files, an SBOM); the key ceremony and the
> repository server have not taken place, so **no release is signed yet**.
> The Store, update infrastructure and hardware certification follow in
> later milestones; Boswas ID is deferred (see
> `docs/architecture/roadmap.md`).

Debian remains upstream. This repository contains Boswas-specific
packaging, configuration, artwork, scripts, tests and documentation, and
the source of the Boswas components (the desktop and the boot screen in
Rust, the tools in Python). Every other component is an unmodified Debian
package. The Wayland protocol itself stays: it is what every application
speaks, and the native compositor implements it.

## Screenshots

**Boswas OS v3 Alpha (3.0~alpha1)**, rendered from this repository at
commit `230f1d6` by the desktop's own drawing code (the shell's and Control
Center's picture tests, at 1366 × 768, dark mode). They show what the
release draws; the applications, the person ("Asha Rao") and the times
are sample data, not a real device.

| | |
|---|---|
| ![Start with the search box on the taskbar, Boswas OS 3.0~alpha1](docs/screenshots/3.0-alpha1/start-and-taskbar-search.png) | ![Quick settings, Boswas OS 3.0~alpha1](docs/screenshots/3.0-alpha1/quick-settings.png) |
| Start and the taskbar's search box (v3 Alpha, 3.0~alpha1) | Quick settings: Wi-Fi, Bluetooth, night light, power mode, brightness, volume, the media playing (v3 Alpha, 3.0~alpha1) |
| ![Lock screen, Boswas OS 3.0~alpha1](docs/screenshots/3.0-alpha1/lock-screen.png) | ![Control Center, Personalization > Taskbar, Boswas OS 3.0~alpha1](docs/screenshots/3.0-alpha1/control-center-taskbar.png) |
| The lock screen (v3 Alpha, 3.0~alpha1) | Control Center, Personalization > Taskbar, with the new Search setting (v3 Alpha, 3.0~alpha1) |

## Tested hardware

| Computer | Build | Date | Result |
|----------|-------|------|--------|
| **Dell G15 5520** (gaming laptop, Intel CPU with NVIDIA graphics, 15.6" 1920 × 1080 panel at 125 %) | `BOS-3.0~alpha1-20261207T141203Z`, Live USB | 2026-12-08 | Started with **Secure Boot on** to the live desktop; Chromium, Control Center and Terminal ran; `boswas hwreport`: 0 blockers, 2 findings; keyboard backlight, brightness, volume, airplane-mode and the other function keys, the touchpad and the lid (sleep and wake) worked. Found and fixed afterwards (in the tree, not yet in an image): lines in the glass at 125 % (ADR-0075), a close button only in Chromium's title bar, the report's owner under `sudo` (ADR-0074). Not tried yet: installation, sound, microphone, camera, an external monitor, suspend cycles, battery life. **Tested, not certified** ([certification.md](docs/deployment/certification.md)) |

## Status of the native desktop

The native desktop replaces KDE Plasma, KWin, SDDM and Plymouth in the image
manifest (they are pinned out; ADRs in
[docs/architecture/decisions.md](docs/architecture/decisions.md)). It is
new. In round 8 it was built from Debian 13's own mirrors into the
installer image and booted in a virtual PC (QEMU with Secure Boot and a
software TPM 2.0): the live session, an encrypted installation on NVMe,
TPM unlock and the recovery key (ADR-0072). On 2026-12-08 its Live USB ran
on a real laptop, a Dell G15 5520, with Secure Boot on and the graphics
chip drawing (see [Tested hardware](#tested-hardware)); installation,
sound, sleep cycles and the battery have not been tried on hardware yet.

What it does today:

- **Windows:** Fluent window frames with rounded corners and shadows,
  animations, snap layouts, a window picker (Alt+Tab), Task View with
  several desktops, a window menu, and the Windows shortcuts.
- **Shell:** a centred or left-aligned taskbar that can hide itself, with
  Start and search, the tray and the clock; Start laid out like the 2025
  Windows 11 Start (one scrolling page of pinned, recommended and all
  applications, by category, as a grid or as a list; ADR-0053), and pins
  for a new user as Windows sets them; quick settings for Wi-Fi,
  Bluetooth, sound, brightness, night light and the power mode;
  notifications with a calendar and a do-not-disturb schedule; Run;
  screen capture, whose notice opens the picture with the default
  application (ADR-0054); the password dialog for administrator actions;
  a lock screen with the weather of the home place chosen in Weather,
  which it reads from a file, never from the network (ADR-0051); sign-in
  dialogs for Wi-Fi, 802.1X and VPN secrets, Bluetooth pairing with a PIN,
  passkey or number comparison, and a choice of the monitor to share
  (ADR-0066); Switch user on the Ctrl+Alt+Del screen and in Start's user
  menu, which locks the session and shows another person's login screen
  on another virtual terminal (ADR-0071).
- **Work and school accounts:** a device joins an Active Directory,
  Samba AD, Microsoft Entra Domain Services or FreeIPA domain from
  Settings; domain users sign in at the login screen ("Other user"), also
  without the network, change an expired password there and get Kerberos
  single sign-on (ADR-0065).
- **Boot screen:** the mark assembles itself on a softly lit background,
  with a progress ring under it, a passphrase prompt that glides in, and
  shutdown and restart screens, all drawn from vector outlines at the
  display's exact size and moving at its refresh rate (ADR-0050). When
  the TPM did not unlock the disk it asks for the 48-digit recovery key
  and shows its ID (ADR-0070).
- **Device encryption like BitLocker** (ADR-0070): the TPM 2.0 unlocks the
  encrypted system disk at start-up (clevis, PCR 7); a 48-digit recovery
  key, shown once by the installer and backed up from Settings, opens it
  when the TPM refuses; managed devices escrow the key to the Control
  Plane, where administrators retrieve it with a reason, audited, and the
  device then replaces it; an organisation can require Secure Boot.
- **Displays and input:** settings per monitor (mode, scale, position,
  rotation), with the scale recommended for each monitor's size and
  resolution as the default, as on Windows (ADR-0055); X11 applications
  sharp on scaled monitors, and monitors on a second graphics device
  (ADR-0071); night light, touch screens, touchpad gestures, drawing
  tablets, support for an input method; keyboard shortcuts changed in
  Settings (ADR-0071).
- **Accessibility:** a screen reader for the whole desktop (Orca,
  Super+Ctrl+Enter, also on the lock and login screens), four contrast
  themes, text size up to 225 %, a magnifier, colour filters (greyscale,
  inverted, corrections for colour blindness) with or without a GPU,
  sticky keys and filter keys, always visible scroll bars; animations can
  be turned off (ADR-0068).
- **System applications** (`boswas-apps`): Files, Terminal, Text Editor,
  Calculator, Photos, Document Viewer, Archive Manager, Media Player,
  Camera, Clock and Calendar with reminders, Snipping Tool, Weather,
  Scanner, Task Manager; Document Viewer hands office documents to
  LibreOffice (ADR-0067). They run as
  the user, start nothing through a shell and treat files as hostile
  input.
- **Settings** in Control Center, laid out like Windows 11's Settings
  (ADR-0049): Wi-Fi (also 802.1X), VPN (OpenConnect, L2TP/IPsec, Cisco
  IPsec, OpenVPN, WireGuard), network adapters, Bluetooth, printers and
  scanners, security keys and smart cards, web apps, work or school
  accounts, cameras, sound, power, monitors (arrangement, resolution, refresh rate,
  scale, rotation), night light, mouse, touchpad, keyboard layouts,
  colour mode, accent colour and background, the taskbar, Start, snapping
  and notifications, fonts, storage cleanup, troubleshooters, restarting
  into the firmware settings, renaming the device, installed apps and
  optional features, app permissions, update history, lock and screen
  timeouts, date and time, region, default and start-up applications,
  user accounts, accessibility (contrast themes, Narrator, keyboard
  shortcuts), device encryption.
- **Other applications:** any Wayland application, and X11 applications
  through Xwayland. A program gets pictures of the screen only after the
  user has allowed it.

| Verified in the development sandbox | Not yet verified |
|-------------------------------------|------------------|
| Rust unit tests of the compositor, shell, service backends, UI library and boot screen | Real hardware: graphics (OpenGL ES, NVIDIA, a second GPU, refresh rates above 60 Hz), Wi-Fi, Bluetooth, sound, cameras, sleep, the battery, a firmware TPM |
| Compositor end-to-end tests on its headless backend with real clients: protocol trust, the control socket, window management, screen capture behind consent, an X11 program, the session lock | The scripted QEMU boot test (`tests/boot/qemu_boot_test.py`, with its new `tpm` scenario): the image was booted by hand, not by the script |
| The service backends against stand-ins of NetworkManager, BlueZ, UPower, logind, polkit and the sound server | The same backends against the real daemons for 802.1X, VPNs, Bluetooth pairing and the screen chooser; Switch user on real logind and virtual terminals |
| The Qt toolkit, the system applications and the settings sections on Qt's offscreen platform, with stand-ins for cameras, drives and services | The system applications and Control Center with real devices (a camera, removable drives, sound, printers, scanners, tokens); adding a printer through cups-pk-helper |
| Round 8: a domain join and domain sign-in against a Samba AD lab; printing to files with a private CUPS; Scanner with SANE's test backend; Orca 48.1 reading the shell on the headless compositor; apt accepting and refusing the signed repository; certificate renewal over real mutual TLS; audit tampering detected | Debian 13's `sqv` with the Boswas repository; escrow of a recovery key from an installed image to a Control Plane |
| Round 8, second batch: TPM sealing and the recovery key on a LUKS2 volume with a software TPM; escrow over real mutual TLS; X11 applications sharp at 200 %; the copy to a second device between two software renderers; the security review's attacks (AT-SPI, firewall) failing after the fixes | A second GPU, NVIDIA and HDR monitors on hardware |
| **The first real laptop** (ADR-0074, 2026-12-08): a Dell G15 5520 started the Live USB with Secure Boot on; the live blur ran on its graphics chip at 125 %; the hardware report and seven hands-on checks passed | Installation, sound, camera, external monitors, sleep and battery on that laptop; any other laptop |
| **Round 8, the image** (ADR-0072): built from Debian 13's mirrors (1,641 packages; lintian clean; package stage 135 pass, 0 fail); booted in QEMU with Secure Boot and a TPM: the live desktop, an offline encrypted installation on NVMe with the recovery key shown once, TPM unlock with no prompt, the recovery prompt after Secure Boot was turned off, unlocking with the key, sealing again, a new key, no key in any log; Orca at the login screen; Wine denied outside its sandbox by AppArmor; the shell as NetworkManager's secret agent; `boswas status` compliant | The fixes made after that boot in a rebuilt image (see below) |

The full account, with test counts, is in
[docs/architecture/verification.md](docs/architecture/verification.md).

**Round 8 (2026-12-06; ADR-0065 to ADR-0069)** answered a buyer's
comparison with Windows 11. It closed, in code and tests: work and school
accounts and single sign-on for the dashboard; 802.1X Wi-Fi and Ethernet,
VPN passwords and one-time codes, Bluetooth PIN pairing and a choice of
the monitor to share; printing (CUPS, driverless, label printers),
scanning, smart cards and signing tokens, LibreOffice, Thunderbird and web
apps; a screen reader for the whole desktop, contrast themes and colour
filters without a GPU; the tooling for signed releases and an SBOM,
device certificates renewed without enrolling again, signed audit
checkpoints, Wine denied outside its sandbox, an EDR requirement checked
by `boswas status`, a hardening benchmark mapped to the CIS sections,
`SECURITY.md` and a support lifecycle. Much of it has run against
stand-ins only ([verification.md](docs/architecture/verification.md)).

**Its second batch (ADR-0070, ADR-0071)** closed, in code and tests: TPM
unlock of the encrypted disk, 48-digit recovery keys with escrow to the
Control Plane, and Secure Boot required by policy; X11 applications sharp
on scaled monitors; monitors on a second graphics device; kernel mode
setting for NVIDIA's own driver; Switch user; and a shortcut editor. An
**internal security review** of the first batch by the project's own
reviewers found two high, five medium and fifteen low issues (none
critical); all were confirmed and fixed, two of them only partly, and
the remaining risks are written down in ADR-0065 to ADR-0069.

**The image (ADR-0072)** was then built from Debian 13's own mirrors
(3.17 GB, Debian 13.8, kernel 6.12, an SBOM of 2,028 components written by
every build) and booted in QEMU with Secure Boot and a software TPM, as
described in the table above. The boot found two installer bugs (the
recovery-key step read the passphrase as the installer's own answers, and
its question could not end), fixed and re-verified on a second, full
installation; the boot and the build log showed six more problems, fixed
afterwards in the tree (ADR-0073): Files
crashed under the emulator (a QEMU defect in an instruction Qt uses; the
toolkit now keeps its glass images clear of it), desktop notifications
failed with Debian's QtDBus (the security notice after a recovery-key start
and Clock's alarms), the live system's packages stayed on the installed
system, the initramfs was 138 MB (now 66–116 MB with only the graphics
drivers the device has), speech on the login screen ran without the
system's language, and Chromium's recommendation brought a second
notification server (every package that provides one is now kept out).
These fixes are tested but **not yet seen in a rebuilt image**. Round 8
also added a **hardware certification kit**: `boswas hwreport`, private by
default, and a test plan for certifying a laptop model
([certification.md](docs/deployment/certification.md)).

**What still stands:**

- **One laptop so far:** the Live USB ran on a Dell G15 5520; no model is
  certified yet, and the fixes made after the image's boots and after the
  laptop run (ADR-0073 to ADR-0078) need a rebuilt image.
- **Before public downloads:** releases are not signed yet. Every build
  now writes the image's sources next to it (ADR-0080), to publish with
  it; Boswas's own code is under the MIT License (ADR-0079).
- **No external security review or penetration test** (the review of
  round 8 was internal), no service agreement (the support terms are
  placeholders), no CIS certification.
- **The internal review's remaining risks** (ADR-0065 to ADR-0069): a
  program of the user can still run code inside the screen reader and,
  once it is started, read every keystroke, passwords included (as with
  Orca on GNOME); the user's programs can read the shell's non-secret
  text over AT-SPI; direct Wine is stopped for casual use only (the
  dynamic loader, user namespaces and a copied Wine get past it); one key
  signs every update channel; offline domain sign-in lasts 30 days by
  default, with the password in the kernel keyring meanwhile; a stolen
  device certificate keeps renewing until the device is retired or
  re-enrolled.
- **Device encryption's limits** (ADR-0070): no PIN with the TPM; with
  the default PCR 7 the TPM does not check the kernel or the initramfs,
  so someone who can write the unencrypted `/boot` can get the disk key
  at the next boot (PCR 9 closes that, at the price of the recovery key
  after kernel updates); nothing reseals by itself after a firmware
  update.
- **Releases are not signed yet:** the key ceremony and the repository
  server are the owner's steps.
- **Windows:** Microsoft 365's desktop applications, Outlook, Teams'
  desktop client and Acrobat are Windows programs (LibreOffice,
  Thunderbird and web apps stand in; the compatibility report kit shows
  what Wine makes of the rest); Windows kernel drivers (signature pads,
  dongles, anti-cheat) cannot work under Wine; no Google Play (ADR-0025).
- **Displays:** no HDR (only what a monitor offers is reported), no Cast
  to a wireless display (Super+K; ADR-0071 says what it would take);
  monitors on a second graphics device get a copy of each frame through
  memory; NVIDIA's own driver is not on the image and has not been
  tried.
- **Identity:** Entra ID sign-in on the device only through Microsoft
  Entra Domain Services (no MFA or Conditional Access at sign-in); no
  zero-touch enrolment yet.
- **Not yet verified against the real services:** NetworkManager, BlueZ
  and the portal for the new prompts (on the image the shell did register
  as NetworkManager's secret agent); cups-pk-helper; real printers,
  scanners and tokens; audible speech (the image's screen reader started
  on the login screen, but the virtual PC has no sound device); logind and
  virtual terminals for Switch user; a firmware TPM on real hardware.
- Also: no live blur where the compositor draws without a GPU, X11
  applications are not isolated from each other, no input method in the
  image, one window cannot be shared (only a whole monitor).

The full list is in
[docs/experience/README.md](docs/experience/README.md#known-gaps) and
[verification.md](docs/architecture/verification.md#known-not-to-work-or-left-out).

What the system applications and the settings leave out is listed in
ADR-0040, ADR-0041 and ADR-0049; the Document Viewer reads PDF and hands
office documents to LibreOffice.

## Build

### Requirements

- **Either** a Debian 13 (trixie) host with root,
- **or** any host with Docker or Podman, including Windows with Docker
  Desktop (WSL2 backend), macOS and other Linux distributions. The build runs
  in a `debian:trixie` builder container automatically.
- About 25 GB of free disk space, a network connection to deb.debian.org
  and, for the Rust packages (`boswas-desktop`, `boswas-bootsplash`), to
  crates.io, and a correct system clock.

### Commands

```sh
git clone <boswas-os repository> && cd boswas-os
./build.sh
```

On Windows, run this from Git Bash or WSL with Docker Desktop running.

A first build takes roughly 1–2 hours with the sources (about 15 GB of
Debian source packages; `./build.sh --no-source` skips them for quick
development builds, never for an image given to anyone), and about 60 GB
of free space; later builds reuse the package cache. Results:

```
build/output/
  Boswas-OS-v3-alpha-amd64.iso            bootable live + installer ISO (BIOS and UEFI, Secure Boot)
  Boswas-OS-v3-alpha-amd64.sha256         checksum (sha256sum -c)
  Boswas-OS-v3-alpha-amd64.manifest.txt   build facts + full package list
  Boswas-OS-v3-alpha-amd64.sbom.cdx.json  software bill of materials (CycloneDX 1.5)
  Boswas-OS-v3-alpha-amd64.source-*.tar*  its sources: the Debian packages, live-build's configuration,
                                          this repository (.source.sha256; publish them with the ISO)
  boswas-control-plane_<version>_all.deb  the Control Plane server package (not part of the ISO)
build/manifest/<build-id>.json            machine-readable build record
build/logs/                               build and test logs
```

### Test

```sh
./test.sh              # static, package, image and QEMU boot tests
./test.sh --no-boot    # skip the (slow without KVM) boot test
```

### Make targets

`make help` lists them: `build`, `iso`, `packages`, `test`, `test-quick`,
`test-boot`, `clean` and `distclean`.

Details: [docs/development/building.md](docs/development/building.md).

## Try or install

Write the ISO to a USB stick, boot it in UEFI mode with Secure Boot enabled,
and choose one of:

- **Live session:** user `boswas`, password `live`, nothing is saved.
- **Install Boswas OS:** guided installation with LVM inside LUKS2. You set
  the administrator account and the encryption passphrase; root stays locked.
  At the end the installer shows a **48-digit recovery key** once: write it
  down. The first start asks for the passphrase once; from then on the TPM
  unlocks the disk, and the recovery key opens it when the TPM refuses
  (after a firmware or Secure Boot change, or in another computer).

Details: [docs/deployment/installation.md](docs/deployment/installation.md).

On the device:

```sh
boswas-info                 # identity, build, compliance summary
boswas-status               # posture checks (firewall, AppArmor, encryption, ...)
boswas --json device status # machine-readable output
boswas-winapp install ~/Downloads/setup.exe   # Windows application, own sandbox
boswas-winapp list
boswas-compat-manager       # the same, graphically ("Compatibility Manager")
boswas-device status        # device agent: state, identity, Control Plane connection, certificate
boswas-compat-report --out ~/report setup.exe   # test a Windows installer, write a report
boswas hwreport -o ~/hwreport                    # hardware report for certification (no personal data)
boswas agents read          # let AI agents read this device's state (off by default; admin: also ask to change it)
claude mcp add boswas -- boswas mcp              # connect Claude Code (Gemini CLI and Codex: see docs/administration/cli.md)
```

## What is in v3 alpha

| Area | Implementation |
|------|----------------|
| Base | Debian 13.x trixie, amd64, Linux 6.12, systemd |
| Desktop | The native Boswas desktop (`boswas-desktop`): `boswas-compositor`, a Wayland compositor in Rust on Smithay (Fluent window frames, animations, snap layouts, Task View with several desktops, per-monitor settings, night light, Xwayland for X11 applications, compositor-owned session lock, privileged protocols only for its own shell, screen capture only with the user's consent), and `boswas-shell` (taskbar, Start, quick settings, notifications, tray, the polkit dialog, lock screen with the weather of the home place, login screen behind greetd). Ten presets ([docs/experience](docs/experience/README.md)) |
| Applications | The Boswas system applications (`boswas-apps`, PySide6 on the Boswas Qt toolkit): Files, Terminal, Text Editor, Calculator, Photos, Document Viewer, Archive Manager, Media Player, Camera, Clock, Calendar, Snipping Tool, Weather, Scanner, Task Manager; Firefox ESR as the browser; LibreOffice (Office formats by default), Thunderbird, Chromium for web apps; CUPS, SANE, OpenSC and p11-kit; Orca with speech. Boswas Control Center with native settings, laid out like Windows 11's Settings, and the Security, Software and Update Centers ([docs/experience/control-center.md](docs/experience/control-center.md)) |
| Design system | Boswas UI v3: the Fluent design language with Boswas's own colours (the Prism palette), icons and typeface, as design tokens in one file ([desktop/ui](desktop/ui/README.md)). The shell, the window frames, the boot screen, the Qt toolkit of the Boswas applications ([desktop/ui/qt](desktop/ui/qt/README.md)), the KDE colour schemes, the Boswas Prism icon pack ([desktop/icons](desktop/icons/README.md)) and the Boswas-Cursors pointer theme ([desktop/cursors](desktop/cursors/README.md)) all read it |
| Branding | Built from the official Boswas Group logo and lettering ([desktop/branding](desktop/branding/README.md)) |
| Boot | GRUB for BIOS and UEFI; Debian-signed shim/GRUB/kernel for Secure Boot; Boswas boot menu; the Boswas boot screen (`boswas-bootsplash`, Rust: boot, shutdown, restart and the disk-unlock prompt, drawn from vector outlines at the display's size, with motion, [packages/boswas-bootsplash](packages/boswas-bootsplash/README.md)) |
| Installer | Debian Installer (live mode), Boswas banner, policy: full-disk encryption, root locked, host `boswas-device`; firmware pool on the medium, no network needed, signed APT sources and an installation report written at the end; a 48-digit recovery key shown once, TPM unlock from the first start on (clevis, PCR 7), only the graphics drivers the device has in its initramfs |
| Security | nftables (inbound deny; printer and scanner discovery answers from the local link only), AppArmor (also denying Wine outside its sandbox), auditd rules, sudo/pwquality policy, kernel hardening, no SSH server, security-only automatic updates, enforced screen lock; a required EDR agent checked by `boswas status`; a hardening benchmark mapped to the CIS sections ([docs/security](docs/security/benchmark.md)); release-signing tooling and an SBOM (no release signed yet) |
| Identity | Work and school accounts through realmd, SSSD and adcli (`boswas-identity`, `boswas-sysops`), domain sign-in and expired passwords at the login and lock screens, Kerberos single sign-on in Firefox ESR |
| Tools | `boswas`, `boswas-info`, `boswas-status` (read-only, `--json`), `boswas hwreport` (hardware report for certification, private by default) |
| Compatibility | Wine 10, **64-bit and 32-bit Windows applications** (`wine32:i386`). `boswas-winapp`: one prefix per application, bubblewrap sandbox, `boswas-winapp` AppArmor profile, PE header detection, compatibility manifests and catalog, policy, "Run with Boswas". Compatibility Manager (PySide6). Linux applications: APT (signed Debian repositories), Flatpak (approved remotes only), AppImage. Android: `boswas-android` + Waydroid (opt-in) |
| Device management | `boswas-device-agent` (sandboxed service, per-user session agent, `boswas-device`), mutual TLS to the Boswas Control Plane (`control-plane/`, server package): enrollment, certificate renewal, heartbeat, inventory, typed commands, signed policies (also the update channel, the required EDR agent and direct Wine), catalog, audit with signed checkpoints, dashboard with single sign-on |

## Documentation

| Topic | Document |
|-------|----------|
| Architecture overview | [docs/architecture/overview.md](docs/architecture/overview.md) |
| Decisions (ADRs) | [docs/architecture/decisions.md](docs/architecture/decisions.md) |
| Package manifest and rationale | [docs/architecture/package-manifest.md](docs/architecture/package-manifest.md) |
| Update channels and repositories | [docs/architecture/update-architecture.md](docs/architecture/update-architecture.md) |
| Roadmap | [docs/architecture/roadmap.md](docs/architecture/roadmap.md) |
| What has and has not been verified | [docs/architecture/verification.md](docs/architecture/verification.md) |
| Building | [docs/development/building.md](docs/development/building.md) |
| Repository layout | [docs/development/repository-layout.md](docs/development/repository-layout.md) |
| Security baseline | [docs/security/baseline.md](docs/security/baseline.md) |
| Privacy | [docs/security/privacy.md](docs/security/privacy.md) |
| Hardening benchmark, EDR, release signing, support lifecycle | [benchmark.md](docs/security/benchmark.md), [edr.md](docs/security/edr.md), [release-signing.md](docs/security/release-signing.md), [support-lifecycle.md](docs/security/support-lifecycle.md) |
| Installation | [docs/deployment/installation.md](docs/deployment/installation.md) |
| The update server (updates as Windows Update delivers them) | [docs/deployment/update-server.md](docs/deployment/update-server.md) |
| Hardware Compatibility List | [docs/deployment/hardware-compatibility.md](docs/deployment/hardware-compatibility.md) |
| Certifying a laptop model | [docs/deployment/certification.md](docs/deployment/certification.md) |
| CLI reference | [docs/administration/cli.md](docs/administration/cli.md) |
| Windows compatibility | [docs/compatibility/README.md](docs/compatibility/README.md) |
| Android applications | [docs/android/README.md](docs/android/README.md) |
| Privileged helper (boswas-sysops) | [docs/administration/sysops.md](docs/administration/sysops.md) |
| Platform contracts (sysops, Android, Control Center, the desktop's configuration, control socket and service bridge, the screen reader's keyboard interface, the Control Plane's sign-in and renewal routes, the APT source) | [docs/architecture/platform-contracts.md](docs/architecture/platform-contracts.md) |
| The Boswas OS experience | [docs/experience/README.md](docs/experience/README.md) |
| Boswas UI tokens and the Prism palette | [desktop/ui/README.md](desktop/ui/README.md) |
| The Qt toolkit of the Boswas applications | [desktop/ui/qt/README.md](desktop/ui/qt/README.md) |
| Boot screen | [packages/boswas-bootsplash/README.md](packages/boswas-bootsplash/README.md) |
| Debian references audit | [docs/experience/debian-references.md](docs/experience/debian-references.md) |
| Live USB checklist | [docs/experience/live-usb-checklist.md](docs/experience/live-usb-checklist.md) |
| Device agent | [docs/device-management/README.md](docs/device-management/README.md) |
| Control Plane | [docs/device-management/control-plane.md](docs/device-management/control-plane.md) |

## Licensing and attribution

Boswas OS is based on Debian. Debian components keep their own licences
(`/usr/share/doc/*/copyright` on every device). The system presents itself
as Boswas OS (`ID=boswas`), while `ID_LIKE=debian`, `/etc/debian_version`
and the package archive keep Debian tooling working (ADR-0005).
Boswas-authored files are under the **MIT License** ([LICENSE](LICENSE),
ADR-0079); the Boswas OS and Boswas Group names and logos are trademarks of
Boswas Group, which the MIT License does not cover
([LICENSES/](LICENSES/README.md)). Security reports: [SECURITY.md](SECURITY.md).
Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).
