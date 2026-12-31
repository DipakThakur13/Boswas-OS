# Platform contracts: boswas-sysops, boswas-android, Control Center, Boswas Desktop, device management

The interfaces between the privileged helper, the Android runtime manager and
Boswas Control Center. Each component is tested against this document with
fakes of the others; a change here changes all three.

Section 4 describes the interfaces of the native desktop (`boswas-desktop`,
ADR-0026) that other Boswas components use: its configuration files, its
control socket, the service bridge for Settings (ADR-0035), the design
tokens, the version file, the weather summary that Weather writes for
the lock screen (ADR-0051), the default applications and how the shell
opens files (ADR-0054), the order in which icons are looked up
(ADR-0052), the files of the clipboard history, the emoji panel, the
widgets board and the desktop icons (ADR-0058 to ADR-0060), how a Boswas
application opens a new window (ADR-0061, ADR-0062), the frame
statistics in the log (ADR-0056), the background blur the compositor
offers (ADR-0063), what the shell reads and writes for account
pictures and for GTK programs' dark mode (ADR-0062), the screen reader's
keyboard interface and the shell's accessibility tree (ADR-0068), the
connection prompts of the shell (ADR-0066), and the shortcuts, X11
scaling, graphics devices and Switch user of ADR-0071. Section 5
describes what the Control Plane, the device agent and `boswas status`
added for work accounts, posture, release trust and device encryption
(ADR-0065, ADR-0069, ADR-0070).

## 1. boswas-sysops: the only privileged helper

`/usr/libexec/boswas/sysops` (Python 3, standard library only) performs a
fixed set of system operations as root. It is started by the desktop user's
programs as

    pkexec /usr/libexec/boswas/sysops <operation> [arguments...]

Never setuid, never a daemon, never a shell, never an arbitrary command.

* Runs only as root started through pkexec (`PKEXEC_UID` set); otherwise it
  prints a `result` with code `INVALID_ARGUMENT` and exits 2.
* Every operation has its own polkit action `com.boswas.sysops.<operation>`
  (annotations `org.freedesktop.policykit.exec.path` =
  `/usr/libexec/boswas/sysops` and `org.freedesktop.policykit.exec.argv1` =
  `<operation>`). Read-only operations: `allow_active=yes`; everything else:
  `allow_active=auth_admin_keep`; `allow_any` and `allow_inactive` are `no`.
  Two exceptions (ADR-0070, ADR-0071): `recovery-key-show` returns a secret
  and is `auth_admin` (an administrator every time, never kept), and
  `switch-user` is `yes` like the read-only operations, because it changes
  nothing of the system and acts only in front of the caller's own locked
  session.
* Environment is replaced: `PATH=/usr/sbin:/usr/bin:/sbin:/bin`,
  `LC_ALL=C.UTF-8`, `DEBIAN_FRONTEND=noninteractive`,
  `APT_LISTCHANGES_FRONTEND=none`.
* Each invocation is logged to `/var/log/boswas/sysops.log` (0640 root:adm):
  time, requesting UID, operation, validated arguments, result code. Never
  secrets, never file contents.

### Output: JSON Lines on stdout (UTF-8, one object per line, flushed)

    {"type": "start", "schema": "boswas-sysops/1", "operation": "apt-install", "cancellable": true}
    {"type": "progress", "phase": "download", "percent": 42.0, "message": "Downloading firefox-esr"}
    {"type": "log", "level": "info", "message": "..."}
    {"type": "result", "ok": true, "code": "OK", "message": "One sentence for the user.", "data": {}}

* `phase`: `refresh`, `download`, `install`, `configure`, `remove`,
  `cleanup`, `verify`, `init`, `service`, `inspect`.
* `percent`: number 0–100 or `null` (unknown).
* `level`: `info` or `warning`.
* Exactly one `result` line, always last, also on failure.
* `cancellable` in `start` says whether the operation can be cancelled at all;
  `progress` lines may carry `"cancellable": false` when a non-cancellable
  phase begins (dpkg unpack/configure).

### Result codes and exit status

| code | exit | meaning |
|------|------|---------|
| `OK` | 0 | done |
| `FAILED` | 1 | the operation ran and failed (`data.detail`: last lines of the tool's output) |
| `INVALID_ARGUMENT` | 2 | argument rejected by validation |
| `NOT_ALLOWED` | 2 | refused by Boswas policy (excluded or protected package, policy file) |
| `NOT_FOUND` | 2 | no such package in the configured, signature-verified repositories |
| `UNTRUSTED` | 2 | source not verified (unsigned repository, keyring fingerprint mismatch) |
| `DISK_SPACE` | 1 | not enough free space |
| `LOCKED` | 3 | another package manager holds the dpkg/APT lock (`data.holder`: `{"pid": n, "command": "..."}` when known) |
| `CANCELLED` | 4 | cancelled by the user before anything was changed |
| `NETWORK` | 5 | a download failed (no network, mirror unreachable) |
| `UNSUPPORTED` | 6 | hardware or system cannot run this (e.g. no binder support) |

pkexec itself exits 126 (authentication dismissed or failed) or 127 (not
authorized / helper missing); callers report those as "not authorized" without
reading stdout.

### Cancellation

The caller writes `cancel\n` to the helper's stdin. It is honoured only while
nothing has been changed (APT index refresh, package download, Android image
download); the helper stops the child process and reports `CANCELLED`. During
dpkg unpack/configure it logs a `warning` ("cannot be cancelled while packages
are being installed") and continues. End of stdin is not a cancel request.

**A secret on stdin (`realm-join` only).** `realm-join` cannot be cancelled;
its stdin carries the password of the account that joins the device instead:
the first line, at most 1024 bytes after the line break is removed, no NUL
(read within 120 seconds, at most 4096 bytes in all; nothing read is
`INVALID_ARGUMENT`). The helper hands it to `realm join` through a pipe and
to no other program (`runner._stdin()` refuses a secret for any other
command); it never appears in arguments, the environment, messages, `data`
or `sysops.log`, and is masked in `data.detail` should a tool print it
(ADR-0065).

**A key on stdin (`--key-on-stdin` of `tpm-enroll`, `tpm-reseal` and
`recovery-key-rotate`).** When the device has no stored copy of its
recovery key, these operations answer `NOT_ALLOWED` with `data.reason`
`key-required`, and the caller runs them again with `--key-on-stdin` and
the disk's passphrase or recovery key as the first line of stdin (the same
limits as above; a recovery key may be typed with spaces, dots or dashes
between the groups). The helper checks it against the volume (`cryptsetup
open --test-passphrase`, `NOT_ALLOWED` with `key-wrong` if it opens
nothing) and passes keys to `cryptsetup` and `clevis` only on their
standard input or a pipe descriptor (`@KEY_FD@`, `runner.KEYED`); never an
argument, the environment, a message, `data`, `sysops.log` or a temporary
file. An unexpected error of the five key operations is reported without
its text (ADR-0070).

### Operations (v1)

| operation | arguments | polkit default | notes |
|-----------|-----------|----------------|-------|
| `apt-refresh` | – | auth_admin_keep | `apt-get update`; `data.errors` lists failed sources |
| `apt-upgrade` | – | auth_admin_keep | `apt-get --with-new-pkgs upgrade` (never removes packages); `data.upgraded` |
| `apt-install` | `[--no-recommends] PKG...` (1–50) | auth_admin_keep | names `^[a-z0-9][a-z0-9+.-]{0,99}(:(amd64\|i386\|all))?$`; signed repositories only (no `--allow-unauthenticated`); Boswas-excluded packages refused. `--no-recommends`, first and once, becomes `apt-get --no-install-recommends` (Control Center's printing support: `cups-daemon` recommends the excluded `cups-browsed`; ADR-0061) |
| `apt-remove` | `PKG...` (1–50) | auth_admin_keep | simulated first; refused if it would remove a protected package (`boswas-*`, essential/required, kernel, bootloader, desktop core, security baseline) |
| `apt-install-local` | `/abs/path/file.deb` | auth_admin_keep | policy `LOCAL_DEB` in `/etc/boswas/apps.conf` (`allow` default, `deny`); copied to a root-only directory before inspection; result says it was not verified by a signed repository |
| `apt-clean` | – | auth_admin_keep | `apt-get clean`; `data.freed_bytes` |
| `update-pause` | `YYYY-MM-DD` | auth_admin_keep | Automatic updates install nothing until that day of the device's own time zone: tomorrow at the earliest, 35 days from today at the most, fewer where the signed policy says so (`MAX_UPDATE_PAUSE_DAYS` in `managed-security.conf`; 0, a value that is no number from 0 to 35, or a policy file that cannot be relied on: `NOT_ALLOWED`). Writes the pause file (below). While a pause holds, a new day replaces the old one and the pause still counts from the day it began. `data`: `paused`, `until`, `since`, `by` (the requesting UID), `max_days`. Not for AI agents: agent-sysops refuses it and it has no agent action |
| `update-resume` | – | auth_admin_keep | Removes the pause file, whatever it holds; `data`: `paused` (false), `was_paused`, `max_days` |
| `journal-vacuum` | – | auth_admin_keep | `journalctl --vacuum-size=200M`; `data.freed_bytes` |
| `journal-read` | `[--unit=NAME] [--since=WHEN] [--until=WHEN] [--priority=LEVEL] [--lines=N] [--boot]` | auth_admin_keep | The system journal through `journalctl --output=short-iso`, at most 2000 lines and 256 KiB, the newest kept; `data.lines`, `data.truncated` (ADR-0090) |
| `install-file` | `SOURCE DESTINATION [--mode=0644\|0640\|0600\|0755\|0750\|0700]` | auth_admin | Copies a regular file of the requesting user (at most 16 MiB, not a link) to DESTINATION under /etc, /usr/local or /opt as root:root; never accounts, sign-in, sudo, polkit, APT, /etc/boswas, SSH or the boot; every directory on the way must exist and be root's; every change is recorded in /var/backups/boswas-sysops/ID (the replaced file, or that there was none); `data.destination`, `data.sha256`, `data.replaced_sha256`, `data.undo` (ID) (ADR-0090, ADR-0091) |
| `restore-file` | `ID` | auth_admin | Undoes an install-file or restore-file: the replaced file back with its mode and owner, or the added file removed; refused when the file was changed since; recorded itself, `data.undo` (ADR-0091) |
| `firmware-report` | – | yes | read-only, see below |
| `plan-approve` | `[--minutes=N] OPERATION [ARG...] [; OPERATION [ARG...]]...` | auth_admin | agent-sysops only: the plan (1–20 steps, no argument with a space or `;`) is kept for N minutes (1–60, default 30) in /run/boswas/agent-plans/UID.json; polkit's rule `50-boswas-agent-plan.rules` then passes each step's exact command line once without a password (ADR-0097) Since ADR-0101 an `install-file` or `apt-install-local` step keeps the SHA-256 of its file as it was at the approval (shown by `plan-status` as `input_sha256`), and the step installs only that content: a file changed since is refused with `NOT_ALLOWED`. `agent-plan-check USER COMMAND_LINE PID` writes a grant for the process polkit asks about (`/run/boswas/agent-plans/UID.PID.grant`), which the operation takes; without PID such a step is not let through |
| `plan-status` / `plan-cancel` | – | yes | agent-sysops only: the caller's plan, or ending it (ADR-0097) |
| `flatpak-remote-enable` | `NAME` | auth_admin_keep | NAME must have `/usr/share/boswas/sysops/flatpak-remotes/NAME.flatpakrepo` and be allowed by `FLATPAK_REMOTES` in `/etc/boswas/apps.conf` |
| `flatpak-remote-disable` | `NAME` | auth_admin_keep | |
| `android-runtime-install` | – | auth_admin_keep | see section 2; policy `ANDROID_RUNTIME` (`allow` default, `deny`) |
| `android-runtime-remove` | `[--purge-data]` | auth_admin_keep | removes packages, repository entry, pin, module configuration; `--purge-data` also `/var/lib/waydroid` |
| `android-init` | – | auth_admin_keep | `waydroid init -s VANILLA` (downloads images, verified by Waydroid's checksums; cancellable while downloading). Never GAPPS. |
| `android-update` | – | auth_admin_keep | `waydroid upgrade` |
| `android-repair` | – | auth_admin_keep | stop container, `waydroid upgrade --offline`, reload binder module, start container |
| `android-service` | `start\|stop\|restart` | yes | `systemctl <verb> waydroid-container.service` |
| `realm-discover` | `DOMAIN` | yes | ADR-0065. `realm discover --verbose DOMAIN`; read-only, but it sends DNS and LDAP queries to the domain typed. `data`: the realm's facts (`domain`, `realm`, `server_software` `active-directory` or `ipa`, `client_software`, `configured`, `required_packages`, `login_formats`, `login_policy`, `permitted_logins`, `permitted_groups`), `reachable`, `supported`, `missing_packages` (what realmd lists and dpkg does not have, less `samba-common-bin`, which an adcli join does not use). `NETWORK` when nothing answers |
| `realm-status` | – | yes | ADR-0065. `realm list`, `realm discover`, `systemctl is-active sssd.service`, `sssctl domain-status --online`. `data`: `available` (realmd installed), `joined`, the realm's facts, `reachable`, `sssd_active`, `online` (`null` when unknown), `cache_updated` (time of SSSD's cache file) |
| `realm-join` | `DOMAIN USER [--computer-ou=DN] [--computer-name=NAME]` | auth_admin_keep | ADR-0065. The password is the first line of stdin (above). Discovers first; refuses another domain while one is joined (`NOT_ALLOWED`), a server that is neither Active Directory nor FreeIPA and missing packages (`UNSUPPORTED`). `realm join --verbose --client-software=sssd --user=USER` with `--membership-software=adcli` (Active Directory) or `--server-software=ipa`, then writes the three files below and restarts SSSD. DOMAIN: lower-case DNS name of at least two labels; USER `^[A-Za-z0-9][A-Za-z0-9._$-]{0,63}(@...)?$`; DN `OU=`/`CN=` then `OU=`, `CN=`, `DC=` parts; NAME 1 to 15 letters, digits and hyphens, not only digits, Active Directory only. On failure `data.reason`: `credentials`, `permission`, `clock`, `unreachable`, `packages`, `already-joined`, `unsupported` or `other`; success `data.warnings` lists files or the SSSD restart that failed |
| `realm-leave` | `DOMAIN` | auth_admin_keep | ADR-0065. `realm leave --verbose DOMAIN` (the computer account stays in the directory); removes the three files only where they carry the helper's marker. `data.removed` |
| `realm-permit` | `DOMAIN all\|none\|listed user:NAME\|group:NAME...` (1 to 50 names for `listed`) | auth_admin_keep | ADR-0065. `realm permit --all`, `realm deny --all`, or for `listed` `realm permit [--withdraw] [--groups] --realm=DOMAIN NAME...`, users as `user@domain`. `data`: `login_policy` (`all`, `listed`, `none`), `permitted_logins`, `permitted_groups`. Since the security review the names `realm list` reports must pass the user and group rules before `--withdraw` gets them |
| `tpm-status` | `[--check-tpm]` | yes | ADR-0070. The encryption of the system disk: refreshes and returns the state document (below); `--check-tpm` asks the TPM to unseal each TPM protector now (`tpm_check.result`: `ok`, `refused`, `error`, `no-protector`, `no-tpm`), changing nothing. Root not on LUKS: `data.encrypted` false |
| `tpm-enroll` | `[--remove-passphrase] [--key-on-stdin]` | auth_admin_keep | ADR-0070. Turns TPM unlock on: a recovery key in its own keyslot with its `boswas-recovery` token and stored copy when there is none, then a TPM protector sealed to the policy's PCRs (sha256 bank), unsealed by the TPM before an older one is removed; `--remove-passphrase` then removes the keyslots no token names (only with a stored copy that opens the disk). `UNSUPPORTED` without a TPM 2.0 (`reason` `no-tpm`), when `/` is not on LUKS (`not-encrypted`) or on LUKS1 (`luks1`); `LOCKED` while another change runs. `data`: `key_id`, `short_id`, `recovery_key_created`, `tpm_slot`, `pcrs`, `passphrases_removed`, `state` |
| `tpm-reseal` | `[--key-on-stdin]` | auth_admin_keep | ADR-0070. A new TPM protector sealed to the current PCR values, verified, then the old ones removed (after a firmware or Secure Boot change made the boot ask for the recovery key). `data`: `tpm_slot`, `pcrs`, `replaced`, `state` |
| `recovery-key-rotate` | `[--key-on-stdin]` | auth_admin_keep | ADR-0070. A new recovery key in a new keyslot and token, stored and verified before the old recovery keyslots and tokens are removed; the device agent escrows it. `data`: `key_id`, `short_id`, `slot`, `created_at`, `previous_key_ids`, `state` (never the key) |
| `recovery-key-show` | – | auth_admin | ADR-0070. The only operation that returns a key: `data`: `key_id`, `short_id`, `volume_uuid`, `created_at`, `recovery_key` (48 digits in 8 dashed groups). `NOT_FOUND` with `reason` `no-local-copy` or `stale-local-copy` when the stored copy is missing or no longer opens the disk |
| `switch-user` | – | yes | ADR-0071. Refuses (`NOT_ALLOWED`) unless `loginctl show-seat seat0` names an active session that is the caller's (`PKEXEC_UID`), local (`Remote=no`), on `seat0`, of class `user` and type `wayland` or `x11`, with `LockedHint=yes`; then starts `boswas-switch-greeter@N.service` (N 1 to 4, the first `inactive` or `failed`, a failed one `reset-failed` first; `LOCKED` when all four run) with `systemctl start --no-block`. `data`: `slot`, `session` |

The files `realm-join` writes, each with the marker "Written by
boswas-sysops" (ADR-0065):

| File | Mode | Content |
|------|------|---------|
| `/etc/sssd/conf.d/50-boswas-DOMAIN.conf` | 0600 | `[domain/DOMAIN]` `cache_credentials = True`, `krb5_store_password_if_offline = True`, `override_homedir = /home/%u@%d` and, for Active Directory, `ad_gpo_map_interactive = +greetd, +boswas-lock`; `[pam]` `offline_credentials_expiration = N` (`OFFLINE_SIGN_IN_DAYS` of `/etc/boswas/identity.conf`, default 30, 0 to 3650, 0 meaning no limit), `offline_failed_login_attempts = 5`, `offline_failed_login_delay = 5` (minutes); for Active Directory `[sssd]` `services = nss, pam, ifp` |
| `/etc/firefox-esr/boswas-sso.js` | 0644 | `pref("network.negotiate-auth.trusted-uris", "https://DOMAIN")` (https sites of the domain only); only where `/etc/firefox-esr` exists |
| `/var/lib/boswas/identity/domain.conf` | 0644 | `DOMAIN`, `REALM`, `SERVER_SOFTWARE`, `JOINED` (UTC), as `KEY="value"` lines; read by the login screen and Control Center |

Since the security review of round 8 (ADR-0065) `realm-discover` and
`realm-join` validate the names realmd reports (the domain, the realm, the
server software); `realm-join` refuses (`NOT_ALLOWED`, nothing changed)
when the discovered domain is not the one typed, and passes the validated
typed name to `realm join`. `/etc/boswas/identity.conf` (a conffile of
`boswas-identity`, read when a device joins) holds
`OFFLINE_SIGN_IN_DAYS="30"`; an invalid value means 30, with a warning in
the operation's log.

**A pause of automatic updates.** `update-pause` writes one file and
`update-resume` removes it; the same file is what holds the updates back
and what says until when:

| File | Mode | Content |
|------|------|---------|
| `/etc/apt/apt.conf.d/99boswas-update-pause` | 0644, root | An APT configuration drop-in, read after Debian's and Boswas' own (`21boswas-periodic`): `Boswas::Update-Pause::Until "YYYY-MM-DD";`, `Boswas::Update-Pause::Since "YYYY-MM-DD";` (days of the device's own time zone), `Boswas::Update-Pause::By "UID";` and `APT::Periodic::Unattended-Upgrade "0";`, each once, and `//` comments. APT's periodic run then starts no unattended-upgrade; `Update-Package-Lists` is not changed, so the lists are still refreshed. Read without a password by Control Center (Boswas Update) and `boswas status` |

`/usr/libexec/boswas/update-resume` (root, no arguments, no pkexec; the
same JSON Lines) is started by `boswas-update-resume.service` at every
start of the device (`WantedBy=multi-user.target`) and once a day
(`boswas-update-resume.timer`: `OnCalendar=daily`, `Persistent=true`,
enabled and started when the package is installed), before APT's own
daily units, and only while something is at the file's place. It removes
the file when its day has come, and whenever the file cannot be relied
on, so that the safe side is updates on: a link; a file that is not
root's or that others may write; anything but the four settings and
comments; a day that is no date; a pause of more than 35 days or of more
than the signed policy now allows (`MAX_UPDATE_PAUSE_DAYS`; with 0 or a
policy file that cannot be relied on, any pause); a pause that begins
more than a day after today (the clock was changed). A pause it ended is
a line in `sysops.log` (`op=update-resume-due`, `uid=-`). The device
agent starts the service after it applied a policy, so a limit that
became shorter ends a longer pause at once.

**Device encryption** (ADR-0070). Files of `boswas-sysops`; none of the
world-readable ones holds a key:

| File | Mode | Content |
|------|------|---------|
| `/var/lib/boswas/disk/state.json` | 0644 | `boswas-disk-encryption-state/1`: `encrypted`, `tpm` (`present`, `version`, `device`), `policy` (`tpm_protector`, `pcrs`, `pcr_bank`, `pcrs_source`, `installer_passphrase`, `require_secure_boot`), `last_boot` (`tpm`, `mapping`, `at`, from the record below), `provisioning` (`pending` or `none`), `volume` (`uuid`, `device`, `mapping`, `luks_version`), `protectors` (`tpm`: slot, PCRs, bank; `recovery_key`: slot, `key_id`, `created_at`, `short_id`; the counts `recovery_keys`, `passphrases`, `other`), `local_copy`, and `tpm_check` after `--check-tpm`. Written at every boot and after every operation; read by `boswas status`, Control Center and the device agent |
| `/var/lib/boswas/disk/private/recovery-key.json` | 0600 in a 0700 directory, root | `boswas-recovery-key/1`: `volume_uuid`, `key_id`, `created_at`, `recovery_key`. Read by the helper and, for escrow only, by the device agent (`CAP_DAC_READ_SEARCH`); used only when it is a regular file nobody else can read |
| `/var/lib/boswas/disk/provision-pending` | 0600 | `ATTEMPTS=N`: the first boot after the installation still has to seal the TPM protector (at most three attempts) |
| `/etc/boswas/disk-encryption.conf` | 0644 (conffile) | `TPM_PROTECTOR` (`auto`, `off`), `TPM_PCRS` (`"7"`; 7 always, plus any of 4, 9, 14), `INSTALLER_PASSPHRASE` (`remove`, `keep`); a signed policy's `TPM_PCRS` in `managed-security.conf` wins |
| `/run/boswas-disk/unlock` | 0644 in a 0755 directory | Written by the initramfs: `MAPPING="..."`, `TPM="unlocked\|refused\|absent\|error"`, `AT="UTC time"` |
| `/run/lock/boswas-disk-encryption.lock` | 0600 | One change of protectors at a time (`LOCKED` otherwise) |

The LUKS2 token of a recovery key: `{"type": "boswas-recovery", "keyslots":
["N"], "key_id": "<32 hex>", "created": "UTC time"}`; the boot screen shows
the first 8 hex digits of `key_id` in upper case. TPM protectors are clevis
tokens with the `tpm2` pin. `/usr/libexec/boswas/disk-encryption` (root,
no pkexec; same JSON Lines and log) has three commands: `boot`
(`boswas-disk-encryption.service`, every boot: finishes the installation's
set-up, then writes `state.json`), `rotate-requested`
(`boswas-recovery-key-rotate.service`, started by the device agent:
rotates the key `/var/lib/boswas/agent/recovery-key-rotation.json` names,
if it is still the current one) and `installer-setup` (the installer, the
passphrase on stdin: adds the recovery key and leaves `provision-pending`;
prints the key's ID, never the key). The installer step is
`/usr/lib/boswas/installer/disk-protect`, run by the preseed's
`late_command`.

`boswas-security`'s initramfs script
(`/usr/share/initramfs-tools/scripts/local-top/boswas-tpm-unlock`) handles
crypttab entries of type LUKS2 with the key `none`, no `keyscript` and no
`header` that carry a clevis token: `clevis decrypt` piped into
cryptsetup-initramfs's `unlock_mapping`, and when that fails
`boswas-bootsplash recovery DISK --key-id ID --reason tpm-refused|no-tpm|tpm-error
[--passphrase]`, which the client sends to the boot screen's daemon as the
protocol request `RECOVERY DISK KEYID passphrase|no-passphrase REASON`
(DISK a device-mapper name of at most 64 characters, KEYID 8 upper-case
hex digits; `packages/boswas-bootsplash/README.md`). The prompt that
`askpass` opens for that disk then asks for the recovery key.

`firmware-report` data:

    {"source": "journal" | "dmesg" | "none",
     "missing": [{"file": "rtl_nic/rtl8125b-2.fw", "driver": "r8169", "device": "0000:03:00.0",
                  "package": "firmware-realtek" | null, "installed": false, "candidate": "20250410-2" | null}]}

Package mapping uses `/usr/share/boswas/firmware/index.tsv` (generated at
image build time from the Debian Contents indices: `<path below
lib/firmware>\t<package>` per line), then `dpkg -S` for installed files.

## 2. boswas-android: Android runtime manager (Waydroid)

Python package `boswas_android` in `/usr/lib/boswas/python`, CLI
`/usr/bin/boswas-android [--json] <command>`. Runs as the desktop user;
privileged steps call `pkexec /usr/libexec/boswas/sysops android-*` and pass
its JSON Lines through unchanged (`--json`) or as text.

Data shipped by the package:

* `/usr/share/boswas/keyrings/waydroid.gpg`: the Waydroid repository signing
  key (binary keyring), fingerprint recorded in
* `/usr/share/boswas/android/runtime.conf` (KEY="value", parsed without
  evaluation): `REPO_URL`, `REPO_SUITE`, `REPO_COMPONENTS`, `KEY_FINGERPRINT`,
  `ALLOWED_PACKAGES` (space-separated: what the APT pin lets through from that
  repository), `IMAGE_TYPE="VANILLA"`, `FDROID_URL`, `FDROID_CERT_SHA256`.

sysops `android-runtime-install` writes, from that file only:
`/etc/apt/sources.list.d/boswas-waydroid.sources` (deb822, `Signed-By:` the
shipped keyring after checking its fingerprint),
`/etc/apt/preferences.d/boswas-waydroid.pref` (origin pinned to -1 except
`ALLOWED_PACKAGES`), `/etc/modprobe.d/boswas-android.conf`
(`options binder_linux devices=binder,hwbinder,vndbinder`),
`/etc/modules-load.d/boswas-android.conf` (`binder_linux`); then refreshes,
installs `waydroid`, loads the module and disables autostart of
`waydroid-container.service` (started on demand by `android-service start`).

### `boswas-android --json status`

    {"schema": "boswas-android/1",
     "runtime": {"installed": bool, "version": str|null, "repository": bool},
     "compatibility": {"supported": bool,
                       "checks": [{"id": "binder"|"wayland"|"cpu"|"kernel"|"gpu"|"disk"|"secure-boot",
                                   "status": "PASS"|"WARN"|"FAIL"|"UNKNOWN", "title": str, "detail": str}]},
     "initialized": bool,
     "images": {"type": "VANILLA"|null, "system": str|null, "vendor": str|null, "bytes": int|null},
     "service": {"active": bool|null},
     "session": {"running": bool, "state": str|null},
     "storage": {"images_bytes": int|null, "user_bytes": int|null},
     "network": {"interface": "waydroid0", "present": bool, "address": str|null},
     "gpu": {"acceleration": "hardware"|"software"|"unknown", "driver": str|null, "render_node": str|null},
     "google_play": {"available": false, "reason": str, "alternatives": ["fdroid", "local-apk"]}}

Other commands (all accept `--json`; JSON output always has `schema`):

| command | effect |
|---------|--------|
| `check` | `{"schema", "compatibility": {...}}` only |
| `apk inspect FILE` | `{"schema", "apk": {...}}` (below); never executes anything |
| `apk install FILE` | inspect, refuse incompatible or split APKs, then `waydroid app install`; Android verifies the signature |
| `app list` | `{"schema", "apps": [{"package", "name", "version"}]}` |
| `app launch PKG` / `app remove PKG` | |
| `session start` / `session stop` | user-level Waydroid session |
| `runtime install\|init\|update\|repair\|remove [--purge-data]` | sysops `android-*` |
| `service start\|stop\|restart` | sysops `android-service` |
| `fdroid install` | explicit only: download the F-Droid client from `FDROID_URL` over HTTPS, require signer certificate SHA-256 = `FDROID_CERT_SHA256`, install. Labelled "F-Droid", never "Google Play" |
| `google-play` | the feasibility assessment (`google_play` object) |
| `logs [--lines N]` | Boswas Android log and the Waydroid log where readable |
| `cleanup` | after `runtime remove`: the user's Android data and leftover `waydroid.*.desktop` entries (asks unless `--yes`) |

APK document:

    {"path": str, "size": int, "sha256": str,
     "package": str|null, "version_name": str|null, "version_code": int|null,
     "label": str|null, "min_sdk": int|null, "target_sdk": int|null,
     "abis": ["x86_64", "arm64-v8a", ...],          // from lib/<abi>/ entries; [] = no native code
     "split": {"is_split": bool, "name": str|null, "requires_splits": bool},
     "signing": {"schemes": ["v1", "v2", "v3"], "certificates": [{"sha256": str}]},
     "compatible": bool, "problems": [str]}          // problems explain every refusal

Compatibility: the runtime is x86_64 (Waydroid images); APKs with native code
only for ARM ABIs are refused ("needs an ARM translation layer, which Boswas
OS does not include"); split APKs (`split` attribute or `isSplitRequired`)
are refused with an explanation that all parts must be installed together.
Inspection never claims an APK is safe.

## 3. Control Center integration

Control Center reaches these only through its allowlisted runner
(`commands.EXECUTABLES`): `/usr/bin/pkexec` always with
`/usr/libexec/boswas/sysops` as first argument and an operation from a fixed
set, and `/usr/bin/boswas-android`. Long operations use a streaming call that
reads JSON Lines, shows progress, offers Cancel only while the last `start` /
`progress` line says `cancellable`, and reports success only on a `result`
line with `ok: true`.

Its settings sections (ADR-0041, ADR-0049) use these interfaces of
section 4 and nothing else of the desktop: the service bridge, started by
its fixed path without arguments, one per window; the compositor's user
configuration, which it writes through its one file writer
(`userfiles.write_config`) before sending `reload-config` to the public
control socket; `outputs` for the monitors; `version`, whose
`color_filters` says whether the colour filters can be offered; and the
shell's list of notification senders, which it reads and never writes. It
never writes `[policy]`, `[shell]`, `[input_method]`, `[lock] command`,
`[screen_reader] command` or `[switch_user] command`. It switches the
screen reader with the public `screen-reader` command (ADR-0068), and its
Keyboard shortcuts page reads the bindings with the public `shortcuts`
command and records keys with `capture-keys` (ADR-0071). The Device
encryption page and `--security-notices` read the world-readable disk
state, escrow and policy files of section 1 and section 5, and change
protectors only through sysops `tpm-enroll`, `tpm-reseal`,
`recovery-key-rotate` and `recovery-key-show`; a typed passphrase or
recovery key goes to the helper's standard input (`--key-on-stdin`), never
to a command line (ADR-0070). Boswas Update reads the pause file and the
organisation's limit of section 1 without a password and pauses and
resumes only through sysops `update-pause` and `update-resume`. The Proxy
page writes the person's own proxy as section 4 says ("Environment of a
session", "Files other components read"): no helper and no administrator.
The colour mode and the wallpaper go to `appearance.toml`; every other
key, the accent colour included, goes to the user's `compositor.toml`,
because `boswas-preset` replaces `appearance.toml` as a whole.

## 4. Boswas Desktop: configuration, control socket, service bridge, tokens

### Compositor configuration (TOML)

Layers, later ones overriding earlier ones key by key:

| File | Owner | May contain |
|------|-------|-------------|
| `/usr/share/boswas/compositor/compositor.toml` | boswas-desktop (never edited) | everything, including `[policy]` |
| `/etc/boswas/compositor.toml` | the administrator (not shipped) | everything, including `[policy]` |
| `$XDG_CONFIG_HOME/boswas/compositor.toml` | the user (and Settings, which writes it for the user) | everything except `[policy]` and the `command` keys of `[shell]`, `[lock]`, `[input_method]`, `[screen_reader]` and `[switch_user]`, which are ignored there with a warning |
| `$XDG_CONFIG_HOME/boswas/appearance.toml` | `boswas-preset` (rewritten as a whole), and Settings for `scheme` and `wallpaper` | the `[appearance]` table only; anything else makes the file ignored |

A file that does not parse or contains an unknown key is reported and
ignored as a whole; the session still starts. `--config FILE` replaces all
layers (the login screen uses `/usr/share/boswas/compositor/greeter.toml`).

| Table | Keys |
|-------|------|
| `[keyboard]` | `layout`, `variant`, `model`, `options` (XKB names); `repeat_delay` (ms, 100–2000); `repeat_rate` (per second, 1–100); `numlock` (Num Lock is set so when the session starts and whenever the setting changes; a reload that leaves it as it was keeps Num Lock as the user left it, ADR-0062). Accessibility: `sticky_keys` (Shift, Ctrl, Alt and AltGr pressed alone stay down for the next key; Super keeps its own behaviour), `sticky_keys_lock` (pressed twice, a modifier stays down until pressed again; default `true`), `filter_keys` (turns on the two times that follow), `slow_keys_ms` (0, the default, or 100–5000: a key counts only after it was held this long), `bounce_keys_ms` (0 or 100–5000, default 500: a key pressed again this soon after its release is ignored) |
| `[pointer]` | mice and trackballs: `natural_scroll`, `accel_speed` (−1.0 to 1.0), `accel_profile` (`"adaptive"` or `"flat"`), `left_handed`, `cursor_theme`, `cursor_size` (16–96; also the session's `XCURSOR_SIZE`, see [Environment of a session](#environment-of-a-session)) |
| `[touchpad]` | `tap_to_click`, `natural_scroll`, `accel_speed` (−1.0 to 1.0), `disable_while_typing`, `gestures` (three- and four-finger swipes) |
| `[output]` | `scale`: 1.0, 1.25, 1.5, 1.75 or 2.0, for every output that has no setting of its own. Optional, and not set in the shipped file: without it each output gets the scale recommended for it (`recommended_scale` in the `outputs` reply; ADR-0055). An unsupported value is reported and means the same as none. A monitor's scale is its `[outputs.NAME] scale`, else this one, else its recommendation |
| `[outputs.NAME]` | one monitor, by connector name (`eDP-1`, `HDMI-A-1`): `enabled`, `mode` (`"1920x1080"` or `"1920x1080@60"`, one of the modes the monitor offers), `scale`, `position` (`[x, y]` of its top-left corner in logical pixels), `rotation` (`"normal"`, `"90"`, `"180"`, `"270"`), `adaptive_sync` (variable refresh rate where the monitor offers it; default `false`; ADR-0048). An invalid value is ignored alone. The last enabled monitor is never turned off |
| `[night_light]` | `enabled`; `temperature` (2500–6500 kelvin); `scheduled` with `from` and `to` (`"HH:MM"`, local time). Turned on or off now (the `night-light` command with `active`), night light stays so until the schedule's next start or end, or until these settings change (ADR-0062) |
| `[power]` | `screen_off_seconds` (0: never; otherwise 30 to 21600) |
| `[lock]` | `idle_seconds` (0: never, if the policy allows); `command` (the lock screen program; system files only); `show_weather` (default `true`: the lock screen shows the weather card of ADR-0051; the user's setting, not lock policy, so a user's file may set it) |
| `[shell]` | `command` (the shell program; system files only) |
| `[input_method]` | `enabled` (default `false`: the person turned the input method on; a user's file may set it; `reload-config` starts and stops the program in the running session); `command` (the input method program with its arguments, started as the one client offered the input-method protocol; empty for none; system files only; the shipped defaults: `/usr/bin/fcitx5 -r --disable clipboard,xcb,xim,fcitx4frontend,ibusfrontend,kimpanel,virtualkeyboard --verbose *=3`). Never started on the login screen; handed no key while the session is locked, for a password field, or while no text field of the focused window is turned on for it (ADR-0103) |
| `[xwayland]` | `enabled` (default `true`; when a system file sets `false`, a user's file cannot turn it on), `scaling` (`"native"`, the default: X11 applications get the largest monitor scale, at most 4, through Smithay's client scale, and are told it through XSETTINGS and the root window's `RESOURCE_MANAGER`, so they draw sharp; `"enlarge"`: scale 1 and 96 DPI, enlarged by the compositor; an unknown value is reported and means `"native"`; ADR-0071) |
| `[graphics]` | `primary` (ADR-0071): the graphics device that draws every frame, `"card1"`, `"/dev/dri/card1"` or a PCI slot (`"0000:01:00.0"`, also without the domain); empty, the default, means the device the firmware booted with, else the first that works. Monitors on other devices show copies of its frames. Read when the compositor chooses its primary device (at start, and when the primary went away); a value with other characters than letters, digits and `/:._-`, or longer than 128, is reported and means empty |
| `[switch_user]` | `command` (system files only; default `["/usr/bin/pkexec", "/usr/libexec/boswas/sysops", "switch-user"]`; empty turns Switch user off): what the compositor runs after the session is locked for Switch user (ADR-0071). The shell offers Switch user only when the command's program is a file and the session is not the login screen |
| `[shortcuts]` | ADR-0071: one key per action, its value a combination (`"Super+E"`) or a list of up to four (`[]`: none). The 48 actions and their defaults are `TABLE` of `crates/boswas-compositor/src/shortcuts.rs` and are written out in the shipped file; key names as in `boswas-compositor(1)`. `lock` (`Super+L`) and `security_options` (`Ctrl+Alt+Delete`, `Ctrl+Alt+KeypadDelete`) cannot be changed and their combinations cannot be given to another action; Super alone, Super+1 to 9 with and without Shift, Alt+Tab and Alt+Shift+Tab and Ctrl+Alt+F1 to F12 are fixed and cannot be taken. A combination needs Super, Ctrl or Alt, except F1 to F24, Print, Pause and Scroll Lock. When two actions name one combination, the action set in the more specific file keeps it (the user's file, then `/etc`, then the shipped file, then the built-in defaults; within one file the table's order), the other loses it with a warning. An unknown action or a value of the wrong type makes the whole file ignored; a combination that cannot be read, is reserved or is taken is dropped with a warning. `[screen_reader] shortcut` and `[color_filter] shortcut` stay the switches of those two shortcuts; `screen_reader` and `color_filter` here choose their keys |
| `[apps]` | `terminal`, `files`, `settings`, `task_manager` (argument lists for Ctrl+Alt+T, Super+E, Super+I and Ctrl+Shift+Esc) |
| `[appearance]` | `scheme` (`"dark"` or `"light"`), `reduced_motion`, `wallpaper` (PNG or JPEG file; also the picture behind Boswas glass in the Qt applications, ADR-0057; empty, the default: the system's default wallpaper of the scheme, the first `wallpapers/Boswas/contents/images_dark/3840x2160.png`, in Light `images/`, under an absolute directory of `XDG_DATA_DIRS`, and where there is none the background the shell draws itself, ADR-0106), `accent` (a hue of the palette: `"lilac"`, the default, `"green"`, `"iris"`, `"azure"`, `"sky"`, `"mint"`, `"sun"`, `"coral"`, `"orchid"`, `"slate"`), `transparency` (default `true`; `false` turns Boswas glass off everywhere: the shell's and the compositor's surfaces and the Qt applications are their opaque tints, no blur is offered and title bars lose their `mica` backdrop; a high-contrast preset recorded in `boswasrc` does the same, ADR-0057, ADR-0063) |
| `[accessibility]` | `text_scale` (percent of the type ramp, 100–225: the shell, the title bars and the Qt applications draw their text larger and nothing else), `always_show_scrollbars` (Qt applications show full scroll bars), `contrast_theme` (`"none"`, the default, or `"lagoon"`, `"dune"`, `"dusk"`, `"starlight"`: the theme's system colours of `tokens.json` replace the scheme in the shell, the compositor's own surfaces and the Qt applications, and glass is off; an unknown name is reported and means `"none"`; ADR-0068), `on_screen_keyboard` (default `false`: the shell shows its on-screen keyboard from sign-in on and when the setting changes, ADR-0103; the lock screen shows its own with the sign-in view while this or `[taskbar] keyboard_button` is true, and so does the login screen for the same keys in its own compositor file, `greeter.toml`, ADR-0104) |
| `[screen_reader]` | `enabled` (the screen reader starts with the session; default `false`), `shortcut` (Super+Ctrl+Enter starts and stops it; default `true`), `command` (default `["/usr/bin/orca"]`; system files only: it is the one program allowed to use the keyboard monitor, see [Keyboard monitor for the screen reader](#keyboard-monitor-for-the-screen-reader); ADR-0068). `greeter.toml` has the same table, so the shortcut works on the login screen |
| `[color_filter]` | `enabled`; `filter`: `"grayscale"` (default), `"inverted"`, `"grayscale_inverted"`, `"deuteranopia"`, `"protanopia"`, `"tritanopia"`; `shortcut` (Super+Ctrl+C switches the filter; default `false`). Drawn with OpenGL ES in a shader, and since ADR-0068 with pixman on the processor (the frame drawn into memory and every pixel filtered, whenever the output's picture changes) |
| `[magnifier]` | `enabled`; `zoom` (percent, 100–1600, default 200); `step` (what Super+Plus and Super+Minus change: 25, 50, 100, the default, 150, 200 or 400) |
| `[taskbar]` | Read by the shell: `alignment` (`"center"`, the default, or `"left"`), `position` (`"bottom"`, the default, or `"top"`: the edge of the screen the taskbar is at; the compositor reads it too, for where a minimized window flies to), `auto_hide`, `task_view` (default `true`), `clock_seconds`, `badges` (default `true`), `widgets` (default `true`: the widgets button, ADR-0059), `search` (`"box"`, the default, `"icon"` or `"hidden"`: search beside Start, ADR-0077), `keyboard_button` (default `false`: a button beside the notification area that shows and hides the on-screen keyboard; the shell also shows it while `[accessibility] on_screen_keyboard` is on; ADR-0103) |
| `[start]` | Read by the shell: `layout` (`"default"`, `"more_pins"`, `"more_recommendations"`), `recently_added`, `most_used` and `recent_files` (default `true`; with `recent_files` false the shell does not read `recently-used.xbel` and the Boswas applications add nothing to it: the toolkit's `boswas_fluent.recent` reads the same key from the same three files, ADR-0103), `folders` (from `"settings"`, `"files"`, `"documents"`, `"downloads"`, `"music"`, `"pictures"`, `"videos"`; default `["settings", "files"]`) |
| `[multitasking]` | `snap_windows`, `snap_layouts_on_maximize`, `snap_layouts_on_drag` (all default `true`; the last two need the first), `taskbar_windows` and `alt_tab_windows` (`"desktop"`, the default, or `"all"`) |
| `[desktop]` | Read by the shell (ADR-0060): `icons` (default `true`: the desktop folder's files as icons), `system_icons` (from `"home"`, `"trash"`, `"computer"`, shown in this order; default `["trash"]`; an unknown name is reported and left out), `icon_size` (`"small"`, `"medium"`, the default, `"large"`: 32, 48 or 96 px; an unknown size means medium), `auto_arrange` (default `false`), `align_to_grid` (default `true`). The desktop's View menu edits `icons`, `icon_size`, `auto_arrange` and `align_to_grid` in the user's file |
| `[notifications]` | Read by the shell: `do_not_disturb`, `do_not_disturb_scheduled` with `do_not_disturb_from` and `do_not_disturb_to` (`"HH:MM"`; defaults 22:00 and 07:00), `banners_off` (names applications send, at most 256), `toast_seconds` (5, the default, 7, 15, 30, 60 or 300) |
| `[clipboard]` | Read by the shell (ADR-0058): `history` (default `true`: the shell keeps the last 25 things copied, in memory; `false`: only pinned items), `cleared_at` (Unix seconds, default 0; a negative value means 0): the shell forgets every unpinned item copied before then and empties the clipboard if it holds one. Settings writes it for "Clear clipboard data"; the shell writes `history = true` in the user's file for the flyout's Turn on |
| `[policy]` | `lock_idle_max_seconds` (0: no limit; shipped: 600), `privileged_protocols` (`"shell"`, shipped; `"all"` for development only) |

Shipped policy: the session locks after at most 600 seconds without input,
and only programs the compositor starts get the privileged protocols.
`boswas security status` (check `screen-lock`) reads the two system files
to report the lock policy. `boswas-compositor(1)` is the reference for
every key.

`reload-config` applies the keyboard, pointer and touchpad settings, the
appearance, the cursor, the monitors, night light, the lock and
screen-off times, the tables added for ADR-0049 and `[desktop]`,
`[clipboard]` and `[taskbar] widgets` to the running session; the shell
gets its part in the `config` event, and so does a
running lock screen (`[lock] show_weather`). It also reads the preset
record (`$XDG_CONFIG_HOME/boswasrc`) again for glass, applies
`[keyboard] numlock` when it changed, ends a night light choice made
against the schedule when `[night_light]` changed, and keeps the
session's projection choice (Super+P) over the new output settings
(ADR-0062, ADR-0063), and passes a changed `[accessibility]
contrast_theme` on in the `config` event (ADR-0068). It applies
`[shortcuts]` and `[xwayland] scaling` too (ADR-0071; X11 windows keep
their place and size on the desktop when the scale changes). `[accessibility] on_screen_keyboard` and `[taskbar] keyboard_button`
reach the shell in the `config` event, and the shell shows or hides its
on-screen keyboard when the first changed (ADR-0103). The shell
command, the input method command and `privileged_protocols` are fixed
for the session (`[input_method] enabled` is not: a reload starts or
stops the input method), and `[graphics] primary` is read when a primary device
is chosen; `[screen_reader] enabled` is read when the session starts. `[night_light] enabled`, `[magnifier] enabled`,
`[color_filter] enabled` and `[notifications] do_not_disturb` are what a
session starts with and take effect again when they change; in between,
quick settings, the notification centre and the keys switch them for the
session. An administrator sets other defaults for these keys in
`/etc/boswas/compositor.toml`.

`boswas-preset apply` writes `appearance.toml` (scheme and wallpaper),
merges the preset's colours into the user's `kdeglobals` for KDE
applications, records the preset in `boswasrc`, and sends `reload-config`.
It writes the three files itself and starts no program (ADR-0042).

### Control socket

`$XDG_RUNTIME_DIR/boswas-<WAYLAND_DISPLAY>.sock`, a Unix stream socket,
mode 0600. The path is printed by `boswas-compositor --print-env` as
`BOSWAS_COMPOSITOR_SOCKET`. UTF-8, one JSON object per line in each
direction; a line longer than 64 KiB closes the connection; at most 32
connections.

```
-> {"id": 1, "cmd": "version"}
<- {"id": 1, "ok": true, "data": {"name": "boswas-compositor", "version": "1.0.0-alpha.3", "trusted": false, "locked": false, "color_filters": true, "renderer": "pixman", "x11": null, "switch_user": true}}
-> {"id": 2, "cmd": "windows"}
<- {"id": 2, "ok": false, "error": "\"windows\" is not available on this connection"}
```

`id` is optional and echoed. Two kinds of connection:

- **public**: any connection to the socket file;
- **trusted**: the descriptor the compositor passes to a program it starts
  itself (`BOSWAS_COMPOSITOR_FD`: the shell, the lock screen, the
  greeter; the input method gets none, ADR-0103). With
  `privileged_protocols = "all"` public connections are trusted too.

Commands of every connection (the static test stage pins this set):

| Command | Arguments | Reply data |
|---------|-----------|------------|
| `version` | – | `name`, `version`, `trusted`, `locked`, `color_filters` (whether the renderer can draw the colour filters: before ADR-0068 `true` with OpenGL ES only; since then `true` on every back end that draws, OpenGL ES in a shader and pixman, the headless back end included, on the processor), `renderer` (ADR-0073: what draws the desktop, `"gles"` or `"pixman"`: on hardware the primary graphics device's renderer, `"pixman"` on the headless back end, `"gles"` nested; `null` before a back end runs; `boswas hwreport` reads it), `x11` (ADR-0071: `null` without an X server, else `{display, scaling, scale, dpi, resources}`, the scale X11 applications draw at, its DPI and the `RESOURCE_MANAGER` entries written), `switch_user` (whether the shell may offer Switch user) |
| `lock` | – | `null`; the session is locked when the reply arrives |
| `reload-config` | – | `{"warnings": [...]}` |
| `outputs` | – | every monitor: `name` (a monitor of a second graphics device is `cardN-CONNECTOR` when its connector's name is taken already, ADR-0071), `description`, `make`, `model`, `physical_width_mm`, `physical_height_mm`, `enabled`, `x`, `y`, `width`, `height`, `scale`, `recommended_scale` (the scale the monitor uses when none is set, ADR-0055: 1.0 to 2.0 in steps of 0.25), `rotation`, `mode` (`width`, `height`, `refresh` in millihertz), `modes` (the same, with `preferred`), `adaptive_sync` (`supported`, `enabled`), `hdr` (ADR-0071: what the EDID says, `{supported, enabled, pq, hlg, bt2020, max_luminance, max_frame_average, min_luminance}`, or `{supported: false, enabled: false}`; `enabled` is always `false`: HDR is not shown), `usable`. A monitor that is connected and turned off is `{name, enabled: false}`. This is what every client already sees as `wl_output`, plus the modes |
| `capture` | `mode`: `"region"` (default) or `"screen"` | `null`. Opens the shell's capture screen, where the user chooses and confirms; nothing is captured by the command itself |
| `screen-reader` | `on` (`true` starts, `false` stops), or `query: true` (only asks), or `preferences: true` (starts the screen reader again with `--setup` added, its preferences window open); without any of them the screen reader is switched over | `{running, shortcut, available}`: whether it runs, whether `[screen_reader] shortcut` is on, whether the program `[screen_reader] command` names is installed (ADR-0068). It starts only that program, which Super+Ctrl+Enter lets anyone at the keyboard do anyway |
| `shortcuts` | – | `{actions: [{id, keys, defaults, reserved}]}`: every action of `[shortcuts]` in table order, the combinations in use (as the configuration writes them), its defaults, and whether it cannot be changed (ADR-0071). What the configuration files say anyway |
| `capture-keys` | optional `seconds` (default 15, at most 30) | Answered when the person presses a combination: `{keys, unusable}` (`keys` as `[shortcuts]` writes it, or `null` for a key that cannot be part of one; `unusable`: why it cannot be a shortcut, or `null`), or `{cancelled: true}` for Escape alone, or `{cancelled: true, why}` when the time ran out, the focus moved, the session locked, the program left or another recording started. Refused unless the connection's peer (kernel credentials) is the process of the client whose surface has the keyboard, and while locked. Meanwhile the combinations go neither to the shortcuts nor to the window; Super+L, Ctrl+Alt+Del, the screen reader's combination, Ctrl+Alt+F1 to F12 and the media keys keep working and are never recorded (ADR-0071, Settings' shortcut editor) |

Commands of a trusted connection:

| Command | Arguments | Reply data |
|---------|-----------|------------|
| `subscribe` | – | `windows`, `workspaces`, `outputs`, `locked`, `appearance`, `night_light`, `layout`, `overview`, `show_desktop`, `capturing`, `switch_user` (`{ok: false, message}` when the last Switch user failed and the session has not been unlocked since, else `null`, for a lock screen that starts after the answer; ADR-0071); events follow |
| `windows` | – | list of `{id, title, app_id, active, minimized, tile, maximized, fullscreen, urgent, x11, workspace, output, x, y, width, height}` (for an X11 window `app_id` is its class) |
| `workspaces` | – | `{active, count}` |
| `workspace` | `index` | `{active, count}` |
| `new-workspace` | – | `{active, count}` |
| `close-workspace` | `index` | `{active, count}`; its windows move to the neighbour |
| `move-to-workspace` | `window`, `index` | `null` |
| `activate`, `minimize`, `toggle-minimize`, `close` | `window` (id) | `null` |
| `tile` | `window`, `tile`: `floating`, `maximized`, `fullscreen`, `left`, `right`, `top-left`, `top-right`, `bottom-left`, `bottom-right` | `null` |
| `overview` | optional `active` (without it: toggle) | `{active}`: whether Task View is open |
| `show-desktop` | optional `active` | `{active}` |
| `night-light` | optional `enabled` (without it: toggle), optional `temperature`; or `active` (on or off now; with a schedule until the schedule's next start or end, ADR-0062) | `{enabled, temperature, active, override, available}`: `override`, a choice against the schedule holds; `available`, some monitor can be tinted (a gamma ramp; `false` on the headless and nested back ends) |
| `project` | `mode`: `"pc-only"`, `"duplicate"`, `"extend"`, `"second-only"` | as `projection`. How the monitors are used, for the session, on top of the `[outputs.NAME]` settings (nothing is written); an error for an unknown mode and for `duplicate` or `second-only` with one monitor (ADR-0062) |
| `projection` | – | `{outputs, mode}`: how many monitors are connected (at least 1) and how they are used now |
| `next-layout` | – | `{layouts, codes, active}` |
| `thumbnail` | `window`, `path` (absolute; PNG), optional `width` (16 to 1024, default 240) | answered after the next frame. Like `screenshot`, written with fast PNG compression (ADR-0064) |
| `screenshot` | `path` (absolute; PNG), optional `output`, optional `display` | answered after the next frame. With `"display": true` the picture is what the output shows the person in front of it, magnified and through the colour filter (for tests); without it, as every other capture, the picture without either |
| `capture-answer` | `request` (the id of a `capture-request` event), `allow` | `null`, or an error when no such question is open |
| `capture-stop` | – | `null`; every permission to capture ends |
| `quit` | – | `null`; the session ends |
| `switch-user` | – | `null`, or an error on the login screen and when `[switch_user] command` is empty. The session locks at once; then, on a thread of its own, the compositor sets its session's LockedHint and runs `[switch_user] command` (at most 60 seconds), whose result comes as the `switch-user` event (ADR-0071) |
| `paste` | – | `{"keys": "ctrl+v" or "ctrl+shift+v", "app_id"}`. The clipboard history and the emoji panel (ADR-0058): once the keys the user still holds are up (at most 800 ms), the compositor gives the window that has the keyboard Ctrl+V, or Ctrl+Shift+V when its application id (X11: its class) is one of the terminals of `crates/boswas-compositor/src/paste.rs`. The keys go to that window only, past the shortcuts and sticky and filter keys, looked up in the current layout. An error while the session is locked, when no window has the keyboard, and while a paste is on its way; nothing is sent when the focus moved meanwhile. It names no keys |
| `pointer`, `button`, `key`, `scroll` | test input injection | refused without `--test-input` |

Events after `subscribe`, as `{"event": NAME, "data": ...}`:

| Event | Data | Meaning |
|-------|------|---------|
| `windows` | the window list | a window appeared, changed or went away (at most once per turn of the event loop) |
| `workspace` | `{active, count}` | desktops changed |
| `outputs` | as the `outputs` reply | monitors changed |
| `lock` | `{locked}` | the session was locked or unlocked |
| `config` | `scheme`, `wallpaper`, `reduced_motion`, `accent`, `transparency`, `high_contrast` (the user's preset is a high-contrast one, or a contrast theme is chosen: glass is off, ADR-0063, ADR-0068), `contrast` (`[accessibility] contrast_theme`, ADR-0068), `text_scale`, `cursor_size` (for the programs the shell starts, ADR-0062), `switch_user` (the Ctrl+Alt+Del screen and Start's account menu offer Switch user, ADR-0071); `on_screen_keyboard` (ADR-0103); `taskbar` (`alignment`, `position`, `auto_hide`, `task_view`, `clock_seconds`, `badges`, `widgets`, `search`, `keyboard_button`, and `windows` from `[multitasking] taskbar_windows`); `desktop` (`icons`, `system_icons`, `icon_size`, `auto_arrange`, `align_to_grid`); `start` (`layout`, `recently_added`, `most_used`, `recent_files`, `folders`); `notifications` (`do_not_disturb`, `scheduled`, `from`, `to`, `banners_off`, `toast_seconds`); `lock` (`show_weather`, for the lock screen, which subscribes as a trusted client too); `clipboard` (`history`, `cleared_at`). The same object is `appearance` in the reply to `subscribe` | after a reload |
| `night-light` | `{enabled, temperature, active, override, available}`, as the command's reply | `active`: the screens are tinted now. Sent on a change, also when the schedule changes the tint |
| `layout` | `{layouts, codes, active}` | the keyboard layouts or the active one changed |
| `overview`, `show-desktop` | `{active}` | Task View or show desktop was toggled |
| `launcher`, `quick-settings`, `notifications`, `run` | `{}` | Super, Super+A, Super+N, Super+R |
| `widgets`, `clipboard`, `emoji` | `{}` | Super+W, Super+V, Super+. or Super+; |
| `search`, `quick-links`, `calendar`, `security` | `{}` | Super+S, Super+X, Super+Alt+D, Ctrl+Alt+Del (ADR-0062) |
| `on-screen-keyboard` | `{}` | Super+Ctrl+O (`[shortcuts] on_screen_keyboard`): the shell shows or hides its on-screen keyboard (ADR-0103) |
| `focus-taskbar` | `{area}`: `"apps"` or `"tray"` | Super+T, Super+B |
| `projection` | `{outputs, mode}`, as the `projection` reply | Super+P |
| `capture` | `{mode}` | Print, Super+Shift+S or the public `capture` command |
| `taskbar-app` | `{index, shift}` | Super+1 to 9 |
| `media-key` | `{key, locked}` | a volume, brightness or media key |
| `bell` | `{}` | an application rang the system bell |
| `capture-request` | `{id, program}` | a program asks to see the screen; answer with `capture-answer` |
| `capture-request-closed` | `{id}` | the question is over (timed out, or the session locked) |
| `capturing` | `{programs}` | which programs may capture now |
| `announce` | `{text}` | what the window switcher, Task View or the window menu selected ("Files, 1 of 3"), sent only while the screen reader runs; the shell puts it in its accessibility tree as a live region (ADR-0068) |
| `switch-user` | `{ok, message}` | `[switch_user] command` finished: `ok` and the helper's message, or why it failed (the lock screen shows a failure) (ADR-0071) |

**The on-screen keyboard and the virtual keyboard** (ADR-0103,
`crates/boswas-shell/src/osk.rs`, `crates/boswas-compositor/src/handlers/mod.rs`).
The shell's on-screen keyboard is a layer surface (namespace
`boswas-keyboard`, overlay layer, bottom edge, no keyboard interactivity)
that types through `zwp_virtual_keyboard_v1`, which the compositor offers
to the programs it starts itself (the shell, the input method) and, with
the developer's `privileged_protocols = "all"`, to every program. A key
from a client with the shell's trust is an evdev code read with the
session's keymap and takes the way of a real key (screen reader,
shortcuts, input method, focused window); `modifiers` requests from it are
ignored, since its modifiers are keys it holds. A key from any other
client goes to the focused window with that client's keymap, as the
protocol says, and runs no shortcut. While the session is locked every
`key` and `modifiers` request is dropped; what the shell holds down is
released when the lock begins and when its virtual keyboard is destroyed.
With `--test-input`, the trusted commands `pointer`, `button`, `key`,
`scroll` and `touch` (`id`, `phase`: `connect`, `down`, `motion`, `up`,
`x`, `y`) inject input.

**The lock and logind** (ADR-0071, `crates/boswas-compositor/src/logind.rs`).
When the session locks (once applications are neither drawn nor given
input) the compositor sets logind's `LockedHint` of its own session
(`org.freedesktop.login1.Session.SetLockedHint` on the session that
`XDG_SESSION_ID` names, else the one `GetSessionByPID` finds), and clears it when the lock screen unlocks; on a
thread of its own, so the event loop never waits. `boswas-sysops
switch-user` reads it.

**The second login screen for Switch user.** `boswas-desktop` installs
`/usr/lib/systemd/system/boswas-switch-greeter@.service` (started only by
`boswas-sysops switch-user`, instances 1 to 4; `ExecStart=/usr/sbin/greetd
--config /usr/share/boswas/greetd-switch.toml`, `SuccessExitStatus=1`,
`Restart=no`, after `systemd-user-sessions.service`) and
`/usr/share/boswas/greetd-switch.toml` (`[terminal] vt = "next"`, `switch =
true`; `[general] runfile = "/run/boswas-greetd-switch.run"`;
`[default_session] command = "/usr/libexec/boswas/boswas-greeter --switch"`,
`user = "_greetd"`). `boswas-greeter --switch` sets
`BOSWAS_GREETER_SWITCH=1`: the login screen lists logind's local graphical
sessions on seat0 as "Signed in", brings a locked one to the front with
`ActivateSession` instead of starting a second session for the same person,
and ends once it has handed over (greetd then exits 1). It also installs
`/usr/lib/modprobe.d/boswas-nvidia-drm.conf` (`options nvidia-drm
modeset=1 fbdev=1`, the same for `nvidia-current-drm`).

The public set (pinned by the static test stage) is `version`, `lock`,
`reload-config`, `outputs`, `capture`, `screen-reader`, `shortcuts` and
`capture-keys`.

Command line: `boswas-compositor --send version|lock|reload-config|outputs|capture
[--control-socket PATH]` sends one public command and prints the reply
(`--send screen-reader` switches the screen reader over). The
sleep hook (`/usr/lib/systemd/system-sleep/boswas-lock`) and the boot test
lock that way; `boswas-preset` writes `reload-config` to the socket itself.
There is no command that unlocks.

The limits of a public connection, the trust of a started program, the
lock behaviour and the capture question are pinned down by
`packages/boswas-desktop/crates/boswas-compositor/tests/headless.rs`.

### Background blur (`ext-background-effect-v1`)

The compositor offers `ext_background_effect_manager_v1` (version 1) to
every client, sandboxed ones included (ADR-0063); a client gets no
pixels from it. `get_background_effect` gives one effect object per
surface (a second one is the protocol error `background_effect_exists`).
`set_blur_region` sets the region, in surface coordinates, as
double-buffered state that takes effect with the surface's next commit
(also through synchronised subsurfaces) and is clipped to the surface; a
NULL region, destroying the object or destroying the surface removes the
effect with the next commit. The `capabilities` event says `blur` when a
client binds and again whenever it changes: it is set only while the
renderer blurs (OpenGL ES; never with pixman) and glass is on
(`[appearance] transparency` true and no high-contrast preset). The
compositor draws the blurred scene behind the region's rectangles,
saturated and with its brightness kept within a band of the scheme.
Only the regions of layer surfaces and of windows' own surfaces are
drawn (not those of subsurfaces or popups). The shell sends one for each
translucent surface, a rounded panel row by row near its corners.

For tests, the headless back end (`--backend headless`) has one output,
`HEADLESS-1`, sized by `--headless-size WxH` (default 1920x1080), paced by
`--headless-refresh HZ` (default 60) and reporting the physical size of
`--headless-physical-size WxH` in millimetres, as a monitor's EDID does
(default: none, so its `recommended_scale` is 1.0).

### Surfaces that show nothing

The compositor offers `wp_single_pixel_buffer_manager_v1` (version 1).
A layer surface whose buffer is one fully transparent pixel of it
(alpha 0), with no subsurface and no popup, is left out of the picture:
its coming and going damages nothing and it costs nothing to draw, and
it still receives the pointer over its area (ADR-0064). The shell sends
its surfaces of one colour stretched over the screen this way, through
`wp_viewporter` (the invisible surface behind a flyout, which takes the
click that closes it, and the dimming behind a dialog); where the
protocol is not offered it sends one pixel of shared memory instead. A
one-pixel shared-memory buffer, even a transparent one, is drawn as any
other.

Elements in front of the windows (the pointer, the compositor's own
overlays, the overlay and top layers) are followed in the compositor's
picture by transparent one-pixel spacers up to a fixed count, so that
what appears or goes in front damages only its own area; a client sees
no difference.

### Keyboard monitor for the screen reader

The compositor serves the interface Orca 48 reads the keyboard through on
Wayland, Mutter 48's `org.freedesktop.a11y.KeyboardMonitor`, on the
session bus as the name `org.freedesktop.a11y.Manager`, object
`/org/freedesktop/a11y/Manager` (ADR-0068;
`crates/boswas-compositor/src/a11y/`). It takes the name the first time
the screen reader starts and keeps it.

| Method | Effect |
|--------|--------|
| `WatchKeyboard`, `UnwatchKeyboard` | The caller is told every key event; the keys still reach the focused program |
| `GrabKeyboard`, `UngrabKeyboard` | The caller is told every key event and nobody else gets it (no shortcut, no program, no change of Caps Lock or Num Lock) |
| `SetKeyGrabs(au modifiers, a(uu) keystrokes)` | Modifiers (keysyms: Orca's Insert, or Caps Lock in the laptop layout) and keystrokes (keysym and exact modifier mask): those keys, and every key pressed while a grabbed modifier is held, go to the caller alone. A grabbed modifier pressed alone does nothing else; pressed twice within the key repeat delay, the second press is an ordinary key. At most 16 modifiers and 2048 keystrokes (`LimitsExceeded`) |
| signal `KeyEvent(b released, u state, u keysym, u unichar, q keycode)` | Sent to the caller alone (a unicast signal), with the XKB modifier bits held before the key and the XKB keycode (evdev code + 8). At most 1024 events wait to be sent; more are dropped |

**Who may call.** Only the process the compositor itself started as
`[screen_reader] command`, identified on every call, never from a cache
(since the security review of round 8, ADR-0068): by the process
descriptor the bus daemon took of the connection's process when it was
made (`GetConnectionCredentials` `ProcessFD`, `SO_PEERPIDFD`; dbus-daemon
1.16 and dbus-broker in Debian 13, Linux 6.5 or later), whose process ID
(`Pid:` of its fdinfo) must be that child's and reads -1 once the process
that made the connection has ended; on a bus without process descriptors,
by the recorded `ProcessID`, and only for a connection first seen after
the screen reader was started. The compositor reaps the child only under
the same lock after it has stopped allowing it, so the ID cannot pass to
another process in between. Every other caller gets `AccessDenied` and a
warning in the log. Stopping the screen reader (also by its exit), or the
caller leaving the bus, ends its watches and grabs at once.
Super+Ctrl+Enter is never taken by a grab, Super and Ctrl are never
granted as grabbed modifiers, and while the screen reader runs the
combination stops it even where `[screen_reader] shortcut` is off, so a
screen reader that hangs with the keyboard grabbed can always be stopped;
a stopped screen reader gets SIGTERM, and SIGKILL five seconds later.

The screen reader is started with `WAYLAND_DISPLAY`, `XDG_CURRENT_DESKTOP=Boswas`,
`XDG_SESSION_TYPE=wayland`, `DISPLAY` (empty without an X server: Orca 48
stops when it is not set at all), and without `WAYLAND_SOCKET`,
`BOSWAS_COMPOSITOR_FD` and `NO_AT_BRIDGE`. Since the review it also
starts without every variable that makes it load code from where it says:
those beginning with `PYTHON`, `LD_` or `GST_`, and `GTK_MODULES`,
`GTK3_MODULES`, `GTK_PATH`, `GTK_EXE_PREFIX`, `GTK_DATA_PREFIX`,
`GTK_IM_MODULE_FILE`, `GI_TYPELIB_PATH`, `GIO_EXTRA_MODULES`,
`GIO_MODULE_DIR`, `GDK_PIXBUF_MODULE_FILE`, `GDK_PIXBUF_MODULEDIR`; with
`PYTHONNOUSERSITE=1` and `GST_PLUGIN_SYSTEM_PATH_1_0` set to the system's
GStreamer plugins (`/usr/lib/x86_64-linux-gnu/gstreamer-1.0`). Python code
in its settings folder (`$XDG_DATA_HOME/orca`) is named in the
compositor's log; the screen reader still starts. On the login screen
the compositor shows only windows of the greeter (the shell) and of the
screen reader's own process; any other toplevel is sent `close` and never
shown. On the login screen it starts with
`XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `XDG_CACHE_HOME` under
`$XDG_RUNTIME_DIR/boswas-screen-reader/`, because the greeter's account has
no home to write to.

### The shell's accessibility tree

The shell exposes its surfaces over AT-SPI through AccessKit
(`accesskit_unix`; `crates/boswas-shell/src/a11y.rs`; ADR-0068): every
surface (the taskbar, Start, quick settings, the notification centre,
menus, dialogs, the lock screen, the login screen) is a window of the
AT-SPI application `boswas-shell`. Controls are nodes with role, name,
state (checked, expanded, selected, disabled), bounds and a default
action; text outside controls is labels; text boxes expose their text
and caret, a password as bullets only, also while the person has it shown
on screen. Since the security review of round 8 (ADR-0068) the actions
`click` and `focus` only move the keyboard to the guarded controls (every
"Show password", every dialog's default button: Allow capture, Allow and
Pair, Share, Authenticate, Connect, Sign in; the lock screen's submit
button; "Remember my sign-in info"; the chooser's certificate check and
monitor choice), and a key presses a guarded control only once the person
moved there with Tab or the arrows. Toasts, the on-screen displays and
the compositor's `announce` events are live regions. Nothing is built
until accessibility is turned on on the session's AT-SPI bus (`IsEnabled`,
which a screen reader sets); then the tree of a surface is sent again only
when it changed. Bounds are relative to the surface's own monitor.

### Service bridge (for Settings)

`/usr/libexec/boswas/boswas-services-bridge` runs the network, Bluetooth,
audio, power and brightness backends of the shell (`boswas-services`,
ADR-0035) as the user who starts it. One JSON object per line in each
direction, on its standard input and output; a line longer than 16 KiB is
an error; it ends when its input closes. `BOSWAS_LOG` sets the log
filter; messages go to standard error.

Events (standard output). Each carries the whole state of one service:

    {"event": "ready", "version": "1.0.0-alpha.3"}
    {"event": "network", "available": true, "connectivity": "full", "wired": false, "wifi_present": true,
     "wifi_enabled": true, "wifi_connected": "Home", "wifi_scanning": false,
     "access_points": [{"ssid", "strength", "secured", "known", "connected", "connecting", "enterprise"}],
     "vpn": false, "vpns": [{"uuid", "name", "kind", "active", "connecting"}], "airplane": false, "error": null}
    {"event": "profile-saved", "request": 3, "ok": true, "uuid": "..."}   (or "ok": false, "message": "...")
    {"event": "bluetooth", ...}   {"event": "audio", ...}   {"event": "power", ...}
    {"event": "brightness", "level": 0.8}
    {"event": "error", "message": "..."}

`enterprise` marks an 802.1X (WPA2/WPA3-Enterprise) network; `vpns` are
NetworkManager's VPN and WireGuard profiles with their state (ADR-0066).
`connectivity` is `none`, `limited`, `portal` or `full`. A daemon that is
not running shows as `available: false`, never as an error. `error` in a
network event is in exactly one event; the state without it follows. The
field lists of the other events are in
`packages/boswas-desktop/crates/boswas-services-bridge/src/protocol.rs`.

Commands (standard input), as `{"cmd": NAME, ...}`:

| `cmd` | Fields |
|-------|--------|
| `refresh` | `service`: `network`, `bluetooth`, `audio`, `power` or `brightness` |
| `wifi-set-enabled`, `airplane-mode`, `bluetooth-set-enabled`, `bluetooth-discover` | `enabled` |
| `wifi-scan`, `wifi-disconnect` | – |
| `wifi-connect` | `ssid` (at most 32 bytes), optional `passphrase` (1 to 256 bytes) |
| `wifi-forget` | `ssid` |
| `bluetooth-connect`, `bluetooth-disconnect`, `bluetooth-forget` | `address` (`AA:BB:CC:DD:EE:FF`) |
| `set-volume`, `set-input-volume` | `volume` 0 to 1.5 |
| `set-muted`, `set-input-muted` | `muted` |
| `set-default-output`, `set-default-input` | `id` |
| `set-brightness` | `level` 0 to 1 |
| `set-power-profile` | `profile`: `power-saver`, `balanced` or `performance` |
| `vpn-connect`, `vpn-disconnect` | `uuid` (a connection UUID) |
| `profile-save` | `request` (a number the `profile-saved` event echoes), optional `uuid` (a change of that profile; without it a new one), `profile`: NetworkManager settings as JSON (at most 8 of `connection`, `802-1x`, `802-11-wireless`, `802-11-wireless-security`, `vpn`, `ipv4`, `ipv6`, and `802-3-ethernet` without keys), each key checked against the allowlist of `boswas_services::profile` with its type and check. `connection.permissions` and `connection.uuid` are refused (the service sets them); VPN `service-type` is the OpenVPN, OpenConnect, vpnc or L2TP plugin. Certificates and keys are named by path: the bridge reads the file as the user, without following a link, a regular file of at most 256 KiB that is PEM, DER or PKCS#12 by its structure (content starting with `file://` or `pkcs11:` is refused), and gives NetworkManager its bytes (ADR-0066). In a change of a saved profile `802-1x` `ca-cert`, `client-cert` or `private-key` may be `{"keep": true}`: the saved bytes stay (refused for a new profile or when nothing is saved). `system-ca-certs: true` is refused without a `domain-suffix-match` whose names all have at least two labels (security review of round 8) |

Anything else is answered with an `error` event. The bridge offers no
power actions, notifications or authentication, and registers neither the
secret agent nor the pairing agent: the desktop shell is both, so pairing
or connecting started from Settings is answered by the shell's dialogs. A
Wi-Fi passphrase or a profile's secret travels on the pipe only, never on a
command line.

### Connection prompts: NetworkManager's secret agent, Bluetooth pairing, the screen chooser

The desktop shell's services (`boswas-services`, not the lock screen, the
login screen or the bridge; switches `secret_agent`, `pairing_agent`,
`screen_chooser`) are three agents of the session (ADR-0066):

- **NetworkManager secret agent** (`org.freedesktop.NetworkManager.SecretAgent`
  at `/org/freedesktop/NetworkManager/SecretAgent`, registered with
  `AgentManager` as `org.boswas.shell` with the VPN-hints capability).
  Calls are answered only for the current owner of
  `org.freedesktop.NetworkManager`. Without NetworkManager's "allow
  interaction" flag it answers NoSecrets at once. One prompt at a time,
  up to 8 waiting, refused after 180 seconds; `CancelGetSecrets`, the
  person's Cancel and NetworkManager restarting end a request. The shell
  refuses a prompt at once while the session is locked, another dialog is
  open or it is not on the desktop. "Remember" sets the secret's flag of
  the profile (0: NetworkManager keeps it; 2: asked every time) only once
  the connection is up, within 150 seconds. OpenConnect: the agent runs
  `openconnect --authenticate --passwd-on-stdin --non-inter --protocol=P
  --user=U -- GATEWAY` with a cleared environment, the password (and one
  code) on stdin, at most 90 seconds, and returns the cookie, gateway and
  certificate fingerprint it prints (`--non-inter` since the security
  review: a certificate that fails the check ends the sign-in). The
  enterprise sign-in accepts the system's authorities only with a domain
  of at least two labels.
- **BlueZ pairing agent** (`org.bluez.Agent1` at
  `/org/boswas/shell/BluetoothAgent`, capability `KeyboardDisplay`, the
  default agent). Only BlueZ may call; one request at a time, unanswered
  ones refused after 60 seconds, a declined device refused without a
  question for 20 seconds; a device the person paired with is marked
  Trusted, a device allowed one service is not (security review of round
  8). At most three requests nobody asked for (no connect of that device in
  the last minute) are shown a minute, from all devices together, and none
  for 20 seconds after the person turned one down. "Pair" or "Allow"
  without a typed code works only after the dialog was visible for 0.7
  seconds and is never the default button.
- **Keys in dialogs someone else opened** (since the security review):
  NetworkManager's secret prompt, pairing, the screen chooser, the
  compositor's capture question and the polkit dialog drop every key but
  Escape for 0.7 seconds after they appear (`dialogs::SCREEN_GUARD`).
- **Screen chooser** (`org.boswas.ScreenChooser1` at
  `/org/boswas/ScreenChooser`, name `org.boswas.ScreenChooser`, session bus):
  `ChooseOutput(as outputs) -> s`, at most 16 plausible output names in,
  one of them or `""` out; one question at a time (another is answered
  `""` at once), `""` after 120 seconds. xdg-desktop-portal-wlr runs
  `/usr/libexec/boswas/boswas-shell --choose-output` (its `dmenu` chooser):
  the names on its stdin, the answer on its stdout, nothing for none. The
  compositor's capture question (ADR-0037) still follows for the program
  that captures.

### Environment of a session

`boswas-session` sets `XDG_CURRENT_DESKTOP=Boswas`,
`XDG_SESSION_DESKTOP=boswas`, `XDG_SESSION_TYPE=wayland`,
`QT_QPA_PLATFORM=wayland;xcb` and the other toolkit variables;
`WAYLAND_DISPLAY` is set by the compositor. `XCURSOR_THEME` defaults to
`Boswas-Cursors`, and `XCURSOR_SIZE` is `[pointer] cursor_size` of the
compositor's three files (the last that sets it; 16 to 96; a file over
256 KiB is skipped; 24 without one), so that X11 programs and programs
that draw their own pointer follow the setting (ADR-0061). When the size
changes, Control Center sets it for the systemd user manager and for
D-Bus activation (`systemctl --user set-environment XCURSOR_SIZE=N`,
`dbus-update-activation-environment XCURSOR_SIZE=N`). `DISPLAY` names the
session's X server (ADR-0034) for the programs the compositor and the
shell start, and is removed when there is none; it is not published to the
systemd user manager or to D-Bus activation. Programs started by the shell
never inherit `WAYLAND_SOCKET` or `BOSWAS_COMPOSITOR_FD`, and get
`XCURSOR_SIZE` from the compositor's last `config` event (`cursor_size`),
so a size changed in Settings reaches them at once (ADR-0062). Components
detect the native desktop by `Boswas` in `XDG_CURRENT_DESKTOP`.

A proxy the person set in Settings > Network & internet > Proxy is kept
as `NAME=value` lines in `$XDG_CONFIG_HOME/environment.d/90-boswas-proxy.conf`
(default `~/.config/`, mode 0600): `http_proxy` and `https_proxy`
(`http://HOST:PORT`), `all_proxy` (`socks5://HOST:PORT`), `no_proxy`
(hosts, domains with a leading dot, addresses and networks, separated by
commas), each also in upper case, or `auto_proxy` alone (the `http` or
`https` address of a PAC file, which Chromium reads). No value holds a
user name, a password, a space, a quote, `$`, a backslash or a backquote.
systemd's user manager reads the file when the person signs in
(environment.d(5)); `/etc/profile.d/boswas-proxy.sh` (package
`boswas-control-center`), sourced by `/etc/profile` and so by
`boswas-session` and by login shells, exports the same lines: only those
nine names, only values of the characters above, the first 64 lines, the
file read and never run, and nothing set or removed without the file.
When the setting changes, Control Center also gives the variables to the
user manager and to D-Bus activation (`systemctl --user
set-environment`, `unset-environment`, `dbus-update-activation-environment`,
where a name is cleared with an empty value). The programs the shell
starts inherit the session's environment as it was at sign-in: a changed
proxy reaches them at the next sign-in.

For screen readers (ADR-0068) `boswas-session` exports
`QT_ACCESSIBILITY=1` and `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1` (every Qt
program puts its accessibility tree on the AT-SPI bus, whether or not a
screen reader runs) and removes `NO_AT_BRIDGE`; `boswas-session-ready`
passes the two Qt variables to the systemd user manager and D-Bus
activation. The AT-SPI bus itself is started on demand by D-Bus
activation (at-spi2-core). The login screen's start script
(`boswas-greeter`) sets `QT_ACCESSIBILITY=1`, removes `NO_AT_BRIDGE`, and
starts the compositor under `dbus-run-session` when the greeter's account
has no session bus, so that the screen reader of the login screen has
one.

The compositor starts the programs it trusts as the shell (the desktop
shell, the lock screen and the login screen) with
`GLIBC_TUNABLES=glibc.malloc.mmap_threshold=262144`, so that glibc maps
blocks of 256 KiB and more on their own and gives them back when they are
freed; when its own environment has `GLIBC_TUNABLES`, whatever the value,
it sets nothing and that value is inherited as before. The shell removes
the variable from its environment when it starts if it holds exactly
that value, so the programs it starts do not inherit it. A configured
input method and the programs the compositor starts itself (Super+E and
the other shortcuts) are not given it (ADR-0064).

### Files other components read

| Path | Written by | Read by | Content |
|------|-----------|---------|---------|
| `/usr/share/boswas/compositor/version` | boswas-desktop (package build) | Control Center (About). `boswas info` asks dpkg for the version of `boswas-desktop` instead | The package version, one line (for example `1.0~alpha3`) |
| `/usr/share/boswas/ui/tokens.json` | boswas-branding | `boswas_fluent` (the Qt toolkit) at run time, and any tool that needs Boswas colours or geometry | Boswas UI tokens, version 3 (ADR-0033). The Rust programs compile the same file in and do not read it at run time. `material.glass` is Boswas glass: the toolkit's (ADR-0057; without it the applications stay opaque) and, compiled in, the shell's and the compositor's own surfaces' (ADR-0063), with `taskbar-tint` and `taskbar` for the taskbar |
| `/usr/lib/boswas/python/boswas_fluent/` | boswas-branding | the Boswas Qt applications | The toolkit (ADR-0039); its interface is `desktop/ui/qt/README.md` |
| `/usr/share/boswas/kde-settings/kdeglobals` | boswas-branding | KDE and Qt applications (through `XDG_CONFIG_DIRS`) | Prism colour scheme, `Boswas-Prism` icon theme, Breeze widget style where a user has installed it |
| `/usr/share/icons/Boswas-Cursors/` | boswas-branding | the compositor (`[pointer] cursor_theme`), every client through `XCURSOR_THEME`, and programs that load the theme `default` through Debian's `x-cursor-theme` alternative (registered by the package, priority 150) | The pointer theme (ADR-0043): XCursor files at the nominal sizes 24, 32, 48, 64 and 96 under `cursors/`, `index.theme`, and `cursor.theme` for the alternative |
| `$XDG_CONFIG_HOME/boswas/shell.toml` | boswas-shell (may be edited by hand) | boswas-shell | `[taskbar] pinned` and `[start] pinned`: lists of desktop file ids (at most 60 each); without a list the defaults of the installed version apply, and the shell writes `[taskbar]` only once the user has arranged the taskbar. `[start] view`: how Start's "All" lists the applications, `"category"` (the default), `"grid"` or `"list"` (ADR-0053). `[widgets] cards`: the widgets board's cards in order, from `"weather"`, `"calendar"`, `"clock"`, `"system"`, `"media"`, `"photos"` (unknown names left out, each once), and `[widgets] small`: the cards shown small; without `cards` the default board (all six, Media small), which is not written until the user changes it (ADR-0059) |
| `$XDG_STATE_HOME/boswas/clipboard-pinned.json` | boswas-shell | boswas-shell | The pinned items of the clipboard history (ADR-0058); see [The clipboard history's files](#the-clipboard-historys-files) |
| `$XDG_STATE_HOME/boswas/emoji.json` | boswas-shell | boswas-shell | The emoji panel's recently used items and skin tone (ADR-0058); see the same section |
| `$XDG_STATE_HOME/boswas/desktop-layout.json` | boswas-shell | boswas-shell | Where desktop icons were put by hand, and the sort order (ADR-0060); see [The desktop icons' places](#the-desktop-icons-places) |
| `$XDG_CONFIG_HOME/user-dirs.dirs` | xdg-user-dirs | boswas-shell (desktop icons) | `XDG_DESKTOP_DIR` names the desktop folder (else `~/Desktop`); a value of `$HOME` turns the desktop's files off (ADR-0060) |
| `$XDG_DATA_HOME/com.boswas.Calendar/calendar.json`, `$XDG_DATA_HOME/com.boswas.Clock/clock.json` | Calendar, Clock (`boswas-apps`) | boswas-shell (the widgets board), read only | Calendar's events and Clock's world clocks and alarms, in the applications' own formats; read only when they are regular files of the user, not through a link, at most 8 MB and 4 MB (ADR-0059) |
| `$XDG_CONFIG_HOME/boswasrc` | `boswas-preset` | `boswas_fluent` too, and the compositor (at start and on `reload-config`; at most 256 KiB, a regular file) | `[Preset] Current`: with the high-contrast preset `carbon` the toolkit turns Boswas glass off (ADR-0057), and the compositor turns it off for its own surfaces and the shell and offers no blur (ADR-0063) |
| `/var/lib/AccountsService/icons/LOGIN`, `~/.face` (and `~/.face.icon`) | AccountsService (from Control Center's `SetIconFile`), Control Center | boswas-shell: the desktop and the lock screen the newest of the three for the user, the login screen AccountsService's copies only | The account picture (ADR-0062): a PNG or JPEG file, used only when it is a regular file of at most 8 MB and at most 8192 pixels on a side; cropped to its centred square and drawn round; its time and size are checked again when Start opens |
| GSettings `org.gnome.desktop.interface`: `color-scheme`, `accent-color` (the user's dconf database) | boswas-shell (the desktop session; with `gsettings`, only when a value differs) | `xdg-desktop-portal-gtk`, which answers GTK programs and Firefox through the settings portal; GTK programs directly | `prefer-dark` or `default`; the nearest of GNOME's accents (`purple` for iris, `blue` azure, `teal` sky, `green` mint, `yellow` sun, `red` coral, `pink` orchid, `slate` slate); `accent-color` only where the installed schemas have it (ADR-0062) |
| GSettings `org.gnome.desktop.wm.preferences`: `button-layout` (the user's dconf database; the default from `/usr/share/glib-2.0/schemas/90_boswas-desktop.gschema.override`) | `boswas-desktop` (the default), boswas-shell (the desktop session, with the colour scheme; only when the value differs) | The programs that draw their own title bar: Chromium and its web apps, Firefox, Thunderbird, LibreOffice, Electron and GTK programs (through the settings portal or GSettings) | `:minimize,maximize,close`, the compositor's own caption buttons; Debian 13's default `appmenu:close` shows a close button only |
| GSettings `org.gnome.system.proxy`: `mode` (`manual`, `auto`; reset for none), `autoconfig-url`, `ignore-hosts`, and `host` and `port` of `.http`, `.https` and `.socks` (the user's dconf database) | Control Center (Settings > Network & internet > Proxy; with `gsettings set` and `reset`, every key each time, the mode last) | Firefox and Thunderbird ("Use system proxy settings"), which read these keys while they run whenever the schema is installed. Chromium and GLib's own resolver read them only on desktops they know by name; on this one they take the environment variables above | The person's own proxy; an IPv6 address in brackets; `ignore-hosts` with `*.example.org` for a domain; never `authentication-user` or `authentication-password` |
| `$XDG_DATA_HOME/boswas/web-app-icons/ID.png` or `ID.svg` (default `~/.local/share/`), named by `Icon=` (an absolute path) in `$XDG_DATA_HOME/applications/com.boswas.WebApp.ID.desktop` | Control Center (Apps > Web apps), when the user installs a web app: the icon its website publishes (ADR-0074), mode 0644, never through a link; removed with the web app | boswas-shell (Start, the taskbar), Control Center's list | PNG of 32 to 1024 pixels on the longer side, or SVG without script or outside references; without one `Icon=boswas-web-app` |
| `$XDG_STATE_HOME/com.boswas.TextEditor/recent.json`, `com.boswas.DocumentViewer/documents.json`, `com.boswas.MediaPlayer/recent.json` and `resume.json`, `com.boswas.ArchiveManager/state.json` | the applications | the applications; Control Center empties their recent lists (Activity history, ADR-0061) | Each in its application's format; Control Center rewrites only the recent list (and Document Viewer's remembered views, Media Player's resume points), keeping the other keys, and never through a link |
| `$XDG_STATE_HOME/boswas/notification-senders.json` (default `~/.local/state/boswas/`) | boswas-shell, when a notification arrives (atomically) | Control Center (System > Notifications), read only | A JSON list, most recent first, at most 100: `{"name", "icon", "desktop_entry", "last"}` per application that sent notifications; `name` is the `app_name` it sends, which `[notifications] banners_off` names; `last` is seconds since the epoch. No notification content |
| `$XDG_STATE_HOME/boswas/apps-seen.json` | boswas-shell | boswas-shell (Start's "Recently added") | A JSON object: desktop file id → when the shell first saw the application installed, in seconds since the epoch (0 for those installed when the shell first ran); at most 4000; removed applications are forgotten. Recently added means the last 14 days |
| `$XDG_STATE_HOME/boswas/weather.json` | Weather (`boswas-apps`): its window and `boswas-weather --update-lock-screen` | `boswas-shell --lock` only | The weather summary of the lock screen, version 1; see below |
| `$XDG_RUNTIME_DIR/boswas/notifications.json` (mode 0600, only where the runtime directory is a tmpfs) | boswas-shell (the desktop), when the notification centre changed, at most four times a second, beside itself and renamed | boswas-shell (the desktop) at its start, never `--lock` or the login screen | What the notification centre holds, so that it survives a restart of the shell (ADR-0102): version, the sign-in it belongs to (the compositor's process and start time), the next ids, how many were not looked at, do not disturb, and at most 100 notifications without pictures, 1 MiB in all. Read as untrusted input: the person's own regular file, no link, this version, this sign-in; anything else is removed. A notification is carried across at most three restarts |
| `$XDG_RUNTIME_DIR/boswas-shell-background` | boswas-shell (the desktop), whenever it draws the background anew | `boswas-shell --lock` only | The background as the desktop drew it, for the lock screen's first frame (ADR-0064); see [The desktop's background for the lock screen](#the-desktops-background-for-the-lock-screen) |
| `/usr/share/applications/mimeapps.list` | boswas-apps | the shell's opener, `xdg-open`, the portal, Settings' Default apps page | The default applications of the system (ADR-0054); see below |
| `/usr/share/applications/boswas-mimeapps.list` | boswas-compat-manager | the same, in the Boswas session only | Windows programs and installer packages open with "Run with Boswas" (ADR-0042) |
| `/usr/share/xdg-desktop-portal/boswas-portals.conf` | boswas-desktop | xdg-desktop-portal (`XDG_CURRENT_DESKTOP=Boswas`) | GTK back end by default; the wlroots back end for ScreenCast and Screenshot |
| `/etc/xdg/xdg-desktop-portal-wlr/Boswas` | boswas-desktop | xdg-desktop-portal-wlr | `chooser_type=dmenu`, `chooser_cmd=/usr/libexec/boswas/boswas-shell --choose-output`: the shell asks which monitor to share (ADR-0066; before, `chooser_type=none` shared the first monitor). xdg-desktop-portal-wlr 0.7.1 shares whole monitors only |
| `/etc/boswas/greetd.toml` | boswas-desktop; live-config appends `[initial_session]` on the live medium only | greetd | Login configuration |
| `/etc/pam.d/boswas-lock` | boswas-desktop | `boswas-shell --lock` (libpam) | `common-auth` and `common-account` |
| `/etc/pam.d/boswas-password` | boswas-identity | the login screen and the lock screen (libpam, unprivileged) | `password sufficient pam_sss.so`, `password required pam_deny.so`: changing an expired password of a work or school account (ADR-0065) |
| `/var/lib/boswas/identity/domain.conf` | boswas-sysops (`realm-join`; removed by `realm-leave`) | the login screen ("Sign in to: DOMAIN", the domain's people who signed in before), Control Center | `DOMAIN`, `REALM`, `SERVER_SOFTWARE`, `JOINED` (ADR-0065); the login screen accepts `DOMAIN` only when it is a valid DNS name |
| `/usr/share/pam-configs/boswas-mkhomedir` | boswas-identity (added and removed with `pam-auth-update`) | PAM (`common-session`) | `pam_mkhomedir.so umask=0077` for a missing home folder below `/home` only, and never for a path that contains `/..` (ADR-0065, and its security review) |

### The desktop's background for the lock screen

`$XDG_RUNTIME_DIR/boswas-shell-background` (ADR-0064) is the background
the desktop shell drew last, so that the lock screen, a process started
when the session locks, need not draw it again. It is a format of
`boswas-shell` alone, marked by its first eight bytes; no other program
should write it. Integers are little-endian:

| Bytes | Content |
|-------|---------|
| 0 to 7 | `BWSBG001` |
| 8 to 11, 12 to 15 | width and height in pixels, each at most 16384 |
| 16 | the scheme it was drawn for: 0 dark, 1 light |
| 17 to 20 | the length of the wallpaper's path in bytes, at most 4096 |
| 21 on | the path, UTF-8 (empty for the drawn default background), then width × height × 4 bytes: the drawing, premultiplied RGBA, rows from the top, at most 64 MiB |

- **Written** by the desktop shell on a thread named `background`
  whenever it draws the background anew (at the start, and when the
  output's size or the wallpaper changes): to
  `boswas-shell-background.PID.part` beside it, created with mode 0600
  and without following a link, then renamed over it. A drawing larger
  than the limit is not written and an earlier file is removed. The file
  stays until the runtime directory goes, when the user's last session
  ends; it takes width × height × 4 bytes of that tmpfs (14.7 MB at
  2560x1440).
- **Read** by `boswas-shell --lock` when it starts, on a thread named
  `background`, while it connects: opened without following a link, used
  only when it is a regular file, its magic and scheme byte are valid,
  its sizes are within the limits and its length is exactly 21 bytes plus
  the path plus the pixels; every pixel's alpha is then set to 255. The
  lock screen shows it while its output has that size in pixels and, for
  the drawn background, the scheme is the same; for a picture, while
  `[appearance] wallpaper` names the same path, without decoding the
  picture (it is decoded when needed at another size). Anything else is
  ignored and the background is drawn as before. The login screen runs
  as another user and does not read it.

### The lock screen's weather summary

`$XDG_STATE_HOME/boswas/weather.json` (default
`~/.local/state/boswas/weather.json`) is how the weather reaches the lock
screen (ADR-0051). Weather writes it; `boswas-shell --lock` reads it and
nothing else about the weather, and never uses the network. The desktop
and the login screen do not read it.

```
{"version": 1, "place": "Berlin", "fetched": 1763731200, "unit": "c",
 "temperature": "8°C", "condition": "Partly cloudy",
 "icon": "weather-few-clouds-symbolic", "updated": "Updated at 14:20",
 "feels_like": "Feels like 5°", "high_low": "High 9° · Low 3°",
 "today_until": 1763766000,
 "hours": [{"at": 1763733600, "time": "15:00",
            "icon": "weather-overcast-symbolic", "temperature": "8°"}]}
```

| Key | Value | Use |
|-----|-------|-----|
| `version` | `1` | Any other value: nothing is shown |
| `place` | text, at most 100 characters | The place's name in Weather |
| `fetched` | time | When the forecast was fetched. Not shown when this is more than three hours ago or more than five minutes ahead |
| `unit` | `"c"` or `"f"` | The temperature unit the texts are in |
| `temperature`, `condition` | text, at most 12 and 64 characters | The weather now, worded |
| `icon` | `weather-` and lowercase letters and hyphens, at most 64 bytes | An icon of the icon theme |
| `updated` | text, at most 64 characters; optional | Shown once `fetched` is an hour ago or more ("Updated at 14:20", in the device's time zone) |
| `feels_like`, `high_low` | text, at most 64 characters; optional | The details line |
| `today_until` | time; optional | `high_low` is shown until then (midnight at the place) |
| `hours` | a list of at most 48 `{"at": time, "time": text (12), "icon", "temperature": text (12)}`; optional | The first four whose `at` is still ahead are shown; Weather writes up to twelve, labelled in the place's local time |

A time is a whole number of seconds since the epoch between 2000 and
2100. A text has at least one character that is not a space, and no
control or direction-changing characters. Keys this version does not know
are ignored; a value that is missing, of the wrong kind, out of range or
too long rejects the whole summary.

- **Reading**
  (`packages/boswas-desktop/crates/boswas-shell/src/weather.rs`): the
  file is opened with `O_NOFOLLOW | O_NONBLOCK | O_NOCTTY` and read only
  if it is a regular file owned by the user and at most 16 KB. The lock
  screen looks at its `stat` (without following a link) when it starts
  and then once a minute, and reads it only when its device, inode, size
  or modification time changed; a bad file is logged once per change. It
  shows the card only while `[lock] show_weather` is true (`config`
  event).
- **Writing** (`packages/boswas-apps/boswas_apps/weather/lockscreen.py`):
  compact JSON, at most 16 KB, replaced atomically (a private file beside
  it, renamed over it), mode 0600. The summary is of the home place, else
  of the first place. The Weather window writes it whenever that place's
  forecast, the places, the units or the clock change;
  `boswas-weather --update-lock-screen` writes it without a window. Both
  remove it when there is no place or `[lock] show_weather` is false,
  which they read from the same three files as the compositor (shipped,
  administrator, user). The update takes the units and the 12- or 24-hour
  clock from Weather's settings, or from the locale where those leave it
  to the locale (glibc's `T_FMT`, without Qt). Exit status: 0 (also with
  nothing to do, and when the service cannot be reached, which leaves the
  summary as it is), 1 when the summary cannot be written, 4 as root.
- **The user units,** installed by `boswas-apps` in
  `/usr/lib/systemd/user/` and enabled for every user by its postinst:
  `boswas-weather-update.timer` (`OnActiveSec=1min`,
  `OnUnitActiveSec=30min`, `RandomizedDelaySec=3min`, `AccuracySec=1min`;
  `WantedBy=` and `PartOf=boswas-session.target`) starts
  `boswas-weather-update.service` (`Type=oneshot`,
  `ExecStart=/usr/bin/boswas-weather --update-lock-screen`,
  `TimeoutStartSec=90`; `StateDirectory=boswas` and
  `CacheDirectory=com.boswas.Weather`, mode 0700, are all it may write
  under `ProtectSystem=strict`; `PrivateTmp`, `PrivateDevices`,
  `NoNewPrivileges`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`,
  `SystemCallFilter=@system-service`, `MemoryDenyWriteExecute`,
  `MemoryMax=128M`, `TasksMax=16` and the other options in the unit). A
  user turns it off with `systemctl --user mask boswas-weather-update.timer`
  or with the setting, which makes each run end at once.

### Opening files: the default applications

The shell opens the files and folders it shows itself (a screenshot from
its notice, the folders next to Start's power button) with their default
application (ADR-0054;
`packages/boswas-desktop/crates/boswas-shell/src/open.rs`), by the
freedesktop MIME Applications Associations specification:

1. **The type** from the file name: `image/png`, `image/jpeg`,
   `image/gif`, `image/webp`, `image/bmp`, `image/svg+xml`, `image/tiff`,
   `image/vnd.microsoft.icon`, `application/pdf`, `text/plain` (`.txt`,
   `.log`), `text/markdown` and `text/html` (both then `text/plain`), or
   `inode/directory` for a folder. Any other name goes straight to
   `xdg-open`.
2. **The lists,** most important first: `$XDG_CONFIG_HOME` (default
   `~/.config`), each directory of `$XDG_CONFIG_DIRS` (default `/etc/xdg`),
   then the `applications` directory of `$XDG_DATA_HOME` and of each
   directory of `$XDG_DATA_DIRS` (default `/usr/local/share:/usr/share`).
   In each directory `<desktop>-mimeapps.list` for each name in
   `XDG_CURRENT_DESKTOP`, in lower case (`boswas-mimeapps.list` in the
   Boswas session), comes before `mimeapps.list`. Files larger than
   256 KB are read only that far.
3. **The default:** for the type, then for the kinds it belongs to, the
   first entry of `[Default Applications]` in that order whose desktop
   entry is installed; else the `[Added Associations]` of the lists in
   order, less those a more important list names under `[Removed
   Associations]`; else the installed desktop entries whose `MimeType`
   names the type, sorted by name, less those any list removes. Desktop
   entries are read from the `applications` directories, the user's
   first; the first entry of an id wins, `Hidden=true` hides the id
   further down, an entry in a sub-directory has the directory in its id
   (`kde/okular.desktop` is `kde-okular.desktop`, at most three levels),
   an entry whose `TryExec` is missing does not count, and at most 8,000
   files are looked at.
4. **The command:** the entry's `Exec`, split by the desktop entry quoting
   rules into an argument list and started without a shell. `%f` and `%F`
   become the path, `%u` and `%U` its `file://` address (every byte but
   the unreserved characters and `/` percent-encoded), `%c` the entry's
   name, `%k` the entry's file, `%i` `--icon` and the icon, `%%` a percent
   sign; other codes are dropped, and an `Exec` without a file code gets
   the path appended. Quoted arguments are passed as they are.
   `Terminal=true` runs it in `boswas-terminal -e` (else `konsole -e`,
   `foot`, `x-terminal-emulator -e`).
5. **No application:** `xdg-open PATH` (package `xdg-utils`, a dependency
   of `boswas-desktop`). When even that cannot start, the shell shows "The
   file could not be opened".

`boswas-apps` installs the system's defaults as
`/usr/share/applications/mimeapps.list`: the picture types in
`com.boswas.Photos.desktop`, `application/pdf` in
`com.boswas.DocumentViewer.desktop`, text (plain, logs, Markdown, shell
scripts, Python, CSV, JSON, XML, INI) in `com.boswas.TextEditor.desktop`,
music, videos and playlists in `com.boswas.MediaPlayer.desktop`, ZIP, TAR
and compressed archives in `com.boswas.ArchiveManager.desktop`,
`inode/directory` in `com.boswas.Files.desktop`, `text/calendar` in
`com.boswas.Calendar.desktop`, and `x-scheme-handler/http`, `https`,
`text/html` and `application/xhtml+xml` in `firefox-esr.desktop`. Every
type is one the named entry declares (the shell's tests check that, and
the package stage that each named entry is installed).
`boswas-mimeapps.list` belongs to `boswas-compat-manager` (the Windows
programs and installers) and names none of these types. A user's choice
in Settings > Apps > Default apps is written to `~/.config/mimeapps.list`
and comes first; an administrator's `/etc/xdg/mimeapps.list` comes before
the shipped file. Settings reads the same files in the same order.

Other programs open files and addresses through the portal or with
`xdg-open`; the toolkit (`boswas_fluent.desktop`) asks the portal and falls
back to `xdg-open` with an argument list.

### Icon lookup

The icon theme of the desktop is `Boswas-Prism` (`Boswas-Prism-Light` on
light panels), with `Inherits=hicolor,breeze-dark,breeze,Adwaita`
(`hicolor,breeze,Adwaita`): a name resolves to Boswas Prism's drawing,
else the icon a program installed for itself in `hicolor`, else Breeze
(Dark), else Adwaita (ADR-0052). Boswas Prism's application icons have
Boswas names (`boswas-*`) or generic names of the icon naming
specification and the desktops, never the name of another program, so a
program's own icon is what shows for it (ADR-0106: no pack of Boswas
names, aliases or stands in for another vendor's application, and the
tests of both generators and of the shell hold it). The Boswas
applications ask for their icons under their own names
(`boswas-calculator`, `boswas-clock`, ...), so that a generic name stays
free for the program that owns it. The earlier packs `Boswas` and
`Boswas-Light` hold the same drawings as Boswas Prism under their names.
`desktop/icons/README.md` lists every name.

- **GTK** follows `Inherits` as written.
- **`boswas-ui`** (the shell, and the compositor's window frames, window
  picker and Task View): theme by theme in the specification's order (the
  theme, the themes it inherits depth first, `hicolor`); the first theme
  that has the name at any size gives it, scalable artwork first, else the
  fixed size nearest to the one asked for and preferably not below it;
  then the `pixmaps` directories. SVG and PNG are read (the compositor
  gained PNG with ADR-0052).
- **The toolkit's `fluent.icon()`** (the Boswas applications and Control
  Center): Boswas Prism's coloured drawing of the name, then the program's
  own icon in `hicolor` (`apps`: scalable, else PNG at 512 down to 16
  pixels, from the first icon directory that has the name), then the
  pack's one-colour glyph of the name, then Qt's icon theme: a program's
  own icon wins over a glyph that happens to share its name (ADR-0106).
  Asked for a symbolic icon, the glyph comes first. Qt's own loader, and
  KDE's, search `hicolor` last whatever `Inherits` says.

### The clipboard history's files

The clipboard history itself (ADR-0058) is kept in the shell's memory.
Two files of the user, both replaced atomically (a private file beside
them, renamed over them) with mode 0600 in a directory of mode 0700:

- `$XDG_STATE_HOME/boswas/clipboard-pinned.json`, read only when it is a
  regular file of at most 4 MB, not through a link:
  `{"version": 1, "items": [...]}`, at most 25 items, each
  `{"kind": "text", "text": ...}`, `{"kind": "files", "uris": [...]}`
  (`file://` addresses) or `{"kind": "image", "png": ...}` (the PNG in
  base64, at most 256 KB). An entry that is not as written is skipped.
- `$XDG_STATE_HOME/boswas/emoji.json`, read up to 16 KB: `{"version": 1,
  "recent": [...], "tone": N}`, at most 40 items of the panel's own list
  (others are not read back) and the skin tone, 0 (none) to 5 (light to
  dark).

What the shell puts on the clipboard itself carries the type
`application/x-boswas-shell`; a program that offers one of the types of
`crates/boswas-shell/src/clipboard.rs` (`x-kde-passwordManagerHint` with
any value but `public`, the concealed and transient markers,
`CanIncludeInClipboardHistory` of 0) is never kept.

### The desktop icons' places

`$XDG_STATE_HOME/boswas/desktop-layout.json` (ADR-0060), written by the
shell like the files above while `[desktop] auto_arrange` is false, read
only when it is a regular file of the user of at most 1 MB, not through a
link: `{"version": 1, "sort": "name" | "size" | "type" |
"modified", "icons": {KEY: [column, row]}}`. A key is `file:` and the
file's name in the desktop folder, or `system:` and `home`, `trash` or
`computer`; a place is in grid cells counted from the top left (0 to
1000, fractions where the icon is not aligned to the grid); at most 5,000
places. Anything else is left out.

### Boswas applications: one window or several

`--new-window` (`fluent.NEW_WINDOW`, ADR-0061) asks a Boswas application
for another window. Started with `run(..., multiple_windows=True)`, an
application builds one more window in the running instance when a later
start passes it; otherwise the option is removed from the arguments and
the window that was active last comes forward. Files, Terminal, Text
Editor, Photos, Document Viewer, Calculator and Archive Manager open a new
window for it, and their desktop entries have `[Desktop Action
NewWindow]` with `Exec=boswas-NAME --new-window`. Clock, Calendar, Media
Player, Weather, Task Manager, Camera and Snipping Tool keep one window.
The shell lists an entry's actions in its menus and runs their `Exec`.
"New window of" in the taskbar's menu, the middle button,
Super+Shift+1 to 9 (while the application runs) and Start's Files
button run the entry's "new window" action, the `[Desktop Action ...]`
group whose id, in lower case and without `-` and `_`, is `newwindow`
(`NewWindow`, `new-window`), and the plain `Exec` where there is none;
the taskbar's menu does not list that action again among the others
(ADR-0062).

### Frame statistics

Two log targets measure the drawing (ADR-0045, ADR-0056, ADR-0064);
nothing is measured without them:

- `BOSWAS_LOG=info,boswas_compositor::stats=debug`: per output, once a
  second, the frames drawn, what they cost and how much of the screen
  they drew again; `=trace` adds one line per frame (its cost in
  microseconds, the time since the frame before it on that output, the
  share of the output drawn).
  At `trace` the compositor also logs "task view: a card drawn" and
  "task view: the strip drawn" each time Task View draws one, and at
  `debug` "task view: let go of the darkened desktop of OUTPUT" when the
  picture Task View fades with is let go (ADR-0064).
- `BOSWAS_LOG=info,boswas_shell::stats=debug`: one line per drawing of a
  shell surface (`draw SURFACE WxH paint_us=... total_us=... damage=WxH+X+Y`,
  and `input_us=...`, the time since the change that caused it), "flyouts
  drawn ahead of time in N ms, in M slices of at most X µs" once the
  shell has prepared Start, quick settings and the notification centre
  (N is the time the slices took on the event loop), and "let go of N MB
  kept for flyouts" when it releases spare canvases and large shadows
  three minutes after the last flyout, menu, dialog or capture view
  closed (ADR-0064). `=trace` adds one line per slice of the preparation
  ("prepared KIND PART in N µs", with "(planned)" for the slice that
  plans a panel).

The boot screen's control protocol (`/run/boswas-bootsplash/socket`, root
only) is described in `packages/boswas-bootsplash/README.md`.

## 5. Device management, posture and release trust (ADR-0065, ADR-0069, ADR-0070)

The interfaces of the Control Plane, the device agent, `boswas status` and
the APT source that round 8 added, with the changes of its internal
security review. The Control Plane's whole API is in
`docs/device-management/control-plane.md`; the device agent's in
`docs/device-management/README.md`.

### Control Plane: sign-in routes and certificate renewal

| Method and path | Port, credentials | Request and answer |
|-----------------|-------------------|--------------------|
| `GET /api/v1/auth/methods` | operator, none | `{"token": true, "oidc": {"enabled", "provider"}}`: how the dashboard offers to sign in |
| `GET /api/v1/auth/oidc/start` | operator, none | 302 to the provider's authorization endpoint (code flow, PKCE S256; `state`, `nonce` and the verifier kept on the server for 600 s; at most 10 sign-ins in progress per client, an IPv4 address or an IPv6 /64, and 10,000 in all: a new one pushes out the client's oldest, then the oldest of all, and nobody is refused), with the cookie `bcp_oidc_state` (`Path=/api/v1/auth/oidc`, `Max-Age=600`, `Secure`, `HttpOnly`, `SameSite=Lax`) that binds the state to the browser. 404 `SSO_NOT_CONFIGURED` without `OIDC_ISSUER`; 429 after repeated failures from the address |
| `GET /api/v1/auth/oidc/callback?code=&state=` | operator, the state cookie | The state must be this server's, for this browser, unused and not expired; the code is exchanged over verified TLS; the ID token is checked (RS256 against the provider's JWKS, issuer, audience and `azp`, `exp`, `iat`, `nbf`, `nonce`; at most 16 KiB; issued at most 660 s ago). 302 to `/#/signed-in` with the cookie `bcp_oidc_handoff` (`Path=/api/v1/auth/oidc/session`, `Max-Age=120`, `Secure`, `HttpOnly`, `SameSite=Strict`); a refusal is 302 to `/#/signin-error/CODE`, recorded as `SECURITY_EVENT` (`sign-in-refused`). Codes: `PROVIDER_REFUSED`, `PROVIDER_ERROR`, `PROVIDER_UNREACHABLE`, `UNKNOWN_STATE`, `INVALID_TOKEN`, `BAD_ALGORITHM`, `UNKNOWN_KEY`, `BAD_KEY`, `BAD_SIGNATURE`, `WRONG_ISSUER`, `WRONG_AUDIENCE`, `EXPIRED`, `WRONG_NONCE`, `NO_ROLE`, `TOO_MANY_GROUPS` |
| `POST /api/v1/auth/oidc/session` | operator, the hand-off cookie (good once) | `{"token": "bcs_<12 hex>_<43 characters>", "actor": "oidc:NAME#REF", "role", "expires_at"}` (NAME from `preferred_username`, `email`, `upn`, `name` or the subject; REF the first 16 hex digits of SHA-256 of `issuer#subject`, which no display claim changes); the dashboard keeps the token in session storage and sends it as `Authorization: Bearer`, like an operator token. 401 otherwise |
| `POST /api/v1/auth/logout` | operator, viewer | `{"signed_out": bool}`: revokes the presented `bcs_` session |
| `POST /api/v1/devices/{id}/certificate` | device, mutual TLS with the current, unexpired certificate | `boswas-certificate-renewal/1`: `{"schema", "device_id", "csr_pem"}` (CSR at most 16 KiB, for a new key made on the device) → `{"device_id", "certificate_pem", "certificate_fingerprint", "expires_at"}`. Refused: `CERTIFICATE_EXPIRED` (403; enroll again), `KEY_REUSED` (400: the CSR is for the current certificate's key), `INVALID_CSR` (400), `DEVICE_RETIRED` (403). Recorded as `CERTIFICATE_RENEWED`. The replaced certificate keeps working until the device first presents the new one |

OIDC sessions are kept in memory as SHA-256 hashes of their secret (at
most 10,000; a restart signs everyone out). The audit event of a sign-in
(`OPERATOR_CHANGED`, `signed-in`) records the actor, the role, the
issuer and the subject. The role is the highest of
viewer, operator and admin whose configured values the role claim holds;
none is a refusal.

Configuration (`/etc/boswas-control-plane/control-plane.conf`, no secrets):

| Key | Default | Meaning |
|-----|---------|---------|
| `OIDC_ISSUER` | (empty: operator tokens only) | `https://` issuer; Microsoft Entra ID: `https://login.microsoftonline.com/<tenant ID>/v2.0` (one tenant) |
| `OIDC_CLIENT_ID` | (empty) | Required with an issuer |
| `OIDC_REDIRECT_URL` | (empty) | `https://<operator address>/api/v1/auth/oidc/callback`, exactly that path |
| `OIDC_SCOPES` | `openid profile email` | Must contain `openid` |
| `OIDC_ROLE_CLAIM` | `groups` | The claim whose values give the role (`roles` for application roles) |
| `OIDC_ADMIN_VALUES`, `OIDC_OPERATOR_VALUES`, `OIDC_VIEWER_VALUES` | (empty) | Comma-separated claim values per role; at least one must be set |
| `OIDC_PROVIDER_NAME` | (empty: "your organisation") | The name on the sign-in button |
| `OIDC_CA_FILE` | (empty: the system's) | CA bundle for the provider's TLS certificate |
| `OIDC_SESSION_HOURS` | `8` | 1 to 24 |
| `OIDC_CLIENT_SECRET_FILE` | `/etc/boswas-control-plane/oidc-client-secret` | Read only without systemd's credential `boswas-cp.oidc-client-secret` (`ImportCredential=` in the unit; `/etc/credstore/`, root only). A regular file that others cannot read; missing or empty: a public client |
| `CHECKPOINT_EVERY_EVENTS` | `100` | A signed audit checkpoint after this many new events (at least 1) |
| `CHECKPOINT_INTERVAL_SECONDS` | `3600` | ... and at least this often while there are new events (at least 60) |
| `ESCROW_PRIVATE_KEY_FILE` | `/etc/credstore/boswas-cp.recovery-escrow-key` | The escrow private key (below); read only without systemd's credential `boswas-cp.recovery-escrow-key` (`ImportCredential=` in the unit). Missing: devices still escrow, keys cannot be retrieved on this server |

The renewal route (since the security review) accepts a renewal only while
the presented certificate is still the device's current or hand-over one,
checked in the same write transaction as the update; otherwise 403
`CERTIFICATE_REVOKED` and a `SECURITY_EVENT`. `KEY_REUSED` compares the
two public keys in a canonical DER encoding (`openssl pkey`), so the same
EC key with a compressed point is refused too.

### Control Plane: escrowed disk recovery keys (ADR-0070)

| Method and path | Port, credentials | Request and answer |
|-----------------|-------------------|--------------------|
| `GET /api/v1/devices/{id}/recovery-key-escrow` | device, mutual TLS | `{"algorithm": "RSA-OAEP-256", "key_id", "public_key_pem"}`: the escrow public key (RSA-3072); 404 `ESCROW_NOT_CONFIGURED` without one |
| `POST /api/v1/devices/{id}/recovery-keys` | device, mutual TLS | `boswas-recovery-key-escrow/1` (below) → 201 `{"key_id", "escrowed_at"}`. Refused: `INVALID_DOCUMENT`, `ESCROW_KEY_CHANGED` (409: encrypted to another escrow key), `INVALID_CIPHERTEXT` (it does not decrypt to a recovery key for this device, volume and key, where the server holds the private key), `KEY_SUPERSEDED` (409). Recorded as `RECOVERY_KEY_ESCROWED`; older keys of the same volume become `superseded` (`RECOVERY_KEY_ROTATED`) |
| `GET /api/v1/recovery-keys?device_id=&key_id=&state=` | operator, viewer | `{"recovery_keys": [...], "retrieval": bool}`: metadata only (`device_id`, `device_name`, `key_id`, `short_id`, `volume_uuid`, `escrow_key_id`, `algorithm`, `created_at`, `escrowed_at`, `state` `active` or `superseded`, `superseded_at`, `retrieved_count`, `last_retrieved_at`, `last_retrieved_by`, `rotation_requested_at`); `key_id` may be the 8 digits shown at boot; `retrieval`: whether this server holds the private key |
| `GET /api/v1/devices/{id}/recovery-keys` | operator, viewer | The same for one device |
| `POST /api/v1/devices/{id}/recovery-keys/{key_id}/retrieve` | operator, admin | `{"reason": "10 to 500 printable characters"}` → `{"device_id", "key_id", "short_id", "volume_uuid", "retrieved_at", "recovery_key", "rotation": "requested" or "already replaced"}` with `Cache-Control: no-store`. The audit event `RECOVERY_KEY_RETRIEVED` (actor, short ID, volume, the reason) is written in the transaction before the answer; an active key gets `rotation_requested_at`. Refused: 403 for any role but admin, `REASON_REQUIRED`, 503 `ESCROW_KEY_UNAVAILABLE` (no private key here; recorded as a `SECURITY_EVENT`), `ESCROW_DECRYPT_FAILED` |

The heartbeat answer carries `recovery_key_rotation: {"key_id",
"requested_at"}` while a retrieved key is the device's active one. Audit
events never contain a key or a ciphertext. Database schema version 3 adds
the table `recovery_keys` (only ciphertext, key ID, volume UUID and the
dates above). `boswas-cp escrow init [--private-key FILE]` (as root) makes
the key once and never replaces it: the private key 0600 (directory 0700)
at `ESCROW_PRIVATE_KEY_FILE`, the public key
`/var/lib/boswas-control-plane/keys/recovery-escrow.pub` (0644).
`boswas-cp recovery-key list [--device ID] [--key-id ID]` and
`boswas-cp recovery-key show DEVICE_ID KEY_ID --reason TEXT` (32-hex key
ID; actor `local-admin:<SUDO_USER or root>`) do the same on the server.
### Audit checkpoints

Signed with the Control Plane's Ed25519 audit key
(`/var/lib/boswas-control-plane/keys/audit-signing.key`, public half
`audit-signing.pub`; made by `init`, or at the first checkpoint on an
older installation; separate from the policy key). An envelope is one
JSON object:

    {"schema": "boswas-signed-audit-checkpoint/1", "algorithm": "ed25519", "key_id": "...",
     "document": "<base64 of the canonical document>", "signature": "<base64>"}

and its document (canonical JSON: sorted keys, no spaces, ASCII):

    {"schema": "boswas-audit-checkpoint/1", "sequence": 7, "created_at": "2026-12-06T10:00:00Z",
     "event_count": 700, "last_event_id": 700, "head_hash": "<SHA-256 hash of the newest event>",
     "previous": "<SHA-256 of the previous envelope>"}

(`previous` of the first checkpoint is 64 zeros). Each envelope is stored
in the database (table `audit_checkpoints`, database schema version 2),
appended to `/var/lib/boswas-control-plane/audit/checkpoints.jsonl` (0600,
never through a link) and logged to the journal as one line
`AUDIT_CHECKPOINT <envelope>`. `boswas-cp audit verify [--checkpoints FILE]
[--public-key FILE]` reads such a file or journal lines; exit status 1 when
anything does not verify.

### Device agent: the renewal message and the managed files

- **Outgoing message** `boswas-certificate-renewal/1` (schema
  `packages/boswas-device-agent/schemas/certificate-renewal-v1.schema.json`;
  privacy allowlist `schema`, `device_id`, `csr_pem`): sent once two thirds
  of the certificate's validity have passed (of 365 days: after about
  243), retried hourly after a failure. An expired certificate stops all
  contact with the Control Plane until the device is enrolled again.
- **`boswas-device --json status`** gains `certificate`: `{"not_before",
  "expires_at", "renew_after", "state": "valid" | "renewal-due" |
  "expired"}`.
- **Managed files** the agent writes from a verified policy (0644, removed
  when the policy no longer sets them): `/var/lib/boswas/agent/managed-update.conf`
  (`CHANNEL="dev|qa|stable"`, read by `boswas-apt-sources`) and
  `/var/lib/boswas/agent/managed-security.conf` (`REQUIRED_EDR="..."`, and
  since ADR-0070 `REQUIRE_SECURE_BOOT="yes|no"` and, when the policy sets
  them, `TPM_PCRS="7 ..."` and `MAX_UPDATE_PAUSE_DAYS="0..35"`; read by
  `boswas status`, Control Center and `boswas-sysops`); and, as before, `/var/lib/boswas/compat/policy.conf`,
  now with `DIRECT_WINE`.
- **Escrow** (ADR-0070): outgoing message `boswas-recovery-key-escrow/1`
  (schema `packages/boswas-device-agent/schemas/recovery-key-escrow-v1.schema.json`;
  privacy allowlist `schema`, `device_id`, `volume_uuid`, `key_id`,
  `created_at`, `escrow_key_id`, `algorithm` (`RSA-OAEP-256`) and
  `ciphertext`: 384 bytes in base64, RSA-OAEP with SHA-256 and MGF1-SHA-256
  of the dashed recovery key, with the OAEP label
  `boswas-recovery-key/1\nDEVICE_ID\nVOLUME_UUID\nKEY_ID`; `escrow_key_id`
  the first 16 bytes of the SHA-256 of the public key's DER, in hex). Sent
  after a heartbeat when the disk's current key is not escrowed with this
  Control Plane; retried after an hour, after six hours while it has no
  escrow key. `/var/lib/boswas/agent/recovery-key-escrow.json` (0644,
  `boswas-recovery-key-escrow-state/1`: `state` `escrowed`, `unavailable`
  or `no-local-copy`, `key_id`, `volume_uuid`, `escrow_key_id`,
  `escrowed_at`, `control_plane`; never a key) is read by `boswas status`
  and Control Center. After `recovery_key_rotation` names the disk's
  current key the agent writes `/var/lib/boswas/agent/recovery-key-rotation.json`
  (0644, `boswas-recovery-key-rotation-request/1`: `key_id`,
  `requested_at`, `reason`) and starts `boswas-recovery-key-rotate.service`;
  the file goes once the disk has another key. Unenrolling removes both. After applying a new policy, and after
  unenrolling, the agent starts `boswas-apt-sources.service`,
  `boswas-wine-policy.service` and `boswas-update-resume.service`.

### Signed policy settings (optional)

Absent unless an administrator sets them, so a policy without them stays
valid for agents that predate them; an older agent refuses a policy that
uses them and keeps its current one (ADR-0069).

| Setting | Values | Applied as |
|---------|--------|------------|
| `compat.direct_wine` | `deny` (default), `allow` | `DIRECT_WINE` in the managed WinCompat policy |
| `updates.channel` | `dev`, `qa`, `stable` | `CHANNEL` in `managed-update.conf` |
| `security.required_edr` | `mdatp`, `wazuh-agent`, `falcon-sensor`, a systemd service name (`^[A-Za-z0-9][A-Za-z0-9@_.-]{0,63}$`), or `null` | `REQUIRED_EDR` in `managed-security.conf` |
| `security.require_secure_boot` | `true`, `false` (ADR-0070) | `REQUIRE_SECURE_BOOT="yes"` or `"no"` in `managed-security.conf`: with `yes` the `secure-boot` check FAILs on an installed system whose Secure Boot is off, that booted in legacy mode or whose variable cannot be read, and the desktop shows a resident notice |
| `security.tpm_pcrs` | a list holding 7 and any of 4, 9, 14, each once (ADR-0070) | `TPM_PCRS` in `managed-security.conf`; used at the next sealing (`tpm-enroll`, `tpm-reseal`, the first boot), over `/etc/boswas/disk-encryption.conf` |
| `security.max_update_pause_days` | a whole number from 0 to 35; 0: never | `MAX_UPDATE_PAUSE_DAYS` in `managed-security.conf`: the longest a person may pause automatic updates in Settings (`boswas-sysops update-pause`; without the setting 35 days). The agent then starts `boswas-update-resume.service`, which ends a pause that is longer. A value that is no such number, or a policy file that cannot be relied on, allows no pause |

The local equivalents on an unmanaged device: `DIRECT_WINE` in
`/etc/boswas/compat/policy.conf` (`deny` when missing or invalid),
`CHANNEL` and `REPOSITORY` in `/etc/boswas/update.conf`, `REQUIRED_EDR` in
`/etc/boswas/edr.conf` (a conffile of `boswas-cli`, shipped empty). A
managed file that is not a root-owned regular file without group or world
write access is not trusted: `boswas-apt-sources` ignores it, and the `edr`
check fails.

### The APT source of the Boswas repository

`boswas-apt-sources` (`/usr/lib/boswas/apt/`, run as root by
`boswas-apt-sources.service` at boot, before `apt-daily`, when `boswas-os`
is installed or upgraded, and when the agent applied a policy) writes
`/etc/apt/sources.list.d/boswas.sources`, 0644, its first line
`# Generated by boswas-apt-sources`:

    Types: deb
    URIs: <REPOSITORY of /etc/boswas/update.conf, https:// only>
    Suites: <VERSION_CODENAME of os-release>-<channel>
    Components: main
    Signed-By: /usr/share/keyrings/boswas-archive-keyring.pgp

The channel is the managed `CHANNEL` when that file is present, trusted
and valid, else `update.conf`'s. Without `REPOSITORY`, without the keyring,
or with an invalid value it removes the file (only one it wrote itself)
and writes nothing; exit status 1 for an invalid configuration. A policy
chooses the channel, never the address or the key.

Since the security review it writes, before the source and with the same
marker, `/etc/apt/preferences.d/boswas-channel.pref` (0644), and removes it
with the source (`boswas-os` removes it on purge):

    Package: *
    Pin: release o=Boswas,n=<codename>-<channel>
    Pin-Priority: 500

    Package: *
    Pin: release o=Boswas
    Pin-Priority: -1

so a mirror that serves another channel's signed release under this
channel's path offers nothing to install.

### `boswas status` check IDs

New stable IDs (category security; reported to the Control Plane with the
other posture checks): `kernel-hardening`, `password-policy`,
`ssh-hardening`, `core-dumps`, `time-sync`, `wine-direct`, `edr`. What
each reports is in `docs/administration/cli.md` and
`docs/security/benchmark.md`. Since ADR-0070 `tpm`, `disk-encryption` and
`secure-boot` keep their IDs and report device encryption: `tpm` PASS
only when a TPM protector unlocks the system disk; `disk-encryption` WARN
without a recovery key or, on an enrolled device, without escrow;
`secure-boot` FAIL when the signed policy requires it. `updates` is WARN,
never PASS, while automatic updates are paused, and its detail names the
day they resume (`automatic security updates paused until YYYY-MM-DD`);
`boswas --json update status` has `paused` and `paused_until`. Only the
status reaches the Control Plane, never the detail text.

### Other files the review changed (round 8)

| Path | Content |
|------|---------|
| `/run/boswas-winapp/winapp-exec` | Inside the WinCompat sandbox only: bubblewrap binds the runner installed at `/usr/lib/boswas/compat/winapp-exec` there, read-only, and the `boswas-winapp` AppArmor profile attaches to this path. Nothing creates `/run/boswas-winapp` on the host; the `wine-direct` check warns when it exists. The runner started on the host is unconfined and exits 77 |
| `/usr/lib/systemd/system/{systemd-user-sessions,cron,atd}.service.d/boswas-wine-policy.conf` | `Wants=` and `After=boswas-wine-policy.service` (`boswas-compat`) |
| `/etc/boswas/identity.conf` | `boswas-identity`: `OFFLINE_SIGN_IN_DAYS` (section 1) |
| `/etc/boswas/firewall/nftables.conf` | `boswas-security`: `define LOCAL_NET4 = { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 }`, `define LOCAL_NET6 = { fe80::/10, fc00::/7 }`; WS-Discovery replies (source port 3702) accepted only from those, to a port in `wsd_probe_ports`, which the output chain fills only from source ports of 32768 and up (`DYNAMIC_PORTS`) that sent to 239.255.255.250 or ff02::c port 3702 (10 s, at most 256); all six discovery rules (mDNS answers, unicast mDNS answers at TTL or hop limit 255, WS-Discovery replies) begin with `meta iiftype ether` |
| `~/.config/pkcs11/modules/NAME.module` | Control Center: `module:` is the resolved path of the library, whose folders were checked |
