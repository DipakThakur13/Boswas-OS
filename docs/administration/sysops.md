# boswas-sysops: the privileged helper

`boswas-sysops` is the only Boswas component that changes the system as root
on behalf of a desktop user. Boswas Control Center (software, updates,
storage, hardware, Android, Access work or school and Device encryption
pages), the compositor (Switch user) and `boswas-android` start it as

    pkexec /usr/libexec/boswas/sysops <operation> [arguments...]

The interface (operations, JSON Lines events, result codes, exit statuses,
cancellation) is specified in
[docs/architecture/platform-contracts.md](../architecture/platform-contracts.md),
section 1. This page covers administration and the security design.

## Security design

| Property | How |
|----------|-----|
| No standing privilege | Not setuid, no daemon, no D-Bus service. It runs only for the duration of one pkexec call and refuses to run unless it is root **and** `PKEXEC_UID` is set. |
| Per-operation authorisation | One polkit action per operation (`com.boswas.sysops.<operation>`), selected by pkexec through the `exec.path` + `exec.argv1` annotations (supported by Debian 13's polkit 126). Read-only operations (`firmware-report`, `android-service`, `realm-discover`, `realm-status`, `tpm-status`) and `switch-user` (it changes nothing of the system and acts only in front of the caller's own locked session): active local session. `recovery-key-show`: an administrator's password every time (`auth_admin`). Everything else: administrator password (`auth_admin_keep`). Remote and inactive sessions: never. |
| No arbitrary commands | The operation table in `boswas_sysops/cli.py` is the whole feature set. Child processes come only from `boswas_sysops/runner.py`, from fifteen fixed absolute paths (`realm` and `sssctl` since ADR-0065; `cryptsetup`, `clevis` and `loginctl` since ADR-0070 and ADR-0071), never through a shell, with stdin from `/dev/null` (the exceptions: `realm join` gets the joining account's password through a pipe, and the keyed disk commands, `cryptsetup open --test-passphrase`, `luksAddKey`, `luksKillSlot`, `token import` and `clevis luks bind`, get their key on stdin or a pipe descriptor), a fixed environment and a timeout. Tests enforce all of this (`tests/test_policy_safety.py`). |
| Validated arguments | Package names `^[a-z0-9][a-z0-9+.-]{0,99}(:(amd64\|i386\|all))?$`, at most 50; Flatpak remote names; absolute normalised paths; domain names, account and group names, organisational units and computer names (ADR-0065). |
| Secrets | `realm-join` takes the joining account's password, and `tpm-enroll`, `tpm-reseal` and `recovery-key-rotate` with `--key-on-stdin` take the disk's passphrase or recovery key, as the first line of standard input (at most 1024 bytes). A secret is never in arguments, the environment, messages, results or the log, and is masked in tool output that is passed on; an unexpected error of the disk operations is reported without its text. Only `recovery-key-show` returns a secret, in its result. |
| Signature verification kept | `APT::Get::AllowUnauthenticated=false`; no `--allow-*` option, no dpkg `--force-*` except conffile handling (`--force-confdef`, `--force-confold`). Flatpak remotes carry their signing key; the Waydroid keyring must match a pinned fingerprint. |
| Policy | Every change is simulated first (`apt-get -s`). Refused: installing packages Boswas excludes (the image build's exclusion list), removing protected packages directly or as a side effect (Boswas components, Essential/required packages, kernel, GRUB, shim, cryptsetup, desktop core, security baseline, APT, dpkg). |
| Local packages | `apt-install-local` opens the file without following symlinks, requires a regular file owned by the requesting user (or root), at most 2 GB, starting with the `.deb` magic, copies it into a fresh root-only directory under `/var/cache/boswas/sysops` (0700) and inspects and installs only that copy. The result states that its origin was not verified. Policy `LOCAL_DEB` can turn it off. |
| Locks | Before APT runs, the dpkg/APT lock files are tested with the same fcntl locks dpkg uses; a holder is reported (`LOCKED`, PID and command from `/proc/locks`). |
| Cancellation | Only while nothing has changed (index refresh, downloads, Android image download); the process group gets SIGINT, then SIGTERM, then SIGKILL. During dpkg unpack/configure or image extraction, a cancel request is refused with a warning. |
| Audit | One line per invocation in `/var/log/boswas/sysops.log` (directory 0750, file 0640, `root:adm`): UTC time, requesting UID, operation, arguments (JSON-encoded, so lines cannot be forged), result code. |

## Device policy: `/etc/boswas/apps.conf`

    LOCAL_DEB="allow"           # allow | deny: packages from local .deb files
    FLATPAK_REMOTES="flathub"   # remotes an administrator may enable
    ANDROID_RUNTIME="allow"     # allow | deny: Waydroid installation

Any value other than `allow` counts as `deny`. The file is a conffile of the
`boswas-sysops` package.

## Pausing automatic updates

| Operation | Who | What |
|-----------|-----|------|
| `update-pause YYYY-MM-DD` | administrator; never an AI agent | Automatic updates install nothing until that day (of the device's own time zone): tomorrow at the earliest, 35 days from today at the most |
| `update-resume` | administrator | They install again now |

Control Center's Boswas Update page starts them ("Pause updates", "Resume
updates"). The pause is one file, `/etc/apt/apt.conf.d/99boswas-update-pause`
(0644): an APT drop-in that is read after `21boswas-periodic`, sets
`APT::Periodic::Unattended-Upgrade "0";` and says in keys of Boswas' own
until when, since when and for which user ID. Nothing of Debian's is
edited. While it is there, APT's daily run starts no unattended-upgrade;
the package lists are still refreshed, and `apt-upgrade` (Install Updates
in Settings) and `apt` by hand work as always. `boswas status` shows the
`updates` check as a warning with the day.

**The pause ends by itself.** `boswas-update-resume.timer` (daily, just
after midnight, `Persistent=true`) and `boswas-update-resume.service` (also
at every start of the device, before APT's own daily units) run
`/usr/libexec/boswas/update-resume`, which removes the file when its day
has come. The safe side is updates on: a file that is a link, that is not
root's or that others may write, that holds anything but the four settings
and comments, whose day is no date, or whose pause is longer than 35 days
or began in the future, is removed as well, and a pause the unit ended is
a line in `sysops.log` (`op=update-resume-due`). To end a pause by hand:
`pkexec /usr/libexec/boswas/sysops update-resume`, or delete the file.
An administrator who wants no pausing on a device that is not managed can
deny the polkit action `com.boswas.sysops.update-pause` with a local rule.

**A managed device.** The signed policy's `security.max_update_pause_days`
(0 to 35; 0 means never) reaches the device as `MAX_UPDATE_PAUSE_DAYS` in
`/var/lib/boswas/agent/managed-security.conf`. `update-pause` then refuses
a longer pause (`NOT_ALLOWED`), Control Center offers only what is allowed
and says whose limit it is, and a pause that is longer than a limit that
arrived later ends when the policy is applied (the device agent starts the
unit). A policy file that cannot be relied on, or a value that is no
number from 0 to 35, allows no pause. The limit is for one pause: an
administrator of the device can pause again after it ended, with the
password each time; the Control Plane sees the `updates` check as a
warning for as long as a pause holds.

**AI agents** cannot ask for `update-pause`: the Agent Connector refuses
it, agent-sysops refuses it as root whatever the device's policy says, a
plan cannot hold it, and there is no polkit action for it in
`com.boswas.agent.policy`. It is the one operation whose whole effect is
that the device gets no security updates for weeks; the precedent is the
operations that show or take a secret. `update-resume` is allowed to an
agent, with the administrator's password, like `apt-upgrade`.

## Work and school domain (ADR-0065)

`realm-discover DOMAIN`, `realm-status`, `realm-join DOMAIN USER
[--computer-ou=DN] [--computer-name=NAME]`, `realm-leave DOMAIN` and
`realm-permit DOMAIN all|none|listed user:NAME|group:NAME...` drive
realmd, SSSD and adcli; Control Center's Accounts > Access work or school
starts them. The software comes with `boswas-identity`, which realmd never
installs itself. A join writes, besides realmd's own configuration:

| File | Mode | What |
|------|------|------|
| `/etc/sssd/conf.d/50-boswas-DOMAIN.conf` | 0600 | Cached credentials (offline sign-in for `OFFLINE_SIGN_IN_DAYS` days; 5 failures, then 5 minutes), homes always `/home/user@domain` (`override_homedir`), Group Policy logon rights for the login and lock screens (Active Directory), InfoPipe for `realm-status` |
| `/etc/firefox-esr/boswas-sso.js` | 0644 | Kerberos sign-in in Firefox ESR to the domain's https sites only (`https://DOMAIN`; where Firefox ESR is installed) |
| `/var/lib/boswas/identity/domain.conf` | 0644 | The domain's name for the login screen and Control Center |

`realm-leave` removes these three only where they carry the helper's
mark; the computer account stays in the directory until an administrator
deletes it there. A failed join says why in `data.reason` (credentials,
permission, clock, unreachable, packages, already-joined, unsupported,
other). The contract is in `platform-contracts.md`, section 1.

Since the internal security review of round 8: what the domain controller
reports (the domain's and the realm's names, the server software) is
validated, and a join goes ahead only when the discovered domain is the
one typed (a controller's host name typed instead of the domain is
refused, with a message naming the domain to type). **How long people can
sign in without the network** is `OFFLINE_SIGN_IN_DAYS` in
`/etc/boswas/identity.conf` (a conffile of `boswas-identity`; 30 by
default, counted from the last sign-in or unlock while the domain could
be reached; 0 means no limit, as Windows' cached sign-ins; an invalid
value means 30, with a warning). It is written into the SSSD drop-in when
the device joins: to change it on a joined device, leave and join again.

## Device encryption (ADR-0070)

| Operation | Who | What |
|-----------|-----|------|
| `tpm-status [--check-tpm]` | active session | The encryption of the system disk (`/var/lib/boswas/disk/state.json`); `--check-tpm` asks the TPM to unseal now |
| `tpm-enroll [--remove-passphrase] [--key-on-stdin]` | administrator | TPM unlock on: a recovery key when there is none, then a TPM protector sealed to the policy's PCRs; with `--remove-passphrase` the passphrases go |
| `tpm-reseal [--key-on-stdin]` | administrator | Seal the TPM protector again to the current Secure Boot state (after a firmware or Secure Boot change made a boot ask for the recovery key) |
| `recovery-key-rotate [--key-on-stdin]` | administrator | A new recovery key replaces the old one; the device agent escrows it |
| `recovery-key-show` | administrator, every time | The recovery key, to write down, print or save to a removable drive |

The device keeps a root-only copy of its recovery key on the encrypted disk
(`/var/lib/boswas/disk/private/recovery-key.json`), so the operations need
no typed key; without it they answer `NOT_ALLOWED` (`reason`
`key-required`) and take the disk's passphrase or recovery key on standard
input (`--key-on-stdin`). Every change adds and verifies the new protector
before an old one goes; one change at a time (`LOCKED`).

The policy is `/etc/boswas/disk-encryption.conf` (a conffile):
`TPM_PROTECTOR` (`auto`, the default, seals at the first boot after the
installation; `off` keeps the installer's passphrase), `TPM_PCRS` (`"7"`;
add 4, 9 or 14 for a stricter binding, at the price of the recovery key
after boot loader or kernel updates until the protector is sealed again)
and `INSTALLER_PASSPHRASE` (`remove` or `keep`). A signed Control Plane
policy's `security.tpm_pcrs` wins over the local `TPM_PCRS`. A change
applies at the next sealing (`tpm-reseal`).

Two root units, started without a person: `boswas-disk-encryption.service`
(every boot: finishes the installation's set-up, seals the TPM protector
and removes the installer's passphrase, writes the state) and
`boswas-recovery-key-rotate.service` (started by the device agent after an
administrator retrieved the escrowed key). The installer's late step is
`/usr/lib/boswas/installer/disk-protect`.

**After the recovery key was needed at boot** (the boot screen asked for
it; the desktop says so after sign-in): if the firmware or Secure Boot was
changed on purpose, run Control Center's "Seal again" or `pkexec
/usr/libexec/boswas/sysops tpm-reseal`; if not, find out why before
sealing again, because the TPM refuses exactly when the start-up changed.

## Switch user (ADR-0071)

`switch-user` (no arguments) is started by the compositor after it locked
the session for Switch user (`[switch_user] command`). It refuses
(`NOT_ALLOWED`) unless logind's session in front of seat0 is the caller's
own local, active, graphical session and locked (LockedHint), and then
starts `boswas-switch-greeter@N.service` (N 1 to 4; `LOCKED` when four
login screens run): a second greetd on the next free virtual terminal. A
slot whose login screen failed is reset first.

## Commands as root for AI agents: `agent-root` (ADR-0078)

`/usr/libexec/boswas/agent-root` runs one command as root that an AI agent
asked for through the Boswas Agent Connector (`boswas mcp`,
`run_root_command`) and the person allowed. It is the one program of the
package that runs a command it did not choose itself, and is kept apart from
`sysops` (nothing else imports it; the safety tests check that, its single
`Popen` and its polkit action):

| Property | How |
|----------|-----|
| Authorisation | Its own polkit action, `com.boswas.agent.root-command`: the administrator's password **every time** (`auth_admin`, never kept), and the prompt shows the whole command line; remote and inactive sessions get nothing |
| Policy | `/etc/boswas/agents.conf`: `AGENTS="allow"` and `ROOT_COMMANDS="allow"` are checked again as root; anything else refuses (exit 77). The shipped file says `ROOT_COMMANDS="deny"` (ADR-0100) |
| The command | A program and its arguments, never a shell line: an absolute path, or a name found in `/usr/sbin`, `/usr/bin`, `/sbin`, `/bin`; at most 64 arguments of 4096 bytes, no NUL |
| The program | Root's own (ADR-0100): on the way from `/` to it, as the path was given and through every link on that way, each folder and the file itself must belong to root and be writable by nobody else. A script in a home folder or in `/tmp`, a link there to a program of the system, or a program under `/usr/local` (which the group `staff` may write) is refused (exit 77, `NOT_ROOTS_PROGRAM` in the log). The file found on that way runs under the name it was asked for by (`reboot`, `mkfs.ext4` and others are links to one program). One that cannot be started is `NOT_STARTED` in the log (exit 64) |
| How it runs | Standard input `/dev/null`, a fixed environment (`PATH`, `LANG=C.UTF-8`, `HOME=/root`, `DEBIAN_FRONTEND=noninteractive`), in `/`, in its own session, at most 30 minutes, then it and everything it started are stopped; what it leaves running with its output still open is stopped when it ends |
| Output | Read as it comes, the last 256 KiB of each stream kept (a command that prints without end fills no memory) |
| Stopping | A line `cancel` on agent-root's standard input stops the command and everything in its session (ADR-0101): the connector writes it when the person turns AI agents off or the agent takes its request back. One that already waits when agent-root begins means the command is never started. The end of input is not a cancel, and a terminal is not listened to. The device's policy is read again every two seconds while the command runs; once it no longer allows commands as root, the command is stopped |
| Result | One JSON object: `exit` (the command's own; 124 at the time limit, 130 when stopped), `stdout`, `stderr`, `truncated`, `timed_out`, `stopped` (`""`, `"asked"` or `"policy"`), `seconds`. agent-root ends with 0 once the command ran; the connector reads `exit` and reports a failure as one |
| Audit | One line in `/var/log/boswas/sysops.log` per run (operation `agent-root`, the uid, the command, the exit code, `STOPPED_ASKED` or `STOPPED_POLICY`, or the refusal) |

It is off as shipped. The password prompt shows the command; it does not
limit what the command does as root, and the arguments are not checked (a
shell run on a script is visible in the prompt, and still runs it). Turning
it on for a device is its administrator's decision: `ROOT_COMMANDS="allow"`
in `/etc/boswas/agents.conf`. `AGENTS="read"` or `"deny"` limits agents
further.

The policy file is read strictly, here and by `boswas mcp`: what it does not
say is not allowed, and a file that cannot be relied on (a line that is
neither a comment nor `KEY="value"`, a value a setting does not have, a
setting made twice, a control character other than tab and the line end,
text that is not UTF-8, more than 64 KiB) allows nothing. Settings of a
newer version are left alone.
`boswas agents` tells the person which line is wrong.

## Flatpak remotes

No Flatpak remote is enabled by default. `flatpak-remote-enable flathub` adds
Flathub system-wide from the definition shipped in
`/usr/share/boswas/sysops/flatpak-remotes/flathub.flatpakrepo`; users then
install applications per user (`flatpak --user`) without the helper.

The shipped definition is the unmodified file published at
`https://dl.flathub.org/repo/flathub.flatpakrepo` (fetched 2026-11-12, SHA-256
`3371dd250e61d9e1633630073fefda153cd4426f72f4afa0c3373ae2e8fea03a`). Its
embedded key was checked by importing it into a throw-away GnuPG home in the
Debian 13 builder container (`gpg --show-keys --with-fingerprint`):

    pub   rsa4096 2017-06-16 [SC] [expires: 2027-06-14]
          6E5C 05D9 79C7 6DAF 93C0  8135 4184 DD4D 907A 7CAE
    uid   Flathub Repo Signing Key <flathub@flathub.org>

This is the fingerprint Flathub publishes for its repository signing key. The
package tests recompute it with the helper's own OpenPGP parser. **The key
expires on 2027-06-14**: refresh the definition from Flathub before then.

## Android runtime

`android-runtime-install` reads `/usr/share/boswas/android/runtime.conf` and
`/usr/share/boswas/keyrings/waydroid.gpg` (both shipped by `boswas-android`),
checks that the keyring holds exactly one primary key whose fingerprint equals
`KEY_FINGERPRINT`, checks for binder support in the running kernel, then
writes the repository (deb822, `Signed-By` the shipped keyring), an APT pin
that lets only `ALLOWED_PACKAGES` come from that origin, and the binder module
configuration; it installs `waydroid`, loads `binder_linux` and turns off
automatic start of `waydroid-container.service`. If anything fails before
`waydroid` is installed, the files it created are removed again.
`android-init` downloads only the `VANILLA` image: Google components are never
requested.

Waydroid's own desktop entries are hidden after installation. Its launcher and
"Initialize Waydroid" dialog would offer an Android system with Google apps,
and its APK handler (`waydroid app install %f`) would skip Boswas's APK
inspection. The waydroid package's files are not modified. For each
`/usr/share/applications/*.desktop` that `dpkg -L waydroid` lists, sysops
writes an entry with the same name and `Hidden=true` to
`/usr/local/share/applications/`, which comes earlier in `XDG_DATA_DIRS`. The
written paths are recorded in `/var/lib/boswas/android/hidden-desktop-entries`.
`android-runtime-remove` deletes exactly those entries, and only while they
still carry the sysops marker. A file there that sysops did not write is never
touched. `android-init` refuses with `NOT_ALLOWED` when `waydroid.cfg` is
already configured for a GAPPS image (for example by Waydroid's own dialog
before the entries were hidden).

## Troubleshooting

| Symptom | Meaning |
|---------|---------|
| pkexec exits 126 | authentication dismissed or failed |
| pkexec exits 127 | not authorized (remote/inactive session) or helper missing |
| `LOCKED` | another package manager (often `unattended-upgrades`) is running; wait |
| `NETWORK` | a download failed; `apt-refresh` lists the sources that failed in `data.errors` |
| `UNTRUSTED` | a repository signature or a pinned key did not verify; nothing was installed |
| `NOT_ALLOWED` | Boswas policy (excluded/protected package, `apps.conf`); `realm-join` while the device already belongs to a domain, or when the domain found is not the one typed; a disk operation without a key (`key-required`) or with a wrong one (`key-wrong`); `switch-user` when the session in front is not the caller's own locked one |
| `UNSUPPORTED` | e.g. `realm-join` for a server that is neither Active Directory nor FreeIPA, or with software missing (`data.missing_packages`); `tpm-enroll` without a TPM 2.0 or on a disk that is not LUKS2 |
| `LOCKED` (disk, switch user) | another device-encryption change is running; four Switch user login screens are open already |

Every invocation is in `/var/log/boswas/sysops.log`.
