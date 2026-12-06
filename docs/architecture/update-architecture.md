# Update architecture

Employee devices must never follow arbitrary upstream changes directly. The
target flow:

```
Debian upstream (deb.debian.org, security.debian.org)
        │
        ▼
Boswas Intake       mirror/snapshot of Debian + Boswas packages
        │
        ▼
Automated tests     ./build.sh && ./test.sh (boot, security, packages, WinCompat)
        │
        ▼
Boswas QA repo      channel "qa": platform/security team devices (ring R1)
        │
        ▼
Human approval      change review, CVE triage, sign-off
        │
        ▼
Boswas Stable repo  channel "stable": employee devices (rings R2/R3)
        │
        ▼
Employee devices    APT + Boswas agent reconcile to the approved state
```

## Channels

| Channel | Ring | Audience | Rule |
|---------|------|----------|------|
| `dev` | R0 Lab | OS engineering, disposable devices | Every build; may break |
| `qa` | R1 Pilot | Platform and security team | Builds that passed automated tests |
| `stable` | R2 Standard / R3 Critical | Employees; sensitive systems (manual approval) | Promoted only after human approval |

A device's channel is `CHANNEL` in `/etc/boswas/update.conf`, unless its
signed Control Plane policy chooses one (`updates.channel`, ADR-0069),
which the device agent writes to `/var/lib/boswas/agent/managed-update.conf`.
The image default comes from `BOSWAS_CHANNEL` in
`config/boswas/release.conf`. Each channel is a suite of the Boswas
repository, `<Debian codename>-<channel>`: `trixie-dev`, `trixie-qa`,
`trixie-stable`.

## v1 alpha (interim)

No Boswas repository exists yet. Devices therefore:

1. use Debian's archive for APT sources, as set by the installer;
2. apply **Debian security updates only**, automatically through
   unattended-upgrades (`boswas-security`: `21boswas-periodic`,
   `52boswas-unattended-upgrades`), without automatic reboots;
3. receive everything else (point releases, Boswas packages) only by
   installing a newer image or through administrator action.

## The signed repository (ADR-0069)

The tooling exists; the repository does not yet. Details, key custody and
commands: [docs/security/release-signing.md](../security/release-signing.md).

- **Publishing:** `build/scripts/release-repo.py publish` puts `.deb`
  files into a pool where a published file can never be replaced by other
  content, and signs the channel's suite (`InRelease`, `Release.gpg`,
  SHA-512 digest, indexes also by hash, `Valid-Until` 14 days ahead).
  `promote` moves the same files from `dev` to `qa` and from `qa` to
  `stable` and re-signs: nothing is rebuilt, so `stable` contains exactly
  what was tested. `resign` refreshes the dates before `Valid-Until`
  passes. Every signature is checked with the public key right after it
  is made.
- **Release files:** `sign-artifacts` signs the ISO, its SBOM
  (`build/scripts/generate-sbom.py`, CycloneDX 1.5) and manifest, and the
  Control Plane package (`SHA256SUMS`, `SHA512SUMS`, detached signatures).
- **Keys:** an OpenPGP archive key with an offline Ed25519 primary key and
  a one-year signing subkey on a smartcard or HSM. Only the **public** key
  is distributed: `boswas-os` installs it as
  `/usr/share/keyrings/boswas-archive-keyring.pgp` once it is committed as
  `config/apt/boswas-archive-keyring.pgp` after the key ceremony. The
  private key is never stored in Git (`.gitignore` blocks common key file
  names, and `test.sh` scans for private key material).
- **Devices:** `boswas-apt-sources.service` (in `boswas-os`) writes
  `/etc/apt/sources.list.d/boswas.sources` from `REPOSITORY` (HTTPS only;
  `BOSWAS_REPOSITORY` in `release.conf` at build time) and the channel,
  always with `Signed-By` the Boswas keyring. A policy chooses the channel,
  never the address or the key. Without a repository, without the keyring,
  or with any invalid value the source is removed and Debian's archive
  stays the only one. `config/apt/boswas.sources.example` shows the file.
- **Not done yet:** the key ceremony, a repository server, the release
  steps in `build.sh`, and unattended upgrades for the Boswas suite
  (they still install Debian security updates only).

## Rollback

- **Packages:** every promoted repository state is kept. Rolling back means
  republishing the previous known-good state, which devices then reconcile
  to. Nobody improvises on employee machines.
- **Images:** every ISO has a manifest (`build/manifest/<build-id>.json`)
  listing the exact package set. A device can be reinstalled from the last
  known-good image, then re-enrolled.
