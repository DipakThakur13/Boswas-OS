# Changelog

All notable changes to Boswas OS. Versions follow `config/boswas/release.conf`.

## [3.0~alpha1] - 2026-11-16 (Boswas OS v3 Alpha: native Boswas desktop in the Fluent design language, Boswas system applications and settings; cross-platform applications, installer firmware, functional Control Center)

Baseline audit: [docs/reports/2026-11-12-baseline-audit.md](docs/reports/2026-11-12-baseline-audit.md).
Release report: [docs/reports/2026-11-12-release-readiness.md](docs/reports/2026-11-12-release-readiness.md).
Both reports describe the KDE Plasma image of 2026-11-12, before the native
desktop.

**Native Boswas desktop (2026-11-15 and 2026-11-16).** KDE Plasma, KWin,
SDDM and Plymouth are replaced by Boswas components written in Rust: a
Wayland compositor, a shell with lock and login screens, and a boot
screen. A second round gave that desktop the Fluent design language (the
look Windows 11 users know, with Boswas's own colours, icons and
typeface), the functions a desktop needs around its windows
(notifications, quick settings, a tray, screen capture, X11
applications), Boswas's own system applications in place of KDE's, and
native settings. The Wayland protocol stays (applications speak it).
Entries marked *(native desktop)* below belong to this change; they
describe the desktop as it is now, not the first version of 2026-11-15.

**Round 8 (2026-12-06, ADR-0065 to ADR-0069)** closed gaps a buyer listed
when comparing Boswas OS with Windows 11: work and school accounts,
network sign-in, printing, office and mail, a screen reader, and trust in
releases and the fleet. On the merged tree (0fb784b) the desktop
workspace passed 725 Rust tests (11 ignored), the Python suites passed
(Control Center 791, the applications 2,362, the Control Plane 102, the
device agent 118, sysops 149 and the rest) and the static stage 88
checks; its package build, lintian, package stage, image build and boots
had not run yet (they ran after the second batch, below).

**Round 8, second batch (2026-12-06, ADR-0070, ADR-0071)** added device
encryption like BitLocker (TPM unlock, recovery keys with escrow, Secure
Boot required by policy) and displays and sessions (sharp X11
applications on scaled monitors, monitors on a second graphics device,
NVIDIA's kernel mode setting, Switch user, a shortcut editor), and fixed
what an **internal security review** of the first batch found: two high,
five medium and fifteen low issues, none critical, each confirmed and
fixed (two only partly), with the remaining risks in ADR-0065 to
ADR-0069. On the merged tree (1026162) the desktop workspace passed 772
Rust tests (11 ignored), Control Center 826, the Control Plane 121, the
device agent 127, sysops 194, the boot screen 188, the CLI 55 and the
static stage 88 checks; the package build, lintian, package stage, image
build and boots had not run for it yet (they ran next).

**Round 8, the real image (2026-12-06, ADR-0072).** The first image of
the native desktop was built from Debian 13's mirrors (Debian 13.8,
kernel 6.12.118, 1,641 packages, an SBOM of 2,028 components) and booted
from itself in QEMU with Secure Boot (OVMF, Microsoft keys) and a
software TPM 2.0: the Live USB to the desktop, an offline installation on
NVMe with LUKS2 and the recovery key shown once, the first start asking
for the passphrase and sealing the TPM protector, the second start
without a prompt, the recovery key after Secure Boot was turned off,
sealing again, rotation, and neither key nor passphrase in any log. The
boots found two installer bugs that left the first installation without
a recovery key and unable to boot (fixed and installed again), a unit
that failed on the live system, six packaging slips and an image build
that could not start (fixed); Files crashing on the image, desktop
notifications failing on Debian's Qt, live-tools left on installed
systems, a 142 MB initramfs and the login screen's speech locale were
fixed afterwards (below). The package build (twelve packages' unit
tests), the package stage (135 passed, 0 failed, 4 skipped) and lintian
(clean on 15 packages) ran; the static stage passed 93 checks (94 where
live-build is installed). A hardware report, `boswas hwreport`, and a
certification plan for laptop models were added. Nothing has run on
physical hardware.

**Round 8, what the boots found, fixed (2026-12-06, ADR-0073)**, in the
tree and **not yet in an image** (the ISO above predates it): Files'
crash, which QEMU's emulation without KVM caused where a processor would
not fault (the glass pixmaps are padded); notifications from the Qt
applications with exactly the specification's types; the installer
removes the live packages and builds an initramfs with only the
computer's own graphics drivers (66 to 116 MB where 142, measured in a
chroot); the login screen speaks in the system's language; the chooser
draws its own monitor; and every package that provides a second
notification server stays off the image (`xfce4-notifyd` was on it). On
the merged tree (3b308d6) the desktop workspace passed 773 Rust tests
(11 ignored), the Qt toolkit 193, Control Center 827, the applications
2,362, the CLI 72, sysops 195, compat 132 and the static stage 97 checks.

Verification status of the native desktop
([docs/architecture/verification.md](docs/architecture/verification.md)):

- **Verified in the development sandbox:** the Rust unit tests; the
  compositor end-to-end tests on the headless backend with real clients;
  the service backends against stand-ins of the system daemons; the Qt
  toolkit, the system applications and the settings on Qt's offscreen
  platform.
- **Booted in a virtual machine** (the built packages on another
  distribution's base system, software rendering; not the image): the boot
  screen, the login screen, a sign-in to the desktop, the live session's
  automatic sign-in, and every text-login fallback of ADR-0044.
- **The image, built from Debian 13 and booted in QEMU** (round 8,
  ADR-0072): APT resolved the whole manifest; the Live USB with Secure
  Boot to the desktop; an offline encrypted installation; the boot
  screen's passphrase and recovery-key prompts; TPM unlock with a
  software TPM; the greetd login on the image; software rendering only.
  The scripted QEMU boot test and the image stages of `./test.sh` did not
  run (the boots were driven step by step with a scratch driver), and the
  fixes made after the boots (ADR-0073) have not been in an image yet.
- **Not yet verified:** anything on physical hardware: the hardware path
  (DRM/KMS on real graphics hardware, libinput, libseat), the boot screen
  on real hardware, a real TPM and a vendor's firmware; every service
  backend against the real daemon (NetworkManager, BlueZ, PipeWire,
  UPower, polkit), apart from the secret agent registering with
  NetworkManager on the image; the applications on a running desktop and
  with real devices; screen sharing through the portal.

### Fixed
- **A program could crash when it ended after the text size or the theme
  had changed** ([ADR-0103](docs/architecture/decisions.md#adr-0103-the-open-items-of-the-maturity-round-layouts-without-known-findings-text-size-that-reaches-open-windows-a-proxy-a-pause-for-updates-recent-files-a-taskbar-at-the-top-a-window-for-boswas-ai-notes-in-pdf-files-an-input-method-and-an-on-screen-keyboard)):
  an icon drawn by the toolkit could be freed while Qt still used it
  (PySide6 6.8 ties a Python icon engine to one copy of its icon; Qt
  shares it among all). The toolkit now hands such an engine to Qt for
  good, and Media Player, Files, Camera and Photos make their own icons
  the same way.
- **A tool tip could be laid out as markup** ([ADR-0103](docs/architecture/decisions.md#adr-0103-the-open-items-of-the-maturity-round-layouts-without-known-findings-text-size-that-reaches-open-windows-a-proxy-a-pause-for-updates-recent-files-a-taskbar-at-the-top-a-window-for-boswas-ai-notes-in-pdf-files-an-input-method-and-an-on-screen-keyboard)):
  a file, a process or a terminal tab whose name looked like markup had
  its tool tip shown as a heading, with any picture it named loaded from
  the disk. Every tool tip of a Boswas application is plain text now.
- **Half an answer of Boswas AI passed for the whole one**: a reply the
  model's server cut off is an error in `boswas ai chat` and `ask` now.
- **A double click did not select a word in Document Viewer**: the page
  view never received it.
- **Settings opened by an AI agent closed again after thirty seconds**
  ([ADR-0100](docs/architecture/decisions.md#adr-0100-the-agents-boundary-after-the-gap-review-of-2026-12-29-commands-as-root-off-a-policy-that-fails-closed-a-connector-that-trusts-nothing-it-is-sent)):
  the connector's `open_settings` waited for Settings to end. Where
  Settings was not open yet, it held the connector for thirty seconds,
  then stopped the window and reported a failure. `open_application`
  waited as long and reported a failure for an application that was
  running. Both are now started and left to the person.
- **Browsers lagged behind the keyboard, the pointer and pastes**
  ([ADR-0098](docs/architecture/decisions.md#adr-0098-frame-callbacks-with-nothing-new-keep-where-each-surface-is-shown-browsers-no-longer-lag)):
  Firefox and Chromium ask for frame callbacks without drawing anything
  new, to keep time with the display. On a real display the compositor
  answered such a frame as if no window were shown anywhere, and Smithay
  then holds a hidden window's callbacks to one a second, so each frame of
  the browser could wait until something else on the screen was drawn,
  up to a second and more. Those callbacks now come at the display's pace
  and leave where each window is shown as the last drawn frame recorded it.
- **The second laptop round** ([ADR-0082](docs/architecture/decisions.md#adr-0082-the-second-laptop-round-what-the-dell-g15-5520-showed)),
  from the Dell G15 5520's live session:
  - **Taskbar buttons keep their places**: the focused application's
    button no longer moves to the end (the compositor lists windows in
    stacking order; the shell now keeps the order in which each
    application first got a window).
  - **The refresh rate no longer changes by itself**: scrolling Settings >
    Display over "Refresh rate" switched the 120 Hz panel to 60 Hz. In
    every Boswas application the wheel over a combo box (and over a spin
    box or slider without the keyboard focus) now scrolls the page.
  - **A click on a taskbar button brings its window to the front**: a
    window that moved (asked to be maximized, refitted after a panel
    changed) came in front of the focused one, which the next click then
    minimized. Moving a window no longer raises it.
  - **Web apps get their icon more often**: browser-like requests,
    palette (8-, 4-, 1-bit) favicons, small icons as a last resort, and
    DuckDuckGo's icon service when the site gives nothing usable.
  - **Drag and drop with Chromium**: Chromium runs as a Wayland
    application in the Wayland session (`/etc/chromium.d/boswas-wayland`);
    the compositor's bridge to X11 has no drag and drop.
- **Commands installed in `~/.local/bin` work at once in Boswas Terminal:**
  on the Dell G15 5520's live session, Claude Code's installer put
  `claude` in `~/.local/bin` and said it was not on PATH (Debian's
  `~/.profile` adds that directory only if it existed at login). Boswas
  Terminal's start-up now puts `~/.local/bin` on PATH, once, whether or
  not it exists yet.
- **Thin unblurred lines inside the edges of glass panels at scales like
  125 %** ([ADR-0075](docs/architecture/decisions.md#adr-0075-glass-at-fractional-scales-a-blur-regions-rectangles-are-rounded-at-their-edges)):
  the Start menu on the Dell G15 5520 showed the page title behind it as
  two dashed lines just inside its top edge. The shell describes a
  rounded panel's blur region one logical row at a time near its
  corners, and the compositor rounded each row's position and height on
  their own; at 125 % physical rows 2 and 7 belonged to no row, so the
  blur was not drawn there. The rows' edges are rounded now, so they
  touch at every scale (tested at ten scales from 1 to 3); the magnifier
  draws the blur the same way.
- **Programs that draw their own title bar showed a close button only**
  ([ADR-0074](docs/architecture/decisions.md#adr-0074-the-first-run-on-a-laptop-the-reports-owner-every-title-bars-buttons-web-apps-own-icons)) (Chromium on the same laptop): Chromium and its web apps, Firefox,
  Thunderbird, LibreOffice, Electron and GTK programs take the buttons from
  `org.gnome.desktop.wm.preferences` `button-layout`, which Debian 13
  leaves at GNOME's `appmenu:close`. `boswas-desktop` installs a schema
  override, `90_boswas-desktop.gschema.override`, that makes it
  `:minimize,maximize,close`, as on the compositor's own frames (checked
  against Debian 13's `gsettings-desktop-schemas` 48.0-1 with
  `glib-compile-schemas --strict`), and the shell writes the same value
  for the person at every start, with the colour scheme, so a value left
  in their settings does not take the buttons away. The compositor
  already offered minimize, maximize and fullscreen to every window.
- **`sudo boswas hwreport -o DIR` left the report to root** ([ADR-0074](docs/architecture/decisions.md#adr-0074-the-first-run-on-a-laptop-the-reports-owner-every-title-bars-buttons-web-apps-own-icons)) (found on the
  first run on a laptop, a Dell G15 5520, 2026-12-08, Live USB of build
  `BOS-3.0~alpha1-20261207T141203Z`): with `-o ~/boswas-report` the
  directory and the three files were root's, 0700 and 0600, so the person
  who ran it could not open the report or write `displays.md` beside it.
  Run through `sudo`, the files and the directories the command makes now
  belong to the person who ran `sudo` (`SUDO_UID`, `SUDO_GID`); a
  directory that was already there keeps its owner, a file system
  without owners (a FAT stick) still gets the report, and the files are
  written through the opened directory, never through a link.
- **What the image's boots found, after them** ([ADR-0073](docs/architecture/decisions.md#adr-0073-what-the-images-boots-found-fixed-typed-notification-calls-glass-inside-its-buffer-this-machines-graphics-drivers-in-the-initramfs-no-live-packages-one-notification-server));
  in the tree, not yet booted in an image:
  - Files ended with SIGSEGV on start on the image: QEMU without KVM
    faults on the masked-out lanes of Qt's AVX2 blend where a processor
    does not, and Files' large glass pixmap began at the edge of its
    memory. Every cached glass surface keeps 32 bytes of empty rows
    around it now; the pictures are unchanged.
  - Notifications from the Qt applications failed on Debian's Qt (the
    notice after a start with the recovery key, Clock's alarms,
    Calendar's reminders, `fluent.notify`): QtDBus typed the hints wrongly
    against the shell's service, and other ways of calling sent the
    wrong number types. `boswas_fluent.notifications` sends exactly
    `susssasa{sv}i`, or nothing.
  - live-tools stayed on installed systems, and its `update-initramfs`
    wrapper did nothing when the system was repaired from the live
    medium. The installer removes the live packages before it builds the
    initramfs.
  - The installed system's initramfs was 142 MB, with every graphics
    driver and its firmware. It takes only the drivers of the computer's
    own display controllers now (`GRAPHICS_DRIVERS=present` in
    `/etc/boswas/bootsplash.conf`, written by the installer): 66 to 116 MB
    measured in a chroot.
  - The login screen's screen reader spoke in the C locale; the login
    screen takes the system's language from `/etc/default/locale`.
  - The screen chooser and the capture question showed a placeholder
    square where no icon theme had a monitor icon; the shell draws its
    own.
  - `xfce4-notifyd` came onto the image as the package that provides
    `notification-daemon` for Chromium, a second notification server.
    Every Debian 13 package that provides it is pinned out and refused by
    `boswas-sysops`, and the image check fails on any that is installed.
  - The shell's clipboard end-to-end tests failed now and then under
    load; they wait for what they can see instead of fixed times.
- **What the first boots of the image found** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)):
  - The installer added no recovery key and left a system that could not
    boot: its disk-protect step ran inside debconf, where in-target's
    questions to debconf read the passphrase as debconf's answers; the
    main menu then showed "OK", "critical" and "false", and the
    initramfs and live-package steps never ran. The keyed step now runs
    with debconf's variables unset and its channel closed.
  - The installer's "Have you written down the recovery key?" loop could
    never end: its templates were written behind the running debconf
    frontend. They are loaded through the frontend now, and a failing
    answer ends the loop.
  - `boswas-disk-encryption.service` failed on the live system (no
    `/var/log/boswas`) and left it "degraded"; paths that may not exist
    are optional in it and in the rotation unit.
  - Installing or upgrading `boswas-security` did not rebuild the
    initramfs with the TPM unlock step (no `update-initramfs` trigger).
  - No image build could start: `build/scripts/firmware-index.sh` had no
    executable bit.
  - `boswas-compat`'s prerm named `apparmor_parser` by its path (a lintian
    warning), and Control Center's Device encryption entry had an icon
    outside the Prism pack.
- **Shell controls that only pretended** ([ADR-0062](docs/architecture/decisions.md#adr-0062-shell-controls-that-only-pretended-and-the-windows-shortcuts)):
  - "New window of" in the taskbar's menu, the middle button,
    Super+Shift+1 to 9 and Start's Files button only brought a one-window
    application forward, and the taskbar's menu listed the application's
    "New Window" action twice. They run the desktop entry's new-window
    action now (`NewWindow`, Firefox's `new-window`), else the plain
    command, and the menu lists it once.
  - Programs started from Start and the taskbar kept the pointer size the
    session started with; they get the size set in Settings now
    (`XCURSOR_SIZE`).
  - The night light tile showed whether night light was switched on, not
    whether the screens were tinted. It shows the tint now, a click turns
    it on or off now (with a schedule, until the schedule's next change),
    and where no monitor can be tinted it is greyed and says why.
  - The battery percentage in quick settings did nothing; it opens
    Settings > Power & battery.
  - The volume and brightness keys did nothing on the login screen and
    changed the level unseen while the session was locked. Both screens
    show the level now.
  - The account picture chosen in Settings appears in Start, on the lock
    screen and on the login screen.
  - Dark mode and the accent colour did not reach GTK programs and
    Firefox. The shell sets `color-scheme` and `accent-color` of
    `org.gnome.desktop.interface` with `gsettings`, only when they differ;
    `boswas-desktop` depends on `libglib2.0-bin`, `dconf-gsettings-backend`
    and `gsettings-desktop-schemas` for it.
  - "Turn Num Lock on when you sign in" (`[keyboard] numlock`) was read by
    nothing. Num Lock follows it at sign-in and when it changes.
- **The hitches the first performance round left** ([ADR-0064](docs/architecture/decisions.md#adr-0064-no-full-screen-redraws-for-what-appears-in-front-and-slow-work-off-the-event-loop)):
  - A tooltip, a menu, a toast, a flyout or the pointer appearing in
    front of the windows made the compositor draw the whole screen, and
    so did the invisible surface behind a flyout. The compositor keeps
    the windows' places steady with transparent spacers, the shell sends
    its invisible and dimming surfaces as single-pixel buffers, and a
    fully transparent one is left out of the picture. On pixman the
    compositor's frames while Start and the other flyouts open and close
    now keep within the 6.9 ms of 144 Hz at the 95th percentile, at 200 %
    too (5.7 ms where it was 9.6; late frames 10 of 580 where 68 of
    516).
  - Dragging a selection in the snipping overlay took 24 to 45 ms a
    drawing; it draws only the strips the selection's edges cross now
    (median 0.5 ms), and the compositor writes the screenshot it opens on
    with fast PNG compression.
  - The lock screen took 140 to 300 ms to appear: it drew the background
    again. It starts from the background the desktop drew, shared in the
    user's runtime directory, and appears in 72 to 117 ms.
  - Task View drew its cards again on every opening and closing and,
    with glass, blended two full-screen layers on every frame of its fade
    on pixman's slow path. It keeps each card's looks and fades one
    picture made on a worker thread; at 1920x1080 and 144 Hz its frames
    keep within the budget at the 95th percentile.
  - The drawing of Start, quick settings and the notification centre
    ahead of time held the shell for 84 to 310 ms in one block; it runs
    in slices of a few milliseconds while the shell is idle, with Start's
    glass panel made on a worker thread.
  - Hovering on the taskbar had become slower with glass; with tiny-skia
    built without overflow checks and kept pictures blended in place it
    is faster than before glass. Toasts draw in about a quarter of the
    time.
  - Freed drawings did not return memory to the system. The shell, the
    lock screen and the login screen run with glibc's mmap threshold at
    256 KiB (`GLIBC_TUNABLES`), which the shell does not pass on: the
    shell takes 101 MB after the start at 2560x1440 and 200 % (117.6
    without), and lets go of spare canvases three minutes after the last
    flyout closed.
  - A Qt window with glass being made larger by hand made a new backdrop
    at every 160-pixel step; it waits until the size stands still for
    150 ms.
  - With live blur (OpenGL ES), a blurred menu, tool tip or flyout
    appearing still made the whole screen be drawn again: the blur behind
    it came in after the spacers were counted. They are counted again
    once the blurs are in.
- **The drawn background follows dark and light:** switching the scheme
  kept the default background of the old one until the screen's size or
  the wallpaper changed. It is drawn again on a change of scheme (a
  picture is kept), and the copy the lock screen reads with it.
- **A desktop that still hitched** ([ADR-0056](docs/architecture/decisions.md#adr-0056-the-shell-draws-only-what-changed-the-compositor-runs-the-transitions)):
  opening and closing Start, its first opening, hovering in it, quick
  settings, the notification centre and Alt+Tab had frames of 20 to
  380 ms. The shell now draws again only the controls the pointer
  entered or left, keeps its buffers and copies only what changed in
  them, and leaves the fades and slides of Start and the other flyouts to
  the compositor (`wp_alpha_modifier` and the layer margin). Icons are
  prepared on a worker thread and Start, quick settings and the
  notification centre are drawn once ahead of time, so the first opening
  of Start at 2560x1440 and 200 % takes 17 ms instead of 375. Alt+Tab
  steps without drawing again (2.2 ms a step instead of 18.6) and Task
  View keeps its cards while it is closed. Over 16 configurations the
  shell's 99th-percentile frame while Start opens and closes went from
  217 to 10 ms, and the late frames from 69 % to 9 %. The shell keeps more
  in memory for it (127 MB instead of 72 just after the start at
  2560x1440 and 200 %; 101 MB since ADR-0064). `BOSWAS_LOG=info,boswas_compositor::stats=trace`
  logs every frame of the compositor and `boswas_shell::stats=debug`
  every drawing of the shell.
- **A black row under the pointer in Control Center** ([ADR-0057](docs/architecture/decisions.md#adr-0057-boswas-glass-in-the-applications)):
  in Apps > Software Center's list of installed applications the row
  under the pointer was black (in the light scheme with almost invisible
  text) and a selected row was invisible: the list mixed two palette
  colours that the style sheet had made transparent. Rows take their
  colours from the theme now: the grey layer under the pointer and when
  pressed, the accent pill when selected.
- **Controls that only pretended** ([ADR-0061](docs/architecture/decisions.md#adr-0061-controls-that-only-pretended-now-work)):
  - Photos' "Set as desktop background" did nothing once a theme or a
    background had been chosen in Settings. It writes the background where
    Settings does now (`appearance.toml`).
  - The pointer size reached the compositor's own pointer only; X11
    programs and programs that draw their own pointer kept 24 px. The
    session sets `XCURSOR_SIZE` from the setting, and Settings passes a
    change on to the user manager and D-Bus activation for the programs
    started after it.
  - Privacy & security > Activity history cleared a list that no Boswas
    application writes. It now also empties the recent lists of Text
    Editor, Document Viewer (with the page and zoom kept per document),
    Media Player (with where each video was stopped) and Archive Manager,
    and lists what it clears.
  - Home and search promised the brightness on Display, which had none:
    Brightness is on Display now, and still on Power & battery.
  - Document Viewer's "New Window" action ran the plain command (see New
    windows under Added).
  - "Install printing support" could be refused, because `cups-daemon`
    recommends `cups-browsed`, which Boswas OS leaves out. It installs
    `cups` without what it only recommends now (`boswas-sysops apt-install
    --no-recommends`).
- **Opening a screenshot from its notification** (ADR-0054): a click on
  the notice of a screenshot, as a toast or in the notification centre,
  did nothing. The shell opened the picture with `xdg-open`, and no
  package installed `xdg-utils`. The shell now finds the default
  application itself, by the freedesktop MIME applications rules (the
  `mimeapps.list` files, then the applications that declare the type), and
  starts it with an argument list, never through a shell; `xdg-open` is
  only the last resort. The picture opens in Photos, and the notice's
  second button, which was a second "Open", is now "Open folder" (the
  Screenshots folder, in Files). The folders next to Start's power button
  open the same way. `xdg-utils` is now a dependency of `boswas-desktop`
  and in the image, for the other programs that use `xdg-open`.
- **Control Center's path above the page** (`BreadcrumbBar` of the
  toolkit): the crumbs of the previous place were still painted under
  the new path for a moment; they are hidden at once.
- **High refresh rates** (ADR-0048): a 120, 144 or 165 Hz monitor ran at
  60 Hz, because the compositor took the mode the monitor calls preferred.
  It now takes the fastest rate at the monitor's native size. The boot
  screen turned its ring at 30 frames a second and now draws once per
  refresh (up to 240); animations in the toolkit and the applications
  stepped on Qt's 16 ms timer and now follow the screen's rate
  (`fluent.Animation`); the Terminal draws its output once per refresh.
  New: variable refresh rate (adaptive sync) per monitor in Settings >
  Display, off by default. Fixed on the way: Start, quick settings and the
  other panels vanished instead of fading out when closed.
- **A laggy desktop** *(native desktop)*: moving windows, opening Start
  and Task View were slow, worst in virtual machines (ADR-0045).
  - Without a hardware GPU the compositor drew with Mesa's software OpenGL;
    in a QEMU virtual machine a window could be dragged at one or two
    frames per second. It now draws with pixman there (57 frames per
    second for the same drag), and wherever OpenGL ES cannot start.
    Windows have square corners in that mode. `BOSWAS_RENDERER` chooses
    the renderer.
  - On virtual graphics adapters and the firmware frame buffer, which
    have no vertical blank, the compositor drew as fast as the processor
    allowed (up to 198 frames per second). Frames are paced to the
    display's refresh rate.
  - The shell sent its surfaces whole on every change: moving the pointer
    between a window and the desktop redrew the whole screen. It now
    sends only what changed, nothing when nothing visible changed, and
    declares its opaque surfaces; title bars declare theirs.
  - Start, quick settings and the notification centre redrew their
    shadow as 24 stacked rectangles and their translucent background
    from the blurred wallpaper on every hover change; both are drawn once
    and kept. Opening and closing Start costs a third of the CPU time it
    did.
  - `BOSWAS_LOG=info,boswas_compositor::stats=debug` makes the compositor
    report per output, once a second, the frames it drew, what they cost
    and how much of the screen they drew again.
- **A boot that stopped at a blinking cursor** *(native desktop)*: the
  live medium did not reach the desktop; the screen stayed black with a
  text cursor and there was no way to sign in. The live session's
  automatic sign-in named a user that does not exist (live-config's own
  default, `user`, instead of the live user `boswas`), greetd refused it
  five times and stopped, and nothing else offered a login on the first
  console. The live user's name is now set in one place and read the way
  live-config reads it (also `username=` on the kernel command line), and
  an automatic sign-in is written only for a user that exists (ADR-0044).
- **A boot always ends at a way to sign in** *(native desktop)*: looking
  for the cause by booting the packages in a virtual machine showed more
  ways to the same black screen, each corrected (ADR-0044):
  - If greetd fails for good, the text login (`getty`) is started on the
    first console (`boswas-login-fallback.service`).
  - If the login screen cannot start, the text login of greetd is shown.
    It used to start the same desktop that had just failed; it now opens
    a shell (`boswas-text-session`) with a note on how to start the
    desktop and where the log is. The compositor says by its exit status
    whether trying again is pointless (3: no seat, no graphics device or
    no output; 4: the login screen kept failing).
  - Without polkit the compositor could not open the graphics device (the
    login service refuses to activate the session), and without the font
    configuration or a font the shell ended at once, again and again.
    `polkitd`, `fontconfig-config`, `fonts-inter` and `libpam-systemd` are
    dependencies of `boswas-desktop` now, not recommendations. The shell
    also finds fonts without the font configuration and ends with one
    clear line when there is none; the compositor names the causes when it
    gets no seat, and the log has what libseat reported.
  - The compositor waits for a graphics device that appears a moment
    later, and moves to the native driver's device when that replaces
    the firmware frame buffer under it. Windows stay.
  - On a firmware frame buffer (software rendering, "safe graphics")
    parts of the first pictures were missing; frames are completed before
    they are shown.
  - After a login on the login screen its compositor did not end until
    greetd stopped it (about five seconds); it ends at once.
  - A desktop shell that keeps failing is started again with a growing
    pause instead of in a tight loop; the login screen is given up after
    three failed starts and the text login is shown.
  - A syntax error in `/etc/profile` or `~/.profile` no longer ends the
    session before it starts.
  - The compositor's messages appeared as text on the console between the
    boot screen and the login screen and were kept in no log. They go to
    the journal (`journalctl -b -t boswas-session`, `-t boswas-greeter`).
  - The boot screen showed only its moving ring after the display's
    driver had replaced the firmware frame buffer; it draws the whole
    picture again. It can follow a graphics device that appears after it
    has entered its sandbox (its supervisor opens the device for it),
    there is only ever one boot screen, one that does not answer is
    terminated at the hand-over, the Escape key keeps working after the
    switch to the real root, and emergency and rescue mode end it before
    their shell starts. The initramfs brings the graphics drivers itself
    on Debian.
  - The boot menu of the live medium sets a graphics mode for the kernel
    on BIOS machines, and installed systems keep the boot loader's mode,
    so the boot screen has a frame buffer to draw on before the graphics
    driver is loaded.
- **Android image download** (from the unmerged branch
  `feature/m2-device-management`): a downloaded image whose checksum does
  not match is reported as a network error that can be tried again, and
  the boot test tries the download three times.
- **Calendar in a narrow window** *(native desktop)*: snapped to half of
  the screen, the toolbar was drawn over itself (the month cut off, the
  search box on top of the view switch). Below 900 pixels the pane with
  the month and the calendars now folds away behind a button, a "new
  event" button takes its place in the toolbar, and the view switch and
  the search box take a second row when one row cannot hold them. Found
  by looking at every application at half-screen width in a run from the
  built packages.
- **Settings' copy of the compositor's defaults** *(native desktop)* named
  Konsole and Dolphin as terminal and file manager; it names Boswas
  Terminal and Boswas Files, and a test compares it with the file the
  compositor ships.
- **Installer firmware (`rtl_nic/rtl8125b-2.fw` prompt):** the ISO had no
  firmware pool for the installer (`--firmware-binary false`), which runs its
  own kernel and initrd. The medium now carries every Debian firmware package
  under `/firmware` with the installer's index. The installer loads missing
  firmware before any network exists and installs it on the target
  (ADR-0023). `config/boswas/firmware-required.list` is a build gate for both
  the installer medium and the image; `tests/installer/` runs the installer's
  own firmware code against the built medium.
- **Installation without internet access:** the installer no longer uses a
  network mirror or the security/updates services, so an unreachable mirror
  or a NIC without a driver cannot stop an installation. The new
  `/usr/lib/boswas/installer/finish-install` writes signature-verified Debian
  sources (`debian.sources`, deb822) when none are configured, removes the live
  medium's unsigned pool, and writes `/var/log/boswas/install-report.txt`.
- **A damaged settings file is ignored alone** *(native desktop)*: the
  compositor now checks each of its configuration files on its own. A
  file with an unknown key or a value of the wrong kind is reported and
  ignored as a whole, and the other files stay in use. In the first
  version of the native desktop such a file in a user's directory made the
  compositor fall back to its built-in settings for everything, which
  also dropped an administrator's stricter lock policy.

### Added
- **Platinum Lilac: a new palette, a new logo, one icon style, and motion
  for fast displays**
  ([ADR-0106](docs/architecture/decisions.md#adr-0106-platinum-lilac-a-new-palette-the-twin-arcs-one-icon-style-and-motion-made-for-fast-displays)):
  - **The palette.** Lilac Mist, Platinum Lilac and Pastel Indigo on Onyx
    (the dark scheme: Obsidian, Graphite, Gunmetal, Pearl White) or on
    Light (Frost White, Silver Grey, Carbon Black). Lilac is the default
    accent, a light fill with dark ink on it; as text and as a mark it is
    a deeper lilac on Light. The nine other accents stay. A pressed button
    stays a light fill for every accent. Inter is the only typeface of
    the interface.
  - **The logo is the twin arcs**, two leaning arches, with a simpler cut
    for small sizes, and the wordmark BOSWAS OS in Inter. Boot menu,
    installer, boot screen, login, lock, About, the pointer's busy ring
    and the Control Plane's dashboard follow.
  - **The default look is Boswas Lilac**, with a wallpaper of the mark's
    two arches made of light, in both schemes. A new account and "Reset
    to Boswas Default" show it; it follows the scheme.
  - **Every icon is redrawn in one style:** lilac, brushed silver, carbon
    and white with a dark outline (322 designs). The one-colour icons
    were brought to one canvas, three corner radii and a common centre.
    The earlier packs `Boswas` and `Boswas-Light` are gone (ADR-0107).
    **Other vendors' applications keep their own icons:** no
    pack of Boswas draws or stands in for one, and a program's own icon
    wins over a glyph of the pack with its name.
  - **The boot screen** draws the two arches in, with a soft light that
    breathes while the system starts, at the display's refresh rate.
  - **Motion** is one family (arriving 180 ms, leaving 120 ms, far travel
    240 ms; nothing overshoots). Every animation is drawn once per frame
    of the display: the shell's two 16 ms timers are gone. Hovering a row
    or a button answers in the first frame, and a started application
    shows a faint mark on the taskbar until its window appears.
  - **Made for 120 Hz and more.** Each monitor runs at its highest
    refresh rate and nothing assumes 60 Hz. Dragging a selection band on
    the desktop redrew the whole background on every motion (12.6 ms a
    drawing at 3840x2160); it now redraws the band. A frame "reported too
    early" is judged by the display's own time stamp, which at 120 Hz
    could otherwise hold every later frame back. **No frame rate is
    promised:** the costs were measured with the software renderer only
    (`packages/boswas-desktop/tools/frame_cost.py`; tables in
    `docs/architecture/verification.md`), no graphics chip and no 120 Hz
    display has shown the desktop yet, and Task View's full-screen fade is
    over the 8.3 ms of a 120 Hz frame at 3840x2160 without a GPU.
  - **What the package stage found.** The fifteen packages were built in
    the development container for the first time, with lintian and the
    package checks (151 passed). The checks that still held the old look
    hold the new one now, and the boot test recognises its screens again
    (it still looked for the first look's navy and gold). Corrected on
    the way: the package check of the sysops policy did not know that
    writing and restoring a system file ask for the administrator every
    time; four man pages with tables lacked the line that runs `tbl`; a
    comment in the boot menu's configuration held text a check forbids;
    `./build.sh --help` printed one line of the script after its help;
    the Compatibility Manager's own icon was still the first look's.
- **The image, built with the new look**
  ([ADR-0107](docs/architecture/decisions.md#adr-0107-the-image-with-the-new-look-the-earlier-icon-themes-and-orbitron-leave-and-the-builder-container-runs-through)):
  - The earlier icon themes `Boswas` and `Boswas-Light` and the Orbitron
    typeface left the tree and the image: nothing used them, and the
    image check refuses them now.
  - The package build runs through in the Debian 13 builder container
    again. Two tests stopped it there: one of Document Viewer took a
    window's width for enough that was not with the Print button Debian's
    Qt brings, and one of Terminal did not know the name Docker gives the
    pseudo-terminal multiplexer. The build scripts set their own umask.
  - The ISO's boot menu is the Boswas one again: GRUB cannot read the
    fractions its theme had since ADR-0086 and showed its plain text menu.
    The boot test, which took the boot screen for the menu, sees the
    difference now.
    Its countdown says "Starting in 10 s": GRUB's own sentence pushed the
    bar out of the panel under Secure Boot.
  - Start: the icon of the best match keeps its size while it is only
    selected; it lay against its bar and its name.
  - Tests that hold a drawing to a time limit measure what it costs the
    processor, not the clock on the wall: a busy machine stopped the
    package build.
  - A failed test can no longer leave the build standing. Three tests of
    Boswas AI's terminals took the command's own line for its output, one
    failed on a busy machine, and its window asked a question nobody
    answered: the build stood still for two hours. The toolkit's tests
    answer such a question now, and one that waits for 15 minutes ends the
    run and says where.
  - The boot test's installation takes the page with the recovery key, on
    which the installer waits until a person has written the key down.
  - The README's header and badges wear the new brand; the header's source
    is `docs/readme/header.html`.
- **Boswas AI looks and works as a chat, with small terminals in it**
  ([ADR-0105](docs/architecture/decisions.md#adr-0105-boswas-ai-as-a-chat-small-terminals-the-person-starts-and-its-own-mark)):
  - The chats of the window stand on the left, the person's messages are
    bubbles, answers are laid out (headings, lists, tables, code), and
    the message box grows with its text. The model and the access are a
    slim bar; what is wrong opens by itself.
  - A command in an answer has **Run**: it runs in a small terminal right
    below, where a password can be typed. So does each step of the setup.
    Terminal need not be opened. Only the person starts a command, one
    that destroys data or switches a protection off is asked about first,
    and the assistant sees the output only when the person sends it.
  - A new icon: a knot of eight lobes (lilac since ADR-0106).
- **The on-screen keyboard on the lock screen and the sign-in screen**
  ([ADR-0104](docs/architecture/decisions.md#adr-0104-the-on-screen-keyboard-on-the-lock-screen-and-the-login-screen-drawn-by-them-typing-inside-them)):
  a device without a keyboard can be signed in to and unlocked. Touch
  the clock or the password box and the keyboard comes; with a pointer,
  click the keyboard button at the lower right of the sign-in view; for
  someone who uses the on-screen keyboard it comes with the lock screen's
  sign-in view by itself. It is the desktop's keyboard, with the keys of
  your layout, drawn by these two screens themselves: what is typed stays
  inside the program that checks the password and never goes through the
  compositor. While a password is typed, its keys do not light up; only
  Backspace, Delete and the arrows repeat. Not on a device yet: a
  stand-in for the login service was handed the password typed on it,
  and no real sign-in or unlock was done with it. The boot screen's
  prompt for a disk passphrase still needs a real keyboard.
- **The open items of the maturity round**
  ([ADR-0103](docs/architecture/decisions.md#adr-0103-the-open-items-of-the-maturity-round-layouts-without-known-findings-text-size-that-reaches-open-windows-a-proxy-a-pause-for-updates-recent-files-a-taskbar-at-the-top-a-window-for-boswas-ai-notes-in-pdf-files-an-input-method-and-an-on-screen-keyboard);
  the report's "Still open" list:
  [docs/reports/2026-12-29-gui-maturity.md](docs/reports/2026-12-29-gui-maturity.md)).
  Nothing of this has run on a device, in an image or through a package
  build.
  - **An input method** for the languages a keyboard layout alone cannot
    type (Hindi and the other Indian languages by sound, and many more):
    fcitx5 with m17n's tables, started by the compositor for a person who
    turned it on in Settings > Bluetooth & devices > Keyboard > Input
    methods. It is never started on the login screen, gets no key while
    the session is locked and is not turned on for a password field.
    Ctrl+Space switches.
  - **An on-screen keyboard** drawn by the shell, for a pointer or a touch
    screen: Settings > Accessibility > Keyboard, Super+Ctrl+O, or a button
    on the taskbar. Its keys are those of the session's keyboard layout,
    and they reach shortcuts and the input method like real keys. (The
    lock and sign-in screens got it in ADR-0104, above.)
  - **Recent files in Start**, under Recommended, from the list
    applications share; Files, Text Editor, Document Viewer, Photos, Media
    Player and Archive Manager add what is opened in them. One switch
    (Settings > Personalization > Start) turns both the showing and the
    remembering off; Privacy & security > Activity history clears the list.
  - **The taskbar at the top** of the screen (Settings > Personalization >
    Taskbar), with everything that opens from it.
  - **A proxy of your own** (Settings > Network & internet > Proxy): by
    hand or by an automatic configuration, without an administrator.
    Firefox and Thunderbird follow at once, other programs after the next
    sign-in; system services and the package manager do not use it. An
    address with a password in it is refused.
  - **Pause updates** for up to five weeks (Settings > Boswas Update). The
    pause ends by itself, the organisation's policy can shorten or forbid
    it (`security.max_update_pause_days`), `boswas status` warns while it
    lasts, and an AI agent can end a pause but never start one.
    `boswas-sysops update-pause` and `update-resume`.
  - **Boswas AI in a window** (`boswas-assistant`, in Start): the same
    assistant as `boswas ai chat`, with the model's state and the agents'
    access always in view, a receipt for every tool call, and Allow before
    every change. Conversations are not kept.
  - **Highlights and notes in PDF files** (Document Viewer): Ctrl+Alt+H
    highlights the selection, Ctrl+Alt+M adds a note; they are written
    into the file on Save, as other PDF readers write them, and nothing
    else in the file changes. A signed file is saved only as a copy.
  - **A change of the text size reaches windows that are open**, in the
    toolkit, every application and every page of Settings, and a test
    compares each window with one built at the new size.
  - **No known layout finding is left** at 1024 by 720 and 200 % text in
    Task Manager, Calendar, Calculator, Clock, Media Player, Photos and
    the Compatibility Manager; Document Viewer has its layout test.
- **Boswas Docs, and what the GUI maturity review of 2026-12-29 found that
  code can close**
  ([ADR-0102](docs/architecture/decisions.md#adr-0102-after-the-gui-maturity-review-of-2026-12-29-a-guide-on-the-device-the-gaps-that-code-can-close-and-two-kinds-of-evidence-the-review-missed);
  where each of the review's 33 subsystems stands:
  [docs/reports/2026-12-29-gui-maturity.md](docs/reports/2026-12-29-gui-maturity.md)).
  Nothing of this has run on a device or in an image.
  - **Boswas Docs** (`boswas-docs`): the guide to the system as an
    application. 34 chapters on the desktop, each application, Settings,
    software, security and privacy, troubleshooting and what Boswas OS
    does not do yet; search over the whole guide; links that open the
    page of Settings or the application they name, and nothing else. No
    network, nothing kept. **F1** in every Boswas application opens the
    chapter about it. `boswas-docs --print TOPIC` prints a chapter on a
    console. Pinned in Start for a new account.
  - **Terminal: panes.** Alt+Shift+Plus and Alt+Shift+Minus split a tab to
    the right and downwards, each pane with its own shell; Alt with an
    arrow key goes from pane to pane, Alt+Shift with one resizes,
    Ctrl+Shift+W closes the pane. A paste of more than about 5,000
    characters asks first.
  - **Text Editor: syntax highlighting** for twenty languages, chosen from
    the file's name or by hand in the status bar, in the theme's colours;
    it never changes the text.
  - **Notifications survive a restart of the shell**: the centre shows
    what it held, nothing pops up again, and the ids applications hold
    stay theirs. Kept in memory only, gone at sign-out.
  - **Uninstall in Start goes straight to the application** in Settings >
    Apps > Installed apps (`boswas-control-center --page installed-apps
    --app ID`); nothing is removed until its Uninstall is pressed there.
  - **`boswas diagnostics`**: a report for whoever helps with a problem,
    shown before it is saved, with credentials, your name and the device's
    name taken out. Nothing is sent.
  - **Large text no longer cuts controls.** A check for layouts
    (`boswas_fluent.layoutcheck`) now runs on the toolkit, every page of
    Settings, the Compatibility Manager and the applications at 100, 150
    and 200 % text on the smallest screen; controls, rows, the navigation
    pane, tables and titles grow with the text, and a small icon button
    is the size it was given (Files' status bar was cut at the normal
    size). What is left is listed in the report.
  - **Pictures of the real desktop without a display**:
    `tests/desktop/screens.py`.
- **Boswas AI, an assistant in the terminal** ([ADR-0099](docs/architecture/decisions.md#adr-0099-boswas-ai-an-assistant-in-the-terminal-boswas-ai-chat)):
  `boswas ai chat` talks to a language model that runs on this computer
  (the one `boswas ai serve` serves, ADR-0094), and `boswas ai ask
  QUESTION...` gives one answer for a script. Nothing leaves the computer.
  The assistant works through the Boswas Agent Connector like every other
  agent, with the access chosen with `boswas agents`: nothing while that
  is off, reading with read, and with admin also changes, each shown in
  the terminal first and then asked with the administrator's password.
  `ask` is never offered a tool that changes the system. Boswas AI's own
  model is in the catalogue as `boswas-ai-4b`, **a preview**: a fine-tune
  of Qwen3.5 4B on what this code shows a model, from examples not yet
  checked on a device (48 of 55 evaluation prompts; the model it was made
  from: 46). `boswas ai pull boswas-ai-4b` downloads it; without it the
  assistant runs with the catalogue's Qwen3.
- **Boswas AI is told what it may do** (ADR-0099): the last line of what
  the model is shown now says, in words, what `boswas agents` allows it
  at this moment (nothing, reading, or changes the person confirms). It
  was left to see that from the tools it is offered, and in testing the
  preview model, with admin access, said it could only read and refused a
  change it had the tool for.
- **A test for a real device** (`bash tests/ai/on_device.sh`, after
  `bash tests/ai/on_device.sh prepare` once, which builds llama.cpp and
  downloads the model): asks the assistant a few questions that read the
  system and checks what comes back (its own model, the tool it used, no
  tools while access is off, the seconds an answer takes), then puts
  `boswas agents` back as it was and says how to try a change with the
  password dialog by hand.
- **A notice on commands that destroy** (ADR-0099): when an answer of
  Boswas AI holds a command that erases a disk, empties or stops the
  firewall, stops AppArmor or the audit log, or one of a few more, the
  assistant adds a line saying what that command does, and says the same
  when it asks to run one as root. Testing found the preview model
  offering `nft flush ruleset` as a reload and `cryptsetup luksFormat` as
  a way to encrypt a disk in use.
- **A model from a file** (`boswas ai pull NAME --from FILE`): a model of
  the catalogue that is on the computer already is copied and verified
  (size and SHA-256) exactly as a download is, for a device without a
  network. A download that an account would be needed for now says so.
- **Boswas Store** ([ADR-0084](docs/architecture/decisions.md#adr-0084-boswas-store-an-app-store-of-its-own-with-a-browser)):
  the app store as an application of its own (`boswas-store`), no longer
  a page of Control Center's window. Discover has collections for
  developers, AI agents, students, security and everyday use; AI agents
  (Claude Code, Gemini CLI, Codex) install with their makers' installers
  in Boswas Terminal as the user and connect to Boswas OS; a private
  browser starts at DuckDuckGo and offers what it downloads for
  installation with the matching tool (Debian package, Windows program,
  Android app, AppImage). Control Center > Privacy & security > **AI
  agents** chooses what agents may do on the device.
- **Updates from one server, installed by themselves** ([ADR-0081](docs/architecture/decisions.md#adr-0081-one-update-server-and-updates-installed-by-themselves)):
  devices now install every Boswas update of their channel in the
  background daily, besides Debian's security updates (never restarting
  by themselves); `build/scripts/upload-updates.sh` uploads the signed
  repository to any HTTPS static host safely (verified first, published
  packages never replaced, indexes swapped in together) and a release's
  files to `images/<version>/`; `docs/deployment/update-server.md` is the
  guide to the server, the key, publishing, promoting and weekly
  re-signing.
- **The image's sources, built with it** ([ADR-0080](docs/architecture/decisions.md#adr-0080-the-images-sources-are-built-with-it)):
  every build writes `.source-debian.tar` (the source packages of every
  Debian package in the image), `.source-live-build.tar`,
  `.source-boswas.tar.xz` (this repository at the built commit) and their
  checksums next to the ISO, to publish with it as the GPL requires; a
  Debian package without its source fails the build. `--no-source` skips
  them for quick development builds.
- **AI agents: the Boswas Agent Connector** ([ADR-0078](docs/architecture/decisions.md#adr-0078-ai-agents-on-boswas-os-the-boswas-agent-connector)):
  `boswas mcp`, a Model Context Protocol server that Claude Code, Gemini
  CLI, Codex and other agents connect to with one line, with tools for
  the device's state, the hardware report, applications, the journal,
  opening applications and Settings, and, with admin access, boswas-sysops'
  operations and commands as root (`agent-root`): each asks for the
  administrator's password, a root command every time with the whole
  command shown. Off until the person runs `boswas agents read` or
  `admin`; `/etc/boswas/agents.conf` is the device's limit. No secret is
  handed to an agent; every call is recorded for the person.
- **A search box on the taskbar, and DuckDuckGo for the web** ([ADR-0077](docs/architecture/decisions.md#adr-0077-a-search-box-on-the-taskbar-and-duckduckgo-for-the-web)):
  a search box beside Start, as Windows 11 has (a search button on small
  screens; Personalization > Taskbar > Search: box, icon only or hidden),
  opens Start's search. Start's search offers "Search DuckDuckGo for …",
  which opens the default browser on DuckDuckGo; nothing typed leaves the
  computer before it is chosen. DuckDuckGo is the default search engine
  of Firefox ESR (policy) and of Chromium (a recommended policy, which
  each person may change).
- **Notifications with urgency and actions from Qt programs** ([ADR-0073](docs/architecture/decisions.md#adr-0073-what-the-images-boots-found-fixed-typed-notification-calls-glass-inside-its-buffer-this-machines-graphics-drivers-in-the-initramfs-no-live-packages-one-notification-server)):
  `boswas_fluent.notifications` (`proxy`, `notify`, `close`,
  `urgency_byte`) calls `org.freedesktop.Notifications` with exactly the
  specification's types on a connection of its own, with actions and the
  urgency byte, and refuses to call when it cannot be sure of the types.
- **The renderer in the compositor's `version` answer** ([ADR-0073](docs/architecture/decisions.md#adr-0073-what-the-images-boots-found-fixed-typed-notification-calls-glass-inside-its-buffer-this-machines-graphics-drivers-in-the-initramfs-no-live-packages-one-notification-server)):
  `"renderer": "gles"` or `"pixman"` (`null` before a back end runs);
  `boswas hwreport` takes it from there inside a session and reads the
  journal only outside one.
- **A hardware report and a certification plan** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)):
  `boswas hwreport [-o DIR] [--include-serials] [--checklist] [--json]`
  reports, offline, the model and firmware, CPU and memory, UEFI, Secure
  Boot and the TPM, GPUs and whether the desktop draws with OpenGL ES or
  pixman, displays, storage, network and Bluetooth adapters with drivers
  and firmware, firmware files that could not be loaded with their Debian
  package, sound, cameras, fingerprint readers, battery health, sleep
  states, the posture checks and findings marked blocker, warning or info
  (schema `boswas-hwreport/1`; Markdown, JSON, or new 0600 JSON, Markdown
  and HTML files). No host name, addresses, serial numbers, MAC addresses
  or UUIDs unless asked for; `--checklist` asks twelve manual checks.
  `boswas-cli` recommends `ethtool` and `pci.ids`.
  `docs/deployment/certification.md` is the test plan for a laptop model.
- **Image build options** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)): `BOSWAS_MIRROR_BINARY` and
  `BOSWAS_MIRROR_BINARY_SECURITY` (the image's own APT sources, apart
  from the build mirrors), `--debs=DIR` (packages built beforehand),
  `BOSWAS_MIN_FREE_GB`, and an SBOM next to the ISO in every build
  (`Boswas-OS-v3-alpha-amd64.sbom.cdx.json`).
- **Boot-test scenario `tpm`** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)): an offline installation on NVMe with
  swtpm and OVMF Secure Boot, TPM unlock, the recovery key after Secure
  Boot is turned off, and sealing again; part of `./test.sh
  --install-test`. Not yet run end to end.
- **Work and school accounts** ([ADR-0065](docs/architecture/decisions.md#adr-0065-work-and-school-accounts-domain-sign-in-on-the-device-single-sign-on-for-the-dashboard)): Settings >
  Accounts > Access work or school joins the device to an Active
  Directory, Samba AD, Microsoft Entra Domain Services or FreeIPA domain
  (realmd, SSSD and adcli, through the new `boswas-sysops` operations
  `realm-discover`, `realm-status`, `realm-join`, `realm-leave`,
  `realm-permit`; the joining account's password only on the helper's
  standard input), chooses who may sign in, checks and disconnects. The
  new package `boswas-identity` brings the software, realmd's settings, a
  PAM profile that creates a domain user's home (0700) at the first
  sign-in, and the PAM service for expired passwords. The login screen
  has **Other user** (`name@domain`, `DOMAIN\name`, `.\name`), lists the
  domain's people who signed in before, and changes an expired domain
  password before signing in; so does the lock screen. People who signed
  in before can sign in without the network; Firefox ESR signs in to the
  domain's sites with Kerberos. Microsoft Entra ID accounts reach the
  device through Entra Domain Services (Himmelblau or SSSD's `idp`
  provider later; Intune for Linux rejected).
- **Single sign-on for the Control Plane's dashboard** ([ADR-0065](docs/architecture/decisions.md#adr-0065-work-and-school-accounts-domain-sign-in-on-the-device-single-sign-on-for-the-dashboard)):
  OpenID Connect with PKCE (Microsoft Entra ID, Okta, Google, Keycloak),
  roles mapped from a group or role claim, sessions kept as hashes in
  memory, the client secret in systemd's credential store, local operator
  tokens kept as the break-glass access (`OIDC_*` settings,
  `/api/v1/auth/*`).
- **Network sign-in, VPNs and pairing** ([ADR-0066](docs/architecture/decisions.md#adr-0066-network-sign-in-vpns-bluetooth-pairing-and-choosing-a-screen-to-share)): the shell is
  NetworkManager's secret agent and asks for Wi-Fi passphrases, 802.1X
  user names and passwords, key passphrases, VPN passwords and one-time
  codes when a connection needs them, with "Remember my sign-in info";
  enterprise Wi-Fi from quick settings opens a sign-in (PEAP or TTLS, the
  certificate check, an anonymous identity); OpenConnect servers are
  signed in to with `openconnect --authenticate`. Settings sets up 802.1X
  for Wi-Fi and Ethernet and adds OpenConnect, L2TP/IPsec, Cisco IPsec and
  OpenVPN connections, saved through the services bridge (`profile-save`)
  so that no secret is on a command line. Quick settings has a VPN tile.
  Bluetooth devices that need a PIN, a passkey or a comparison of numbers
  are paired in a dialog of the shell. The image gains `wpasupplicant` and
  NetworkManager's OpenVPN, OpenConnect, vpnc and L2TP plugins.
- **Choosing a screen to share** ([ADR-0066](docs/architecture/decisions.md#adr-0066-network-sign-in-vpns-bluetooth-pairing-and-choosing-a-screen-to-share)): screen sharing through the
  portal asks "Choose a screen to share" in the shell
  (`boswas-shell --choose-output`), with a map of the monitors.
- **Printing and scanning** ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)): CUPS with driverless
  printing over the network and USB, drivers for office lasers and
  inkjets and for Brother, DYMO and Zebra label printers, and discovery
  through avahi; Settings > Bluetooth & devices > **Printers & scanners**
  adds printers found on the network or USB (through cups-pk-helper, with
  an administrator's question), shows the queue, sets your default
  printer and removes printers. The new **Scanner** application scans to
  PNG, JPEG or a PDF of several pages through SANE (driverless eSCL and
  WSD included).
- **Smart cards and USB signing tokens** ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)): pcscd, OpenSC and
  p11-kit; Firefox ESR uses every token registered with p11-kit, and
  LibreOffice signs through its store; Settings > **Security keys & smart
  cards** lists readers and tokens and registers a maker's module.
- **An office suite, mail and web apps** ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)): LibreOffice Writer,
  Calc, Impress and Draw (GTK 3), saving in the Word, Excel and PowerPoint
  formats by default and opening them by default; Thunderbird for mail and
  `mailto:`; English and Hindi dictionaries; Chromium, and Settings > Apps
  > **Web apps**, which installs sites such as Outlook, Teams or Google
  Docs as applications of their own, each with its own profile. Document
  Viewer hands office documents to LibreOffice; Start pins Writer, Calc,
  Impress and Thunderbird.
- **A compatibility report kit for Windows applications** ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)):
  `boswas-compat-report` installs each installer into a fresh sandbox,
  looks for kernel drivers, starts it on a private desktop, takes a
  screenshot and writes `report.json` and `report.html`.
- **A screen reader for the whole desktop** ([ADR-0068](docs/architecture/decisions.md#adr-0068-a-screen-reader-for-the-whole-desktop-contrast-themes-and-colour-filters-without-a-gpu)): Orca is in the
  image; Super+Ctrl+Enter starts and stops it, also on the lock and login
  screens; the compositor gives it the keyboard through
  `org.freedesktop.a11y.KeyboardMonitor` (to the screen reader it started
  and nobody else); the shell's surfaces are an accessibility tree
  (AccessKit over AT-SPI), and the window switcher, Task View and the
  window menu announce their selection. Settings > Accessibility >
  **Narrator**: on or off, at sign-in, the shortcut, Orca's settings.
- **Contrast themes** ([ADR-0068](docs/architecture/decisions.md#adr-0068-a-screen-reader-for-the-whole-desktop-contrast-themes-and-colour-filters-without-a-gpu)): Lagoon, Dune, Dusk and Starlight, every
  text at least 7:1, in the shell, the compositor's own surfaces and the
  Boswas Qt applications (Settings > Accessibility > **Contrast themes**,
  `[accessibility] contrast_theme`).
- **Signed releases, tooling** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)):
  `build/scripts/release-repo.py` publishes a signed APT repository per
  update channel (`trixie-dev`, `-qa`, `-stable`; immutable pool,
  `Valid-Until`) and signs release files; `generate-sbom.py` writes a
  CycloneDX 1.5 SBOM of the image's Debian packages, the Boswas packages
  and the Rust crates; `boswas-os` writes the Boswas APT source, always
  `Signed-By` the Boswas key, with the channel from `update.conf` or the
  signed policy. Key custody: `docs/security/release-signing.md`.
- **Device certificates renewed without enrolling again** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)): after
  two thirds of their life, with a new key, over mutual TLS
  (`POST /api/v1/devices/{id}/certificate`); `boswas-device status`
  shows the validity.
- **Signed audit checkpoints** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)): the Control Plane signs the head
  of its audit chain every 100 events or hourly, writes each checkpoint to
  the journal for a SIEM, and `boswas-cp audit verify` detects edited,
  removed or reordered events and, with the SIEM's copies, a rewritten
  database.
- **An EDR requirement and benchmark checks** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)): `boswas status`
  gains `edr` (the required Defender for Endpoint, Wazuh, Falcon or other
  agent must run; signed policy or `/etc/boswas/edr.conf`) and
  `kernel-hardening`, `password-policy`, `ssh-hardening`, `core-dumps`,
  `time-sync`, `wine-direct`; `docs/security/benchmark.md` maps the
  controls to the CIS Debian Linux Benchmark's sections; `edr.md`
  describes deploying EDR agents and forwarding logs to a SIEM. Signed
  policies may set the update channel, the required EDR agent and direct
  Wine.
- **`SECURITY.md` and a support lifecycle** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)): how to report a
  vulnerability (the contact is the owner's to fill in), and Boswas OS
  3.x following Debian 13's security support, with the commercial terms
  left for the owner.
- **Device encryption like BitLocker** ([ADR-0070](docs/architecture/decisions.md#adr-0070-device-encryption-like-bitlocker-tpm-unlock-recovery-keys-and-escrow-secure-boot-as-policy)): the TPM 2.0
  unlocks the encrypted system disk at start-up (clevis 20, bound to PCR 7;
  PCRs 4, 9 and 14 by local configuration or policy), from the initramfs
  before any prompt. The installer adds a 48-digit recovery key in its own
  LUKS2 keyslot, with a key ID in a LUKS2 token, and shows it once; the
  first start seals the TPM protector and removes the installer's
  passphrase. When the TPM refuses, the boot screen asks for the recovery
  key and shows its ID. New `boswas-sysops` operations `tpm-status`,
  `tpm-enroll`, `tpm-reseal`, `recovery-key-rotate` and
  `recovery-key-show` (an administrator every time); Settings > Privacy &
  security > Device encryption; a desktop notice after a start that
  needed the recovery key. New image list `boswas-disk.list.chroot`.
- **Recovery-key escrow** ([ADR-0070](docs/architecture/decisions.md#adr-0070-device-encryption-like-bitlocker-tpm-unlock-recovery-keys-and-escrow-secure-boot-as-policy)): an enrolled device sends its
  recovery key to the Control Plane encrypted to its escrow key
  (RSA-3072, OAEP with SHA-256, bound to device, volume and key ID);
  `boswas-cp escrow init`, the private key in systemd's credential store;
  administrators retrieve a key in the dashboard or with `boswas-cp
  recovery-key show`, with a reason, audited before it is shown, and the
  device then replaces the key. Database schema version 3.
- **Secure Boot as policy** ([ADR-0070](docs/architecture/decisions.md#adr-0070-device-encryption-like-bitlocker-tpm-unlock-recovery-keys-and-escrow-secure-boot-as-policy)): the signed policy's
  `security.require_secure_boot` makes `secure-boot` FAIL on an installed
  device with Secure Boot off (non-compliant), with a resident notice on
  the desktop; `security.tpm_pcrs` chooses the PCRs. `tpm` passes only
  when the TPM unlocks the disk; `disk-encryption` names the protectors
  and whether the recovery key is escrowed.
- **Sharp X11 applications on scaled monitors** ([ADR-0071](docs/architecture/decisions.md#adr-0071-displays-and-sessions-sharp-x11-apps-on-scaled-screens-a-second-gpu-nvidia-switch-user-and-a-shortcut-editor)):
  `[xwayland] scaling = "native"` (default) gives the X server the
  monitors' real pixels and tells X11 toolkits the scale (XSETTINGS,
  `Xft.dpi`); `"enlarge"` keeps the old way. Settings > System > Display
  > Older apps.
- **Monitors on a second graphics device** ([ADR-0071](docs/architecture/decisions.md#adr-0071-displays-and-sessions-sharp-x11-apps-on-scaled-screens-a-second-gpu-nvidia-switch-user-and-a-shortcut-editor)): the
  primary device (`[graphics] primary`, else the boot device) draws, and
  every other device with connectors shows copies of its frames; devices
  added and removed while running. `/usr/lib/modprobe.d/boswas-nvidia-drm.conf`
  turns on kernel mode setting for NVIDIA's own driver where it is
  installed. HDR: the `outputs` answer reports what a monitor's EDID
  offers (`hdr`), nothing more.
- **Switch user** ([ADR-0071](docs/architecture/decisions.md#adr-0071-displays-and-sessions-sharp-x11-apps-on-scaled-screens-a-second-gpu-nvidia-switch-user-and-a-shortcut-editor)): on the Ctrl+Alt+Del screen and in
  Start's user menu; the session locks and sets logind's LockedHint, the
  new `boswas-sysops switch-user` starts a second greetd on the next
  virtual terminal in front of the caller's own locked session, and that
  login screen marks the people signed in and brings their locked session
  back instead of starting a second one.
- **A shortcut editor** ([ADR-0071](docs/architecture/decisions.md#adr-0071-displays-and-sessions-sharp-x11-apps-on-scaled-screens-a-second-gpu-nvidia-switch-user-and-a-shortcut-editor)): `[shortcuts]` in the
  compositor's configuration (47 actions, up to four combinations each,
  conflicts resolved by the more specific file; Super+L and Ctrl+Alt+Del
  fixed), the public control commands `shortcuts` and `capture-keys`
  (only for the window that has the keyboard), and Settings >
  Accessibility > Keyboard shortcuts.
- **Glass across the desktop, and live blur** ([ADR-0063](docs/architecture/decisions.md#adr-0063-one-glass-system-for-the-desktop-and-live-blur)): the
  shell and the compositor's own surfaces are the same Boswas glass as
  the applications, from one token table and one rule that raises a tint
  until text keeps 4.5:1. Start, quick settings, the notification centre,
  the widgets board and the other panels are the window backdrop; menus,
  tooltips, notifications, dialogs and Alt+Tab, the window menu and the
  snap layouts are flyout glass; the taskbar has its own tint
  (`taskbar-tint`, `taskbar` in `material.glass`). With OpenGL ES the
  compositor blurs the windows that really lie behind (the
  `ext-background-effect-v1` protocol, offered to every client), keeping
  the blurred brightness within a band so that text stays readable over
  any window; the blur is computed again only when something under it
  changed. With pixman (virtual machines, no GPU) glass shows the blurred
  wallpaper, which the compositor reads back from the shell without
  decoding a file. The active window's title bar shows the blurred
  wallpaper (the `mica` material), Task View lies on the desktop
  blurred, and the lock and login screens blur the wallpaper behind the
  sign-in view. In Start, the widgets board and the clipboard and emoji
  panels the icon under the pointer grows as in a dock. Transparency
  effects off or the Boswas Carbon preset turns glass off everywhere.
- **Windows shortcuts and menus** (ADR-0062): Super+S (search), Super+X
  (the quick-link menu), Super+Alt+D (the calendar), Super+T and Super+B
  (the keyboard on the taskbar and the notification area), Super+Home
  (minimise all but the active window), Super+Shift+Up and Down (full
  height and back), Super+U (Settings > Accessibility), Super+P (PC
  screen only, Duplicate, Extend, Second screen only, for the session)
  and Ctrl+Alt+Del (Lock, Sign out, Change a password, Task Manager,
  power); right-click menus on the Start button, the clock, the network,
  volume and battery button, Task View, the taskbar, the keyboard layout
  and Start's applications and search results (Open file location,
  Uninstall). Start's search finds Settings > System > Clipboard. The
  compositor gained the trusted commands `project` and `projection` and
  `night-light` with `active`, and the events `search`, `quick-links`,
  `calendar`, `focus-taskbar`, `projection` and `security`; the public
  socket's commands are unchanged.
- **Clipboard history** (Super+V; [ADR-0058](docs/architecture/decisions.md#adr-0058-clipboard-history-and-the-emoji-and-symbols-panel)):
  the last 25 things copied (text, pictures up to 8 MB, lists of files),
  newest first, with a search, Pin, Delete and Clear all. Enter or a click
  pastes the item into the window that had the keyboard (with
  Ctrl+Shift+V in a terminal). The history is kept in memory only; pinned
  items are kept in `~/.local/state/boswas/clipboard-pinned.json`, which
  only the user can read. What a password manager marks as secret is
  never kept, nor anything copied while the session is locked. Settings >
  System > Clipboard turns the history off (`[clipboard] history`) and
  clears it ("Clear clipboard data", `[clipboard] cleared_at`).
- **Emoji and symbols** (Super+. or Super+;; ADR-0058): emoji by category
  with skin tones, kaomoji and symbols, a search by name and keyword and
  the recently used ones. The item goes into the window through the
  clipboard, which then gets its previous content back. Colour emoji come
  from Noto Color Emoji (`fonts-noto-color-emoji`, now in the image's
  package list and recommended by `boswas-desktop`); the data is
  generated from Unicode's data (Unicode License v3) by
  `packages/boswas-desktop/tools/build_emoji.py`.
- **A widgets board** (Super+W, or the widgets button at the left end of
  the taskbar; [ADR-0059](docs/architecture/decisions.md#adr-0059-the-widgets-board)):
  cards for the weather, the coming week of Calendar, Clock's world
  clocks and next alarm, the system (processor, memory, disk, battery),
  what is playing and the newest picture in Pictures, each opening its
  application. Cards can be made small or medium, moved, removed and
  added back (`[widgets]` in `~/.config/boswas/shell.toml`). The board
  reads the applications' own files and fetches nothing from the network.
  The button shows the temperature while Weather's summary is fresh;
  Settings > Personalization > Taskbar > Widgets hides it (`[taskbar]
  widgets`).
- **Desktop icons** ([ADR-0060](docs/architecture/decisions.md#adr-0060-desktop-icons)):
  the files and folders of the desktop folder and the Trash (Home and This
  device too, when chosen) on the primary monitor's background. Click,
  Ctrl and band selection, opening with the default application, F2 to
  rename, Delete to the Trash, cut, copy and paste as in Files, moving by
  dragging (the places are kept in
  `~/.local/state/boswas/desktop-layout.json`), files dropped from other
  programs, and Windows' menus: View (icon size, auto arrange, align to
  grid, show desktop icons), Sort by, Refresh, Paste, New (folder, text
  document), Open in Terminal and the settings; Open, Open with, Cut,
  Copy, Rename, Delete and Properties on icons. A launcher on the desktop
  starts only when it is the user's own file and allowed to run. The
  settings are under Settings > Personalization > Themes > Desktop icons
  (`[desktop]`).
- **Boswas glass in the applications** ([ADR-0057](docs/architecture/decisions.md#adr-0057-boswas-glass-in-the-applications)):
  the Boswas applications, Control Center and the Compatibility Manager
  show the desktop background, blurred and tinted, behind their windows,
  as Windows shows Mica, with panes and cards of glass and frosted menus,
  popups and dialogs. The tint is raised wherever the picture would leave
  text under 4.5:1. Transparency effects off (Settings >
  Personalization > Colours) or the Boswas Carbon preset turns it off. In
  Control Center's lists of applications the icon under the pointer, or of
  the row with the keyboard focus, grows as in a dock (to 1.4 times, its
  neighbours to 1.15). The token file has `material.glass`.
- **New windows** ([ADR-0061](docs/architecture/decisions.md#adr-0061-controls-that-only-pretended-now-work)):
  Files, Terminal, Text Editor, Photos, Document Viewer, Calculator and
  Archive Manager have a "New Window" action (`--new-window`) that opens
  another window, in Start's menu and, since ADR-0062, behind "New window
  of" in the taskbar's menu, the middle button and Super+Shift+1 to 9;
  Photos and Document Viewer can have several windows now. The other applications keep one
  window and bring it forward. The toolkit has `fluent.NEW_WINDOW` and
  `run(..., multiple_windows=True)`.
- **New in Control Center** (ADR-0058 to ADR-0061): System > Clipboard;
  Network & internet > Ethernet: IP assignment (automatic, or a manual
  IPv4 address with gateway and DNS), DNS servers (up to three IPv4 and
  three IPv6), metered connection and the adapter's properties, through
  `nmcli`; Bluetooth & devices > USB: Open in Files and Eject for drives
  (through `udisksctl`; a drive the system uses, such as the live
  session's boot medium, is never ejected); Brightness on System >
  Display; the Widgets switch on Personalization > Taskbar; Desktop icons
  on Personalization > Themes. `boswas-control-center` recommends
  `udisks2` and `dbus-bin`.
- **The compositor** gained the user's settings `[clipboard]` (`history`,
  `cleared_at`), `[desktop]` (`icons`, `system_icons`, `icon_size`,
  `auto_arrange`, `align_to_grid`) and `[taskbar] widgets`; the shortcuts
  Super+V, Super+. and Super+; and Super+W, which it passes to the shell;
  and the trusted control command `paste`. The public socket's commands
  are unchanged. **`boswas-sysops`** gained `apt-install --no-recommends`.
- **A recommended display scale** (ADR-0055), as Windows recommends one:
  each monitor without a scale of its own gets one from its size (the
  EDID) and resolution, built-in panels judged from closer than external
  monitors, and never so large that less than 1024x720 logical pixels
  are left. A 13.3- or 14-inch 1920x1080 laptop panel gets 150 %, a
  15.6-inch one 125 %, a 24-inch 1920x1080 monitor 100 % and a 27-inch
  3840x2160 one 150 %. Unknown or implausible sizes, and the virtual
  graphics devices of virtual machines, stay at 100 %. `[output] scale` is
  now optional and the shipped `compositor.toml` sets none; a scale set by
  the user or the administrator, an old `scale = 1.0` included, is kept.
  Settings > System > Display marks the scale "(Recommended)" and
  choosing it again leaves the monitor automatic. The control socket's
  `outputs` reply carries `recommended_scale`, and the headless back end
  has `--headless-physical-size WxH` (millimetres).
- **Default applications** (ADR-0054): `boswas-apps` ships
  `/usr/share/applications/mimeapps.list`, so on a new system pictures
  open in Photos, PDF files in Document Viewer, text in Text Editor, music
  and videos in Media Player, archives in Archive Manager, folders in
  Files, calendars in Calendar, and web addresses and HTML in Firefox ESR.
  A choice in Settings > Apps > Default apps comes first.
- **Weather on the lock screen** (ADR-0051): the clock view of the lock
  screen shows a card in the bottom-left corner with the weather of the
  home place chosen in Weather (or its first place): the condition and the
  temperature, today's high and low, how warm it feels and the next four
  hours. The lock screen never uses the network: it reads a small summary
  that Weather writes to `~/.local/state/boswas/weather.json`, accepts
  only a regular file of the user, at most 16 KB, with sane values, and
  hides it when it is more than three hours old ("Updated at HH:MM" after
  an hour). The card is not shown in the sign-in view, on other monitors
  or on the login screen. The summary is written by the Weather window and
  by `boswas-weather --update-lock-screen`, which a hardened systemd user
  timer (`boswas-weather-update.timer`, in `boswas-apps`) runs a minute
  after the session starts and then every half hour. Only a place the user
  added is sent to Open-Meteo; without one nothing is fetched. The new
  compositor setting `[lock] show_weather` (on by default; the user's, not
  lock policy) is "Show weather on the lock screen" in Settings > Privacy
  & security > Lock screen, and reaches the lock screen in the
  compositor's `config` event.
- **Control Center laid out like Windows 11's Settings** (ADR-0049):
  eleven categories in the pane (Home, System, Bluetooth & devices,
  Network & internet, Personalization, Apps, Accounts, Time & language,
  Accessibility, Privacy & security, Boswas Update), the pages of a
  category as cards, the path above the page with Back (Alt+Left), and
  search that lists categories, pages, sections and single settings.
  Home shows the device (with Rename), the account, the network, the
  update state, dark mode and night light, Bluetooth devices, the
  background and the storage. Mouse, Touchpad and Keyboard are pages of
  their own, and "Other connections" became Ethernet and Airplane mode.
  Every `--page` key of earlier versions still works and leads to where
  its settings moved; the keys are in `--help` and the manual page.
- **New in Control Center** (ADR-0049), each on the system's own tools in
  fixed, validated forms:
  - System: rename the device (`hostnamectl`) and copy its
    specifications; storage cleanup recommendations (temporary files, the
    Trash, downloads not changed for 14 to 90 days, moved to the Trash);
    troubleshooters for the internet connection, sound, Bluetooth and the
    displays, read-only; restart into the firmware settings or the boot
    menu where the device supports it.
  - Bluetooth & devices: printers (CUPS's printers and default, a test
    page, installing printing support), cameras, USB devices.
  - Network & internet: VPN connections (import a WireGuard or OpenVPN
    file, connect, disconnect, remove), network adapters (on and off, data
    used, hardware address).
  - Personalization > Fonts: preview, install and remove fonts for the
    account.
  - Apps: Installed apps (origin, version, size; uninstall the way each
    was installed) and Optional features (codecs, printing, fonts,
    Firefox in the device's languages, developer tools).
  - Privacy & security: App permissions of sandboxed applications, with
    Revoke; Diagnostics & feedback; Access work or school under Accounts.
  - Boswas Update: Update history from APT's log, and the update options.
- **Taskbar, Start, multitasking and notification settings** (ADR-0049):
  - Taskbar: centred or at the left, hidden automatically (it leaves a
    sliver at the bottom edge and reserves no room), the Task View button,
    seconds in the clock, badges with the number of an application's
    notifications; "Taskbar settings" on a right-click of its background.
  - Start: three layouts, recently added and most used applications under
    "Recommended", folders next to the power button.
  - Multitasking: snapping on or off, the snap layouts on the maximise
    button and, new, when a window is dragged to the top of the screen;
    the windows of the current desktop or of all on the taskbar and in
    Alt+Tab.
  - Notifications: a daily schedule for do not disturb, banners off per
    application, how long a notification stays; the notification centre's
    settings button opens them.
- **Accent colour and transparency** (ADR-0049): eight hues of the
  palette for the shell, the window frames and every Qt application, each
  kept readable (4.5:1 for text on it) by the same rule in Rust and
  Python; transparency effects can be turned off.
- **Accessibility** (ADR-0049): text size up to 225 % (the shell, the
  title bars, the Qt applications); always visible scroll bars; colour
  filters (greyscale, inverted, greyscale inverted, corrections for
  deuteranopia, protanopia and tritanopia; Super+Ctrl+C), drawn with
  OpenGL ES; a magnifier (Super+Plus, Super+Minus, Super+Esc, up to
  1600 %); sticky keys and filter keys (slow keys, bounce keys).
- **The compositor's configuration** gained the tables `[accessibility]`,
  `[color_filter]`, `[magnifier]`, `[taskbar]`, `[start]`,
  `[multitasking]` and `[notifications]`, and `[appearance] accent` and
  `transparency`, `[keyboard]` sticky and filter keys; the control
  socket's `version` reports `color_filters`.
- **A new Boswas OS logo** (ADR-0047): a lowercase "b" drawn from geometry
  (a pill-shaped stem in front of a round bowl, a warm dot in the counter)
  in the palette's blues and sun, with wordmarks in Inter. It replaces the
  traced gold and silver mark on the boot screen, the boot menu, the
  installer, the Start button, About, the login logo, the wallpapers and
  the dashboard's favicon.
- **A new icon design** (ADR-0047), inspired by Windows 11's icons and
  drawn by Boswas: application, folder, device and file icons are objects
  with their own shape, soft top-lit gradients and a contact shadow,
  without tiles; line icons are thinner and rounder. Every icon keeps its
  name, so applications pick the new design up unchanged.
- **Snipping Tool** (`boswas-snipping-tool`, in `boswas-apps`; ADR-0046):
  screenshots of an area or the whole screen, now or after 3, 5 or 10
  seconds, taken through the desktop's capture screen (the user drags or
  confirms there, as with Print). The snip opens in an editor: pen,
  highlighter, arrows, rectangles, text, an eraser and crop in eight
  colours and three widths, with undo for every step, zoom and pan; copy,
  save as PNG or JPEG, open in Photos. Pictures can also be opened or
  pasted for markup. Pinned to Start for new users.
- **Weather** (`boswas-weather`, in `boswas-apps`; ADR-0046): forecasts
  for the places the user adds (it never locates the device), from
  Open-Meteo: current conditions, the next 24 hours, details (wind,
  humidity, pressure, UV index, visibility, precipitation, sunrise and
  sunset, cloud cover) and 10 days, in the units chosen; the last forecast
  is shown when there is no network. What it sends, and to whom, is in
  `docs/security/privacy.md`. Pinned to Start for new users.
- **Icons** for both, for the weather conditions and details, and for the
  drawing tools, in the Boswas Prism pack.
- **`boswas-desktop`** *(native desktop)*: a new package with five Rust
  crates and the session files.
  - **`boswas-compositor`**, the Wayland compositor (on Smithay), in place
    of KWin (ADR-0026, ADR-0036).
    - **Windows:** Fluent window frames (a title bar with the
      application's icon, minimise, maximise and close buttons, rounded
      corners, a shadow), move and resize, also from the keyboard, a
      window menu (Alt+Space), maximise, full screen, minimise.
    - **Arranging:** snapping to halves and quarters by dragging and with
      Super and the arrow keys, snap layouts from the maximise button, a
      window picker with live previews (Alt+Tab), Task View with desktops
      that are created and closed as needed (Super+Tab), show desktop.
    - **Motion:** windows open, close, minimise and come back with short
      animations and desktops slide; one setting turns it off.
    - **Displays:** resolution, refresh rate, scale, position and rotation
      per monitor, night light (also by schedule), and the screens turn
      off after a time without input.
    - **Input:** touch screens, touchpad gestures (three fingers for
      desktops and Task View), drawing tablets, several keyboard layouts
      (Super+Space), support for an input method that the administrator
      configures.
    - **X11 applications** run through Xwayland and are windows like any
      other (ADR-0034).
    - **Screen capture for other programs,** each time only after the
      user has allowed it (ADR-0037, see Security).
    - Back ends: `udev` (DRM/KMS, libinput, libseat), `winit` (nested, for
      development) and `headless` (software rendering, for tests).
      Configuration in TOML layers (`/usr/share/boswas/compositor/`,
      `/etc/boswas/`, `~/.config/boswas/`); a control socket that offers
      `version`, `lock`, `reload-config`, `outputs` and `capture` to
      everyone and everything else to the shell only.
  - **`boswas-shell`**, in place of plasmashell, the KDE screen locker and
    the SDDM greeter (ADR-0027, ADR-0035).
    - **Taskbar:** Start, Task View and the pinned and running
      applications in the centre, with window previews and menus; the
      tray, the keyboard layout, network, sound and battery, and the
      clock at the right.
    - **Start:** search over applications, settings and commands, pinned
      applications, all applications by letter, the most used ones, the
      user and power menus.
    - **Quick settings** (Super+A): Wi-Fi with the list of networks,
      Bluetooth with the list of devices, airplane mode, night light,
      power mode, do not disturb, media controls, brightness, volume and
      the choice of the sound output.
    - **Notifications** (Super+N): toasts, a notification centre and a
      calendar; do not disturb.
    - A display for the volume and brightness keys, Run (Super+R), screen
      capture (Print), and the password dialog for administrator actions,
      with a choice of administrator.
    - Desktop icons, the widgets board (Super+W), the clipboard history
      (Super+V) and the emoji and symbols panel (Super+.) (ADR-0058 to
      ADR-0060).
    - The lock screen (`--lock`, PAM service `boswas-lock`) and the login
      screen (`--greeter`, behind greetd), which lists the people who can
      sign in.
  - **`boswas-services`**: what the shell shows and controls, one thread
    per service: notifications, tray, media players, network, Bluetooth,
    audio, power, brightness, session and the polkit agent (ADR-0035).
  - **`boswas-services-bridge`**: the same network, Bluetooth, audio,
    power and brightness backends for the settings application.
  - **`boswas-ui`**: the drawing, text, icon and material library of the
    shell and the window frames, in safe Rust
    (`#![forbid(unsafe_code)]`).
  - **Session:** `boswas-session` (in place of `startplasma-wayland`),
    `boswas-session.target`, the greetd configuration
    (`/etc/boswas/greetd.toml`, enabled through a systemd drop-in, with a
    text-login fallback), the portal configuration (the GTK back end, and
    the wlroots back end for screen sharing), and a system-sleep hook
    that locks the session before suspend and hibernate.
- **`boswas-bootsplash`** *(native desktop)*: a new package, the Boswas boot
  screen in Rust in place of Plymouth: boot, shutdown, restart and the
  disk-unlock prompt, on DRM dumb buffers or the frame buffer, repainting
  only what changed. It shows the Boswas mark, which assembles itself as
  the screen opens, and a progress ring, drawn from vector outlines at the
  display's size (ADR-0050), and for an encrypted disk a text box in the
  style of the desktop; its text is set in Inter (ADR-0038). Its client
  is installed under Plymouth's name inside the initramfs only, so the
  disk-unlock scripts work unchanged; a systemd password agent serves
  prompts after the initramfs
  ([packages/boswas-bootsplash](packages/boswas-bootsplash/README.md)).
- **Boswas UI v3: the Fluent design language** *(native desktop)*:
  `desktop/ui/tokens.json` is the single source of the look: the layout,
  geometry, materials and motion of Fluent, with Boswas's own colours
  (the Prism hues on neutral greys, iris as the accent), icons and
  typeface (Inter). No font, icon, logo or wallpaper of Microsoft is
  used. The shell, the window frames, the boot screen, the Qt toolkit and
  the icon generator read the file; the KDE colour schemes `BoswasPrism`
  (dark, the default) and `BoswasPrismLight` are generated from it
  (ADR-0033, [desktop/ui](desktop/ui/README.md)).
- **`boswas_fluent`, the Qt toolkit of the Boswas applications** *(native
  desktop)*: a PySide6 library, installed by `boswas-branding`, that gives
  an application the Boswas UI look from the same tokens: a style for the
  standard Qt widgets, navigation view, settings cards, command bar,
  dialogs, flyouts, toggle switches, the keyboard focus ring. It follows
  the desktop's light or dark scheme while running (ADR-0039,
  [desktop/ui/qt](desktop/ui/qt/README.md)).
- **`boswas-apps`, the Boswas system applications** *(native desktop)*: a
  new package with the applications of the desktop, built on the toolkit,
  in place of KDE's (ADR-0040).
  - **Files** (in place of Dolphin): tabs, a navigation pane with the
    volumes and the Trash, four layouts with thumbnails, copy, move and
    delete in the background with progress, conflict questions and undo,
    ZIP and TAR, "Open with".
  - **Terminal** (in place of Konsole): tabs and profiles on its own
    xterm-compatible emulator, scrollback with search, links, colour
    schemes that follow the desktop.
  - **Text Editor** (in place of KWrite): tabs, encodings and line endings
    kept as they were, find and replace with regular expressions, session
    restore, printing.
  - **Calculator** (in place of KCalc): standard, scientific and
    programmer modes, date calculation and unit converters, with exact
    arithmetic.
  - **Photos** (in place of Gwenview): viewer, gallery, slideshow and an
    editor (crop, straighten, adjustments, looks, pen).
  - **Document Viewer** (in place of Okular): a PDF reader with tabs,
    search, outline, text selection and printing.
  - **Archive Manager** (in place of Ark): ZIP and TAR archives, 7z and
    RAR with the `7zip` package; extraction that cannot write outside its
    folder.
  - **Media Player:** music and video, a library from the files' tags, a
    queue, playlists, and the MPRIS interface that the shell's media
    controls use.
  - **Camera:** photos and videos from a camera of the computer.
  - **Clock:** alarms, timers, stopwatch, world clock, focus sessions.
  - **Calendar:** a calendar kept on the computer, with repeating events,
    reminders and iCalendar import and export. A small session service
    shows alarms and reminders while Clock and Calendar are closed.
  - **Task Manager** (Ctrl+Shift+Esc): processes grouped by application
    with "End task", performance graphs, start-up applications, users,
    details and services.
  - All of them run as the user (they refuse root), start other programs
    without a shell, and treat file names and file contents as hostile.
- **Boswas-Cursors pointer theme** *(native desktop, ADR-0043)*: the
  pointers are Boswas's own instead of KDE's Breeze: one family of 28
  drawings (a white arrow with a dark outline), every CSS cursor name, the
  X11 and toolkit names, an animated ring for busy states, sizes 24 to 96.
  It is the compositor's and the login screen's default, the session's
  `XCURSOR_THEME`, and Debian's default cursor theme (`x-cursor-theme`
  alternative) for GTK and X11 programs. Generated from
  `desktop/cursors`, installed by `boswas-branding`.
- **Boswas Prism icon pack** *(native desktop)*: the themes `Boswas-Prism`
  and `Boswas-Prism-Light`, 300 designs in 535 SVG files (applications,
  places, devices, mimetypes, and symbolic status and action icons in a
  light and a dark variant), every colour taken from the tokens. It is the
  default icon theme; the earlier `Boswas` and `Boswas-Light` themes stay
  installed ([desktop/icons](desktop/icons/README.md)).
- **Image** *(native desktop)*: `boswas-desktop`, `boswas-bootsplash`,
  `boswas-apps`, `greetd`, `xwayland`, `xdg-desktop-portal-gtk`,
  `xdg-desktop-portal-wlr`, `pipewire-bin`, `wireplumber`, `upower`,
  `power-profiles-daemon`, `accountsservice`, `qt6-wayland`,
  `breeze-icon-theme`, `pavucontrol-qt` and `fonts-inter`
  (`breeze-cursor-theme` and `kde-style-breeze` were dropped again when
  the pointer theme became Boswas's own, ADR-0043). The live session signs in through
  greetd's initial session.
- **Tests** *(native desktop)*: compositor end-to-end tests
  (`packages/boswas-desktop/crates/boswas-compositor/tests/headless.rs`:
  ordinary clients are offered no privileged protocol, a program the
  compositor starts is, the public control socket is limited, a window is
  mapped, listed, tiled, drawn and closed, the window picker, Task View
  and the window menu work from the keyboard, a program sees the screen
  only after the user allowed it and never while locked, an X11 program
  gets a window, a locked session stays locked when the lock screen dies,
  and only a lock client unlocks it); integration tests of the service
  backends against private D-Bus daemons and scripted stand-ins; the Rust
  suites of both packages, the `desktop/ui` and toolkit tests and one
  suite per application in `tests/unit/test_units.sh`; static checks for
  the Cargo versions, the trust rules, the commands of the public control
  socket, the files allowed to contain `unsafe`, the greetd and boot
  screen wiring and the icon pack; package, image, security and boot
  tests rewritten for the new desktop (the image and boot stages have not
  run yet).
- **Build** *(native desktop)*: the builder container and
  `build/scripts/build-packages.sh` gain the Rust toolchain (Debian's
  rustc and cargo 1.85) and the libraries the desktop links to. Cargo
  downloads the crates pinned in each `Cargo.lock` from crates.io.
  `boswas-bootsplash` needs `fonts-inter` at build time.
- **32-bit Windows applications (ADR-0022, supersedes ADR-0014):**
  `wine32:i386` (i386 is the only foreign architecture; the system stays
  amd64). PE detection cross-checks the machine field with the
  optional-header magic, and refuses damaged headers, DLLs and scripts with
  the reason. The device agent and Control Plane accept x86 entries. The VM
  test runs a real 32-bit program built from source and checks that it ran
  under WoW64, confined.
- **`boswas-sysops`** (ADR-0024): the only privileged helper. It offers fixed
  operations (APT, cleanup, firmware report, Flatpak remotes, Android
  runtime), each its own polkit action, with JSON Lines progress, safe
  cancellation and fixed exit codes.
- **`boswas-android`** (ADR-0025): Android runtime manager (Waydroid, opt-in
  after installation, VANILLA images), APK inspection (manifest, ABIs, split
  packages, signer) and install/launch/remove. Google Play is **not**
  offered. F-Droid is offered with a pinned signer certificate, alongside
  local APK files.
- **Control Center:** functional Update Center, Android page, application hub
  (Debian packages, Flatpak, AppImage, install from file), Hardware & Drivers
  (devices, drivers, missing firmware), Storage cleanup and live Network
  status ([docs/experience/control-center.md](docs/experience/control-center.md)).
- **Firmware in the image:** firmware-cirrus, firmware-bnx2, firmware-bnx2x,
  firmware-libertas, firmware-zd1211; `/usr/share/boswas/firmware/index.tsv`.
- **libfuse2t64** for AppImages built with the older runtime.
- **Tests:** offline installation scenario (`--scenario install-offline`),
  32-bit WinCompat checks in the VM, installer firmware stage, image checks
  for firmware, sources, Android and Google components.
- **Build:** the previous image is kept in `build/previous/<build ID>/`
  instead of being deleted.

### Changed
- **Every Boswas app in the NEW ERA design** ([ADR-0085](docs/architecture/decisions.md#adr-0085-new-era-the-design-language-the-animated-boot-screen-a-developer-first-image)):
  the apps' own painting follows the brand. Terminal: a green prompt and
  welcome, the brand's ANSI green and greys, a green cursor. Files,
  Archive Manager, Document Viewer: rounded thumbnails, a rounded accent
  selection band, rounded search marks. Photos, Media Player, Camera,
  Snipping Tool, Scanner: floating glass pills and panels over pictures and
  video, round buttons, green default pens. Calendar (green first, rounded
  day tiles), Clock (Orbitron times, round timer buttons), Calculator
  (rounded keys), Weather (readable scales in light), Task Manager (CPU in
  the accent, rounded graphs and rows), Compatibility Manager. Icon-only
  buttons are round in every app (the toolkit). The shell's agenda knows
  the green calendar colour.
- **NEW ERA design** ([ADR-0085](docs/architecture/decisions.md#adr-0085-new-era-the-design-language-the-animated-boot-screen-a-developer-first-image)):
  boot black and graphite with terminal green as the default accent (deep
  green in the light theme); a floating rounded glass taskbar whose Start
  button is the simplified mark; rounded glass panels, pill buttons and
  round icon buttons everywhere (no squares); Android-like pill tiles in
  quick settings; window frames with an accent border; an Orbitron clock
  on the lock and sign-in screens; a new default wallpaper, Prompt. The
  boot screen draws the new mark, blinks its cursor while the system
  starts and signs off at shutdown; the image ships developer tools.
- **The final Boswas OS logo** ([ADR-0083](docs/architecture/decisions.md#adr-0083-the-final-logo-gear-arc-and-prompt-boot-black-and-terminal-green)):
  the Boswas Group gear and arc with a command prompt whose cursor is
  terminal green, drawn from geometry (`desktop/branding/tools/build_mark.py`:
  dark, light, one-colour, simplified and app-icon versions), the
  wordmark in Orbitron ("BOSWAS" white, "OS" signal grey), boot black and
  terminal green across the boot menu, installer banner, login lockup,
  About tile, icon pack and wallpapers.
- **Boswas code under the MIT License** ([ADR-0079](docs/architecture/decisions.md#adr-0079-the-mit-license-for-boswas-code)):
  Boswas-authored files and the `boswas-*` packages are under the MIT
  License (`LICENSE`; `Expat` in `debian/copyright`) in place of the
  internal-use placeholder `LicenseRef-Boswas-Internal`, now that Boswas OS
  is for public use. The Boswas OS and Boswas Group names and logos remain
  trademarks (`LicenseRef-Boswas-Trademark`), which the MIT License does not
  cover. Debian components keep their own licences.
- **README rewritten for the public:** a header with the Boswas Group logo
  and the current Boswas OS mark and wordmark, as on the desktop and the
  boot screen (`docs/readme/header.png`), and a picture for each
  section, from the desktop and search to sign-in, Settings, the apps, the
  Windows apps, AI agents and the build, each marked with its version
  (`docs/screenshots/3.0-alpha1/`). The pictures are drawn by the
  repository's own picture tests with sample data (the shell's
  `round_pictures` gained a Start search picture); the terminal pictures
  show the real output of the commands they name.
- **No squares under the pointer: icons grow instead** ([ADR-0076](docs/architecture/decisions.md#adr-0076-no-squares-under-the-pointer-icons-grow-instead)):
  Start's pinned applications, rows, search results and footer buttons,
  every taskbar button (Start, Task View, applications, tray, status,
  widgets) and the panels' icon buttons no longer draw a square under the
  pointer or behind the active application; the icon grows around its
  centre (at most 1.4 times, within its button), the active application
  is the long accent line under it, and a button whose flyout is open has
  the accent line under it. The keyboard focus ring and contrast themes'
  outline stay; with reduced motion the icon takes its size at once.
  Controls that are text only keep the subtle hover layer.
- **Web apps show their website's own icon** ([ADR-0074](docs/architecture/decisions.md#adr-0074-the-first-run-on-a-laptop-the-reports-owner-every-title-bars-buttons-web-apps-own-icons)):
  every web app showed the Boswas web-app icon in Start, on the taskbar
  and in Control Center (seen on the Dell G15 5520). When the user
  installs one, Control Center now asks the website for the icon it
  publishes, as a browser does when it installs a site as an app: the
  icons of its web app manifest, its touch icon, its page icons, then the
  web app host's `/favicon.ico` (only that when the address leads to a
  sign-in page on another host). https only, no cookie, size limits, at
  most eight icon files and 20 seconds. A PNG is kept as sent, an ICO's
  largest image is converted to PNG in plain Python (checked pixel for
  pixel against Pillow), an SVG only without script or outside
  references; the file is `~/.local/share/boswas/web-app-icons/ID.png`
  or `.svg`, named by the entry's `Icon=`, and removed with the web app.
  Offline, or without a usable icon, the Boswas icon as before. Boswas OS
  still ships no vendor's logo; the suggestions keep the Boswas icon, and
  web apps installed before keep it until they are installed again.
- **The image build** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)): `build.sh` moves the ISO out of the
  work tree instead of copying it (unless `--keep-work`), and the image
  check also requires CUPS, avahi, SSSD, realmd, Orca, speech-dispatcher,
  Thunderbird, LibreOffice Writer, Chromium and the TPM unlock packages,
  refuses `system-config-printer` and `notification-daemon`, and requires
  the TPM unlock step in every initramfs. Since ADR-0073 it also fails on
  any installed package that provides `notification-daemon`.
- **The installed system's initramfs** ([ADR-0073](docs/architecture/decisions.md#adr-0073-what-the-images-boots-found-fixed-typed-notification-calls-glass-inside-its-buffer-this-machines-graphics-drivers-in-the-initramfs-no-live-packages-one-notification-server)):
  the boot screen's initramfs hook takes only the graphics drivers of the
  display controllers present when `/etc/boswas/bootsplash.conf` says
  `GRAPHICS_DRIVERS=present`, which the installer writes (the live medium
  keeps every driver). A graphics card added later shows the passphrase
  prompt on the firmware frame buffer until the initramfs is built again
  (`sudo update-initramfs -u`, or the next kernel update).
- **Colour filters without a GPU** ([ADR-0068](docs/architecture/decisions.md#adr-0068-a-screen-reader-for-the-whole-desktop-contrast-themes-and-colour-filters-without-a-gpu)): with pixman the compositor
  filters every pixel on the processor, so Settings no longer disables
  the colour filters there.
- **The host firewall** ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)): accepts the answers of printer and
  scanner discovery from the local link only (multicast DNS answers,
  unicast ones with a TTL of 255, WS-Discovery replies within 10 seconds
  of a probe); the device still answers no mDNS query.
- **Printers** in Settings became **Printers & scanners**; "Install
  printing support" remains only for systems where CUPS was removed
  ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)).
- **Release builds of tiny-skia** (ADR-0064): `boswas-desktop` builds the
  drawing library tiny-skia without integer overflow checks, as its own
  releases are (`[profile.release.package.tiny-skia]`), an exception to
  ADR-0032 for that crate alone; our own crates keep the checks. Start
  draws about 40 % faster.
- **The snipping selection** (ADR-0064) shows exactly the pixels it
  captures, framed on whole device pixels, also at fractional scales.
  Screenshots the compositor writes are somewhat larger PNG files (fast
  compression).
- **Coloured text in the light scheme** (ADR-0057): success, danger and
  info text in the Qt applications is a little darker, with glass on or
  off, so that it keeps 4.5:1 on glass as well.
- **Control Center's lists of applications** (ADR-0057): Installed apps,
  Optional features, Startup and App permissions show 24 px icons on rows
  that turn grey under the pointer; the list of the Software Center sits
  on the page instead of inside another card.
- **Start, quick settings and the notification centre fade and slide in
  the compositor** (ADR-0056); centred dialogs still fade in the shell.
- **Start like the 2025 Windows 11 Start** (ADR-0053): one scrolling page
  under the search box with Pinned (the first rows, "Show all" for the
  rest), Recommended and All; All lists the applications by category
  (Productivity, Creativity, Utilities & tools, Entertainment, Internet,
  System, Other), as a grid, or as a list under letter headings with an
  index of letters, and Start remembers the view (`[start] view` in
  `~/.config/boswas/shell.toml`). Start grows with the screen: eight
  columns of pins where the screen is at least 1600x900 logical pixels
  (832 pixels wide at 1920x1080), six on smaller ones, and up to 85 % of
  the screen's height (at most 1200 pixels); it was 642 by 726 pixels with
  six columns. Pins are 36 px (were 32). It scrolls smoothly with the
  wheel, follows a touchpad pixel by pixel, and can be used entirely from
  the keyboard; every application on its page has its right-click menu.
  The layouts are two rows of pins and two of recommendations by default,
  three and one, or one and three. The token file's `start-width` and
  `start-height` are replaced by the sizes of this layout.
- **Default pins like Windows'** (ADR-0053): a new user's taskbar holds
  Files, Firefox ESR and the Software Center (no longer Terminal, Settings
  and the Compatibility Manager); Start begins with Firefox ESR, Files,
  the Software Center, Settings, Photos, Calendar, Weather and Clock,
  then the other Boswas applications. Missing applications are skipped
  and Start is filled up with others; pins a user arranged are kept.
- **Bigger icons** (ADR-0052): the coloured Boswas Prism icons
  (applications, folders, devices, file types) fill their square as the
  Windows 11 icons do: 92 % of the canvas on the longer side (94 % for
  round objects, 88 % for square boxes), where they used about 64 to
  86 %. At the taskbar's 24 px an object is now about 22 px. The line
  icons and the Boswas OS mark do not change.
- **Other programs keep their own icons** (ADR-0052): Boswas Prism no
  longer draws icons under other programs' names (Firefox ESR, KDE's
  programs, Wine, htop and others), and both Prism themes look in
  `hicolor`, where programs install their own icons, before Breeze. The
  Qt toolkit, the shell and the compositor follow that order (the
  compositor now also reads PNG application icons), so Firefox ESR shows
  its own icon on the taskbar, in Start, in window frames and in Settings.
  318 designs in 555 files.
- **The boot screen, drawn from vectors and in motion** (ADR-0050): the
  mark and the text are no longer a bitmap and glyph atlases scaled to
  the display but vector outlines drawn at its exact size, sharp on every
  display, portrait and 4K included. At the start the mark assembles
  itself (its stem rises, its bowl sweeps round, its dot pops in with a
  warm glow) on a dark background lit softly in the brand's blues; a
  progress ring close under it replaces the ring of dots and fills when
  the boot reports its progress. The passphrase prompt glides in as the
  mark glides up; the shutdown and restart screens show the mark and fade
  in; the screen fades out at the end, and `quit` is answered once the
  fade is over (a fifth of a second later than before). Everything moves
  at the display's refresh rate and redraws only what changed;
  `boswas.splash=static` turns the motion off. The logical pixel follows
  the display's shorter side: a 1080x1920 portrait display had a unit of
  1.78 and now has 1.0. At build time `ttf-parser` replaces `fontdue`; no
  crate was added.
- **`boswas-branding`** *(native desktop)*: the default look is Boswas
  Prism (colour scheme `BoswasPrism`, icon theme `Boswas-Prism`, Breeze
  widget style), set as defaults for KDE applications in
  `/usr/share/boswas/kde-settings`. It installs the tokens
  (`/usr/share/boswas/ui/tokens.json`), both icon packs and the Qt toolkit
  `boswas_fluent` (and therefore depends on PySide6), and no longer has a
  postinst or triggers (it selected the Plymouth theme).
- **`boswas-preset`** *(native desktop)*: `apply` writes
  `~/.config/boswas/appearance.toml` (light or dark, wallpaper), merges
  the preset's colours into the user's `kdeglobals` for KDE applications,
  records the choice in `~/.config/boswasrc` and asks the compositor to
  reload. The new `reset` command returns to the default look, Boswas
  Prism; Control Center's "Reset to Boswas Default" button runs it.
  - The tool writes the three files itself and starts no program. It no
    longer runs KDE's `kwriteconfig6`, so `boswas-branding` no longer
    depends on `libkf6config-bin`; a `boswasrc` written by an earlier
    version is read as before.
  - The new content of all three files is prepared before the first is
    written. Each is replaced atomically with mode 0600, and a file that
    is a symbolic link or not a regular file is refused with a message
    that names it (earlier versions replaced a link by a file).
  - It has one way of applying: the Plasma branch, the `--layout` option
    and the `layout` field of the JSON answer are gone (ADR-0042,
    [desktop/presets](desktop/presets/README.md)).
- **`boswas-cli`** *(native desktop)*: `boswas-info` shows `Boswas Desktop
  <version>`; the `screen-lock` check reads the compositor's lock policy
  (`/usr/share/boswas/compositor/compositor.toml`,
  `/etc/boswas/compositor.toml`) and falls back to the KDE keys on a Plasma
  image.
- **Control Center** *(native desktop)*: settings are native sections of
  its pages, in place of the Plasma settings modules, and apply at once
  (ADR-0041):
  - Network (Wi-Fi with passphrase entry, Ethernet and VPN status,
    airplane mode, connection details), Bluetooth, Sound and Power,
    through the same backends as the shell's quick settings;
  - Display (monitors arranged by dragging; resolution, refresh rate,
    scale and orientation, with a fifteen second "Keep these display
    settings?" that reverts), night light, mouse, touchpad, keyboard
    layouts, colour mode, background, motion, and the lock and screen-off
    times, by writing the compositor's user configuration;
  - date and time, region and language, default and start-up
    applications, recent files;
  - user accounts: your picture, name and password, other people's
    accounts, adding and removing users, through AccountsService.
  - The sidebar search finds a setting and jumps to it; a second start
    brings the running window forward. The program is built on the Boswas
    Qt toolkit, and no KDE helper program is used any more.
  - About Boswas OS shows the desktop (Boswas Desktop and its version)
    where it showed the Plasma version.
  - Personalization lists and applies the presets and resets to the
    default look. The box that also applied a preset's panel layout is
    gone with the layouts (ADR-0042).
  - In the Bluetooth list a game controller and a tablet show their own
    icons (they had the mouse's).
- **Compatibility Manager** *(native desktop)*: built on the Boswas Qt
  toolkit instead of a style sheet of its own. "Install with Boswas
  Compatibility Manager" is now a desktop entry for Windows programs and
  installer packages, which Boswas Files offers under "Open with", in
  place of the Dolphin service menu. Opening such a file still means "Run
  with Boswas": the package ships the Boswas desktop's defaults for these
  types (`/usr/share/applications/boswas-mimeapps.list`), because Files
  would otherwise go by the name of the application (ADR-0042).
- **`boswas-sysops`** *(native desktop)*: the package policy refuses to
  install the pinned Plasma, KWin, SDDM, System Settings and Plymouth
  packages, and protects `greetd` in place of SDDM, plasma-workspace and
  kwin-wayland.
- **`boswas-compat`** *(native desktop)*: the `display` grant also binds the
  compositor's Wayland socket into the sandbox, and the `boswas-winapp`
  AppArmor profile includes the Wayland abstraction. Without `DISPLAY`
  Windows applications draw through Wine's Wayland driver. Since the
  session runs Xwayland, a Windows application started from Start has
  `DISPLAY` and gets the X11 socket as well (ADR-0034); which driver Wine
  then uses has not been tested.
- **`boswas-android`** *(native desktop)*: the session check asks for a
  Wayland session instead of naming Plasma.
- **`boswas-os`** *(native desktop)*: depends on `boswas-desktop`,
  `boswas-bootsplash` and `boswas-apps`.

### Removed
- **From the image** *(native desktop)*: `kde-plasma-desktop`,
  `kwin-wayland`, `sddm`, `sddm-theme-breeze`, `kde-config-sddm`,
  `plasma-nm`, `plasma-pa`, `powerdevil`, `bluedevil`, `kscreen`,
  `systemsettings`, `kinfocenter`, `xdg-desktop-portal-kde`,
  `kde-spectacle`, `plasma-systemmonitor` and Plymouth. APT pins
  (`boswas-exclude.pref`) keep `plasma-workspace`, `plasma-desktop`,
  `kde-plasma-desktop`, `kwin-wayland`, `kwin-x11`, `sddm`,
  `systemsettings`, `plymouth`, `plymouth-themes` and `plymouth-label`
  out; the image verify hook fails the build if one is installed.
- **KDE's applications from the image** *(native desktop)*: `konsole`,
  `dolphin`, `kwrite`, `ark`, `okular`, `gwenview` and `kcalc`. The
  Boswas applications take their place, and Boswas Terminal is the
  system's `x-terminal-emulator`. The KDE applications are not pinned out
  and still run when someone installs them.
- **From the repository** *(native desktop)*: the Plymouth theme
  (`desktop/branding/plymouth/`), the KSplash theme
  (`desktop/branding/splash/`), the Boswas Launcher applet metadata
  (`desktop/launcher/`, Kickoff under the Boswas name), the SDDM
  configuration and theme settings (`desktop/defaults/sddm/`), the Plasma
  environment script (`desktop/defaults/plasma-workspace-env/`) and the
  `ksplashrc` and `kscreenlockerrc` defaults.
- **What was still built for KDE programs that are not shipped**
  *(native desktop, ADR-0042)*:
  - Plasma: the Global Themes of the ten presets with their panel layout
    scripts and previews (`/usr/share/plasma/look-and-feel/com.boswas.*`),
    and the `netpbm` build dependency their JPEG preview needed;
  - Konsole: the colour schemes and profiles of the presets and of Prism
    (`/usr/share/konsole`) and the default profile (`konsolerc`);
  - System Settings: `kcm-about-distrorc`, the file of its About module;
  - Dolphin: the service menu of the Compatibility Manager
    (`/usr/share/kio/servicemenus`).
  - What KDE applications a user installs need stays: the colour schemes
    in `/usr/share/color-schemes`, the `kdeglobals` defaults in
    `/usr/share/boswas/kde-settings`, and the merge of a preset's colours
    into the user's `kdeglobals`.

### Security
- **What AI agents may do, in parts: the rest of the gap review's
  findings on the Agent Connector**
  ([ADR-0101](docs/architecture/decisions.md#adr-0101-what-an-agent-may-do-in-parts-interact-apart-from-read-the-log-by-consent-choices-that-end-calls-that-stop)):
  - **Looking is not acting.** Read access started applications and
    opened Settings. That is a level of its own now, `boswas agents
    interact`, between read and admin (`AGENTS="interact"` in the
    policy, and in the Control Plane's). People who chose read keep
    read, which only looks.
  - **The log by consent.** No level gives an agent your log any more:
    `boswas agents logs preview` shows what would be given, `boswas
    agents logs on` allows it. Boswas AI, which runs on the device,
    reads it without that.
  - **Turning agents off stops what runs.** `boswas agents off`, a lower
    level, or the agent taking its request back used to change nothing
    for a call that already ran. The connector now tells root's helper
    to stop; agent-root stops its command at once, boswas-sysops where
    its operation can stop safely. agent-root also reads the policy
    again while its command runs.
  - **A choice can end by itself:** `boswas agents admin --for 2h`.
  - **The record says who asked:** the name the agent's program gave and
    the program that started the connector.
  - **A plan's file is pinned.** A plan with `install-file` or
    `apt-install-local` keeps the SHA-256 of the file as it was when you
    approved; changed since, it is not installed under that approval,
    whatever is done to the plan in between.
  - **Settings** offers the fourth level and a switch for the log, shows
    who asked, and says why a level is not the one you chose.
- **What AI agents may do as root, after the engineering gap review of
  2026-12-29** ([ADR-0100](docs/architecture/decisions.md#adr-0100-the-agents-boundary-after-the-gap-review-of-2026-12-29-commands-as-root-off-a-policy-that-fails-closed-a-connector-that-trusts-nothing-it-is-sent)).
  The review's code findings on the Agent Connector were reproduced
  first, then fixed:
  - **Commands as root are off as shipped.** `/etc/boswas/agents.conf`
    now says `ROOT_COMMANDS="deny"`: the password prompt is consent to a
    command, not a limit on what it does. Boswas' own checked operations
    stay available with admin access. On an upgrade, a file the
    administrator did not change is replaced; an administrator who wants
    commands as root writes `ROOT_COMMANDS="allow"`.
  - **A policy that fails closed.** A mistyped line (`AGENTS='deny'`)
    was skipped and everything stayed allowed, also as root; a second
    `AGENTS="allow"` won over an earlier `deny`; a missing file allowed
    everything; text that is not UTF-8 ended the connector. Now what the
    device's file does not say is not allowed, a file that cannot be
    relied on allows nothing, and `boswas agents` says which line is
    wrong.
  - **Only root's own programs run as root.** A script in a home folder,
    which the agent itself could have written, ran as root under its own
    name. agent-root now walks the path as the kernel does and refuses a
    program when the file, a link to it or a folder on the way to it does
    not belong to root or can be written by others.
  - **Nothing a client sends ends the connector.** A list where a text
    belongs (`"uri": [...]`, `"name": [...]`) ended it with a TypeError.
    Messages are limited to 1 MiB and batches to 50, requests and tool
    arguments are checked, and a fault inside one request is that
    request's error. A seeded fuzz of 1,500 malformed messages is part of
    the tests.
  - **Output is bounded and filtered.** A program's output was held
    whole in memory before being cut; it is now read as it comes. What
    looks like a credential in a log or a command's output is left out
    before the agent gets it (the usual shapes, not a guarantee).
  - **A failure is reported as one.** A command as root that failed came
    back as a success, to the agent and in the person's record.
  - **The person's record stays readable.** A long call's line was cut
    into invalid JSON and then passed over silently; fields are now cut
    before they are written, credentials in the arguments are left out,
    the file is put aside at 4 MiB, and a record that cannot be written
    is said.
  Still open from the review: inspect and interact as separate
  permissions, per-agent identity, stopping an operation that already
  runs, and everything that needs hardware, a signing ceremony or a new
  interface (listed in the ADR).
- **The installer's passphrase** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)): before the fix above, the disk
  passphrase handed to the installed system was consumed as debconf's
  answers; the leak check of the test installations found neither it nor
  the recovery key in any log, debconf database, `state.json`, `/etc` or
  the journal.
- **Direct Wine denied** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)): the AppArmor profile
  `boswas-wine-direct` stops Debian's Wine loaders started outside the
  `boswas-winapp` sandbox, loaded at boot by `boswas-wine-policy.service`
  unless the policy's `DIRECT_WINE` is `allow`. A Wine binary a user
  brings along is not blocked, and since the security review the status
  says plainly that this stops casual use, not a determined user (the
  dynamic loader and user namespaces get past it too).
- **The screen reader's keyboard** ([ADR-0068](docs/architecture/decisions.md#adr-0068-a-screen-reader-for-the-whole-desktop-contrast-themes-and-colour-filters-without-a-gpu)): only the process the
  compositor started as `[screen_reader] command` (system files only) is
  answered, checked since the security review by the connection's process
  descriptor on every call; the keystrokes of Super+Ctrl+Enter are never
  grabbed. Orca runs Python the user can write, so an unsandboxed program
  of the same user can reach the keyboard through it, as on GNOME. With accessibility
  on, any program of the user can read the shell's and the Qt
  applications' accessibility trees (passwords only as bullets).
- **Secrets** ([ADR-0065](docs/architecture/decisions.md#adr-0065-work-and-school-accounts-domain-sign-in-on-the-device-single-sign-on-for-the-dashboard), [ADR-0066](docs/architecture/decisions.md#adr-0066-network-sign-in-vpns-bluetooth-pairing-and-choosing-a-screen-to-share)): the domain-joining password only on
  `boswas-sysops`'s standard input; network secrets kept by NetworkManager
  only when the person chose "Remember"; the OpenConnect password on
  `openconnect`'s standard input; the dashboard's client secret in
  systemd's credential store, its sessions as hashes in memory.
- **Pinned out** ([ADR-0067](docs/architecture/decisions.md#adr-0067-printing-scanning-security-keys-an-office-suite-mail-and-web-apps)): `system-config-printer` (whose udev part adds
  USB printers as root) and `notification-daemon`, both recommended by
  `chromium-common`; `cups-browsed` stays out. Since ADR-0073 also every
  other Debian 13 package that provides `notification-daemon`
  (`xfce4-notifyd`, `dunst`, `mako-notifier`, `lxqt-notificationd`,
  `mate-notification-daemon`, `notify-osd`, `awesome`, `cinnamon`,
  `gnome-flashback`, `gnome-shell`, `lomiri`, `phosh`, `python3-jarabe`;
  `plasma-workspace` was out already), so that only the shell owns
  `org.freedesktop.Notifications`; `boswas-sysops` refuses them too.
- **Two robustness fixes found by fuzz-style tests** ([ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)): a heartbeat
  with a number above 64 bits made the Control Plane answer HTTP 500, and
  a message whose `schema` was not a string raised an error in the
  privacy check instead of being refused.
- **The internal security review of round 8's first batch** (the
  project's own reviewers, not an external review; ADR-0065 to ADR-0069
  record each finding, its fix and what remains). High: any program of
  the user could, over AT-SPI, make the shell show a typed password
  (lock screen, polkit, network prompts) and click consent buttons; now
  the accessibility tree never carries a secret, and a screen reader's
  click on a control that reveals or consents only moves the keyboard
  there. High: 802.1X with the system's authorities accepted any public
  certificate; now a domain is required. Medium: editing a saved 802.1X
  profile dropped its CA certificate (now kept with `{"keep": true}`); the
  keyboard monitor's caller check could be passed with a connection made
  before the screen reader started (now a process descriptor on every
  call, and Orca starts without the session's code-path variables); a
  renewal in flight could undo a re-enrolment (now bound to the presented
  certificate); the WS-Discovery firewall rule was not limited to the
  link and let local programs open ports (now private and link-local
  sources, dynamic ports, Ethernet-like links only); direct Wine could be
  bypassed with the runner run on the host (now confined only inside the
  sandbox, and logins, cron and at wait for the policy). Low: single
  sign-on blocked by unauthenticated starts, audit actors by editable
  claims (now `oidc:NAME#REF`), realm-join trusting the controller's
  domain name, Kerberos to plain-http sites, home folders outside
  `/home`, offline credentials that never expired (now
  `OFFLINE_SIGN_IN_DAYS`, 30), the renewal key compared as text, keys
  taken by remotely opened dialogs (now dropped for 0.7 s) and pairing
  spam, a service answer trusting a Bluetooth device, `openconnect`
  without `--non-inter`, certificate content read as a path, other
  programs' windows on the login screen, a PKCS#11 module registered by
  an unchecked path, the report kit following links, and apt not tying a
  channel to its suite (now a pin). Also fixed: the realm-join password
  kept after the job in Control Center, and `%%` in web-app addresses.
- **Protocol trust** *(native desktop)*: ordinary applications get the
  application protocols only. Layer shell, session lock, the window list,
  clipboard control and the input-method protocols are offered only to
  programs the compositor starts itself, over a connection it creates for
  them; sandboxed clients (security context) never get them.
- **Screen capture only with the user's consent** *(native desktop)*: a
  program that asks for pictures of the screen (a screenshot tool, a
  recorder, screen sharing) waits until the user has allowed it in a
  dialog of the shell. Neither answer is the default. A mark on the
  taskbar shows while a program may capture, and a click on it stops the
  capture. Nothing is captured while the session is locked, and
  sandboxed programs are not offered the protocol. The question names the
  program by its process name, which a program can choose (ADR-0037).
- **X11 applications are not isolated from each other** *(native
  desktop)*: they share one X server, as on any X11 system. They cannot
  observe Wayland applications (ADR-0034).
- **The clipboard history** (ADR-0058) is the shell's, through clipboard
  control, which stays offered to the shell only. It keeps nothing a
  password manager marks as secret and nothing copied while the session
  is locked, keeps the rest in memory, and writes pinned items only to a
  file only the user can read. The compositor pastes for it with the
  trusted `paste` command, which names no keys, goes to the window that
  has the keyboard and is refused while the session is locked and on the
  public socket.
- **Live blur** (ADR-0063): every client may ask the compositor to blur
  what lies behind its own surface (`ext-background-effect-v1`); the
  client gets no pixels of what lies behind. For its own surfaces on
  pixman the compositor reads the wallpaper back from the shell's
  background surface through its renderer and still decodes no picture
  file.
- **The lock screen's background** (ADR-0064) comes from a file the
  desktop shell writes in the user's runtime directory,
  `$XDG_RUNTIME_DIR/boswas-shell-background` (mode 0600, replaced whole,
  never through a link). The lock screen reads it without following a
  link, only as a regular file of exactly the length its header gives,
  and makes every pixel opaque. A program of the user can choose the
  picture behind the lock screen through it, as it could set the
  wallpaper; it cannot unlock or show the desktop.
- **Ctrl+Alt+Del** (ADR-0062) reaches the compositor even while a program
  (a remote desktop, a virtual machine) has taken the other shortcuts,
  like Super+L. The security options screen asks for no password: Change
  a password opens Settings.
- **The shell and the user's settings** (ADR-0062): it sets two GSettings
  keys (`color-scheme`, `accent-color`) with `gsettings` and fixed
  arguments, never through a shell, and reads account pictures only as
  regular files of at most 8 MB, decoded within 8192 pixels on a side;
  the login screen reads only AccountsService's copies.
- **Launchers on the desktop** (ADR-0060) start only when they are regular
  files of the user with the execute bit set; others open as text. The
  desktop changes files without a shell and never through a symbolic link.
- **Input from other programs is not trusted** *(native desktop)*: what
  applications send as notifications, tray items and media information is
  read with fixed limits, and markup is removed. The polkit agent accepts
  requests from polkit only, and the password is checked by polkit's own
  helper.
- **The system applications** *(native desktop)* refuse to run as root,
  start nothing through a shell, never start a file by opening it without
  a question, and extract archives without following links or leaving
  the destination.
- **Settings cannot touch policy** *(native desktop)*: Control Center
  writes the user's layer of the compositor's configuration through one
  audited file writer and never `[policy]` or the trusted programs.
- **Compositor-owned lock** *(native desktop)*: locking blanks every output
  and takes input away from applications before the lock screen starts. If
  the lock screen exits without unlocking, the session stays locked and
  blank and the lock screen is started again. Only a lock client's unlock
  request, sent after PAM accepted the password, ends the lock.
- **Lock policy** *(native desktop)*: the session locks after ten minutes
  without input and before suspend. A user may shorten the timeout but not
  lengthen or disable it (`[policy] lock_idle_max_seconds`, read from the
  system files only).
- **Privileges** *(native desktop)*: the compositor and the shell run as
  the logged-in user, without setuid bits or capabilities; device access
  comes from the login session (libseat, logind). The boot screen daemon
  sets `no_new_privs`, enters a Landlock domain where the kernel has
  Landlock, and keeps three capabilities.
- **Memory safety** *(native desktop)*: the compositor, the shell, its
  service backends and the boot screen are Rust. `unsafe` is confined to
  seven audited source files (the PAM binding, descriptor passing, the
  EGL context, the copy into a capturing program's buffer, the boot
  screen's system calls); a static test fails if it appears anywhere
  else.

### Known limitations
- **Not yet run on real hardware or against real system services**
  *(native desktop)*: see the verification status above. The password
  dialog for administrator actions in particular has run against a
  stand-in for polkit only.
- **X11 applications** *(native desktop)* were drawn at scale 1 and
  looked soft on a scaled monitor; since ADR-0071 they draw at the
  monitors' resolution, and those that ignore every hint (xclock, xeyes)
  come out small unless Settings enlarges all X11 applications again.
- **The recommended scale, opening files and other programs' icons**
  (ADR-0055, ADR-0054, ADR-0052) have not been seen on a real system: the
  DRM driver's name and real monitors' sizes were not read on a device,
  the tests open pictures in stand-ins for Photos and Files, and Firefox
  ESR's own icon was stood in for too.
- **Live blur with OpenGL ES only** *(native desktop)*: with pixman,
  which virtual machines and computers without a GPU use, the shell's and
  the compositor's glass shows the blurred wallpaper and windows behind
  it do not show through (ADR-0063). Boswas glass in the Qt applications
  (ADR-0057) is still a blurred copy of the desktop background that does
  not follow the window's position: the toolkit does not ask for live
  blur yet. Live blur has run on Mesa's software rasterizer only, nested,
  at 100 %.
- **The work of ADR-0056 to ADR-0064** has run on the headless compositor
  (and, for live blur, nested on Mesa's software rasterizer) and on Qt's
  offscreen platform only: the drawing changes on no real GPU or vertical
  blank; the clipboard history and the emoji panel with no X11 program,
  no real password manager and no real GTK, Qt or Electron program; the
  new Control Center sections against no real NetworkManager, UDisks2 or
  systemd user manager; the new shortcuts and the media keys on no real
  keyboard, Super+P with no second monitor, the night light tint and its
  gamma check on no real display, dark mode reaching GTK programs and
  Firefox with a stand-in `gsettings` only. The packages built with Rust
  1.85 and all their tests, lintian found nothing and the package stage
  passed (2026-11-27); the unit stage and the virtual machine were not run
  for it. The emoji data was
  generated from Ubuntu 24.04's Unicode data; Debian 13's may differ,
  which `build_emoji.py --check` would show.
- **Left out of the shell's round** (ADR-0062): Super+K (Cast; ADR-0071
  reports what it would take); switching user from the Ctrl+Alt+Del
  screen (added by ADR-0071); Uninstall in Start's menus opens Installed
  apps, not the application itself.
- **Desktop icons** (ADR-0060) are on the primary monitor only, cannot be
  dragged into other programs, and an item on another drive cannot be
  moved to the Trash. The widgets board (ADR-0059) has no online feeds, by
  design, and no to-do card.
- **Still slow** (ADR-0064): the lock screen takes 72 to 117 ms from the
  lock request to the screen, not yet one or two frames. Task View at
  2560x1440, 200 % and 144 Hz on pixman is about 1 ms a frame over the
  budget at the 95th percentile, and its first opening after the start
  or a change of wallpaper is slower than before glass (a first frame of
  61 ms at that size). After Task View the compositor takes 148 MB at
  that size, 134 MB once its picture goes three minutes later (117 MB
  without that picture). A change of theme costs the shell 30 to 37 ms at
  the 99th percentile. The slowdowns glass brought on pixman (ADR-0063),
  the taskbar's included, are gone: the shell's frames in Start, the
  flyouts and the taskbar cost as much as before glass or less.
- **Round 8** ([ADR-0065](docs/architecture/decisions.md#adr-0065-work-and-school-accounts-domain-sign-in-on-the-device-single-sign-on-for-the-dashboard) to [ADR-0069](docs/architecture/decisions.md#adr-0069-trust-in-what-ships-and-in-the-fleet-signed-releases-sbom-certificate-renewal-audit-checkpoints-direct-wine-edr-and-the-benchmark)) has run against stand-ins and in labs
  only: the domain join and sign-in against a Samba AD lab (no FreeIPA,
  no Windows Server, no Entra Domain Services), printing to files with a
  private CUPS, Scanner with SANE's test backend, Orca on the headless
  compositor, apt with `gpgv` instead of Debian 13's `sqv`. NetworkManager,
  BlueZ and the portal have not answered the new prompts; no
  cups-pk-helper call has reached the real service; no real printer,
  scanner or token has been used. On the image in QEMU (ADR-0072) the
  direct-Wine profile was enforced by AppArmor, the shell registered with
  NetworkManager, CUPS ran and Orca started at the login screen without
  sound; nothing more of this round was tried there. The office list was
  estimated at 1.5 GiB installed; the image with it is a 3.0 GB ISO
  (3,170,951,168 bytes), its installed size not measured.
- **Left out of round 8:** Entra ID sign-in on the device other than
  through Entra Domain Services (no MFA or Conditional Access at
  sign-in), multi-tenant issuers for the dashboard, zero-touch
  enrolment, browsing `smb://` shares in Files; sharing one window (the
  portal back end of Debian 13 shares whole monitors), OpenConnect web or
  single sign-on, a keyring for agent-owned secrets; Microsoft 365's
  desktop applications, Teams' desktop client and Acrobat, Windows kernel
  drivers; braille on the image, contrast themes for GTK programs and
  Firefox, speech on the login screen (may need a sound server for its
  account); signed releases (the key ceremony and the repository server
  are the owner's), an external security review or penetration test, a
  service agreement and CIS certification.
- **Round 8, second batch** ([ADR-0070](docs/architecture/decisions.md#adr-0070-device-encryption-like-bitlocker-tpm-unlock-recovery-keys-and-escrow-secure-boot-as-policy), [ADR-0071](docs/architecture/decisions.md#adr-0071-displays-and-sessions-sharp-x11-apps-on-scaled-screens-a-second-gpu-nvidia-switch-user-and-a-shortcut-editor)): device
  encryption ran on the image in QEMU with a software TPM (ADR-0072), not
  on a real TPM or a vendor's firmware, and escrow, Control Center's
  Device encryption page and its Seal again were not tried there; Switch
  user has not run on a real logind or virtual terminals; the second-GPU
  paths are compile-checked only and NVIDIA is untested. Left out: a PIN with the TPM, FIDO2 and network unlock,
  automatic resealing after firmware updates, HDR, Cast. With the
  default PCR 7 the TPM does not check the kernel or the initramfs, so
  someone who can write the unencrypted `/boot` can get the disk key at
  the next boot (PCR 9 closes that).
- **The round-8 image** ([ADR-0072](docs/architecture/decisions.md#adr-0072-the-real-image-built-from-debian-13s-mirrors-booted-with-secure-boot-and-a-tpm-installed-with-disk-encryption-and-a-hardware-certification-kit)) has run in QEMU only, never on
  physical hardware, and its packages were built on an Ubuntu 24.04 host
  (the Rust packages without their tests), not in the Debian 13 builder.
  That ISO has the bugs its boots found: Files crashes on start under
  QEMU without KVM; desktop notifications from the Qt applications fail
  on Debian's QtDBus (the notice after a start with the recovery key,
  Clock's alarms); live-tools stays on installed systems; the 142 MB
  initramfs makes the installation regenerate it twice (68 minutes in
  QEMU without acceleration); the login screen's speech runs in the C
  locale; `xfce4-notifyd` is on it, a second notification server that
  D-Bus can start. All are fixed in the tree (ADR-0073), and **none of
  the fixes has been in an image yet**: Files' crash is explained from
  Qt's and QEMU's sources and measurements, not seen to stop; the
  notices were tested against a stand-in of the shell's service; the
  installer's new steps ran with stand-ins; the initramfs sizes were
  measured in a chroot. Under QEMU without KVM other Qt programs can
  still meet the emulator's defect behind the Files crash. The scripted
  boot test, its new `tpm` scenario and the image stages of `./test.sh`
  have not run.
- **What the internal security review left** (ADR-0065 to ADR-0069): a
  program of the user can still run code inside the screen reader and
  read every keystroke while it runs; non-secret text of the shell stays
  readable over AT-SPI; direct Wine is stopped for casual use only (the
  dynamic loader, user namespaces and a copied Wine get past it); one key
  signs every update channel; the domain password stays in the kernel
  keyring while offline; a stolen device certificate renews until the
  device is retired or re-enrolled; WS-Discovery replies are accepted
  from private networks behind a router and over tap VPNs; that
  sane-airscan probes from a dynamic port is unchecked with a real
  scanner. The `ProcessFD` caller check, the runner's attachment under a
  real bubblewrap and AppArmor, the firewall's IPv6 rules and the pin with
  Debian 13's apt 3.0 have not run.
- **Quick settings and Settings** *(native desktop)*: Control Center
  shows the proxy read-only. A password that an administrator sets for
  another user is stored as SHA-512 crypt, not with Debian's default
  scheme.
- **Screen sharing** *(native desktop)*: the portal for it is installed
  and has not been tested; the shell asks which monitor to share, and one
  window cannot be shared.
- **Input methods** *(native desktop)*: the compositor supports one, none
  is in the image.
- **The system applications** *(native desktop)* do less than what they
  replace: among other things the Document Viewer reads PDF only (office
  documents go to LibreOffice) and cannot annotate, and Photos
  loses XMP and IPTC data on save (syntax highlighting in the Text Editor
  and split panes in the Terminal exist since ADR-0102). None
  has run on the desktop yet, and the Camera has run against a stand-in
  only. The list is in ADR-0040 and in the verification document.
- **Displays** *(native desktop)*: no HDR (reported only); monitors on a
  second graphics device get a copy of each frame through memory, with
  no damage tracking or variable refresh rate, and those DRM paths are
  compile-checked only; NVIDIA's driver has not been tried (ADR-0071).
  Variable refresh rate exists (ADR-0048) and has not run on a real
  monitor.
- **Boot screen** *(native desktop)*: the picture of ADR-0050 has been
  seen as still frames, as a preview made from them, and on the image in
  QEMU with its passphrase and recovery-key prompts (ADR-0072), not yet
  on a computer's display. On a 16-bit frame buffer its background is not
  dithered and may show bands.
- **Weather on the lock screen** (ADR-0051): the update's systemd user
  units have not run under a real user manager, whose sandboxing options
  need unprivileged user namespaces (on by default in Debian 13).
  `XDG_STATE_HOME` set only in `~/.profile` is not seen by the user
  manager, so the update then writes where the lock screen does not look.
  The hours are labelled in the place's local time.
- **Accessibility** *(native desktop)*: the screen reader and the
  contrast themes have not run on real hardware ([ADR-0068](docs/architecture/decisions.md#adr-0068-a-screen-reader-for-the-whole-desktop-contrast-themes-and-colour-filters-without-a-gpu)); the snap-layout
  flyout and Task View's desktop strip are not announced. The magnifier
  and the colour filters have not run on real graphics hardware, and
  sticky and filter keys have run in unit tests only.
- **Presets** *(native desktop)*: the taskbar, Start and the lock screen
  follow a preset's light or dark variant and wallpaper, not its accent
  colour. The preview pictures still sketch the panel of the Plasma image.
  The presets' lock screen art is installed and not shown. No preset has
  been applied in a running session since the tool writes its files
  itself; the tests run in a temporary home.

## [1.0~alpha3] - 2026-10-04 (Device Agent, Compatibility Manager, Control Plane, Boswas OS experience)

### Added
- **The Boswas OS experience** ([docs/experience/README.md](docs/experience/README.md)):
  - **Identity (ADR-0005 revised):** the system presents itself as Boswas
    OS. `os-release` (`ID=boswas`, `ID_LIKE=debian`), console banners and
    motd, boot medium name, About page and live user all say Boswas OS.
    The remaining Debian references and why they stay:
    [docs/experience/debian-references.md](docs/experience/debian-references.md).
  - **Boot:** the Boswas OS Plymouth theme for boot, shutdown and the
    disk-encryption passphrase; a hidden GRUB menu on installed systems,
    keeping Debian's EFI directory for Secure Boot.
  - **Login and session:** a Boswas login screen logo and background, and
    the Boswas session start-up splash.
  - **Ten presets** (Horizon, the default, Midnight, Aurora, Slate,
    Carbon, Pearl, Ocean, Ember, Nebula, Classic). Each brings a Global
    Theme, colour scheme, light, dark and lock wallpapers, panel layout,
    icon treatment and Konsole profile; switch with `boswas-preset` or in
    Control Center ([desktop/presets](desktop/presets/README.md)).
  - **Icons:** the Boswas and Boswas Light icon themes, 61 designs for
    system settings, applications, Boswas applications and Windows
    compatibility ([desktop/icons](desktop/icons/README.md)).
  - **Desktop:** Boswas Launcher (KDE's launcher under the Boswas name)
    and a Boswas panel layout.
  - **Boswas Control Center** (new package `boswas-control-center`): the
    settings hub with the Boswas Security Center, Software Center, Update
    Center, About Boswas OS and, in live sessions, Install Boswas OS.
  - **Terminal:** the Boswas welcome and prompt.
  - **Live USB:** the live desktop starts directly, and installation is
    only by explicit choice (application menu, Control Center or boot
    menu). The new release-blocker boot test (scenario `usb`) checks this
    on a UEFI/Secure Boot USB boot, including that the internal disk is
    unchanged. An opt-in installed-system test is available
    (`./test.sh --install-test`).
- **`boswas-device-agent` package**
  ([docs/device-management/README.md](docs/device-management/README.md)):
  - **Identity:** a persistent, random device identity
    (`/var/lib/boswas/agent/identity.json`). It is never derived from
    hardware identifiers and never silently regenerated; it can be
    pre-provisioned to survive reinstallation.
  - **Configuration:** `device.conf` gains agent settings (Control Plane URL
    and pinned CA, remote commands, heartbeat and inventory intervals,
    inventory, telemetry, update and logging policies). Validation refuses
    secrets and insecure files (`boswas-device config validate`).
  - **Inventory:** allowlisted: OS, Boswas packages, Windows applications
    aggregated over users, Windows runtime health; with `standard` also CPU,
    memory, model and disk. Never serial numbers, MAC addresses or user names.
  - **States:** normalised device states (INITIALIZING, READY, DEGRADED,
    OFFLINE, UPDATING, ERROR, MAINTENANCE) with validated transitions, and
    application states.
  - **`boswas-device-agent.service`** (root, sandboxed):
    - local management API with kernel-credential authorisation;
    - Control Plane client over mutual TLS: enrollment with a one-time token
      and a device-generated EC key, heartbeats, inventory, posture, events;
    - a bounded offline outbox with capped exponential back-off;
    - signed policies;
    - typed command execution, idempotent and expiring;
    - agent updates through `boswas-agent-update@.service`.
  - **`boswas-session-agent.service`** (systemd user unit): the backend of
    the Compatibility Manager, and the executor of remote application
    commands as the logged-in user, through `boswas-winapp`.
  - **`boswas-device`:** status, identity, configuration, inventory, policy,
    commands, events, enrollment, maintenance.
- **`boswas-compat-manager` package (Compatibility Manager, PySide6):**
  - **Pages:** dashboard; application library with filters (All, Installed,
    Running, Updates, Blocked, Repair Required, Unsupported); system status.
  - **Install:** checks the installer first and refuses 32-bit installers
    with the product message.
  - **Application details:** read-only permissions; logs with copy, save and
    clear.
  - **Actions:** launch, stop, repair, update and remove (with an explicit
    removal plan).
  - **Boundaries:** it never runs Windows code or touches prefixes itself.
  - **Dolphin action:** "Install with Boswas Compatibility Manager".
- **Boswas Control Plane** (`control-plane/`, server package
  `boswas-control-plane`, Python stdlib + SQLite, ADR-0017;
  [docs/device-management/control-plane.md](docs/device-management/control-plane.md)):
  - device registry, enrollment with a device CA;
  - one-time enrollment tokens; an enrolled device re-enrolls only with a
    token issued for its ID (`token create --device`);
  - heartbeat, offline detection, inventory and posture;
  - typed command system (lifecycle QUEUED → SENT → ACKNOWLEDGED → RUNNING →
    SUCCEEDED/FAILED, EXPIRED, CANCELLED; idempotency keys; expiry);
  - Ed25519-signed, versioned policies;
  - catalog of 64-bit applications with stored installers (32-bit entries
    are UNSUPPORTED_ARCHITECTURE and never installable);
  - hash-chained audit trail;
  - operator API tokens with roles;
  - HTTPS API `/api/v1` on two ports: the device port (mutual TLS) and the
    operator port (dashboard and operator API; no client-certificate
    request, so browsers show no certificate prompt);
  - web dashboard;
  - `boswas-cp` administration.
- **`boswas-winapp`:**
  - new commands `inspect` (dry run), `stop`, `upgrade`, `runtime`, and
    `logs --launch` and `--clear`;
  - normalised application states;
  - MSI architecture detection;
  - policy keys `BLOCKED_APPLICATIONS`, `ALLOWED_APPLICATIONS`;
  - the managed policy layer (`/var/lib/boswas/compat/policy.conf`).
- **Tests:**
  - unit tests for every component (WinCompat 91, device agent 96,
    Compatibility Manager 105, Control Plane 31 including the end-to-end
    agent ↔ Control Plane tests over mutual TLS, CLI 25);
  - a device management image check;
  - a device management runtime stage in the image (real Wine, session
    agent, Compatibility Manager window, Control Plane);
  - device management checks in the QEMU boot test under AppArmor;
  - new static checks (64-bit only, no shell execution, no Boswas ID,
    service hardening).
- **Documentation:**
  - device management and Control Plane guides;
  - ADR-0017 to ADR-0021;
  - updated compatibility, privacy, security, CLI and build documentation.

### Changed
- **New Boswas OS brand (ADR-0008 revised;
  [desktop/branding](desktop/branding/README.md)):**
  - **Logo:** the Boswas OS "b" mark (gold stem and dot, silver ring and
    swoosh) replaces the Boswas Group gear everywhere: launcher icon, About
    page, boot menu, wallpaper, login and lock screens, installer banner,
    Compatibility Manager icon and dashboard favicon. It is traced from the
    supplied logo (`tools/trace_mark.py`).
  - **Typeface:** Orbitron is the brand typeface. The wordmarks are
    Orbitron outlines, and `boswas-branding` installs the font (SIL OFL 1.1).
  - **Accent:** the logo's gold replaces teal in the KDE colour scheme, the
    boot menu, the installer and the Control Plane dashboard.
- **64-bit only is final (ADR-0014):** Boswas OS v1 runs x86_64 Windows
  applications only. Every 32-bit refusal says "This application requires
  32-bit Windows compatibility, which is not supported by Boswas OS." The
  build fails if `wine32` or i386 multiarch appear.
- **Agent messages (never deployed in M1):**
  - the heartbeat is now liveness only (`heartbeat-v2`);
  - its former content is the status report (`status-report-v1`);
  - typed commands (`device-command-v2`) replace the draft command set.
- **`/etc/boswas/device.conf`:** now configuration only; the agent keeps its
  state in `/var/lib/boswas/agent`. `boswas device status`, `boswas info`
  and the management checks read the agent's identity and status.
- **`boswas-winapp` and the agent binaries** ignore the unit-test
  environment hooks (`BOSWAS_SYSROOT`), so a user cannot point them at a
  policy of their own.
- **Image:** `boswas-os` depends on `boswas-device-agent` and
  `boswas-compat-manager`. The builder image gains PySide6, Qt's offscreen
  platform and openssl.

### Known limitations
- **No Boswas ID:** operators use local API tokens; devices use
  certificates.
- **Control Plane scope:** single tenant, one policy per device (no group
  hierarchy), SQLite, no HA.
- **Device certificates** last 365 days; renewal means re-enrollment.
  The device key is not TPM-backed yet.
- **`UPDATE_AGENT`** needs a Boswas APT repository (M7) to deliver new
  versions.
- **Remote application commands** go to the active user's session only.

## [1.0~alpha2] - 2026-10-04 (Milestone 1: Windows compatibility platform)

### Added
- **`boswas-compat` package (WinCompat).**
  - **`boswas-winapp`:** `install`, `remove`, `list`, `launch`, `status`,
    `repair`, `logs`, `catalog` and `manifest validate`, with `--json` and
    stable exit codes.
  - **Prefixes:** one Wine prefix per application, owned by the user,
    stored in `~/.local/share/boswas/wine/<id>/` and seen as
    `/var/lib/boswas/wine/<id>/` inside its sandbox. Windows software never
    runs as root.
  - **bubblewrap sandbox per application:**
    - never visible: the user's home, `/home`, D-Bus, `/run`, or other
      prefixes;
    - only when granted: network, display, audio, GPU and folders;
    - cleared environment.
  - **AppArmor profile `boswas-winapp`:**
    - attached to the in-sandbox runner;
    - grants no capabilities, mounts, user namespaces or D-Bus;
    - nothing in a prefix may run as a Linux program;
    - Wine refuses to start unless the profile is enforcing.
  - **Compatibility manifest format v1:**
    - JSON schema plus a stdlib validator;
    - statuses `unknown`, `untested`, `experimental`, `tested`,
      `approved`, `blocked`;
    - pinned installer SHA-256 for validated statuses.
  - **Layered compatibility catalog:** managed, local and system layers;
    `blocked` in any layer wins.
  - **Policy:** `/etc/boswas/compat/policy.conf`, fail-closed.
  - **Prefix defaults:** no crash dialog; `winemenubuilder` disabled.
  - **Installer handling:** detection by signature, PE architecture check,
    NSIS/Inno/MSI silent switches.
  - **"Run with Boswas":** handler for `.exe` and `.msi`.
- **Device agent foundations** (`packages/boswas-device-agent/`, not
  packaged yet):
  - API v1 message models and JSON schemas (heartbeat, enrollment,
    compliance, commands);
  - `ControlPlaneClient`, `CredentialStore`, `PolicyVerifier`,
    `InventoryCollector` and `CommandHandler` interfaces, plus an offline
    client;
  - random UUID v4 device identity and validated `device.conf` writer;
  - closed privacy allowlists;
  - Windows application inventory collector;
  - Boswas ID boundary interfaces only.
- **`device.conf` contract:** `DEVICE_PROFILE`, `DEVICE_CERTIFICATE`
  (public certificate reference).
- **`boswas` CLI:**
  - `boswas winapp ...` runs `boswas-winapp`;
  - `boswas device status` shows profile and certificate;
  - new posture check `winapp-confinement`.
- **Tests:**
  - unit tests for WinCompat and the agent;
  - static checks for manifests and profile consistency;
  - package checks for `boswas-compat`;
  - image checks;
  - an end-to-end WinCompat runtime test in the image (real Wine and
    bubblewrap, isolation probes, policy refusals);
  - WinCompat checks in the QEMU boot test under the real kernel's AppArmor.
  - The Windows test application is built from source with MinGW-w64.
- **Documentation:** compatibility guide, device-management guide, ADRs
  0011–0016, milestone roadmap.
- **Security review of WinCompat:** seven findings, all fixed with regression
  tests (docs/compatibility/README.md, "Security review"). The most severe
  was a planted symlink that made the installer clean-up delete files in the
  user's home.

### Changed
- **`test.sh`:** a stage that exits non-zero without recording a failure
  (a crashed test script) is now recorded as a FAIL instead of passing
  silently.
- **Builder image:** gains `dh-apparmor`, `apparmor` and
  `gcc-mingw-w64-x86-64-win32`.
- **Build inputs:** the package build and the config hash include
  `compatibility/`.
- **Image:** `boswas-os` depends on `boswas-compat`. The image verify hook
  checks `boswas-winapp` and compiles the profile.

### Known limitations
- **64-bit Windows programs only.** 32-bit installers are refused with a
  clear message; adding `wine32` or a WoW64 Wine is an open decision
  (ADR-0014).
- **Empty catalog.** The system catalog is empty until applications are
  validated.
- **Permissive alpha policy.** The shipped policy allows unlisted
  applications, with no network.
- **Direct Wine use.** Direct `/usr/bin/wine` use is not mediated.
- **X11.** X11 applications can observe other X11 clients (Xwayland only
  under Plasma Wayland).
- **No device agent service yet:** no backend contact (Milestone 2).

## [1.0~alpha1] - 2026-10-04 (v1 Alpha)

First bootable foundation. Phases 0–2 complete, Phase 3 baseline.

### Added
- **Repository and build system:**
  - Repository structure and architecture documentation (ADRs, roadmap,
    update architecture, privacy, HCL).
  - `build.sh`: native on Debian 13, or containerised on other hosts. It
    produces the ISO, SHA-256 checksum, manifest and JSON build record.
  - `clean.sh`, `test.sh` and a `Makefile`.
- **Image:**
  - Debian 13 "trixie" live-build configuration with an explicit,
    documented package manifest and build-time exclusions.
  - KDE Plasma 6.3 desktop.
  - GRUB boot menu for BIOS and UEFI; Debian-signed Secure Boot chain.
  - Debian Installer in live mode. Its preseed enforces encrypted LVM
    (LUKS2), locks root and defaults the hostname to `boswas-device`.
- **Branding:** built from the official Boswas Group logo and lettering
  (traced vectors): boot menu, installer banner, Plasma global theme, Boswas
  Dark colour scheme, wallpaper, login and lock screens, launcher icon and
  About page.
- **`boswas-security`:**
  - nftables firewall (inbound deny)
  - systemd preset (firewall on; SSH off unless provisioned)
  - kernel hardening sysctls
  - auditd rules
  - journald retention
  - sudo and pwquality policy
  - sshd policy
  - security-only unattended upgrades
  - USB policy framework
- **`boswas-cli`:** `boswas`, `boswas-info` and `boswas-status`, with
  `--json` output, stable exit codes and unit tests.
- **`boswas-os`:** release identity, `/etc/boswas` (device and update
  configuration contracts) and a login banner.
- **Tests:** static checks, lintian, package manifest resolution, ISO and
  image content, security baseline, Wine, and a QEMU boot test (UEFI Secure
  Boot plus serial functional checks).

### Known limitations
- No device agent, Boswas ID, Store or WinCompat tooling yet (Phases 4–7).
- **Windows apps:** 64-bit only (no `wine32`).
- **USB policy:** not enforced.
- **Installed system:** no graphical boot splash.
- **Release artifacts:** not yet signed. Builds are not yet pinned to a
  Debian snapshot.
