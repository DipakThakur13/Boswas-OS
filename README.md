<p align="center">
  <img src="docs/readme/header.png" alt="Boswas Group presents Boswas OS: a desktop operating system for everyone, v3 Alpha (3.0~alpha1), built on Debian 13" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v3%20Alpha%20%C2%B7%203.0~alpha1-7C5CFF" alt="Version v3 Alpha, 3.0~alpha1">
  <img src="https://img.shields.io/badge/base-Debian%2013%20trixie-A81D33?logo=debian&logoColor=white" alt="Base: Debian 13 trixie">
  <img src="https://img.shields.io/badge/desktop-Rust%20%C2%B7%20Wayland-D9B26E?logo=rust&logoColor=white" alt="Desktop: Rust and Wayland">
  <img src="https://img.shields.io/badge/license-MIT-2EA043" alt="License: MIT">
  <img src="https://img.shields.io/badge/status-alpha-F59E0B" alt="Status: alpha">
</p>

<p align="center">
  <b>Familiar like Windows 11. Private by default. Built on Debian 13.</b><br>
  Its own desktop, apps and settings, written for it, and free for anyone to use.
</p>

<p align="center">
  <a href="#-try-it">Try it</a> ·
  <a href="#-whats-inside">What's inside</a> ·
  <a href="#%EF%B8%8F-build-it">Build it</a> ·
  <a href="#-status">Status</a> ·
  <a href="#-documentation">Documentation</a>
</p>

> [!WARNING]
> **Boswas OS v3 Alpha (3.0~alpha1) is not production-ready.** It has run on one real
> laptop (from the Live USB) and in virtual machines. Releases are not signed yet, and the
> update server is not set up. See [Status](#-status).

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/start-and-taskbar-search.png" alt="The Boswas OS desktop with Start open and the search box on the taskbar, version 3.0~alpha1" width="100%">
  <br><sub><b>Boswas OS 3.0~alpha1</b>: Start, and the search box beside it on the taskbar.</sub>
</p>

<sub>Every picture in this README is drawn by Boswas OS's own code in this repository (the
desktop's, the settings' and the apps' picture tests) at version 3.0~alpha1. The person, the
apps and the times in them are sample data, not a real device.</sub>

---

## ✨ Highlights

| | |
|---|---|
| 🖥️ **A desktop of its own** | Its own Wayland compositor, taskbar, Start, quick settings, lock and sign-in screens and boot screen, written in Rust. Fluent design with Boswas's own colours, icons and typeface. |
| 🪟 **Feels like Windows 11** | Start, the taskbar with search, snap layouts, Task View, Alt+Tab, the Windows shortcuts, and Settings laid out like Windows 11's. |
| 🔒 **Private by default** | Search stays on the computer until you choose the web, and then it's DuckDuckGo. Nothing is sent to Boswas Group from a device nobody enrolled. |
| 🛡️ **Secure** | Disk encryption that the TPM unlocks, with a 48-digit recovery key (like BitLocker). Secure Boot, AppArmor, a firewall, and signed updates. |
| 🧩 **Runs your apps** | Linux apps, Windows apps in sandboxes (Wine), Android apps on request (Waydroid), and websites as apps. |
| 🤖 **Ready for AI agents** | Claude Code, Gemini CLI, Codex and other agents can work with the device. It's off until you turn it on, and every admin change needs your password. |

---

## 🖥️ The desktop

A taskbar that centres its apps or lines them up on the left. Start, with pinned, recommended and
all apps. Quick settings for Wi-Fi, Bluetooth, sound, brightness, night light and the power mode.
Notifications with a calendar and do-not-disturb. Glass that blurs what lies behind it. Icons
that grow under the pointer, with no square behind them. Every window has minimize, maximize and
close.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/quick-settings.png" alt="Quick settings, Boswas OS 3.0~alpha1"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/lock-screen.png" alt="Lock screen, Boswas OS 3.0~alpha1"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Quick settings: Wi-Fi, Bluetooth, night light, the power mode, brightness, volume, what's playing</sub></td>
    <td><sub><b>3.0~alpha1</b> · The lock screen</sub></td>
  </tr>
</table>

## 🔍 Search, private by default

The search box on the taskbar, or **Super+S**, searches apps, Settings pages and commands on the
computer. Nothing you type leaves it. The web is one choice in the results: **Search DuckDuckGo
for “…”** opens your browser on DuckDuckGo's results. DuckDuckGo is also the default search
engine in Firefox ESR and Chromium, and each person can change it.

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/start-search.png" alt="Start searching for 'fire': Firefox ESR, Security, and Search DuckDuckGo for 'fire', Boswas OS 3.0~alpha1" width="85%">
  <br><sub><b>3.0~alpha1</b> · Start search: apps, Settings, the web through DuckDuckGo, and running a command</sub>
</p>

## 🔐 Sign-in, start-up and disk encryption

The boot screen draws the Boswas mark from vector outlines at your display's own size. The
installer encrypts the disk, and from then on the **TPM unlocks it** at start-up. A **48-digit
recovery key**, shown once, opens it if the TPM refuses (after a firmware change, for example).
Managed devices can back the key up to the organisation's Control Plane. Sign-in supports
work and school accounts (Active Directory, Samba AD, Entra Domain Services, FreeIPA), and the
screen reader works on the sign-in screen too.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/boot.png" alt="Boot screen, Boswas OS 3.0~alpha1"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/boot-recovery-key.png" alt="Recovery key prompt, Boswas OS 3.0~alpha1"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Starting up</sub></td>
    <td><sub><b>3.0~alpha1</b> · The recovery key, when the TPM refuses</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/screenshots/3.0-alpha1/sign-in.png" alt="Sign-in screen, Boswas OS 3.0~alpha1"></td>
  </tr>
  <tr>
    <td colspan="2"><sub><b>3.0~alpha1</b> · Signing in, with the other accounts and "Other user" for a domain account</sub></td>
  </tr>
</table>

## ⚙️ Settings: Boswas Control Center

Laid out like Windows 11's Settings: eleven categories, search, and Home. It covers networks
(Wi-Fi, 802.1X, VPNs), Bluetooth, printers and scanners, displays, sound, power, personalization,
the taskbar and Start, apps and web apps, accounts, privacy and security, accessibility, and
Boswas Update. Software, security and update centers sit alongside.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/control-center-colours.png" alt="Control Center, Personalization > Colours, Boswas OS 3.0~alpha1"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/control-center-taskbar.png" alt="Control Center, Personalization > Taskbar, Boswas OS 3.0~alpha1"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Personalization: dark or light, the accent colour, transparency</sub></td>
    <td><sub><b>3.0~alpha1</b> · The taskbar: search box, widgets, Task View, alignment</sub></td>
  </tr>
</table>

## 📁 Apps

Boswas's own apps: **Files, Terminal, Text Editor, Calculator, Photos, Document Viewer, Archive
Manager, Media Player, Camera, Clock, Calendar, Snipping Tool, Weather, Scanner and Task
Manager**. Alongside them: Firefox ESR, LibreOffice (Office formats by default), Thunderbird and
Chromium. Any website can become an app of its own, with its own window, its own place in Start
and its own sign-in, and it shows the icon its website publishes.

<table>
  <tr>
    <td width="33%"><img src="docs/screenshots/3.0-alpha1/files.png" alt="Files, Boswas OS 3.0~alpha1"></td>
    <td width="33%"><img src="docs/screenshots/3.0-alpha1/calendar.png" alt="Calendar, Boswas OS 3.0~alpha1"></td>
    <td width="33%"><img src="docs/screenshots/3.0-alpha1/task-manager.png" alt="Task Manager, Boswas OS 3.0~alpha1"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Files</sub></td>
    <td><sub><b>3.0~alpha1</b> · Calendar</sub></td>
    <td><sub><b>3.0~alpha1</b> · Task Manager</sub></td>
  </tr>
  <tr>
    <td colspan="3"><img src="docs/screenshots/3.0-alpha1/control-center-web-apps.png" alt="Web apps in Control Center, Boswas OS 3.0~alpha1"></td>
  </tr>
  <tr>
    <td colspan="3"><sub><b>3.0~alpha1</b> · Web apps: Outlook, Teams, Word, Excel, PowerPoint, OneDrive, Gmail, Google Docs, Meet, Zoho or any secure website</sub></td>
  </tr>
</table>

## 🧩 Windows and Android apps

**Windows apps** (64-bit and 32-bit) run under Wine, each in its own sandbox: its own prefix, a
bubblewrap sandbox and an AppArmor profile. You can install them with "Run with Boswas" or with
Compatibility Manager, which also tests an installer and writes a compatibility report.
**Android apps** run in Waydroid once you turn it on; Google Play is not offered.

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/compatibility-manager.png" alt="Compatibility Manager dashboard, Boswas OS 3.0~alpha1" width="85%">
  <br><sub><b>3.0~alpha1</b> · Compatibility Manager: the Windows apps, the sandbox's health and recent activity</sub>
</p>

## 🤖 AI agents (opt-in)

The **Boswas Agent Connector** (`boswas mcp`) lets any MCP agent work with the device: Claude
Code, Gemini CLI, Codex and others. It's **off until you turn it on**:

- `boswas agents read`: agents may read the device's state, hardware, apps and logs, and open apps and Settings.
- `boswas agents admin`: agents may also ask to change the system. Each change asks for the administrator's password and shows what will run.

The connector never hands an agent a recovery key or a password. Every call is logged so you can
see it. An organisation can limit or forbid it per device.

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/ai-agents.png" alt="boswas agents admin and the connector's tools, in Terminal" width="90%">
  <br><sub><b>3.0~alpha1</b> · Real output of these two commands, drawn as Boswas Terminal</sub>
</p>

```sh
boswas agents admin                     # or: read, off
claude mcp add boswas -- boswas mcp     # Claude Code; Gemini CLI and Codex: docs/administration/cli.md
```

## 🔄 Updates, like Windows Update

Devices check one HTTPS server every day and install updates in the background. They never
restart by themselves. **Settings › Boswas Update** shows what came and checks for updates on
request. Updates move through three channels, like Windows Insider rings: `dev`, then `qa`,
then `stable`. Every update is signed, and a device accepts only Boswas's key.

```mermaid
flowchart LR
    A[Build the packages] --> B[Sign: dev channel]
    B --> C[(Update server<br>any HTTPS host)]
    C --> D[dev devices]
    B -. promote, re-sign .-> E[qa]
    E -. promote, re-sign .-> F[stable]
    E --> C
    F --> C
    C --> G[Everyone's devices<br>install daily]
```

The server is plain files on any web host, and nothing runs on it. Setting it up, publishing and
weekly re-signing: [docs/deployment/update-server.md](docs/deployment/update-server.md). *The
server is not set up yet, so devices get Debian's security updates until it is.*

## 💻 Tested hardware

| Computer | Build | Date | Result |
|----------|-------|------|--------|
| **Dell G15 5520** (Intel CPU, NVIDIA graphics, 15.6" 1920 × 1080 at 125 %) | `BOS-3.0~alpha1-20261207T141203Z`, Live USB | 2026-12-08 | Started with **Secure Boot on**. The desktop drew on the graphics chip. Chromium, Settings and Terminal ran. The hardware report found 0 blockers. Keyboard backlight, function keys, touchpad and lid sleep/wake worked. **Tested, not certified.** |
| QEMU with Secure Boot and a software TPM | `BOS-3.0~alpha1-20261206T190105Z` | 2026-12-06 | Live session, an encrypted installation on NVMe, TPM unlock, the recovery key |

Certifying a laptop model: [docs/deployment/certification.md](docs/deployment/certification.md)
(`boswas hwreport` writes the report, with no personal data).

## 🚀 Try it

1. Build the ISO ([below](#%EF%B8%8F-build-it)) and write it to a USB stick.
2. Start from it in UEFI mode with **Secure Boot on**.
3. Choose one:
   - **Live session**: user `boswas`, password `live`. Nothing is saved.
   - **Install Boswas OS**: a guided, encrypted installation. Note the **recovery key**
     it shows once. From the second start on, the TPM unlocks the disk.

```sh
boswas-info                      # the OS, its build and a compliance summary
boswas-status                    # posture checks: firewall, AppArmor, encryption, updates...
boswas hwreport -o ~/hwreport    # a hardware report for certification
boswas-winapp install ~/Downloads/setup.exe   # a Windows app, in its own sandbox
```

Details: [docs/deployment/installation.md](docs/deployment/installation.md).

## 🛠️ Build it

On Debian 13, or on any computer with Docker or Podman (Windows with Docker Desktop, macOS,
other Linux distributions):

```sh
git clone https://github.com/DipakThakur13/Boswas-OS && cd Boswas-OS
./build.sh            # the ISO, its checksums, manifest, SBOM, and its sources
./test.sh             # static, package, image and boot tests
```

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/build.png" alt="./build.sh --help in Terminal" width="90%">
  <br><sub><b>3.0~alpha1</b> · Real output of <code>./build.sh --help</code>, drawn as Boswas Terminal</sub>
</p>

| Output in `build/output/` | What it is |
|---|---|
| `Boswas-OS-v3-alpha-amd64.iso` | Live and installer ISO (BIOS and UEFI, Secure Boot) |
| `.sha256`, `.manifest.txt`, `.sbom.cdx.json` | Checksum, build facts with every package, software bill of materials |
| `.source-debian.tar`, `.source-live-build.tar`, `.source-boswas.tar.xz`, `.source.sha256` | The image's sources, to publish with it (the GPL requires them) |
| `boswas-control-plane_<version>_all.deb` | The optional management server (not part of the ISO) |

A full build takes 1–2 hours and about 60 GB of free space. `./build.sh --no-source` skips the
sources for quick test builds that stay with you. Details:
[docs/development/building.md](docs/development/building.md).

## 🧱 What's inside

| Area | What it is |
|------|------------|
| Base | Debian 13 "trixie", amd64, Linux 6.12, systemd. Every package that isn't Boswas's is unmodified Debian |
| Desktop | `boswas-desktop`: `boswas-compositor` (Wayland, Rust on Smithay, Xwayland for X11 apps), `boswas-shell` (taskbar, Start, quick settings, notifications, lock and sign-in screens), ten presets |
| Boot | GRUB for BIOS and UEFI, Debian's signed shim and kernel for Secure Boot, the Boswas boot screen (`boswas-bootsplash`, Rust) |
| Apps | `boswas-apps` (PySide6, on the Boswas Qt toolkit), Firefox ESR, LibreOffice, Thunderbird, Chromium, CUPS, SANE, Orca |
| Settings | `boswas-control-center`, with the Software, Security and Update Centers; `boswas-sysops`, the one privileged helper, with a fixed list of operations, each needing the administrator's password and each logged |
| Security | nftables, AppArmor, auditd, kernel hardening, automatic updates, TPM disk unlock with a recovery key, a hardening benchmark mapped to the CIS sections |
| Compatibility | Wine 10 (64- and 32-bit) in sandboxes, Flatpak from approved remotes, AppImage, Waydroid |
| Management (optional) | `boswas-device-agent` and the Boswas Control Plane: enrollment, signed policies, inventory, typed remote commands, audit, a web dashboard with single sign-on |
| AI | `boswas mcp`, the Boswas Agent Connector (MCP), off by default |
| Design | Boswas UI v3: Fluent, the Prism colours, the Boswas Prism icons and cursors, Inter and Orbitron, all from one token file |

Every decision, from the base to the last fix, is recorded in
[docs/architecture/decisions.md](docs/architecture/decisions.md) (ADR-0001 to ADR-0081).

## 🧭 Status

**Works today:** the image builds from Debian 13's own mirrors. It has started in QEMU with
Secure Boot and a TPM, and installed there encrypted. Its Live USB has run on a Dell G15 5520
with Secure Boot on. The desktop, the apps and Settings pass thousands of automated tests: the
compositor 245, the shell 297, Control Center 853, the apps 2,362, and others.

**Still open:**

- **Hardware:** one laptop tried, from the Live USB only; installation, sound, the camera,
  external monitors, sleep and battery on real hardware are not tried yet. The fixes made since
  that run need a rebuilt image.
- **Releases:** the signing key ceremony and the update server are the owner's next steps.
- **Reviews:** no external security review or penetration test yet (an internal one was
  done); no CIS certification.
- **Gaps:** no HDR, no wireless display casting, Microsoft 365's desktop apps are Windows
  programs (LibreOffice and web apps stand in), and Google Play is not offered.

The full account: [verification.md](docs/architecture/verification.md) and
[known gaps](docs/experience/README.md#known-gaps).

## 📚 Documentation

| Topic | Document |
|-------|----------|
| The Boswas OS experience | [docs/experience/README.md](docs/experience/README.md) |
| Settings, page by page | [docs/experience/control-center.md](docs/experience/control-center.md) |
| Installation · hardware · certification | [installation.md](docs/deployment/installation.md) · [hardware-compatibility.md](docs/deployment/hardware-compatibility.md) · [certification.md](docs/deployment/certification.md) |
| The update server | [docs/deployment/update-server.md](docs/deployment/update-server.md) |
| Building · repository layout | [building.md](docs/development/building.md) · [repository-layout.md](docs/development/repository-layout.md) |
| Architecture · decisions · roadmap | [overview.md](docs/architecture/overview.md) · [decisions.md](docs/architecture/decisions.md) · [roadmap.md](docs/architecture/roadmap.md) |
| What has been verified | [docs/architecture/verification.md](docs/architecture/verification.md) |
| Security · privacy · release signing | [baseline.md](docs/security/baseline.md) · [privacy.md](docs/security/privacy.md) · [release-signing.md](docs/security/release-signing.md) |
| The `boswas` command, AI agents | [docs/administration/cli.md](docs/administration/cli.md) |
| The privileged helper | [docs/administration/sysops.md](docs/administration/sysops.md) |
| Windows and Android apps | [docs/compatibility/README.md](docs/compatibility/README.md) · [docs/android/README.md](docs/android/README.md) |
| Device management | [device-management/README.md](docs/device-management/README.md) · [control-plane.md](docs/device-management/control-plane.md) |
| Design system | [desktop/ui/README.md](desktop/ui/README.md) · [the Qt toolkit](desktop/ui/qt/README.md) · [the boot screen](packages/boswas-bootsplash/README.md) |
| Changes | [CHANGELOG.md](CHANGELOG.md) |

## ⚖️ License

Boswas OS's own code is under the **[MIT License](LICENSE)**, copyright 2026 Boswas Group. The
Boswas OS and Boswas Group names and logos are trademarks of Boswas Group, and the MIT License
doesn't cover them ([LICENSES/](LICENSES/README.md)). Boswas OS is based on Debian: every Debian
package keeps its own licence (`/usr/share/doc/*/copyright` on every device), and every build
writes the image's sources next to it.

Security reports: [SECURITY.md](SECURITY.md) · Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)

<p align="center"><sub>Made by <b>Boswas Group</b> · Boswas OS v3 Alpha (3.0~alpha1)</sub></p>
