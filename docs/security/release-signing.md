# Release signing and key custody

Boswas OS signs what it ships: the Boswas APT repository that devices
update from, and the release files of every build (the ISO, its SBOM and
manifest, the Control Plane package). This document describes what is
signed, how devices trust it, how the signing key is kept, rotated and
revoked, and the commands. It closes roadmap milestone M9 ("signed
releases") on the tooling side; the key ceremony and the repository server
are steps the owner still has to take (see [Not done yet](#not-done-yet)).

## What is signed

| Artefact | Signature | Checked by |
|----------|-----------|------------|
| APT repository, one suite per update channel: `trixie-dev`, `trixie-qa`, `trixie-stable` | `InRelease` (cleartext-signed) and `Release` + `Release.gpg` (detached), SHA-512 digest; `Release` lists SHA-256 and SHA-512 of every index, `Packages` lists SHA-256 and SHA-512 of every `.deb` | apt on every device (Debian 13 verifies with `sqv`), with the Boswas key only (`Signed-By`) |
| Release files of a build: ISO, SBOM, manifest, Control Plane `.deb` | `SHA256SUMS` + `SHA256SUMS.sign`, `SHA512SUMS` + `SHA512SUMS.sign`, and a detached `<file>.sig` for each file | whoever installs or audits a build (`release-repo.py verify-artifacts`, `sqv` or `gpgv`) |
| Device policies, audit checkpoints | Ed25519 keys of the Control Plane (not this key; see `docs/device-management/control-plane.md`) | the device agent; `boswas-cp audit verify` |

Properties of the repository the tool enforces:

- **Immutable pool.** A published `package_version_arch.deb` is never
  replaced by different content; publishing a changed package needs a new
  version. Promotion (`qa` to `stable`) re-signs the same files: what was
  tested is what ships.
- **Freshness.** Every `Release` carries `Valid-Until` (14 days by
  default). A device refuses metadata past that date, so a mirror or an
  attacker cannot keep serving an old, vulnerable package set. The suites
  must be re-signed (`resign`) before then, e.g. weekly.
- **Consistency.** Indexes are also published under `by-hash/` (SHA-256 and
  SHA-512, `Acquire-By-Hash: yes`), so a device that updates while the
  repository changes never mixes old and new indexes.
- **Verified before published.** Every signature the tool makes is verified
  with the public key at once, with `sqv` (the verifier of Debian 13's apt)
  when it is installed, else `gpgv`; a signature that does not verify is not
  published.

## How a device trusts the repository

- `boswas-os` ships the **public** key as
  `/usr/share/keyrings/boswas-archive-keyring.pgp` once it exists in the
  repository as `config/apt/boswas-archive-keyring.pgp` (exported with
  `release-repo.py export-key` at the key ceremony). Until then nothing is
  shipped and devices use Debian's archive only.
- `boswas-apt-sources.service` (in `boswas-os`) writes
  `/etc/apt/sources.list.d/boswas.sources`:

  ```
  Types: deb
  URIs: https://repo.example/boswas-os
  Suites: trixie-stable
  Components: main
  Signed-By: /usr/share/keyrings/boswas-archive-keyring.pgp
  ```

  - `URIs` is `REPOSITORY` of `/etc/boswas/update.conf` (from
    `BOSWAS_REPOSITORY` in `config/boswas/release.conf` at build time); it
    must be `https://`.
  - The suite is `<Debian codename>-<channel>`; the channel is `CHANNEL` of
    `update.conf`, or the channel the device's **signed Control Plane
    policy** selects (`updates.channel`, applied by the device agent through
    `/var/lib/boswas/agent/managed-update.conf`).
  - A policy chooses the channel only, never the address or the key.
  - **The channel pin** (since the internal security review of round 8):
    before the source, `boswas-apt-sources` writes
    `/etc/apt/preferences.d/boswas-channel.pref`, which gives Boswas
    packages from the release named `<codename>-<channel>` priority 500
    and every other Boswas release priority -1:

    ```
    Package: *
    Pin: release o=Boswas,n=trixie-stable
    Pin-Priority: 500

    Package: *
    Pin: release o=Boswas
    Pin-Priority: -1
    ```

    One key signs every channel, and apt alone does not tie a source to
    its suite: without the pin a compromised mirror could serve the dev
    channel's validly signed release under the stable path, and apt would
    only warn until it had cached a release for that source (a device's
    first update, or the first after a channel change). With the pin the
    swapped release has no candidate (tested with apt 2.7). The pin goes
    with the source, and `boswas-os` removes it on purge. **What it does
    not cover:** a compromise of the signing key itself, which signs every
    channel; per-channel signing subkeys (and a keyring per channel) are
    the follow-up.
  - Without a repository, without the keyring, or with any invalid value,
    the source is removed: there is never an unsigned or `trusted=yes`
    Boswas source. `boswas status` (`apt-trust`) fails for any `trusted=yes`
    source.
- Unattended upgrades install Debian's security updates and the Boswas
  repository's updates (`origin=Boswas,label=Boswas OS`,
  `52boswas-unattended-upgrades`, owned by `boswas-security`; ADR-0081),
  of the device's channel only: the channel's pin gives every other
  Boswas release priority -1.

## Key custody

One OpenPGP key: the **Boswas OS archive key**.

| Part | Algorithm | Lifetime | Where it lives | Used for |
|------|-----------|----------|----------------|----------|
| Primary key | Ed25519, certify only | 5 years | **Offline only**: on two encrypted offline media (or two OpenPGP smartcards) in separate safes; created and used on an air-gapped machine booted from a read-only medium | certifying subkeys, revoking, extending expiry |
| Signing subkey | Ed25519, sign only | 1 year | an OpenPGP smartcard or HSM on the signing host (`keytocard`); or a passphrase-protected key file that exists only during a signing step | `InRelease`, `Release.gpg`, release files |
| Revocation certificate | for the primary key | (none) | offline, with the primary key, in a third location | revoking the whole key if the primary is lost or compromised |

Rules:

- **Never in the repository, a CI log or an image.** The tool imports a key
  file into a private GnuPG home (mode 0700) that exists only while it runs;
  `.gitignore` and the static tests refuse private key material.
- **Two people.** The ceremony and every use of the primary key need two
  named release managers; signing releases needs one of them and an
  approved promotion (`docs/architecture/update-architecture.md`).
- **The signing host** is a dedicated, patched machine without inbound
  network access, used for signing only; the smartcard's PIN is held by the
  release managers.
- **Passphrases** never go on a command line: smartcards ask through
  gpg-agent's pinentry; a key file's passphrase can be given as a file
  (`--passphrase-file`, mode 0600, on an encrypted volume).

### Ceremony (once)

On the air-gapped machine (example identity; the fingerprints go into the
ceremony record signed by both release managers):

```sh
export GNUPGHOME=$(mktemp -d) && chmod 700 "$GNUPGHOME"
gpg --quick-gen-key "Boswas OS Archive Signing Key <security contact>" ed25519 cert 5y
FPR=<fingerprint of the new primary key>
gpg --quick-add-key "$FPR" ed25519 sign 1y
gpg --output boswas-archive-revocation.asc --gen-revoke "$FPR"
gpg --armor --export-secret-keys "$FPR" > primary-offline.asc          # to the offline media
gpg --armor --export-secret-subkeys "<subkey fingerprint>!" > signing-subkey.asc
# move the signing subkey to the smartcard (gpg --edit-key "$FPR", key 1, keytocard)
build/scripts/release-repo.py export-key --key-file signing-subkey.asc \
    --output config/apt/boswas-archive-keyring.pgp                     # public key only
```

Commit `config/apt/boswas-archive-keyring.pgp` (public) and set
`BOSWAS_REPOSITORY` in `config/boswas/release.conf`. The next image and
`boswas-os` update give devices the key and the source.

### Rotation

- **Signing subkey, yearly** (before it expires): on the air-gapped machine
  add a new signing subkey (`gpg --quick-add-key "$FPR" ed25519 sign 1y`),
  move it to the card, export the public key again and ship it in
  `boswas-os`. The primary fingerprint stays the same; devices verify the
  new subkey's signatures as soon as the updated keyring is installed. Keep
  signing with the old subkey until the fleet has the new keyring.
- **Primary key, every five years or after a compromise**: create a new key
  in a ceremony, ship a keyring with **both** keys in `boswas-os` (signed by
  the old key), switch signing to the new key once the fleet reports the
  new `boswas-os` version (Control Plane inventory), then remove the old key
  from the keyring.

### Revocation

- **Signing subkey lost or compromised:** revoke it with the primary key
  (`gpg --edit-key`, `key 1`, `revkey`), add a new subkey, re-sign every
  suite with the new subkey (`resign`), and ship the updated keyring in
  `boswas-os`. apt honours the revocation once the keyring is installed;
  until then `Valid-Until` bounds how long old, attacker-signed metadata
  can be replayed. Announce it as a security advisory (`SECURITY.md`).
- **Primary key compromised:** import the revocation certificate, publish
  it, and replace the key as for a primary rotation; devices that cannot
  receive the new keyring through the repository get it with a new image.

## Commands

`build/scripts/release-repo.py` (Python 3, `gpg` and `dpkg-deb`; `sqv` or
`gpgv` to verify; all Debian 13 packages):

```sh
R=/srv/boswas-repo
KEY="--key-id <signing subkey fingerprint>"            # smartcard / HSM through gpg-agent
# or: KEY="--key-file signing-subkey.asc --passphrase-file /run/secrets/pass"

release-repo.py publish --repo $R --channel dev $KEY build/output/debs/   # the channel: exactly these packages
release-repo.py promote --repo $R --from dev --to qa $KEY             # the same files, re-signed
release-repo.py promote --repo $R --from qa --to stable $KEY
release-repo.py resign  --repo $R $KEY                                 # new Date and Valid-Until (weekly)
release-repo.py verify  --repo $R --keyring config/apt/boswas-archive-keyring.pgp
```

Release files of a build. `build.sh` writes the SBOM itself in every
build (ADR-0072), from the chroot's package database before the chroot is
removed, with the equivalent of:

```sh
build/scripts/generate-sbom.py --output build/output/Boswas-OS-v3-alpha-amd64.sbom.cdx.json \
    --dpkg-status <chroot>/var/lib/dpkg/status --chroot <chroot> --debs <built debs> \
    --image-info <image-info>
```

(by hand only to make it again from a work tree kept with `--keep-work`,
the only case in which the chroot still exists). The release manager then
signs the release files on the signing host:

```sh
release-repo.py sign-artifacts $KEY build/output/Boswas-OS-v3-alpha-amd64.iso \
    build/output/Boswas-OS-v3-alpha-amd64.sbom.cdx.json build/output/Boswas-OS-v3-alpha-amd64.manifest.txt \
    build/output/boswas-control-plane_*.deb
```

Anyone can check a build with the public key:

```sh
release-repo.py verify-artifacts --dir build/output --keyring boswas-archive-keyring.pgp
# or by hand:
sqv --keyring boswas-archive-keyring.pgp SHA256SUMS.sign SHA256SUMS && sha256sum -c SHA256SUMS
```

The SBOM (CycloneDX 1.5 JSON) lists every Debian package of the image with
its version, architecture, source package and licences from its copyright
file, every Boswas package with its SHA-256, and every Rust crate of the
desktop and the boot screen with its checksum and licence; it is signed with
the other release files.

## Tests

`build/scripts/tests/` (run from `tests/packages/test_packages.sh`):

- a throwaway offline-primary key made in the test (certify-only primary,
  signing subkey, only the subkey given to the tool);
- `.deb` files made with `dpkg-deb`, a repository published, promoted and
  re-signed;
- apt itself, with a private configuration and `Signed-By`:
  - accepts it over `file:` and HTTP (indexes fetched by hash);
  - refuses another key (`NO_PUBKEY`), a changed byte of `InRelease`
    (`BADSIG`), a changed `.deb` (hash mismatch) and expired metadata;
- the tool's own verification detects every tampering;
- release files: checksums and detached signatures verify, and fail after
  one changed byte;
- the SBOM validates against the official CycloneDX 1.5 schema when the
  schema files are provided (`BOSWAS_CYCLONEDX_SCHEMA_DIR`).

## Not done yet

- **The key ceremony** and the publication of the public key: until
  `config/apt/boswas-archive-keyring.pgp` is committed, devices have no
  Boswas key and no Boswas source.
- **The repository server** (`REPOSITORY`): any HTTPS static file server
  serving the repository directory; none exists yet.
- **Signing in the build:** `build.sh` calls `generate-sbom.py` in every
  build (since ADR-0072; the round-8 image's SBOM has 2,028 components,
  and was not validated against the CycloneDX schema in that build), but
  not `sign-artifacts`: the signing key is deliberately not available to
  the build, and the release manager signs on the signing host.
- **Verified with Debian 13's apt:** the tests ran against apt 2.8 with
  `gpgv` in the development sandbox. They use `sqv` automatically where it
  is installed (Debian 13's apt depends on it), which is the case in the
  Debian 13 builder.
