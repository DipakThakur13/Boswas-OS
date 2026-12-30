# Boswas Control Center

The settings hub of Boswas OS (`boswas-control-center`, package
`boswas-control-center`; Super+I). It is laid out like the Settings of
Windows 11 (ADR-0049): categories in a pane on the left, the pages of a
category as cards, and on each page the settings of its area, the state
of the device as the system reports it, and the actions that belong there.
This document describes what each page reads, what it can change, and the
rules that keep it safe.

Control Center was written for the KDE Plasma image, where its pages
opened KDE's settings modules. Those modules left with Plasma. The pages
now hold their settings themselves, as **native sections**: rows with a
switch, a list or a slider that apply at once and show a message next to
the control when a change could not be made (ADR-0041). No page depends
on a program of another desktop; the code names no KDE program, and a
test keeps it so.

## The window

- **The pane** holds the eleven categories: Home, System, Bluetooth &
  devices, Network & internet, Personalization, Apps, Accounts, Time &
  language, Accessibility, Privacy & security and Boswas Update. Up and
  Down switch between them.
- **A category page** lists its pages as cards, each with its icon and one
  line of what it holds. A page that has nothing to show on this device
  (no section and no content of its own) has no card, and a category
  without such a page is left out of the pane. The Install Boswas OS card
  appears only in a live session.
- **The title is the path** to the current place: System, a chevron,
  Display. A crumb, the back button or Alt+Left returns.
- **Size:** 1100 by 720 pixels at the start, 560 by 440 at least. Below a
  width of 720 pixels the pane shows the categories' icons only.
- **Keys:** Tab moves into the page, F5 refreshes it, Ctrl+F opens the
  Software Center's search, Ctrl+Q quits (an operation that cannot be
  interrupted safely finishes first).
- **One window per session.** Starting the program again brings the
  running window forward and shows the place the new command line names.
- **The look** is the toolkit's Boswas glass (ADR-0057): the desktop
  background, blurred and tinted, behind the window, the pane and the
  cards as glass on it. Lists of applications (Installed apps, the
  Software Center, Optional features, Startup, App permissions, Default
  apps) have 24 px icons, rows that turn grey under the pointer, and the
  icon under the pointer or with the keyboard focus grows as in a dock.
  Transparency effects off, or the Boswas Carbon preset, makes every
  surface opaque.

**Home** shows the device at a glance: a picture of its kind (laptop,
desktop computer, virtual machine), its name with Rename, its maker and
model; beside it the person signed in, the network connection and Boswas
Update, each opening its page. Below, in two columns where the window is
wide enough: recommended settings (dark mode and night light as switches,
links to Display and Sound), the Bluetooth devices, the background and
theme, and how full the storage is. Home reads public files
(`/etc/hostname`, `/etc/machine-info`, the DMI fields of
`/sys/class/dmi/id` without serial numbers), the services bridge and the
compositor's configuration; nothing privileged runs.

## Search

Typing in the search box above the categories lists the results in the
content area: categories, pages, sections and about fifty single settings
(`catalog.SETTINGS`: "Rename this device", "Empty the Trash", "Sticky
keys", ...) whose names or keywords contain every word. Titles that are
the query come first, then titles that start with it, then titles that
contain every word, then matches by keyword only; places before sections
before single settings. A result opens its place and scrolls to its
section, and Enter opens the first. What this device does not show is not
found.

## Deep links

`boswas-control-center --page KEY [--section NAME]` opens a place
directly; `--help` and `boswas-control-center(1)` list every key. A
section is named by its title in lower case with dashes (`wi-fi`,
`night-light`, `date-time`); a name the page does not have is ignored.
The shell uses these links: quick settings ("More Wi-Fi settings" opens
`--page wifi`, "More Bluetooth settings" `--page bluetooth`, "More
sound settings" `--page sound`), Start's search, the user menu ("Account
settings", `--page users`), the notification centre's settings button
(`--page notifications`) and the menus of the desktop ("Display
settings", "Personalise") and of the taskbar's background ("Taskbar
settings", `--page taskbar`). Since ADR-0062 also the battery's
percentage in quick settings (`--page power`), the quick-link menu of
the Start button and Super+X (`installed-apps`, `power`, `about`,
`network`), the menus of the clock (`date-time`, `notifications`), of
the network, volume and battery button (`network`, `sound`, `power`) and
of the keyboard layout (`region`, `keyboard`), Uninstall in Start's
menus (`--page installed-apps --app ID`, ADR-0102: the page opens with
that application's row in view and marked, and uninstalls nothing by
itself; ID is the application's desktop file id, checked on both sides
and only ever compared with the ids of the listed applications), Change
a password on the Ctrl+Alt+Del screen
(`--page users --section your-account`), and Super+U, which the
compositor handles (`--page accessibility`). Tests check that every key
the shell passes exists in the catalogue.

| Category (key) | Pages (keys) |
|----------------|--------------|
| Home (`home`) | – |
| System (`system`) | `display`, `sound`, `notifications`, `power`, `storage`, `multitasking`, `troubleshoot`, `recovery`, `clipboard`, `about`, `install` (live session only) |
| Bluetooth & devices (`devices`) | `bluetooth`, `printers` (Printers & scanners), `security-keys`, `cameras`, `mouse`, `touchpad`, `keyboard`, `usb`, `hardware` |
| Network & internet (`network`) | `wifi`, `ethernet`, `vpn`, `airplane`, `proxy`, `advanced-network` |
| Personalization (`personalization`) | `background`, `colours`, `themes`, `start`, `taskbar`, `fonts` |
| Apps (`apps`) | `installed-apps`, `applications` (the Software Center), `web-apps`, `default-apps`, `startup`, `optional-features`, `windows`, `android` |
| Accounts (`accounts`) | `users`, `work` |
| Time & language (`time-language`) | `date-time`, `region` |
| Accessibility (`accessibility`) | `text-size`, `visual-effects`, `mouse-pointer`, `magnifier`, `color-filters`, `contrast-themes`, `narrator`, `accessibility-keyboard`, `keyboard-shortcuts` |
| Privacy & security (`privacy-security`) | `security`, `device-encryption`, `lock-screen`, `app-permissions`, `recent-files`, `privacy` (Diagnostics & feedback) |
| Boswas Update (`updates`) | `update-history`, `update-options` |

**Every key of earlier versions still works.** `system`, `devices`,
`network` and `personalization` were pages and are now category keys.
With `--section`, a section is also looked for where it moved
(`catalog.MOVED_SECTIONS`): `--page system --section date-time` opens
Time & language > Date & time, `--page network --section wi-fi` opens
Network & internet > Wi-Fi, `--page devices --section keyboard` opens
Bluetooth & devices > Keyboard. The section names of earlier versions are
mapped as well (`catalog.SECTION_ALIASES`: `other-connections` opens
Ethernet).

## Pages

"The bridge" is the services bridge and "the compositor's configuration"
the user's layer of the compositor's settings; both are described under
[Backends](#backends).

### System

| Page | What it holds | Backend |
|------|---------------|---------|
| Display | **Monitors**: a picture of the arrangement that is changed by dragging or from the keyboard; per monitor use, resolution, refresh rate, variable refresh rate (ADR-0048), scale and orientation. The scale box marks the scale the compositor recommends for the monitor, from its size and resolution as Windows does, "(Recommended)" (ADR-0055), and shows it while no scale is set; choosing it again removes the monitor's own setting, so the monitor stays automatic (where a scale is set for every monitor, the chosen one is written for the monitor instead). The resolution box marks the monitor's native resolution "(Recommended)". **Brightness**: the backlight, where there is one (also on Power & battery; ADR-0061). **Night light**: switch, strength, schedule. **Older apps** (ADR-0071): "Make older apps sharp on scaled screens", on by default: apps made for X11 draw at the screen's own resolution; off, they draw at 100 % and are enlarged (soft), for an app that comes out too small; shown while the administrator has not turned X11 apps off | The compositor's configuration (`[xwayland] scaling`); `outputs` (with `recommended_scale`); the bridge for the brightness |
| Sound | **Output** and **Input**: device, volume, mute, "Allow louder than 100 %" | The bridge |
| Notifications | **Do not disturb**: the switch the session starts with, and "Turn on do not disturb automatically" during set hours. **Notifications from apps**: every application that has sent notifications, with a switch for its banners (off: it still reaches the notification centre) | `[notifications]` of the compositor's configuration; the list of senders the shell keeps (`~/.local/state/boswas/notification-senders.json`), read only |
| Power & battery | **Battery**, **Power mode**, **Brightness** (whose home is Display; search leads there); **Screen** ("Turn off the screen after") | The bridge; `[power]` |
| Storage | The usage of `/` and `/home`; disks and file systems; **Free up space**: downloaded package files, old system logs, the thumbnail cache; **Cleanup recommendations**: the biggest items of the cache folder (the person ticks what to clear), the Trash with its size (Empty, after a question), downloads not changed for 14, 30, 60 or 90 days (ticked items go to the Trash); Browse files | statvfs, `lsblk -J -b` (no serial numbers); sysops `apt-clean` and `journal-vacuum`; `userfiles.py` for the user's files; `boswas-files /` |
| Multitasking | **Snap windows**: on or off, the snap layouts on the maximise button and when a window is dragged to the top of the screen. **Desktops**: whether the taskbar and Alt+Tab show the windows of the current desktop or of all | `[multitasking]` |
| Troubleshoot | Four checks, each run by its button, read-only, with each step Fine, a Problem or a Note and what helps: **Internet connection** (an adapter that is up, an address, a default route, name servers, then a name lookup of `deb.debian.org` and an HTTPS request to it; the page says before it runs that it contacts that host), **Sound**, **Bluetooth**, **Display** | `ip -j`, `/etc/resolv.conf`; the bridge; `systemctl is-active bluetooth.service`; `outputs` |
| Clipboard | **Clipboard history**: on, the desktop keeps the last 25 things copied (in memory; pinned items in the user's state folder) and Super+V shows them; off, Super+V says so and offers to turn it on. **Clear clipboard data**: the desktop forgets everything copied before now except pinned items, and empties the clipboard if it holds such an item; the button then reads "Cleared". **Emoji and symbols**: where the panel is (Super+. or Super+;) (ADR-0058) | `[clipboard] history`; `[clipboard] cleared_at`, the time of the last clearing |
| Recovery | **Advanced start-up**: restart into the firmware settings, or into the boot loader's menu, each offered only where logind says the device supports it and after a question. A note says that there is no reset of the device: reinstalling starts again | busctl: logind's `CanRebootToFirmwareSetup` and `CanRebootToBootLoaderMenu`; `systemctl reboot --firmware-setup`, `systemctl reboot --boot-loader-menu=0` |
| About | Release, image, kernel, processor, memory, storage, the desktop (Boswas Desktop and its version), the Security and Windows Compatibility summaries, a system overview (load, network, the Android runtime, and pending updates and missing firmware where another page already found them); **Copy** puts the specifications on the clipboard; **Device name** with Rename (1 to 63 letters, digits and hyphens, not starting or ending with one, checked as it is typed) | `/usr/lib/boswas/release`, `image-info`, `/proc`, `/usr/share/boswas/compositor/version`; `hostnamectl --static set-hostname NAME` (systemd-hostnamed asks polkit) |
| Install Boswas OS | Live session only: explains the installation and offers a confirmed restart, so that the installer can be chosen in the boot menu. Nothing starts an installer | `systemctl reboot` |

### Bluetooth & devices

| Page | What it holds | Backend |
|------|---------------|---------|
| Bluetooth | The switch, **Add device**, paired devices (battery, Connect and Disconnect, Remove), found devices (Pair). A device that needs a PIN, a passkey or a comparison of numbers is answered in the shell's pairing dialog, which the bridge leaves to the desktop (ADR-0066) | The bridge |
| Printers & scanners | **Printers** (ADR-0067): **Add a printer**: the printers found on the network and on USB (driverless ones at once, Search asks CUPS's backends), or one typed by its address; driverless printing first, else a driver from CUPS's list with suggestions for the make and model; a name. The printer is added enabled, accepting jobs and never shared. Each printer: its state and connection; **Open queue** (the documents, with the names of your own; cancel one); **Set as default** (your own default printer); **Print a test page** (CUPS's own, after a question); **Remove** (after a question). Printers found on the network and not added are listed with Add; they print without it too. Without CUPS (where it was removed): "Install printing support". **Scanners**: the scanners SANE finds and **Open Scanner**; barcode scanners need nothing, they type like a keyboard | `lpstat -l -e`, `lpq -P PRINTER`, `lpinfo -m`, `lpoptions -d PRINTER`, `lp -d PRINTER /usr/share/cups/data/testprint`, all as the user in the C locale; cups-pk-helper through `busctl --system ... call org.opensuse.CupsPkHelper.Mechanism` (`DevicesGet`, `PrinterAdd`, `PrinterSetEnabled`, `PrinterSetAcceptJobs`, `PrinterSetShared`, `PrinterDelete`, `JobCancelPurge`; polkit asks an administrator, nobody for your own jobs); `scanimage` (the list only); `boswas-scanner`; sysops `apt-install --no-recommends cups` |
| Security keys & smart cards | The card readers and whether a card or token is in each, the PKCS#11 modules registered with p11-kit and the tokens each sees (label, maker, model; never serial numbers), where they are used (Firefox ESR, LibreOffice through its store, Thunderbird), and **Add a module** for a token whose maker supplies a Linux module: registered for you in `~/.config/pkcs11/modules/`, only for a library owned by root and writable by nobody else, below `/usr/lib`, `/usr/lib64`, `/usr/local/lib` or `/opt` (ADR-0067) | `opensc-tool --list-readers`, `p11-kit list-modules`; `userfiles.py` for the module file |
| Cameras | The cameras of the device, one per device, with the bus; Open Camera | `/sys/class/video4linux`; `boswas-camera` |
| Mouse | Pointer speed, enhance pointer precision, primary button, scroll direction, pointer size (a change also goes to the user manager and D-Bus activation as `XCURSOR_SIZE`, for programs started afterwards; open programs keep their size, and X11 and self-drawing programs get it at the next sign-in; ADR-0061) | `[pointer]`; `systemctl --user set-environment XCURSOR_SIZE=N`, `dbus-update-activation-environment XCURSOR_SIZE=N` |
| Touchpad | Tap to click, scroll direction, speed, ignore while typing, three- and four-finger gestures. Without a touchpad the page says that the settings apply when one is connected | `[touchpad]` |
| Keyboard | Layouts (at most four, the limit of XKB), a second switching shortcut, repeat delay and rate, Num Lock. **Input methods** (ADR-0103; `--page keyboard --section input-methods`): the switch, off as shipped, which starts and stops the input method (fcitx5) at once; **Your input methods**: the keyboard first, then what the person added, with move up, move down and remove; **Add an input method**: a list to search, by language, each language with its own name and the English one (m17n's tables as fcitx5 offers them, and the engines of other fcitx5 packages once installed); the key that switches (Ctrl+Space, read from fcitx5's own settings; not changed here); and what an input method reads: text fields while it is on, never password fields, the lock screen or the sign-in screen. On a device without an input method program the section says so and shows no control. An entry of the list that is not installed is kept and marked | `[input_method] enabled`; the compositor's `input-method` command; the person's `~/.config/fcitx5/profile`, read always, written through `userfiles` only while fcitx5 does not run; while it runs, `busctl --user --auto-start=no ... call org.fcitx.Fcitx5 /controller org.fcitx.Fcitx.Controller1 SetInputMethodGroupInfo` and fcitx5 writes its file; `/usr/share/m17n/*.mim`, `/usr/share/fcitx5/m17n/default`, `/usr/share/fcitx5/inputmethod/*.conf`; `~/.config/fcitx5/config` (read: the key) |
| USB | The USB devices connected now, with their makers and drivers; never serial numbers. A drive on a USB device has **Open in Files** (its mounted folder, else This PC) and **Eject**, which unmounts its file systems, locks an open encrypted volume and powers the drive off, the steps Files takes; a drive with a file system mounted outside `/media` and `/run/media` (the boot medium of a live session, for example) is never ejected (ADR-0061) | `/sys/bus/usb/devices`, `/sys/block`, `/proc/self/mountinfo`; `udisksctl unmount\|lock\|power-off -b DEVICE` (UDisks2 asks polkit); `boswas-files` |
| Hardware & Drivers | The PCI and USB devices with IDs, class and bound driver (never serial numbers); missing firmware with the Debian package that provides it | sysfs, `pci.ids`, `usb.ids`; sysops `firmware-report` (read-only, no password), `apt-install` |

### Network & internet

| Page | What it holds | Backend |
|------|---------------|---------|
| Wi-Fi | The switch, the connected network, the networks with Connect and Forget, Scan, a passphrase dialog. An enterprise (802.1X) network opens the 802.1X dialog: PEAP or TTLS (MSCHAPv2, PAP, CHAP, MSCHAP, GTC inside) or TLS with a user certificate, the CA from the system, a file, or not checked (with a warning), a domain to match, an anonymous identity; a saved one has Edit (ADR-0066) | The bridge (`profile-save`; certificate files read by the bridge) |
| Ethernet | The wired connection, connected or not. **Wired connection**, per adapter (ADR-0061): **IP assignment**, automatic (DHCP) or manual (an IPv4 address, prefix length, gateway and DNS servers); **DNS server assignment**, automatic or up to three IPv4 and three IPv6 servers; **Metered connection**; **Properties** (link speed, IPv4 and IPv6 addresses, gateways, DNS servers, hardware address) with Copy. Every value is checked before it is written. **802.1X authentication**: Set up or Edit, the same dialog as Wi-Fi's, saved over the adapter's profile (ADR-0066) | The bridge; `nmcli -t ... connection show`; `nmcli connection modify uuid UUID` with `ipv4.method`, `ipv4.addresses`, `ipv4.gateway`, `ipv4.dns`, `ipv4.ignore-auto-dns`, `ipv6.dns`, `ipv6.ignore-auto-dns`, `connection.metered`, then `nmcli connection up uuid UUID` when the connection is active (NetworkManager asks polkit) |
| VPN | The VPN and WireGuard connections of NetworkManager: Connect, Disconnect, Remove (after a question), Edit, **Add VPN** typed in: OpenConnect (AnyConnect and compatible, GlobalProtect, Pulse, Fortinet, F5 and others), L2TP/IPsec with a pre-shared key, Cisco IPsec (vpnc), OpenVPN with a user name and password; and **From a file**: a WireGuard or OpenVPN file the person chooses, recognised by its content and imported. A password or one-time code is asked for by the desktop's prompt when the VPN connects, unless it was saved (ADR-0066) | `nmcli -t ... connection show`; `nmcli connection up\|down\|delete uuid UUID`, `nmcli connection import type openvpn\|wireguard file PATH` (NetworkManager asks polkit); new and edited profiles through the bridge (`profile-save`), so no secret is on a command line |
| Airplane mode | The switch for every radio | The bridge |
| Proxy | The person's own proxy, without administrator rights: **Off**, **Manual** (an address and a port for HTTP; "Use the same proxy for HTTPS" or one of its own; optionally a SOCKS proxy, version 5; the hosts, domains, addresses and networks that are reached directly) or **Automatic configuration** (the `https` or `http` address of a PAC file). Everything is checked as it is typed and again before it is written; an address with a user name or a password is refused, and the page says why (both places it is kept in can be read by every program the person runs; a proxy that asks for a sign-in asks in the browser). **Save** writes the setting; **Off** removes exactly what the page wrote. **What follows this setting, and when**: at once Firefox and Thunderbird ("Use system proxy settings") and what the desktop's services start from then on; after the next sign-in every other program (Chromium and web apps, terminals: they take the proxy from the session's environment when they start; an automatic configuration reaches only Firefox, Thunderbird and Chromium); not at all system services, the package manager and Boswas Update, which are the administrator's (`/etc/apt/apt.conf.d`, `/etc/environment`). **Proxy of this session**: the proxy variables the session started with, a password in them hidden, and where they come from: the person's setting, or elsewhere (an administrator's `/etc/environment`); those are shown and not changed, and a setting that would take their place asks first | `proxyconfig.py`; `userfiles.py` writes `~/.config/environment.d/90-boswas-proxy.conf` (`http_proxy`, `https_proxy`, `all_proxy`, `no_proxy`, their upper-case forms, `auto_proxy`), which systemd's user manager reads at sign-in and `/etc/profile.d/boswas-proxy.sh` exports into the session and login shells; `gsettings set\|reset` on `org.gnome.system.proxy` (`mode`, `autoconfig-url`, `ignore-hosts`) and its `.http`, `.https` and `.socks` (`host`, `port`); `systemctl --user set-environment\|unset-environment` and `dbus-update-activation-environment` with those variables |
| Advanced network settings | **Network adapters**: every adapter with its state and connection, the data it moved since the device started, its hardware address when asked for, and Disable (after a question) or Enable. **Connection details**: addresses, gateways, name servers, hardware address, link speed, with Copy | `nmcli -t ... device`, `/sys/class/net`; `nmcli device disconnect\|connect IFNAME`; `ip -j`, `/etc/resolv.conf` |

### Personalization

| Page | What it holds | Backend |
|------|---------------|---------|
| Background | The Boswas wallpapers and the pictures of the user's Pictures folder as thumbnails, any PNG or JPEG file through Browse, or the default background | `[appearance] wallpaper` in `appearance.toml` |
| Colours | **Colour mode** (dark or light; a Boswas wallpaper changes to its artwork for the other mode, as a preset does). **Accent colour**: one of eight hues of the palette (iris, the default, azure, sky, mint, sun, coral, orchid, slate); the shell, the compositor's own surfaces and every Qt application take it. **Transparency effects**: off turns Boswas glass off everywhere: the shell's and the compositor's surfaces and every Qt application are their opaque tints, the compositor blurs nothing and title bars lose their `mica` backdrop (ADR-0063) | `scheme` in `appearance.toml`; `accent` and `transparency` in the user's `compositor.toml` |
| Themes | The Boswas presets (light or dark, wallpaper, the colours of KDE applications) and "Reset to Boswas Default". **Desktop icons** (ADR-0060): Show desktop icons; Desktop icon settings (Home, Trash, This device); icon size (large, medium, small); auto arrange; align to grid. The desktop's own View menu changes the same keys | `boswas-preset --json list`, `apply`, `reset`; `[desktop]` |
| Start | Layout (more pins, default, more recommendations); what "Recommended" shows: **Show recently added apps**, **Show most used apps** and **Show recently opened files** (the files come from the list applications share, which Privacy & security > Activity history clears; with the switch off the shell does not read that list and the Boswas applications add nothing to it; search finds the switch under "recently opened" and "recent files"); the folders next to the power button (Settings, Files, Documents, Downloads, Music, Pictures, Videos) | `[start] layout`, `recently_added`, `most_used`, `recent_files`, `folders` |
| Taskbar | **Taskbar items**: Search (a search box, the search icon only, or hidden; it opens Start's search, which searches the web with DuckDuckGo only when that result is chosen; ADR-0077), Widgets (the weather at the left end, which opens the widgets board; ADR-0059), Task View and **Show the keyboard button on the taskbar** (beside the notification area; it shows and hides the on-screen keyboard, and is always there while that keyboard is turned on in Accessibility > Keyboard; ADR-0103). **Taskbar behaviours**: alignment (centre or left), **Taskbar position** (Bottom, as Windows 11 has it, or Top: the shell moves the taskbar at once, and Start, quick settings, notifications, menus, tool tips and previews then open downwards from it; maximised windows keep to the room under it; the left and right edges are not offered; search finds it under "taskbar position", "taskbar at the top" and "move the taskbar"), automatically hide the taskbar (it comes back at its edge of the screen), badges on taskbar buttons (the number of notifications), seconds in the clock | `[taskbar]` (`position` is `"bottom"` or `"top"`) |
| Fonts | The installed font families with a search box and a preview at a chosen size; **Add**: a `.ttf`, `.otf` or `.ttc` file, checked by its header and at most 64 MB, installed for this account only; a family the user installed can be removed after a question. Fonts of the system come with packages and are not removed here | `fc-list` (fixed format); the file is copied to `~/.local/share/fonts` (`userfiles.py`), then `fc-cache -f` on that folder |

### Apps

| Page | What it holds | Backend |
|------|---------------|---------|
| Installed apps | Every application with where it comes from, its version and size where known; search, a filter by source and a sort order. Each is removed the way it was installed: a Debian package through the system helper, the user's Flatpak application, an AppImage (its file and menu entry), a Windows application in the Compatibility Manager. Packages of Boswas OS, Flatpak applications installed for every user and entries of unknown origin have no Uninstall, and the row says why | Desktop entries, `dpkg-query -S` and `-W`, `flatpak list`, `~/Applications`, the session agent; sysops `apt-remove`, `flatpak uninstall --user`, `userfiles.py`, `boswas-compat-manager` |
| Web apps | Websites as applications of their own (ADR-0067): twelve suggestions (Outlook, Teams, Word, Excel, PowerPoint and OneDrive on the web, Gmail, Google Docs, Google Meet, Zoho Mail, Zoho Workplace and others) or an address of your own, installed only when you click Install; each gets its own window, entry in Start and on the taskbar, and its own Chromium profile with its own sign-in. Installing asks the website for the icon it publishes (its web app manifest, its touch icon or its favicon, ADR-0074), which Start, the taskbar and this list show; offline, or without an icon that can be used, the Boswas web-app icon. **Uninstall** removes the entry, the icon and the profile. Only `https` addresses of a host name | `webicon.py` finds the icon (https only, no cookie, at most 20 seconds); `userfiles.py` writes `~/.local/share/applications/com.boswas.WebApp.ID.desktop` (`chromium --app=URL --user-data-dir=... --class=...`, `Icon=` the kept icon) and `~/.local/share/boswas/web-app-icons/ID.png` or `.svg`, and removes them with `~/.local/share/boswas/web-apps/ID` |
| Software Center | Installed applications (start with `gio launch`); Debian packages (install, remove), Flatpak applications for the user, AppImages; install from a file, routed by its content (`.deb` → sysops `apt-install-local` with an "origin not verified" warning, Windows program → `boswas-compat-manager --install FILE`, APK → the Android page, AppImage → AppImages) | `apt-cache search/show/policy`, `flatpak remotes/list/search`; sysops `apt-install`, `apt-remove`, `flatpak-remote-enable` |
| Default apps | The application for each of eight kinds of file and link. Without a choice the system's defaults apply, which `boswas-apps` ships (ADR-0054: pictures in Photos, PDF in Document Viewer, text in Text Editor, music and videos in Media Player, folders in Files, the web in Firefox ESR, and so on); the shell opens files by the same files | `~/.config/mimeapps.list`; read with `/etc/xdg` and `/usr/share/applications/mimeapps.list` |
| Startup | Applications that start at sign-in: on or off, add, remove one the user added | `~/.config/autostart` |
| Optional features | Codecs, printing, a PDF printer, 7-Zip, Chinese, Japanese and Korean fonts, colour emoji, fonts for office documents, Flatpak, developer tools; and Firefox in each language whose locale is generated on this device. Install and Remove | `dpkg-query -W`, `locale -a`; sysops `apt-install`, `apt-remove` |
| Windows Compatibility | Runtime health and the Windows architectures it supports; opens the Compatibility Manager | Session agent `system.status`, `apps.list` |
| Android | Install, initialise, start, stop, restart, repair, update and remove the runtime; install an APK after inspection; open and uninstall apps; install F-Droid (labelled as not Google Play) | `boswas-android --json` |

### Accounts

| Page | What it holds | Backend |
|------|---------------|---------|
| Your info & other users | **Your account** (picture, name, user name, type; change picture, name, password), then the other users (account type, reset password, remove, optionally with the user's files) and **Add user** | AccountsService through `busctl`; `passwd` for the own password |
| Access work or school | **Work or school account** (ADR-0065): without a domain, **Connect**: the domain, an account that may join devices, its password, optionally the organisational unit and the computer name; Join finds the domain first, offers Install for software it still needs, then joins (polkit asks for an administrator of this device). Connected: "Connected to DOMAIN" with **Check** (whether the domain answers, whether the sign-in service is online, when it last updated), **Who can sign in** (everyone in the domain, listed users and groups, nobody) and **Disconnect**, each after a question. A card says what can be joined: Active Directory (also Samba AD and Microsoft Entra Domain Services) and FreeIPA, and that Microsoft Entra ID accounts reach the device through Entra Domain Services. Below: whether an organisation manages this device | `realm list` (unprivileged) and `/var/lib/boswas/identity/domain.conf`; sysops `realm-discover`, `realm-status`, `apt-install`, `realm-join` (the password on the helper's standard input), `realm-permit`, `realm-leave`; the device agent's status |

### Time & language

| Page | What it holds | Backend |
|------|---------------|---------|
| Date & time | Automatic time, time zone (searchable), the time by hand while automatic time is off | `timedatectl`; systemd's service asks polkit |
| Language & region | The system language and the regional format, from the generated locales; they apply after signing in again | `localectl`, `locale -a` |

### Accessibility

| Page | What it holds | Backend |
|------|---------------|---------|
| Text size | 100 to 225 percent, previewed, applied with a button. The shell, the title bars (as far as their 32 px height allows, about 180 %) and every Qt application draw their text that much larger; nothing else grows | `[accessibility] text_scale` |
| Visual effects | Always show scroll bars (Qt applications), "Dismiss notifications after this amount of time" (5 seconds to 5 minutes, a minimum), Transparency effects (also on Colours), Animation effects. This is the one place for the animation switch | `[accessibility] always_show_scrollbars`, `[notifications] toast_seconds`, `[appearance] transparency` and `reduced_motion` |
| Mouse pointer | The pointer size, the same setting as on the Mouse page | `[pointer] cursor_size` |
| Magnifier | On or off, the zoom (100 to 1600 percent), the zoom increment of Super+Plus and Super+Minus; Super+Esc ends it | `[magnifier]` |
| Colour filters | On or off, the filter (greyscale, inverted, greyscale inverted, and corrections for deuteranopia, protanopia and tritanopia), and whether Super+Ctrl+C switches it. Where the compositor cannot draw them (`color_filters` false: since ADR-0068 only when no renderer runs) the controls are disabled and the page says why | `[color_filter]`; `color_filters` of the compositor's `version` answer |
| Contrast themes | None, Lagoon, Dune, Dusk or Starlight, shown in a preview drawn in the theme's own colours (text, a link, disabled text, a selected item, a button) and applied with **Apply**. The shell, the compositor's own surfaces and every Boswas Qt application take it; glass is off with it (ADR-0068) | `[accessibility] contrast_theme` |
| Narrator | **Narrator**: the screen reader (Orca) on or off now, as Super+Ctrl+Enter; **Start Narrator after sign-in**; **Keyboard shortcut** (Super+Ctrl+Enter); **Narrator settings**: voice, speed, pitch and what it reads while typing are Orca's own settings, opened by restarting the screen reader with its preferences window, so that it keeps the keyboard (ADR-0068) | The compositor's `screen-reader` command (`on`, `query`, `preferences`); `[screen_reader] enabled`, `shortcut` |
| Keyboard | **Sticky keys**: Shift, Ctrl, Alt and AltGr pressed on their own stay down for the next key; pressed twice, they lock. **Filter keys**: slow keys (a key counts only after it was held) and bounce keys (a repeated press soon after its release is ignored). **On-screen keyboard**: the shell's keyboard at the bottom of the screen, shown at once and from sign-in on; Super+Ctrl+O, its own key and the taskbar's keyboard button show and hide it in between, which the switch does not follow. The page says that it keeps nothing that is typed, that with the switch on it comes with the lock screen too, and that a touch or the keyboard button shows it on the lock screen and the sign-in screen for anyone (ADR-0103, ADR-0104) | `[keyboard] sticky_keys`, `sticky_keys_lock`, `filter_keys`, `slow_keys_ms`, `bounce_keys_ms`; `[accessibility] on_screen_keyboard` |
| Keyboard shortcuts | Every shortcut of the desktop in its group with its keys (ADR-0071). **Change…** records the next combination the person presses (Super+E is recorded, not run); a combination another action has moves here when saved, and the page says which action lost it; a combination that can never be a shortcut (no Super, Ctrl or Alt), Super+L and Ctrl+Alt+Del are refused with the reason. **Reset** and **Reset all**. **Fixed shortcuts**: Super, Super+1 to 9, Alt+Tab, Ctrl+Alt+F1 to F12, Super+L, Ctrl+Alt+Del | `[shortcuts]` in the user's file (both actions written when one takes the other's keys); the compositor's `capture-keys` and `shortcuts` (without a running desktop the dialog reads the keys itself) |

### Privacy & security

| Page | What it holds | Backend |
|------|---------------|---------|
| Boswas Security Center | AppArmor, the Windows-app sandbox, firewall, Secure Boot, disk encryption, screen lock, automatic security updates, device agent, device policy; each Secure, Warning, Attention, Info, Not available or Error, as text and icon | `boswas --json status` (its screen-lock check reads the compositor's lock policy), the device agent |
| Device encryption | ADR-0070, like Windows' Device encryption: whether the system disk is encrypted and the TPM unlocks it at start-up; the TPM protector and its PCRs; the recovery key's ID and where it is backed up (escrowed with the organisation, or for you to back up); a passphrase that also starts the device; a start that needed the recovery key; a replacement the organisation asked for; Secure Boot that the organisation requires and that is off. **Turn on TPM unlock…**, **Seal again…** (after a firmware or Secure Boot change), **Back up recovery key…** (an administrator's password every time; the key is shown once on two lines, never put on the clipboard, and can be saved as a new `.txt` file on a removable drive, mode 0600, never replacing a file or following a link) and **Replace recovery key…** (then the backup). Without a stored copy of the key a change asks for the disk's passphrase or recovery key | The world-readable `/var/lib/boswas/disk/state.json`, the agent's `recovery-key-escrow.json`, `recovery-key-rotation.json`, `managed-security.conf` and `status.json`; sysops `tpm-enroll`, `tpm-reseal`, `recovery-key-rotate` (a typed key on the helper's standard input) and `recovery-key-show`. `boswas-control-center --security-notices` (started at sign-in) shows the notices "This device started with its recovery key" and, critical and resident, "Secure Boot is off" where the organisation requires it |
| Lock screen | "Lock automatically after", up to the limit of the device's policy, which the page shows as set by the organisation. "Show weather on the lock screen": the weather of the home place chosen in Weather, with the next hours; the page says that the lock screen itself never goes online (ADR-0051). Search finds the switch under "weather", "forecast" and "temperature" | `[lock] idle_seconds`, `[lock] show_weather` |
| App permissions | What sandboxed (Flatpak) applications were allowed or denied through the desktop portals (camera, microphone, location, screenshots, running in the background, ...), per application; **Revoke** forgets one decision after a question, so the application asks again. Native applications are not sandboxed and have the permissions of the account; the page says so | `flatpak permission-list`; `flatpak permission-remove TABLE OBJECT APP` (the user's own store) |
| Activity history | **Clear activity history**, and **What Clear removes**, each list with its count: the recently used files that applications share (Start's recent files come from this list, so clearing it empties them too), Text Editor's recent files, Document Viewer's recent documents with the page and zoom each was left at, Media Player's recently played items and where each video was stopped, Archive Manager's recent archives. The files themselves are not touched; Files and Photos keep no list; an application that is open writes its list again when it next saves it (ADR-0061) | `~/.local/share/recently-used.xbel`; in `~/.local/state`: `com.boswas.TextEditor/recent.json`, `com.boswas.DocumentViewer/documents.json`, `com.boswas.MediaPlayer/recent.json` and `resume.json`, `com.boswas.ArchiveManager/state.json` (each rewritten with its other settings kept) |
| Diagnostics & feedback | That Boswas OS collects no diagnostic data; what the device agent may send to an organisation that manages the device; the privacy statement | The device agent's configuration and status |

### Boswas Update

| Page | What it holds | Backend |
|------|---------------|---------|
| Boswas Update (the category itself) | Whether automatic security updates are on, or paused and until when, and when they last ran, the pending updates (security updates marked), Check for Updates, Install Updates (never removes packages). **Pause updates**: one to five weeks, with the day they resume shown before the click; while paused, the day, who paused and since when, and **Resume updates**. Paused means that the device installs nothing by itself, security updates included; checking and installing here stay possible, and the question before installing says that updates are paused. The pause ends by itself on its day, also when the device was off or nobody opens Settings. Where an organisation's policy shortens the longest pause or forbids pausing, the choices follow it and the card says so. Then the cards of its two pages | APT periodic settings and stamps, the unattended-upgrades log, `apt-get -s ... upgrade` as the user; the world-readable pause file `/etc/apt/apt.conf.d/99boswas-update-pause` and `MAX_UPDATE_PAUSE_DAYS` of `managed-security.conf` (`updatepause.py`; no password to look); sysops `apt-refresh`, `apt-upgrade`, `update-pause YYYY-MM-DD`, `update-resume` |
| Update history | What the package manager installed, upgraded and removed, newest first, and who started it (automatic updates, Control Center, a person). Where the log may not be read, the page says so | `/var/log/apt/history.log` and its rotated `.gz` files |
| Advanced options | The automatic update settings, the update source and channel, the device policy: the administrator's, shown and not changed | What the Update page read |

## Backends

**The services bridge.** Wi-Fi, Ethernet, airplane mode, Bluetooth,
Sound, Power and parts of Home and Troubleshoot talk to the system through
`/usr/libexec/boswas/boswas-services-bridge`, the same code the shell's
quick settings use (ADR-0035), so both always show the same state. One
bridge runs per window, from the first time such a page is opened until
the window closes. A Wi-Fi passphrase is written to the bridge's standard
input only. A switch shows the requested value until the service confirms
it; if it does not within six seconds the switch goes back and a message
says so. A service that is not running shows as not available.

**The compositor's configuration.** Display, the input devices, the look,
the taskbar (with the widgets button), Start, multitasking,
notifications, the accessibility settings, the lock and screen times, the
weather on the lock screen, the desktop icons and the clipboard history
are the compositor's settings.
Control Center writes the user's layer, `~/.config/boswas/compositor.toml`,
and asks the compositor to load it again (`reload-config`); it reads the
monitors with `outputs`. The colour mode and the background go to
`~/.config/boswas/appearance.toml`, the file `boswas-preset` writes;
everything else, the accent colour included, goes to `compositor.toml`,
because the next preset replaces `appearance.toml`. Control Center writes
no file of its own for the desktop's new settings: an administrator sets
other defaults in `/etc/boswas/compositor.toml`
([platform-contracts.md](../architecture/platform-contracts.md)).

- A display change that could leave the user without a picture
  (resolution, refresh rate, scale, orientation, turning a monitor off)
  is applied and then asks "Keep these display settings?" for fifteen
  seconds; without an answer, or on Escape, the previous file is put
  back.
- With no Boswas desktop running the settings are saved and apply at the
  next sign-in.
- Do not disturb, the magnifier and the colour filter work like night
  light: the setting is what a session starts with, and quick settings,
  the notification centre or the keys switch them for the session in
  between.
- Control Center never writes `[policy]`, `[shell]`, `[input_method]`,
  `[lock] command` or `[screen_reader] command`: they are the
  administrator's.
- The file is rebuilt from what it held. Every documented key is kept.
  What cannot be kept (comments, a key the compositor does not know) is
  not dropped silently: the previous file is saved as
  `compositor.toml.bak` first and the page says so.

**User accounts.** The Users page asks AccountsService with `busctl` for
everything that is not a secret; where administrator rights are needed
the service asks polkit, and the shell shows the question.

**Network profiles** (ADR-0066). 802.1X and VPN profiles go to the
services bridge as `profile-save` with NetworkManager's settings; the
bridge accepts only allowlisted settings and keys, sets neither who may
use the profile nor its UUID, and reads the certificate and key files
itself (as the user, no symbolic links, at most 256 KiB, PEM, DER or
PKCS#12 by structure). A password the person asked to remember is part of
the profile (NetworkManager keeps it, readable by administrators);
otherwise it is marked "not saved" and the shell asks for it when the
connection starts. Editing reads the settings back with `nmcli`'s terse
output; secrets are never read. Since the internal security review of
round 8: "The system's trusted authorities" needs a domain to match (at
least two labels; the dialog's Save stays off without it), and editing a profile that
checks a CA certificate offers **Keep the current certificate**,
preselected, which sends `{"keep": true}` so that the saved certificate
stays (NetworkManager does not hand it back to read); only a profile that
checks nothing reads back as "Do not validate". A TLS client certificate
and key have to be chosen again when editing.

- Your own password is changed by `passwd` on a pseudo-terminal, so the
  system's password rules apply.
- Another user's password, or a new user's, is turned into a SHA-512
  crypt hash in Control Center and given to the service over D-Bus. No
  password and no hash is part of a command line, and nothing typed is
  kept or logged.
- The account you are signed in with and the last administrator cannot be
  removed; the last administrator cannot be made a standard user. Adding
  a user is undone if setting the password fails.
- Without AccountsService the accounts of `/etc/passwd` are shown
  read-only, and only your own password can be changed.

## Left out

Never a control that does nothing. Not offered:

- **Importing other VPN files** than WireGuard and OpenVPN
  configurations; OpenConnect sign-ins that need more than a password and
  one code (ADR-0066).
- **Manual IPv6 addresses and DNS over HTTPS** on the Ethernet page.
- **A test sound**, an automatic
  suspend time (the compositor has no key for it), identifying monitors,
  a pointer theme or pointer colour (Boswas-Cursors is drawn in one
  colour when the package is built), drawing tablets, locking an
  account.
- **On the Proxy page:** finding a proxy by itself (WPAD), a user name
  and password for a proxy (the browser asks), and a proxy for system
  services and the package manager, which an administrator sets. A proxy
  set there reaches the programs the desktop starts at the next sign-in,
  not at once: only Firefox and Thunderbird read the desktop's proxy
  settings while they run.
- **Pausing updates for longer than five weeks**, or choosing which
  updates to hold back: a pause holds every automatic update, and ends by
  itself.
- **Resetting the device:** Recovery says to reinstall instead.
- **Notifications on the lock screen:** the lock screen is a program of
  its own that shows no notifications (ADR-0035).
- **An "automatic" accent taken from the wallpaper:** the default accent
  is iris.
- **Underlined access keys** in menus and dialogs.
- **Functions that need an online service or a phone:** device
  activation, linking a phone, locating a lost device, online and family
  accounts. Also face sign-in and a gaming category.
- **Web apps from the Control Plane's catalog**, and Chromium with
  signing tokens (ADR-0067).
- **TPM with a PIN**, FIDO2 tokens and network unlock for the disk, and
  encryption of volumes other than the system disk (ADR-0070).
- **HDR** on the Display page (the compositor only reports what a monitor
  offers) and **Cast** to a wireless display (ADR-0071).
- **Offline sign-in days** for work and school accounts: set in
  `/etc/boswas/identity.conf`, not on a page.

## Safety rules

* Control Center runs as the desktop user; it refuses to start as root.
* Only `commands.py` starts processes, from an allowlist of absolute paths,
  with validated arguments and a timeout, never through a shell. The one
  other child process is the service bridge, started by its fixed path
  without arguments (`ui/bridgeclient.py`).
* Administrator work goes only to `/usr/libexec/boswas/sysops` (package
  `boswas-sysops`) as `pkexec /usr/libexec/boswas/sysops <operation> ...`
  (printing support as `apt-install --no-recommends cups`).
  `commands.sysops_argv()` accepts only the operations Control Center uses and
  validates each operation's arguments (package names, one absolute path,
  remote names, the one day of `update-pause` as a date that exists);
  `pkexec` cannot be started any other way, and is never started detached
  or with `run()`.
* Every other program has fixed forms, each built and checked in
  `commands.py`:
  - `apt-get` only as a simulation (`-s`); `apt-cache` only for search,
    show and policy; `apt-config shell` only; `dpkg-query` only to read
    which package owns a file (`-S`) and the state, size and version of
    packages (`-W` with a fixed format);
  - `flatpak` changes only the user's installation, and its permission
    store only with `permission-list` and `permission-remove TABLE OBJECT
    APP` with validated names;
  - `nmcli` for queries (`-t`), and for changes only what one builder
    makes, by connection UUID or adapter name: `connection up`, `down` and
    `delete uuid UUID`, `connection import type openvpn|wireguard file
    PATH`, `device connect` and `disconnect IFNAME`, and `connection modify
    uuid UUID` with properties from a fixed list (`NMCLI_PROPERTIES`:
    `ipv4.method`, `ipv4.addresses`, `ipv4.gateway`, `ipv4.dns`,
    `ipv4.ignore-auto-dns`, `ipv6.dns`, `ipv6.ignore-auto-dns`,
    `connection.metered`), each value checked. No secret is ever on its
    command line; NetworkManager asks polkit;
  - `udisksctl` only as `unmount`, `lock` or `power-off -b DEVICE` on a
    block device of `/dev` (Eject; UDisks2 asks polkit);
  - `ip` only for three read-only JSON queries; `gio` only as `gio launch
    <desktop entry>`; `locale` only as `locale -a`;
  - `timedatectl` and `localectl` only in their fixed forms;
    `hostnamectl` only as `hostnamectl --static set-hostname NAME` with a
    validated name;
  - `busctl` only for calls to AccountsService with validated arguments,
    never with a password, and for logind's two read-only questions
    `CanRebootToFirmwareSetup` and `CanRebootToBootLoaderMenu`;
  - `systemctl` only as `reboot`, `reboot --firmware-setup`, `reboot
    --boot-loader-menu=0`, `is-active bluetooth.service`, `--user
    set-environment XCURSOR_SIZE=N` and, for the person's proxy, `--user
    set-environment NAME=VALUE...` and `--user unset-environment NAME...`
    with the nine proxy variables (`http_proxy`, `https_proxy`,
    `all_proxy`, `no_proxy`, their upper-case forms, `auto_proxy`) and
    values that are a proxy as the page writes it (`http://HOST:PORT`,
    `socks5://HOST:PORT`, a list of hosts, an `http` or `https` address;
    never a user name or password); `dbus-update-activation-environment`
    only as `XCURSOR_SIZE=N` (N from 16 to 96) and with the same proxy
    variables, where an empty value clears a name (never `auto_proxy`);
  - `gsettings` only as `set` and `reset` on the proxy keys of
    `org.gnome.system.proxy` (`mode`, `autoconfig-url`, `ignore-hosts`)
    and of its `.http`, `.https` and `.socks` (`host`, `port`), each
    value of its kind and checked: the person's own settings, no
    administrator rights, never the keys for a proxy's user name and
    password and never another schema;
  - `fc-list` only with its fixed format; `fc-cache -f` only on the user's
    font folder; `lpstat` only as `-e`, `-l -e` and `-p -d`; `lp` only for
    CUPS's own test page on a validated printer name; `lpq` only as `-P
    PRINTER`, `lpinfo` only as `-m`, `lpoptions` only as `-d PRINTER`,
    each on a validated name; `busctl` for cups-pk-helper only with its
    seven methods and checked values (checked again before it runs);
    `scanimage` only to list scanners; `opensc-tool` only as
    `--list-readers`; `p11-kit` only as `list-modules` (ADR-0067);
  - `realm` only as `realm list` (ADR-0065);
  - `passwd` only without arguments, for the own password;
  - the Boswas programs `boswas`, `boswas-preset`, `boswas-android` (a
    fixed list of commands), `boswas-files`, `boswas-compat-manager`,
    `boswas-camera` and `boswas-scanner`.
* Only one operation receives a secret on its standard input: the
  helper's `realm-join`, with the joining account's password (in the
  job's `secret`, kept out of its text and comparisons; ADR-0065).
* Only `userfiles.py` writes or deletes files, and only these, all in the
  user's home: `~/Applications` and
  `~/.local/share/applications/boswas-appimage-*.desktop`;
  `~/.cache/thumbnails`; through `write_config` the settings files
  `boswas/compositor.toml`, its backup, `boswas/appearance.toml`,
  `mimeapps.list`, `autostart/<id>.desktop` and
  `environment.d/90-boswas-proxy.conf` (the person's own proxy; removed
  for "off") below the configuration
  directory; `~/.face`, the account picture; the list of recently used
  files, which it can empty, and the recent lists of the Boswas
  applications below `~/.local/state` (`userfiles.APP_HISTORIES`), which it
  empties keeping their other settings; items of the cache folder the
  person picked; web apps' entries
  (`~/.local/share/applications/com.boswas.WebApp.*.desktop`) and
  profiles (`~/.local/share/boswas/web-apps/`), and PKCS#11 module files
  in `~/.config/pkcs11/modules/` (ADR-0067);
  the Trash (emptied, and downloads the person picked moved into it,
  following the freedesktop Trash specification); and fonts in
  `~/.local/share/fonts`. A settings file is replaced atomically (a
  temporary file in the same directory, then a rename) with mode 0600.
  Names picked from a list are checked again: one component, a direct
  child of its folder. Nothing is written or deleted through a symbolic
  link; a link is removed as itself.
* Nothing privileged runs and nothing changes when the window opens or a
  page is shown. Every change starts with a click; administrator
  operations, restarts, and whatever removes, deletes or disables
  something first ask a question that says what will change. (Tested:
  opening every page, in an installed and a live session, records no
  privileged command, no change, no streamed operation and no question.)
* Success is shown only when the helper's final `result` line says
  `ok: true` and it exited with status 0. Authorization cancelled (exit 126 or
  127), contract error codes, and output without a result are failures with a
  message; Retry is offered for `NETWORK` and `LOCKED`.
* One long operation at a time across the whole window. Cancel is offered only
  while the helper says the phase can be cancelled; it writes `cancel` to the
  helper's standard input. Closing the window during a phase that cannot be
  cancelled (dpkg running) keeps the window open; it can close by itself when
  the operation has finished.
* Unknown states say "Unknown" or "Not available", never "enabled". Google Play
  is shown exactly as `boswas-android` assesses it; Control Center never offers
  it on its own.

## Contracts

Control Center is written against
[docs/architecture/platform-contracts.md](../architecture/platform-contracts.md).
Assumptions where the contract leaves details open:

* A `boswas-android --json` command that is not a privileged step may print
  one JSON document with `schema` instead of JSON Lines; it counts as success
  only with exit status 0 and without `"ok": false`.
* Flatpak remotes are enabled system-wide by sysops; to install for the user,
  Control Center first adds the same remote to the user's installation from
  the pinned file `/usr/share/boswas/sysops/flatpak-remotes/<name>.flatpakrepo`
  (`flatpak remote-add --user --if-not-exists`), only for remotes the
  administrator enabled.
* `apt-clean` and `journal-vacuum` report `data.freed_bytes`;
  `firmware-report` reports `data.source` and `data.missing` as in the
  contract.

## Tests

`packages/boswas-control-center/tests` (981 tests, 6 skipped, on the
merged tree of ADR-0103; 791 on that of round 8):

- the categories and pages, deep links, the moved sections and search,
  and the readers of the pages added with the categories: device name,
  storage cleanup, troubleshooters, printers and cameras, VPN connections
  and adapters, fonts, installed apps, optional features, app permissions
  and the update history (`test_places.py`);
- those pages in a whole window on a fake root with fake programs: what is
  shown, that nothing changes before a click and a confirmation, and the
  exact command or file change of each action (`test_pages_ui.py`);
- pure parsers and rules (`test_parsers.py`, `test_viewmodel.py`), the
  job protocol and the real streaming runner with a stand-in helper
  (`test_jobs.py`), the backend on a fake root and fake programs
  (`test_backend.py`, `test_functional_backend.py`), widget tests
  offscreen (`test_ui.py`, `test_functional_ui.py`, which also opens every
  page and checks that nothing privileged ran);
- static safety guarantees (`test_safety.py`): only one module writes
  files and one starts programs, every new program has its fixed forms, no
  secret reaches a command line, no KDE program is named, the man page
  lists every page;
- the settings: the registry and the section contract
  (`test_settings_framework.py`); every section with a fake bridge or
  against the real settings files read back as the compositor reads them
  (`test_settings_*.py`: taskbar and Start, colours, multitasking,
  notifications, accessibility among them); the bridge protocol
  (`test_servicebridge.py`); the compositor's keys, the rebuilding of the
  user's file and Settings' copy of the shipped defaults
  (`test_compositorconfig.py`, `test_shipped_defaults.py`, `test_xkb.py`);
  the file writer against symbolic links and read-only directories
  (`test_userfiles.py`); and that every page the shell links to exists;
- the round of ADR-0057 to ADR-0061: rows under the pointer grey and never
  black, with real hover events, in both schemes with glass on and off
  (`test_glass_ui.py`); System > Clipboard; the Widgets switch and Desktop
  icons; Brightness on Display; the Ethernet section and its `nmcli`
  commands; Eject's `udisksctl` steps; printing without recommendations;
  the pointer size passed on; clearing the applications' recent lists;
- round 8 (ADR-0065 to ADR-0068): Access work or school and its
  validators (`test_workaccess.py`), the 802.1X and VPN profiles for every
  method and type (`test_netprofiles.py`), printers, scanners, security
  keys and web apps with the real CUPS of the sandbox where it runs
  (`test_office.py`, `RealCupsTest`), Contrast themes and Narrator
  (`test_settings_accessibility.py`), the new fixed command forms
  (`test_safety.py`);
- round 8, second batch (ADR-0070, ADR-0071) and the security review:
  Device encryption and the desktop's notices (`test_deviceencryption.py`:
  the states, the sysops words, a typed key only on standard input, the
  backup file created new, 0600, without following links); Keyboard
  shortcuts, whose rules are checked against the compositor's source and
  the shipped file (`test_shortcuts.py`); Older apps (`test_x11apps.py`);
  the new configuration keys (`test_compositorconfig.py`); the 802.1X
  domain rule and the kept CA certificate (`test_netprofiles.py`); the
  realm-join password not kept after the job, PKCS#11 modules registered
  by their resolved path (826 tests on the merged tree of that batch).
- the person's proxy and the pause of updates: what is typed and what is
  refused, the environment file as written and read back, the fixed forms
  of `gsettings` and of the proxy variables for the user manager and
  D-Bus activation, `/etc/profile.d/boswas-proxy.sh` run by the real `sh`
  on files in a temporary home (lines that are no proxy are skipped,
  nothing in the file is run), and the page with a recording runner in
  place of the three programs (`test_proxy.py`); the pause file as the
  page reads it, the organisation's limit, the exact helper commands,
  nothing asked for before a click and a confirmation, and the card in
  each of its states (`test_updatepause.py`). Both pages are looked at
  with the layout check at 100, 150 and 200 % text in each state, not
  only in the one the fake system starts in.

**Not verified:** no page has run against a real system service: the
build environment has no NetworkManager, BlueZ, sound server,
AccountsService, PAM, polkit, CUPS, logind, systemd-hostnamed, Flatpak
permission store or fontconfig to run them against. The output formats of
`nmcli`, `lpstat`, `fc-list`, `dpkg-query` and `flatpak permission-list`
were written from their documentation and tested against fakes. Round 8:
`realm list` and the realm operations ran against a Samba AD lab
(ADR-0065); the printer pages' reading ran against a private CUPS 2.4.7,
but no cups-pk-helper call has reached the real service; no real
NetworkManager has saved an 802.1X or VPN profile; `opensc-tool` and
`p11-kit` have not met a real reader or token. Some package names of Optional features could not be checked
against the Debian archive (`gstreamer1.0-plugins-ugly`,
`gstreamer1.0-libav`, `printer-driver-cups-pdf`, `fonts-noto-cjk`,
`fonts-crosextra-carlito`, `fonts-crosextra-caladea`, `build-essential`,
the `firefox-esr-l10n-*` packages, `cups`). `cups` is installed without
what it only recommends, so that `cups-browsed`, which the image pins out
and the system helper's policy excludes, is not asked for; that it is
only a recommendation was checked in Ubuntu 24.04's metadata, not in
Debian 13's (ADR-0061). The terse output of `nmcli` for the Ethernet
section, `udisksctl` with a real drive, and the pointer size in a real
systemd user manager have not been tried. Three tests of the display
and input sections run against the real compositor on its headless back
end when `BOSWAS_TEST_COMPOSITOR=1` is set. The Proxy page has written
to no real dconf database, systemd user manager or session: `systemctl
--user` and `dbus-update-activation-environment` are recording stand-ins.
Where they are installed, the tests run the page's `gsettings` commands
with the real program on a copy of the schema's keys, with GLib's keyfile
backend in place of dconf, and give the environment file to systemd's own
reader (`30-systemd-environment-d-generator`); both ran in the
development container (GLib 2.80, systemd 255), not on Debian 13. That
Firefox reads `org.gnome.system.proxy` on this desktop
whenever the schema is installed, and that Chromium and GLib's own
resolver read it only on desktops they know by name and otherwise take
the environment, was read in those programs' sources (Firefox's
`nsUnixSystemProxySettings.cpp`, Chromium's
`proxy_config_service_linux.cc`, glib-networking's
`gproxyresolvergnome.c`, libproxy's `config-gnome.c`), not tried with the
packages of Debian 13. The pause of updates has not met Debian 13's APT,
unattended-upgrades or systemd: the drop-in was read by the `apt-config`
of the development container (APT 2.8) and the units by its
`systemd-analyze verify` (systemd 255).
