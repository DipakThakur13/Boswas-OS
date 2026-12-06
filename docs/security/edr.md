# Endpoint detection and response (EDR) and SIEM forwarding

Boswas OS does not ship an EDR product of its own. It makes an
organisation's EDR **required and verifiable**: a posture check fails, and
the device becomes non-compliant in the Control Plane, when the EDR agent
the organisation requires is not installed and running. This document
describes the check, how common EDR agents are deployed on Boswas OS, and
how the audit and system logs reach a SIEM.

## The `edr` posture check

`boswas status` (and the device agent's compliance report to the Control
Plane) contains the check `edr`.

**Which agent is required:**

- on a managed device: the signed Control Plane policy,
  `"security": {"required_edr": "<name>"}` (dashboard: Policies, "Device
  security and updates", Required EDR agent). The device agent writes it to
  `/var/lib/boswas/agent/managed-security.conf`;
- on an unmanaged device: `REQUIRED_EDR` in `/etc/boswas/edr.conf`
  (shipped empty by `boswas-cli`);
- the name is a known agent or any systemd service:

  | `REQUIRED_EDR` | Service checked |
  |----------------|-----------------|
  | `mdatp` | `mdatp.service` (Microsoft Defender for Endpoint on Linux) |
  | `wazuh-agent` | `wazuh-agent.service` (Wazuh agent) |
  | `falcon-sensor` | `falcon-sensor.service` (CrowdStrike Falcon sensor) |
  | anything else, e.g. `acme-edr` | `acme-edr.service` |

**Results:**

| Result | When |
|--------|------|
| PASS | the service's unit file is installed and the service is active |
| FAIL | required, but the unit file is missing or the service is not active; also for an invalid name or a managed file another user could write. The device is `NON_COMPLIANT` |
| INFO (unscored) | nothing required; a known agent that runs anyway is named |
| UNKNOWN | systemd is not running (a container or chroot) |

The check reads unit files and asks systemd whether the service is active.
It does not talk to the EDR product and cannot tell whether the product is
correctly onboarded to its cloud console or healthy; that is what the EDR
vendor's own console reports.

**In the Control Plane** the device page's Compliance panel shows "Endpoint
detection and response" with the result, the compliance checks list it,
and a device with a failed check counts as non-compliant.

## Deploying an EDR agent on Boswas OS

None of these products is a Debian package: they are not in Debian 13's
main, contrib or non-free-firmware areas (checked against the trixie
package indices). Each vendor publishes its own Debian packages. The
general procedure:

1. **Get the vendor's package** from the vendor's signed APT repository, or
   mirror the vendor's `.deb` into the Boswas repository (publish it with
   `build/scripts/release-repo.py`, so devices install it signed by the
   Boswas key with the rest of the fleet's updates).
2. **Install it** like any package: an administrator on the device, or for
   a vendor repository a deb822 source with `Signed-By` pointing at the
   vendor's key in `/etc/apt/keyrings/` (never `trusted=yes`: `boswas
   status` fails then).
3. **Onboard it** with the vendor's onboarding file or command (tenant,
   customer or manager ID). Keep onboarding secrets out of images and out
   of `/etc/boswas`.
4. **Require it** by policy (`required_edr`), so every device that lacks it
   or where it stops shows as non-compliant.

Verify support first: what follows is what each vendor generally
documents; whether a vendor supports Debian 13 and kernel 6.12 has **not**
been verified for this document. Check the vendor's current system
requirements before deployment and test on a pilot device (channel `qa`).

### Microsoft Defender for Endpoint on Linux (`mdatp`)

- Microsoft distributes the `mdatp` package for Debian-based systems from
  its own package repository and onboards devices with an onboarding
  package downloaded from the Microsoft Defender portal.
- Debian 13 support: not verified here; Microsoft lists supported
  distributions and versions in its system requirements.
- On Boswas OS, check after onboarding: `mdatp health`, and `boswas status`
  (`edr: PASS` with `REQUIRED_EDR="mdatp"`). Watch for interaction with
  the Boswas audit rules if the product is configured to use auditd as an
  event source, and exclude nothing of the Boswas WinCompat sandboxes from
  scanning that your security team wants scanned.

### Wazuh agent (`wazuh-agent`)

- Wazuh is open source (GPL-2.0); the agent is installed from Wazuh's own
  APT repository and registered with a Wazuh manager (the manager's address
  in the agent configuration or at install time).
- Debian 13 support: not verified here.
- The agent can read the systemd journal and the audit log
  (`/var/log/audit/audit.log`), so it also forwards the Boswas audit
  events (see below).

### CrowdStrike Falcon sensor (`falcon-sensor`)

- The sensor `.deb` is downloaded from the Falcon console; it is
  registered with the customer ID (`falconctl`).
- Debian and kernel support follow CrowdStrike's support matrix, which is
  available to customers; not verified here.

### Others

Any agent that runs as a systemd service can be required by its service
name (`REQUIRED_EDR="<service>"`).

### Things to check with any EDR on Boswas OS

- **Secure Boot:** an agent that loads its own kernel module needs that
  module signed with a key the firmware trusts (MOK); agents that use eBPF
  do not. Boswas OS is built to boot with Secure Boot on (the device
  reports its state, `secure-boot`; a signed Control Plane policy can
  require it, `security.require_secure_boot`, and the check then fails on
  an installed device with Secure Boot off, ADR-0070).
- **AppArmor:** Boswas confines Windows applications (`boswas-winapp`) and
  denies running Debian's Wine loaders outside that sandbox
  (`boswas-wine-direct`); an EDR agent runs outside both and is not
  affected by them. That denial stops casual use, not a determined user
  (the dynamic loader, user namespaces and a copied Wine get around it):
  an EDR agent that records process starts would show them.
- **Privacy:** an EDR agent records process, file and network activity of
  the employees using the device. `docs/security/privacy.md` states what
  Boswas OS itself collects; an EDR deployment is the organisation's
  decision and must be documented and agreed (works council, data
  protection officer) separately.

## Forwarding audit and system logs to a SIEM

What exists on every device:

- **auditd** with the Boswas rules (identity, privilege, security
  configuration, software sources, kernel modules, time:
  `security/audit/rules.d/50-boswas.rules`), writing
  `/var/log/audit/audit.log`;
- **the systemd journal**, persistent, 1 GB / 90 days
  (`security/audit/journald.conf.d/50-boswas.conf`), which also receives
  AppArmor denials (for example `profile="boswas-wine-direct"`), sudo, the
  device agent, the firewall's drop log and the Control Plane's
  `AUDIT_CHECKPOINT` lines on its server.

Three ways to forward them, all with Debian 13 packages (checked in the
trixie indices):

1. **The EDR or SIEM agent itself** (Wazuh, or a vendor's log collector)
   reading the journal and the audit log.
2. **systemd-journal-upload** (package `systemd-journal-remote`): sends the
   journal over HTTPS with a client certificate to a
   `systemd-journal-remote` receiver or a SIEM that accepts it.

   ```ini
   # /etc/systemd/journal-upload.conf.d/50-siem.conf
   [Upload]
   URL=https://siem.example:19532
   ServerKeyFile=/etc/ssl/private/journal-upload.key
   ServerCertificateFile=/etc/ssl/certs/journal-upload.pem
   TrustedCertificateFile=/etc/ssl/certs/siem-ca.pem
   ```

   then `systemctl enable --now systemd-journal-upload.service`. To include
   audit events in the journal as well, enable the audit dispatcher's
   syslog plugin (package `audispd-plugins`: `active = yes` in
   `/etc/audit/plugins.d/syslog.conf`).
3. **rsyslog** (package `rsyslog`, TLS with `rsyslog-gnutls` or
   `rsyslog-openssl`): reads the journal and forwards over TLS (RFC 5425):

   ```
   # /etc/rsyslog.d/50-siem.conf
   module(load="imjournal")
   global(DefaultNetstreamDriverCAFile="/etc/ssl/certs/siem-ca.pem")
   action(type="omfwd" target="siem.example" port="6514" protocol="tcp"
          StreamDriver="gtls" StreamDriverMode="1" StreamDriverAuthMode="x509/name"
          StreamDriverPermittedPeers="siem.example")
   ```

None of these forwarding settings has been tried against a real SIEM.
Boswas OS ships none of these configurations enabled: the SIEM's address,
its CA and the client certificates are the organisation's. Configure them
with the device management of your choice, or ship them as a package in the
Boswas repository.

**Control Plane:** forward the Control Plane server's journal too. Its
`AUDIT_CHECKPOINT {...}` lines are the signed checkpoints of the audit
trail; with those copies in the SIEM, `boswas-cp audit verify --checkpoints
FILE --public-key FILE` detects a Control Plane database that was changed
or rolled back on the server.
