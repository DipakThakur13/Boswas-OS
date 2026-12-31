# The Boswas OS experience

Boswas OS presents one product identity, from the boot menu to the
desktop. From the boot screen on, what the user sees is drawn by Boswas
components: the boot screen, the login screen, the desktop shell, the
window frames and the lock screen. They share one design system, **Boswas
UI** ([desktop/ui](../../desktop/ui/README.md)): the Fluent design
language (the layout, geometry, materials and motion that Windows 11
users know) with Boswas's own colours (the Platinum Lilac palette, ADR-0106), icons (Boswas
Prism) and typeface (Inter). The Boswas OS mark, in the palette's blues
with a warm dot (ADR-0047), is the Start button; brand lettering is in
Inter.

Design rule: **Boswas owns the desktop layer, Debian stays the system
layer**.

- The desktop is the package `boswas-desktop`: the compositor
  `boswas-compositor` (in place of KWin) and the shell `boswas-shell` (in
  place of Plasma's shell, screen locker and the SDDM login screen). The
  boot screen is `boswas-bootsplash` (in place of Plymouth). KDE Plasma,
  KWin, SDDM and Plymouth are not installed.
- The system applications are Boswas's own too (`boswas-apps`,
  ADR-0040): Files, Terminal, Text Editor, Calculator, Photos, Document
  Viewer, Archive Manager, Media Player, Camera, Clock, Calendar, Snipping
  Tool and Weather (ADR-0046), Boswas Docs, the guide to the system
  (ADR-0102), and Boswas AI, the window of the assistant that runs on the
  device. They,
  Control Center and the Compatibility Manager take their look from the
  Boswas Qt toolkit (ADR-0039). KDE's applications are no longer in the
  image.
- Other applications are unchanged. Firefox ESR and any Wayland
  application run as ordinary clients; a KDE application someone installs
  takes the Boswas colours (Boswas Onyx or Boswas Light) and icons from
  system-wide defaults.
  Applications that only speak X11 run through Xwayland (ADR-0034).
- Package management, the kernel, the boot chain (shim, GRUB, Secure Boot)
  and Debian's archive stay unmodified.
- What could not be changed safely is listed in
  [debian-references.md](debian-references.md).

**Status.** The native desktop is new. It is tested in the development
sandbox: unit tests, end-to-end tests of the compositor with real clients
on its headless back end, and tests of the service backends against
stand-ins of the system daemons. In round 8 the image was built with it
and booted in QEMU, drawing with pixman, through the boot screen, the
login screen and the desktop (ADR-0072); the bugs those boots found are
fixed in the tree, not yet in an image (ADR-0073). It has not yet run on
real hardware or against the real system services, and the scripted boot
test has not run
([what is verified](../architecture/verification.md)).
[Known gaps](#known-gaps) lists what it does not do.

The system applications and the settings are described under
[Boswas applications](#boswas-applications) and [Settings](#settings).
They have their tests; on the image in QEMU Calculator and Control
Center were started and Files crashed (a fault of the emulator, fixed
since), and nothing else was opened there.

## Identity

| Surface | What users see |
|---------|----------------|
| Boot menu (USB/DVD) | Boswas OS mark, Inter wordmark, "Boswas OS v3 Alpha - Live session" (default), "Install Boswas OS" |
| Boot, shutdown, restart, disk unlock | The Boswas boot screen, drawn from vector outlines at the display's size (ADR-0050): the mark, the twin arcs, is drawn arch by arch on Obsidian with a faint bloom of lilac, with no name written; a soft light then breathes behind it and a Pastel Indigo progress ring turns close under it (the redesign of ADR-0106; nothing blinks). For encrypted disks the mark glides up and the prompt slides in: "Unlock your disk", the disk's name and a text box with one dot per character, a Caps Lock hint and a line for a rejected passphrase. Normally the TPM unlocks the disk and nothing is asked (ADR-0070); when it refuses, the prompt asks for the recovery key: "Recovery key ID: 1A2B3C4D", why the TPM did not unlock the disk, and a box for the 48 digits that adds the dashes itself. Shutdown and restart show the mark, the ring and one line of text |
| Login screen | The Boswas login screen: first the clock over the background, then, after a key or a click, the people who can sign in and a password field. Another user name can be typed. A power button offers sleep, restart and shut down (the lock screen has none). If graphics cannot start, a text login takes its place |
| Desktop | The background (or the preset's wallpaper) with the desktop icons (the Trash and the files of the desktop folder), the taskbar with the Boswas mark as the Start button and the widgets button at its left end, Boswas Prism icons |
| Lock screen | First the clock, with the weather of the home place chosen in Weather in the lower left corner (ADR-0051), then, after a key or a click, the user's name and a password field; applications are neither shown nor given input, and no notifications appear |
| Control Center > System > About, `hostnamectl`, console | "Boswas OS v3 Alpha" (`/etc/os-release`: `NAME="Boswas OS"`, `ID=boswas`, `ID_LIKE=debian`); the desktop is shown as "Boswas Desktop" with its version |
| Terminal | "Welcome to Boswas OS" summary and the Boswas prompt |
| Live session | User "Boswas OS Live"; "Live session" in Control Center and the terminal |

## Live USB: use first, install only by choice

Write the ISO to a USB stick and boot from it. The default boot entry
starts the **live session**:

```
Power on -> Boswas boot menu -> Boswas boot splash -> Boswas OS desktop (signed in as "Boswas OS Live")
```

- **Nothing installs on its own.** No installer, installation wizard or
  web page opens. The desktop is usable at once: applications, settings,
  the terminal, the Compatibility Manager and Control Center.
- **Internal disks are not touched.** The live session does not mount,
  partition, format or write internal disks, and changes no EFI boot
  entries. The boot test verifies this bit for bit against an internal
  disk.
- **Live changes are temporary.** Files and settings live in RAM and are
  lost at shutdown. Boswas OS v1 does not offer persistent live storage:
  it would add a writable partition to the stick and change what the
  live system is.
- **Installing is a deliberate choice:**
  - from the desktop: Applications > **Install Boswas OS** (or Control
    Center > System > Install Boswas OS) explains the steps and offers
    **Restart to Install…**;
  - in the boot menu: choose **Install Boswas OS**.

  The installer runs as its own boot mode, because it applies the Boswas
  installation policy (full-disk encryption, administrator account, root
  locked). It writes to a disk only after its own confirmation steps.
- **Validation:**
  - automated: `tests/boot/qemu_boot_test.py`, scenario `usb` (USB stick,
    UEFI with Secure Boot, internal disk checksum) and scenario `install`
    (the installed system boots through Secure Boot);
  - manual, on real hardware: [live-usb-checklist.md](live-usb-checklist.md).

## Desktop shell

`boswas-shell` draws everything that is not an application window. The
compositor starts it over a trusted connection and restarts it if it
exits; open windows are not affected. `boswas-shell(1)` is the reference.

- **Background:** the wallpaper you or a desktop preset chose. Where
  none is set (a new account, "Reset to Boswas Default"), it is the
  system's default wallpaper, the default look's picture, in the dark or
  the light version with the scheme (ADR-0106); the lock screen and the
  sign-in screen show its dark version in both schemes, under white
  text, as the boot screen before them. Only where that picture is not
  installed does the shell draw a plain one from the palette: Obsidian
  with a soft glow of deep lilac in Onyx, Frost White with a mist of
  Platinum Lilac in Light. The
  names of the desktop's icons take their ink from the
  picture under them: dark where it is light, white with a shadow where
  it is not.
- **Desktop icons** (ADR-0060): on the primary monitor's background, the
  files and folders of your desktop folder (`~/Desktop`, or the one
  `~/.config/user-dirs.dirs` names) and the Trash; Home and This device
  can be added. They sit on a grid from the top left, column by column.
  - A click selects, Ctrl and Shift add, a drag over the background
    selects with a band; a double-click or Enter opens (folders, Home,
    This device and the Trash in Files, files with their default
    application); a drag moves icons, onto a folder into it and onto the
    Trash to the Trash; files dragged in from other programs are copied
    into the folder.
  - Keys: F2 renames in a field over the label, Delete moves to the Trash,
    Ctrl+C, Ctrl+X and Ctrl+V copy, cut and paste (Files understands the
    same clipboard), Ctrl+A selects all, Ctrl+Shift+N makes a folder, F5
    reads the folder again, the arrow keys move and typing goes to an icon
    by its name; the Menu key or Shift+F10 opens the menu.
  - A right-click on the background: **View** (large, medium or small
    icons, auto arrange, align to grid, show desktop icons), **Sort by**
    (name, size, item type, date modified), Refresh, Paste, **New** (a
    folder or a text document), Open in Terminal, Display settings,
    Personalise and All settings. On icons: Open, Open with, Cut, Copy,
    Rename, Delete and Properties (in Files).
  - A launcher (`.desktop` file) on the desktop starts only when it is
    your own file and allowed to run (Files: Properties > "Allow running
    this file as a program"); otherwise it opens as text and a notice
    says why. Pictures show a thumbnail the shell makes and keeps in
    memory.
  - Where you put icons is kept (`~/.local/state/boswas/desktop-layout.json`)
    while auto arrange is off. Settings > Personalization > Themes >
    Desktop icons holds the same choices and the system icons.
- **Taskbar:** 48 px along the bottom edge of each screen, or along the
  top edge (Settings > Personalization > Taskbar > Taskbar position).
  - In the centre, as one group: Start (the Boswas mark), Task View, and
    the pinned and running applications. A new user finds Files, Firefox
    ESR and the Software Center pinned, as Windows pins its file manager,
    browser and store (ADR-0053). A click on an application shows
    its window, starts it, or goes through its windows; the secondary
    button opens its menu (the application's own actions, then "New window
    of" or, when it is not running, Open; pin or unpin; close); the middle
    button opens another window of a running application and starts one
    that is not running. Resting the pointer on a running application
    shows its windows. A mark under the icon shows running and active
    applications.
  - **New window** (ADR-0061, ADR-0062): "New window of", the middle
    button and Super+Shift+1 to 9 run the application's own "new window"
    action: Files, Terminal, Text Editor, Photos, Document Viewer,
    Calculator and Archive Manager (`--new-window`), Firefox
    (`new-window`) and any program whose desktop entry has one. Without
    such an action the application is started again, and one that keeps a
    single window (Clock, Calendar, Media Player, Weather, Task Manager,
    Camera, Snipping Tool) brings it forward.
  - At the left end the **widgets button** (ADR-0059): the weather icon
    and the temperature while Weather has a recent forecast of your home
    place (with the condition on a wide taskbar), else a plain widgets
    mark. It opens the widgets board. When the group sits at the left,
    the button moves beside the tray.
  - At the right: tray icons, the keyboard layout when there is more than
    one, the network, volume and battery icons (one button, which opens
    quick settings), and the clock (which opens notifications and the
    calendar).
  - **Right-click menus** (ADR-0062), as on Windows; an entry appears only
    when what it opens is installed, and Settings entries open that page
    of Control Center:
    - **Start button** (also Super+X, the quick-link menu): Installed
      apps, Power options, System, Network connections, Disks (where GNOME
      Disks is installed), Terminal, Task Manager, Settings, Files (a new
      window), Search, Run, "Shut down or sign out" (Sign out, Sleep,
      Hibernate where allowed, Restart, Shut down) and Desktop.
    - **Clock:** Adjust date and time, Notification settings.
    - **Network, volume and battery button:** Network and internet
      settings, Sound settings, Open volume mixer, and Power settings
      where there is a battery.
    - **Task View button and the taskbar's background:** Task Manager,
      Taskbar settings.
    - **Keyboard layout:** Language and region, Keyboard settings.
  - **From the keyboard** (ADR-0062): Super+T puts the keyboard on the
    applications' buttons (again: the next one), Super+B on the
    notification area (the chevron of the hidden icons, else the first
    tray icon). The arrow keys and Tab move, Enter or Space press, Escape,
    any other key or a click elsewhere leaves.
  - While a program may capture the screen, a red mark sits in front of
    the tray; a click on it stops the capture.
  - Settings > Personalization > Taskbar (ADR-0049): the group can sit at
    the left edge instead (Start then opens at the left); the widgets
    button and the Task View button can go; the clock can show seconds;
    a button can show how many notifications its application has in the
    notification centre. An
    automatically hidden taskbar reserves no room: it leaves a 2 px sliver
    at its edge of the screen, comes back when the pointer reaches it or
    while a flyout, menu or preview is open, and goes 400 ms after.
  - **At the top edge** (`[taskbar] position = "top"`): Windows 11 itself
    has the taskbar at the bottom only; here it can also be at the top.
    Everything that opens from it then opens downwards and stays on the
    screen: Start, quick settings, the notification centre and calendar,
    the widgets board, the hidden icons (their chevron points down), the
    menus of its buttons and of tray icons, tool tips, window previews,
    the volume and brightness display, the banners of notifications (top
    right, the newest nearest the taskbar) and the Run dialog (top left).
    The marks of running applications and of an open flyout are at the
    top of their buttons, the desktop's icons begin under the taskbar, and
    flyouts come down from it when they open. The clipboard history and
    the emoji panel, which open from the keyboard, stay at the bottom.
    Windows keep to the room under it: a maximised or snapped window
    begins at the taskbar's lower edge, a window dragged onto the taskbar
    or up to it is maximised (the strip is the top edge), the snap layouts
    of a drag open just under it, and a window whose title bar would lie
    under the taskbar (dropped there, moved there with the arrow keys,
    restored to where it was, or there when the taskbar moved) comes down
    to the taskbar's lower edge. A minimized window flies up to it. The left and right edges are not
    offered: a taskbar that stands upright needs another layout (buttons
    under each other, a clock for a narrow column), not this one turned.
- **Start:** opens with the Super key (tap it) or its button. It is laid
  out like the Start of Windows 11 since 2025 (ADR-0053): one page that
  scrolls under the search box.
  - Search (Super+S, or the search box beside Start on the taskbar,
    ADR-0077, open Start with the search box) finds applications, pages of
    Boswas Control Center (Clipboard among them, ADR-0062), files opened
    recently by their names (under "Recent files"; they open with their
    application and are never run), offers to
    search the web with DuckDuckGo, and runs a command. It ranks
    applications by how often they were started and is local: nothing
    typed leaves the computer unless "Search DuckDuckGo for …" is chosen,
    which opens the default browser on DuckDuckGo's results. While you
    type, the results take the page's place. The taskbar shows a search
    box, a search button on small screens or by choice, or nothing
    (Personalization > Taskbar > Search).
  - **Pinned:** the first rows of pins; "Show all" shows the rest, "Show
    less" folds them again. A new user's Start begins with Firefox ESR,
    Files, the Software Center, Settings, Photos, Calendar, Weather and
    Clock, then the other Boswas applications; an application that is not
    installed is left out and Start fills up with others.
  - **Recommended:** applications installed in the last two weeks, the
    applications used most and the files opened most recently, two to a
    row; the section is gone when all three are turned off in Settings.
  - **Recent files** under Recommended, as Windows shows them: each with
    the icon of its type, its name, the folder it is in and when it was
    opened ("2 hours ago", "Yesterday"). They come from the list
    applications share (`~/.local/share/recently-used.xbel`, which GTK
    programs, Firefox and LibreOffice write, and to which Files, Text
    Editor, Document Viewer, Photos, Media Player and Archive Manager add
    what a person opens in them: `boswas_fluent.recent`, ADR-0103), the
    list Settings > Privacy & security > Activity history clears: clearing
    there empties Start too. Files and applications share the layout's rows (half of the
    places each, and what one kind leaves free); "More files" shows every
    recent file, twenty at most. A click or Enter opens a file with its
    default application, by the same rules as a desktop icon (a launcher
    is never started unless it is your own file that you allowed to run);
    the right-click menu (also the Menu key or Shift+F10) has Open, Open
    file location (Files, with the file selected) and "Remove from list",
    which Delete does too: the entry leaves the shared list, the file
    stays. Not shown: entries an application marked private, hidden files
    and anything in a hidden folder or the Trash, files that are gone, and
    anything that is not a file on this computer. The shell reads the list
    on a worker thread, with limits, and never on the lock screen or the
    login screen; with "Show recently opened files" off it does not read
    it at all, and the Boswas applications add nothing to it (one switch
    for showing and for remembering, as on Windows).
  - **All:** every application (Windows applications included, as the
    menu entries `boswas-winapp` creates), in one of three views chosen
    at the section's right: **Category** (Productivity, Creativity,
    Utilities & tools, Entertainment, Internet, System, Other, from what
    each application says it is), **Grid** (alphabetical) or **List**
    (under letter headings; a click on a letter opens an index of all
    letters to jump to). Start remembers the view.
  - Start grows with the screen: eight columns of pins where the screen
    is at least 1600 by 900 pixels (at its scale), six on smaller ones,
    and up to 85 % of the screen's height. At 1920x1080 it is 832 by 918
    pixels. Pins have 36 px icons.
  - The wheel scrolls it smoothly, a touchpad follows the fingers, and
    with reduced motion it jumps. From the keyboard, typing searches, the
    arrow keys go through the whole page and it scrolls along, Page Up,
    Page Down, Home and End scroll, and Escape closes the index, clears
    the search or closes Start. Every application on the page, and every
    application found by the search, has a right-click menu (the Menu key
    or Shift+F10 opens it for the one that has the keyboard): open, pin to
    or unpin from Start and the taskbar, Open file location (Files, at its
    desktop entry), Uninstall, which goes straight to the application
    (ADR-0102): Settings opens at Apps > Installed apps with the
    application's row brought into view and marked and the keyboard on
    its Uninstall button; nothing is removed until that is pressed and
    confirmed, and an application that cannot be uninstalled there says
    why. Then the
    application's own actions (ADR-0062); a settings page found by the
    search has Open, a command Run.
  - The user menu, whose button shows your account picture (the one
    chosen in Settings > Accounts; ADR-0062), and the power menu, with the
    folders chosen in Settings next to the power button (Settings and
    Files, which opens a new window, by default; also Documents,
    Downloads, Music, Pictures, Videos, which open in Files).
    Signing out, restarting and shutting down ask first when windows are
    open.
  - Settings > Personalization > Start: three layouts (the default, two
    rows of pins and two of recommendations; more pins, three and one;
    more recommendations, one and three), whether recently added
    applications, most used applications and recently opened files are
    recommended, and the folders.
- **Quick settings** (Super+A): Wi-Fi with the list of networks,
  Bluetooth with the list of devices, airplane mode, night light, the
  power mode, do not disturb, media controls, brightness, and volume with
  the choice of the sound output. A part whose system service is not
  running shows as not available. The night light tile is lit while the
  screens are tinted; a click turns night light on or off now, and with a
  schedule that holds until the schedule's next start or end (a change in
  Settings ends it too). Where no monitor can change its colours the tile
  is greyed and says so. The battery's percentage opens Settings > Power
  & battery (ADR-0062). Once there is a VPN profile, a VPN tile connects
  or disconnects it, and its page lists every VPN (ADR-0066).
- **Signing in to networks and pairing** (ADR-0066): when a network or a
  VPN needs a password, a one-time code or an 802.1X user name, the shell
  asks in a sign-in dialog, with "Remember my sign-in info"; an enterprise
  Wi-Fi network chosen in quick settings opens a sign-in with the method
  and the certificate check. A Bluetooth device that needs a PIN, a
  passkey or a comparison of numbers is paired in a dialog of the shell,
  and a toast says when it is connected. None of these dialogs appears
  while the session is locked.
- **Notifications** (Super+N): up to three at a time beside the taskbar
  (above one at the bottom, under one at the top),
  and the notification centre with a calendar (Delete clears the
  notification that has the keyboard focus). While do not disturb is on
  only critical notifications pop up; nothing pops up while the session
  is locked. Notifications are kept in memory until they are dismissed;
  they are not written to disk. The centre survives a restart of the shell
  (ADR-0102): when the compositor starts the shell again, the centre shows
  what it held, with the times, nothing pops up again, and the count on
  the bell and the taskbar's badges are as they were. The ids applications
  were given stay theirs, so a button still reaches its application, an
  application can still update or close what it sent, and no id is given
  out twice; a notification whose application was told that it expired
  stays without its buttons, and a click on it brings the application
  forward. Do not disturb stays on if it was on. The shell keeps this in
  `$XDG_RUNTIME_DIR/boswas/notifications.json`, which is memory (nothing
  is kept where that directory is not a tmpfs), readable by you only, at
  most 100 notifications and 1 MB, never a picture; it is gone when you
  sign out and at every restart of the computer, a notification is
  carried across at most three restarts, and the lock screen and the login
  screen never read it. Settings >
  System > Notifications (the centre's settings button opens it) holds the do
  not disturb a session starts with, a daily schedule for it, and the
  applications whose banners are off (their notifications still reach
  the centre); Accessibility > Visual effects sets how long a
  notification stays at least. The shell keeps the names of the
  applications that sent notifications in
  `~/.local/state/boswas/notification-senders.json` for that list.
- **The volume and brightness keys** show a small display of the level,
  also on the lock screen and the login screen, which show it themselves
  above the hint (ADR-0062).
- **Security options** (Ctrl+Alt+Del; ADR-0062): over the whole screen,
  Lock, Switch user (ADR-0071), Sign out, Change a password (Settings >
  Accounts > Your info), Task Manager and Cancel, and the power button at
  the bottom right. The
  arrow keys and Tab move, Escape cancels. It works even while a remote
  desktop or a virtual machine window has taken the other shortcuts.
- **Switch user** (ADR-0071): on the Ctrl+Alt+Del screen and in Start's
  user menu. The session locks at once, then a login screen for another
  person appears on another virtual terminal while the session stays
  signed in. There the people who are signed in already are marked
  "Signed in"; choosing one goes back to their session, which asks for
  their password on its own lock screen (a person never gets a second
  session). Someone else signs in to a new session. A failed switch is
  shown on the lock screen.
- **Projection** (Super+P; ADR-0062): PC screen only, Duplicate, Extend,
  Second screen only. Super+P again or the arrow keys move, Enter or a
  click takes the choice, which holds for the session on top of the
  monitors' settings. With one monitor only PC screen only and Extend can
  be chosen.
- **Dark mode for GTK programs and Firefox** (ADR-0062): the shell writes
  the colour mode and the nearest of GNOME's accent colours to GSettings
  (`org.gnome.desktop.interface` `color-scheme` and `accent-color`), where
  GTK programs and Firefox read them through the desktop portal.
- **Minimize, maximize and close in every title bar**: the programs that
  draw their own title bar (Chromium and its web apps, Firefox,
  Thunderbird, LibreOffice, Electron and GTK programs) take its buttons
  from `org.gnome.desktop.wm.preferences` `button-layout`, which Debian 13
  leaves at `appmenu:close`, a close button only (seen in Chromium on a
  Dell G15 5520). `boswas-desktop` makes `:minimize,maximize,close` the
  default (a GSettings schema override) and the shell writes it for the
  person at every start, so they match the compositor's own frames.
- **Widgets** (Super+W, or the widgets button; ADR-0059): a board from the
  left edge with cards for the weather (from Weather), the next events of
  the coming week (from Calendar), the world clocks and the next alarm
  (from Clock), the system (processor, memory, disk space, battery), what
  is playing (play, pause, next) and the newest picture in Pictures. A
  card opens its application; its menu makes it small or medium, moves
  it or removes it, and "Add widgets" brings a card back. The board
  shows only what your own applications keep: nothing is fetched from
  the internet. Its arrangement is kept in `~/.config/boswas/shell.toml`.
- **Clipboard history** (Super+V; ADR-0058): the last 25 things you copied
  (text, pictures, files), newest first. Enter or a click pastes the item
  into the window you were in (with Ctrl+Shift+V in a terminal); the
  arrow keys choose, Delete removes, Ctrl+P pins, typing searches, Escape
  closes; each card has Pin and Delete, and Clear all keeps the pinned
  ones. The history is in memory and gone when you sign out; pinned items
  stay (`~/.local/state/boswas/clipboard-pinned.json`). What a password
  manager marks as secret is never kept, nor anything copied while the
  session is locked. Settings > System > Clipboard turns the history off
  and clears it; with the history off, Super+V offers to turn it on.
- **Emoji and symbols** (Super+. or Super+;; ADR-0058): emoji by category
  with a choice of skin tone, kaomoji and symbols, a search by name and
  keyword, and the ones you used recently. Enter or a click types the
  item into the window you were in; the clipboard keeps what it held.
  Colour emoji come from Noto Color Emoji.
- **Run** (Super+R) starts a program with its arguments. There is no
  shell behind it and nothing is expanded.
- **Screen capture** (Print for the screen, Shift+Print or Super+Shift+S
  for a region): the capture screen shows the picture, the user chooses
  what to keep and confirms. The result is saved to the Screenshots
  folder under Pictures and copied to the clipboard. A notice says so: a
  click on it, or on its entry in the notification centre, opens the
  picture (in Photos), and its button "Open folder" opens the Screenshots
  folder in Files.
- **Opening files:** what the shell opens (a screenshot, the folders next
  to the power button) opens with its default application, the one
  chosen in Settings > Apps > Default apps or else the system's default
  (ADR-0054). On a new system pictures open in Photos, PDF files in
  Document Viewer, text in Text Editor, music and videos in Media Player,
  archives in Archive Manager, folders in Files, calendars in Calendar,
  and web pages in Firefox ESR. Programs that open files through the
  desktop's defaults follow the same choices.
- **Passwords for administrator actions:** when polkit needs a password
  (Control Center installing an update, for example) the shell shows the
  dialog, with a choice of administrator when several may authorise the
  action.
- **"Allow screen capture?":** when another program (a screenshot tool, a
  recorder, screen sharing in a browser) asks for pictures of the screen,
  the shell asks first. Neither answer is the default, and Enter alone
  allows nothing ([Screen capture by programs](#screen-capture-by-programs)).
- **Keyboard:** every flyout and dialog can be used without a pointer:
  Tab and Shift+Tab go through the controls, the arrow keys move to the
  nearest control in that direction, Enter or Space activates it, Escape
  closes. Super+T and Super+B reach the taskbar.
- **The look: Boswas glass** (ADR-0063), the same glass as the Boswas
  applications. Start, quick settings, the notification centre, the
  widgets board, the clipboard, emoji and projection panels and the
  security options are the window backdrop; menus, tooltips,
  notifications, the volume display, dialogs and window previews are the
  more opaque flyout glass; the taskbar has its own darker tint. Each is a
  tint over a blurred, saturated backdrop with a fine grain, a white
  hairline along the top and a soft glow under it; cards are glass, and a
  control under the pointer gets a brighter hairline. Where the
  compositor draws with OpenGL ES (a computer with a GPU) the backdrop is
  what really lies behind, windows included, blurred live; with pixman
  (virtual machines, no GPU) it is the blurred wallpaper. A tint is made
  more opaque wherever text would fall under 4.5:1. The lock screen and
  the login screen blur the wallpaper into glass behind the sign-in view.
  Transparency effects off (Settings > Personalization > Colours, or
  Accessibility > Visual effects) or the Boswas Carbon preset makes every
  surface opaque.
- **Icons that grow under the pointer** (ADR-0063): in Start, the widgets
  board and the clipboard and emoji panels the icon under the pointer, or
  with the keyboard focus, grows as in a dock and its neighbours a
  little, within its cell, so no label moves. With reduced motion they
  stay as they are.
- **Presets:** ten Boswas OS presets
  ([presets](../../desktop/presets/README.md)), chosen in Control Center >
  Personalization > Themes or with `boswas-preset`. A preset sets light or dark
  for the shell, the window frames and the Boswas applications, and the
  wallpaper; for KDE applications, where they are installed, also their
  colours. Nothing else: the Plasma themes, panel layouts and Konsole
  profiles the presets once carried are gone (ADR-0042). A new user
  starts with the Boswas Lilac look in its dark scheme, Onyx: the
  system's own look, which stands first in the list of looks and is
  what `boswas-preset reset`, or "Reset to Boswas Default" in Control
  Center, returns to.
- **Icons:** the Boswas Prism icon pack
  ([icons](../../desktop/icons/README.md)): applications, places, devices,
  file types, and the symbolic status and action icons. Since the
  redesign of ADR-0106 a coloured icon is a single object without a tile
  in four materials (lilac, brushed silver, carbon, white), softly lit
  from the top, with a thin outline and a low soft shadow; a large lilac
  face carries a wave of a second lilac. Another colour is there only
  where it says something (the red end of Task Manager's gauge, the green
  badge of "it works"). Coloured icons fill their square, so at the
  taskbar's 24 px an application's icon is about 22 px (ADR-0052). The
  pack draws every icon the Boswas applications and Settings ask for, and
  nothing under another vendor's program's name: other programs (Firefox
  ESR, LibreOffice, and whatever you install) show the icons they bring.
  What neither draws comes from Breeze's icon theme.
- **Pointer:** Boswas-Cursors
  ([cursors](../../desktop/cursors/README.md)), Boswas's own pointer
  theme: a white arrow with a dark outline, the same family for every
  shape, and a turning ring while a program is busy. It is the default of
  the compositor, of the login screen and of every program (ADR-0043).

The pins, Start's view and the widgets board are kept in
`~/.config/boswas/shell.toml`; pins you arranged yourself stay as they
are when the defaults change. How often each application was started,
when it was first seen (for "Recently added"), the applications that sent
notifications, the last commands typed into Run, the pinned clipboard
items, the recently used emoji and where you put desktop icons are in
`~/.local/state/boswas/`. None of it leaves the device. The recent files
in Start are not the shell's own record: they are read from the list
applications share, to which the shell adds nothing; the applications
add what a person opens in them, unless "Show recently opened files" is
off.

## Windows and shortcuts

The compositor draws the window frames: a 32 px title bar with the
application's icon and title and the minimise, maximise and close
buttons, a thin border, rounded corners and a shadow. The active
window's title bar shows the wallpaper under it, blurred and tinted (the
`mica` material, ADR-0063); the window picker, the window menu, the snap layouts and
Task View are glass like the shell. Applications that
draw their own frame (GTK applications, Firefox) keep it. Windows open,
close, minimise and come back with short animations, and desktops slide
when switched; `[appearance] reduced_motion` turns that off. Motion is
one family for the compositor, the shell and the applications (the
`motion` tokens, ADR-0106): what appears takes 180 ms and slows into
place, what leaves 120 ms, what travels far (to the taskbar and back, to
another desktop, Task View) 240 ms; nothing overshoots or bounces, and
no animation holds input back. Each is a function of the time since it
began and is drawn once per frame of the monitor it is on, so it takes
the same time at 60, 120 or 240 Hz. Maximising and snapping are not
animated. The border of the window that has the focus is the accent's
ink (Pastel Indigo on Onyx, a deep lilac on Light). X11
applications get the same frame and behave like every other window.
`boswas-compositor(1)` is the reference.

| Keys | Action |
|------|--------|
| Super (tap) | Open or close Start |
| Super+S | Start, typing into its search box |
| Super+X | The quick-link menu at the Start button |
| Super+A | Quick settings |
| Super+N, Super+Alt+D | Notifications and calendar |
| Super+W | Widgets |
| Super+V | Clipboard history |
| Super+. or Super+; | Emoji and symbols |
| Super+R | Run |
| Super+T, Super+B | The keyboard on the taskbar's applications (again: the next one); on the notification area |
| Super+P | Projection: PC screen only, Duplicate, Extend, Second screen only |
| Super+E, Super+I, Ctrl+Alt+T, Ctrl+Shift+Esc | Files, Settings (Control Center), Terminal and Task Manager (the programs named in `[apps]`) |
| Super+U | Settings > Accessibility |
| Super+L | Lock the session |
| Ctrl+Alt+Del | Security options: Lock, Switch user, Sign out, Change a password, Task Manager |
| Super+1 ... Super+9 | Start or switch to the taskbar application at that place; with Shift, open another window of it (its "new window" action), or start it when it is not running |
| Alt+Tab, Alt+Shift+Tab | Pick a window, most recently used first; live previews, Escape cancels |
| Super+Tab, Super+Shift+Tab | Task View: every window and the desktops |
| Alt+F4 | Close the window |
| Alt+Space | The window menu: Restore, Move, Size, Minimize, Maximize, Close |
| F11, Super+F11 | Full screen |
| Super+Up | Maximise; a snapped half goes to its upper quarter |
| Super+Down | Restore; a snapped half goes to its lower quarter; minimise a restored window |
| Super+Left, Super+Right | Snap to a half; at the edge, on to the next monitor |
| Super+Shift+Left, Super+Shift+Right | Move the window to the next monitor |
| Super+D | Show the desktop, and bring the windows back |
| Super+M, Super+Shift+M | Minimise every window; restore them |
| Super+Home | Minimise every window but the active one; again, restore them |
| Super+Shift+Up | Stretch the window to the full height of the screen, keeping its width |
| Super+Shift+Down | Put a stretched window back; otherwise as Super+Down |
| Super+Ctrl+D | New desktop |
| Super+Ctrl+Left, Super+Ctrl+Right | Previous or next desktop |
| Super+Ctrl+F4 | Close the desktop (its windows move to the neighbour) |
| Super+Space | Next keyboard layout |
| Super+Plus, Super+Minus | Start the magnifier or enlarge by its step; reduce by the step |
| Super+Esc | End the magnifier |
| Super+Ctrl+C | Colour filter on or off (when Settings > Accessibility > Colour filters allows the shortcut) |
| Super+Ctrl+O | On-screen keyboard shown or hidden (ADR-0103) |
| Super+Ctrl+Enter | Screen reader (Narrator, Orca) on or off; also on the lock and login screens and while a program has taken the other shortcuts (ADR-0068) |
| Print; Shift+Print, Super+Shift+S | Capture the screen; capture a region |
| Volume, brightness and media keys | Handled by the shell; on the lock and login screens the volume and brightness keys work and show the level |
| Ctrl+Alt+F1 ... F12 | Switch virtual terminal |

With the pointer:

- drag a title bar to move a window; drag it to the top edge to maximise,
  to a side for that half, to the outer quarter of a side for that corner.
  A preview shows where the window will go. Dragged to the middle of the
  top edge, it opens the snap layouts there; drop it on a zone. With the
  taskbar at the top, the taskbar is the top edge: dragging onto it or up
  to it maximises, and the snap layouts open just under it;
- rest the pointer on the maximise button for the snap layouts (two
  halves, a half beside two quarters, four quarters) and click a zone;
- double-click a title bar to maximise; right-click it for the window
  menu, which also sends the window to another monitor or desktop; drag a
  border or a corner to resize;
- Super+left drag moves and Super+right drag resizes from anywhere on a
  window.

After Move or Size from the window menu the arrow keys move or resize the
window (with Ctrl by single pixels) until Enter or Escape.

Settings > System > Multitasking turns snapping off (dragging to an edge
and Super+Left/Right then do nothing; Super+Up and Super+Down still
maximise, restore and minimise), turns either way to the snap layouts
off, and chooses whether the taskbar and Alt+Tab show the windows of the
current desktop or of all desktops.

On a touch screen a finger does what the pointer does on title bars,
buttons, the window picker and Task View. On a touchpad, three or four
fingers sideways go to the next or previous desktop, up opens Task View
and down shows the desktop. Drawing tablets and pens are supported with
pressure, tilt and their buttons. None of this has been tried on real
devices yet.

Shortcuts use the key's position on the Latin layout, so they work the
same while another keyboard layout is active. Super+L, Ctrl+Alt+Del and
the virtual terminal keys work even when an application (a remote
desktop, a virtual machine) has taken the other shortcuts. The middle
button on a running application's taskbar button opens another window
of it. Settings > Accessibility > Keyboard shortcuts changes the keys of
every shortcut in the table but Super+L and Ctrl+Alt+Del: press the new
combination, and if another shortcut had it, it moves (ADR-0071). Super
alone, Super+1 to 9, Alt+Tab and Ctrl+Alt+F1 to F12 stay as they are.

Desktops are created and closed as needed: a session starts with one.
Task View shows them in a strip under the windows.

## Screen capture by programs

An application cannot read the screen on its own. When a program asks the
compositor for pictures of it, the shell asks "Allow screen capture? NAME
wants to see your screen." (ADR-0037):

- "Allow" covers that program while it keeps capturing (a recording, a
  shared screen) and ends a few seconds after its last picture. The next
  request asks again.
- "Don't allow" holds for twenty seconds, so a program that retries does
  not ask again and again.
- While any program may capture, a red mark on the taskbar says which. A
  click on it stops them all.
- Nothing is captured while the session is locked.
- Sandboxed applications (Flatpak) are not offered this at all; they go
  through the desktop portal, which is the program the question then
  names.

The name in the question is the name the program runs under, and a
program can choose it. An allowed program sees everything on every
screen until it stops. Screen sharing from browsers and meetings goes
through `xdg-desktop-portal-wlr`: the shell first asks "Choose a screen
to share", with a map of the monitors and each one's name, model and
size, and the portal shares the monitor chosen; one window cannot be
shared (ADR-0066). This path has not been tested with a real portal yet.

## Lock, login and boot

- **Lock screen.** The compositor owns the lock. Super+L, Lock in Start's
  user menu, ten minutes without input, suspend and hibernate lock the
  session: every screen is blanked and input is taken away from
  applications first, then the lock screen is started. It shows the
  clock and, after a key or a click, asks for the password, which it
  checks through PAM. If the lock screen crashes, the screens stay blank
  and it is started again; nothing but a correct password unlocks. A
  video player or presentation that asks the compositor to stay awake
  holds the idle lock off while it runs. The lock screen shows no
  notifications and offers no way to restart or shut down; the volume and
  brightness keys change the level and show it (ADR-0062). It shows your
  account picture, and behind the sign-in view the wallpaper blurs into
  glass, darkened as far as white text needs (ADR-0063). An expired
  password of a work or school account is changed there first, the new
  one typed twice (ADR-0065).
  - **Weather** (ADR-0051): under the clock, in the lower left corner, a
    card with the weather of the home place chosen in Weather (or the
    first place): the condition and the temperature, today's high and
    low, how warm it feels and the next four hours. It is on the monitor
    that shows the clock and the hint, not in the sign-in view, not on the
    other monitors and not on the login screen. The lock screen itself
    never uses the network: it reads a summary that Weather keeps in
    `~/.local/state/boswas/weather.json`, written by Weather while it is
    open and every half hour by a user timer, also while it is closed. A
    summary more than three hours old is not shown; after an hour the
    card says when it was fetched. Without a place in Weather there is no
    card and nothing is fetched. Settings > Privacy & security > Lock
    screen > "Show weather on the lock screen" turns it off
    (`[lock] show_weather`).
  - An administrator sets the timeout in `/etc/boswas/compositor.toml`. A
    user may shorten it, not lengthen or disable it.
  - `loginctl lock-session` locks the session while the shell runs;
    scripts can also use `boswas-compositor --send lock`.
  - The screens turn off after five minutes without input (`[power]
    screen_off_seconds`) and back on with any input. That is separate
    from the lock.
- **Login screen.** greetd runs the Boswas login screen on the first
  virtual terminal: the clock, then the people who can sign in (regular
  accounts with a login shell), with the pictures AccountsService keeps
  for them, and the password. **Other user** takes another name:
  `name@domain`, `DOMAIN\name` or `.\name`; on a device joined to a work
  or school domain the line under the fields says which domain, and the
  domain's people who signed in before are listed after the local
  accounts. An expired domain password is changed there, the new one
  typed twice, before signing in (ADR-0065). The volume and brightness
  keys and Super+Ctrl+Enter (the screen reader, ADR-0068) work there.
  After a successful login it starts `boswas-session`. The live session
  signs in automatically.
- **When the desktop cannot start.** A boot always ends at a way to sign
  in (ADR-0044). If the login screen cannot be shown (no usable graphics
  device, a login screen that keeps failing), greetd's text login appears
  with a line that says so; signing in there opens a shell with a note on
  how to start the desktop (`boswas-session`) and where its messages are
  (`journalctl -b -t boswas-session`; the login screen's are under
  `boswas-greeter`). If greetd itself fails, the ordinary text
  login of the first console is started.
- **Boot screen.** `boswas-bootsplash` shows the mark and a progress ring
  from the initramfs to the login screen, the passphrase prompt of an
  encrypted disk, and the shutdown and restart screens. Everything is
  drawn from vector outlines at the display's exact size and moves at its
  refresh rate (ADR-0050; a frame per refresh, 120 on a display of
  120 Hz, and the motion depends on the time, not on the number of
  frames): at the start the mark is drawn (the back arch from its left
  foot to its right, then the front arch), a soft light comes up behind
  it and breathes slowly while the system starts, and the ring fades in
  under it (the redesign of ADR-0106: Obsidian, the twin arcs, Pastel
  Indigo; nothing blinks); the ring fills with the boot's progress when the
  boot reports one; for a passphrase the mark glides up and the prompt
  slides in; at the end the screen fades. On a device whose TPM unlocks
  the disk (ADR-0070) there is no prompt; when the TPM refuses (a
  firmware or Secure Boot change, the disk in another computer) the
  prompt asks for the 48-digit recovery key and shows its ID, so that the
  IT department can find it; after such a start the desktop says so, and
  Settings > Privacy & security > Device encryption seals the TPM again. Escape switches between the
  boot screen and the text console. `nosplash` on the kernel command line
  turns it off, `boswas.splash=static` keeps it without motion
  ([packages/boswas-bootsplash](../../packages/boswas-bootsplash/README.md)).

## Settings

Settings live in **Boswas Control Center** (Super+I), laid out like the
Settings of Windows 11 (ADR-0049): eleven categories in the pane, their
pages as cards, and on each page sections with switches, lists and
sliders that apply at once (ADR-0041). The search box above the
categories finds categories, pages, sections and single settings and
jumps to them. [control-center.md](control-center.md) describes every
page.

| Category | What it holds |
|----------|---------------|
| Home | The device (name, with Rename; maker and model), the account, the network, Boswas Update, Onyx (the dark scheme) and night light as switches, Bluetooth devices, the background and theme, storage |
| System | Display (monitors arranged by dragging; resolution, refresh rate, the fastest by default; variable refresh rate; scale, with the one recommended for the monitor marked; orientation; on or off; brightness; night light; Older apps: X11 apps sharp, or enlarged as before), Sound, Notifications (do not disturb and its schedule, banners per application), Power & battery (brightness, the time until the screens turn off), Storage (cleanup recommendations: temporary files, the Trash, old downloads), Multitasking, Troubleshoot (internet, sound, Bluetooth, display), Recovery (restart into the firmware settings or the boot menu), Clipboard (the clipboard history on or off, Clear clipboard data), About (rename the device); in a live session Install Boswas OS. A display change that could leave you without a picture asks "Keep these display settings?" and goes back after fifteen seconds |
| Bluetooth & devices | Bluetooth (add, pair with a PIN or passkey, connect, remove, battery), Printers & scanners (add a printer found on the network or USB, driverless or with a driver; the queue; your default printer; a test page; the scanners and Scanner), Security keys & smart cards (readers, tokens, a maker's module), Cameras, Mouse, Touchpad, Keyboard (layouts and repeat; Num Lock at sign-in, which the compositor applies at the start of the session and when it changes, ADR-0062; Input methods: the switch that starts and stops fcitx5, the person's list with add, remove and order, the key that switches, and what an input method can read, ADR-0103), USB (the devices connected; a drive opens in Files or is ejected), Hardware & Drivers |
| Network & internet | Wi-Fi (networks, passphrase, forget, enterprise 802.1X sign-in), Ethernet (automatic or manual IP address, DNS servers, metered connection, 802.1X, the adapter's properties), VPN (OpenConnect, L2TP/IPsec, Cisco IPsec and OpenVPN typed in; WireGuard and OpenVPN files; connect, disconnect, edit, remove), Airplane mode, Proxy (your own proxy: off, manual with HTTP, HTTPS, SOCKS and the hosts reached directly, or an automatic configuration; no password is kept; the session's proxy from elsewhere is shown), Advanced network settings (adapters on and off, data used, connection details) |
| Personalization | Background, Colours (Onyx or Light; the accent colour, lilac by default, one of ten hues; transparency), Themes (the eleven presets, Boswas Lilac first: light or dark, the wallpaper and the colours of KDE applications, `boswas-preset apply <id>` does the same; desktop icons), Start (layout, recommendations, recently opened files, folders), Taskbar (widgets, Task View, alignment, position at the bottom or the top, hiding, badges, seconds), Fonts (install and remove fonts for your account) |
| Apps | Installed apps (uninstall each the way it was installed), the Software Center, Web apps (websites as applications of their own, with Chromium), Default apps, Startup, Optional features (codecs, printing, fonts, Firefox in your languages, ...), Windows Compatibility, Android |
| Accounts | Your account (picture, name, password), other users, adding and removing users (changes to other accounts ask for an administrator's password); Access work or school (join a domain: Active Directory, Samba AD, Microsoft Entra Domain Services, FreeIPA; who may sign in; disconnect) |
| Time & language | Date and time, time zone; system language and regional format |
| Accessibility | Text size, Visual effects (scroll bars, how long notifications stay, transparency, animations), Mouse pointer (size), Magnifier, Colour filters, Contrast themes (Lagoon, Dune, Dusk, Starlight), Narrator (the screen reader: on or off, at sign-in, the shortcut, its settings), Keyboard (sticky keys, filter keys, the on-screen keyboard, ADR-0103), Keyboard shortcuts (every shortcut of the desktop, changed by pressing the new keys) |
| Privacy & security | Boswas Security Center, Device encryption (TPM unlock, the recovery key's ID and where it is backed up, Seal again, Back up recovery key, Replace recovery key), Lock screen (the timeout ends at the limit the organisation set, which the page shows; the weather on the lock screen), App permissions of sandboxed applications, Activity history (clears the shared list of recent files, which empties the recent files in Start, and the recent lists of Text Editor, Document Viewer, Media Player and Archive Manager), Diagnostics & feedback |
| Boswas Update | Automatic updates, pending updates, checking and installing; Pause updates for one to five weeks (they resume by themselves on the day shown) and Resume updates; Update history; Advanced options (read-only) |

Wi-Fi, Bluetooth, airplane mode, night light, the power mode, do not
disturb, brightness and volume are also in quick settings (Super+A).
Per-application volumes: `pavucontrol-qt`.

Display, input, the look, the taskbar, Start, multitasking,
notifications, accessibility, the desktop icons, the clipboard history
and the timeouts are the compositor's settings: Control Center writes
the user's file, `~/.config/boswas/compositor.toml` (the colour mode and
the background go to `appearance.toml`, which presets replace), and asks
the compositor to load it again. The file can also be edited by hand;
`boswas-compositor(1)` lists every key, `boswas-compositor --send
reload-config` applies it and `--send outputs` lists the monitors with
their names and modes.
System-wide values and the policy are in `/etc/boswas/compositor.toml`,
which Settings never writes. Do not disturb, the magnifier and the colour
filter work like night light: the setting is what a session starts with,
and quick settings, the notification centre or their keys switch them in
between.

Example, a user's `~/.config/boswas/compositor.toml`:

```toml
[keyboard]
layout = "us,in"

[touchpad]
natural_scroll = true

[outputs.HDMI-A-1]
scale = 1.5
position = [1920, 0]

[lock]
idle_seconds = 300

[taskbar]
alignment = "left"

[accessibility]
text_scale = 150
```

Super+Space goes to the next keyboard layout. A file that does not
parse, or that contains an unknown key, is reported in the log and
ignored as a whole; the other files stay in use. When Control Center
changes a setting it rewrites the file and keeps every documented key.
What it cannot keep (comments, a key the compositor does not know) is not
dropped silently: the previous file is saved as `compositor.toml.bak`
first, and Control Center says so.

Not in Settings: drawing tablets, an automatic suspend time, a proxy for
system services and the package manager (an administrator sets it),
notifications on the lock screen. The full list is in
[control-center.md](control-center.md#left-out).

## Known gaps

The native desktop does not have, or has not shown yet:

- **A run on real hardware or against the real system services.** See
  [what is verified](../architecture/verification.md). In particular the
  password dialog for administrator actions has only run against a
  stand-in for polkit.
- **Live blur everywhere.** The shell's glass shows the windows behind it
  only where the compositor draws with OpenGL ES; with pixman (virtual
  machines, computers without a GPU) it is the blurred wallpaper. The
  applications' glass is always a blurred copy of the desktop background:
  the toolkit does not ask for live blur yet (ADR-0063).
- **X11 applications that ignore scaling.** Since ADR-0071 X11
  applications draw at the screen's own resolution and are sharp; the few
  that ignore every hint (xclock, xeyes) come out small, and Settings >
  System > Display > Older apps enlarges all X11 applications again, soft.
  They can also observe each other, as on any X server; they cannot
  observe Wayland applications.
- **Tested screen sharing.** The portal for it is installed and asks
  which monitor to share (ADR-0066); it has not been run, and one window
  cannot be shared with the portal back end of Debian 13.
- **Network sign-in, VPNs and pairing against the real services.** The
  shell asks for Wi-Fi, 802.1X and VPN secrets and pairs Bluetooth devices
  that need a PIN or passkey (ADR-0066), so far only against stand-ins of
  NetworkManager and BlueZ. OpenConnect servers that want a web sign-in
  cannot be signed in to.
- **Microsoft 365's desktop applications, Outlook, Teams' desktop client
  and Acrobat:** LibreOffice, Thunderbird and web apps stand in
  (ADR-0067); printing, scanning and signing tokens have not met real
  devices.
- **Entra ID sign-in on the device** other than through Microsoft Entra
  Domain Services (no MFA or Conditional Access at sign-in), and
  zero-touch enrolment (ADR-0065).
- **What the system applications leave out** next to the KDE applications
  they replace, for example spell checking in Text Editor and, in Document
  Viewer, drawing on a page, filling in forms and selecting text across
  pages (ADR-0040 has the list; split terminal panes and syntax
  highlighting exist since ADR-0102, highlights and notes in PDF files
  since ADR-0103).
- **Input methods beyond m17n's tables.** The image has fcitx5 with
  m17n's tables (ADR-0103: Hindi and the other Indian languages and some
  forty more, turned on in Settings > Bluetooth & devices > Keyboard). The
  engines for Chinese, Japanese and Korean are not on the image and
  neither are fonts for those scripts (`fcitx5-chinese-addons`,
  `fcitx5-mozc`, `fcitx5-hangul`, `fonts-noto-cjk` from the Software
  Center; Settings lists an engine once it is installed). X11 programs
  (Windows programs under Wine among them) do not get the input method,
  nor do the shell's own text fields (Start's search, Run, renaming an
  icon). The key that switches is fcitx5's Ctrl+Space and cannot be
  changed in Settings. Tested on the headless compositor with fcitx5
  5.1.7 and Qt 6.8.3 text fields only; GTK programs, Firefox,
  Thunderbird, LibreOffice and Chromium reach it by their sources, which
  nobody has tried, and nothing of it has run from an image.
- **The on-screen keyboard's limits.** The shell's on-screen keyboard
  (ADR-0103) does not open by itself when a text field of a program is
  touched (only programs that speak text-input would be seen), it does
  not move a floating window out from under it, and it is on the primary
  monitor only. On the lock screen and the login screen (ADR-0104) it is
  shown by a touch or by its button, not by Super+Ctrl+O, and Settings
  has no switch for the login screen (its compositor file has). The
  boot screen's prompt for an encrypted disk's passphrase has no
  on-screen keyboard: a device without a keyboard needs a disk that
  unlocks by its TPM. On a touch screen one finger works the shell as
  the pointer does; there are no gestures of several fingers on it.
  Tested on the headless compositor with injected pointer and touch
  events; no finger has touched it on a real touch screen, and no real
  password was checked through it (the lock screen's check is PAM's,
  which the tests cannot answer; the login screen's daemon was a
  stand-in).
- **HDR** (the compositor reports what a monitor offers and shows SDR),
  and a fast path for monitors on a second graphics device, which get a
  copy of every frame through memory (ADR-0071); NVIDIA's own driver is
  not on the image and has not been tried.
- **A PIN with the TPM** for the encrypted disk, and encryption of other
  disks than the system disk (ADR-0070).
- **The screen reader on real hardware**, speech on the login screen,
  braille, and contrast themes in GTK programs and Firefox. See
  [Accessibility](#accessibility).
- **Per-preset accents in the shell.** The taskbar, Start and the lock
  screen follow a preset's light or dark variant, not its accent colour;
  the accent is chosen in Settings, from ten hues of the palette (lilac is
  the default).
- **Recent files from every application, and a search in files.** Start
  lists what applications add to the shared list of recently used files.
  The Boswas applications that open a person's files add to it (ADR-0103),
  and Files adds what it opens with another program; a program that
  neither does so itself nor was started from Files leaves no entry, and
  which other programs of the image write the list has not been checked
  on a running system. Start finds recent files by name and does not
  search inside files or through folders.
- **A taskbar at the left or right edge** (it can be at the bottom or the
  top; an upright taskbar needs a layout of its own), a taskbar at
  another edge on one monitor than on the others, desktop icons on other
  monitors and dragged into other programs, and online feeds on the
  widgets board. The taskbar at the top has run on the headless
  compositor only: not on a real screen, with a real pointer, a touch
  screen or several monitors.
- **Super+K** (Cast to a wireless display; ADR-0071 says what it would
  take).
- **Switch user on real hardware:** it ran on the headless compositor up
  to the lock screen only; the second login screen on a real virtual
  terminal has not been tried.

## Boswas applications

The system applications are one package, `boswas-apps` (ADR-0040). Each
follows its Windows 11 counterpart in layout and shortcuts, in dark and
light, and each has a manual page (`man boswas-files`, and so on).

| Application | What it is |
|-------------|------------|
| **Files** | The file manager: tabs, an address bar that turns into a path box (Ctrl+L), a navigation pane with Home, your folders, pinned folders, the volumes of the computer and the Trash; Details, List, Tiles and Icons layouts with picture thumbnails. Copying, moving and deleting run in the background with progress and a cancel button, ask when a name is taken, and can be undone. Delete moves to the Trash. A selection can be compressed to a ZIP archive, and ZIP and TAR archives extracted. A program or script is never started by opening it without a question |
| **Terminal** | The command line with tabs and profiles (Ctrl+Shift+T, Ctrl+Tab), panes (ADR-0102: Alt+Shift+Plus puts a terminal of its own to the right of the one you are in, Alt+Shift+Minus below it, with its profile, folder and text size; Alt with an arrow key goes from pane to pane, Alt+Shift with an arrow key or a drag of the line resizes, Ctrl+Shift+W closes the pane; in a tab with one pane these keys reach the program as before), scrollback with search (Ctrl+Shift+F), copy and paste (Ctrl+Shift+C and V; a paste of several lines, or of more than about 5,000 characters, asks first), links that open with Ctrl+click, and colour schemes that follow the desktop. Editors, pagers and terminal multiplexers work as in an xterm |
| **Text Editor** | Plain text with tabs: the encoding and the line endings of a file are kept, find and replace with regular expressions, go to line, word wrap, zoom, printing. It restores the last session, unsaved text included. Programs and configuration files are coloured by their language (ADR-0102): twenty languages, known from the file's name or a first line that starts with `#!` and shown in the status bar, whose menu chooses another or plain text; the colours are the theme's (4.5:1 against the page, 7:1 in the contrast themes), nothing of them is saved, copied or printed, a text of more than two million characters is shown without them, and View > Syntax highlighting turns them off |
| **Calculator** | Standard, scientific and programmer modes, date calculation and twelve unit converters, with memory and history. Arithmetic is exact: 0.1 + 0.2 is 0.3 |
| **Photos** | A viewer (zoom, filmstrip, rotate, delete with undo, print, set as background), a gallery by month, a slideshow, and an editor: crop, straighten, ten adjustments, looks, pen and highlighter. "Save as copy" is the default |
| **Document Viewer** | A PDF reader: tabs, thumbnails and outline, search, text selection and copy, continuous or page-wise view, presentation mode, printing. Highlights in four colours and notes (ADR-0103): select text and choose Highlight (Ctrl+Alt+H), add a note to it or a note of its own (Ctrl+Alt+M); the side pane lists every highlight and note of the document, those of other programs too, with the page, the colour in a word, the marked text, the note, and who wrote it when. They are standard PDF annotations, which other readers show. Nothing is written until Save (Ctrl+S), which asks the first time and names what it writes, or Save a copy (Ctrl+Shift+S); a tab with unsaved highlights has a dot and asks before it closes; Ctrl+Z and Ctrl+Y undo and redo. A signed document is only saved as a copy, and a protected one that does not allow annotating is not changed. Word, Excel, PowerPoint and OpenDocument files it is asked to open go to LibreOffice, read-only until Edit Document (ADR-0067) |
| **Scanner** | Like Windows Scan: the scanner (network and USB, driverless or with a SANE driver), flatbed or feeder, colour mode, resolution, a preview, several pages; saved as PNG, JPEG or a PDF of several pages (ADR-0067) |
| **Archive Manager** | Opens an archive like a folder; extracts, adds, deletes, tests, creates. ZIP and TAR (also compressed); 7z and RAR when the `7zip` package is installed |
| **Media Player** | Music and video: a library from the tags of your files, a play queue, playlists, a mini player, subtitle and audio tracks, and an MPRIS interface for the media keys and the shell's media controls |
| **Camera** | Photos and videos from a camera of the computer, with a timer, to Pictures/Camera Roll and Videos/Camera Roll |
| **Clock** | Alarms, timers, a stopwatch, a world clock and focus sessions |
| **Calendar** | A calendar kept on this computer: month, week and day views, repeating events, reminders, several calendars, import and export of `.ics` files. It has no accounts and does not synchronise |
| **Snipping Tool** | Screenshots of an area or the whole screen, now or after a delay, through the desktop's capture screen (the same one Print opens). The picture opens in an editor with a pen, a highlighter, arrows, rectangles, text, an eraser and crop, with undo; copy it, save it as PNG or JPEG or open it in Photos. It also marks up pictures you open or paste |
| **Weather** | The places you add (it never uses your location): current conditions, the next 24 hours, details (wind, humidity, pressure, UV index, visibility, precipitation, sunrise and sunset) and 10 days, in the units you choose. It refreshes while open and shows the last forecast when there is no network. The home place's weather is also on the lock screen, fetched every half hour, also while Weather is closed (Settings > Privacy & security > Lock screen turns it off). Data from Open-Meteo |
| **Boswas Docs** | The guide to Boswas OS, on the device (ADR-0102): how to use the desktop, the taskbar and Start, windows and desktops, each application, Settings, software and updates, security and privacy, AI agents, troubleshooting, and a chapter that lists what Boswas OS does not do yet. The chapters are in the pane, by group; the search box searches the whole guide as you type; a link in an article shows another place of the guide, opens the page of Settings it names or starts the application it names, and nothing else. It needs no network and keeps nothing of what was read or searched. **F1 in a Boswas application opens the chapter about that application** (in Terminal F1 belongs to the program inside). `boswas-docs --print TOPIC` prints a chapter as text, on a console too |
| **Boswas AI** | A window for the assistant that runs on this computer, the one `boswas ai chat` runs in a terminal (ADR-0099): a language model served on this computer by llama.cpp answers, and nothing typed or read leaves the computer. It looks and works as the chat assistants people know (ADR-0105): the chats of the window on the left, the person's messages as bubbles, the answers laid out without a box, a message box that grows with its text. A slim bar is always there: the model (not set up, starting, running, with its name, stopped, failed, offline) and what AI agents may do on this device; each opens to its details, with the end of the choice if it has one and the way to Settings > Privacy & security > AI agents, where the access is changed and the window never changes it, and what is wrong opens by itself. **A command in an answer has Run**: it runs in a small terminal right below, where the person can type (a password, a yes), and so does each step of the setup, so that no Terminal has to be opened. Only the person's press runs a command; one with a notice is asked about first, one with characters that cannot be seen is not offered, and what it printed goes to the model only when the person puts it into a message. The window uses a model server that already runs (`boswas ai serve`) and otherwise starts one as `boswas ai chat` does, and ends the one it started when it closes. Answers appear as they are written; nothing in them is a link and nothing is loaded. **Every tool the model calls has a receipt in the conversation**, before it runs and after: the call, and what came of it in the connector's own words (done, failed with the program's message, refused with the reason, stopped, ran to its end, still runs), never the model's claim. A change to the system waits in its receipt for Allow or Don't allow, each time, and then for the administrator's password in the desktop's own dialog; nothing can be allowed in advance. Stop (Escape) ends the request to the model and the tool that runs. Two more pages list every tool with whether the assistant is offered it now, and show exactly what is sent to the model. Chats are kept in memory only and are gone when the window closes |
| **Task Manager** | Ctrl+Shift+Esc. What is running, by application, with CPU, memory and disk use, and "End task"; performance graphs for the processor, memory, disks, network, graphics and battery; start-up applications (switch them off or on); the signed-in users; every process in detail; services |
| **Boswas Control Center** | Settings, laid out like the Settings of Windows 11: eleven categories from Home to Boswas Update, each page with its settings, the device's state and its actions (see [Settings](#settings)), and the three centres below. It is the application Super+I opens ([control-center.md](control-center.md)) |
| **Boswas Security Center** | Control Center's Privacy & security > Boswas Security Center: AppArmor, Windows-app sandbox, firewall, Secure Boot, disk encryption, screen lock, automatic security updates, device agent, device policy. Each item is Secure, Warning, Attention, Error or Not available, shown with an icon and text, never colour alone |
| **Boswas Software Center** | Control Center's Apps > Software Center: Boswas, Windows and native applications, searchable; Debian packages from the signed repositories, Flatpak applications and AppImages. Apps > Installed apps removes an application the way it was installed |
| **Boswas Update Center** | Control Center's Boswas Update: automatic security updates (read-only), pending updates, checking for and installing updates, the update history |
| **Boswas Compatibility Manager** | Windows applications (64-bit and 32-bit) in isolated sandboxes. In Files, a Windows program or installer package has "Install with Boswas Compatibility Manager" under "Open with"; opening the file still means "Run with Boswas" |
| **About Boswas OS** | Control Center's System > About: version, architecture, kernel, CPU, memory, storage, desktop (Boswas Desktop and its version), security, Windows compatibility, device agent, live or installed; the device name, with Rename. Technical details include the package base |

**The look: Boswas glass** (ADR-0057). Behind every window of these
applications, Control Center and the Compatibility Manager the desktop
background shows through, blurred and tinted, as Mica does on Windows
(the shell's own glass is described under [Desktop
shell](#desktop-shell));
the navigation pane and the cards are glass on it, and menus, lists,
tool tips and dialogs are frosted glass. The tint grows where a busy or
bright picture would make text hard to read, so text keeps the contrast
of the opaque look. The picture is your wallpaper (or the default
background) as a window of that size centred on the screen would cover
it: it does not move with the window, and windows behind it do not show
through. Under the pointer, rows turn a lighter grey. In Control Center's
lists of applications (Installed apps, the Software Center, Optional
features, Startup, App permissions, Default apps) the icon under the
pointer, or of the row with the keyboard focus, grows as in a dock, and
its neighbours a little; with reduced motion it grows at once. Glass is
off, and every surface opaque, with Transparency effects off (Settings >
Personalization > Colours, or Accessibility > Visual effects) and with
the high-contrast preset Boswas Carbon.

**New window:** Files, Terminal, Text Editor, Photos, Document Viewer,
Calculator and Archive Manager open another window from the "New Window"
entry of their menu in Start, and from "New window of" in the taskbar's
menu, the middle button and Super+Shift+1 to 9 (`--new-window`).

Alarms, timers and calendar reminders are shown as notifications even
while Clock and Calendar are closed: a small service, `boswas-reminders`,
starts with the session for that.

All of them run as you and refuse to run as administrator. What they
leave out next to the KDE applications they replace, and what has not
been tried yet (none has run on the desktop; the Camera has never seen a
camera), is in ADR-0040 and in
[what is verified](../architecture/verification.md).

**Office, mail and the web** (ADR-0067), Debian's programs beside the
Boswas applications: LibreOffice Writer, Calc, Impress and Draw, which
save in the Word, Excel and PowerPoint formats by default and open those
files by default; Thunderbird for mail and calendars (Microsoft 365 and
Exchange Online through IMAP with OAuth2), which opens `mailto:` links;
Firefox ESR, which uses smart cards and signing tokens through p11-kit;
and Chromium, which runs the web apps of Settings > Apps > Web apps.
Start pins Writer, Calc, Impress and Thunderbird after the browser,
Files, the Software Center and Settings. None of these has run on the
Boswas desktop yet.

## Terminal

Boswas Terminal starts bash with `/usr/share/boswas/terminal/bashrc`.

- **Your settings stay:** it runs your `~/.bashrc` first.
- **Welcome:** `boswas-welcome` shows the version, kernel, architecture,
  session (live or installed), AppArmor state and device agent state.
- **Prompt:** user and host in bold lilac (the terminal's magenta, which the
  Boswas colour scheme draws as lilac: ADR-0106), the directory in faint
  text, and a failed command's exit code in brackets, in yellow (the
  terminal's own colours, so they suit a dark or a light scheme).
- **Quiet option:** `touch ~/.config/boswas/no-welcome` turns the welcome
  off.

## Accessibility

- **Applications:** keyboard navigation and screen-reader support inside
  applications come from Qt and GTK, as before.
  - Boswas applications set accessible names.
  - They support full keyboard use (sidebar arrows, Tab order) and the
    shortcuts of their Windows counterparts; each manual page lists them.
    Ctrl+F searches in Files, Text Editor, Document Viewer, Photos, Media
    Player, Archive Manager, Calendar, Task Manager, Weather and Control
    Center (Terminal: Ctrl+Shift+F). F5 refreshes in Files, Photos'
    gallery, Media Player, Archive Manager, Task Manager, Weather and
    Control Center; in Text Editor it inserts the time and date, in
    Document Viewer it starts a presentation, in Photos' viewer a
    slideshow, in Camera it tries the camera again, Calculator uses it as
    the Windows calculator does (gradians in the scientific mode,
    hexadecimal in the programmer mode), and Terminal passes it to the
    program inside. Clock and Snipping Tool have neither key, and
    Calculator has no search. F1 opens Boswas Docs at the chapter about
    the application, in every Boswas application, Control Center, the
    Boswas Store and the Compatibility Manager; a widget that uses F1
    itself (Terminal's, for the program inside) keeps it (ADR-0102).
  - They show status as icon plus text.
- **The shell:** every flyout and dialog, the lock screen and the login
  screen can be used from the keyboard, and so can the window picker,
  Task View and the window menu of the compositor.
- **Screen reader (Narrator)** (ADR-0068): Orca is in the image.
  Super+Ctrl+Enter starts and stops it, on the desktop, the lock screen
  and the login screen; Settings > Accessibility > Narrator starts it at
  sign-in and opens its own settings (voice, speed, pitch, what it reads
  while typing). The shell's surfaces (the taskbar, Start, quick settings,
  the notification centre, menus, dialogs, the lock and login screens)
  are an accessibility tree for it, with names, roles, states and the
  keyboard focus, and passwords as bullets only; toasts and the volume
  display are read as they appear, and so is what the window switcher,
  Task View and the window menu select. Orca's own keys (Insert, or Caps
  Lock in the laptop layout) reach it through the compositor, which gives
  the keyboard to no other program. Braille needs `brltty` from the
  Software Center. On buttons that show a password or agree to something
  (Allow, Pair, Share, Authenticate, Show password), Orca's own "click"
  only moves the keyboard there: press Tab to reach the button and Enter
  to press it, so that no other program can press it through the
  accessibility interface (the security review of round 8). Keyboard
  shortcuts can be changed in Settings > Accessibility > Keyboard
  shortcuts (ADR-0071).
- **High contrast:** **Contrast themes** (Settings > Accessibility >
  Contrast themes; ADR-0068), like Windows': Lagoon, Dune (light), Dusk
  and Starlight, every text at least 7:1 against its background, outlines
  and focus drawn in the text colour, glass off; the shell, the window
  frames, the compositor's own surfaces and the Boswas Qt applications
  follow them (not yet GTK programs and Firefox). Boswas Carbon remains
  the high-contrast preset for applications (WCAG AAA body text); it also
  turns glass off, in the applications, the shell and the compositor's
  own surfaces (ADR-0063). Otherwise the shell uses the Onyx or the
  Light scheme of Platinum Lilac, whose text meets WCAG AA.
- **Contrast:** the Boswas colour schemes and every preset keep body text at
  4.5:1 or more; the tests check it. The accent is a light fill with dark
  text on it in both schemes (Carbon Black on Pastel Indigo, 8.4:1); a
  line, a mark or a link in the accent's hue is a deeper shade on Light
  (ADR-0106). Each of the ten accent colours is moved, where needed, so
  that text keeps 4.5:1, in the shell and in the Qt applications alike.

Settings > Accessibility (ADR-0049) holds the rest; each setting is a key
of the compositor's configuration:

- **Text size:** 100 to 225 % (`[accessibility] text_scale`). The shell's
  text, the title bars (as far as their 32 px height allows, about
  180 %) and the text of every Qt application grow; nothing else does.
- **Scaling:** each monitor starts at the scale recommended for its size
  and resolution, as on Windows (ADR-0055): a 13.3- or 14-inch 1920x1080
  laptop panel at 150 %, a 15.6-inch one at 125 %, a 24-inch 1920x1080
  monitor at 100 %, a 27-inch 3840x2160 one at 150 %; never so large that
  less than 1024 by 720 pixels of room are left, and 100 % in a virtual
  machine and where the monitor does not report a believable size. 1.0 to
  2.0 in steps of 0.25 can be chosen for all screens (`[output] scale`) or
  per monitor (`[outputs.NAME] scale`) in Settings > System > Display,
  which marks the recommended scale; choosing it again leaves the monitor
  automatic.
- **Always show scroll bars** in the Qt applications
  (`[accessibility] always_show_scrollbars`), and how long a notification
  stays at least, 5 seconds to 5 minutes (`[notifications]
  toast_seconds`).
- **Magnifier:** Super+Plus starts it and enlarges by its step,
  Super+Minus reduces, Super+Esc ends it; 100 to 1600 %. The view follows
  the pointer. It works with either renderer (`[magnifier]`).
- **Colour filters:** greyscale, inverted, greyscale inverted, and
  corrections for deuteranopia, protanopia and tritanopia; Super+Ctrl+C
  switches the filter where Settings allows it (`[color_filter]`). They
  work with either renderer: with pixman (no GPU) every pixel is filtered
  on the processor (ADR-0068). Screenshots show the picture without the
  filter or the magnifier.
- **Sticky keys:** Shift, Ctrl, Alt and AltGr pressed and released on
  their own stay down for the next key; pressed twice, they stay down
  until pressed again. Super is not sticky, so that tapping it still
  opens Start; Windows treats it differently. **Filter keys:** slow keys
  (a key counts only after it was held for a set time) and bounce keys (a
  key pressed again soon after its release is ignored) (`[keyboard]`).
- **On-screen keyboard:** a keyboard of the shell along the bottom of
  the screen, typed on with the pointer or with fingers (Accessibility >
  Keyboard, `[accessibility] on_screen_keyboard`; Super+Ctrl+O; the
  taskbar's keyboard button, `[taskbar] keyboard_button`). Its keys are
  those of a real keyboard and show what the session's keymap types with
  them, for Shift and AltGr; Fn shows the function keys. Shift, Ctrl,
  Alt, AltGr and Super are held for the next key by one tap and kept by
  two; Super tapped twice opens Start. The keys take the way of a real
  key in the compositor, so shortcuts and the input method work with it.
  Maximised windows end above it and a taskbar at the bottom stands on
  it. It keeps nothing that is typed, and the desktop's keyboard is
  never on a locked screen (ADR-0103). **The lock screen and the login
  screen have the same keyboard, drawn by themselves** under the sign-in
  view (ADR-0104): a finger on the clock or on a field brings it, the
  button at the lower right of the sign-in view shows and hides it, and
  it comes by itself for someone who uses the on-screen keyboard. There
  it types inside the program that shows the screen, never through the
  compositor; the keys of a password do not show that they are pressed;
  only Backspace, Delete and the arrows repeat.
- **Pointer size:** 16 to 96 (`[pointer] cursor_size`), also under
  Accessibility > Mouse pointer. The compositor's pointer changes at once.
  X11 programs and programs that draw their own pointer read the size
  when they start: the session sets it from the setting at sign-in, and
  a change reaches what the user manager and D-Bus start afterwards, and
  at once the programs started from Start or the taskbar (ADR-0062);
  programs already open keep their size.
- **Motion:** `[appearance] reduced_motion` (Accessibility > Visual
  effects, "Animation effects") turns the animations of windows, desktops
  and the shell off; the Boswas Qt applications follow the same setting
  (an icon that grows under the pointer then grows at once; in the shell
  icons do not grow at all, and the layer of light under the pointer is
  there or not, without fading). Transparency effects can be turned off as
  well; that turns glass off everywhere, and with it the live blur and
  the title bars' blurred wallpaper. The boot screen's
  animation can be turned off with `boswas.splash=static` on the kernel
  command line.
- **Colour temperature:** night light, in quick settings or
  `[night_light]`.

Not there yet: underlined access keys, a pointer colour, braille on the
image, contrast themes for GTK programs and Firefox, the snap-layout
flyout and Task View's desktop strip read by the screen reader. The
screen reader ran with Orca 48.1 on the headless compositor, not on
hardware, and speech on the login screen may need a sound server for its
account.
The on-screen keyboard has run on the headless compositor only, with
injected pointer and touch events; on the login screen a stand-in for the
login daemon was handed the password typed on it.
Sticky and filter keys have run in unit tests only, and the magnifier
and the colour filters have not run on real graphics hardware
([what is verified](../architecture/verification.md)).

## Performance

No performance figures have been measured on real hardware yet. The design
choices that matter:

- **Every monitor at its highest refresh rate, and frames at its pace**
  (ADR-0106). The compositor sets each monitor to its native size at the
  fastest rate it offers there and keeps a frame clock per monitor (its
  vertical blank); nothing in the compositor or the shell assumes 60 Hz.
  Programs get their frame callbacks at their monitor's pace. Every
  animation of the compositor and the shell is a function of the time
  since it began and is drawn once per frame, so it shows 60 steps a
  second on a 60 Hz panel and 120 on a 120 Hz one, in the same time. The
  shell keeps no timer of its own for frames (it had two that fired every
  16 ms): a transition's frames are drawn when the compositor asks for
  them, and a still desktop draws nothing and does not wake the shell.
  What this is not: a promise of 120 frames a second. A 60 Hz panel shows
  60; and what a frame costs was measured in software only, on a machine
  without a graphics chip
  ([Frame cost, measured](../architecture/verification.md#frame-cost-measured)):
  there every measured action of the shell and the compositor stays within
  the 8.3 ms of a 120 Hz refresh at 1920x1080 and at 3840x2160, except
  Task View's full-screen fade (25 ms a frame at 3840x2160) and a few
  frames of a window flying to the taskbar at that size. No frame time
  with OpenGL ES on a graphics chip, and no 120 Hz monitor, has been
  measured. Variable refresh rate stays off unless a monitor is given
  `adaptive_sync = true`: on a desktop that draws only what changes it
  makes the panel's rate jump with every pause.

- **The compositor draws only when something changed** and only the
  damaged regions; an idle desktop draws nothing. A tooltip, a menu or a
  flyout appearing in front of the windows draws only its own area, and
  an invisible surface costs nothing (ADR-0064).
- **The shell is one process** for the background, the taskbar and every
  flyout. It draws again only the controls that changed (a hover redraws
  the two controls the pointer left and entered, not Start), keeps its
  buffers and hands the compositor only the changed rectangles
  (ADR-0056). The default background is rendered once per screen size,
  and the blurred copy of the wallpaper behind the shell's glass (with
  pixman) once per wallpaper and blur radius. The compositor's live blur
  (with OpenGL ES) is computed again only when something under the glass
  changed, at half resolution; a still screen costs nothing (ADR-0063).
- **The compositor fades and slides Start and the other flyouts** with
  the drawing the shell sent once; the shell draws no frame of the
  transition. Icons are prepared on a worker thread and Start, quick
  settings and the notification centre are drawn once ahead of time, so
  even the first opening of Start is quick (17 ms at 2560x1440 and 200 %
  on the build machine, where it was 375 ms). That drawing ahead runs in
  slices of a few milliseconds while the shell is idle, so a click waits
  for one slice at most (ADR-0064). The price is memory: just after the
  start the shell takes about 101 MB at that size (72 MB before
  ADR-0056), with glibc told to give large blocks back when they are
  freed.
- **The lock screen starts from the background the desktop already
  drew** (shared in the user's runtime directory) and appears 72 to
  117 ms after the lock request on the build machine; Task View keeps
  its cards and fades in one picture made ahead (ADR-0064).
- **The applications' glass** is made once per picture and size, never
  per frame; a window is opaque until its picture is ready.
- **The session's services are threads of the shell,** one per service,
  not processes of their own (ADR-0035). Each reads the system at most
  about five times a second, however many change signals arrive.
- **Control Center, the presets tool and the welcome banner run only when
  used;** the welcome reads files only, so terminals open instantly.
- **Boot screen:** nothing is parsed at boot (the outlines of the mark
  and of the glyphs are embedded at build time and drawn at the display's
  size), and a frame repaints only the items that changed: a frame of the
  ring is its 36 by 36 pixels at 1080p, about 13 µs on the build machine
  (ADR-0050); a step of the breath of the light behind the mark, 36 times
  in four seconds, is 0.6 ms there (the redesign of ADR-0106).
- The device agent and session agent are the existing device-management
  services, unchanged.
