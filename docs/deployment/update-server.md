# The update server: Boswas OS updates as Windows Update delivers them

One HTTPS server gives every Boswas OS device its updates (ADR-0081). Devices
look for updates every day and install them in the background, as Windows
Update does; **Settings > Boswas Update** shows what came and can look at
once. Nothing restarts the computer by itself: the desktop says when a
restart is needed.

| Windows | Boswas OS |
|---------|-----------|
| Windows Update servers | Your update server: a signed APT repository on any HTTPS static web host |
| Insider Canary/Dev, Beta, Release Preview, general release | The channels `dev`, `qa`, `stable` (`trixie-dev`, `trixie-qa`, `trixie-stable`); a device follows one (`CHANNEL` in `/etc/boswas/update.conf`, or the organisation's signed Control Plane policy) |
| Quality and security updates, installed automatically | Debian's security updates and every Boswas update of the device's channel, installed automatically by unattended-upgrades (`52boswas-unattended-upgrades`) |
| Feature updates (a new version) | New versions of the Boswas packages published in the channel; a new image for a new Debian release |
| Microsoft signs updates | Your archive key signs every channel (`InRelease`); devices accept nothing else (`Signed-By`) |

What the server holds is plain files, so any host that serves files over
HTTPS works: a small virtual server with Caddy or nginx, object storage
with a CDN, or web hosting with SSH access. Nothing runs on it.

## Once: set it up

1. **A name and a host.** For example `updates.example.com` on a small
   virtual server (Debian 13, 2 GB of memory is plenty), its web root
   `/srv/www/updates`, and an account that may write there over SSH (for
   rsync). Space: a few hundred MB per release of packages; 4 GB per
   image and about 15 GB per image's sources if you also offer downloads.
2. **HTTPS.** With Caddy, which gets and renews the certificate by itself:

   ```
   updates.example.com {
       root * /srv/www/updates
       file_server
       header /boswas/dists/* Cache-Control "max-age=300"
   }
   ```

   With nginx, a `server` block with a certificate (certbot), `root
   /srv/www/updates;` and `location /boswas/dists/ { add_header
   Cache-Control "max-age=300"; }`. Short caching of `dists/` lets devices
   see a new release within minutes; `pool/` files never change and may be
   cached for ever.
3. **The signing key** (the key ceremony, on an offline computer, never on
   the server or in this repository):
   [release-signing.md, Ceremony](../security/release-signing.md#ceremony-once).
   Commit only the public key, `config/apt/boswas-archive-keyring.pgp`.
4. **Tell the image where the server is**, in
   `config/boswas/release.conf`:

   ```sh
   BOSWAS_REPOSITORY="https://updates.example.com/boswas"
   BOSWAS_CHANNEL="stable"          # what a public image follows
   ```

   Build the image (`./build.sh`). Every device installed from it, and every
   device that installs the next `boswas-os` from it, uses the server.

## Every release

On the signing host (the computer with the signing key, or its smartcard):

```sh
KEY="--key-id <signing subkey fingerprint>"            # or --key-file, see release-signing.md
R=~/boswas-repo
SERVER=deploy@updates.example.com:/srv/www/updates

build/scripts/build-packages.sh build/output/debs                     # the new Boswas packages
build/scripts/release-repo.py publish --repo $R --channel dev $KEY build/output/debs/
build/scripts/upload-updates.sh --repo $R --keyring config/apt/boswas-archive-keyring.pgp --to $SERVER
```

`dev` devices install it within a day. When it has proved itself there:

```sh
build/scripts/release-repo.py promote --repo $R --from dev --to qa $KEY
build/scripts/upload-updates.sh --repo $R --keyring config/apt/boswas-archive-keyring.pgp --to $SERVER
# ... and later, for everyone:
build/scripts/release-repo.py promote --repo $R --from qa --to stable $KEY
build/scripts/upload-updates.sh --repo $R --keyring config/apt/boswas-archive-keyring.pgp --to $SERVER
```

Promoting re-signs the very files that were tested; nothing is rebuilt.
`upload-updates.sh` checks every channel's signature with the public key
first, sends new packages without ever replacing or deleting a published
one (a changed file stops it), then puts the new indexes in place together,
so a device never reads an index that names a package not there yet.

**A new image for download** (with its sources, which a public image must
come with, ADR-0080):

```sh
build/scripts/release-repo.py sign-artifacts $KEY build/output/Boswas-OS-v3-alpha-amd64.* \
    build/output/boswas-control-plane_*.deb
build/scripts/upload-updates.sh --repo $R --keyring config/apt/boswas-archive-keyring.pgp --to $SERVER \
    --images build/output --version 3.0~alpha1
```

The files are then at `https://updates.example.com/images/3.0~alpha1/`.

## Every week: re-sign

Each channel's `Release` says until when it is valid (`Valid-Until`, 14
days), so that nobody can keep serving devices an old, vulnerable set of
packages. Re-sign and upload at least weekly, best with a timer on the
signing host:

```sh
build/scripts/release-repo.py resign --repo $R $KEY
build/scripts/upload-updates.sh --repo $R --keyring config/apt/boswas-archive-keyring.pgp --to $SERVER
```

A channel that is not re-signed in time stops updating devices (apt refuses
its metadata) until it is; nothing else breaks.

## On a device

- **Every day:** apt refreshes its lists; unattended-upgrades installs
  Debian's security updates and the Boswas updates of the device's
  channel. Only the channel's release is ever installed: every other
  Boswas release is pinned to -1 (`/etc/apt/preferences.d/boswas-channel.pref`).
- **Settings > Boswas Update** lists what is available and installed, and
  installs now (through boswas-sysops, with the administrator's password).
- **Logs:** `/var/log/unattended-upgrades/`, `boswas update status`.
- **Which channel:** `CHANNEL` in `/etc/boswas/update.conf` (`dev`, `qa`,
  `stable`); the organisation's Control Plane can choose it per device
  (ADR-0069), never the server or the key.

## Not done yet

- The key ceremony and the server itself (the owner's).
- Restarts: unattended-upgrades never restarts; a "restart to finish
  updating" prompt in the shell is not written yet.
- Delivery optimisation (deltas, peer-to-peer) as Windows has: devices
  download whole packages, cached by any HTTP proxy.
