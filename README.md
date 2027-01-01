<p align="center">
  <img src="docs/readme/header.png" alt="Boswas Group presents Boswas OS: the desktop OS for developers, students, security people and everyone else. v3 Alpha (3.0~alpha1), Debian 13, a Wayland desktop in Rust, AI agents built in, MIT License" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v3%20Alpha%20%C2%B7%203.0~alpha1-C6A1FF?labelColor=0C0C0E" alt="Version v3 Alpha, 3.0~alpha1">
  <img src="https://img.shields.io/badge/base-Debian%2013%20trixie-A81D33?logo=debian&logoColor=white&labelColor=0C0C0E" alt="Base: Debian 13 trixie">
  <img src="https://img.shields.io/badge/desktop-Rust%20%C2%B7%20Wayland-C6A1FF?logo=rust&logoColor=white&labelColor=0C0C0E" alt="Desktop: Rust and Wayland">
  <img src="https://img.shields.io/badge/AI%20agents-built%20in-C6A1FF?labelColor=0C0C0E" alt="AI agents built in">
  <img src="https://img.shields.io/badge/license-MIT-A8A8A8?labelColor=0C0C0E" alt="License: MIT">
  <img src="https://img.shields.io/badge/status-alpha-FFC24F?labelColor=0C0C0E" alt="Status: alpha">
</p>

<p align="center">
  <b>Familiar like Windows 11. Built for the terminal. Private by default.</b><br>
  A complete desktop OS on Debian 13, with its own desktop, apps, app store and AI agent support,
  free for anyone to use.
</p>

<p align="center">
  <a href="#-made-for-how-you-work">Who it's for</a> ·
  <a href="#%EF%B8%8F-boswas-store">Boswas Store</a> ·
  <a href="#-ai-agents-on-your-desktop">AI agents</a> ·
  <a href="#-try-it">Try it</a> ·
  <a href="#%EF%B8%8F-build-it">Build it</a> ·
  <a href="#-status">Status</a>
</p>

> [!WARNING]
> **Boswas OS v3 Alpha (3.0~alpha1) is not production-ready.** It has run on one real
> laptop (from the Live USB) and in virtual machines. Releases are not signed yet, and the
> update server is not set up. See [Status](#-status).

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/desktop-start.png" alt="The Boswas OS desktop in Onyx: Start open on the floating glass taskbar, the Boswas Lilac wallpaper" width="100%">
  <br><sub><b>3.0~alpha1</b> · The desktop in Platinum Lilac: rounded glass, lilac on Onyx, the Start button is the twin arcs</sub>
</p>

<sub>Every picture here is drawn by Boswas OS's own code in this repository at version 3.0~alpha1.
Those under <a href="#-the-real-iso-started">The real ISO, started</a> come from the image in a virtual
machine, the others from the real compositor, shell and apps of this tree on the compositor's headless back end
(<code>tests/desktop/screens.py</code>), and the boot screen's own renderer. These were taken in a
development container, not on a device: no graphics chip drew them and no system service
answered, and the account, the machine's name and a few apps in Start are the container's.</sub>

---

## 🧭 Made for how you work

| You are | What Boswas OS gives you |
|---------|--------------------------|
| 👩‍💻 **A developer** | A terminal-first desktop. Compilers, Python environments, Node.js, git-lfs, ripgrep, tmux and shellcheck are in the image. Go, Rust, Java, Podman, Neovim and more are one click away in Boswas Store. Wayland, Xwayland, containers and Windows programs all run side by side |
| 🤖 **Working with AI** | Claude Code, Gemini CLI and Codex install from Boswas Store with their makers' installers. The **Boswas Agent Connector** (`boswas mcp`) lets them read the device and, if you allow it, change it, each change behind your password |
| 🎓 **A student** | GeoGebra, Octave, Jupyter, R, TeXstudio, Stellarium and more in one collection. LibreOffice opens Microsoft Office files by default. Web apps cover Outlook, Teams and Google Workspace |
| 🛡️ **In security** | Nmap, Wireshark, John, hashcat, sqlmap, Gobuster, YARA and more in a collection. The OS itself has AppArmor, nftables, auditd, TPM disk encryption and Secure Boot, and `boswas status` checks it |
| 🙂 **Everyone else** | It looks and works like Windows 11: Start, a taskbar with search, quick settings and Settings in familiar places. VLC, GIMP, OBS and KeePassXC are a click away, and nothing is sent anywhere without you |

## 🖥️ The desktop, in Platinum Lilac

Boswas OS's own Wayland desktop, written in Rust, wears one palette: **Platinum Lilac**. The dark
scheme is **Onyx** (Obsidian, Graphite and Gunmetal with Pearl White text), the light one is
Frost White with Carbon Black, and the accent is Pastel Indigo, a light fill with dark ink on it.
The logo is the **twin arcs**, two leaning arches, and the Start button is that mark. There are
no squares anywhere: the taskbar floats as rounded glass, panels are rounded glass, buttons are
pills and icon buttons are round. Every system icon is drawn in one style, in lilac, brushed
silver, carbon and white; other vendors' applications keep their own icons. The typeface is Inter
throughout. The layout follows Windows 11, with ideas from macOS, ChromeOS and Android.

Motion is one family: things arrive in 180 ms and leave in 120, nothing overshoots, and every
animation is drawn once per frame of the display, whatever its rate. Each monitor runs at its
highest refresh rate, and no part of the desktop assumes 60 Hz. What that costs was measured with
the software renderer only (see [Status](#-status)); "Reduce motion" turns all of it off.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/quick-settings.png" alt="Quick settings with pill tiles"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/notification-centre.png" alt="The notification centre"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Quick settings: Android-like pill tiles, split pills for Wi-Fi and Bluetooth, glass sliders (the network, the headphones, the music and the battery are the shell's simulated services, not a device's)</sub></td>
    <td><sub><b>3.0~alpha1</b> · The notification centre and calendar, on rounded glass</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/desktop-light.png" alt="The light theme"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/window-frames.png" alt="Window frames"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Light: deep lilac ink on Frost White glass</sub></td>
    <td><sub><b>3.0~alpha1</b> · Window frames: round corners, pill buttons (red to close), a lilac edge on the focused window</sub></td>
  </tr>
</table>


## ⚡ A boot screen drawn in code

There's no picture file: the boot screen draws the twin arcs from their geometry, at your
display's own size and at its refresh rate. Each arch is drawn from its left foot to its right,
then a soft light behind them breathes while the system starts. At shutdown the mark leaves the
way it came. The disk unlock prompt keeps the same look.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/boot-animation.gif" alt="The boot animation: the two arches are drawn in, a soft light breathes, then the sign-off"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/boot-unlock.png" alt="The disk unlock prompt"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Start-up and shutdown, frames from the boot screen's own renderer</sub></td>
    <td><sub><b>3.0~alpha1</b> · Unlocking an encrypted disk when the TPM can't</sub></td>
  </tr>
</table>

## 💿 The real ISO, started

The image itself, built from this repository and started in a virtual machine (QEMU, Secure Boot
on, no graphics chip, so without the live blur): from the stick to an installed, encrypted system.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/iso-boot-menu.png" alt="The boot menu of the ISO under Secure Boot"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/iso-live-desktop.png" alt="The live session's desktop, started from the ISO"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · The ISO's boot menu. Under Secure Boot GRUB has one font, its own</sub></td>
    <td><sub><b>3.0~alpha1</b> · The live session, started from a USB stick</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/iso-about.png" alt="Settings, About, in the live session"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/iso-windows-notepad.png" alt="A Windows program, Notepad, on the Boswas desktop"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Settings › About: the build of 1 January 2027</sub></td>
    <td><sub><b>3.0~alpha1</b> · Windows' Notepad (Wine's), in its own sandbox</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/iso-unlock.png" alt="The installed system asks for the disk's passphrase"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/iso-login.png" alt="The login screen of the installed system"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Installed, encrypted: the first start asks for the passphrase</sub></td>
    <td><sub><b>3.0~alpha1</b> · The login screen of the installed system</sub></td>
  </tr>
</table>

## 🛍️ Boswas Store

The app store is an app of its own. **Discover** has collections for AI agents, developers,
security, students and everyday use. **Web** is a private browser inside the Store, starting at
DuckDuckGo: find an app on its maker's site, download it, and the Store installs it the safe way
for its kind. **Downloads** keeps what you got.

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/store-discover.png" alt="Boswas Store: Discover" width="100%">
  <br><sub><b>3.0~alpha1</b> · Discover: AI agents first, then collections for developers, security, students and everyday use (taken in a checkout, where the Agent Connector isn't installed, and the card says so)</sub>
</p>

| You download | Boswas Store installs it with |
|--------------|-------------------------------|
| A Debian package (`.deb`) | The package manager, after a warning that its origin isn't verified, with the administrator's password |
| A Windows program (`.exe`, `.msi`) | The Compatibility Manager, in a sandbox of its own (Wine, bubblewrap, AppArmor) |
| An Android app (`.apk`) | Waydroid, after the app is checked |
| An AppImage | Your Applications folder and Start |
| From a collection | Debian's signed repositories (packages) or the maker's installer in Boswas Terminal (AI agents) |

## 🤖 AI agents on your desktop

Claude Code, Gemini CLI and Codex work in Boswas Terminal like anywhere else. With the **Boswas
Agent Connector** they can also work with the device. **Off** until you turn it on; then
**Read** (the device's state, hardware, apps and logs; opening apps and Settings) or **Admin**
(also changes, each with the administrator's password, the command shown). An agent never gets a
password or a recovery key, and everything it asks for is logged.

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/ai-agents.png" alt="boswas agents and boswas mcp in Boswas Terminal" width="100%">
  <br><sub><b>3.0~alpha1</b> · In Boswas Terminal: <code>boswas agents read</code>, then the tools the connector offers at Read (a checkout, so the device's policy file is missing and the answer says so). Settings › Privacy & security › AI agents sets the same</sub>
</p>

```sh
boswas agents admin                     # or: interact, read, off; --for 2h ends it by itself
claude mcp add boswas -- boswas mcp     # Claude Code; Boswas Store's Connect button does this
```

## 🔍 Search, private by default

The search box on the taskbar, or **Super+S**, searches apps, Settings pages and commands on the
computer. Nothing you type leaves it. The web is one choice in the results, and it's
DuckDuckGo, which is also the default in Firefox ESR and Chromium.

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/start-search.png" alt="Start search" width="100%">
  <br><sub><b>3.0~alpha1</b> · Start search: apps, Settings, the web through DuckDuckGo, and running a command</sub>
</p>

## 🔐 Sign-in and disk encryption

The installer encrypts the disk, and the **TPM unlocks it** at start-up. A **48-digit recovery
key**, shown once, opens it if the TPM refuses. Sign-in supports work and school accounts (Active
Directory, Samba AD, Entra Domain Services, FreeIPA), and the screen reader works on the sign-in
screen too.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/lock-screen.png" alt="The lock screen"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/sign-in.png" alt="The sign-in screen"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · The lock screen, on the Boswas Lilac wallpaper</sub></td>
    <td><sub><b>3.0~alpha1</b> · Signing in, with the other accounts (those of the container the picture was taken in)</sub></td>
  </tr>
</table>

## ⚙️ Settings: Boswas Control Center

Laid out like Windows 11's Settings: networks, Bluetooth, printers and scanners, displays, sound,
power, personalization, the taskbar and Start, apps and web apps, accounts, privacy and security,
AI agents, accessibility and Boswas Update. Lilac is the default accent, and nine others are a
click away.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/control-center-colours.png" alt="Settings: Colours"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/control-center-taskbar.png" alt="Settings: Taskbar"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Personalization › Colours: dark or light, the accent, transparency</sub></td>
    <td><sub><b>3.0~alpha1</b> · Personalization › Taskbar: search box, widgets, Task View, alignment</sub></td>
  </tr>
</table>

## 📖 Boswas Docs: the guide on the device

How to use every part of the system, as an app of its own: 34 chapters on the desktop, each
application, Settings, software, security and privacy, and troubleshooting, with one chapter that
says plainly what Boswas OS does not do yet. Search covers the whole guide. A link opens the page
of Settings or the app it names. **F1 in any Boswas app opens the chapter about that app.** It
needs no network and keeps nothing of what you read; `boswas-docs --print files` prints a chapter
on a console.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/docs-home.png" alt="Boswas Docs: every chapter by group"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/docs-search.png" alt="Boswas Docs: a search over the whole guide"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Boswas Docs: the chapters, by group</sub></td>
    <td><sub><b>3.0~alpha1</b> · Search finds the section and shows a line of it</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/docs-article-light.png" alt="Boswas Docs: a chapter in the light theme"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/start-docs-pinned.png" alt="Start with Boswas Docs pinned"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · A chapter, its sections beside it, in the light theme</sub></td>
    <td><sub><b>3.0~alpha1</b> · Pinned in Start for a new account</sub></td>
  </tr>
</table>

## 🧰 Tools that got better

Terminal splits a tab into panes, each with its own shell (Alt+Shift+Plus and Alt+Shift+Minus).
Text Editor colours code in twenty languages. Uninstall in Start goes straight to the app in
Settings. The notification centre keeps what it held when the desktop shell restarts.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/terminal-panes.png" alt="Terminal with three panes"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/text-editor-highlighting.png" alt="Text Editor colouring a Python file"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Terminal: three panes in one tab</sub></td>
    <td><sub><b>3.0~alpha1</b> · Text Editor: a Python file</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/settings-installed-app.png" alt="Settings at one application, as Start's Uninstall opens it"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/notification-centre-and-calendar.png" alt="The notification centre and the calendar"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Start's Uninstall opens Settings at that app; nothing is removed until you confirm</sub></td>
    <td><sub><b>3.0~alpha1</b> · The notification centre and the calendar</sub></td>
  </tr>
</table>

<sub>Like every picture here, these were taken with <code>tests/desktop/screens.py</code>, without a
graphics chip and without system services. They show the layout and the drawing, not a device.</sub>

## ⌨️ Type in your language, with or without a keyboard

**An input method** types the languages a keyboard layout alone can't: Hindi and the other Indian
languages by sound, and many more (fcitx5 with m17n's tables). You turn it on in Settings >
Bluetooth & devices > Keyboard, and Ctrl+Space switches to it and back. The desktop itself starts
it and keeps it away from where it has no business: it isn't started on the sign-in screen, gets
no key while the session is locked, and isn't turned on for a password field.

**An on-screen keyboard** is part of the desktop, for a pointer or a touch screen: turn it on in
Settings > Accessibility > Keyboard, or press Super+Ctrl+O. Its keys are those of your keyboard
layout, and shortcuts work from it. The lock and sign-in screens have it too: touch the screen, or
click the keyboard button there. A password's keys don't light up as you type them.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/on-screen-keyboard.png" alt="The on-screen keyboard under a maximised Text Editor"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/input-method-hindi.png" alt="Hindi typed by sound into Text Editor"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · The on-screen keyboard: the taskbar stands on it, windows end above it</sub></td>
    <td><sub><b>3.0~alpha1</b> · "namaste duniya" typed on a US keyboard arrives as Hindi</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/settings-input-methods.png" alt="Settings: Keyboard, Input methods"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/input-method-candidates.png" alt="The input method's candidate window under the text cursor"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Settings › Keyboard › Input methods: off until you turn it on</sub></td>
    <td><sub><b>3.0~alpha1</b> · The choices for what was typed, under the text cursor</sub></td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/3.0-alpha1/lock-screen-keyboard.png" alt="The lock screen with its on-screen keyboard, four characters of a password typed" width="100%">
  <br><sub><b>3.0~alpha1</b> · The lock screen with its keyboard: the keys of a password don't show which ones were pressed</sub>
</p>

## 🗂️ Recent files, the taskbar on top, a proxy, a pause for updates

Start shows the files you opened last, and Files, Text Editor, Document Viewer, Photos, Media
Player and Archive Manager add to that list; one switch turns the showing and the remembering
off. The taskbar can sit at the top of the screen. Settings sets a proxy for your own programs
without an administrator, and pauses updates for up to five weeks: the pause ends by itself, and
an AI agent can end one but never start one. Boswas AI has a window beside `boswas ai chat`.
Document Viewer writes highlights and notes into PDF files.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/start-recent-files.png" alt="Start with recently opened files under Recommended"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/taskbar-top.png" alt="The taskbar at the top, Files maximised under it"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Start: the files opened last, under Recommended</sub></td>
    <td><sub><b>3.0~alpha1</b> · The taskbar at the top edge</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/settings-proxy.png" alt="Settings: Network and internet, Proxy"></td>
    <td width="50%"><img src="docs/screenshots/3.0-alpha1/boswas-ai-window.png" alt="Boswas AI's window where no model is set up yet"></td>
  </tr>
  <tr>
    <td><sub><b>3.0~alpha1</b> · Network & internet › Proxy: your own setting</sub></td>
    <td><sub><b>3.0~alpha1</b> · Boswas AI's window before a model is set up: it says what to run and starts nothing</sub></td>
  </tr>
</table>

<sub>These pictures were taken the same way, on the headless back end. The input method in them
is fcitx5 5.1.7 of the development container, not Debian 13's. None of this has run on a device, in
an image or through a package build yet
(<a href="docs/reports/2026-12-29-gui-maturity.md">what was shown and what was not</a>).</sub>

## 🧩 Windows and Android apps

**Windows programs** (64-bit and 32-bit) run under Wine 10, each in its own sandbox with its own
prefix, a bubblewrap sandbox and an AppArmor profile. Install them from Boswas Store, with "Run
with Boswas", or in the Compatibility Manager, which also tests an installer and writes a
compatibility report. **Android apps** run in Waydroid once you turn it on; an APK from the
Store's browser is checked before it's installed. Google Play isn't offered.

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
| QEMU with Secure Boot | `BOS-3.0~alpha1-20270101T020025Z` | 2027-01-01 | The boot menu, the live session, Settings, the apps, all eleven looks, lock and login screens, a clean shutdown with the computer's own disk untouched, and an encrypted installation without internet, up to the sign-in. The image of four hours earlier also ran 64- and 32-bit Windows programs and was managed from the Control Plane |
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
boswas agents read               # let AI agents read this device (off until you choose)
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
  <br><sub><b>3.0~alpha1</b> · <code>./build.sh --help</code> in Boswas Terminal</sub>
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
| Desktop | `boswas-desktop`: `boswas-compositor` (Wayland, Rust on Smithay, Xwayland for X11 apps), `boswas-shell` (taskbar, Start, quick settings, notifications, lock and sign-in screens), eleven presets |
| Boot | GRUB for BIOS and UEFI, Debian's signed shim and kernel for Secure Boot, the Boswas boot screen (`boswas-bootsplash`, Rust, the mark drawn and animated from its geometry) |
| Apps | `boswas-apps` (PySide6, on the Boswas Qt toolkit), Firefox ESR, LibreOffice, Thunderbird, Chromium (on Wayland), CUPS, SANE, Orca |
| App store | **Boswas Store** (`boswas-store`): collections, AI agents, a private browser that installs what it downloads |
| Settings | `boswas-control-center`, with Security and Update Centers; `boswas-sysops`, the one privileged helper, with a fixed list of operations, each needing the administrator's password and each logged |
| Developer | build-essential, Python venv and pip, pipx, Node.js and npm, git and git-lfs, jq, ripgrep, fd, tmux, shellcheck |
| Security | nftables, AppArmor, auditd, kernel hardening, automatic updates, TPM disk unlock with a recovery key, a hardening benchmark mapped to the CIS sections |
| Compatibility | Wine 10 (64- and 32-bit) in sandboxes, Flatpak from approved remotes, AppImage, Waydroid |
| Management (optional) | `boswas-device-agent` and the Boswas Control Plane: enrollment, signed policies, inventory, typed remote commands, audit, a web dashboard with single sign-on |
| AI | `boswas mcp`, the Boswas Agent Connector (MCP), off by default |
| Design | Platinum Lilac: the twin arcs, Onyx and Light, a lilac accent, rounded glass, Inter, the Boswas Prism icons and cursors, all from one token file |

Every decision, from the base to the last fix, is recorded in
[docs/architecture/decisions.md](docs/architecture/decisions.md) (ADR-0001 to ADR-0107).

## 🧭 Status

**Works today:** the image builds from Debian 13's own mirrors in the builder container, and 434
checks of the finished ISO pass. In QEMU with Secure Boot it starts from a USB stick, runs
Windows programs in their sandbox, is managed from the Control Plane, and installs encrypted
without internet ([the results](docs/architecture/verification.md)). An earlier image also
unlocked its disk with a TPM there, and an earlier Live USB has run on a Dell G15 5520 with
Secure Boot on. The desktop, the apps and Settings pass thousands of automated tests: the
compositor 274, the shell 410, the boot screen 209, Control Center 981, the Qt toolkit 324, the
apps 2,930 in 18 suites, and others. Since the GUI maturity review of 29 December 2026 the apps
and Settings are also checked for layouts that hold on the smallest screen and at 200 % text, and
for windows that follow a change of the text size while they are open
([where each of its 33 subsystems stands](docs/reports/2026-12-29-gui-maturity.md)).

**Still open:**

- **Hardware:** one laptop tried, from the Live USB only; installation, sound, the camera,
  external monitors, sleep and battery on real hardware are not tried yet. Boswas Store
  and the fixes since that run are in the new image, which the laptop hasn't started yet.
- **The Platinum Lilac look and 120 Hz:** the new palette, logo, icons, boot screen and motion
  have run in tests, on a headless desktop and, since 1 January 2027, from the real ISO in QEMU,
  always with the software renderer. No graphics chip and
  no 120 Hz display has shown them yet, so no frame rate is promised: a 60 Hz
  panel shows 60 frames a second. In the software measurements every measured action stayed
  inside the 8.3 ms of a 120 Hz frame at 1920x1080 except four frames of Task View's full-screen
  fade; at 3840x2160 that fade took about 25 ms a frame, and a few frames of minimising a
  window, of a selection band and of dragging a window ran over too
  ([the tables](docs/architecture/verification.md)).
- **Since the last image:** the input method, the on-screen keyboard, recent files in Start, the
  taskbar at the top, the proxy, the pause for updates, Boswas AI's window and notes in PDF files
  have run in tests and on a headless desktop only. They are in the image of 1 January 2027,
  and nobody has used them on a device yet. The same goes for the on-screen keyboard of the lock and sign-in screens: a stand-in for
  the login service received the password typed on it, but no real sign-in or unlock has been
  done with it. The boot screen's prompt for a disk passphrase still needs a real keyboard.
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
| The `boswas` command, AI agents | [docs/administration/cli.md](docs/administration/cli.md) · [ADR-0078](docs/architecture/decisions.md#adr-0078-ai-agents-on-boswas-os-the-boswas-agent-connector) |
| Boswas Store | [ADR-0084](docs/architecture/decisions.md#adr-0084-boswas-store-an-app-store-of-its-own-with-a-browser) · [boswas-store(1)](packages/boswas-control-center/man/boswas-store.1) |
| The brand: logo, colours, type | [desktop/branding/README.md](desktop/branding/README.md) |
| The privileged helper | [docs/administration/sysops.md](docs/administration/sysops.md) |
| Windows and Android apps | [docs/compatibility/README.md](docs/compatibility/README.md) · [docs/android/README.md](docs/android/README.md) |
| Device management | [device-management/README.md](docs/device-management/README.md) · [control-plane.md](docs/device-management/control-plane.md) |
| Design system (Platinum Lilac) | [desktop/ui/README.md](desktop/ui/README.md) · [the Qt toolkit](desktop/ui/qt/README.md) · [the boot screen](packages/boswas-bootsplash/README.md) |
| Changes | [CHANGELOG.md](CHANGELOG.md) |

## ⚖️ License

Boswas OS's own code is under the **[MIT License](LICENSE)**, copyright 2026 Boswas Group. The
Boswas OS and Boswas Group names and logos are trademarks of Boswas Group, and the MIT License
doesn't cover them ([LICENSES/](LICENSES/README.md)). Boswas OS is based on Debian: every Debian
package keeps its own licence (`/usr/share/doc/*/copyright` on every device), and every build
writes the image's sources next to it.

Security reports: [SECURITY.md](SECURITY.md) · Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)

<p align="center"><sub>Made by <b>Boswas Group</b> · Boswas OS v3 Alpha (3.0~alpha1)</sub></p>
