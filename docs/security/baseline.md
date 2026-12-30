# Boswas OS v1 security baseline

Implemented by the `boswas-security` package, the installer preseed and the
image manifest, and for the desktop by `boswas-desktop` and
`boswas-bootsplash` (see [Desktop security model](#desktop-security-model)).
`boswas security status` reports each control on a device.
Results are a **local self-assessment**, not remote attestation.

## Controls

| Control | v3 alpha implementation | Status check | Alpha level |
|---------|-------------------------|--------------|-------------|
| Boot chain | Debian-signed shim → GRUB → kernel. The ISO boots with Secure Boot enforced. A signed Control Plane policy can require Secure Boot (`security.require_secure_boot`, ADR-0070) | `secure-boot` | WARN if disabled (required for production); **FAIL** on an installed system when the signed policy requires it and it is off (or the boot is legacy BIOS, or the variable cannot be read) |
| Hardware root of trust | TPM 2.0: seals the key of the system disk's TPM protector (clevis, PCR 7 in the sha256 bank; PCRs 4, 9 and 14 can be added by local configuration or signed policy), so the disk unlocks at boot without a passphrase (ADR-0070). Not used for the device's own key or for attestation | `tpm` | PASS when a TPM protector unlocks the system disk; WARN when there is no TPM 2.0, when it is not used for the disk, or when the last boot needed the recovery key |
| Disk encryption | Installer policy: guided LVM inside LUKS2 (cryptsetup default), passphrase asked interactively. Since ADR-0070 like BitLocker: the installer adds a 48-digit recovery key in its own keyslot and shows it once; the first boot seals a TPM protector and removes the installer's passphrase (policy); a root-only copy of the recovery key stays on the encrypted disk; on a managed device the key is escrowed to the Control Plane, encrypted to its escrow key | `disk-encryption` | **FAIL** if root is not encrypted; WARN on LUKS1, without a recovery key, or on an enrolled device whose recovery key is not escrowed |
| Host firewall | nftables: inbound default drop, forward drop, outbound allowed; rate-limited drop log. Since ADR-0067 it accepts the answers of printer and scanner discovery from the local link only: multicast DNS answers (not queries) to 224.0.0.251 and ff02::fb, unicast mDNS answers with a TTL or hop limit of 255, and WS-Discovery replies to a port that sent a probe in the last 10 seconds; other hosts' mDNS queries are dropped, so the device answers none. Since the security review of round 8: WS-Discovery replies only from private and link-local addresses (`LOCAL_NET4`, `LOCAL_NET6`), probe ports recorded only from 32768 up, and every discovery rule only on Ethernet-like interfaces (`meta iiftype ether`: Ethernet, Wi-Fi, bridges, VLANs, tap), never through a tun, WireGuard or PPP tunnel | `firewall` | **FAIL** if inactive |
| Mandatory access control | AppArmor (Debian kernel default LSM) with Debian's shipped profiles | `apparmor` | **FAIL** if disabled or profiles not loaded on an installed system. WARN in the live session: Debian skips profile loading on live media |
| Audit | auditd + rules for identity, privilege and security-config changes, kernel modules, time | `audit` | **FAIL** if inactive |
| Remote access | No SSH server installed. A fresh install of openssh-server is not enabled automatically (systemd preset). If provisioned: keys only, no root, 3 tries | `ssh-server`, `ssh-hardening` | WARN if running; `ssh-hardening` **FAIL** for root or password logins (ADR-0069) |
| Administrative access | Root locked by the installer. The installer-created user is in `sudo`; sudo with password, `use_pty`, 5-minute timestamp. No NOPASSWD, no hidden accounts | `root-account` (as root) | WARN if root has a password |
| Passwords | pam_pwquality: min 12 chars, 2 classes, dictionary and username checks, enforced for root. For a password an administrator sets for another user in Control Center > Accounts > Your info & other users, which does not pass PAM, the dialog applies the length and class rules itself and nothing more (see [System applications and Settings](#system-applications-and-settings)) | `password-policy` | WARN if weaker (ADR-0069) |
| Screen lock | Owned by the compositor (ADR-0028): locks after at most 10 minutes without input, before suspend and hibernate, and on Super+L. The maximum is a `[policy]` value that a user's configuration cannot raise. A crashed lock screen leaves the session locked and blank | `screen-lock` | WARN if the lock is off or users may turn it off |
| Desktop isolation | The compositor offers ordinary applications the application protocols only: no window list, no clipboard control, no panels or overlays, no input injection. Privileged protocols go only to programs the compositor starts itself; sandboxed clients never get them (ADR-0026). A program gets pictures of the screen only after the user has allowed it in a dialog of the shell, and a mark on the taskbar shows while it may (ADR-0037). X11 applications share one X server and are not isolated from each other (ADR-0034) | test suite | (none) |
| Login | greetd with the Boswas greeter, which runs as the unprivileged user `_greetd`; authentication by PAM in greetd. No automatic login on installed systems; text-login fallback (ADR-0030) | test suite | (none) |
| Boot screen and disk passphrase prompt | `boswas-bootsplash` (ADR-0029): root-only control socket with peer check; after start-up `no_new_privs`, a Landlock domain and three capabilities; the passphrase is wiped after use and never logged. Falls back to the text console. When the TPM did not unlock the disk it asks for the recovery key (digits only, its key ID shown) and wipes it the same way (ADR-0070) | test suite | (none) |
| Kernel hardening | kptr/dmesg restrict, no unprivileged BPF, ptrace scope 1, no kexec, restricted SysRq, no ICMP redirects, no core dumps of set-user-ID programs. **User namespaces stay enabled** (Flatpak and browser sandboxes) | `kernel-hardening`, `core-dumps` | WARN on any difference (ADR-0069) |
| Time | systemd-timesyncd | `time-sync` | WARN if no time service runs (ADR-0069) |
| Updates | unattended-upgrades: daily, Debian-Security origin only, no automatic reboot. An administrator can pause the automatic run for at most 35 days in Settings > Boswas Update (`boswas-sysops update-pause`); it resumes by itself on its day, and a signed policy can shorten the longest pause or forbid pausing (`security.max_update_pause_days`) | `updates` | WARN if disabled, paused (with the day it ends) or lists >7 days old |
| Repository trust | Only Debian archive sources signed by the Debian archive keyring. live-build's unsigned boot-medium source is removed by the installer (`preseed/late_command`). The Boswas repository, once its key and server exist, only through `/etc/apt/sources.list.d/boswas.sources`, `Signed-By` the Boswas archive key and HTTPS, written by `boswas-apt-sources` (ADR-0069; until then no Boswas source is written) | `apt-trust` | **FAIL** for any `trusted=yes` source on an installed system; INFO for the boot medium in the live session |
| Logging | Persistent journal, 1 GB / 90 days maximum | (none) | (none) |
| Removable media | Policy file and reporting only (`MODE=allow`) | `usb-policy` | INFO, not enforced |
| Windows applications | `boswas-winapp`: one prefix per application, never as root, bubblewrap sandbox (no home, D-Bus, other prefixes; network and devices only when granted), `boswas-winapp` AppArmor profile enforced or nothing runs, catalog statuses incl. `blocked`, fail-closed policy ([details](../compatibility/README.md#security-model)). The profile attaches only to `/run/boswas-winapp/winapp-exec`, where bubblewrap binds the runner inside the sandbox (since the security review of round 8). Wine's loaders started outside the sandbox are denied by the `boswas-wine-direct` AppArmor profile unless the policy's `DIRECT_WINE` is `allow` (ADR-0069); this stops casual use, not a determined user (see Known gaps) | `winapp-confinement`, `wine-direct` (as root) | WARN if a profile is not enforcing on an installed system, or direct Wine is allowed |
| Device management | `boswas-device-agent.service` sandboxed (ProtectSystem=strict, one capability, no new privileges, system-call filter). Control Plane traffic over mutual TLS with a pinned CA. Only typed commands, no remote shell (ADR-0019). Policies Ed25519-signed and verified before use; they can never disable AppArmor (ADR-0020). Local API authorised by kernel peer credentials. Privacy allowlists on every message. Device certificates renewed over mutual TLS with a new key after two thirds of their life; the Control Plane's audit trail has signed checkpoints (ADR-0069). Standalone without a Control Plane ([details](../device-management/README.md)) | `agent`, `enrollment` (informational) | (none) |
| Endpoint detection and response | No EDR product is shipped; the agent the organisation requires (signed policy or `/etc/boswas/edr.conf`) must be installed and running ([edr.md](edr.md), ADR-0069) | `edr` | **FAIL** if required and missing or stopped; INFO when none is required |
| Work and school accounts | Optional domain membership through realmd, SSSD and adcli, joined by an administrator through `boswas-sysops` (ADR-0065); see [Work and school accounts](#work-and-school-accounts) | (none) | (none) |
| Service minimisation | Network-listening and unmanaged-install software pinned out of the image: KDE Connect, Discover/PackageKit, cups-browsed, openssh-server, fingerprint PAM; since ADR-0067 also system-config-printer (whose udev part adds USB printers as root) and notification-daemon, and since ADR-0073 every package that provides notification-daemon (a second notification server beside the shell's; the image check fails on any). CUPS, avahi-daemon, ipp-usb and pcscd are on the image since ADR-0067; the firewall keeps them unreachable from the network except for the discovery answers above. The replaced desktop is pinned out as well (Plasma shell and session, KWin, SDDM, System Settings, Plymouth). The only X server is Xwayland, started by the compositor for the session, without an abstract socket (ADR-0034) | test suite | (none) |

Compliance states:

- `COMPLIANT`: every scored check passes.
- `COMPLIANT_WITH_WARNINGS`: no failures, but WARN or UNKNOWN results.
- `NON_COMPLIANT`: at least one FAIL. `boswas status` exits with code 1.

## Principles

- **No security through obscurity.** Every control is a documented file in
  this repository and on the device.
- **No backdoors.** No hidden administrator, shared password, embedded key or
  remote-access service. Administrative access is the explicit sudo group
  created by the person installing the device.
- **No secrets in images or Git.** `device.conf` holds identifiers only;
  credentials will live in the TPM / OS secret store (Phase 4+).
- **Untrusted installers never run as root.** `boswas-winapp` refuses root
  and runs Windows installers as the user, in per-application prefixes,
  sandboxed and AppArmor-confined.
- **Upstream first.** Debian mechanisms only; no Debian file is modified (see
  ADR-0006).

## Desktop security model

The desktop is the native Boswas desktop (ADR-0026 to ADR-0038): a Wayland
compositor, a shell with the session's services, a lock screen, a login
screen and a boot screen, all written in Rust. In the shipped code
`unsafe` is confined to seven audited files, and the static test stage
fails if it appears in any other.

### What an ordinary application cannot do

An application that connects to the compositor (any Qt, GTK, Wine or
Android window) is an ordinary client. It cannot:

- **read the screen** or the contents of another window without the
  user's say. The screen-capture protocol (`wlr-screencopy`) is offered
  to programs outside a sandbox, but a program gets its first picture
  only after the user has answered the shell's question, see
  [Screen capture](#screen-capture).
- **see which windows exist**, their titles or their applications: the
  window list is offered to the shell only.
- **receive keys or pointer events meant for another window.** A focused
  client may ask to receive the window-management shortcuts itself (a
  remote desktop or a virtual machine); Super+L, Ctrl+Alt+Del (ADR-0062),
  Super+Ctrl+Enter (the screen reader, ADR-0068) and virtual-terminal
  switching always stay with the compositor. The one program told about
  keys outside Wayland is the screen reader the compositor itself started,
  see [Screen reader](#screen-reader).
- **see what lies behind its window** through the background blur
  protocol (`ext-background-effect-v1`, ADR-0063), which every client is
  offered, sandboxed ones included: it asks the compositor to blur what
  lies behind the client's own surface, the compositor draws that, and
  the client receives no pixels.
- **inject input**: there is no virtual pointer protocol, and the
  virtual-keyboard and input-method protocols are offered only to the
  input method the administrator configured (none is shipped). The
  compositor itself sends a key stroke in one case: when the shell asks
  with the trusted `paste` command after the user chose an item of the
  clipboard history or the emoji panel, the window that has the keyboard
  gets Ctrl+V (Ctrl+Shift+V in a terminal). The command names no keys,
  is refused while the session is locked and on the public socket, and
  is dropped if the focus moved (ADR-0058).
- **read or replace the clipboard in the background**: it gets the
  selection only while it has keyboard focus. Clipboard control is offered
  to the shell only, which keeps the clipboard history with it: in memory,
  never what a password manager marks as secret, never while the session
  is locked (ADR-0058, `docs/security/privacy.md`).
- **draw panels or overlays**, or become the lock screen: layer shell and
  session lock are offered to the shell only.
- **take focus without the user**: an activation request is honoured only
  with a token from the client that currently has focus. Any other
  request marks the window as wanting attention.
- **move or resize itself without a press** from the user, or position
  itself on the screen at all.
- **unlock the session, list windows, take a screenshot or end the
  session through the control socket**: a connection to the socket file
  gets `version`, `lock`, `reload-config`, `outputs` (the monitors and
  their modes, which every client sees anyway) and `capture`, which only
  opens the shell's capture screen for the user. A static test pins this
  set.

Windows and Android applications reach the screen through the same
interfaces and get no extra rights.

### X11 applications

The session has an X server again (Xwayland, ADR-0034). It is an
unprivileged client of the compositor: it gets no privileged protocol
and is not offered screen capture, and it has no abstract socket. But
X11 itself does not separate its clients:

- applications connected to the X server can see each other's windows
  and input, and inject input into each other. They cannot see Wayland
  applications;
- the X server is given the clipboard of Wayland applications only while
  an X11 window has the keyboard, and then every X11 application can
  read it;
- the WinCompat sandbox does not let a Windows application onto that X
  server: where it can give the compositor's Wayland socket it does not
  bind the X11 socket (`boswas_compat/sandbox.py`), so a sandboxed
  application stays an ordinary Wayland client and cannot watch X11
  windows. Wine's Wayland driver on Debian 13 has not been tested.

`[xwayland] enabled = false` in a system file turns the X server off,
and a user's file does not turn it back on (a user can turn it off for
their own session). A device that must never run X11 applications can
also leave the `xwayland` package out.

### Screen capture

- The Print key opens the shell's capture screen: the user sees the
  picture, chooses what to keep and confirms.
- A program that asks the compositor for pictures (a screenshot tool, a
  recorder, the portal back end behind screen sharing) waits until the
  shell has asked "Allow screen capture? NAME wants to see your screen."
  and the user has allowed it. Neither button is the default, Enter
  alone allows nothing, and "Allow" works only after the dialog has been
  visible for a moment.
- The permission covers that program while it keeps capturing and ends
  five seconds after its last picture. A refusal holds for twenty
  seconds. A mark on the taskbar shows while any program may capture; a
  click on it stops them all.
- Nothing is captured while the session is locked, and locking ends
  every permission.
- Sandboxed clients are not offered the protocol; they go through the
  portal.

Limits (ADR-0037): the name in the question is the kernel's name for the
process, which a program can set itself, so the question shows that a
capture starts, not who starts it. An allowed program sees everything on
every monitor. This does not stop a program that already runs unsandboxed
as the user from acting in other ways; it closes the silent, direct way
to the pixels. Capture through the portal has not been tested.

### Services in the shell

The shell runs the session's services (ADR-0035): it is the notification
service, the tray host and the polkit authentication agent, and it talks
to NetworkManager, BlueZ, UPower, logind and the sound server.

- **Input from other programs is not trusted.** Notifications, tray items
  and media players can send anything: values are read by type, text is
  stripped of control characters and bidirectional overrides and cut to
  fixed lengths, markup is removed and not interpreted, image data in
  notifications is dropped unread, tray pictures are size-limited, and
  every list is bounded.
- **Authentication.** Requests are accepted only from the connection that
  owns polkit's bus name. The password is checked by polkit's own setuid
  helper, not by the shell; the copy the shell holds is wiped after it
  was written to the helper. Five wrong answers fail a request. When
  several administrators may authorise an action, the dialog lets the
  person choose which of them authenticates.
- **Network secrets** (ADR-0066). The desktop shell is NetworkManager's
  secret agent: it answers only the current owner of
  `org.freedesktop.NetworkManager`, shows one prompt at a time (eight
  waiting at most, three minutes each), refuses prompts while the session
  is locked, and keeps nothing itself; "Remember" leaves a secret in
  NetworkManager's root-only storage, otherwise it is asked every time.
  Passphrases and secrets are wiped from the shell's memory after use; the
  copy inside the D-Bus message to NetworkManager is not. OpenConnect
  passwords go to `openconnect --authenticate --non-inter` on its
  standard input, with a cleared environment, never in its arguments, so
  a certificate that fails the check ends the sign-in. Profiles that
  Settings saves pass an allowlist of settings and keys, and certificate
  files are read as the user, never through a link, at most 256 KiB;
  content NetworkManager would read as a path (`file://`, `pkcs11:`) is
  refused. 802.1X trusts the system's authorities only together with a
  domain of at least two labels, and editing a saved profile keeps its
  CA certificate unless the person chooses another (security review of
  round 8). Dialogs that something else opened (a network asking for its
  password again, a pairing request, the screen chooser, the capture
  question, polkit) drop every key but Escape for their first 0.7
  seconds.
- **Bluetooth** (ADR-0066). Pairing asks the person: a PIN or passkey is
  typed or shown, numbers are compared, a device or a service is
  authorised. Only BlueZ may ask; one request at a time, 60 seconds each;
  a declined device is refused without a question for 20 seconds. "Pair"
  without a typed code is never the default and works only after the
  dialog was visible for 0.7 seconds. (Before ADR-0066 a device that asked
  on its own was refused.) Since the security review: at most three
  requests nobody asked for are shown a minute, from all devices together,
  none for 20 seconds after one was turned down, and allowing one service
  does not make a device Trusted.
- **The screen chooser** (ADR-0066). Any program of the session may make
  the shell ask which monitor to share; the answer is only one of the
  output names it offered, and the capture question still follows.
- **The lock screen and the login screen** run a restricted set: they
  show the state of the network and the battery, change nothing but the
  volume and the brightness (with the keys, since ADR-0062; the desktop
  shell ignores those keys while the session is locked), own no bus name,
  and register no agent (not the secret, pairing or polkit agent). They show account pictures read only as regular
  files of at most 8 MB, decoded within 8192 pixels on a side; the login
  screen reads only AccountsService's copies.
- **GSettings** (ADR-0062): the desktop shell sets two keys of the user's
  settings (`color-scheme`, `accent-color`) by running `gsettings` with
  fixed arguments, never through a shell, and only when a value differs.
  Settings writes the person's own proxy there when they set one
  (`org.gnome.system.proxy`: mode, hosts and ports, the hosts reached
  directly, a configuration address), with checked values and never a
  user name or password.
- **Settings** gets the same backends through
  `boswas-services-bridge`, which runs as the user and offers no power
  actions, notifications or authentication.

None of this has run against the real daemons; the polkit helper
protocol in particular is tested against a stand-in only.

### Work and school accounts

ADR-0065. A device joins an Active Directory, Samba AD, Microsoft Entra
Domain Services or FreeIPA domain through `boswas-sysops` (`realm-join`,
an administrator's polkit question), never through realmd's own package
installation.

- **The joining account's password** reaches the helper on its standard
  input and `realm join` through a pipe; it is never in arguments, the
  environment or a log.
- **Signing in without the network.** SSSD keeps the credentials of the
  people who signed in (root-only, in its cache); since the security
  review of round 8 they work without the domain for
  `OFFLINE_SIGN_IN_DAYS` (`/etc/boswas/identity.conf`, 30 by default, 0
  for no limit, applied when the device joins), and after five failed
  offline attempts the next one waits five minutes. While offline the
  password is kept in the user's kernel keyring
  (`krb5_store_password_if_offline`).
- **Logon rights.** SSSD's Group Policy check stays enforcing; the login
  and lock screens count as interactive logons. Who may sign in is set
  with `realm-permit` (everyone, listed users and groups, nobody).
- **Homes** of domain accounts are created at the first sign-in with mode
  0700, only below `/home` (`/home/user@domain`, whatever the directory
  says: `override_homedir`), never for a path that contains `/..`.
- **Kerberos single sign-on in Firefox** only to https sites under the
  domain (`https://DOMAIN`), without delegation.
- **What the domain controller reports** (the domain's and the realm's
  names) is validated, and a join goes ahead only when the discovered
  domain is the one the administrator typed.
- **Expired passwords** of domain accounts are changed at the login and
  lock screens through `/etc/pam.d/boswas-password`, which reaches SSSD
  only, so the domain's password rules apply.
- **The dashboard's single sign-on** (Control Plane): OpenID Connect with
  PKCE, RS256 only, every claim checked; sessions in memory as hashes;
  the client secret in systemd's credential store; local operator tokens
  stay as the break-glass access. The audit trail names an operator as
  `oidc:NAME#REF`, REF a hash of the provider's issuer and subject;
  sign-ins in progress are limited per client (security review).

### Screen reader

ADR-0068. The screen reader (Orca, `[screen_reader] command`, system
files only) is the one program that receives keys through the compositor
outside Wayland, through `org.freedesktop.a11y.KeyboardMonitor` on the
session bus. A call is answered only when the caller is the child the
compositor started as the screen reader and has not yet reaped,
identified on every call by the process descriptor the bus daemon took
when the connection was made (`ProcessFD`, dbus 1.16 in Debian 13; since
the security review of round 8), whose process ID reads -1 once the
process that made the connection has ended; everyone else gets
`AccessDenied`. Grabs end when it stops or leaves the bus;
Super+Ctrl+Enter is never grabbed, Super and Ctrl are never granted as
grabbed modifiers, and while the screen reader runs the combination
always stops it. The screen reader starts without the session's Python,
loader, GTK, GIO, GObject introspection, GdkPixbuf and GStreamer
code-path variables, with `PYTHONNOUSERSITE=1`. On the login screen only
the greeter's and the screen reader's own windows are shown.

**Remaining risk, as the review's fix states it:** a program of the user
can still run code inside Orca, through `orca-customizations.py`, a
module in Orca's settings folder (`~/.local/share/orca`, first on its
import path) or a GTK module named in `~/.config/gtk-3.0/settings.ini`,
then start Orca (the shortcut, Settings' switch, the control socket or
`[screen_reader] enabled`) and read every keystroke while it runs, the
lock screen's and polkit's passwords included, as with Orca on GNOME.
Closing it needs the screen reader to run as another account or where
the user's programs cannot write. On the login screen Orca runs as the
greeter's account and hears the password's keystrokes, as GDM's Orca
does.

**The accessibility tree.** Once accessibility is on, the shell publishes
what its surfaces show over AT-SPI (passwords only as bullets, also while
the person has a password shown), and every Qt program publishes its tree
whether or not a screen reader runs (`QT_LINUX_ACCESSIBILITY_ALWAYS_ON`).
AT-SPI does not separate the programs of one user: any of them can read
those trees and move the shell's focus. Since the security review a
screen reader's click on a control that reveals a password or gives
consent (capture, pairing, sharing, polkit, network sign-in) only moves
the keyboard there, and a key presses it only after the person moved
there with Tab or the arrows.

### Printing, scanning and security keys

ADR-0067. Printers are added, removed and their jobs cancelled through
cups-pk-helper, Debian's root D-Bus service for CUPS, which asks polkit:
an administrator for printers and other people's jobs, nobody for one's
own. New printers are never shared. Reading uses CUPS's clients as the
user. What printers and scanners report about themselves is untrusted:
shortened, stripped of control characters, never on a command line except
as a checked value. A token maker's PKCS#11 module is registered for a
user only when the library and its folders are owned by root and writable
by nobody else, and is registered by its resolved path. The firewall's
discovery rule accepts forged mDNS answers from a host on the same link (a
fake printer could collect print jobs) and, for 10 seconds after a probe,
a spoofed WS-Discovery reply from a private or link-local address: the
usual risks of DNS-SD on a local network. Since the security review it
also accepts such replies from a private network behind a router and
over a tap VPN, a local program can open its own dynamic-range port to
LAN hosts sending from port 3702 for 10 seconds or fill the 256-entry
probe set, and a WS-Discovery scanner with a public address on the link
is found only through mDNS.

### Device encryption

ADR-0070. The system disk's LUKS2 volume has a TPM protector (clevis,
PCR 7 by default), a 48-digit recovery key in its own keyslot with a key
ID in a LUKS2 token, and, by default, no passphrase after the first boot.
Keys reach `cryptsetup` and `clevis` only on standard input or a pipe;
they are never in arguments, the environment, a log or a temporary file.
A root-only copy of the recovery key stays on the encrypted root
(`/var/lib/boswas/disk/private/recovery-key.json`); `recovery-key-show`
needs an administrator's password every time. Escrow sends only RSA-OAEP
ciphertext bound to device, volume and key ID; retrieval on the Control
Plane is for administrators, needs a reason, is audited before the key is
released and makes the device replace the key.

**Remaining risks:** with PCR 7 alone the TPM does not check the kernel
or the initramfs, which lies unsigned in the unencrypted `/boot`, so
someone with physical access who can write it can make the next boot hand
them the disk key (adding PCR 9 closes it, and makes every kernel or
initramfs update ask for the recovery key until the protector is sealed
again). Unlock needs no PIN, like BitLocker without one: the disk is
unlocked at boot and the login and lock screens protect it from then on.
Root on the unlocked system can read the stored recovery key. Whoever
holds the Control Plane's escrow private key and its database can read
every escrowed key. Not examined: whether the key's way from a discrete
TPM chip can be read on its bus.

### System applications and Settings

The system applications (`boswas-apps`, ADR-0040) and Control Center are
ordinary clients of the compositor and get no extra rights. Their own
rules: they refuse to run as root; they start other programs with
argument lists and never through a shell; they parse file names, file
contents and terminal output with bounds-checked code and size limits;
Files asks before it starts a program, an executable script or a desktop
entry; the Archive Manager extracts without following symbolic links or
leaving the destination, skips device files, drops set-user-ID bits and
stops at the size of a decompression bomb; deleting goes to the Trash.
Weather's update for the lock screen (`boswas-weather
--update-lock-screen`, ADR-0051) runs from a systemd user timer as a
confined service: it may write only its state and cache directories
(`ProtectSystem=strict`), reaches the network over IPv4 and IPv6 only
(and local sockets for name resolution), and runs with `NoNewPrivileges`,
`PrivateTmp`, `PrivateDevices`, `MemoryDenyWriteExecute`, the
`@system-service` system-call filter and limits on memory and tasks. It
refuses to run as root and fetches nothing unless the user added a place
in Weather.

Control Center changes desktop settings through two interfaces only
(ADR-0041): the service bridge, and the user's layer of the compositor's
configuration, written by its one audited file writer. It never writes
`[policy]` or the trusted programs, and since the compositor checks each
file on its own, a damaged user file cannot remove an administrator's
policy.

User accounts are changed through AccountsService, which asks polkit. A
person's own password goes through `passwd` and PAM. A password that an
administrator sets for someone else is hashed in Control Center as
SHA-512 crypt and passed to the service over D-Bus, never on a command
line. Two limits follow from that path: the hash is not Debian 13's
default scheme (yescrypt), and the password does not pass through PAM.
The dialog therefore reads the device's `pwquality` settings and applies
their minimum length and number of character classes itself (12
characters and two classes with this baseline), and refuses the user
name; the dictionary and other `pam_pwquality` checks are not made on
this path.

Boswas maintains this code itself; Debian's security support covers Qt,
PySide6 and FFmpeg beneath it. None of the applications has run on the
desktop yet, and none has had a security review.

### Who is trusted

- **Programs the compositor starts itself**: `boswas-shell` (taskbar,
  Start, flyouts, wallpaper), `boswas-shell --lock`, on the login screen
  `boswas-shell --greeter`, and an input method if `[input_method]
  command` names one (none is shipped). Each gets a Wayland connection
  and a control descriptor that the compositor created for that one
  process. The input method's connection carries the input-method and
  virtual-keyboard protocols only, and its control descriptor is not a
  trusted one. A program cannot obtain them by connecting to a socket, and
  the shell removes both from the environment of every application it
  starts. Which programs these are is read from the system files only: a
  user's configuration cannot name them. A configured input method has
  the same trust as the shell.
- **Sandboxed clients** (connected through the security-context protocol,
  as Flatpak does) never get privileged protocols, whatever the policy.
- **`policy.privileged_protocols = "all"`** is a development setting that
  trusts every unsandboxed client. It can only be set in the system files
  (`/usr/share/boswas/compositor/compositor.toml`,
  `/etc/boswas/compositor.toml`); the image check fails the build if the
  shipped value is not `"shell"`.

### Lock

- Locking blanks every output and takes input away from applications
  before the lock screen is started. Only a lock client's unlock request,
  sent after PAM accepted the password, ends the lock.
- If the lock screen exits or crashes, the session stays locked and blank
  and the lock screen is started again after three seconds.
- The lock screen checks the password of the user who owns the session
  with PAM service `boswas-lock` (`common-auth`, `common-account`). A
  locked account does not unlock; an expired password of a domain account
  is changed first (new password twice, ADR-0065), that of a local
  account does not unlock. The typed password is kept in
  memory that is wiped, is shown as dots and is never logged. The
  compositor never sees it.
- Any program of the user may lock (`boswas-compositor --send lock`); the
  suspend hook uses that. Nothing but the lock screen unlocks.
- Ctrl+Alt+Del (ADR-0062) opens the shell's security options on the
  desktop: Lock, Sign out, Change a password (which opens Settings),
  Task Manager. The compositor takes the keys before any application,
  also one that has taken the other shortcuts; the screen asks for no
  password and is not a secure attention sequence for signing in, and it
  is not offered on the lock or login screen.
- The lock screen's weather card (ADR-0051) comes from one file, the
  summary Weather writes to `~/.local/state/boswas/weather.json`. The lock
  screen opens it without following a link and without blocking, reads it
  only if it is a regular file of the user of at most 16 KB, and shows
  nothing if any value is missing, of the wrong kind, out of range or too
  long; whatever the file holds, it can still be unlocked. It makes no
  network connection. The card shows the place and its weather to anyone
  at the device; `[lock] show_weather` (Settings > Privacy & security >
  Lock screen) turns it off, and it is a user setting, not lock policy.
- The lock screen's background (ADR-0064) comes from a file the desktop
  shell writes in the user's runtime directory,
  `$XDG_RUNTIME_DIR/boswas-shell-background`: written beside it with
  mode 0600 and renamed over it, never through a link. The lock screen
  opens it without following a link, reads it only if it is a regular
  file whose length is exactly what its header gives (at most 64 MiB of
  pixels, 16384 pixels a side), and makes every pixel opaque; anything
  else is ignored and the background drawn as before. A program of the
  same user can choose the picture behind the lock screen this way, as
  it could set the wallpaper; that is no boundary (ADR-0028). The file
  cannot unlock or show the desktop: the outputs stay blank until the
  lock surfaces arrive, and only the password unlocks.

### Login

- greetd starts the greeter as the system user `_greetd`. The greeter is
  the compositor with `greeter.toml`: no applications, no terminal
  shortcut, no lock, and the greeter as its only trusted program.
- The greeter sends the user name and the password to greetd over greetd's
  socket once and wipes its copy; greetd runs PAM and starts the session as
  the user. "Other user" passes a typed name on as the password database
  knows it (`DOMAIN\name` becomes `name@domain`); an expired domain
  password is changed by the greeter itself, unprivileged, through
  `boswas-password` (ADR-0065).
- Since ADR-0068 every start of the login screen runs a private
  `dbus-daemon` for it (when the greeter's account has no session bus), so
  that Super+Ctrl+Enter can start the screen reader there.
- The shipped `/etc/boswas/greetd.toml` signs nobody in automatically (the
  build fails otherwise). Only the live medium adds an automatic login for
  the live user, at boot.

### Boot screen

`boswas-bootsplashd` runs as root in the initramfs and reads the disk
passphrase from the console keyboard. Its control socket is root-only and
checks the peer. Once the display, the console and the socket are open it
sets `no_new_privs`, enters a Landlock domain limited to the graphics
devices and its runtime directory with no TCP, and keeps three
capabilities. Nothing is parsed from disk at boot: the outlines of the
mark and of the glyphs are compiled in (ADR-0050), and the rasteriser that
draws them is safe Rust. If it cannot start or dies, the passphrase is
asked for on the text console.

### Privileges

- The compositor, the shell and the lock screen run as the logged-in
  user. Graphics and input devices are opened through libseat and logind;
  nothing in `boswas-desktop` is setuid, setgid or carries a file
  capability (checked by the package and image tests).
- Configuration is layered so that policy cannot be relaxed from a user's
  home directory: `[policy]` is read from the system files only.

### State of verification

Tested in the development environment: the trust filtering, the limits of
the public control socket, the lock staying in place across crashed lock
screens, the screen-capture question (end-to-end tests against the real
compositor, headless); the policy layering; the service backends and the
polkit agent against stand-ins of the system daemons; the greeter's
message handling; the boot screen's protocol, sandbox and passphrase path
with Debian's unmodified unlock helper. Round 8 (ADR-0065 to ADR-0069)
added runs against a Samba AD domain controller, a private CUPS, Orca
48.1, apt with signatures and the Control Plane over mutual TLS in the
sandbox. Its second batch (ADR-0070, ADR-0071) ran LUKS2 with a software
TPM and the initramfs script in the sandbox (no device-mapper there, so
no mapping was opened), escrow over mutual TLS, and Switch user up to the
helper's refusal on the headless compositor. **The image, in QEMU only**
(ADR-0072): built from Debian 13 and booted with OVMF's Secure Boot
firmware and a software TPM, it showed greetd's login with PAM, the boot
screen on an encrypted disk (passphrase and recovery-key prompts), the
TPM unlock and the recovery key, neither key nor passphrase in any log,
AppArmor enforcing `boswas-wine-direct`, the shell registering as
NetworkManager's secret agent, and cups-pk-helper activatable. The fixes
made after those boots (ADR-0073) have not been in an image yet. **Not
yet verified:** anything on physical hardware (the DRM and input path, a
real TPM and a vendor's firmware), suspend and resume, a polkit dialog
answered by the shell's agent, a network secret asked for by a real
NetworkManager, BlueZ pairing, a cups-pk-helper call, the portal, a logind
seat and virtual terminals for Switch user, and the confinement of
Weather's update under a real systemd user manager. An internal security review of the first batch found
two high, five medium and fifteen low issues, all confirmed and fixed or
partly fixed, with the remaining risks stated in ADR-0065 to ADR-0069. No
external security review has taken place. The full list is in
[verification.md](../architecture/verification.md).

## Live session

The live ISO session is a demonstration and diagnostics environment. It is
not a managed device. Upstream Debian behaviour differs there:

- **AppArmor:** profiles are not loaded (Debian's `apparmor.service`
  carries `ConditionPathExists=!/run/live/overlay/work`).
- **APT:** the boot medium's package pool is an unsigned APT source.

`boswas status` reports both instead of hiding them. live-config creates the `boswas` user (password
`live`), and nothing is persisted. Administrator rights ask for that password
in the live session too (ADR-0087): live-config's `sudo` and `policykit`
components would give the live user root without one (`NOPASSWD: ALL` and a
polkit rule that approves every action), so Boswas OS's own live-config
component removes both at boot. `sudo` asks for `live` in a terminal, and
polkit actions (Control Center, Boswas Store, the Boswas Agent Connector's
admin tools) show the shell's password dialog. The installed system never
inherits the live user.

## Known gaps (tracked in the roadmap)

- **USB storage:** not enforced.
- **AppArmor:** Boswas profile for Windows applications only (`boswas-winapp`);
  browsers use Debian's profiles.
- **Secure Boot:** required only where a signed Control Plane policy says
  so (then `secure-boot` fails and the device is non-compliant);
  unmanaged devices report it as a warning (ADR-0070).
- **TPM:** seals the disk key; not used for the device's key, attestation
  or a PIN; PCR 7 alone does not check the kernel or the initramfs (see
  [Device encryption](#device-encryption)).
- **Release artifacts:** not yet signed. The tooling exists (a signed
  repository per channel, signed release files, an SBOM; ADR-0069); the
  key ceremony and the repository server have not taken place, so no
  release is signed and devices have no Boswas source.
- **systemd units:** the device agent and the Control Plane are sandboxed;
  the per-user session agent only sets NoNewPrivileges (bubblewrap, which it
  starts through boswas-winapp, needs user namespaces).
- **Device credentials:** the device key is a root-only file, not yet
  TPM-backed. Device certificates last 365 days and are renewed with a new
  key after two thirds of that (ADR-0069); a stolen key and certificate
  can keep renewing until the device is retired, and an expired
  certificate still means re-enrollment.
- **Windows applications:** 64-bit and 32-bit (ADR-0022). The i386
  libraries of wine32 are a second library stack that Debian security
  updates must keep current.
- **Direct Wine use:** Debian's Wine loaders are denied outside the
  sandbox by the `boswas-wine-direct` AppArmor profile unless policy
  allows it (ADR-0069). It stops casual use, not a determined user: three
  routes stay open, Debian's loader started through the dynamic loader
  (`/lib64/ld-linux-x86-64.so.2 /usr/lib/wine/wine64`), user namespaces
  (`unshare` or `bwrap` binding the loader elsewhere, or the runner at
  `/run/boswas-winapp/winapp-exec` with the user's own mounts, which gives
  `boswas-winapp` confinement outside the catalog and policy), and a Wine
  build a user copies in. Closing them needs `noexec` home and temporary
  directories, restricted unprivileged user namespaces, or application
  allow-listing. On the image in QEMU (ADR-0072) AppArmor enforced
  `boswas-wine-direct`: `wine` and `wine64` were denied and the live test
  passed; `boswas-winapp`'s profile attaching to the runner under a real
  bubblewrap has not run (no Windows application ran there).
- **Update channels:** one signing key signs every channel; the channel
  pin (`/etc/apt/preferences.d/boswas-channel.pref`) stops a mirror from
  swapping channels, not a compromise of that key.
- **Desktop, same-user programs:** the trust model separates applications
  from the shell at the protocol level. It is not a boundary against a
  program that runs **unsandboxed as the same user**. The configuration
  is closed to it: `[policy]`, `[shell] command`, `[lock] command` and
  `[input_method] command` (the programs the compositor starts as
  trusted) are read from the system files only and ignored in
  `~/.config/boswas/compositor.toml`.
  But such a program can still edit the user's other files, such as
  `~/.profile`, and attach a debugger to the user's processes where the
  kernel allows it. Confining untrusted programs is the job of the
  sandboxes (Flatpak, WinCompat with AppArmor).
- **Desktop, X11:** X11 applications are not isolated from each other,
  and a Windows application started with `DISPLAY` set is one of them
  (see [X11 applications](#x11-applications)).
- **Desktop, screen capture:** the consent question names a process name
  that a program can choose, and allows all screens or none; the portal
  path is untested (see [Screen capture](#screen-capture)).
- **Desktop, missing controls:** D-Bus screen-saver requests are not
  handled (`loginctl lock-session` is, while the shell runs); no
  fingerprint or smart-card unlock (smart cards are used for signing
  only); no limit on password attempts at the lock screen beyond PAM's
  delay (offline domain sign-ins are slowed by SSSD).
- **Desktop, screen reader and AT-SPI:** see [Screen reader](#screen-reader).
- **External review:** no external security review or penetration test
  has taken place. The project's own reviewers reviewed round 8's first
  batch; its remaining risks are in ADR-0065 to ADR-0069 and in
  [verification.md](../architecture/verification.md#known-not-to-work-or-left-out).
- **Desktop, verification:** the native desktop and the boot screen have
  run from the image in QEMU only (ADR-0072), not on hardware, and the
  shell's services and its polkit agent have not run against the real
  daemons, apart from the secret agent registering with NetworkManager
  (see above). Their Rust
  dependencies come from crates.io without an automated advisory check
  (ADR-0032).
