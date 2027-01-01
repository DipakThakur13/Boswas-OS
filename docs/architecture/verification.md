# What has and has not been verified

The state of the native desktop on 2026-11-16 (3.0~alpha1). The reports in
`docs/reports/` describe the KDE Plasma image of 2026-11-12 and are not
repeated here.

"Verified" below means an automated test, or a check that a builder
recorded, in the build environment. That environment has no graphics
device and no physical test hardware. Until round 8 it could not reach a
Debian mirror or build the image; since the boot failure of 2026-11-16
(ADR-0044) the built packages were booted there in a virtual machine, on
another distribution's base system (see
[Booted in a virtual machine](#booted-in-a-virtual-machine)). In round 8
the image was built from Debian 13's mirrors, reached over HTTPS, and
booted, installed and unlocked in QEMU with Secure Boot and a software
TPM (ADR-0072; see
[Round 8: the image built from Debian 13 and booted](#round-8-the-image-built-from-debian-13-and-booted)).
What those boots found was fixed afterwards in the tree (ADR-0073; see
[Round 8: what the boots found, fixed](#round-8-what-the-boots-found-fixed)),
and images built since have them (the last one:
[Round 11, second part](#round-11-second-part-the-image-with-the-new-look-built-checked-booted-and-installed-adr-0107)).
Everything in [Not verified](#not-verified) follows from these limits:
nothing has run on physical hardware.

## Automated tests

Counted from the sources (`#[test]` attributes; `Ran N tests` for the
Python suites, which were run). The numbers move as work lands.

| Suite | Tests | What they cover |
|-------|-------|-----------------|
| `boswas-ui` (Rust) | 53 | The token file as the programs read it, drawing, text (also without the font configuration, and without any font), icons (looked up theme by theme as the icon theme specification says: a program's own PNG icon in `hicolor` beats Breeze's SVG of it, generic actions still come from Breeze, ADR-0052), the materials, the contrast rules for every accent colour in both schemes; drawing a part again under a clip, the stretched shadow, kept shaped text (ADR-0056); colour emoji (ADR-0058); glass (ADR-0063): both schemes have it, a tint raised only as far as text needs, glass over the luminosity band translucent and legible, the grain, translucent glass without its own shadow, the edges, a glass recipe saturating and graining the backdrop, a kept fill equal to one drawn directly; the faster paths of ADR-0064, each pixel for pixel against tiny-skia: rectangles on the pixel grid, a picture laid on an empty canvas, a kept picture blended in only the parts drawn, a rectangle drawn in parts, conversion to ARGB in any rectangle, large shadows let go of and drawn again the same |
| `boswas-compositor`, unit | 157 | The exit statuses, when a shell that ended is started again and when the login screen is given up, the messages for a missing seat or graphics device, the configuration layers and their rules (a user cannot relax the lock policy, name a trusted program or turn X11 back on; a damaged file is ignored alone), the shortcut table, snapping and the layouts of the window picker, Task View, the snap layouts and the window menu, the frame geometry, the clip geometry, animation timelines, capture regions (also on a rotated output), EDID names; the mode choice and frame pacing at high refresh rates (ADR-0048); the keys of ADR-0049 and their limits, the colour filter matrices, the magnifier's view, sticky and filter keys, snap layouts by dragging to the top, the title's text size; `[lock] show_weather` as a setting of the user (ADR-0051); the recommended scale for built-in panels and external monitors of many sizes, the cases that mean 100 % (no size, a size of the wrong shape, more than 1.6 m, virtual graphics devices), and which scale setting wins, an old explicit 1.0 included (ADR-0055); Super+V, Super+., Super+; and Super+W (Ctrl+V stays the application's), `[clipboard]`, `[desktop]` and `[taskbar] widgets` with their defaults and checks, the terminals that paste with Ctrl+Shift+V (ADR-0058 to ADR-0060); the shortcuts of ADR-0062 (their neighbours keep their keys, Ctrl+Alt+Del through an inhibitor, none while locked), night light turned on or off against a schedule, the projection choices, Num Lock over a reload, the settings page command; glass (ADR-0063): the background effect protocol's regions and double buffering, the passes against the token's blur, the reach and the damage it grows, the halved capture, the band and the saturation, the high-contrast preset record, and on Mesa's software rasterizer (llvmpipe, EGL surfaceless; the two tests pass without running where EGL gives no renderer) the shaders against a reference on the processor, no new blur for a still scene, drawing only inside the region's staircase, the band on white and on a dark green; ADR-0064: the elements in front filled with spacers up to a fixed count, the memory setting for the shell's trust only, Task View's blurred desktop in the output's order showing the same pixels, the darkened desktop standing for its two layers with pixman and with OpenGL ES (llvmpipe) at 100, 125 and 200 %, and let go of three minutes after Task View last faded |
| `boswas-compositor`, end to end | 29 | The real binary on its headless back end with real clients and the control socket: a login screen that keeps failing or cannot be started ends the compositor with status 4, and a desktop session stays; without a seat the compositor ends with status 3 and says why; a shell that says `quit` and leaves ends it normally; the login screen runs no X server; ordinary clients get no privileged protocol and a started program does; a configured input method gets its two protocols and nothing else; the limits of the public control socket; a client drawing at its output's refresh rate (60 and 144 Hz); a window's life; the window picker, Task View, snap keys and window menu through injected keys; screen capture only after the user's answer and never while locked (with `grim`); an X11 program through Xwayland (with `xclock`); the lock across a crashed lock screen; the lock screen learning `[lock] show_weather` (ADR-0051); a 27-inch 3840x2160 monitor (`--headless-physical-size 597x336`) getting 150 % and `recommended_scale`, a scale that is set winning over it, and 100 % without a size (ADR-0055); an output with nothing new is not drawn and frame callbacks still come at its pace (ADR-0056); the shell's `paste`: Ctrl+V for an editor, Ctrl+Shift+V for `foot`, the window reads the clipboard, nothing while locked, refused on the public socket (ADR-0058); Num Lock at start, after a change in Settings and over a reload, night light turned on now holding against the schedule until Settings changes it, every shortcut of ADR-0062 reaching a subscribed client, Super+Home, Super+Shift+Up and Down, and `project` with one monitor (ADR-0062); `tests/invisible.rs`: a layer surface of one fully transparent single pixel adds no damage and still takes the pointer, and a small surface appearing in front and going damages only itself; `tests/taskview.rs`: Task View opened and closed again draws no card and no strip (ADR-0064) |
| `boswas-services`, unit | 60 | Parsers, limits, conversions and policies of the ten services; what the lock screen, the login screen and Settings may each ask for |
| `boswas-services`, integration | 85 | Every service against two private `dbus-daemon` processes and scripted stand-ins (see below): notifications, tray, media, network, Bluetooth, audio, power, brightness, session, the polkit agent, start-up and shut-down, buses that go away, and that no secret reaches the log |
| `boswas-services-bridge` | 5 + 1 | The command parser, and the program itself: it reports states, answers bad lines and ends with its input |
| `boswas-shell` | 241 + 4 | Every surface drawn without any font; what is reported when no font is installed; every surface drawn in both schemes and checked for controls inside the surface and reachable by keyboard; the taskbar's grouping and layout, Start's search, toasts and the notification centre, the dialogs (Run without a shell, the polkit dialog, the choice of administrator), the capture mark, pinned applications, the greetd messages, the PAM conversation, the users the greeter lists; the desktop settings of the `config` event, the taskbar at the left and without Task View, Start's layouts and recommendations, the do-not-disturb schedule over midnight, the least time a toast stays, the list of notification senders and of applications first seen; the lock screen's weather summary (every bad value rejects it; only a regular file of the user, at most 16 KB, not through a link, not blocked by a FIFO; old and future summaries; the hours that are still ahead), the card's place at every text size clear of the clock, the hint and the status icons, and that it appears only in the lock screen's clock view on the interactive output, with the setting on (ADR-0051); Start (ADR-0053): the default pins and that choosing a view does not freeze the taskbar's defaults, the category rules, smooth scrolling and revealing the focused control, the keyboard reaching every part of the page, and a bound on the cost of drawing it again; opening files (ADR-0054): types from the name, the order of the `mimeapps.list` files, defaults that are not installed, added, removed and hidden entries, sub-directory ids, `Exec` turned into an argument list for hostile file names, the shipped default applications (each declared by the entry it names), the fallback to `xdg-open`. Drawing (ADR-0056): a hover redrawn in part is pixel for pixel the whole drawing (Start in its three views, the taskbar, quick settings, the notification centre, a menu and the lock screen, at 100 and 150 %), a pass across Start's controls redraws under 5 % of its pixels, Start opens without rasterising an icon once the icons are prepared, and in release builds a budget for Start at 200 % (45 ms for a whole frame, 6 ms for a hover change). The clipboard history and the emoji panel (ADR-0058): the cap, duplicates and Clear all, the secret hints, the choice of type to read, rich text to text, damaged, linked and oversized pinned files, the transfer limits, emoji search, recent items and tones, the Turn-on edit, both flyouts at 100, 175 and 225 % with and without fonts and the emoji font. The widgets board (ADR-0059): the arrangement and its file, the taskbar's button and its place, Calendar's repeating events (and a committed copy of a cross-check against Calendar's own model, `tests/fixtures/calendar/`), time zones from `/usr/share/zoneinfo`, Clock's file, the newest picture. Desktop icons (ADR-0060): the grid and the order, the places file, names and free names, the Trash, copying and moving without links or overwriting, the launcher rule, the View menu's edit of `compositor.toml`, the menus, the rename field. The end-to-end tests run the real compositor and shell: `tests/opening.rs` (Print, a click on the notice, and a stand-in Photos gets the picture; "Open folder", and a stand-in Files gets the folder's `file://` address), `tests/clipboard.rs` (copy, Super+V, Down and Enter paste the right item; a password manager's item is not kept; Ctrl+P writes the pinned file with mode 0600; Super+. inserts an emoji and the clipboard is given back; with the history off nothing is kept until Turn on) and `tests/desktop.rs` (Ctrl+Shift+N makes a folder, typing renames it, Delete trashes it with its info file; Super+W, Tab and Enter open Weather). The round of ADR-0062: the new-window action and its stand-in, every right-click menu with the tools installed and missing, every Settings page key against Control Center's catalogue, the GSettings mapping and "only when different", the account picture's limits and round crop, the security screen's choices and keyboard order, the projection flyout, the taskbar's keyboard focus within the hover rule, the level's place on the lock screen, the night light tile's explanation and the battery button, the new control events. Glass (ADR-0063): the blur region's staircase, which surfaces ask for blur, the magnifier's targets, caps and easing, the sign-in view's darkening, a taskbar hover that fills nothing again. ADR-0064: a snipping drag drawn in parts equal to the whole drawing at 100, 125 and 200 %, with only strips drawn for small moves, and the selection showing the captured pixels; the shared background read back only whole and valid, and shown by the lock screen as the desktop drew it; the background drawn on several threads equal to the old one; the single-pixel colour channels; the compositor's memory setting not passed on; the preparation in slices, Start's panel made on another thread equal to one drawn directly, no icon looked up on the event loop, and in release builds no slice over 8 ms |
| `boswas-bootsplash` | 161 unit, 19 + 5 + 1 + 1 | The rasteriser (exact coverage, non-zero winding, reused buffers); the vector mark against resvg's rendering of the same SVG and each stage of its assembly; glyph outlines and kerning; the background's bloom and dither; the timing curves and the choreography (intro, fades, glides, breathing, a progress, the farewell, nothing moving with `--static`) (ADR-0050); rendering, layout on eleven display sizes (portrait included), damage, the protocol, both client dialects, the passphrase editor; the whole frame after a mode-set; devices handed over by the supervisor; the console left alone once a graphical session has it; the real programs headless with a pseudo-terminal (a second start, a boot screen that does not answer); the packaged units and initramfs hook; Debian's unmodified `askpass` in a scratch root (needs root and the helper, skipped otherwise); frame cost and damage of the intro, the ring, the glow, the glide, the caret and the text box |
| `desktop/ui` (Python) | 12 | The token file and the generated KDE colour schemes: references, the fixed values, the Fluent geometry, contrast, staleness; `material.glass` (ADR-0057) |
| `desktop/ui/qt` (Python) | 181 | The Qt toolkit on Qt's offscreen platform: theme, style sheet, widgets, navigation, contrast (every accent colour in both schemes), text size, scroll bars, single instance, workers; icons: a program's own icon in `hicolor` before Qt's theme (ADR-0052); Boswas glass (ADR-0057): legibility on black, white and saturated pictures, transparency off and the high-contrast preset, one backdrop per size step, popups and dialogs as glass, glass surfaces drawn once per size; the magnifier over time, with reduced motion and with the keyboard focus, no text moving; `--new-window` and the window a later start goes to (ADR-0061); a window's new backdrop made only after a pause in a resize, identical at rest (ADR-0064) |
| `desktop/icons` (Python) | 52 | The icon packs: the files match the generator, every required name exists, aliases repeat their design; every coloured Prism object fills 88 to 94 % of its square, centred, with a low shadow inside the canvas; no icon is named after another program; resolved the way the icon theme specification says, with stand-ins for `hicolor`, Breeze, Breeze Dark and Adwaita, a program's own icon wins over Breeze's drawing of it (ADR-0052) |
| `desktop/cursors` (Python) | 82 | The pointer theme: the sources match the generator, every CSS, X11 and toolkit name resolves after installation, the XCursor files are read back by libXcursor and match `xcursorgen` byte for byte, hotspots, animation frames, two installations are identical |
| `desktop/presets` (Python) | 72 (1 skipped here) | The presets and `boswas-preset`: it starts no program and names no KDE tool, writes its three files atomically, and refuses symbolic links |
| `boswas-compat-manager` (Python) | 111 (1 skipped here: `desktop-file-validate` is not installed) | The Compatibility Manager on the toolkit; the installer entry for Boswas Files and which application stays the default |
| `boswas-control-center` (Python) | 730 (5 skipped) | The categories, pages, deep links of earlier versions and search (ADR-0049), the lock screen's weather switch and its search words (ADR-0051), the recommended scale on the Display page (marked, shown without a setting, left automatic when chosen, written when a scale for every monitor is set; ADR-0055), another program's own icon in the application lists (ADR-0052); rows under the pointer grey and never black, with real hover events, in both schemes with glass on and off (ADR-0057); System > Clipboard (ADR-0058); the Widgets switch and the Desktop icons section, with the real compositor accepting every key written (ADR-0059, ADR-0060); Brightness on Display, the Ethernet section's `nmcli` commands, Eject's `udisksctl` steps, printing without recommendations, the pointer size passed to the user manager, and clearing the applications' recent lists (ADR-0061); every page added with them in a whole window on a fake root with fake programs, with the exact command or file change of each action; the settings framework and every section against stand-ins (a fake bridge, the real settings files read back as the compositor reads them); the file writer against symbolic links and read-only directories; the safety rules (only one module writes files, only one starts programs, every program in its fixed forms, no KDE program is named, opening any page runs nothing privileged and changes nothing); that every page the shell links to exists; the Users page against a stand-in for AccountsService and a scripted `passwd`, SHA-512 crypt against the specification's vectors |
| `boswas-apps` (Python), one suite per application | Terminal 303, Task Manager 261, Archive Manager 256, Files 230, Photos 208, Calculator 163, Media Player 136, Text Editor 132, Weather 129, Calendar 118, Snipping Tool 115, Reminders 103, Document Viewer 92, Clock 58, Camera 40 (2,344 in 15 suites) | Each application's logic (parsers, file operations, the terminal emulator against hostile input, 78 extraction tests with hand-built hostile archives, the compositor's capture request against a stand-in socket, Open-Meteo answers written from its documentation, Weather's summary for the lock screen and its update without a window: the setting in the compositor's three files, the units and clock from the locale, offline and root behaviour, atomic 0600 writes; Photos' background written to `appearance.toml`; `--new-window` in Document Viewer, Photos, Calculator, Archive Manager and Snipping Tool; Files' content and Calculator's keys as glass) and its window through real clicks and keys on Qt's offscreen platform, with stand-ins where the real thing would touch the system |
| `boswas-sysops` (Python) | 123 | The privileged helper's operations against stand-ins; `apt-install --no-recommends` (ADR-0061) |
| `packages/boswas-desktop/tools` (Python) | 4 (1 skipped where `unicode-data` is not installed) | The emoji data's generator: the committed `emoji.tsv` against Debian's Unicode data, `--check` (ADR-0058) |

One more `#[test]` in the compositor's end-to-end file is a helper
program for the others and is not counted, four more in the shell write
pictures of the lock screen, of Start, of the clipboard and emoji
flyouts and of the shell's menus and screens of ADR-0062 for people to
look at, and one measures how long the emoji panel takes to draw (all
five ignored unless asked for). On the tree with the work of ADR-0056 to
ADR-0061 merged, the desktop workspace's `cargo test --locked` passed 544
tests, failed none and ignored 5; with ADR-0062 merged it passed 583 and
ignored 6, and with ADR-0063 as well (7306311) 612 passed, none failed,
6 ignored. The release-only frame budgets of ADR-0056 passed on the
branch of ADR-0062. With ADR-0064 merged up to its Task View fold
(7f4b86b) 632 passed, none failed, 6 ignored; on the merged tree with the
fold (4b3b232) the package build's release run with Rust 1.85 passed 635
and ignored 6, and with the two fixes after it (08bafcd) 637. The release-only budgets, with the limit on a
slice of the preparation of ADR-0064, passed on that work's branch.
Three of the settings tests run against the real compositor on its
headless back end and are opt-in (`BOSWAS_TEST_COMPOSITOR=1`).

`tests/static/test_sources.sh` also runs two parts of the boot as they are
shipped, with stand-ins around them (ADR-0044): the live-config component
of the image (which user the live session signs in, for five kernel
command lines and sets of users) and the login screen's start script (what
follows each exit status of the compositor).

`tests/static/test_sources.sh` checks, for this round: that a public
control connection gets exactly `version`, `lock`, `reload-config`,
`outputs` and `capture`; that the privileged protocols are filtered by
client trust; that `unsafe` appears only in the seven audited files; that
the applications and the toolkit start no shell; and that `boswas-preset`
and the packages name no Plasma, Konsole or Dolphin program (ADR-0042).
The package stage (`tests/packages/test_packages.sh`) also checks that
`boswas-apps` ships Weather's update for the lock screen as a hardened
user service with its timer, part of the Boswas session and enabled for
every user by the postinst (ADR-0051); that `boswas-desktop` depends on
`xdg-utils`; and that `boswas-apps` ships the default applications in
`/usr/share/applications/mimeapps.list` (pictures in Photos, folders in
Files, web addresses in Firefox ESR), and that every desktop entry it
names but Firefox ESR's is installed by the packages (ADR-0054); and,
since ADR-0062, that `boswas-desktop` depends on `libglib2.0-bin`,
`dconf-gsettings-backend` and `gsettings-desktop-schemas`. The
unit stage (`tests/unit/test_units.sh`) and the package build of
`boswas-desktop` also run the tests of the emoji data's generator
(ADR-0058); the public control commands are unchanged, so the static
stage's pinned set still holds (`paste`, `project`, `projection` and
`night-light` are trusted commands). The static stage passed 82 checks on
the trees of ADR-0062 and ADR-0063, and of ADR-0064 (7f4b86b). Since
ADR-0068 the pinned public set is `version`, `lock`, `reload-config`,
`outputs`, `capture` and `screen-reader`, and since ADR-0071 also
`shortcuts` and `capture-keys`; round 8 also added static checks that run
the firewall's tests and check the release tools, and the static stage
passed 88 on the merged trees (0fb784b, 1026162). The package stage
gained checks for every part of round 8 (the identity package and its PAM
files, the chooser's configuration, the office and screen-reader lists
and defaults, the Scanner, the report kit, the APT source, direct Wine,
`edr.conf`, the release tools' tests; in the second batch device
encryption, the second greetd, the NVIDIA option file, and the review's
drop-ins and pin); it did not run on either tree, and ran on the packages
built for the image of ADR-0072, those of 7a9e49f (135 passed, none
failed, four skipped; `boswas-sysops`, for bd76c20, and `boswas-cli`, for
409d813, were rebuilt afterwards and not put through it again).
That work added six static checks (the mirrors of the live-build
configuration, `lb config` with HTTPS mirrors where live-build is
installed, the installer's disk-protect step twice, executable build
scripts, the SBOM before `lb clean`): 94 passed where live-build was
installed, 93 on the merged tree (a267ba1), which has no live-build.
ADR-0073 added four (the installer's `late_command`, the boot screen
hook's reading of its file and its choice of graphics drivers, the login
screen's locale) and one package check (the installed hook and greeter,
not yet run on built packages): the static stage passed 97 on 3b308d6.

### What the tests use in place of the real thing

- **System daemons:** scripted D-Bus peers that play NetworkManager,
  BlueZ, UPower, the power profiles daemon, logind, polkit, tray items
  and media players. `pw-dump`, `wpctl` and polkit's helper are shell
  scripts the tests write.
- **Graphics:** the compositor's headless back end, which renders in
  software. The clip shader for rounded corners and everything in the
  hardware back end are not executed by any test. The blur shaders of
  ADR-0063 run on Mesa's software rasterizer through EGL's surfaceless
  platform, where the machine has it.
- **Input:** key and pointer events injected through the control socket
  (`--test-input`).
- **Console and display of the boot screen:** a pseudo-terminal and a
  headless output or a mock display.
- **Qt:** the offscreen platform. It cannot drag, has no session to
  activate a window in and no clipboard of other programs.
- **Devices and services of the applications:** a fake camera, a fake
  media back end for sound output and device switching, a private
  `dbus-daemon` with stand-ins for the notification service and an MPRIS
  client, a fake services bridge for the settings.
- **Round 8 (ADR-0065 to ADR-0069):** stand-ins for `realm`, `sssctl`,
  `systemctl` and `dpkg-query` (sysops), NetworkManager's AgentManager and
  BlueZ's AgentManager1 and Device1 on private `dbus-daemon`s, an
  `openconnect` script, an OpenID Connect provider over HTTPS, a
  `scanimage` script, the `busctl` command lines for cups-pk-helper
  checked as they are built (no service answered them), a private
  `dbus-daemon` for the keyboard monitor's end-to-end test, throwaway
  OpenPGP keys made in the tests. The real services that also ran are
  listed under [Round 8](#round-8-work-accounts-connections-office-screen-reader-trust).
- **The user:** the build environment runs as root, and the applications
  refuse to run as root. Their tests patch that check or run the logic
  below it; the launchers were not started. Files' suite also passed as
  an unprivileged user.

Three end-to-end tests of the compositor need a program that is not a
build dependency (`grim`, `Xwayland`, `xclock`) and skip themselves
without it.

### Looked at by hand during development

Recorded by the builders; not repeatable from the test suite.

- The boot screen's frames as still pictures at 1024x768, 1366x768,
  1920x1080, 2560x1600 and 3840x2160; once, `mkinitramfs` with the
  package installed (with the initramfs tools of another distribution)
  and its unlock helper against the packaged daemon; a scratch package
  build of `boswas-bootsplash`, lintian-clean
  (`packages/boswas-bootsplash/README.md`).
- The boot screen drawn from vectors (ADR-0050), as review frames at
  1366x768, 1920x1080, 3840x2160 and 1080x1920: every state, the intro
  frame by frame, the ring's cycle, the glide to the unlock screen and
  back, the fades, the bloom with its contrast raised to look for bands,
  and a 25-frames-a-second preview made from the frames. Not at a
  display's refresh rate.
- The lock screen's weather card (ADR-0051): the headless compositor with
  the real `boswas-shell --lock` at 1920x1080 and 1366x768, on bright and
  dark wallpapers, at 100, 175 and 225 % text, in both schemes; while
  locked, the setting turned off and on with `reload-config`, the summary
  removed, a summary 1.5 hours old ("Updated at"), and a damaged one.
- Start of ADR-0053, as pictures of the shell: the category, grid and
  list views, at the top and scrolled, at 1920x1080, 1366x768 and
  2560x1440, at 100 and 175 % text, in both schemes, with every pin shown,
  with the index of letters, searching, and with the taskbar at the left;
  and live on the headless compositor: scrolling, the keys, the index,
  Show all, the right-click menus, and Start at 125 % scale. The
  screenshot's toast and its entry in the notification centre (ADR-0054);
  Settings > System > Display with the recommended scale (ADR-0055); and
  contact sheets of the Prism icons before and after ADR-0052, at 16 to
  96 px.
- The round of ADR-0056 to ADR-0061 (2026-11-26):
  - Drawing (ADR-0056): screenshots of the build before and after
    compared pixel by pixel at 1920x1080 and 125 % and at 2560x1440 and
    200 % (identical but for at most one colour level in 3 to 11 pixels of
    shadow corners, and a taskbar tool tip caught mid-fade); the
    compositor's fade and slide of a closing flyout frame by frame.
  - Boswas glass (ADR-0057): the black row in the Software Center's list
    reproduced on the headless compositor with a real pointer, and grey
    after; Installed apps on the Ocean, Classic and Pearl wallpapers,
    dark and light, at 175 % text, with transparency off and with the
    keyboard focus, with an icon growing (at rest, half-way, settled);
    other Control Center pages, dialogs and message boxes; Files,
    Calculator, Weather, Text Editor and Task Manager. A live tool tip was
    not caught.
  - The clipboard history and the emoji panel (ADR-0058), live with the
    real compositor and shell at 1920x1080 and 1366x768, at 100 and 175 %
    text, dark and light, with a search, and the card shown with the
    history off; the tests' pictures at 225 %; System > Clipboard.
  - The widgets board and the desktop icons (ADR-0059, ADR-0060), live
    with simulated services and a home with real Calendar and Clock files
    and a weather summary: every card, the weather on the taskbar's
    button, a card's menu, removing and adding cards; selecting by click,
    Ctrl and band, both menus, a new folder with the rename field, F2,
    Delete, copy and paste, a PDF opened by a double-click, icons moved
    with their places kept, View > Large icons, a file dropped from a
    PySide6 window; at 1920x1080 and 1366x768, 100, 175 and 225 % text,
    both schemes, dark and light wallpapers.
  - Control Center (ADR-0061): Display with Brightness, Power & battery,
    Ethernet and its IP dialog, USB, Activity history and Mouse pointer,
    whole windows in both schemes.
- The round of ADR-0062 and ADR-0063 (2026-11-26 and 27):
  - The shell's controls and shortcuts (ADR-0062), as pictures of the
    shell in both schemes at 100 and 200 %: every right-click menu,
    Start's application menu, the security options, the projection
    flyout with one and two monitors, the night light tile tinting and
    not available, the account picture in Start, on the lock screen and
    on the login screen, the level on the lock screen. Live on the
    headless compositor with the real shell, simulated services, injected
    input and logging stand-ins for the Boswas programs and `gsettings`:
    each menu entry and key started exactly the expected command (Super+X
    and Enter `boswas-control-center --page installed-apps`, the clock's
    menu `--page date-time`, the battery `--page power`, Ctrl+Alt+Del >
    Change a password `--page users --section your-account`, Super+U
    `--page accessibility`, the middle button and Super+Shift+4 the
    application's new-window action); `gsettings` was only read when the
    scheme already matched; Super+Shift+Up and Down on a `foot` window; a
    volume key on the real lock screen at 200 %; a `~/.face` picture on
    the lock screen and in Start.
  - Glass (ADR-0063): every glass surface of the shell and the
    compositor (the desktop, Start at rest and under the pointer, quick
    settings, notifications, a menu, a tooltip, the clipboard and emoji
    panels, the widgets board, the volume display, a toast, Alt+Tab, the
    window menu, the snap layouts, Task View, the quick-link menu, the
    projection flyout, the security screen, the lock screen and its
    sign-in view) on pixman, dark and light, at 100 and 200 %, and once
    each with transparency off and with the Carbon preset; live blur over
    a window of colour bands, nested on llvmpipe under Xvfb at 1280x800
    and 100 %, in both schemes. Contrast measured on those screenshots:
    see [Glass, measured](#glass-measured). An icon growing was caught
    nearly settled only (a screenshot is slower than the 150 ms).
- The second performance round (ADR-0064, 2026-11-26 and 27):
  screenshots of the builds before and after compared at 1920x1080 and
  125 % and at 2560x1440 and 200 % (the desktop, Start at rest, under
  the pointer and a page down, quick settings, notifications, a tooltip
  at rest): identical but for the clock and a taskbar tooltip caught
  mid-fade; the same shots against the tree with glass, at the same two
  sizes, identical but for the clock. The snipping selection differs on
  purpose: its frame is crisp and on the captured pixels (looked at side
  by side at both sizes). Task View at
  rest against the build before the single fading picture: identical at
  1920x1080 and 100 %, and but for the clock at 2560x1440 and 200 %;
  with reduced motion it opens and closes in one frame and ends as the
  animated one does. The magnifier still eases.
- Round 8 (ADR-0065 to ADR-0069, 2026-12-06), in both schemes: Access
  work or school (not connected, the connect dialog, a wrong password,
  connected) and the login screen's Other user and expired password; the
  shell's connection dialogs (the secret prompts, the enterprise sign-in,
  each pairing kind, the screen chooser with two monitors, the VPN tile
  and page) at 100 and 200 %, and Control Center's 802.1X and VPN dialogs;
  Printers & scanners with the add dialog and the queue, Security keys &
  smart cards, Web apps, Scanner, Document Viewer's print dialog with the
  test printers, the report kit's private desktop; every contrast theme
  on the desktop, Start, quick settings, a menu and the switcher, and
  Control Center in Dusk and Dune; the three colour filters with pixman;
  the dashboard's device page, policy editor and audit page in a headless
  browser. They caught overlapping dialogs in Control Center, corrected.
- The shell's surfaces under the headless compositor, with simulated
  services (debug builds contain a stand-in).
- A window's rounded lower corner in a nested run on OpenGL ES with
  Mesa's software driver.
- The desktop functions of ADR-0049, on the headless back end and nested
  on OpenGL ES with Mesa's software driver (llvmpipe): the taskbar centred
  and at the left, the accent colours, the taskbar hiding and coming
  back, Start at 175 % text, the snap layouts when a window is dragged to
  the top, the magnifier at 200 and 300 %, and all six colour filters.

- The desktop run from the built packages. The `.deb` files of the final
  build were unpacked (no maintainer script ran) and laid over `/usr` and
  `/etc` in a private mount namespace, so every program, data file and
  default was at its installed path. In it the packaged compositor ran on
  its headless back end (software rendering, no system services) as an
  unprivileged user, with the packaged shell and, started by their
  packaged launchers, all twelve system applications, Settings and Task
  Manager as Wayland clients: window frames, the taskbar with running
  marks, Start with the pinned applications, Task View with live previews,
  two windows snapped side by side, quick settings, in the dark and the
  light scheme; the Boswas-Cursors pointer; the presets listed in Settings
  by the packaged `boswas-preset`; the reminder service running for Clock.
  Every application was also looked at snapped to half of a 1600 pixel
  screen. That showed one defect, Calendar's toolbar drawn over itself at
  that width; it was corrected (the pane folds away, the toolbar takes a
  second row) and has tests now. Media Player and Camera were started with
  Qt's PulseAudio back end, see the note on Qt Multimedia below.
- Earlier, from the source tree: the same run with debug builds, whose
  shell contains stand-in services, so quick settings and the
  notification centre showed networks, devices and notifications.

Package builds: every package was built with `dpkg-buildpackage` and its
test suites in this build environment (an Ubuntu-based sandbox with the
1.85 Rust toolchain and build dependencies not checked, not the Debian 13
builder container), followed by lintian and the package test stage.
Result of the final run (2026-11-16, the tree with the pointer theme and
without the Plasma and Konsole data): the 13 device packages and the
Control Plane built with all their test suites (351 Rust tests in
`boswas-desktop`, 124 in `boswas-bootsplash`, 3,585 Python tests in the
other packages); lintian reported no errors or warnings; the package stage
passed 94 checks, failed none and skipped three for programs that are not
installed here (`apparmor_parser`, `desktop-file-validate`,
`update-desktop-database`); the static stage passed 72 checks; the unit
stage (`tests/unit/test_units.sh`) passed all 27 of its lines, the Rust
suites among them. After two late corrections (Calendar's narrow window,
and the directory of the default cursor theme's link in
`boswas-branding`) the two packages were rebuilt with their tests and the
package stage and lintian were run again on the final set, with the same
result. The builder container and `./test.sh` on Debian 13 still have to
confirm it.

The run after the boot corrections of ADR-0044 (2026-11-16, version
3.0~alpha1): the 13 device packages and the Control Plane built with all
their test suites (377 Rust tests in `boswas-desktop`, 151 in
`boswas-bootsplash`, 3,636 Python tests in the other packages); lintian
reported no errors or warnings; the package stage passed 100 checks,
failed none and skipped the same three; the static stage passed 81
checks. `boswas-desktop` was built twice more after late changes to its
session scripts (the compositor's messages go to the journal; the lines
shown with the text login fit a console), each time with its tests, and
lintian and the package stage were repeated on the final set. The boots
listed under "Seen on the final packages" ran on the build before the
change of wording; the `nomodeset` boot was repeated after it.

The run after the Control Center work of ADR-0049 (2026-11-22, version
3.0~alpha1, the same build environment): the 13 device packages and the
Control Plane built with all their test suites (428 Rust tests in
`boswas-desktop`, 154 in `boswas-bootsplash`, 3,929 Python tests in the
other device packages, 50 in the Control Plane; none failed); lintian
reported no errors or warnings; the package stage passed 100 checks,
failed none and skipped the same three; the static stage passed 82
checks. The unit stage and the boot in the virtual machine were not
repeated for this run. The first attempt stopped at `boswas-branding`:
its tests read the boot menu's theme, which the package build did not
copy; `build-packages.sh` now copies `config/live-build` too.

The run after the new boot screen (ADR-0050) and the lock screen's
weather (ADR-0051) (2026-11-22, version 3.0~alpha1, the same build
environment): the 13 device packages and the Control Plane built with all
their test suites (439 Rust tests in `boswas-desktop` with two ignored,
187 in `boswas-bootsplash`, 3,968 Python tests in the other device
packages, 50 in the Control Plane; none failed); lintian reported no
errors or warnings; the package stage passed 101 checks (the new one: the
weather update's user units and the postinst that enables the timer),
failed none and skipped the same three; the static stage passed 82
checks. The unit stage and the boot in the virtual machine were not
repeated for this run, so the new boot screen has not yet been seen on a
display.

The run after the icons, Start, opening files and the recommended scale
(ADR-0052 to ADR-0055) (2026-11-23, version 3.0~alpha1, the same build
environment): the 13 device packages and the Control Plane built with all
their test suites (458 Rust tests in `boswas-desktop` with three ignored,
187 in `boswas-bootsplash`, 3,980 Python tests in the other device
packages, 50 in the Control Plane; none failed); lintian reported no
errors or warnings; the package stage passed 103 checks (the two new
ones: boswas-desktop depends on xdg-utils, and boswas-apps installs
`/usr/share/applications/mimeapps.list` with entries the image has),
failed none and skipped the same three; the static stage passed 82
checks. After the build one guard was added to the recommended scale (an
aspect ratio stored as the size counts as unknown on built-in panels too);
the compositor's 123 unit tests were run again with it, the package was
not rebuilt. The unit stage and the boot in the virtual machine were not
repeated.

The run after the work of ADR-0056 to ADR-0064 (2026-11-27, version
3.0~alpha1, the same build environment, with Rust 1.85 as Debian 13 has
it, on the merged tree 4b3b232): the 13 device packages and the Control
Plane built with all their test suites (635 Rust tests in
`boswas-desktop` with six ignored, 187 in `boswas-bootsplash`, 4,066
Python tests in the other device packages, 50 in the Control Plane; none
failed); lintian reported no errors or warnings; the package stage passed
104 checks (the new one: boswas-desktop depends on `libglib2.0-bin`,
`dconf-gsettings-backend` and `gsettings-desktop-schemas`), failed none
and skipped the same three; the static stage passed 82 checks. Before
the build, `cargo check --locked --workspace --all-targets` with Rust
1.85 gave no warning in either Rust package. After it, two fixes went in
(08bafcd: the spacers counted again once live blur is in, and the drawn
background following the scheme, each with a test), and `boswas-desktop`
was built again with them: 637 Rust tests passed, none failed, six
ignored; with that package the package stage again passed 104 checks and
lintian reported nothing. The unit stage and the boot in the virtual
machine were not repeated.

Qt Multimedia in this environment: the sandbox has PySide6 6.12, whose
audio back end is PipeWire, and `libpipewire` without its configuration
files. Creating an audio output then crashes inside Qt, which is why the
Clock's chime was not heard and why Media Player and Camera were started
with `QT_AUDIO_BACKEND=pulseaudio` for the run above (they start and show
"no camera" and "nothing played" without a sound server). Debian 13 has
Qt 6.8, whose audio back end is PulseAudio, and the image installs
PipeWire with its configuration; the crash has not been tried there.

## Round 8: work accounts, connections, office, screen reader, trust

The work of ADR-0065 to ADR-0069 (2026-12-06), merged at 0fb784b. The
counts in the table of [Automated tests](#automated-tests) are those of
the round before; these are the suites on the merged tree, as the
coordinator ran them:

| Suite | Result |
|-------|--------|
| Desktop workspace, `cargo test --locked --workspace` | 725 passed, 0 failed, 11 ignored |
| Desktop workspace, `cargo +1.85.0 check --locked --workspace --all-targets` | clean |
| `boswas-bootsplash` | 187 passed |
| Control Center | 791 (6 skipped) |
| `boswas-apps` | 2,362 in 16 suites (Scanner, new: 14) |
| Qt toolkit (`desktop/ui/qt`) | 186 |
| Compatibility Manager | 111 |
| Control Plane | 102 |
| Device agent | 118 |
| CLI | 47 |
| `boswas-compat` | 124 (2 skipped) |
| `boswas-sysops` | 149 |
| `boswas-identity` | 8 |
| `boswas-os` | 7 (1 skipped) |
| `build/scripts` | 27 |
| `desktop/ui` tokens | 13 |
| `desktop/icons` | 52 |
| Firewall (`security/firewall/tests`) | 9 (1 skipped: no IPv6 in this kernel) |
| Static stage (`tests/static/test_sources.sh`) | 88 PASS |

**Not run for this round at the time:** the package build, lintian, the
package stage (`tests/packages/test_packages.sh`, which gained checks for
every part of this round), the image build and any boot. They ran later
the same day on the tree with the second batch, for ADR-0072: see
[Round 8: the image built from Debian 13 and booted](#round-8-the-image-built-from-debian-13-and-booted).
Of this round's work, the boots showed the shell registering with the real
NetworkManager as its secret agent, CUPS running with cups-pk-helper
activatable, Orca starting at the login screen (without sound) and direct
Wine denied under AppArmor; no domain was joined, no printer added, no
Bluetooth device paired and no network secret asked for there.

Five tests read the build machine's own `/nonexistent` and
`/etc/xdg/autostart`, which another worker's lab had changed; they now use
temporary directories (the coordinator's commits after the merges).

Run against real services in the development sandbox (an Ubuntu 24.04
machine, not Debian 13), by the workers:

- **Work accounts (ADR-0065):** a Samba 4.19 Active Directory domain
  controller (Ubuntu's packages) and a client, each in private namespaces
  with their own `/etc`, driven through the real `boswas-sysops` code:
  `realm-discover`, `realm-join` (also with a wrong password),
  `realm-status`, the four `realm-permit` modes and `realm-leave`; the
  password never reached the helper's log. Signing in through greetd's PAM
  stack as `alice@...` and `BOSWAS\alice` (home created 0700), a Kerberos
  ticket at sign-in that opened the controller's `netlogon` share, the
  lock screen's PAM service online and with the controller stopped
  (cached credentials; wrong passwords and unknown users refused), and an
  expired password changed through `boswas-password` and through the
  shell's `pam.rs`, both as an unprivileged user. The dashboard's single
  sign-on ran against a stand-in OpenID Connect provider over HTTPS with
  tokens signed by `openssl`.
- **Connections (ADR-0066):** no real NetworkManager, BlueZ or portal
  (see Not verified); stand-ins on private `dbus-daemon`s, and a stand-in
  `openconnect`.
- **Office (ADR-0067):** a private CUPS 2.4.7 (Ubuntu's): drivers listed
  (the Zebra one too), a test page printed to a 981 KB PCL file, a ZPL
  label, the queue, the user's default printer, the print dialog of
  Document Viewer listing the printers; `lpadmin` and `lpinfo -v` refused
  without privileges. The Scanner application with SANE's real test
  backend (a scan and a 10-sheet feeder batch). The firewall with real
  datagrams in network namespaces (IPv4 only). The compatibility report
  kit with the real `boswas-winapp` on a mingw-w64 `.exe` (no Wine here)
  and its private desktop with a real compositor and `foot`.
- **Screen reader (ADR-0068):** Debian's Orca 48.1 with Debian's libatspi
  2.56 against the headless compositor and the real shell (speech to a
  null device): the desktop, Start, quick settings, Alt+Tab, Orca's own
  modifier through the compositor's grab (Insert+T), the lock screen and
  the login screen, Orca's preferences window; AT-SPI tree dumps of the
  shell's surfaces with a python3-gi client.
- **Trust (ADR-0069):** apt 2.8 with `gpgv` against a repository published
  by `release-repo.py` (accepted; a foreign key, a changed `InRelease`, a
  changed `.deb` and expired metadata refused); the SBOM against the
  official CycloneDX 1.5 schema; certificate renewal between the real
  agent and the real Control Plane over mutual TLS; tampering with the
  Control Plane's SQLite file detected by `boswas-cp audit verify`; both
  AppArmor profiles compiled (not enforced: this kernel has no AppArmor);
  the dashboard in a headless browser.

## Round 8, second batch: device encryption, displays and sessions, the security review

The work of ADR-0070 and ADR-0071, and the fixes of the internal security
review of the first batch (recorded in ADR-0065 to ADR-0069), merged at
1026162 (2026-12-06). The suites on the merged tree, as the coordinator
ran them:

| Suite | Result |
|-------|--------|
| Desktop workspace, `cargo test --locked --workspace` | 772 passed, 0 failed, 11 ignored |
| Desktop workspace, `cargo +1.85.0 check --locked --workspace --all-targets` | clean |
| `boswas-bootsplash` | 188 (167 + 1 + 20) |
| Control Center | 826 (6 skipped) |
| `boswas-sysops` | 194 |
| Control Plane | 121 |
| Device agent | 127 |
| CLI | 55 |
| `boswas-compat` | 132 (2 skipped) |
| `boswas-identity` | 10 |
| `boswas-os` | 9 (2 skipped) |
| `build/scripts` | 28 |
| Firewall (`security/firewall/tests`) | 16 (1 skipped: no IPv6 in this kernel) |
| Static stage (`tests/static/test_sources.sh`) | 88 PASS |
| Unchanged since 0fb784b | `boswas-apps` 2,362, Qt toolkit 186, Compatibility Manager 111 |

Seen to fail once each under load and passed on reruns: the shell's
clipboard end-to-end tests (they wait fixed times) and one test of the
release tools in `build/scripts` (not identified). The boot screen's
intro test now judges only the frames a busy machine let it take (the
coordinator's commit after the merge of the disk work).

**Not run for this batch at the time:** the package build, lintian, the
package stage (`tests/packages/test_packages.sh`, which gained checks for
this batch), the image build and any boot. They ran next, for ADR-0072
(see the next section): device encryption was installed, unlocked by the
TPM and opened with its recovery key on the image in QEMU; nothing of
ADR-0071 was tried in those boots.

Run against real programs in the development sandbox (an Ubuntu 24.04
machine, not Debian 13), by the workers:

- **Device encryption (ADR-0070):** a LUKS2 volume on a loop file with
  real cryptsetup 2.7, clevis, jose and tpm2-tools, bound to a software
  TPM (swtpm over a socket), driven through the real `boswas-sysops` code:
  the installer's step, the first boot's sealing and the removal of the
  installer's passphrase, the TPM's unseal opening the volume, an extended
  PCR 7 making the TPM refuse and the recovery key working instead,
  resealing, rotation (also requested by the agent), showing the key, a
  typed key with spaces accepted and a wrong one refused, and no key or
  passphrase in any output, log, state file or audit text (29 of 29;
  "opening" means `cryptsetup open --test-passphrase` against the real
  keyslots). The initramfs script itself with Debian's
  `/usr/lib/cryptsetup/functions`, cryptsetup, clevis, jose and swtpm
  (10 of 10: TPM unlock before any prompt, the recovery request with the
  key ID after a PCR change, with a passphrase, without a TPM, on the
  console, a volume without a protector left alone, the record written).
  Escrow between the real agent and the real Control Plane over mutual
  TLS: upload, decryption check, list, retrieval with a reason and its
  audit event, the rotation request, the new key superseding the old; a
  policy requiring Secure Boot making the device `NON_COMPLIANT`. Pictures
  of the boot screen's recovery prompt and the Device encryption page.
- **Displays and sessions (ADR-0071):** Xwayland and xterm with an Xft
  font and xclock at 200 %, enlarged and native (pictures: the native text
  sharp, xclock half size); the end-to-end test of the X11 scale, DPI,
  geometry and input mapping; the copy path between two pixman renderers,
  byte for byte equal to drawing directly; greetd 0.10.3 from Debian
  parsing `greetd-switch.toml`; `systemd-analyze` accepting the switch
  unit; Switch user on the headless compositor with the real shell up to
  the lock screen showing the helper's real refusal in this container;
  pictures of the login screen with signed-in people, the Keyboard
  shortcuts page and its recording dialog, and Older apps, in both schemes.
- **The security review's fixes:** the AT-SPI attack against the headless
  compositor and the real shell with a private AT-SPI bus (`at-spi2-core`
  installed for the run and purged): a script that turned accessibility on
  and clicked the lock screen's "Show password" read the typed password
  from the old build and only bullets from the fixed one, where the click
  only moved the focus and a following Enter revealed and submitted
  nothing. The firewall's namespace harness with a private link subnet, a
  routed private network and a tun device (a routed public host dropped, a
  probe sent from port 5353 or 9999 opening nothing, traffic through the
  tunnel dropped while link traffic passes; IPv4 only). The reviewers'
  proofs as regression tests that fail on the code before each fix: the
  forced renewal interleaving, 1,000 sign-in starts without credentials,
  two single sign-on accounts with one display name, a hostile domain name
  from a stand-in `realm`, the compressed EC key, the lost 802.1X CA
  certificate, the report kit's FIFO and links. The channel pin with apt
  2.7 (the swapped suite has no candidate). Both AppArmor profiles compiled
  with `apparmor_parser` and the direct-Wine unit passed `systemd-analyze
  verify`. This review was internal (the project's own reviewers); no
  external review or penetration test has taken place.

## Round 8: the image built from Debian 13 and booted

ADR-0072 (2026-12-06, merged at a267ba1). The first image of the native
desktop, built from Debian 13's mirrors and booted from itself in QEMU
with Secure Boot and a software TPM, then installed with disk encryption.
Nothing ran on physical hardware.

**The package build.** On the development host (Ubuntu 24.04), with the
staging of `build/scripts/build-packages.sh`, `dpkg-buildpackage -d` (the
build dependencies came from rustup and pip, which dpkg cannot see) and
Rust 1.85.0 from rustup: not in the Debian 13 builder container. The 14
device packages and the Control Plane. `boswas-desktop` and
`boswas-bootsplash` were built `nocheck` (a release build with `--locked`
only), so their tests did not run in this build; they last ran on the
merged tree of the second batch (772 and 188, above). The unit tests of
the other packages ran during the build and passed:

| Package | Tests |
|---------|-------|
| `boswas-android` | 109 |
| `boswas-apps` | 2,362 |
| `boswas-branding` | 423 |
| `boswas-cli` | 71 (16 new for `boswas hwreport`, with stand-in `/sys` and `/proc` trees of a laptop and a virtual machine; also pass as an unprivileged user) |
| Compatibility Manager | 111 |
| `boswas-compat` | 132 |
| Control Center | 826 |
| Device agent | 127 |
| `boswas-identity` | 10 |
| `boswas-os` | 9 |
| `boswas-sysops` | 195 |
| Control Plane | 121 |

The Rust packages took 5½ minutes, the others with their tests 12.

**The package stage** (`tests/packages/test_packages.sh`), run by a copy
that takes the packages built beforehand instead of building them again
(its only difference): 135 passed, none failed, four skipped for tools
missing on the host: `apparmor_parser` (the compile checks of the
`boswas-winapp` and `boswas-wine-direct` profiles), `desktop-file-validate`
(the Compatibility Manager's desktop entries) and `update-desktop-database`
(the order of the Windows installer entries in `mimeinfo.cache`).
**lintian** with `--fail-on error,warning` reported nothing on all 15
packages. The first run failed six checks, all packaging slips, fixed in
7a9e49f: lintian's warning on `boswas-compat`'s prerm (`apparmor_parser`
by its full path), the icon of Control Center's Device encryption entry,
and four device-encryption checks, which read a package listing the stage
had already deleted (behind them, `boswas-security` also lacked the
`update-initramfs` trigger of its initramfs script). The stage ran on the
packages of 7a9e49f; `boswas-sysops` (for bd76c20) and `boswas-cli` (for
409d813) were rebuilt afterwards and not put through it again. Nor has
it run on packages built with the fixes of ADR-0073.

**The static stage:** 94 passed where live-build was installed (six new
checks, listed under [Automated tests](#automated-tests)); 93 on the
merged tree (a267ba1), where the check "lb config uses the HTTPS mirrors
it is given" does not run because `lb` is not installed.

**The image.** `BOSWAS_ALLOW_UNSUPPORTED_HOST=1 BOSWAS_MIN_FREE_GB=14
http_proxy=http://127.0.0.1:3142 ./build.sh --native --debs=DIR` on that
host, with Debian 13's live-build (1:20250505+deb13u1); plain HTTP to
deb.debian.org does not resolve there, so a local forwarder fetched
Debian's mirrors over HTTPS, and APT in the chroot checked the signed
Release files. The final build, `BOS-3.0~alpha1-20261206T190105Z` from
d119d32 (the two later commits change only `tests/boot`):

| | |
|-|-|
| ISO | `Boswas-OS-v3-alpha-amd64.iso`, 3,170,951,168 bytes |
| SHA-256 | `ab99d65fd60fbe4faea0dfcb0d3ff6711aa25ca203f7f29de0ec29105385558d` |
| Contents | Debian 13.8, kernel 6.12.118+deb13-amd64, 1,641 packages |
| Next to it | `.sha256`, `.manifest.txt` and `.sbom.cdx.json` (CycloneDX 1.5, 2,028 components, written by `build.sh`; not validated against the schema in this run) |
| Image check, firmware check | `0100-boswas-verify` and `0150-boswas-firmware` passed, in both builds; the firmware index has 4,941 files |
| Build | About 16½ minutes for the ISO and about 1.5 GB downloaded; at its lowest 7 GB of disk were free |

No package list needed a change: APT resolved every name of the
manifest. The first ISO (from b963ef6, SHA-256
`87dd05a3d19b5dff6684b40809d7cea3f3005e3b93bcc888e31298b30af0482a`) was
deleted for disk space. Before b963ef6 no build could start at all:
`build/scripts/firmware-index.sh` had been committed without its
executable bit.

**The boots.** QEMU 8.2 without acceleration (TCG), q35, OVMF's Secure
Boot firmware with the Microsoft keys, swtpm as TPM 2.0 on the CRB
interface, 4 GB, 4 virtual CPUs, standard VGA (`bochs`, drawn with
pixman), the ISO as a USB stick, an NVMe disk, the network limited to the
test preseed. They were driven with a scratch QEMU driver (screen dumps,
keys, the serial console), not by `tests/boot/qemu_boot_test.py`. Times
are those of this emulated machine; ADR-0072 has every step.

| Step | Result |
|------|--------|
| Live USB, Secure Boot enforced, both ISOs | Passed: the boot menu about 20 s after power-on, the boot screen, the desktop without signing in; serial login 179 s (first ISO) and 162 s (final) after GRUB; Start, and Calculator from Start, open |
| The live system's state | First ISO "degraded" (`boswas-disk-encryption.service`, 226/NAMESPACE: no `/var/log/boswas`), fixed in bd76c20; final ISO "running" |
| `boswas status`, live | 11 pass, 1 warning (AppArmor profiles load once installed); as root 13 pass |
| `boswas hwreport`, live | Correct: UEFI, Secure Boot on, TPM 2.0 through `tpm_crb`, `bochs-drm` drawing with pixman, NVMe, virtio-net, deep sleep |
| Files | **Failed**: crashes on start every time (SIGSEGV in `paint.glass`, `boswas_fluent/paint.py:125`, from `files/window.py:45`), under Wayland with Qt 6.8.2 and PySide6 6.8.2.1. Fixed since in the tree: QEMU's emulation faults where a processor does not (ADR-0073); to be confirmed on the next image |
| Offline installation on NVMe with LUKS2, first ISO | **Failed**: the installer's disk-protect step: no recovery key, debconf out of step, an installation that could not boot; fixed in 93c61f7 and d119d32 |
| Offline installation, final ISO | Passed: 68 min from GRUB to power-off (about 25 min copying, two regenerations of a 142 MB initramfs of about 10 min each; smaller since ADR-0073, not yet timed); the recovery-key note with the 48 digits and the ID, shown again on "No"; disk-protect's log holds only the ID |
| First start | Passed: the passphrase prompt 56 s after power-on, login 57 s after typing; the TPM protector sealed to PCR 7 and the passphrase removed in 43 s; the initramfs holds the TPM unlock step, clevis, tpm2-tools, jose and the crypttab |
| Second start | Passed: no prompt, `TPM="unlocked"`, login 83 to 103 s after power-on, desktop about 20 s after signing in; `boswas status` COMPLIANT, 18 pass |
| Recovery (Secure Boot turned off with `virt-fw-vars`) | Passed: the boot screen asked for the recovery key with its ID and reason; a wrong key refused; the key copied off the installer's screen opened the disk; `TPM="refused"` |
| The desktop's notice after that start | **Failed**: Debian's QtDBus refuses the `Notify` call with a `QVariantMap` argument. Fixed since in the tree with a typed proxy (ADR-0073); not yet on an image |
| Sealing again, replacing the key | Passed (on the first installation, repaired by hand): `tpm-reseal` through pkexec, the next start unlocked; `recovery-key-rotate` gave a new ID |
| Leak check, both installations | Passed: neither the key nor the passphrase in `/var/log` (the installer's syslog and `cdebconf/questions.dat` included), `/var/cache/debconf`, `state.json`, `/etc` or the journal |
| Screen reader at the login screen | Passed without sound: Orca, AT-SPI, speech-dispatcher with espeak-ng and PipeWire-Pulse start for `_greetd`, the shortcut stops them; no sound device; speech-dispatcher in the C locale (the login screen reads the system's locale since ADR-0073, not yet booted) |
| Direct Wine | Passed: `winapp-exec` on the host exits 77, `wine` and `wine64` denied, the compat suite as root with `BOSWAS_WINE_DIRECT_LIVE=1` 18 of 18 |
| NetworkManager, printing | Passed: the shell registered as secret agent; CUPS runs; cups-pk-helper is activatable; `cups-browsed`, `system-config-printer` and `notification-daemon` absent |

**Not attempted:** adding a printer in Control Center through
cups-pk-helper and polkit; Bluetooth pairing (no controller emulated);
escrow end to end (no Control Plane host); Control Center's Device
encryption page and Seal again; the boot-test scenario `tpm` unattended,
the other scenarios of `qemu_boot_test.py` and the image stages of
`./test.sh`. **Found there, fixed since in the tree** (next section): the
Files crash, the Qt notifications, live-tools left on the installed
system, the initramfs's size, the login screen's locale for speech; and
the screen chooser's icon, which the image did not show. **Found while
documenting it, fixed since in the tree:** `xfce4-notifyd` is on this
image. The ISO above has all of them.

## Round 8: what the boots found, fixed

ADR-0073 (2026-12-06, merged at 3b308d6), after the boots above. **No
image has been built or booted with these fixes**: the ISO of the
previous section, `BOS-3.0~alpha1-20261206T190105Z` from d119d32, predates
them. The suites on the merged tree, as the coordinator ran them:

| Suite | Result |
|-------|--------|
| Desktop workspace, `cargo test --locked --workspace` | 773 passed, 0 failed, 11 ignored |
| Desktop workspace, `cargo +1.85.0 check --locked --workspace --all-targets` | clean |
| Qt toolkit (`desktop/ui/qt`) | 193 |
| Control Center | 827 (6 skipped) |
| `boswas-apps` | 2,362 in 16 suites |
| CLI | 72 |
| `boswas-sysops` | 195 |
| `boswas-compat` | 132 (2 skipped) |
| Static stage (`tests/static/test_sources.sh`) | 97 PASS |

The toolkit, CLI, sysops and static counts were run again on 3b308d6 for
this document and agree. On the fixes' branch their author also ran the
compositor (243) and the shell (292, the clipboard end-to-end tests
included) alone, the boot screen's packaging tests (5), and the toolkit
and the reminders (103) with PySide6 6.12 and 6.8.2.1.

| Bug of the image | Fix (ADR-0073) | Verified | Still to confirm on the next image |
|------------------|----------------|----------|------------------------------------|
| Files crashes on start | Every cached glass surface keeps 32 bytes of empty rows around it, so Qt's AVX2 blend never reads outside its buffer, where QEMU without KVM faults on masked-out lanes and a processor does not | No native run crashed, before or after (PySide6 6.8.2.1; Debian 13's Qt in a trixie chroot with the image's packages; valgrind clean); the padding test fails on the old code; pictures pixel for pixel unchanged at 100 to 200 % | Files under TCG. The cause rests on Qt's and QEMU's sources and the measured geometry |
| The notice after a start with the recovery key, Clock's alarms, `fluent.notify` | `boswas_fluent/notifications.py`: a typed QtDBus proxy, `susssasa{sv}i` or no call | Against a strict stand-in that publishes introspection as zbus does, with PySide6 6.12, 6.8.2.1 and Debian 13's Qt; the old code fails there | The shell's own service on the image |
| live-tools on the installed system | The installer's `late_command` purges the live packages before the initramfs is built | The real `late_command` against a fake target and a stand-in `in-target` | The purge inside the installer |
| A 142 MB initramfs | An installed system's takes only its own display controllers' graphics drivers (`GRAPHICS_DRIVERS=present`) | Measured in a chroot: 66 MB for QEMU's standard VGA, 73 Intel, 86 AMD, 109 NVIDIA, 116 Intel and NVIDIA; the hook's functions against a fake `/sys` | The size in an installation, and how much shorter the installation is |
| The login screen's speech in the C locale | The login screen reads `/etc/default/locale` | Static check under `sh` | Speech heard in another language |
| The chooser's placeholder icon (not seen on the image) | The shell draws its own monitor glyph | A unit test renders the chooser with no icon theme | (none) |
| `xfce4-notifyd` on the image | Every Debian 13 package that provides `notification-daemon` is pinned out (thirteen added to `plasma-workspace`) and refused by `boswas-sysops`; the image check fails on any installed package that provides it | The list against Debian 13's package indices | An image build |

Also in ADR-0073: the compositor's `version` answer names its renderer
(`boswas hwreport` takes it from there inside a session), and the shell's
clipboard end-to-end tests wait for what they can see instead of fixed
times (they had failed under load).

## The first run on a laptop (ADR-0074 to ADR-0078)

On 2026-12-08 the tester ran the Live USB of build
`BOS-3.0~alpha1-20261207T141203Z` (built after ADR-0073's fixes were
committed) on their own **Dell G15 5520**, a gaming laptop with an Intel
processor and NVIDIA graphics. What it showed, from the tester's terminal
output and screenshots:

| Checked | Result |
|---------|--------|
| Start-up | Secure Boot on (`boswas info`: UEFI, Secure Boot enabled); the live session; `COMPLIANT_WITH_WARNINGS` (11 pass, 1 warning); the welcome text said the device agent was `DEGRADED` (its reason not yet known) |
| Desktop | The live desktop on the graphics chip: the Start menu's live blur ran (only OpenGL ES blurs), at 125 % (inferred from the spacing of the lines ADR-0075 fixes) on the 1920 × 1080 panel |
| Programs | Chromium (claude.ai in it), Control Center (Web apps, Software Center), Terminal |
| `sudo boswas hwreport --checklist` | 0 blockers, 2 findings (not yet seen); keyboard backlight, brightness, volume, airplane mode and the other function keys, the touchpad, the lid's sleep and wake: works; the microphone mute key, speakers and headphones, microphone, camera and an external monitor: skipped |
| Found | The report was root's under `sudo` (ADR-0074); Chromium's own title bar had a close button only (ADR-0074); unblurred lines inside the glass's edges at 125 % (ADR-0075); and the tester asked for no squares under the pointer (ADR-0076), a taskbar search box with DuckDuckGo (ADR-0077), web apps' own icons (ADR-0074) and AI agents (ADR-0078). All are in the tree, none yet in an image |
| Not seen | The two findings and the display, graphics and Wi-Fi sections of the report; Chromium's Ozone platform (Wayland or Xwayland); why the device agent is degraded; the one compliance warning |
| Not tried | Installation, sound, microphone, camera, external monitors (on this model probably wired to the NVIDIA chip), 20 suspend cycles, battery life: the rest of [certification.md](../deployment/certification.md) |

## Booted in a virtual machine

After the boot failure of 2026-11-16 the built packages were booted, and
every correction of ADR-0044 was checked by a boot where one was possible.

**What the machine is.** QEMU without hardware acceleration, standard VGA
(the `bochs` driver) or the firmware frame buffer (`simpledrm`), 2 GB of
memory, keyboard input through the monitor. The root file system is
Ubuntu 24.04 (kernel 6.8, systemd 255, greetd 0.9.0, libseat 0.8.0,
Mesa's llvmpipe), because no Debian mirror could be reached from the build
environment then (the image itself was booted in round 8, in the section
above). The `.deb` files are installed with apt, which resolves
their dependencies from that archive; the initramfs is made by that
system's initramfs-tools. It is not the image: there is no live-build,
no boot loader (the kernel is started directly), no encrypted disk, no
AppArmor profile set of the image, and none of the image's other
packages.

**Seen on the final packages** (screenshots and the serial log of each
boot were read):

- **A plain boot** (`quiet splash`): the boot screen (the mark and the
  ring) from the initramfs, an empty console for a moment, then the login
  screen with the clock. Signing in as the test user by keyboard opened
  the desktop (wallpaper, taskbar, clock). No unit failed; the messages of
  both compositors were in the journal and none on the console.
- **The live session**, with the image's live-config component and
  settings file run at boot the way live-config runs them
  (`username=boswas`): the live user was signed in and the desktop
  appeared without a login.
- **The same with a user that does not exist** (`username=ghost`): the
  component wrote no automatic sign-in and said so; the login screen
  appeared.
- **greetd told to sign in a user that does not exist** (the state of the
  image before the correction): greetd failed five times with
  `pam_acct_mgmt: AUTH_ERR`, `boswas-login-fallback.service` started
  getty, and `login:` was on the first console.
- **The firmware frame buffer** (`vga=0x318`, the `bochs` driver kept
  from loading): the boot screen complete at 1024x768, then the complete
  login screen, drawn in software.
- **`nomodeset`**: the compositor ended with status 3 after its 10 second
  wait ("no graphics device appeared ... `nomodeset` on the kernel command
  line turns them all off" in the journal), and greetd's text login was
  on screen with the line that says so.

**Seen during the work, on earlier builds of the same day** (the code
paths did not change afterwards, but these boots were not repeated on the
final packages):

- Without `polkitd` (removed by hand): logind refuses to activate the
  session, the compositor ends with status 3 after about 4.5 seconds and
  says so, the text login appears.
- Without the font configuration (`fontconfig-config` removed by hand):
  the login screen appears, with text in Inter.
- With the shell's program moved away: status 4 after three tries, the
  text login with the line "the graphical login could not start
  (status 4)".
- A graphics driver that is loaded four seconds after the compositor
  started; the firmware frame buffer replaced by the driver before the
  compositor started, and under a running desktop with a window open (the
  window, wallpaper and taskbar are back on the new device).
- A greetd that fails five times: `boswas-login-fallback.service` starts
  getty, and `login:` is on the first console.
- The boot screen: the whole picture after `vga=0x318`; the graphics
  device replaced while it runs inside its sandbox (the supervisor hands
  the new one over); a second start while a boot screen is stopped; the
  hand-over ending a boot screen that does not answer; Escape after the
  switch to the real root; the worker killed; a driver that loads late;
  no display at all (the unit waits 9 seconds once, then the text login);
  emergency mode (text mode and systemd's message on screen).

**Not shown by these boots:** the boot screen as it is drawn since
ADR-0050 (they ran the previous picture: a bitmap of the mark and a ring
of dots; the device layers and the start-up did not change); anything
about Debian 13 (its initramfs-tools, on which the hook that copies the
graphics drivers has never run; its versions of greetd and libseat; its
package names); the image and its live session as built (the live-config
component ran in a stand-in for live-config, not under it); the boot
loader; real graphics hardware and hardware rendering; a login screen with
a graphics device and no connected monitor; the boot screen handing over
to a real compositor that takes the display (a stand-in program held the
console); rescue mode; a desktop shell that keeps failing (tests only);
the passphrase prompt of an encrypted disk. *(The image's boots of round 8
have since shown, in QEMU: Debian 13's initramfs-tools with the hook that
copies the graphics drivers (a 142 MB initramfs), the image and its live
session under the real live-config, the boot loader under Secure Boot,
the boot screen as drawn since ADR-0050, its passphrase and recovery-key
prompts on an encrypted disk and its hand-over to the real compositor,
and the login screen signing in; still not
real graphics hardware, a login screen without a monitor, rescue mode or
a shell that keeps failing.)*

## Snipping Tool on the real desktop

On 2026-11-21 (ADR-0046) the Snipping Tool ran against the real
compositor and shell on the headless back end, as an ordinary user, as a
Wayland client, with input injected through the control socket: a
full-screen snip and a rectangle snip (500 x 320, the area that was
dragged) were saved by the shell and opened in the editor; the tool's
own window was not in the picture; the capture screen kept the keyboard
while the window was back underneath; a pen stroke followed the injected
pointer; Ctrl+N with unsaved marks asked first; a snip confirmed after
eight seconds opened; a snip cancelled with Escape ended in "Snip
cancelled" with the previous picture back once the pointer reached the
window. Not tried there: the delay, Save as with the real file chooser,
the clipboard, Open in Photos.

## Frame cost, measured

Measured on 2026-11-21 for ADR-0045 with the compositor's frame
statistics, the real shell and a terminal (`foot`), input injected
through the control socket at 120 Hz, three seconds per case, on the
build machine (4 cores, no GPU). CPU time is that of the compositor
process, its rendering threads included.

| Case | Before | After |
|------|--------|-------|
| Pointer crossing between a window and the desktop (OpenGL ES in software) | 3 full-screen redraws a second, 0.58 s CPU | none, 0.21 s CPU |
| Window drag, CPU per frame: OpenGL ES in software / pixman | about 19 ms / 1.4 ms | about 17 ms / 1.4 ms (pixman is now used on such machines) |
| Task View, CPU per frame: OpenGL ES in software / pixman | about 60 ms / 6 ms | about 48 ms / 6 ms |
| Start opened and closed twice: shell CPU | 0.72-0.81 s | 0.24-0.26 s |
| Hovering over Start's items: shell CPU | 0.40 s | 0.19 s |

In the virtual machine of ADR-0044 (QEMU without hardware acceleration,
standard VGA, 1280x800), with the new compositor and shell: a window
drag ran at one or two frames per second with OpenGL ES in software and
at 57 frames per second, about 11 ms each, with pixman; pointer motion at
57 frames per second with either. Before frames were paced, a terminal
redrawing drove the compositor to 198 frames per second there.

The built `boswas-desktop` package of that change (390 Rust tests,
lintian clean, the package stage passing 100 checks) was booted there on
standard VGA and on the firmware frame buffer (`vga=0x318`, simpledrm):
the log said "drawing with pixman (software)" for the login screen and
for the session, and a keyboard sign-in opened the desktop.

Not measured: any real GPU, where only the shell, opaque-region and
pacing changes apply, and a hypervisor with 3D acceleration.

Measured on 2026-11-26 for ADR-0056 with the per-frame statistics
(`boswas_compositor::stats=trace`, `boswas_shell::stats=debug`): release
builds, the headless compositor with the real shell and two `foot`
windows, input injected through the control socket, at 1920x1080 and
2560x1440, scales 1, 1.25, 1.5 and 2, at 60 and 144 Hz (16
configurations), the builds before and after run back to back in each.
A single worst frame can be the scheduler of the shared 4-core machine,
so the 99th percentile is the figure to trust. A frame is late when it
came more than 1.5 refreshes after the one before while something moved.
Pooled over the 16 configurations, in ms (median / 95th / 99th
percentile / worst):

| Case | Before | After |
|------|--------|-------|
| Start opened and closed, shell | 8.7 / 21.5 / 217 / 382; 69 % of the frames late | 0.0 / 2.3 / 10.2 / 21.0; 9 % late |
| Hovering in Start, shell | 9.3 / 17.4 / 24.7 / 32.9 | 0.0 / 2.4 / 8.3 / 13.2 |
| Scrolling Start with the wheel, shell | 9.3 / 18.5 / 26.7 / 37.7; 68 % late | 0.0 / 12.0 / 16.0 / 21.4; 11 % late |
| Quick settings, shell | 99th 57, worst 136 | 99th 3.9, worst 6.7 |
| Notification centre, shell | 99th 114, worst 190 | 99th 7.3, worst 12.8 |
| Alt+Tab, compositor | 11.4 / 159 / 247 / 258 | 2.1 / 33 / 44 / 45 |
| Task View, compositor | 99th 26.9 | 99th 23.0 (unchanged within noise) |

At 2560x1440, 200 % and 144 Hz the first opening of Start took 375 ms
before and 17 ms after, a step of Alt+Tab 18.6 and 2.2 ms; at 60 Hz the
median time from a hover to its commit went from 12.7 to 1.3 ms. Not
changed: the snipping overlay (about 50 ms a frame at 200 %), the lock
screen's first frame (90 to 240 ms), Task View's opening frame (30 to
50 ms); ADR-0064 took them on (below). Memory at 2560x1440 and 200 %: the
shell 127 MB after the start (72 before) and 156 MB after opening the
flyouts (145); the compositor about 14 MB more. Not measured: a real GPU,
a real vertical blank, the DRM and nested back ends, more than one
output.

Measured on 2026-11-26 and 27 for ADR-0064 with the same set-up and
statistics, the builds before and after run back to back: release builds
of the tree before that round (with ADR-0056 to ADR-0061) and of the
finished round (with glass, ADR-0063), pooled over 1920x1080 at 100 % and
2560x1440 at 200 %, each at 60 and 144 Hz. In ms (median / 95th / 99th
percentile / worst), frames over 6.9 ms (the budget at 144 Hz), and
late frames (more than 1.5 refreshes after the one before) among the
frames drawn while something moved:

| Case | Before | After |
|------|--------|-------|
| Start opened and closed, compositor | 4.3 / 9.6 / 14.4 / 22.3; 113 over 6.9; 68 of 516 late | 3.3 / 5.7 / 8.3 / 10.8; 9 over 6.9; 10 of 580 late |
| Start opened and closed, shell | 0.0 / 3.2 / 12.1 / 26.7 | 0.0 / 2.6 / 6.6 / 14.0 |
| Hovering in Start, shell; compositor | 0.0 / 3.4 / 10.9 / 11.7; 4.5 / 7.4 at the 95th / 99th | 0.6 / 1.5 / 4.0 / 10.1; 3.4 / 4.9 |
| The flyouts in turn, compositor | 2.6 / 8.6 / 13.0 / 24.5; 129 over 6.9; 79 of 1,249 late | 1.8 / 4.7 / 5.9 / 11.0; 6 over 6.9; 12 of 1,316 late |
| Quick settings, notification centre, compositor (95th / 99th / worst) | 1.9 / 4.1 / 18.3; 3.9 / 5.8 / 14.1 | 1.4 / 2.1 / 5.9; 2.7 / 4.0 / 4.9 |
| Hovering on the taskbar, shell | 1.7 / 3.3 / 3.7 / 4.2 (with glass, before the round: 1.5 / 2.8 / 3.8 / 4.0) | 0.7 / 1.6 / 1.9 / 2.0 |
| Dragging a snipping selection, shell | 24.5 / 43.1 / 45.6 / 66.3; 367 drawings over 16.7 ms; 118 of 1,139 late | 0.5 / 1.3 / 2.7 / 19.6; 3 over 16.7 ms; 7 of 1,234 late |
| A toast, shell (95th / 99th) | 57.0 / 57.2 | 13.0 / 15.2 |
| Task View, compositor | 0.2 / 10.2 / 29.4 / 73.6; 16 over 16.7 ms | 0.3 / 11.7 / 19.7 / 52.2; 11 over 16.7 ms |
| A change of theme, shell (99th, light and dark) | 28.4 and 26.4 | 29.7 and 37.1 |
| Dragging, resizing, snapping a window | | about the same |

Task View per configuration (compositor, 95th / 99th percentile / worst):
at 1920x1080 and 144 Hz 6.1 / 9.4 / 28.6 before and 6.4 / 8.8 / 49.2
after (within the budget at the 95th percentile); at 2560x1440, 200 % and
144 Hz 10.9 / 32.9 / 48.2 and 12.0 / 19.3 / 51.2. Its first frame on the
first opening is 61 ms at 2560x1440 and 50 ms at 1920x1080 (48 and 23 to
28 before), while the darkened picture is made; a second opening's first
frames are 12 to 13 ms at 2560x1440 (32 to 34 before). With glass but
before the single fading picture its 95th percentile was 15.2 ms, and
before the blurred desktop went in ARGB order 55.9.

The lock screen, from the lock request to its first frame on screen, two
runs per configuration: 142 to 172 ms before and 72 to 94 after at
1920x1080, 207 to 301 and 107 to 117 at 2560x1440 and 200 %. The
preparation of Start, quick settings and the notification centre ran in
one block of 84 to 310 ms before; after, in 24 to 31 slices of at most
2 to 4.5 ms. Measured on the first part of the work (five configurations,
with 1920x1080 at 125 % too): the capture view's first frame after Print,
the shell's 95th percentile, 57 → 13 ms.

Memory at 2560x1440 and 200 %: the shell 101 MB after the start and
119 MB after opening the flyouts, against 117.6 and 133.8 MB without the
mmap threshold, with the same frame times (opening Start, compositor 95th
percentile 5.6 to 5.7 ms with it, 5.1 to 5.4 without); the compositor
148 MB after Task View (117 without the single fading picture) and
134 MB once that is let go. The single slowest frames are the scheduler
of the shared machine more often than the code; the 99th percentile is
the figure to trust. Not measured: a real GPU or OpenGL ES, the DRM back
end, more than one output, the time from input to commit during the
preparation, the three-minute releases end to end.

Measured on 2026-12-31 for ADR-0106 (frames at the display's pace) with
`packages/boswas-desktop/tools/frame_cost.py`, which starts the headless
compositor with the real shell, drives it through the control socket and
reads the same statistics: release builds of the finished round, the
output at 120 Hz, at 1920x1080 and at 3840x2160 (scale 1), each action
once unmeasured and then three times. The machine is the development
container: 4 shared cores of an Intel Xeon at 2.3 GHz, no graphics chip,
so everything is drawn in software with pixman. **These are not frame
times of a graphics chip**, and the headless back end has no vertical
blank (a timer stands in for it). A refresh at 120 Hz is 8.33 ms. Per
cell: how many frames (the shell: drawings), then median / 95th / 99th
percentile / worst in ms, then how many were over 8.33 ms.

1920x1080:

| Action | Compositor's frames | Screen drawn per frame | Shell's drawings |
|--------|---------------------|------------------------|------------------|
| Start opened and closed | 232: 1.4 / 2.4 / 3.2 / 3.7; 0 over | 39 % | 253: 0.0 / 0.9 / 2.2 / 2.7; 0 over |
| Hovering in Start | 1,012: 0.1 / 1.6 / 2.2 / 2.5; 0 over | 5 % | 457: 0.1 / 0.5 / 1.1 / 2.9; 0 over |
| Hovering on the taskbar | 903: 0.1 / 0.1 / 0.1 / 0.2; 0 over | under 1 % | 1,572: 0.1 / 0.4 / 0.5 / 0.9; 0 over |
| Quick settings opened and closed | 235: 0.2 / 0.5 / 0.6 / 0.7; 0 over | 6 % | 257: 0.0 / 0.8 / 0.9 / 0.9; 0 over |
| The notification centre opened and closed | 231: 0.8 / 1.2 / 1.5 / 2.0; 0 over | 20 % | 254: 0.0 / 0.9 / 1.2 / 1.2; 0 over |
| A toast (in, three seconds, out) | 116: 0.2 / 0.3 / 0.4 / 0.4; 0 over | 2 % | 121: 1.3 / 1.9 / 2.2 / 3.2; 0 over |
| A selection band dragged on the desktop | 723: 0.1 / 0.2 / 1.4 / 2.4; 0 over | 1 % | 726: 0.2 / 0.5 / 0.7 / 4.9; 0 over |
| Task View opened and closed | 308: 6.5 / 7.7 / 8.5 / 9.0; 4 over | 100 % | none |
| A window minimised and brought back | 474: 2.2 / 3.0 / 4.3 / 5.4; 0 over | 36 % | 18: 0.9 / 1.0 / 1.3 / 1.3; 0 over |
| A window dragged | 718: 0.1 / 0.2 / 0.3 / 2.0; 0 over | 1 % | 726: 0.1 / 0.3 / 0.4 / 4.8; 0 over |
| Typing on the on-screen keyboard | 98: 0.1 / 0.2 / 0.2 / 0.2; 0 over | 1 % | 140: 2.1 / 2.7 / 3.3 / 3.4; 0 over |

3840x2160:

| Action | Compositor's frames | Screen drawn per frame | Shell's drawings |
|--------|---------------------|------------------------|------------------|
| Start opened and closed | 230: 3.4 / 4.1 / 4.3 / 4.7; 0 over | 13 % | 247: 0.0 / 2.0 / 2.9 / 3.7; 0 over |
| Hovering in Start | 1,010: 0.1 / 3.2 / 3.6 / 4.2; 0 over | 1 % | 124: 0.0 / 1.5 / 2.9 / 3.8; 0 over |
| Hovering on the taskbar | 903: 0.1 / 0.1 / 0.1 / 0.2; 0 over | under 1 % | 669: 0.3 / 0.6 / 0.7 / 4.3; 0 over |
| Quick settings opened and closed | 231: 0.4 / 0.6 / 0.8 / 1.0; 0 over | 2 % | 254: 0.0 / 1.4 / 1.5 / 1.6; 0 over |
| The notification centre opened and closed | 231: 1.6 / 2.3 / 2.8 / 2.9; 0 over | 10 % | 253: 0.0 / 1.6 / 2.0 / 7.5; 0 over |
| A toast | 116: 0.2 / 0.3 / 0.6 / 0.9; 0 over | 1 % | 121: 1.3 / 1.8 / 2.0 / 2.1; 0 over |
| A selection band dragged on the desktop | 723: 0.2 / 0.4 / 1.7 / 2.7; 0 over | 1 % | 721: 0.6 / 1.4 / 1.9 / 22.5; 6 over |
| Task View opened and closed | 100: 25.0 / 32.1 / 38.2 / 39.1; 94 over | 100 % | none |
| A window minimised and brought back | 465: 2.4 / 7.1 / 9.3 / 13.3; 9 over | 15 % | 19: 1.6 / 2.1 / 2.3 / 2.3; 0 over |
| A window dragged | 719: 0.1 / 0.2 / 0.2 / 1.9; 0 over | under 1 % | 723: 0.1 / 0.3 / 0.3 / 15.2; 6 over |
| Typing on the on-screen keyboard | 74: 0.1 / 0.2 / 0.2 / 0.2; 0 over | under 1 % | 75: 0.6 / 3.9 / 4.5 / 5.4; 0 over |

What the numbers say. In software, on this machine, every action but two
stays within a refresh of a 120 Hz display at both sizes, at the 99th
percentile. The two that do not:

- **Task View** fades the whole screen (a dimming layer and one picture
  of the cards over the windows), so every frame of its 240 ms draws all
  of the output: 6.5 ms at 1920x1080 (four frames of 308 over a refresh)
  and 25 ms at 3840x2160, where it shows about ten frames of the thirty
  the display has in that time. That is what a full-screen blend costs
  without a graphics chip; it draws what changes, and it was left as it
  is. It was not measured with OpenGL ES.
- **A window going to the taskbar and back** at 3840x2160: 9 of 465
  frames over a refresh (99th percentile 9.3 ms), the frames in which the
  picture of the window is still large.

One defect was found with the tool and corrected: dragging a selection
band over the desktop drew the whole background again for every motion of
the pointer (the shell: median 2.0 ms at 1920x1080 and 12.6 ms at
3840x2160, all 356 drawings over a refresh there); now only the band and
the icons it takes or lets go are drawn (0.2 and 0.6 ms). The single
drawings of 15 and 22 ms in the two drag rows are the first after the
press, on a shared machine; the percentiles are the figures to read.

Also for ADR-0106, by tests and not by measurement: the shell's own
16 ms timers for transitions and sliding toasts are gone (a 60 Hz clock
on every display); `crates/boswas-shell/tests/frames.rs` runs the real
compositor and shell at 120 Hz and found, in debug builds, a still
desktop drawing nothing with 2 or 3 wake-ups of the shell's main thread
in two seconds, a banner's and Start's frames 8.3 ms apart, a hover on
the taskbar sending 1 % of it, and with reduced motion 9 frames for three
openings and closings of Start where motion takes 115. The compositor's
check for frames that are reported too early now compares the times the
frames were shown (the kernel's time stamp of the vertical blank), not
the moments their events were handled; that is a unit test of the rule
(`a_vertical_blank_is_never_early_however_late_its_event_was_handled`)
and reasoning about the DRM back end, not an observation.

Not measured, and so not known: any frame time with a graphics chip or
with OpenGL ES, live blur included; the DRM back end and a real vertical
blank; whether the early-frame correction changes what a 120 or 144 Hz
monitor shows; more than one output; a 60 Hz and a 120 Hz monitor side by
side; variable refresh rate; scales other than 1 in this round; the
applications' own frames (the Qt toolkit).

## Glass, measured

For ADR-0063, on the build machine (4 cores, no GPU). **Contrast** of
the worst muted text over glass, measured on screenshots as the darkest
1 % of the background, grain included (4.5:1 is the rule):

| Run | Start | Quick settings | Menu | Taskbar |
|-----|-------|----------------|------|---------|
| pixman, dark, 100 % and 200 % | 6.73 to 6.98 | 7.28 to 7.86 | 7.05 to 7.24 | 6.90 to 7.90 |
| pixman, light, 100 % (Pearl) and 200 % (Horizon) | 4.63 to 4.85 | 4.63 to 4.82 | 5.47 to 5.48 | 4.38 to 4.55 |
| live blur, light, colour bands behind | 4.55 | 4.59 | 5.38 | 4.40 |
| live blur, dark, colour bands behind | 6.45 or more | | | |

The taskbar shows no muted text (its clock is above 13:1); body text is
above 4.6:1 everywhere (secondary text 5.5 to 10, text 9 to 16). The
measurement found two faults, both corrected: the band did not lift
colours of middle brightness, and a panel's own shadow showed through
translucent glass.

**Cost** on pixman, with the measuring set-up of ADR-0056 (the builds
before and after run back to back), pooled over 1920x1080 at 100 % and
2560x1440 at 200 %, each at 60 and 144 Hz; the shell's frames in ms (95th
/ 99th percentile / worst):

| Case | Before | With glass |
|------|--------|------------|
| Start opened and closed | 3.0 / 16.6 / 19.3 | 6.9 / 13.9 / 26.5 |
| Hovering in Start | 2.9 / 11.7 / 12.2 | 6.7 / 9.6 / 18.9 (680 drawings where 205, for the magnifier; 112 late frames where 161) |
| Quick settings | 2.6 / 4.2 / 5.3 | 5.0 / 10.5 / 11.9 |
| Notification centre | 3.3 / 9.4 / 12.5 | 5.4 / 8.6 / 9.5 |
| Hovering on the taskbar | median 1.6, 99th 3.5 | median 1.5, 99th 4.1 |

The compositor's frames did not change (Start opening, 99th percentile
14.4 and 15.5 ms). An earlier build of the glass was clearly slower; two
corrections (the glow shades only its own rows, in tiles aligned to
device pixels, and kept pictures are laid on only where something is
drawn again) brought a taskbar hover drawn alone in release, at 5120x96
pixels, from 4.3 to 1.4 ms. End to end at 2560x1440, 200 % and 144 Hz
the taskbar's partial redraws are still slower than before glass (median
4.3 where 2.8 ms, over two pairs of runs); the cause was not found.
After ADR-0064 a taskbar hover costs the shell less than before glass
(see [Frame cost, measured](#frame-cost-measured)). Live blur's cost was
not measured: llvmpipe says nothing about a GPU.

## Round 9: the guide, panes, highlighting, notifications across a shell restart, layouts (ADR-0102)

What ran, where: the development container (Ubuntu 24.04, as root; Python
3.13, PySide6-Essentials 6.8.3 on Qt's offscreen platform; Rust 1.97 for
the tests and 1.85.1 for a type check of `boswas-shell` and
`boswas-services`). No image was built and nothing was booted.
[The report](../reports/2026-12-29-gui-maturity.md) sets this against the
33 subsystems of the GUI maturity review.

| What | How it was checked | Not checked |
|------|--------------------|-------------|
| Boswas Docs | 55 tests: the chapter format and its errors (a fuzz of 3,000 texts), every link of the 34 chapters against the guide, against Control Center's catalogue of pages and against the launchers of the tree, every application of the package having a chapter, the search, plain text, the command line, the window (links, search, text size, schemes, contrast), its layout at 100, 150 and 200 % text. Started on the headless compositor and pictured | The installed paths: F1 and the links that open Settings or an application start programs under `/usr/bin`, which a checkout does not have; stand-ins took their place. A screen reader on the article |
| F1 | The toolkit's window: the key that no widget took opens the guide at the application's ID; a widget that accepts F1 keeps it; Terminal's view does (its suite presses it) | Pressed on a device |
| Terminal: panes | 345 tests (305 before): the tree of splits, the keys through Qt's shortcut table, closing, the questions, real shells on real pseudo-terminals with their descriptors counted. Pictured on the headless compositor with three shells | A real keyboard layout (Alt+Shift+Plus on layouts where plus is not Shift+=), fractional scale, a screen reader |
| Text Editor: highlighting | 213 tests (132 before): the twenty lexers, every expression parsed to show that none can go back into a repetition, lines of 200,000 characters of the worst kind timed, the colours' contrast in every scheme and contrast theme, the document never touched (not marked changed, nothing in undo, copy and print as without colours), the session. The lexers also read about 2,500 real files of the tree and the system. Pictured on the headless compositor | Very large real files on a slow machine; a printer |
| Notifications across a restart | Unit tests of the store (format, limits, links, modes, another sign-in, three restarts) and a fuzz of the file; `tests/restart.rs`: the headless compositor, the shell killed with SIGKILL, the new shell holding the three notifications, a replacement keeping its id, a close answered by the new owner | libnotify, Qt and Chromium as senders; a restart while locked; what the person sees (no banner again) on a screen |
| Start's Uninstall | The command line the shell builds and the rule for the id (a Rust test reads Control Center's rule so the two cannot drift); Control Center: the argument, the row found for each kind of application, what cannot be uninstalled, what is not listed. The page pictured on the headless compositor | The click in the real Start opening the real Control Center |
| `boswas diagnostics` | 10 tests: what is taken out, a part that fails, the file (new, 0600, never over a file or through a link), the command line | The log of a real system (the container has no journal) |
| Layouts | `boswas_fluent.layoutcheck` with 36 tests of its own; three tests in the toolkit's suite (the gallery), Control Center's (72 places), the Compatibility Manager's and every application's but Document Viewer's | Real displays, the Rust shell, GTK programs, dialogs and menus, text sizes between the three, 225 % |
| Pictures | `tests/desktop/screens.py`: 13 scenes, dark and light | They are not compared with anything |

Suites after the change: the toolkit 236, Control Center 891 (6 skipped),
the Compatibility Manager 115, boswas-cli 244, boswas-sysops 244, the
device agent 128, the icon pack 52; `boswas-apps`: Archive Manager 263,
Calculator 167, Calendar 121, Camera 43, Clock 63, Boswas Docs 55, Files
235, Media Player 139, Photos 214, the reminders service 103, Scanner 17,
Snipping Tool 121, Task Manager 265, Terminal 345, Weather 133 and Text
Editor 213; Document Viewer's 32 tests need Qt's PDF module,
which the container does not have, and did not run. Rust: the shell 326
(9 ignored) and five end-to-end tests, `boswas-services` 80 and 100. The
static checks: 99. The whole desktop workspace's Rust tests were run once
more at the end (the compositor's among them) and passed. The boot
screen's suite, the Control Plane's and the package builds were not run in
this round: nothing of theirs changed.

## Round 10: the open items of the maturity round (ADR-0103)

What ran, where: the development container again (Ubuntu 24.04, as root;
Python 3.13, PySide6-Essentials 6.8.3 on Qt's offscreen platform, with
Qt's PDF module and pypdf 5.4.0 unpacked beside it for Document Viewer;
Rust 1.97 for the tests and 1.85.1 for a type check of the workspace;
fcitx5 5.1.7 with m17n from Ubuntu's packages for the input method). **No
package was built (the container has no debhelper), no image was built
and nothing was booted.**
[The report's addendum](../reports/2026-12-29-gui-maturity.md#addendum-2026-12-30-what-adr-0103-closed)
sets this against the review's subsystems.

| What | How it was checked | Not checked |
|------|--------------------|-------------|
| Layouts | The lists of known findings are empty in every suite, and the check fails for a list that is not; Document Viewer's layout test; each application rendered at 100 % before and after the fixes and compared pixel by pixel | As in round 9: real displays, the Rust shell, GTK programs, dialogs and menus |
| Text size under open windows | `layoutcheck.FollowTests` in the toolkit's suite (the gallery), every application's, the Compatibility Manager's and Control Center's (every page 100 to 200 % and back, twelve pages also 100 to 150 % and a sequence): a window that lived through the change against one built at the new size, widget by widget, before anything styles the application again. 33 tests of the check itself, among them a window that is right only after a second styling | Dialogs, menus and what no state of a test shows; Media Player's table of songs; the cost on a slow machine (six to eight seconds for Settings with every page built, here) |
| The crash at exit | A child process per application with icon engines of its own (Media Player, Files, Camera, Photos) and one in the toolkit: icons made, restyled, collected, painted, the process ending with 0 (the old construction, tried by hand in the same way, ended with a segmentation fault) | Other bindings of Qt; PySide6 6.8.3 only |
| Tool tips | The toolkit: a tool tip with markup shown through `QToolTip`, a widget's own tool tip and an item's `ToolTipRole` has the plain text format and no text document; Task Manager, Calendar and Document Viewer with names from outside | GTK programs; the Rust shell has no markup |
| Proxy | 34 tests: what is typed and refused, the environment file written and read back, the fixed forms of the commands, a real `sh` on the session script, the real `gsettings` with its keyfile back end, systemd's environment generator, the page at three text sizes | dconf; a browser following the setting; a PAC file being fetched |
| Pausing updates | sysops 29 tests against a stand-in root (what is written, strict parsing, 1 to 35 days, the policy's limit, resume by itself, the units through `systemd-analyze verify`, the file read by `apt-config` of APT 2.8); Control Center 19; the agents' refusal in the connector, in agent-sysops, in plans and in the polkit policy | Debian 13's APT 3 and unattended-upgrades; the timer at midnight on a booted system; a real password dialog |
| Recent files | The shell's reader: unit tests, a fuzz, `tests/recent.rs` on the headless compositor; the toolkit's writer: 19 tests (the person's own regular file only, GLib's form, other entries kept byte for byte, hidden and temporary files refused, the switch); Text Editor's real open path; three files written by the module seen in Start on the headless desktop | GTK's own writer against the reader; LibreOffice and browsers as writers |
| Taskbar at the top | Geometry at both edges on four screen sizes; `tests/taskbar.rs` on the headless compositor (Start, a maximised window, the menu, a taskbar that hides); pictures of six scenes | A real screen, touch, several monitors |
| Boswas AI's window | 117 tests with a stand-in for the model's server: the states of the model, a receipt per call in the connector's words, Allow before every change, Stop, a reply that is cut off, plain text only, the layout and the text size; 16 tests of the engine's new parts in boswas-cli | A model; the password dialog after Allow |
| Notes in PDF files | 68 tests: what is written (read back by Qt PDF, by pypdf and by poppler's `pdftoppm`), the bytes before the update unchanged, cross-reference tables and streams, files encrypted with RC4, AES-128 and AES-256, a signature field, permissions, a file changed on disk, limits of time and unpacked size, strings shown as text | Acrobat, Firefox, Chromium, Okular, Evince as readers; files from scanners and office programs; a genuinely signed file |
| Input method | The compositor: 12 tests on the headless back end with a stand-in input method (who is offered the protocol, nothing on the login screen, no key while locked, a password field never passed on, restart and giving up) and one with the real fcitx5 typing Hindi and being handed no key of a password field; Control Center: the profile's reader and writer (12), the section (9), the command for the session bus | Debian 13's fcitx5 5.1.12; GTK, Firefox, Thunderbird, LibreOffice, Chromium; the image's pins against fcitx5's recommended packages |
| On-screen keyboard | The shell: 16 unit tests (the rows, labels from the American, German, French and Indian keymaps, the modifiers, sizes from 1024 by 720 to 3840 by 2160), five end-to-end tests with injected pointer and touch events (typing, both taskbar edges, a taskbar that hides, the ways to show it, the lock); the compositor: only the shell's virtual keyboard takes the way of a real key | A touch screen; a real keyboard beside it; several monitors (the lock and login screens: ADR-0104, below) |

Suites on the merged tree: the desktop workspace 902 Rust tests (14
ignored; the compositor 224 and 49, the shell 373 and 15, `boswas-services`
80 and 100, its bridge 7, `boswas-ui` 54); the toolkit 319 (1 skipped),
Control Center 981 (6 skipped), the Compatibility Manager 119, boswas-cli
266, boswas-sysops 273, the device agent 130, the Control Plane 123,
`boswas-compat` 132, `boswas-android` 109, the icon pack 52, the pointer
theme 82, the presets 73, the branding 19, the token file 14;
`boswas-apps`, 2,897 in 18 suites: Archive Manager 271, Boswas AI 117,
Calculator 171, Calendar 127, Camera 51, Clock 67, Boswas Docs 59,
Document Viewer 179, Files 244, Media Player 148, Photos 231, the
reminders service 103, Scanner 21, Snipping Tool 129, Task Manager 273,
Terminal 349, Text Editor 220 and Weather 137. The static checks: 99. The
boot screen's suite was not run: nothing of it changed.

## Round 10, second part: the keyboard on the lock and login screens (ADR-0104)

The development container as in round 10. No package, no image, no boot,
no touch screen.

| What | How it was checked | Not checked |
|------|--------------------|-------------|
| Typing | Unit tests: a key's symbol and text from the keymap (American, German, Indian; Shift, AltGr, the layout in use), an accent composed with its letter, which keys repeat. End to end (`tests/signin.rs`): the login screen under the headless compositor with a stand-in for greetd, a password typed on the board with injected fingers and pointer (a mistake removed by a held Backspace, Shift for one key, a held letter, digits, two fingers at once); the stand-in was handed the listed person and exactly the password, and the login screen ended | **A real password**: the lock screen's check is PAM's, which a test cannot answer, and greetd was a stand-in. A touch screen |
| Secrecy | Unit: a held letter, digit or space, and the pointer over a letter, leave a secret's board pixel for pixel as at rest; Shift, Backspace and Enter show. End to end: a screenshot while a letter of the password is held equals the one at rest in the board's rows. The accessibility tree with a password typed and a key held: no key offers a press or the focus or says that it is down, and the password is not in the tree. No virtual keyboard exists in these modes (the shell binds the protocol on the desktop only) | What a screen reader says while a pointer explores the keys |
| Layout | The sign-in view of five kinds at five sizes (1024 by 720 to 3840 by 2160) and four text sizes (100 to 225 %): every control above the board, a whole field, nothing on a field, the chosen person in the list; unchanged without the keyboard; pictures at 1024 by 720 and 1440 by 900 looked at | Real displays; fractional scales |
| The lock screen | End to end with the compositor's own lock screen (`--lock`): a click wakes it without a keyboard, the button shows it, a wrong password typed on it leaves the session locked, its own key takes it away; with the setting on it comes by itself | An unlock |
| The login screen's setting | End to end: `[accessibility] on_screen_keyboard` in the login screen's compositor file shows the keyboard from the start; without it the button does | The image's `greeter.toml` on a device |

Suites: the desktop workspace 913 Rust tests (15 ignored), the shell 381
unit tests and 18 end to end (three of them `tests/signin.rs`), type-checked
with Rust 1.85.1; the guide 59; the static checks 99. Nothing else of the
tree changed.

## Round 10, third part: Boswas AI as a chat, with small terminals (ADR-0105)

A container of the image builder (Debian 13, as root; Python 3.13,
PySide6 on Qt's offscreen platform). No package, no image, no boot, no
model.

| What | How it was checked | Not checked |
|------|--------------------|-------------|
| The window as it was promised | The tests of round 10 with what looks different now: the states of the model, a receipt per call in the connector's words, Allow before every change, Stop, a cut reply, nothing on a disk, nothing left running | A model; the password dialog after Allow |
| Answers | The parser line by line; an answer with every mark in it laid out, copied as it was written; markup, links and images in it stay letters | What a real model writes |
| Small terminals | Real programs on real pseudo-terminals: Run and nothing before it, a program that asks, a failure, Stop, a program that ignores Ctrl+C, a notice before the run, characters that cannot be seen, half a command, the output handed over without a credential, the steps of the setup, closing while something runs | `sudo` asking for a password; `boswas ai setup` itself |
| Chats | Each with its own memory; deleted with what runs in them; a change that waits in another chat, or while a terminal has the keyboard | Many chats over a long day |
| Layout | Fourteen states at 1024 by 720 and 1100 by 760, at 100, 150 and 200 % text, dark and light, and the open window following the text size: no findings; pictures looked at | Real displays; the screen reader |
| The icon | The icon pack's suite; looked at from 220 down to 16 px on dark and light | The taskbar on a real screen |

Suites: Boswas AI 150, Boswas Docs 59, Terminal 349 (one failed in this
container and is not about the change: it looks for `/dev/ptmx`, which
Docker names `/dev/pts/ptmx`), boswas-cli 266, the toolkit and the icon
pack whole, and the static checks.

## Round 11: Platinum Lilac (ADR-0106)

What ran, where: the development container (as root; Python 3.13,
PySide6-Essentials 6.8.3 on Qt's offscreen platform; Rust 1.97 for the
tests and 1.85.1 for a check of both workspaces; 4 shared cores, no
graphics chip). The pictures were taken as an ordinary user on the
compositor's headless back end. The fifteen packages were built in the
same container (Ubuntu 24.04 with its debhelper 13.14 and lintian 2.117,
not Debian 13's). No image was built and nothing was booted.

| What | How it was checked | Not checked |
|------|--------------------|-------------|
| The palette | The token file's tests and both bindings (Rust and Qt): every text role at 4.5:1 on every surface it is drawn on, in both schemes and the contrast themes; `on-accent` at 4.5:1 on the accent, its hover and its pressed fill for all ten accents; the pressed rule holds the same nine values in Rust and in the toolkit. Windows of Settings and of every application looked at in Onyx and in Light, two of them at 200 % text and in one contrast theme | The nine other accents by eye; a display's own rendering of the colours |
| The mark and the wordmark | The generators' `--check`; the contract of the mark (two paths, back then front) read by the boot screen's build, the shell and the icon generator; the mark looked at from 256 to 16 pixels on both grounds, the lockups, the boot menu's art and fonts rendered by `build/scripts/render-branding.sh` (GRUB names the fonts as the theme expects) | The boot menu on firmware; the Debian Installer's banner in the installer |
| The Lilac wallpaper | 18 tests of the picture (calm areas, nothing filled, the same bytes every time); looked at behind windows in both schemes, and at twenty times the contrast at 1:1 and at seven scaled sizes: no rings | The shell's own scaler at sizes other than the pictures taken; a real panel |
| The default look | The shell's and the toolkit's tests of the rule (a picture per scheme, the change of scheme, a broken file, a relative directory, a chosen wallpaper wins); the desktop, Start and the lock screen looked at in both schemes with the computed picture | An installed image, where `desktop/presets/install.sh` puts the pictures; the lock screen's first frame in Light, which decodes the dark picture, was not timed |
| The icons | 60 tests: every name, no other vendor's name in any pack, the earlier packs equal to Prism file by file, the one-colour icons' canvas, centre and radii; contact sheets looked at, coloured and one-colour, at 16 to 256 pixels | KDE's and GTK's loaders with the packs on a device |
| Other vendors' icons | The toolkit's test (a program's own `hicolor` icon wins over a glyph of the pack with its name) and three of the shell's (the first theme that has an icon gives it; another vendor's application keeps its own; the packs draw none of 34 vendor names) | Real third-party packages on the image |
| The boot screen | 209 tests, among them a boot at 60 and at 120 frames a second compared frame for frame, and the back arch's end never seen bare; 118 review frames at 1920x1080 and 1024x768; frame costs in a release build | A display, a DRM device, an initramfs boot; the new mode rule and the frame buffer's rate are arithmetic only |
| Motion and frames | `crates/boswas-shell/tests/frames.rs` at 120 Hz (see [Frame cost, measured](#frame-cost-measured)); the software frame costs of eleven actions at two sizes; reduced motion in unit tests and end to end | Any graphics chip, a real vertical blank, a display of 120 or 144 Hz, two monitors, variable refresh rate |
| Boswas AI in the palette | Its 150 tests; the real window in both schemes | A model answering |

Suites on the finished tree: the desktop workspace 927 Rust tests (15
ignored) and the boot screen 209, both checked with Rust 1.85.1; the
toolkit 324, Control Center 981, the Compatibility Manager 119,
boswas-cli 266, sysops 273, the device agent 130, compat 132, android
109, the Control Plane 124, `desktop/ui` 14, the presets 94, the icons
60, the cursors 82, the branding 26, the desktop's tools 11, and the
applications 2,930 in 18 suites; the static stage 99 checks.

The package stage, for the first time outside the builder: all fifteen
packages built from a tree staged as `build/scripts/build-packages.sh`
stages it (the two Rust packages with Rust 1.85.1; `boswas-apps` and
`boswas-device-agent` with `nocheck`, the first for want of QtPdf on the
build's path, its 17 suites having passed in the staged tree, the second
because two of its tests start a process as another user that could not
read the stage's directory, 128 of 130 passing in an earlier build);
lintian with `--fail-on error,warning` clean on all fifteen; and
`tests/packages/test_packages.sh` against them: 151 passed, none failed,
2 skipped (the two AppArmor profile compile checks, which need Debian's
feature file). The checks that still held the old look were rewritten to
hold the new one at least as strictly (the mark's two paths and fills in
the three installed files, the default look and its wallpaper, no icon
named after another vendor's application, every desktop entry of Boswas
with a `boswas-` icon that both Prism themes draw), and each was seen to
fail on a package spoiled for it (19 mutations). Four things came out
that were wrong before this round and are corrected: the check of the
sysops policy did not know that `install-file` and `restore-file` ask for
the administrator every time (the stricter value, in the policy since
ADR-0090 and ADR-0091); a comment in the boot menu's configuration held
the very text a check forbids in it; a test of Boswas AI needed a file
mode a staged build does not have; and four man pages with tables lacked
the line that tells `man` to run `tbl`, which lintian reports.

The boot test's picture classes (`tests/boot/qemu_boot_test.py`) still
looked for the navy and gold of the first look and would have stopped
every scenario at its first check. They now know Onyx and the mark's
lilacs, and were tried without a virtual machine: against 232 frames of
the boot screen at four sizes, the real boot menu picture with its text
and countdown bar drawn on, the installer's banner on a simulated page
and fresh pictures of the desktop. That is rendered art, not GRUB's or
QEMU's own output.

Not run: Debian 13's own debhelper and lintian, the image, the installer,
the security stage and the boots. Media Player and Camera were seen with
their suites' stand-ins only (no QtMultimedia here).

## Round 11, second part: the image with the new look, built, checked, booted and installed (ADR-0107)

**Built.** In the Debian 13 builder container, from a clean clone:
`./build.sh --native --no-source`, `BOS-3.0~alpha1-20270101T020025Z`
(commit ab2bc97), 62 minutes on four processors. The ISO has
3,437,152,256 bytes, SHA-256
`8a6720b54665916796ca488b188b05ea5cde6ae2f6d7577dd016b804a65392d4`. The
build ran every package's tests and the image check in it. An ISO built
twice is not the same file, so a build of your own has another sum.

**Checked.** The image stages of `./test.sh` (artifacts, ISO contents,
installer firmware, packages, security, Wine, device management, the
Windows and the device-management runtime): 434 passed, none failed, 5
skipped. Skipped were the sources, which `--no-source` leaves out; two
firmware files the installer cannot load and the installed system has;
and AppArmor in two stages, which this machine's kernel has not (the
boots have it).

**Booted and installed.** `tests/boot/qemu_boot_test.py`, in QEMU without
acceleration. Two images took part: the confirming one above, and the one
built four hours before it (`BOS-3.0~alpha1-20261231T220127Z`, commit
843691a) with the corrected boot menu and GRUB's picture of it put into
its ISO. Between the two commits only those two files and the toolkit's
helpers for tests changed in the image. The text of the menu's countdown
was shortened after both (it had pushed its bar out of the panel): that
was tried with the ISO's signed GRUB and its menu files on a small stick,
with Secure Boot on and off.

| Scenario | Image | Result |
|----------|-------|--------|
| `usb`: a stick under UEFI with Secure Boot, and an internal disk with known content | confirming | 50 passed, none failed, 1 skipped (the shutdown's picture: it was faster than the camera): the boot menu, the boot screen, the live desktop with nobody asking and nothing started by itself, Settings and its Security, Update, Android, Hardware and Software pages, Files, Terminal, Calculator, the Compatibility Manager, all eleven looks, the lock screen, the login screen after signing out, a clean shutdown, the internal disk bit for bit the same; and on a second start "Install Boswas OS" from the menu |
| `serial`: the console, services, Windows applications, device management | earlier, corrected | 74 passed, none failed or skipped: firewall, audit, AppArmor, network; a 64-bit and a 32-bit Windows program installed, run confined and removed; Notepad on the desktop; enrollment with a Control Plane, a signed policy, a remote installation and start, and applications that go on without the server; a clean shutdown |
| `install-offline`: Debian's installer with disk encryption and no internet | confirming | 20 passed, none failed or skipped, with nobody at the keys: the boot menu, the page with the recovery key answered by the test, the installation (42 minutes), the first start through shim with Secure Boot, the passphrase on the Boswas screen, a LUKS2 disk, the login screen, the new administrator's sign-in, signed package sources, the firmware and the 32-bit Windows runtime, nothing left of the live session, a clean shutdown. Two runs before it had shown what the test lacked: on the earlier image it did not know the page with the recovery key (a person's keys were sent to it, and the rest passed), and then it took a picture of the machine the installer had just switched off |

**Found by this, and fixed** (ADR-0107): the boot menu GRUB had shown as
plain text since ADR-0086, which the test had taken for the Boswas one;
expectations of the boot test that decisions since had made wrong; and a
test that left a build standing for two hours.

**Not run.** The default `./build.sh` with the sources (60 GB, more than
this machine has). The scenarios `uefi`, `install` (with a network),
`tpm` (no software TPM in the builder container) and `android`. No
graphics chip, no sound, no real computer: QEMU drew everything in
software, so nothing is said here about speed.

## Not verified

Apart from the boots above, nothing below could be exercised in the build
environment.

| Area | Not verified |
|------|--------------|
| Image | Built in the Debian 13 builder container, checked, booted and installed in QEMU only ([above](#round-11-second-part-the-image-with-the-new-look-built-checked-booted-and-installed-adr-0107)). Not run: the sources of the default `./build.sh`; the boot test's scenarios `uefi`, `install`, `tpm` and `android` on this image; the installed size of the image |
| Graphics hardware | The `udev` back end on real hardware. ADR-0071's monitors on a second graphics device (the DRM paths are compile-checked only; the copy was tested between two pixman renderers), a hybrid laptop, a USB dock, hotplug of a device, NVIDIA's driver with `libnvidia-egl-gbm1` and the modprobe option (not tested at all), the HDR facts from a real monitor's EDID. The drawing of ADR-0056 on a GPU: partial uploads of the kept buffers on OpenGL ES, the compositor's fades through `wp_alpha_modifier` at a real vertical blank. In the virtual machine it drove one output with software rendering, and on the image in QEMU one virtual display on `bochs-drm` with pixman (ADR-0072); not seen anywhere: a mode change, rotation, several monitors, monitor hotplug, turning screens off, the gamma ramp of night light, OpenGL ES on a hardware driver (the clip shader, damage, direct scan-out), a pointing device. The recommended scale (ADR-0055) from a real monitor's EDID and the DRM driver's name read on a device (the virtual machine's boots ran before it); only the headless back end with a given size was tried. Live blur (ADR-0063) on a GPU, on the DRM back end, at scales other than 100 %, on several or rotated outputs, and what it costs there; the check for a gamma ramp that makes night light available, and Super+P switching real monitors (Duplicate, Second screen only and several monitors never ran: the headless back end has one) (ADR-0062). The spacers that keep the windows' places, the single-pixel buffers and Task View's single fading picture on OpenGL ES and on a GPU (only pixman was measured; the picture's likeness on OpenGL ES was tested on llvmpipe) (ADR-0064) |
| Input hardware | libinput devices and their settings, touch screens, tablets and pens, touchpad gestures, keyboard LEDs; the shortcuts of ADR-0058 and ADR-0059 (Super+V, Super+., Super+;, Super+W) and the paste's key lookup on a real keyboard and with other layouts (keys were injected through the control socket, with the US layout); dragging desktop icons with a real pointing device (ADR-0060); the shortcuts of ADR-0062 on a real keyboard, the volume and brightness keys on the lock and login screens with real devices, the Num Lock light, and Ctrl+Alt+Del through a real program that takes the shortcuts (unit tests only) |
| Icons | The order in which KDE's `KIconLoader` looks icons up (ADR-0052 assumes it searches `hicolor` last, as Qt's loader does); Qt's loader was checked with Qt 6.12, not with Debian 13's Qt 6.8 |
| Pointer theme | Boswas-Cursors on a hardware cursor plane, at a fractional scale or on a HiDPI display; Xwayland, GTK and Qt clients picking it up in a real session; the `x-cursor-theme` alternative on a Debian 13 image (ADR-0043) |
| Login and lock | The text-login fallbacks on Debian 13 and on the image (booted on another base system, see above; on the image in QEMU the greetd login with PAM and the live session's automatic sign-in under the real live-config worked, ADR-0072); suspend and resume; `loginctl lock-session` against the real logind; unlocking with the weather card shown, under real PAM (ADR-0051); the account picture from a real AccountsService on the login screen (ADR-0062); for the background the lock screen takes from the desktop (ADR-0064), the file's mode and the refusal of a link are in the code and not tested, and the lock screen's sign-in view was not timed; the login screen's Other user, its list of domain users and the change of an expired password on a real boot (they ran through PAM in the Samba AD lab and in pictures; ADR-0065); the login screen's screen reader with a sound device and in the person's language (on the image it started for `_greetd` under its private session bus, with no sound device and in the C locale; ADR-0068, ADR-0072; since ADR-0073 it takes the system's locale, not yet booted). Switch user (ADR-0071) on a real logind and real virtual terminals: the second greetd taking a terminal, `ActivateSession` bringing a locked session back, LockedHint set and cleared against a real logind, `pkexec` running the helper (here only a stand-in runner, and the headless flow up to the helper's refusal) |
| Device encryption | ADR-0070 ran on the image in QEMU with OVMF's Secure Boot firmware and swtpm (ADR-0072): the installer's recovery-key note, the first start sealing PCR 7, the second start without a prompt, the recovery key after Secure Boot was turned off, sealing again, rotation, and no key or passphrase in any log. Not verified: a real TPM and a vendor's firmware (its key databases, PCR 7 after a firmware update, firmware TPMs); the desktop notice after a start with the recovery key (it failed on the image, on Debian's QtDBus; fixed since with a typed proxy, ADR-0073, tested with Debian 13's Qt against a stand-in of the shell's service, not yet on an image); Control Center's Device encryption page and Seal again in a session; the polkit dialogs; escrow on the image (no Control Plane host) and Debian 13's OpenSSL 3.5 for it (tested with 3.0.13); the dashboard's Recovery keys pages in a browser; the boot-test scenario `tpm` run unattended |
| Boot screen | On the image in QEMU (ADR-0072) the picture of ADR-0050, the passphrase prompt, the recovery-key prompt with a wrong and the right key, and a LUKS unlock ran, with the initramfs under Debian 13's initramfs-tools (142 MB). Since ADR-0073 an installed system's initramfs takes only its own display controllers' graphics drivers (66 to 116 MB, measured in a chroot): not yet in an installation, and not on hardware, where a display controller whose driver it lacks shows the prompt on the firmware frame buffer. On hardware: DRM and frame-buffer output and the hand-over from the firmware frame buffer (seen in virtual machines only); a legacy frame buffer (`efifb`, `vesafb`: the test kernel has neither, and a frame buffer device emulated by a DRM driver showed nothing of what was drawn into it); how long the initramfs takes to load; Caps Lock on a real console; the animation in motion on a panel; the cost of its intro on a slow machine with a large, fast display (0.45 s of the build machine's processor for the 1.6 s intro at 3840x2160 and 240 frames a second); its background on a 16-bit (RGB565) frame buffer, where it is not dithered |
| System services | NetworkManager, BlueZ, PipeWire (`pw-dump`, `wpctl`), UPower, power-profiles-daemon, logind and polkit: every backend has run against stand-ins only, apart from the secret agent registering with the real NetworkManager on the image in QEMU (ADR-0072; no connection asked it for a secret there). The polkit helper protocol, the shape of `pw-dump`'s JSON and NetworkManager's settings dictionaries were written without a real daemon to compare with. Round 8 (ADR-0066): the secret agent, the enterprise sign-in, the profiles Settings saves, the VPN connections and the interactive pairing agent have run against stand-ins of NetworkManager and BlueZ only; the largest risks are certificate bytes sent inline, the change of a secret's flag after activation and 802.1X user names returned through the agent. After the security review: the `{"keep": true}` update of a saved 802.1X profile and the domain rule have not met a real NetworkManager, the pairing limit and the untrusted service a real BlueZ, `--non-inter` a real `openconnect`; the keyboard monitor's `ProcessFD` check has not run end to end (this machine's dbus is 1.14, so the end-to-end test ran the fallback; dbus 1.16.2's source was read), nor Orca with its cleaned environment. ADR-0067: no cups-pk-helper call (`DevicesGet`, `PrinterAdd`, `PrinterSetEnabled`, `PrinterSetAcceptJobs`, `PrinterSetShared`, `PrinterDelete`, `JobCancelPurge`) has reached the real service (no system bus or polkit here; on the image cups-pk-helper was activatable and CUPS ran, and no printer was added); avahi has not discovered a printer on a real network |
| Authentication | A `pkexec` call answered by the shell's agent. Until that has run, no administrator action from the desktop is known to work. Work and school accounts (ADR-0065): the domain join and sign-in ran against a Samba AD lab in the sandbox, not on the image and not against Windows Server or Microsoft Entra Domain Services; a FreeIPA join was not tried (no IdM server; `freeipa-server` is not in Debian 13); Firefox's Kerberos sign-in itself was not tried (only the ticket, and an SMB share with it), nor the `https://DOMAIN` form of `trusted-uris` the review chose (written from memory of Firefox's source; if wrong, it fails closed); the review's home-folder rule ran against glob matching standing in for PAM, not real PAM; the dashboard's single sign-on ran against a stand-in provider, not against Entra ID, Okta, Google or Keycloak, and not in a browser |
| Screen capture | Screen sharing and screenshots through `xdg-desktop-portal-wlr`; capture of a rotated monitor end to end; what the consent dialog names for the portal back end; the screen chooser of ADR-0066 end to end (portal, `boswas-shell --choose-output`, the shell's question): only its parts ran, and its picture with two monitors comes from a picture test |
| X11 | Xwayland on hardware; X11 toolkits other than xterm and xclock reading the scale of ADR-0071 (Qt 5, GTK, Electron and Java from their documentation); the clipboard between X11 and Wayland applications, and the clipboard history and the emoji panel with X11 programs (ADR-0058); Wine's Wayland driver on Debian 13 (the sandbox gives a Windows application the Wayland socket and no X11 socket, ADR-0034) |
| Input methods | fcitx5 5.1.7 ran on the headless compositor with Qt 6.8 text fields (ADR-0103); Debian 13's 5.1.12, the image with its pins against fcitx5's recommended packages, and GTK programs, Firefox, Thunderbird, LibreOffice and Chromium with it have not run. The on-screen keyboard, the lock screen's and the login screen's among it (ADR-0104), was driven by injected pointer and touch events only; no real password was checked through it |
| Applications on the desktop | On the image in QEMU (ADR-0072) Calculator opened from Start and Control Center started, and Files crashed on start every time (QEMU's emulation faulted where a processor does not; fixed since, ADR-0073, and not yet started again on an image); nothing else was opened there. No run of Firefox, Wine or Waydroid on the native compositor is recorded, and no real GTK, Qt or Electron program has read what the clipboard history or the emoji panel pasted, or the clipboard they gave back; no real password manager's copy was offered to the history (ADR-0058). Boswas glass (ADR-0057) has not been seen at a scale above 1 in a sandbox (on the Dell G15 5520, ADR-0074, the live blur ran at a fractional scale and showed the gaps ADR-0075 fixes; not seen again since), with a live tool tip, or while transparency, the wallpaper or a preset changed in a running session. Two windows of one application in a real session, and the desktop icons' clipboard and drag and drop with a real Files (ADR-0060, ADR-0061), were not tried; and Firefox ESR's own icon (ADR-0052) has not been seen there: the icon tests use stand-ins. Opening a screenshot ran with stand-ins for Photos and Files (ADR-0054); the shipped `mimeapps.list` was checked at its installed path by the package stage of ADR-0072, and not used on a running desktop. Weather has never reached the real Open-Meteo service (the build environment cannot). Weather's update for the lock screen has not run under a real systemd user manager (its sandboxing options need unprivileged user namespaces there, which Debian 13 enables by default), and that `boswas-session.target` starts its timer is not shown; nor locales where glibc and Qt choose differently between the 12- and the 24-hour clock (ADR-0051). The Boswas applications and Control Center have not been started in a real session on hardware (window activation, the primary selection, drag and drop between programs, an input method's window); see "Looked at by hand" for the headless run from the built packages. Applying a preset from Settings in a running session was not tried (since ADR-0063 it also turns the shell's and the compositor's glass off for Carbon; the path, `boswas-preset apply` writing its record and then sending `reload-config`, was read, not run). GTK programs and Firefox following the dark mode and accent the shell writes to GSettings: only a stand-in `gsettings` ran, and whether Debian 13's GTK portal passes `accent-color` on is not known (ADR-0062). The Qt applications do not ask for live blur yet; XWayland windows asking for it were not tried (ADR-0063). Resizing and scrolling Control Center and Files with glass on a running compositor: only the toolkit's backdrop store was timed (ADR-0064). LibreOffice, Thunderbird and Chromium have not run on the native compositor; whether the `.xcd` defaults take effect, LibreOffice's GTK 3 integration there, a web app's Wayland application ID (`chrome-HOST_PATH-Default`, used as the entry's `StartupWMClass`) and camera and screen sharing in Teams or Meet were not tried (ADR-0067) |
| Applications and devices | See the next section: a camera, removable drives, sound, real documents. Printing (ADR-0067) ran against a private CUPS 2.4.7 of the sandbox, to files; no real printer, USB printer, `ipp-usb` device or scanner has been used (Scanner ran with SANE's test backend). Smart cards and signing tokens: no real reader or token, no ePass2003 with OpenSC, no signature in Firefox or LibreOffice through p11-kit. The compatibility report kit has never run with Wine. Ejecting a USB drive from Settings (`udisksctl`) has not met a real drive or UDisks2 |
| Settings | Every section that talks to a system service ran against a stand-in: the real bridge reported "not available" here. Arranging several monitors is tested against a model only (the headless back end has one output and ignores a scale change on reload). `timedatectl` and `localectl` changes behind polkit. The pages of ADR-0049 against the real NetworkManager (VPN, adapters), CUPS, logind (advanced start-up), systemd-hostnamed (renaming), the Flatpak permission store and fontconfig; the output formats of `nmcli`, `lpstat`, `fc-list`, `dpkg-query` and `flatpak permission-list`, written from their documentation, and the terse output of `nmcli` for the Ethernet section of ADR-0061 (also whether `ipv6.dns` and `ipv6.ignore-auto-dns` are accepted with IPv6 turned off); the pointer size passed to a real systemd user manager and D-Bus activation environment; the pages of round 8 (Access work or school, the 802.1X and VPN dialogs, Printers & scanners, Security keys & smart cards, Web apps, Contrast themes, Narrator) against their real services, other than the Samba AD lab and the private CUPS above, and the output of `realm list`, `opensc-tool` and `p11-kit list-modules` from real programs; some package names of Optional features (`gstreamer1.0-plugins-ugly`, `gstreamer1.0-libav`, `printer-driver-cups-pdf`, `fonts-noto-cjk`, `fonts-crosextra-carlito`, `fonts-crosextra-caladea`, `build-essential`, `firefox-esr-l10n-*`, `cups`) against the Debian archive |
| Performance | Frame times on a real GPU, and start-up time of the compositor and the shell. Frame costs and memory were measured on the build machine without a GPU and in the virtual machine only (ADR-0045, ADR-0056, ADR-0063, ADR-0064, above); the cost of live blur was not measured at all. For ADR-0064: the time from input to commit while the preparation runs, the release of spare canvases and of Task View's picture three minutes on, and more than one output |
| Accessibility and review | The screen reader (ADR-0068) ran with Debian's Orca 48.1 on the build machine (Ubuntu 24.04, Python 3.12) against the headless compositor, with speech to a null device, and on the image in QEMU at the login screen, where it started with espeak-ng and was stopped by its shortcut, without a sound device (ADR-0072): not on hardware, and not heard. Not tried: speech for the login screen's account (speech-dispatcher's default output is a sound server the greeter's account does not run), braille, Orca inside Qt and GTK applications, contrast themes in GTK, libadwaita and Firefox (not wired), several monitors (the tree's bounds are per monitor). The colour filters with pixman were looked at in screenshots, their cost per frame not measured. The colour-filter pass and the magnifier through the DRM back end are compiled only; sticky and filter keys have unit tests and have not run in the real compositor; not every shell surface was looked at with 225 % text (Start of ADR-0053 neither). Start's smooth scrolling with a notched wheel on the live compositor (injected scrolling only). An internal security review of round 8's first batch took place (ADR-0065 to ADR-0069); no external security review, penetration test or design review has |
| Release and fleet trust | Debian 13's apt with `sqv` against a Boswas repository (the tests ran with apt 2.8 and `gpgv`); the key ceremony, a repository server and a release signed with a real key (none exists); the real image's SBOM (2,028 components, ADR-0072) against the CycloneDX schema. On the image in QEMU AppArmor enforced `boswas-wine-direct` (`wine` and `wine64` denied, the compat tests as root with `BOSWAS_WINE_DIRECT_LIVE=1` 18 of 18), loaded at boot by `boswas-wine-policy.service`, so its one capability was enough there; not verified: the runner attaching at `/run/boswas-winapp/winapp-exec` under a real bubblewrap (no Windows application ran) and the ordering drop-ins of logins, cron and at; `boswas-apt-sources.service` under systemd; the channel pin with Debian 13's apt 3.0 (tested with 2.7); the firewall's IPv6 paths (this kernel has no IPv6); that sane-airscan sends its WS-Discovery probes from a kernel-chosen port of 32768 or above (from memory of its source; a real scanner would show it, and it is the one assumption that could break WS-Discovery scanning); an EDR agent (Defender for Endpoint, Wazuh, Falcon) on Debian 13; forwarding to a real SIEM; the CIS section numbers of `docs/security/benchmark.md` (from the Debian 12 benchmark v1.1.0) and Debian 13's end-of-support dates (`docs/security/support-lifecycle.md`), both marked to be confirmed (ADR-0069) |

## The system applications and the settings, one by one

From the builders' reports. "Left out" is what the application does not
do on purpose or not yet; "not verified" is what could not be tried here.

| Application | Left out | Not verified |
|-------------|----------|--------------|
| Files | Thumbnails for videos and PDFs; password-protected ZIP archives; view settings per folder; special handling of hard links and sparse files | A real udisks service with its polkit question (mount, unlock, eject); notification of mount changes (a 15 second poll is the fallback); real drag gestures (the drop logic is tested) |
| Terminal | Pane layouts are not restored at start, panes cannot be swapped or zoomed, and a pane of a profile with its own command closes without a question (panes exist since ADR-0102); screen-reader access to the text; the kitty keyboard protocol; sixel; an audible bell; blinking text; shaping across cells (Indic clusters are drawn cell by cell). The question before closing a busy tab does not appear for a program started with `-e` | A real Wayland session (activation, primary selection, an input method's window); a run as an ordinary user; automatic scrolling while dragging; the Hack font (rendered in DejaVu Sans Mono here). Tried with real bash, vim, tmux, less and top in the window |
| Text Editor | Spell checking (syntax highlighting exists since ADR-0102); tear-off tabs; the page set-up is not remembered; saving by rename leaves other hard links with the old content | Started through its launcher (the environment is root) |
| Calculator | Graphing; currency conversion; a settings page; memory and history are not kept between runs | Its 739 expected results were written from the documented behaviour of the Windows calculator, not compared with a running one |
| Photos | XMP and IPTC data are lost on save; an edit of a picture above 48 megapixels is saved reduced; crop handles need a pointer; AVIF, HEIF and JPEG XL need `kimageformat6-plugins`; the gallery sorts by file time, not by the date in the picture | A real printer; "Set as desktop background" against the running compositor (since ADR-0061 it writes `appearance.toml`, and Control Center's reader of that file was shown to read the result) and "Show in Files" against the running file manager (tested through replaced hooks); animated WebP; a pinch on a touch screen |
| Document Viewer | PDF only (office documents are handed to `libreoffice --view`, ADR-0067); no selection across pages; open tabs are not restored. Of annotations it writes highlights and notes (ADR-0103) and no others: no underline, strike-through, drawing, text box or stamp, no replies, no change of a highlight's colour or place once it is made, no filling in of forms; the fields of a form are not drawn at all (Qt PDF's renderer leaves them out, so a filled-in form looks empty). A highlight or note that was saved and then removed stays in the earlier bytes of the file, as with every incremental update, until another program rewrites the file. Files above 128 MB and files whose structure pypdf does not read are shown and not annotated | Only PDFs written by the tests were opened: no real-world file with pictures, CJK fonts, AES encryption or forms, and none written by Acrobat, LibreOffice or a scanner: besides the tests' own files, highlights and notes were written into files of Qt's PDF writer (an embedded font) and of pypdf's writer (encrypted with RC4, AES-128 and AES-256). What it writes was shown by Qt PDF (pdfium) and by poppler (`pdftoppm`, `pdfinfo`) and by no other reader: not Acrobat, Firefox, Chromium, Okular or Evince. No signed file from a real signer (the tests' file has a signature field and no signature); no session on the desktop; no screen reader on the list of notes. A file that is made to unpack to gigabytes is stopped at 64 MB with pypdf 5.4, by a limit the viewer puts into pypdf's zlib step; a file that makes pypdf use much memory in other ways is stopped by a limit on time (20 s) and on what the program grew by (1 GB), which a thread cannot keep as strictly as a process could. Written against pypdf 5.4.0, Debian 13's; the same tests pass with 6.17. Ran on PySide6 6.12 before ADR-0103 and on 6.8.3 with it |
| Archive Manager | No encrypted archives are created; nothing is renamed inside an archive; entries cannot be dragged out; each start is its own window | 7z through `7z` 23.01 only (Debian 13 has 25.01); RAR with no real file |
| Media Player | No tags for Matroska, AVI, WMA and AIFF; no MPRIS track list; the mini player does not stay on top | Audible output, switching the output device, network streams and files with several tracks ran against a fake back end only. Real Qt Multimedia decoded mp3, flac, ogg, opus, wav, m4a, mp4, mkv, webm, mov and avi without a sound device. Video at 4K was not measured |
| Camera | Flash, exposure, focus and zoom appear only when the camera reports them | Everything: there is no camera here. Capture, recording, pause, unplugging and the error texts ran against a fake camera |
| Task Manager | No network column per process; no efficiency mode; no way to disconnect a session. A process that used almost no CPU shows a change of its memory or disk use up to 8 seconds late | A real Wayland session; a real GPU, battery and Wi-Fi adapter (fake sysfs in the tests); the polkit question when a service is started or stopped; "Open file location" against the running Files. Tried live against a real systemd user manager and a real logind on a private bus; its CPU figures were compared with `top` |
| Clock | No choice of alarm sound | The chime (Qt Multimedia crashes in this environment, see the note on Qt Multimedia above); logind's wake-up signal |
| Scanner | Cropping and text recognition (ADR-0067) | A real scanner, network or USB; ran with a stand-in `scanimage` and with SANE's test backend |
| Calendar | No accounts and no synchronisation; no printing; resizing by dragging only in the week and day views; it does not notice when another program changes its file; events of a hidden calendar do not remind | Reminders against the real notification service of the shell (tested against a stand-in on a private bus) |
| Control Center, settings | Editing a proxy; a test sound; an automatic suspend time; identifying monitors; a pointer theme or colour; drawing tablets; more than four keyboard layouts; locking an account; pausing updates; resetting the device; notifications on the lock screen; underlined access keys; an accent from the wallpaper; functions that need an online service or a phone (ADR-0049); manual IPv6 addresses and DNS over HTTPS on the Ethernet page (ADR-0061); web apps from the Control Plane's catalog, a Chromium setting for signing tokens (ADR-0067). Passwords set for other users are SHA-512 crypt, not Debian 13's default scheme, and only the length and character-class rules of `pwquality` are applied to them | See the table above. For the Users page: the shape of `busctl`'s replies, the conversation with `passwd` under real PAM modules, polkit's questions through the shell's agent, signing in as a user it created, removing a user with and without the files, the picture on the login screen |

Icons: the applications ask for some symbolic icons the Boswas Prism pack
does not draw (the reports name them). Ten were added; the others fall
back to a similar icon or to a text button.

## Known not to work, or left out

Limits that are decisions or known gaps, not untested paths. Each has its
ADR.

- Live blur on OpenGL ES only: with pixman the glass of the shell and the
  compositor shows the blurred wallpaper (ADR-0063), and the Boswas glass
  of the Qt applications is made from the desktop background, as a
  window of its size centred on the screen would cover it (ADR-0057);
  the toolkit does not ask for live blur yet.
- X11 applications that ignore every scaling hint (xclock, xeyes, old
  Motif programs) come out small with the default `[xwayland] scaling =
  "native"`; `"enlarge"` makes every X11 program of the session soft
  again, since they share one X server; with monitors of different scales
  X11 windows are drawn for the largest and shrunk on the others
  (ADR-0071). X11 applications can observe each other (ADR-0034).
- Tray icons of the older X11 kind are not shown (ADR-0035).
- The screen-capture question names a process name that a program can
  choose, and allows everything or nothing (ADR-0037).
- Screen sharing through the portal shares one whole monitor, which the
  shell asks for; one window cannot be shared, because
  xdg-desktop-portal-wlr 0.7.1 in Debian 13 captures whole outputs only
  (ADR-0066).
- VPNs: an OpenConnect server that wants more than a password and one
  code (a group choice, single sign-on or a web sign-in, a token
  generator) cannot be signed in to; without a keyring, "Remember" always
  means NetworkManager's own storage (ADR-0066).
- HDR is not shown: the `outputs` reply only says what a monitor's EDID
  offers. Monitors on a second graphics device get a copy of each frame
  through memory (no damage tracking yet, no variable refresh rate there),
  and applications are not offloaded to a discrete GPU. NVIDIA's driver is
  not on the image; without explicit sync Xwayland and GL clients may
  flicker on it (ADR-0071). Variable refresh rate exists (ADR-0048) and has
  not run on a real monitor.
- The boot screen's text is ASCII and English (ADR-0038). On a 16-bit
  frame buffer its background is not dithered and may show bands
  (ADR-0050).
- The weather on the lock screen (ADR-0051): the hours are labelled in the
  place's local time; `XDG_STATE_HOME` set only in `~/.profile` is not
  seen by the systemd user manager, so the update then writes where the
  lock screen does not look; for a user who never opened Weather the
  update's unit creates two empty directories (nothing is sent); a
  configuration file with a mistake that the compositor rejects can make
  Weather and the compositor disagree about `[lock] show_weather`, at
  worst leaving the card off.
- With `nomodeset` there is no KMS device: the desktop does not start and
  the text login is shown. The boot screen does not draw on a 24-bit
  legacy frame buffer (ADR-0044).
- Between the boot screen and the login screen the display is an empty
  console for the moment the compositor needs to start (ADR-0044).
- Super+L and Ctrl+Alt+Del, Super alone, Super+1 to 9, Alt+Tab and
  Ctrl+Alt+F1 to F12 cannot be changed in the shortcut editor; while
  Settings records a combination, the window that has the keyboard must be
  Settings' (ADR-0071).
- The lock screen appears 72 to 117 ms after the lock request, not yet
  within one or two frames; on pixman Task View at 2560x1440, 200 % and
  144 Hz is about 1 ms a frame over the budget, and its first opening
  after the start or a change of wallpaper is slower than before glass
  (ADR-0064).
- Super+K (Cast) does nothing (ADR-0071 says what it would take);
  Uninstall in Start's menus opens Installed apps, not the application
  (ADR-0062).
- Switch user: a second login screen left in the background (the person
  went back with Ctrl+Alt+F1 to F12) runs until it hands over, at most
  four at once; the way back into a session is only its lock screen; a
  program of the signed-in person can set the session's LockedHint itself
  and start a login screen in front of it, gaining nothing; Ctrl+Alt+F1 to
  F12 switch terminals without locking, as before (ADR-0071).
- Device encryption: no PIN with the TPM (clevis 20 has none), no FIDO2 or
  network unlock, only the volume holding `/`. With the default PCR 7 the
  TPM does not check the kernel or the initramfs, which lies unsigned in
  the unencrypted `/boot`: someone with physical access who can write it
  can make the next boot hand them the disk key (`TPM_PCRS="7 9"` closes
  that, at the price of the recovery key after every kernel or initramfs
  update until the protector is sealed again; nothing reseals by itself).
  The Control Plane's escrow key is never replaced (ADR-0070).
- Desktop icons are on the primary monitor only and cannot be dragged
  into other programs; an item on another drive cannot be moved to the
  Trash (ADR-0060). The widgets board shows no online feeds (ADR-0059).
- The contrast themes do not reach GTK programs, libadwaita and Firefox;
  braille needs `brltty`, which is not on the image; the snap-layout
  flyout and Task View's desktop strip are not announced to the screen
  reader; with several monitors the accessibility tree's coordinates are
  per monitor; `accesskit_unix` ends the shell (which is started again) on
  two internal D-Bus errors (ADR-0068).
- Work and school accounts: Microsoft Entra ID sign-in on the device only
  through Entra Domain Services (no MFA, Conditional Access or Intune
  compliance at sign-in); the dashboard accepts one Entra tenant's issuer,
  not the multi-tenant ones; Files does not browse `smb://` shares;
  `realm-leave` keeps the computer account in the directory; an expired
  password of a local account cannot be changed at the login screen;
  zero-touch enrolment from the medium is not built (ADR-0065).
- Microsoft 365's desktop applications, Outlook, Teams' desktop client and
  Acrobat are Windows programs: LibreOffice, Thunderbird and web apps
  stand in, and the compatibility report kit shows what Wine makes of the
  rest. Windows kernel-mode drivers (signature pads, dongles, anti-cheat)
  cannot work under Wine (ADR-0067).
- Releases are not signed yet and devices have no Boswas repository: the
  tooling exists, the key ceremony and the repository server do not;
  `build.sh` makes the SBOM (ADR-0072) but does not sign (ADR-0069).
- The round-8 image (`BOS-3.0~alpha1-20261206T190105Z`, ADR-0072) has
  the bugs its boots found: Files crashes on start under QEMU without KVM;
  the Qt desktop notifications fail on Debian's QtDBus (the security
  notices after a start with the recovery key, Clock's alarms,
  `boswas_fluent/desktop.py`); live-tools stays on the installed system,
  with its `update-initramfs` wrapper; the initramfs is 142 MB, and the
  installation regenerates it twice, about 10 minutes each in QEMU without
  acceleration (68 minutes for the whole installation there); the login
  screen's speech runs in the C locale; and `xfce4-notifyd`, which
  provides `notification-daemon` for `chromium-common`'s Recommends, is
  installed and D-Bus-activatable as a second notification server. All
  are fixed in the tree (ADR-0073), and images have been built with the
  fixes since; they were not gone through one by one there.
- Under QEMU without KVM (TCG, as in the boot tests without `/dev/kvm`),
  any Qt program can still be ended by QEMU's defect behind the Files
  crash: a large translucent image that Qt draws from the start of its
  own memory mapping, or Qt's reads at the very end of a window's buffer
  (rarely). The toolkit's glass is padded against it; nothing else is,
  and real processors are not affected (ADR-0073).
- The boot screen's daemon test does not run in the package build, and
  the round-8 image's two Rust packages were built without their tests
  (ADR-0072).
- Direct Wine is denied only for Debian's Wine loaders and only where
  AppArmor runs, and stops casual use, not a determined user: Debian's
  loader started through the dynamic loader
  (`/lib64/ld-linux-x86-64.so.2 /usr/lib/wine/wine64`), user namespaces
  (`unshare` or `bwrap` binding the loader elsewhere, or the runner at
  `/run/boswas-winapp/winapp-exec` with the user's own mounts) and a Wine
  build a user brings along are not blocked (ADR-0069 and its review).
- The internal security review's remaining risks, as the fixes state them
  (ADR-0065 to ADR-0069): any program of the user can still run code
  inside Orca (`orca-customizations.py`, a module in Orca's settings
  folder, a GTK module in `settings.ini`), start it and read every
  keystroke while it runs, passwords included, as with Orca on GNOME;
  any program of the user can read the shell's non-secret text over
  AT-SPI and move its focus; 802.1X profiles made with `nmcli` or before
  the fix are not checked for the domain rule; a VPN server with a
  self-signed certificate cannot be signed in to; WS-Discovery replies are
  accepted from private networks behind a router and over tap VPNs; one
  key signs every update channel; the domain password sits in the kernel
  keyring while offline, and offline sign-in lasts 30 days by default; a
  stolen device key and certificate keep renewing until the device is
  retired or re-enrolled.
- No external security review or penetration test, no service agreement
  (the support terms are placeholders) and no CIS certification (ADR-0069).
