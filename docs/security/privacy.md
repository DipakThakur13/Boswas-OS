# Privacy: what administrators can and cannot see

Boswas OS is for public use, and organisations may manage their devices
with it. Everyone using it is entitled to know exactly what is collected,
who can see it, and what is never collected. On a device nobody enrolled,
nothing is sent to Boswas Group (below).

## 1.0~alpha3: nothing leaves an unenrolled device

The device agent runs on every device. A device sends nothing to Boswas
Group unless an administrator configures a Control Plane in
`/etc/boswas/device.conf` and enrolls it.

**Never on any device:**

- telemetry about how people use the device;
- crash reporting;
- reporting of local application launches.

Debian's popularity-contest is disabled at install. Without enrollment, the
only outbound connections the OS itself makes are:

- APT and unattended-upgrades to the Debian archive
- NTP time synchronisation
- NetworkManager connectivity checks, if enabled by Debian defaults
- Weather's update for the lock screen, every half hour during a
  session, only once the user has added a place in Weather and only while
  the lock screen shows the weather (see
  [The desktop](#the-desktop-what-stays-in-the-users-home))
- printer and scanner discovery on the local network (ADR-0067):
  avahi-daemon's multicast DNS queries and its announcement of the
  device's name when it starts, WS-Discovery probes when scanners are
  looked for, and IPP and eSCL to the printers and scanners used. The
  device answers no other host's mDNS query
- on a device joined to a work or school domain (ADR-0065): DNS, LDAP and
  Kerberos to the domain's controllers, for signing in, the cached
  credentials and Group Policy logon rights
- the Boswas repository, once an administrator has configured it with
  its key (ADR-0069; none exists yet), like Debian's archive

An **enrolled** device additionally talks to its Control Plane over mutual
TLS, exactly as listed in "Device agent messages" below.

## Data categories

| Category | Examples | Collected locally | Sent centrally | Who may see it |
|----------|----------|-------------------|----------------|----------------|
| Device management | OS build, device ID, enrollment state, hardware model, agent version, device state | `boswas-device status`, `boswas device status` | Enrolled devices: heartbeat, inventory (see below) | Control Plane operators (viewer and above), audited |
| Security posture | Secure Boot, TPM, encryption, firewall, AppArmor and audit state; since ADR-0069 also kernel hardening, the password policy, SSH hardening, core dumps, time synchronisation, direct Wine and whether the required EDR agent runs (the result, never what the EDR product records). Since ADR-0070 `tpm` says whether the TPM unlocks the disk, `disk-encryption` whether there is a recovery key and, on an enrolled device, whether it is escrowed, and `secure-boot` fails where the signed policy requires Secure Boot; the detail text (protectors, the key's ID) stays on the device | `boswas status` (on demand; the agent assesses it with each inventory) | Enrolled devices with `TELEMETRY_POLICY=security`: check results only (`PASS`, `WARN`, `FAIL`, ...) | Control Plane operators |
| Disk recovery key | The 48-digit key that unlocks the encrypted system disk when the TPM does not (ADR-0070) | Root only, on the encrypted disk itself (`/var/lib/boswas/disk/private/recovery-key.json`); shown on the device only after an administrator's password, every time | Enrolled devices whose Control Plane has an escrow key: the key encrypted to that key (RSA-OAEP), with its ID and the volume's UUID (`boswas-recovery-key-escrow/1`) | Control Plane administrators only, each time with a reason, recorded in the audit trail before the key is shown; the device then replaces the key. Viewers see IDs and dates, never the key |
| Security events | Changes to identity files, sudoers, security config, kernel modules, clock | auditd log (root-only), max retention set by the journal policy | **Not forwarded** in 1.0~alpha3 (only the agent's own management and security events) | Local administrators |
| Application inventory | Boswas packages and Windows apps | dpkg database; per-user WinCompat records (`~/.local/share/boswas/wine/<id>/app.json`) | Enrolled devices: application IDs, versions, statuses, states and installation **counts**, never user names | Control Plane operators |
| User content | Documents, browser history, e-mail, files in /home | Never by Boswas OS | **Never** | Only the user (and company-approved backup, once defined) |
| Private user activity | Keystrokes, screen contents, command lines, file reads | **Never** by the system. The desktop keeps a few small records in the user's own home for the user's convenience (see [The desktop](#the-desktop-what-stays-in-the-users-home)) | **Never** | Nobody but the user |

## The desktop: what stays in the user's home

The desktop shell (`boswas-shell`) writes these files in the user's home
directory. Nothing reads them but the shell and, for the list of
notification senders, Control Center; the device agent does not, and its
messages have closed field lists (below). The three files of ADR-0058
and ADR-0060 are written atomically with mode 0600 and never through a
symbolic link.

| File | Content | Why |
|------|---------|-----|
| `~/.local/state/boswas/launcher-usage.json` | How often each application was started: an application ID and a count, no times | Ranks search results in Start and fills its list of the most used applications |
| `~/.local/state/boswas/run-history.json` | The last 50 commands typed into the Run dialog | The arrow keys recall them |
| `~/.local/state/boswas/notification-senders.json` | The applications that sent notifications: the name each gives itself, its icon and desktop entry, and when it last sent one; at most 100, never what a notification said | Settings > System > Notifications lists them, to turn their banners off (ADR-0049) |
| `~/.local/state/boswas/apps-seen.json` | When each installed application was first seen | Start's "Recently added" (the last two weeks) |
| `~/.config/boswas/shell.toml` | The applications pinned to the taskbar and to Start, how Start lists all applications (by category, as a grid or as a list), and which cards the widgets board shows, in what order and size | The user's arrangement |
| `~/.local/state/boswas/clipboard-pinned.json` | The clipboard items the user pinned, and nothing else: text, lists of files, pictures of at most 256 KB; at most 25 items and 4 MB, in a directory of mode 0700 | Pinned items stay after signing out (ADR-0058) |
| `~/.local/state/boswas/emoji.json` | The emoji, kaomoji and symbols used last (at most 40) and the chosen skin tone | The emoji panel's "recently used" (ADR-0058) |
| `~/.local/state/boswas/desktop-layout.json` | Where desktop icons were put by hand (grid cells, by file name) and the order chosen with Sort by | The desktop keeps the user's arrangement (ADR-0060) |

Each is an ordinary file of the user and can be deleted; the shell reads
it when it starts.

- **Notifications** are held in the shell's memory until they are
  dismissed. They are not written to disk and not sent anywhere.
- **The clipboard history** (Super+V, ADR-0058) keeps the last 25 things
  the user copied (text, pictures up to 8 MB, lists of files) in the
  shell's memory only, so it is gone when the user signs out; only items
  the user pins are written, to `clipboard-pinned.json` above. It never
  keeps what a program marks as secret or transient: KDE's password
  manager hint (`x-kde-passwordManagerHint`, which password managers such
  as KeePassXC set; the shell reads that hint alone first, so the secret
  itself is not even requested), the concealed and transient markers of
  other systems, and Windows' "not for history" flag through Wine. Nothing
  copied while the session is locked is kept, and the lock screen and the
  login screen do not watch the clipboard. It is cleared by Clear all in
  the flyout (pinned items stay), by Settings > System > Clipboard >
  "Clear clipboard data" (everything copied before then except pinned
  items, and the clipboard itself if it still holds such an item), by
  unpinning or deleting an item, and by signing out; "Clipboard history"
  off keeps nothing but the pinned items. While an emoji is typed in, what
  was on the clipboard (a secret included) is held in the shell's memory
  until it is put back, at most about two seconds after the paste. Only
  the shell can read other programs' clipboard (clipboard control is
  offered to it alone), and nothing is sent anywhere.
- **The widgets board** (Super+W, ADR-0059) reads files the user's own
  applications keep (Weather's summary for the lock screen, Calendar's
  events, Clock's world clocks and alarms, the newest picture in
  Pictures), `/proc` for the processor and memory while it is open, and
  the shell's own media and battery state. It uses no network at all and
  shows no news or other feed: the only weather it shows is what Weather
  fetched for the place the user added (see Weather below).
- **Desktop icons** (ADR-0060) show the desktop folder. Thumbnails of
  pictures are made by the shell and kept in memory only, not written to
  `~/.cache/thumbnails` and not sent anywhere.
- **Account pictures** (ADR-0062): the shell shows the picture chosen in
  Settings in Start, on the lock screen and on the login screen. It reads
  `~/.face` and the copy AccountsService keeps in
  `/var/lib/AccountsService/icons/` (readable by every user of the device,
  as AccountsService makes it, so that the login screen can show it), at
  most 8 MB, and keeps a small round copy in memory. The login screen
  shows the pictures of the people it lists to anyone at the device; an
  account without a picture shows the person glyph.
- **Dark mode for GTK programs** (ADR-0062): the shell writes two values
  to the user's GSettings database (dconf), `color-scheme` and
  `accent-color` of `org.gnome.desktop.interface`: whether the desktop is
  dark and the name of an accent colour. Any program of the user may read
  them, which is their purpose. The shell also writes `button-layout` of
  `org.gnome.desktop.wm.preferences`, the fixed `:minimize,maximize,close`
  (which title-bar buttons programs show); nothing else is written there
  by the shell.
- **Your proxy** (Settings > Network & internet > Proxy): a proxy you set
  is kept in two places of your own account, both readable by every
  program you run, which is their purpose: the file
  `~/.config/environment.d/90-boswas-proxy.conf` (the proxy's address and
  port, the hosts that are reached directly, or the address of a
  configuration file) and the keys of `org.gnome.system.proxy` in your
  GSettings database. Neither ever holds a user name or a password:
  Settings refuses an address with one, and a proxy that asks for a
  sign-in asks in the browser. Nothing of it leaves the device; the
  organisation's Control Plane has no part in it. Off removes both.
- **Glass** (ADR-0063): for its own glass when it draws with pixman, the
  compositor reads back a small picture (480 pixels wide) of the shell's
  background surface, the wallpaper with the desktop icons, and keeps it
  in memory, blurred; it decodes no file. Live blur draws the windows
  behind a glass surface inside the compositor; the program that asked
  for it receives no pixels.
- **The background for the lock screen** (ADR-0064): the desktop shell
  keeps a copy of the background it drew, with the path of the
  wallpaper, in `$XDG_RUNTIME_DIR/boswas-shell-background` (mode 0600,
  never written through a link), so that the lock screen can show it at
  once. The runtime directory is in memory and belongs to the user; the
  file goes when the user's last session ends. Only the lock screen reads
  it, and nothing is sent anywhere.
- **Screenshots.** The screen is captured only when the user asks (the
  Print key) or when the user allows a program that asked, in a dialog of
  the shell, with a mark on the taskbar for as long as that program may
  capture (`docs/security/baseline.md`). Pictures the user takes are
  saved to the user's Pictures folder. Neither Boswas OS nor the device
  agent captures the screen, and there is no remote command for it.
- **Wi-Fi passphrases and other network secrets** typed in quick
  settings, in the shell's sign-in prompts or in Control Center go to
  NetworkManager (ADR-0066). The shell keeps none of them: with "Remember"
  NetworkManager stores the secret in its own storage, which only
  administrators can read; without it the secret is asked for again next
  time. Certificate files chosen in Settings are read once and their
  content handed to NetworkManager.
- **Work and school accounts** (ADR-0065): on a joined device SSSD keeps,
  readable by root only, what lets the people who signed in before sign in
  without the network (their cached credentials, names and groups). The
  login screen lists those people, by name, to anyone at the device (at
  most six, from the home folders `/home/name@domain`). Joining, leaving
  and who may sign in are recorded in `/var/log/boswas/sysops.log`
  (never the password). The domain's controllers see each sign-in, as
  they do for any computer of the domain.
- **The screen reader and the accessibility tree** (ADR-0068): while
  accessibility is on, the shell publishes what its surfaces show
  (notifications, Start's search, the clipboard and emoji panels while
  they are open, dialogs; passwords only as bullets) on the session's
  AT-SPI bus, and every Qt program publishes its tree there always. Any
  program of the same user can read that bus; nothing is sent off the
  device. The tree never carries a secret: a password is bullets, also
  while the person has it shown on screen; any program of the user can
  still read the other text the shell shows, as on any Linux desktop. The
  screen reader receives every keystroke while it runs, by its purpose; on
  the login screen it runs as the greeter's account and keeps its settings
  in memory only (the runtime directory). Boswas OS does not record any of
  it.
- **The on-screen keyboard** (ADR-0103): part of the shell. It types
  what the pointer or a finger presses on it and nothing else: no
  program, message, file or D-Bus call can make it type (its keys are
  named for a screen reader but offer no press on the accessibility bus),
  and it shows, suggests and stores none of what was typed. Its keys reach the compositor through a virtual
  keyboard that is offered only to the programs the compositor starts
  itself; from there they go where a real key goes, to the input method
  only under the rules below. It is taken off the screen when the
  session is locked, and what a virtual keyboard sends then is dropped.
- **The input method** (ADR-0103): off unless the person turns it on in
  Settings > Bluetooth & devices > Keyboard. While it is on, the input
  method (fcitx5, started by the compositor) is handed every key typed
  while a text field of the window that has the keyboard is in use, and
  may read the text around the cursor that the program tells it, by its
  purpose; it keeps what it needs in memory and writes its settings and
  the person's list of input methods to `~/.config/fcitx5`. It is not
  handed the keys of a password field (a field whose program says its
  text is hidden or that it is for a password or a PIN), of a window
  without a text field in use, of the lock screen or of the login screen,
  where it does not run at all. A password typed where the program does
  not say so (a terminal's `sudo`) is text like any other. fcitx5 is
  started without its clipboard history and without a connection to the
  X server; its `spell` add-on reads dictionaries from the device.
  Nothing is sent off the device.
- **Switch user** (ADR-0071): the login screen started for switching
  marks the people who are signed in on this device ("Signed in") to
  whoever stands at it, as Windows' does; the sessions themselves stay
  locked. The shortcut editor records one key combination only while
  Settings' window has the keyboard, and keeps nothing but the
  configuration file.
- **Printing and scanning** (ADR-0067): Control Center shows the queue
  with the names of the user's own documents (other people's as
  "unknown") and sends nothing anywhere; the default printer is the
  user's own choice (`~/.cups/lpoptions`). Scanner saves where the user
  saves. Security keys and smart cards are listed without serial numbers.
- **AI agents** (ADR-0078): nothing of the device reaches an AI agent
  unless the person turns the Boswas Agent Connector on
  (`boswas agents read`, `interact` or `admin`), installs an agent (Claude Code,
  Gemini CLI, Codex...) and connects it. What the connector's tools return
  (the device's state, the hardware report without serial numbers, the
  applications, journal lines) then goes to that agent's vendor under the
  vendor's terms. No tool hands over a secret (no recovery key, no
  password), and what looks like a credential in journal lines or in a
  command's output (a password or token setting, a key, a password hash, a
  recovery key) and e-mail addresses are left out before the agent gets
  them (ADR-0100). That filter knows the usual shapes only: other personal
  data in a log (names, host names, addresses of devices, file names) still
  goes to the vendor. That is why the log is a consent of its own
  (ADR-0101): no level gives it; the person turns it on with
  `boswas agents logs on` after `boswas agents logs preview` showed what
  would be given, and off again at any time. A choice made with `--for`
  ends by itself. The person's record of every call, which also says who
  asked (the name the agent's program gave, and the program that started the
  connector), is
  `~/.local/state/boswas/agent-calls.jsonl` (credentials in the arguments
  are left out of it; it is kept to 4 MiB and one older file); admin
  operations and root commands are in `/var/log/boswas/sysops.log`. An
  organisation can limit or forbid it in `/etc/boswas/agents.conf`.
- **Search** (ADR-0077): Start's search, also from the taskbar's search
  box, is local; nothing typed leaves the computer while typing, unlike
  Windows' search, which sends it to Bing. Only when the person chooses
  "Search DuckDuckGo for …" does the default browser open DuckDuckGo with
  that text. DuckDuckGo is also the default search engine of Firefox ESR
  (policy) and of Chromium (a recommended policy, which each person may
  change): it keeps no search history tied to the person and builds no
  profile of them. What the browser sends while typing in its address bar
  (search suggestions) goes to DuckDuckGo too.
- **Web apps** (ADR-0067): each installed web app has its own Chromium
  profile (`~/.local/share/boswas/web-apps/ID`), with its own cookies
  and sign-in, removed with the app. The managed Chromium policy turns
  browser sign-in, sync and usage statistics off. When the user installs
  a web app, Control Center asks that website for the icon it publishes
  (ADR-0074): its page at the web app's address, its manifest and at most
  eight icon files, over https, with no cookie or sign-in and a generic
  user agent (`BoswasWebApps/1`), as a browser does when it installs a
  site as an app; the website sees one visit from the device's address.
  The icon is kept as `~/.local/share/boswas/web-app-icons/ID.png` (or
  `.svg`) and removed with the app. Nothing is asked for when the page
  only lists the suggestions.
- **The Boswas applications** keep their settings and state in the
  user's home, under `~/.config/<application id>/` and
  `~/.local/state/<application id>/` (for example
  `com.boswas.Terminal`): window sizes, recent files, the Media Player's
  library index and play queue, the Text Editor's last session including
  text that was not saved, Clock's alarms and Calendar's events. None of
  it is sent anywhere. The applications use the network only where that
  is the function the user asked for (the Media Player playing an
  address); the Calculator and the Calendar never do.
- **Weather** (ADR-0046) is the one Boswas application that contacts an
  outside service by itself, and only once the user has added a place:
  it asks Open-Meteo (`geocoding-api.open-meteo.com` for the place names
  the user types into its search, `api.open-meteo.com` for the forecast of
  the coordinates of the places the user saved), when it opens, when the
  user refreshes and at the refresh interval the user chose while its
  window is open. Since ADR-0051 it also asks without its window, for
  the lock screen: the systemd user timer `boswas-weather-update.timer`
  runs `boswas-weather --update-lock-screen` a minute after the session
  starts and then every 30 minutes (up to three minutes later at random),
  for one place only, the home place (or the first place). It sends
  nothing when the user has added no place, or when "Show weather on the
  lock screen" is off, and uses a forecast that is less than ten minutes
  old instead of asking again. Open-Meteo sees the device's address
  and those place names or coordinates (rounded to four decimals, about
  10 m); no account, key or other identifier is sent. The app does not
  locate the device: places are only what the user picked. The places and
  the last forecast stay in the user's home
  (`~/.config/com.boswas.Weather/`, `~/.cache/com.boswas.Weather/`).
- **The lock screen** shows the weather of that place: its name, the
  temperature, the condition and the next hours, to anyone at the device,
  without signing in. That is why it can be turned off: Settings > Privacy
  & security > Lock screen > "Show weather on the lock screen" (the
  compositor's `[lock] show_weather`, on by default). The lock screen
  itself never uses the network; it reads the summary that Weather writes
  to `~/.local/state/boswas/weather.json` (mode 0600), which Weather
  removes when the setting is off or there is no place.
- **Snipping Tool** captures the screen only through the desktop's
  capture screen, where the user chooses the area and confirms; the
  pictures are saved where the user saves them.
- **Settings** (Control Center) writes and deletes only the files listed
  in `docs/experience/control-center.md`, all in the user's home: its
  settings files, and, when the person asks, items of the cache folder,
  the Trash, old downloads (moved to the Trash) and fonts. Privacy &
  security > Activity history > Clear empties the list of recently used
  files that applications share (`~/.local/share/recently-used.xbel`) and
  the recent lists of the Boswas applications that keep one: Text
  Editor's recent files, Document Viewer's recent documents with the page
  and zoom each was left at, Media Player's recently played items and
  where each video was stopped, Archive Manager's recent archives
  (ADR-0061). The files themselves, the applications' other settings and
  playlists stay; Files and Photos keep no such list; an application that
  is open writes its list again when it next saves it, so it should be
  closed first. Diagnostics &
  feedback says that Boswas OS collects no diagnostic data. The internet
  troubleshooter (System > Troubleshoot) looks up `deb.debian.org` and
  makes one HTTPS request to it, only when the person runs it and after
  saying so; Debian's server sees the device's address.

## Windows applications (WinCompat)

- **Local data only.** `boswas-winapp` keeps, per user and application, an
  installation record and logs of what the Windows program printed. Both
  stay in the user's home and are never sent anywhere.
- **What root sees.** Root's inventory listing (`--all-users`) reads only
  IDs, versions, statuses and states.
- **What a Windows application sees.** Only its own prefix and the folders
  its manifest grants; never the rest of the user's home.

## Device agent messages (enrolled devices only)

Every message has a closed field list
(`packages/boswas-device-agent/boswas_agent/privacy.py`, schemas in
`packages/boswas-device-agent/schemas/`). The agent checks each message
before queuing it, and the Control Plane checks it again and refuses
anything outside the list.

| Message | Content | Controlled by |
|---------|---------|---------------|
| Enrollment (once) | Device ID, certificate request, OS versions, hardware model facts (vendor, model, firmware version, CPU model, memory, TPM version, boot mode; **no serial numbers**), profile, optional device name, the one-time token | Administrator action |
| Heartbeat | Device ID, agent version, device state, applied policy version, inventory revision, number of pending results, time | `HEARTBEAT_INTERVAL` |
| Inventory | OS versions, Boswas package versions, Windows applications aggregated over users (ID, version, status, architecture, state, number of installations, number running; **no user names**), Windows runtime health; with `standard` also CPU, memory, model, firmware version and disk size | `INVENTORY_POLICY` (off, minimal, standard) |
| Status and compliance | Posture check IDs and results (`firewall: PASS`, …; since ADR-0069 also `kernel-hardening`, `password-policy`, `ssh-hardening`, `core-dumps`, `time-sync`, `wine-direct`, `edr`), compliance counts, OS versions, uptime, update channel (the policy's, else `update.conf`'s) | `TELEMETRY_POLICY` (none, security) |
| Certificate renewal (ADR-0069) | Device ID and a certificate request for a new key made on the device (`boswas-certificate-renewal/1`); once two thirds of the certificate's life have passed (with 365-day certificates about every eight months) | Always, while enrolled |
| Recovery key escrow (ADR-0070) | Device ID, the LUKS UUID of the system disk, the recovery key's ID and creation time, the escrow key's ID, the algorithm, and the recovery key **only as RSA-OAEP ciphertext** to the Control Plane's escrow key, bound to the device, volume and key ID (`boswas-recovery-key-escrow/1`); the one message that carries key material, on purpose. Sent once per key, when the Control Plane has an escrow key; the heartbeat's answer may ask the device to replace a key an administrator retrieved | While enrolled and the system disk has a recovery key; the Control Plane decides by having an escrow key (`boswas-cp escrow init`) |
| Events | Management actions and security events: remote installs, removals, launches and repairs, policy changes, policy refusals of remote commands | Always (only for management actions) |
| Command results | Command ID, status, short typed facts (application ID, version, state, booleans), error code and message; **never program output or logs** | Always |

A test fails if any other field is added. Changing these lists requires
updating this page first.

**What administrators see:** the dashboard shows exactly these documents,
the command history and the audit trail. It does not show who uses which
application: inventory is aggregated per device, and local launches are
never reported.

**Who sees what an administrator did:** every operator action is recorded
with its actor in the Control Plane's hash-chained audit trail, which has
signed checkpoints since ADR-0069. An operator who signs in through the
organisation's OpenID Connect provider (ADR-0065) appears as
`oidc:NAME#REF`, the name taken from the ID token (`preferred_username`,
`email`, `upn`, `name` or the subject) and REF the first 16 hex digits of
the SHA-256 of the provider's issuer and subject, which a display claim
cannot change (since the security review of round 8); the sign-in, with
the issuer and subject, and each refused sign-in (with its reason's code
only) are recorded. Every retrieval of a disk recovery key is recorded
with the administrator, the key's short ID and the reason given
(ADR-0070); audit events never contain a key. Dashboard sessions are
kept in the Control Plane's memory as hashes, for 8 hours by default, and
end when the person signs out or the service restarts; no ID token is
stored. On the
device, `boswas-device commands` and the Compatibility Manager's activity
list show the remote commands that were run.

## Explicit non-goals

Boswas OS does **not** and will not implement:

- keystroke logging (the screen reader a person turns on receives the
  keystrokes to read them aloud, ADR-0068; it is the person's own tool and
  nothing is recorded or sent)
- screen capture or screen recording by the system, by administrators or
  by the Control Plane (the user's own screenshots, and capture by a
  program the user allows each time, are functions of the desktop: see
  [The desktop](#the-desktop-what-stays-in-the-users-home))
- silent inspection of personal files or browsing
- logging of the commands users type (the audit rules exclude `execve` on purpose)

## Rules for any future monitoring

Any future collection must be:

1. documented in this file **before** it ships;
2. controlled by Boswas policy (visible in `boswas policy status`);
3. limited to the stated purpose and minimal fields, with defined retention;
4. readable only by roles with a need, with every administrator access
   itself recorded in the audit trail.

## Local logs

- **Journal:** persistent, capped at 1 GB and 90 days.
- **Audit log:** `/var/log/audit`, root-only, rotated by auditd.
- **Firewall:** dropped inbound connection attempts are logged rate-limited,
  as packet headers only (no payload).
