# GUI maturity: where each subsystem stands after ADR-0102 (2026-12-29)

**Verdict: not mature by the review's own gate, and it cannot become so in
a development sandbox.** The review of 2026-12-29 ("Boswas OS GUI: from
alpha desktop to a mature operating system experience", 33 subsystem
specifications, baseline `7bc7978`) says it itself: *maturity is evidence,
not feature count*, and its stable-release gate asks for Intel, AMD and
NVIDIA graphics, mixed-DPI monitors, laptop suspend, touch, a 72-hour soak
and a signed release. None of that can be produced here. This round did
what can be done and shown without a device: it closed documented gaps in
code with tests, added the guide the system lacked, and put two kinds of
evidence in place that the review found missing (layouts under large text
and small windows; pictures of the real desktop). ADR-0102 has the detail.

Three kinds of evidence, kept apart:

| Kind | Where it ran |
|------|--------------|
| **Automated** | Unit and integration tests in the development container (Ubuntu 24.04, as root; Python 3.13 with PySide6-Essentials 6.8.3 on Qt's offscreen platform; Rust 1.97 for the tests, 1.85.1 for a type check of the changed crates) |
| **Headless desktop** | The compositor and the shell of the tree on the compositor's headless back end (pixman), with real clients, a session bus of its own and injected keys: `tests/desktop/screens.py` and the shell's end-to-end tests |
| **Physical** | **None.** No graphics chip, no system service (NetworkManager, BlueZ, PipeWire, UPower, logind, polkit), no image build and no boot in this round |

## What this round added

| | What | Evidence |
|--|------|----------|
| Boswas Docs | A guide to the system as an application: 34 chapters, search, links that open the page of Settings or the application they name, F1 from every Boswas application, `boswas-docs --print` on a console | Automated (every link checked against the guide and against the catalogue of Settings; every application of the package has to have a chapter); headless desktop |
| Text Editor | Syntax highlighting for twenty languages; its status bar no longer cut | Automated; headless desktop |
| Terminal | Panes; a question before a very large paste | Automated (real shells on real pseudo-terminals in one test); headless desktop |
| Notifications | The notification centre and the ids applications hold survive a restart of the shell | Automated; headless desktop (the shell killed under the compositor) |
| Start | Uninstall goes straight to the application in Settings | Automated on each side; headless desktop for the page |
| Layout | A check for text that does not fit, widgets that overlap, controls out of reach and windows too large for the smallest screen; run on the toolkit's gallery, every page of Settings, the Compatibility Manager and every application at 100, 150 and 200 % text; what it found fixed, the rest recorded in the tests | Automated |
| Diagnostics | `boswas diagnostics`: a report that is shown before it is saved, with credentials, the person's name and the device's name taken out | Automated |
| Pictures | `tests/desktop/screens.py`: the real desktop on the headless compositor | Headless desktop |

## The 33 subsystems

"Open" names what the review asks for that is still missing, and what it
takes. "Hardware" means: it cannot be closed, or cannot be shown, without
devices.

| # | Subsystem (priority) | In the tree before this round | This round | Open |
|---|----------------------|-------------------------------|------------|------|
| 01 | Product identity and experience architecture (P1) | One token file (`desktop/ui/tokens.json`) with a Rust binding (`boswas-ui`) and a Qt binding (`boswas_fluent`); a component gallery for Qt | The gallery is under the layout check | A GTK theme; the same control compared across shell, Qt and GTK at 100, 150 and 200 % |
| 02 | Typography, spacing and adaptive layout (P1) | The type ramp and text size up to 225 %; no test of a layout under them | The layout check and its tests; controls, rows, panes, tables and titles that cut their text at large size fixed in the toolkit and the applications; a few findings recorded as known in the tests | The Rust shell is not under such a check; real displays; the findings left (Task Manager's performance facts, Calendar's fixed rows, two windows 33 and 68 px wider than the smallest screen at 200 %) |
| 03 | Materials, color and motion (P1) | Glass with contrast held by tests; reduced transparency and motion | – | Frame times with blur on and off on a graphics chip: hardware |
| 04 | Boot, encryption and recovery visuals (P0) | Boot screen and unlock prompts, booted in QEMU (ADR-0072) | The guide explains the recovery key | Wrong passphrase, TPM failure and external displays on hardware |
| 05 | Installer and first-run onboarding (P0) | Debian's installer as its own boot mode, with the Boswas policy; QEMU scenarios | The guide's chapters on the live session and on installing | A guided flow of Boswas's own; several disks, power loss: hardware and a design |
| 06 | Login, lock and user switching (P0) | Implemented (ADR-0028, 0071) | – | Virtual terminals and speech at sign-in on hardware; fingerprint |
| 07 | Desktop workspace and context menus (P1) | Icons on the primary monitor | – | Icons on other monitors, dragging into other programs |
| 08 | Taskbar and system tray (P1) | Bottom edge, pins, previews, hiding | – | Other edges, settings per monitor |
| 09 | Start menu and universal search (P1) | Applications, settings, commands | Uninstall resolves the exact application; Boswas Docs pinned | Recent files and a search in files (an index with consent) |
| 10 | Quick settings and device flyouts (P0) | Implemented against stand-ins of the daemons | – | The real NetworkManager, BlueZ, PipeWire and logind: hardware or a real-daemon virtual machine |
| 11 | Notifications, calendar and widgets (P1) | In memory; gone with a restart of the shell | The centre, the bell's count and the ids survive a restart of the shell, in memory only; expired notifications no longer offer buttons that do nothing | History beyond a sign-in (left out on purpose); the notes under "Found and not fixed" |
| 12 | Window management and multitasking (P0) | Snap layouts, Task View, desktops, tests on the headless back end | – | Mixed DPI, hotplug and full-screen games on hardware; session restore |
| 13 | Graphics, compositor and performance (P0) | Damage tracking; frame costs measured without a graphics chip | – | Input-to-present latency, explicit sync, HDR, an 8-hour stress run: hardware |
| 14 | Displays, scaling and color management (P0) | Arrangement, scale, the fifteen-second rollback | – | Docking, projectors, colour profiles: hardware |
| 15 | Input, touch and internationalization (P1) | Layouts; input-method support in the compositor | – | An input method in the image, an on-screen keyboard, translation catalogues (the desktop's text is English) |
| 16 | Accessibility and inclusive experience (P0) | Screen reader, contrast themes, magnifier, keyboard aids | Large text no longer cuts controls; F1 help in every application | The screen reader on devices, speech at sign-in, braille, contrast themes outside Boswas's own programs |
| 17 | Control Center information architecture (P1) | Eleven categories, search, deep links | A deep link to one application; every page under the layout check | An inventory test of every control with its backend and permission |
| 18 | Network, VPN and Bluetooth settings (P0) | 802.1X, VPNs, PIN pairing against stand-ins | – | Real services; editing the proxy; captive portals |
| 19 | Sound, camera, printing and peripherals (P1) | Pages for each | – | Real devices; a mixer per application |
| 20 | Power, battery and storage settings (P0) | Power mode, battery, storage cleanup | – | An automatic suspend time; 100 suspend cycles: hardware |
| 21 | Personalization, themes and wallpapers (P1) | Presets, accent, taskbar and Start settings | – | Accents per preset in the shell; a wallpaper per monitor |
| 22 | Files and storage workflow (P0) | Background operations with progress, conflicts, undo, the Trash | Files' columns and buttons under large text | Full disk, a drive pulled during a copy: devices |
| 23 | Terminal and text editor (P1) | Tabs, profiles, scrollback; a plain editor | **Panes; syntax highlighting; the large-paste question** | Pane layouts restored at start; more languages by demand |
| 24 | Photos, document viewer and archive manager (P1) | Viewers and archives with path checks | – | Notes in a PDF (Qt PDF cannot write them); its suite could not run here (no Qt PDF module) |
| 25 | Media player, camera and snipping tool (P1) | Implemented | – | Real cameras, missing codecs, the portal |
| 26 | Calculator, clock, calendar and weather (P2) | Implemented; exact arithmetic; alarms summed up after sleep | Their layouts under large text | The guide says what an alarm does not do (wake a sleeping device) |
| 27 | Software Center, updates and app lifecycle (P0) | Store, updates, history | Start's Uninstall | A signed production repository; pausing updates |
| 28 | Windows and Android compatibility UX (P1) | Compatibility Manager, Waydroid by choice | – | A catalogue of certified applications |
| 29 | Portals, sharing and privacy indicators (P0) | Consent, an indicator, a monitor chooser | – | The portal with a browser; sharing one window |
| 30 | Native AI assistant and MCP permission UX (P0) | Closed in ADR-0100 and ADR-0101 (deny by default, typed operations, consent for the log, leases, stop, records) | The guide explains the levels | A window for Boswas AI |
| 31 | Security Center and enterprise experience (P0) | Status from real checks; domain sign-in | – | Entra ID with MFA; certificate lifecycle on a fleet |
| 32 | Reliability, diagnostics and recovery (P0) | The shell supervised with a growing pause; a text sign-in when the desktop cannot start; a broken settings file ignored as a whole | **`boswas diagnostics`** with preview and redaction; the notification centre across a shell restart | A safe graphics mode offered to the person; a reset of settings in Settings; the kill and fill-the-disk tests on a booted system |
| 33 | Testing, performance and release certification (P0) | Unit, protocol and stand-in tests; QEMU boot scenarios | The layout check in every Qt suite; pictures of the headless desktop | Real-daemon virtual machines, a hardware matrix, a soak, signed release evidence |

## Found and not fixed

Things this round's work came across in existing code and left, each
outside what was being changed:

- A live change of Accessibility > Text size reaches open windows only in
  part (labels built by the toolkit keep their size until the application
  starts again), and Clock or Weather restyled from 150 % back to 100 %
  ended with a crash of the interpreter at exit in tests. The cause was not
  found.
- A sender's short expiry ends a notification's banner early, even before
  the person's "Dismiss notifications after" time; the bell's count is not
  lowered when notifications are dismissed or withdrawn.
- "X was uninstalled." in Installed apps is cleared at once by the reload
  that follows (read from the code, not tested).
- Control Center's and the Compatibility Manager's window tests write the
  window's geometry to the home folder of whoever runs them.
- The toolkit's dialog installs an application-wide event filter while it
  is open, which AGENTS.md warns against for Qt Quick items (none of the
  Boswas applications has such items).

## Pictures

`docs/screenshots/3.0-alpha1/` gained eight pictures taken with
`tests/desktop/screens.py` at this revision, at 1440 by 900: Start with
Boswas Docs pinned, Boswas Docs (its first page, a search, a chapter in the
light scheme), Terminal with three panes, Text Editor with a Python file,
Settings at one application as Start's Uninstall opens it, and the
notification centre with the calendar. The scene of quick settings runs the
shell's simulated services; its picture is named so and was not published.
`tests/desktop/README.md` says what such a picture is evidence of and what
it is not.
