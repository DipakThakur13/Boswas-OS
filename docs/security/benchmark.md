# Boswas OS hardening benchmark

Boswas OS's own hardening benchmark, organised along the sections of the
**CIS Debian Linux Benchmark**, so auditors who work with CIS benchmarks can
find each topic where they expect it. For every section: what Boswas OS does
by default, how `boswas status` checks it on a device, and how to remediate
a deviation.

- **Reference edition.** Section numbers and titles follow the structure of
  the CIS Debian Linux 12 Benchmark v1.1.0. No CIS benchmark for Debian 13
  could be verified when this was written. **To be confirmed:** the
  numbering against the edition your auditor uses.
- **No CIS text.** Only section numbers and titles are referenced; the
  recommendations themselves are CIS's and are not reproduced here.
- **Self-assessment.** `boswas status` is a local self-assessment (not
  attestation). Its results reach the Control Plane in the device's
  compliance report. Run it as root for the checks that need it
  (`root-account`, `winapp-confinement`, `wine-direct`). Since
  `boswas --json status` returns machine-readable results, an auditor can
  collect them from a fleet through the Control Plane's API.
- **Not a CIS certification.** Boswas OS has not been assessed by CIS or with
  CIS-CAT. Where Boswas deliberately differs from what the CIS benchmark
  recommends, the table says so and why.

Status column: **Implemented** (default on every installed device),
**Partial**, **Deviation** (deliberately different, with the reason),
**Gap** (not done yet; remediation is the organisation's or a later
release's), **N/A** (does not apply to Boswas OS).

## 1 Initial Setup

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 1.1.1 Configure Filesystem Kernel Modules | Debian's defaults: rarely used filesystem modules are not blacklisted. USB storage: a policy framework exists, not enforced (`/etc/boswas/usb-policy/policy.conf`). `squashfs` is needed by the live medium | `usb-policy` (INFO) | `install <module> /bin/false` drop-ins in `/etc/modprobe.d/` for unused filesystems; USB storage enforcement is planned | Gap |
| 1.1.2 Configure Filesystem Partitions | One encrypted volume: LVM inside LUKS2 with the guided "atomic" recipe (`/` and swap). No separate `/tmp`, `/var`, `/var/log`, `/home` with `nodev`/`nosuid`/`noexec` | `disk-encryption` (FAIL if `/` is not encrypted) | A custom partman recipe in `installer/configuration/preseed.cfg`; `tmp.mount` for a `/tmp` tmpfs with `nosuid,nodev` | Partial (encryption: implemented; separate partitions: gap) |
| 1.2.1 Configure Package Repositories | Only signature-verified sources: Debian's archive with the Debian keyring; the Boswas repository only with `Signed-By` the Boswas archive key (`docs/security/release-signing.md`); live medium's unsigned pool removed at installation | `apt-trust` (FAIL for `trusted=yes`) | Remove the offending source | Implemented |
| 1.2.2 Configure Package Updates | unattended-upgrades daily, Debian security origin only, no automatic reboot | `updates` (WARN if disabled or lists older than 7 days) | `apt-get update`; re-enable `APT::Periodic::Unattended-Upgrade` | Implemented |
| 1.3.1 Configure AppArmor | AppArmor enabled (Debian kernel default LSM), Debian's profiles, the Boswas profiles `boswas-winapp` (Windows applications) and `boswas-wine-direct` (Wine outside the sandbox), all enforcing (`boswas-wine-direct` has not yet run on a kernel with AppArmor enforcing) | `apparmor`, `winapp-confinement`, `wine-direct` | `systemctl enable --now apparmor`; `aa-enforce`; `systemctl start boswas-wine-policy.service` | Implemented (Partial: browsers use Debian's profiles only) |
| 1.4 Configure Bootloader | Debian-signed shim, GRUB and kernel, Secure Boot enforced on the ISO; the disk is encrypted, so the boot menu cannot read the system. No GRUB password | `secure-boot` (WARN if off) | GRUB superuser and `password_pbkdf2` in a `/etc/grub.d` drop-in if the threat model needs it | Partial |
| 1.5 Configure Additional Process Hardening | Kernel hardening (`/usr/lib/sysctl.d/60-boswas-hardening.conf`): `kptr_restrict=2`, `dmesg_restrict=1`, unprivileged BPF off, `ptrace_scope=1`, kexec off, restricted SysRq, protected links and FIFOs, `fs.suid_dumpable=0`. ASLR is Debian's default. Unprivileged user namespaces stay enabled (Flatpak, browser and WinCompat sandboxes) | `kernel-hardening` (WARN on any difference), `core-dumps` | Remove the overriding file in `/etc/sysctl.d/`; `sysctl --system` | Implemented (Deviation: user namespaces enabled) |
| 1.6 Configure Command Line Warning Banners | Boswas OS banners in `/etc/issue`, `/etc/issue.net` and the message of the day, without system details beyond the product name | (none) | Add the organisation's legal notice to `/etc/issue` and `/etc/issue.net` | Partial |
| 1.7 Configure GNOME Display Manager | No GDM. The login screen is the Boswas greeter on greetd, run as an unprivileged user: no automatic login on installed systems (the build fails otherwise), text-login fallback. The lock screen locks after at most 10 minutes, before suspend and on Super+L | `screen-lock` | `[policy] lock_idle_max_seconds` in `/etc/boswas/compositor.toml` | N/A (equivalent controls implemented) |

## 2 Services

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 2.1 Configure Server Services | No remote-access server is installed: openssh-server, cups-browsed, KDE Connect and PackageKit are pinned out of the image; a later installation of openssh-server is not enabled (systemd preset). CUPS, avahi-daemon, ipp-usb and pcscd run with Debian's configuration for printing, discovery and smart cards (ADR-0067); the firewall lets in only discovery answers from the local link | `ssh-server`, `ssh-hardening`, `firewall` | Remove or disable the service; inbound traffic is dropped by the firewall anyway | Implemented |
| 2.2 Configure Client Services | Debian's desktop defaults; the image's package lists name no legacy cleartext clients (telnet, rsh, ftp); whether a dependency brings one is visible in the build manifest and the SBOM | (none) | `apt purge` unwanted clients | Partial |
| 2.3 Configure Time Synchronization | systemd-timesyncd (Debian's default) | `time-sync` (WARN if no time service runs) | `systemctl enable --now systemd-timesyncd`; set the organisation's NTP servers in `/etc/systemd/timesyncd.conf.d/` | Implemented |
| 2.4 Job Schedulers | Debian's defaults; cron access is not restricted | (none) | `/etc/cron.allow` and `/etc/at.allow` if users must not schedule jobs | Gap |

## 3 Network

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 3.1 Configure Network Devices | NetworkManager manages interfaces; IPv6 stays enabled; Bluetooth is available to the user (pairing only after the user's answer in the shell, ADR-0066) | (none) | Disable radios by policy where required | Partial |
| 3.2 Configure Network Kernel Modules | Debian's defaults: dccp, tipc, rds and sctp are not blacklisted (they autoload only on use) | (none) | `install <module> /bin/false` drop-ins in `/etc/modprobe.d/` | Gap |
| 3.3 Configure Network Kernel Parameters | No routing; ICMP redirects neither accepted nor sent; no source routing; SYN cookies; broadcast pings ignored (same sysctl file) | `kernel-hardening` | As 1.5 | Implemented |

## 4 Host Based Firewall

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 4.1 Configure a single firewall utility | nftables only (no ufw, no iptables rules) | `firewall` | (none) | Implemented |
| 4.2 Configure UncomplicatedFirewall | ufw is not used | (none) | (none) | N/A |
| 4.3 Configure nftables | `/etc/boswas/firewall/nftables.conf`: inbound and forward default drop, loopback and replies allowed, ICMP needed by IP, mDNS answers and WS-Discovery replies from the local link only (ADR-0067; since the internal security review WS-Discovery replies only from private and link-local addresses, and every discovery rule only on Ethernet-like interfaces, never through a tunnel), rate-limited drop log; outbound allowed (a workstation) | `firewall` (FAIL if nftables is inactive) | `systemctl enable --now nftables`; local additions in `/etc/boswas/firewall/input.d/` | Implemented (Deviation: outbound open by design; egress control belongs to the network) |
| 4.4 Configure iptables | iptables is not used | (none) | (none) | N/A |

## 5 Access Control

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 5.1 Configure SSH Server | Not installed. If an administrator installs it, the Boswas drop-in applies: no root login, keys only (no passwords, no keyboard-interactive), no empty passwords, 3 tries, no X11 forwarding | `ssh-server` (WARN if running), `ssh-hardening` (FAIL for root or password logins) | Restore `/etc/ssh/sshd_config.d/50-boswas.conf`; remove earlier files that override it (the first value wins) | Implemented |
| 5.2 Configure privilege escalation | sudo for the installer-created administrator with the user's own password, `use_pty`, 5-minute timestamp, 3 tries, no NOPASSWD rules; every use is logged (journal, auditd watches on sudoers). Privileged desktop actions go through polkit and `boswas-sysops`'s typed operations | `root-account` | Remove NOPASSWD rules; restore `/etc/sudoers.d/boswas` | Implemented |
| 5.3 Pluggable Authentication Modules | pam_pwquality: at least 12 characters, 2 character classes, dictionary and user-name checks, enforced for root; Debian 13's yescrypt hashes. No account lockout after failed attempts (pam_faillock) | `password-policy` | Restore `/etc/security/pwquality.conf.d/50-boswas.conf`; add pam_faillock if lockout is required (mind the lock screen: a locked account cannot unlock the session) | Partial |
| 5.4 User Accounts and Environment | Root locked by the installer; no hidden or shared accounts. No password ageing (NIST SP 800-63B advises against forced periodic changes). Shell timeouts are replaced by the enforced screen lock | `root-account` (as root) | `passwd -l root` | Implemented (Deviation: no password ageing) |

## 6 Logging and Auditing

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 6.1 System Logging | Persistent journal, compressed, 1 GB / 90 days; no rsyslog by default. Forwarding to a SIEM: `docs/security/edr.md` | (none) | `journalctl --verify`; configure forwarding | Partial (no remote forwarding by default) |
| 6.2 System Auditing | auditd with the Boswas rules: identity files, sudoers, polkit, `/etc/boswas`, AppArmor and audit configuration, sshd drop-ins, APT sources, kernel modules, time changes. Out of scope by design: users' command lines and file reads (`docs/security/privacy.md`) | `audit` (FAIL if auditd is inactive) | `systemctl enable --now auditd`; `augenrules --load` | Implemented (Deviation: narrower rule set, for privacy) |
| 6.3 Configure Integrity Checking | No AIDE. Package files can be checked with `dpkg --verify`; the Control Plane's audit trail has signed checkpoints | (none) | Install and initialise `aide` (Debian 13 package) with a daily check, if file integrity monitoring is required; or rely on the EDR's | Gap |

## 7 System Maintenance

| CIS section | Boswas OS default | `boswas status` | Remediation | Status |
|-------------|-------------------|-----------------|-------------|--------|
| 7.1 System File Permissions | Debian's permissions for passwd, shadow, group and gshadow. Boswas packages ship no world-writable and no set-user-ID or set-group-ID files (package tests) | (none) | `dpkg --verify`; `find / -xdev -perm -0002 -type f` | Partial (Boswas files tested; the rest is Debian's) |
| 7.2 Local User and Group Settings | Only root has UID 0; root is locked; the installer creates one administrator | `root-account` | Remove extra UID-0 accounts | Implemented |

## Boswas controls beyond the CIS sections

| Control | Boswas OS default | `boswas status` |
|---------|-------------------|-----------------|
| Full-disk encryption | LUKS2 for `/` (installer policy), with a 48-digit recovery key, a TPM protector sealed at the first boot, and on managed devices the recovery key escrowed to the Control Plane (ADR-0070) | `disk-encryption` |
| Secure Boot, TPM | Secure Boot enforced on the ISO, and required on installed devices where the signed policy says so (`security.require_secure_boot`); the TPM 2.0 unlocks the disk (PCR 7 by default) | `secure-boot`, `tpm` |
| Screen lock | at most 10 minutes, enforced by policy | `screen-lock` |
| Windows applications | one sandbox per application (bubblewrap + `boswas-winapp` AppArmor profile, attached only inside the sandbox); Debian's Wine loaders started directly outside it are denied, which stops casual use, not a determined user (the dynamic loader, user namespaces and a copied Wine remain ways around it) | `winapp-confinement`, `wine-direct` |
| Endpoint detection and response | the EDR agent the organisation requires must run (signed policy) | `edr` |
| Signed updates | Debian archive and Boswas repository, `Signed-By`, `Valid-Until` | `apt-trust`, `updates` |
| Device management | mutual TLS, signed policies, certificates renewed before expiry | `agent`, `enrollment` (informational) |

## New checks of this benchmark

| Check | PASS | WARN / FAIL |
|-------|------|-------------|
| `kernel-hardening` | every kernel parameter of the Boswas sysctl baseline is in effect | WARN lists the parameters that differ |
| `password-policy` | pwquality minimum length at least 12, at least 2 classes, `enforce_for_root`, pam_pwquality in `common-password` | WARN names what is weaker |
| `ssh-hardening` | no SSH server, or one with no root login, no passwords, no keyboard-interactive login, no X11 forwarding and at most 4 tries (the first value of each keyword counts, as for sshd) | FAIL for root, password or empty-password logins; WARN for the rest |
| `core-dumps` | `fs.suid_dumpable=0` | WARN otherwise |
| `time-sync` | systemd-timesyncd, chrony, ntpsec, ntp or openntpd active | WARN if none |
| `wine-direct` | the `boswas-wine-direct` profile is enforcing (as root); the text says it stops casual use, not a determined user, and that the dynamic loader, user namespaces and a copied Wine are not blocked | WARN if allowed by policy or not loaded, or when `/run/boswas-winapp` exists on the host (it should exist only inside the sandbox) |
| `edr` | the required EDR agent's service is installed and active | FAIL if required and missing or stopped |

Tests: `packages/boswas-cli/tests/test_hardening.py`.
