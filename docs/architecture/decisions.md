# Architecture decision records

Short records of decisions taken while building Boswas OS v1. Each one names
the decision, why it was taken, and what would make us revisit it.

## ADR-0001 Debian 13 "trixie" is upstream, consumed, not forked

**Decision.** Boswas OS is built from Debian 13 packages pulled from the Debian
archive at build time. The repository contains only Boswas-specific
packaging, configuration, artwork, scripts, tests and documentation. No
Debian source package is vendored or modified. `debian/patches/` is not
created until a patch is actually needed.

**Why.** Security fixes come from Debian's security team, and the licensing
and attribution of every component stay intact. A fork would make Boswas
Group responsible for maintaining thousands of packages.

## ADR-0002 Boswas customisation ships as Debian packages

**Decision.** Everything Boswas adds to a device lives in native Debian
packages built from `packages/` (seven in 1.0~alpha3; added since:
`boswas-control-center`, `boswas-sysops` (ADR-0024), `boswas-android`
(ADR-0025), `boswas-desktop` (ADR-0026), `boswas-bootsplash`
(ADR-0029) and `boswas-apps` (ADR-0040)):

- `boswas-os`: release identity and `/etc/boswas`; depends on the others.
- `boswas-cli`: `boswas`, `boswas-info`, `boswas-status`.
- `boswas-branding`: artwork, design tokens, colour schemes, presets,
  icons and About (until ADR-0026 also the KDE look-and-feel and the login
  theme; since ADR-0039 also the Qt toolkit `boswas_fluent`).
- `boswas-security`: the security baseline.
- `boswas-compat`: WinCompat (`boswas-winapp`, the Wine AppArmor profile,
  the compatibility catalog and its policy); since 1.0~alpha2.
- `boswas-device-agent`: the device agent, the session agent and
  `boswas-device`; since 1.0~alpha3.
- `boswas-compat-manager`: the Compatibility Manager GUI; since 1.0~alpha3.

The packages reference shared sources in the monorepo (`security/`,
`desktop/`, `compatibility/`, `config/boswas/`). `debian/rules` installs
every file with an explicit mode. The Control Plane server package
(`control-plane/`, `boswas-control-plane`) is built alongside them but is
never part of the device image.

**Why.** Installed devices can then be updated through APT like the rest of
the system, which a one-off image customisation cannot do. Explicit modes
also make the build independent of the checkout's filesystem (Windows
checkouts report every file as 0777).

## ADR-0003 live-build image, Debian Installer in live mode

**Decision.**

- The ISO is built with Debian `live-build` (trixie: 1:20250505).
- **Recommends:** APT Recommends are installed, matching Debian's own desktop
  images, and specific unwanted packages are pinned out (ADR-0004).
- **Firmware:** selected explicitly rather than live-build's "all firmware" mode.
- **Bootloaders:** GRUB for both BIOS and UEFI, one branded menu.
- **Secure Boot:** `--uefi-secure-boot auto` uses Debian's signed shim, GRUB
  and kernel.
- **Installer:** the Debian Installer runs in *live* mode, copying the
  tested image to disk.

**Why.** These are upstream Debian mechanisms. Installing the exact image
that was tested makes devices predictable.

**Calamares** was not chosen: it would add a second installer to maintain.
The Debian Installer's preseeding is declarative and already supports guided
LUKS. *(Changed by ADR-0070: after the guided encrypted installation a
late step adds a 48-digit recovery key in its own keyslot and shows it once;
the first boot seals a TPM protector and removes the installer's passphrase.
Secure Boot can be required by the signed policy.)* *(Changed by ADR-0072:
that late step hands the passphrase to the target with debconf's channels
closed and loads its templates into the running frontend; the first image
of the native desktop was built from Debian 13 with live-build
1:20250505+deb13u1, booted with Secure Boot enforced and installed offline
on NVMe with LUKS2 in QEMU.)*

## ADR-0004 Explicit manifest with build-time exclusions

**Decision.** The top-level packages are listed by purpose in
`config/live-build/config/package-lists/`, about 90 entries. Packages
deliberately kept out are pinned to priority -1 in
`config/archives/boswas-exclude.pref.chroot`, each with its reason:

- KDE Connect
- Plasma Discover and PackageKit
- fingerprint PAM
- openssh-server
- cups-browsed
- the KDE Welcome Center

The full resolved package list of every build is recorded in its manifest.
*(Changed by ADR-0072: the image check also requires the packages of
printing, work accounts, the screen reader, office, mail, the browser and
TPM unlock, and refuses `system-config-printer` and `notification-daemon`;
every build also writes a CycloneDX SBOM. The first build of the native
desktop's manifest held 1,641 packages. A pin does not stop a virtual
package: with `notification-daemon` pinned out, APT installed
`xfce4-notifyd`, which provides it. Since ADR-0073 every Debian 13
package that provides it is pinned out, and the image check fails on any
installed package that provides it.)*

**Why.** "Install Recommends, but never these" is reviewable and fails loudly:
if a hard dependency ever needs an excluded package, the build fails instead
of silently shipping it. The pins are build-time only; live-build removes
them from the image.

## ADR-0005 Boswas OS is the user-facing identity; Debian stays the technical base

*Revised in 1.0~alpha3.* This decision first kept Debian's `/etc/os-release`
(`ID=debian`) and showed Boswas only on Boswas surfaces. Boswas Group has
since decided that users must experience the system as Boswas OS, with no
unnecessary Debian branding, while the technical base stays intact.

**Decision.** User-facing identity is Boswas OS; technical, legal and
package-management identifiers stay Debian's.

- **os-release:** `boswas-os` diverts base-files' `/usr/lib/os-release` and
  ships `NAME="Boswas OS"`, `PRETTY_NAME="Boswas OS v1 Alpha"`, `ID=boswas`,
  `ID_LIKE=debian`, `VERSION_CODENAME=trixie`, `LOGO=boswas-logo`. Live
  images get the same content in their `/etc/os-release` copy (live-build
  writes one at bootstrap; the `boswas-os` postinst refreshes it).
- **Console:** `/etc/issue` and `/etc/issue.net` are base-files conffiles,
  which Debian Policy forbids diverting. The `boswas-os` postinst replaces
  their text, and `/etc/motd`'s (no package owns it), only while it is
  Debian's unmodified default. The motd keeps its legal notice in Boswas
  wording. The originals are kept in `/var/lib/boswas/os/` and restored on
  removal. An administrator's own banner is never touched.
- **Boot medium:** `.disk/info` names Boswas OS (binary hook); the boot menu,
  boot splash, login, lock and About page show only Boswas OS.
- **Live session:** the live user is "Boswas OS Live".
- **Kept as Debian, on purpose:**
  - `/etc/debian_version`, the package archive (`deb.debian.org`),
    `ID_LIKE=debian` and every package name;
  - `GRUB_DISTRIBUTOR="Debian"` on installed systems (pinned in
    `/etc/default/grub.d/10-boswas.cfg`), because Debian's signed GRUB looks
    for its configuration in `/EFI/debian`. Renaming the EFI directory would
    break Secure Boot. The GRUB menu is hidden (Esc or Shift shows it), so
    users do not normally see its "Debian GNU/Linux" entries;
  - the Debian Installer's own text, which cannot be changed without
    rebuilding it (its banner is Boswas OS);
  - copyright files and licence notices (`/usr/share/doc/*/copyright`) and
    technical details (`boswas-info` "Package base", About > Technical
    details).

**Why.**

- **Product identity:** users see one product, Boswas OS.
- **Compatibility:** `ID_LIKE=debian` and the unchanged codename satisfy
  tools that look for a Debian-like system; the package archive and
  `debian_version` keep apt, unattended-upgrades and dpkg unchanged.
- **Honesty and licences:** attribution stays where licences and
  maintainers need it, without branding the user interface.

**Revisit when** Boswas operates its own archive (M7): the codename and
archive identity can then become Boswas-owned as well.

## ADR-0006 Security baseline as drop-ins, desktop-safe hardening

**Decision.** `boswas-security` only adds drop-in files and never modifies a
file owned by another package:

- **Firewall:** a `nftables.service` drop-in loads
  `/etc/boswas/firewall/nftables.conf`. Debian's `/etc/nftables.conf` is
  left alone, because Debian Policy forbids diverting another package's
  conffile.
- **Kernel hardening:** in `/usr/lib/sysctl.d`.
- **Audit rules:** in `/etc/audit/rules.d`.
- **Other settings:** the `sudoers.d`, `pwquality.conf.d`, `sshd_config.d`
  and `apt.conf.d` drop-in directories.

- **Service enable policy:** a systemd preset,
  `/usr/lib/systemd/system-preset/80-boswas.preset`, enables `nftables` and
  keeps a freshly installed `openssh-server` disabled.
  - **Why a preset:** Debian 13's `deb-systemd-helper` enables new units via
    `systemctl preset` and deliberately never re-enables a unit that its
    package installed disabled.
  - **How it was found:** the build's verify hook caught exactly this:
    `nftables.service` was left disabled by a `deb-systemd-helper enable`
    call.
  - **How it applies:** the postinst applies the preset to `nftables` once,
    on first installation.

Debian's `hardening-runtime` package was evaluated and not used. It sets
`user.max_user_namespaces=0`, which breaks bubblewrap/Flatpak and the
Firefox sandbox, and adds `nosmt`/`slub_debug` (a performance cost) to the
kernel command line.

## ADR-0007 KDE defaults through an XDG configuration directory

*Revised with the native desktop (ADR-0026).* The mechanism stays, for KDE
applications only: `kdeglobals` now selects the Prism colour scheme and
icon pack (ADR-0031), `boswas-session` appends the directory to
`XDG_CONFIG_DIRS`, and `kscreenlockerrc` is gone, because the screen lock
is the compositor's (ADR-0028). The text below describes the Plasma-based
releases up to 1.0~alpha3.

**Decision.** Boswas KDE defaults are installed in
`/usr/share/boswas/kde-settings`:

- `kdeglobals`, which selects the Boswas look-and-feel and colour scheme
- `kscreenlockerrc`, the enforced screen lock
- `kcm-about-distrorc`

An env script appends that directory to `XDG_CONFIG_DIRS` for Plasma
sessions. This is the mechanism Debian's `desktop-base` uses.

**Why.** `desktop-base` owns `/etc/xdg/kcm-about-distrorc`, so shipping that
path would conflict. Appending also keeps `/etc/xdg` (local admin) and user
settings at higher precedence, while Kiosk `[$i]` keys still lock the
screen-lock policy.

## ADR-0008 Boswas OS brand: the "b" mark and the Orbitron typeface

*Revised in 1.0~alpha3.* The first version of this decision traced the Boswas
Group gear logo and its lettering from images, because no font file existed.
Boswas Group has since supplied the Boswas OS logo and chosen Orbitron as the
brand typeface, so this decision replaces that one.

**Decision.**

- **Logo:** the Boswas OS mark, a "b" monogram with a gold stem and dot and a
  silver ring and swoosh (`desktop/branding/source/boswas-os-logo.png`). It
  replaces the Boswas Group gear everywhere. Only a raster original exists,
  so it is vectorised with potrace (`desktop/branding/tools/trace_mark.py`):
  - colour by colour;
  - with its gold and silver shading fitted as linear gradients.
- **Brand typeface:** Orbitron (SIL OFL 1.1).
  - **Wordmarks:** set in Orbitron SemiBold with 0.12 em tracking and
    converted to outlines (`tools/build_wordmarks.py`), so Qt, GRUB and the
    installer render them without the font.
  - **Packaging:** Debian does not package Orbitron, so `boswas-branding`
    installs the six static weights unmodified, with the licence.
- **Text face:** Lato for secondary text in artwork; the KDE default for the
  desktop UI. Orbitron is a display face and is not used for running text.
- **Accent:** the logo's gold (`#D9B26E`) replaces teal in the colour
  scheme, the boot menu, the installer, the Compatibility Manager icon and
  the Control Plane dashboard.

**Revisit when** a designer's vector original of the mark exists. It then
replaces the traced SVG.

*Superseded by ADR-0047* for the mark and the wordmarks: the traced mark
and the Orbitron wordmarks are retired; Orbitron stays installed.

*Since ADR-0031* the desktop UI uses the Prism palette with Inter as its
text face. The mark, the wordmarks and Orbitron are unchanged; gold stays a
brand colour and is no longer the UI accent.

*Since ADR-0033 and ADR-0038* no Boswas screen sets running text in
Orbitron any more: the clock of the lock and login screens and the text of
the boot screen are Inter, and the boot screen shows the mark without the
wordmark. Orbitron remains the typeface of the wordmarks (boot menu,
installer banner) and stays installed.

## ADR-0009 Reproducible, containerised builds

**Decision.** `build.sh` runs natively on Debian 13 as root, or re-executes
itself in `build/container/Containerfile` (a `debian:trixie` image) on any
other host. The container is privileged, because live-build mounts `/proc`,
`/sys` and `/dev` inside its chroot.

Every build records:

- the Debian suite and the resolved package list
- the git commit and whether the tree was dirty
- a configuration hash
- the live-build and debootstrap versions
- the builder image

`SOURCE_DATE_EPOCH` follows the commit time for clean, committed trees.

*(Changed by ADR-0072: the image's own APT sources come from
`BOSWAS_MIRROR_BINARY` and `BOSWAS_MIRROR_BINARY_SECURITY`, apart from the
build mirrors, so a cache used for building never reaches the image;
`--debs=DIR` builds the image from packages built beforehand; every build
writes a CycloneDX SBOM next to the ISO; `BOSWAS_MIN_FREE_GB` sets the
free space required, and the ISO is moved, not copied. The round-8 image
was built natively on an Ubuntu 24.04 host with
`BOSWAS_ALLOW_UNSUPPORTED_HOST=1`, not in the builder container.)*

**Not yet.** Bit-for-bit reproducibility additionally needs the package
inputs pinned to a `snapshot.debian.org` timestamp. That is planned for the
release pipeline (Phase 4), together with a pinned builder image digest.

## ADR-0010 Python standard library for the CLI

**Decision.** `boswas` is Python 3 (Debian's 3.13), standard library only.

- Code is installed in `/usr/lib/boswas/python`.
- It runs with `python3 -IB`: isolated, with no bytecode written into `/usr`.
- `--json` emits documents with a versioned schema (`boswas-cli/1`).

**Why.** It needs no extra dependencies, is easy to audit, and gives
structured output for the future agent and control plane.

## ADR-0011 WinCompat prefixes live in the user's home, seen at /var/lib/boswas/wine inside the sandbox

**Decision.**

- **On the host:** each Windows application gets its own Wine prefix in
  `~/.local/share/boswas/wine/<id>/sandbox/prefix`, owned by the user who
  installed it.
- **Inside the application's sandbox:** that state appears as
  `/var/lib/boswas/wine/<id>/`. The AppArmor profile only grants that view.

**Why.**

- **Wine requirement:** Wine refuses a prefix not owned by the user who runs
  it, and Windows software must never run as root.
- **No new attack surface:** a host-wide `/var/lib/boswas/wine` would need a
  privileged helper or a world-writable directory.
- **Per-user isolation:** per-user storage keeps users' applications apart.
- **Stable confinement:** the fixed sandbox path keeps the AppArmor profile
  independent of home-directory locations, and the profile can deny all
  home directories outright.

**Revisit when** shared, machine-wide Windows applications are required.
That needs a dedicated service account per application and a reviewed
display-sharing design.

## ADR-0012 Two isolation layers for Windows applications: bubblewrap and AppArmor

**Decision.**

- **bubblewrap (per application):** every Windows process runs inside a
  sandbox that decides what exists for the application, from its manifest
  and the device policy.
- **AppArmor (upper bound):** the `boswas-winapp` profile, attached by path
  to the in-sandbox runner, sets the upper bound for every application.
- **Fail closed:** the runner refuses to start Wine unless its own label is
  `boswas-winapp (enforce)`.

**Why.**

- **Wine is not a sandbox:** Windows programs are arbitrary native code.
- **bubblewrap:** removes what an application must not see (home, D-Bus,
  network, other prefixes).
- **AppArmor:** limits what it may do with what it sees (no exec of dropped
  binaries, no mounts or capabilities, read-only system), even if a sandbox
  grant is wrong.

**Alternatives.**

- **Flatpak-packaged Wine:** a second runtime stack outside Debian's
  security support.
- **A named profile entered with aa-exec:** fragile if a caller forgets the
  transition.
- **A system-wide profile on /usr/lib/wine/wine64:** would also confine
  unrelated use.

**Known limits.** X11 clients can observe each other (limited to Xwayland
clients under Plasma Wayland; not applicable since ADR-0026, which has no
X server: Wine draws through its Wayland driver). Direct `/usr/bin/wine` use is not mediated;
restricting it remains an open item (roadmap). *(Changed by ADR-0069: the
`boswas-wine-direct` AppArmor profile, loaded at boot unless the policy's
`DIRECT_WINE` is `allow`, stops the Wine loaders started outside the
sandbox; a Wine binary a user brings along is still not blocked. It is
the "system-wide profile on the loaders" rejected above as the sandbox's
confinement: as a denial of every other use of Wine, confining unrelated
use is now its purpose, and the sandbox's processes never enter it.)*
*(Changed after the security review recorded in ADR-0069: `boswas-winapp`
attaches to `/run/boswas-winapp/winapp-exec`, a path that exists only
inside the sandbox, where bubblewrap binds the runner installed in
`/usr/lib/boswas/compat/`; the runner started on the host stays unconfined
and refuses. Debian's loader started through the dynamic loader, user
namespaces and a copied Wine remain ways around the direct-Wine denial.)*

*The parenthesis above is superseded by ADR-0034:* the session runs
Xwayland again, so the limit applies to the X11 clients of that server,
and a Windows application started with `DISPLAY` set is one of them.

## ADR-0013 Compatibility manifest format v1 and a layered catalog

**Decision.**

- **Format:** applications are described by JSON manifests, normatively
  defined by `compatibility/manifests/schema/manifest-v1.schema.json` with a
  stdlib validator kept in sync by a unit test.
- **Statuses:** `unknown`, `untested`, `experimental`, `tested`, `approved`,
  `blocked`.
- **Pinning:** `tested` and `approved` must pin the installer SHA-256.
- **Layers:** the catalog has three layers, `managed` (written by the
  device agent from the Control Plane catalog, since 1.0~alpha3), `local`
  (administrator) and `system` (package). The highest wins, except that
  `blocked` in any layer wins.
- **Recomputation:** sandbox grants are recomputed from the catalog and
  policy at every launch.
- **Replaced format:** the earlier planned statuses (`gold`, `silver`, ...)
  are replaced.

**Why.**

- A validated status must refer to exactly one installer.
- Blocks must not be undone by a lower-trust layer.
- Nothing an application writes can widen its own sandbox.

## ADR-0014 Boswas OS v1 runs 64-bit Windows applications only (final)

> **Superseded by ADR-0022 (2026-11-12):** the product owner asked for 32-bit
> Windows application support; Boswas OS now ships `wine32:i386`. The text
> below is kept as the record of the earlier decision.

**Decision (final for v1, confirmed with 1.0~alpha3).**

- **Runtime:** WinCompat ships Debian's `wine64` only. There is no `wine32`,
  no i386 multiarch, no WoW64 Wine and no 32-bit fallback of any kind.
- **Refusal, everywhere, with one message:** 32-bit Windows software is
  refused before anything is created or run, with *"This application
  requires 32-bit Windows compatibility, which is not supported by Boswas
  OS."*:
  - `boswas-winapp install` and `inspect` read the PE header (and the
    Template property of .msi packages);
  - the Compatibility Manager shows the same sentence;
  - the device agent refuses 32-bit catalog entries before downloading;
  - the Control Plane marks them `UNSUPPORTED_ARCHITECTURE` and never turns
    them into install commands.
- **Not a TODO:** the documentation, the GUI and the CLI never suggest
  installing `wine32` or enabling i386. Guard rails fail the build if
  `wine32` or a foreign dpkg architecture ever appears in the image.

**Why.**

- **Attack surface:** i386 multiarch adds roughly 300 MB and a second copy
  of the library stack to maintain and patch.
- **Product scope:** v1 targets the 64-bit business applications Boswas
  validates. Many installers are 32-bit stubs, and the catalog accepts only
  64-bit installers.

**Revisit** only as a new product decision for a later major release.

## ADR-0015 Device identity is separate from user identity; Boswas ID deferred

**Decision.**

- **Device identity:** a random UUID v4 plus, after enrollment, a device
  certificate whose private key stays in the agent's credential store.
- **User identity:** not implemented. Interfaces only (`IdentityProvider`,
  `IdentityContext`, `AuthenticatedPrincipal`), with a `NoIdentityProvider`.
  *(Changed by ADR-0065: people sign in to a device with an account of
  their organisation's domain, through realmd and SSSD, and operators sign
  in to the dashboard through OpenID Connect. Neither is the device agent's
  `IdentityProvider`, which stays `NoIdentityProvider`, and device identity
  still never derives from user identity.)*
- **Never used for authentication:** the hostname, MAC or IP addresses,
  user names and serial numbers.
- **Closed messages:** device messages have closed field allowlists
  (`privacy.py`).

**Why.**

- Devices must be manageable before and without Boswas ID.
- Mixing the two identities would make device trust depend on a user
  session.
- Closed allowlists turn "no invasive monitoring" into a tested property
  instead of a promise.

## ADR-0016 Enterprise platform delivered in milestones

**Decision.** The enterprise platform is delivered in nine milestones (see
`roadmap.md`), each with code, tests, documentation and a security review
before it counts as complete:

1. Windows/Wine platform (this release)
2. Device agent
3. Control Plane foundation
4. Policy engine
5. Fleet management
6. Boswas Store
7. Update infrastructure
8. Hardware certification
9. Production signing and release

The Control Plane is a modular monolith, not microservices. (The stack named
here originally, TypeScript/NestJS with PostgreSQL, was replaced by ADR-0017.)

**Why.** Each milestone depends on the contracts of the previous ones:
WinCompat inventory feeds the agent, the agent feeds the Control Plane, and
signed policy needs both.

1.0~alpha3 delivers the device agent (M2), a Control Plane covering the
foundation, signed policy and fleet scope of M3–M5 (single tenant, no
organisation hierarchy), and the Compatibility Manager in one release.

*Since ADR-0069* the tooling of M9 exists: a signed repository per
update channel, signed release files, an SBOM and the key-custody
procedure. M9 is not complete: the key ceremony has not taken place, no
repository server exists, and no external security review has been made.

## ADR-0017 Control Plane in the Python standard library with SQLite

**Decision.**

- **Language and dependencies:** the Control Plane (`control-plane/`,
  package `boswas-control-plane`) is written for Python 3 with the standard
  library only, like every other Boswas component (ADR-0010).
- **Storage:** SQLite with WAL, behind one repository class (`store.Store`),
  so PostgreSQL can replace it without touching the domain code.
- **Cryptography:** the `openssl` command, for the device CA, CSRs and
  Ed25519 policy signatures. TLS uses Python's `ssl` module. *(ADR-0069
  adds a second Ed25519 key, for audit checkpoints, and certificate
  renewal; ADR-0065 verifies the RS256 signatures of OpenID Connect ID
  tokens with the standard library, still without a third-party
  package. ADR-0070 adds a third private key, the RSA-3072 escrow key of
  disk recovery keys, used through `openssl pkeyutl` and kept in systemd's
  credential store, and database schema version 3.)*
- **Shared code:** the device agent's protocol modules (typed commands,
  signed policies, privacy allowlists) and boswas-compat's manifest
  validator. The Control Plane installs them in its own module directory.
- **Packaging:** a server package, built by `build-packages.sh` into
  `server/`, never part of the device image.
- **Two listeners with disjoint APIs:** the device port (8443) asks for a
  client certificate and serves enrollment and the device API; the operator
  port (9443) never asks for one and serves the dashboard and the operator
  API.

**Why.**

- **One language and audit model:** no third-party dependency tree.
- **Two ports:** a TLS server that requests a client certificate makes
  browsers show a certificate picker (Python's `ssl` cannot name the
  acceptable CAs), so the dashboard needs a port without that request.
  Separate ports also let the firewall keep the operator API on the
  administration network while devices reach the device port.
- **Debian support:** security fixes come from Debian's `python3` and
  `openssl`.
- **One codebase for one contract:** the device and the server check
  commands and policies with the same code.
- **Testable everywhere:** it runs inside `test.sh` and against the QEMU VM.

**Trade-off.** Python's HTTP server is not a high-throughput web server. It
is sized for a single company's fleet. A reverse proxy in front of it must
pass client certificates through (TLS terminates in the Control Plane).

**Revisit when** the fleet outgrows one SQLite file or one process. The
repository interface is the seam for that change.

## ADR-0018 Device agent: a root service and a per-user session agent

**Decision.**

- **`boswas-device-agent.service` (root, sandboxed):** the device's
  identity, configuration, state, inventory, posture and Control Plane
  conversation, and the local management API (`/run/boswas-agent/agent.sock`).
- **`boswas-session-agent.service` (systemd user unit, one per logged-in
  user):**
  - the backend of the Compatibility Manager
    (`$XDG_RUNTIME_DIR/boswas/session.sock`, owner only);
  - the hand of the device agent for remote application commands.
  - It runs `boswas-winapp` as that user.
- **Ownership of state:**

  | Owner | State |
  |-------|-------|
  | boswas-compat (`boswas-winapp`) | Application runtime state: records, prefixes, logs, locks |
  | Device agent | Device state, identity and local inventory |
  | Control Plane | Fleet state: registry, commands, policies, catalog, audit |
  | GUI | Presentation state only |

- **Agent state location:** the agent never writes `/etc/boswas/device.conf`
  (an administrator's conffile). Its state lives in
  `/var/lib/boswas/agent`; managed WinCompat data lives in
  `/var/lib/boswas/compat`.

**Why.**

- **Never as root:** Windows applications belong to a user and never run as
  root (ADR-0011), so the root agent cannot run them itself.
- **One path for everything:** routing every operation through the same
  `boswas-winapp` keeps policy, manifests, bubblewrap and AppArmor in one
  place.
- **Clean upgrades:** keeping agent state out of conffiles avoids dpkg
  conffile prompts on upgrades.

## ADR-0019 Typed management commands only; no remote shell

**Decision.**

- **A closed set of types:** remote management uses `INSTALL_APPLICATION`,
  `UPDATE_APPLICATION`, `REMOVE_APPLICATION`, `LAUNCH_APPLICATION`,
  `STOP_APPLICATION`, `REPAIR_APPLICATION`, `REFRESH_INVENTORY`,
  `APPLY_POLICY` and `UPDATE_AGENT`.
- **What every command carries:**
  - a validated payload;
  - a target device;
  - an expiry of at most 7 days;
  - an opaque actor reference;
  - an audit trail.
- **Payloads come from the catalog:** the Control Plane builds install
  payloads itself; an operator names an application, never a manifest,
  path or program.
- **The device decides again:** it re-validates every command with the same
  code, refuses unknown types and expired commands, records executed
  command IDs (idempotency), and checks the applied policy's
  `allowed_commands`.
- **No escape hatches:** no type carries a shell command, script, program
  path or code. Destructive device operations (wipe, factory reset) do not
  exist. `UPDATE_AGENT` installs a named package version from the device's
  signed APT sources, and only when the device and its policy both allow
  agent updates.

**Why.** The Control Plane manages an OS platform; it is not a remote shell.
A compromised Control Plane can then do no more than these operations, and
the device still enforces its own policy.

## ADR-0020 Signed policies and managed layers

**Decision.**

- **Signed, versioned policies:** the Control Plane signs every version of a
  device policy (`boswas-policy/1`) with an Ed25519 key. Devices pin the
  public key at enrollment.
- **What a device checks before applying:**
  1. the signature;
  2. a strict, closed document schema;
  3. that the policy is not a rollback (sequence and issue time);
  4. that the rendered WinCompat policy parses in boswas-compat without a
     single problem.

  Anything else is rejected and the current policy stays.
- **Policies cannot weaken confinement:** `require_apparmor` must be true.
- **Managed layers:**
  - the agent writes the WinCompat policy as
    `/var/lib/boswas/compat/policy.conf`, which boswas-compat then uses
    instead of the local `/etc` file;
  - catalog manifests from the Control Plane go to the existing managed
    catalog layer;
  - unenrolling removes both, so the local policy applies again.
- **Policy keys:** `BLOCKED_APPLICATIONS` and `ALLOWED_APPLICATIONS` (by
  application ID) join the WinCompat policy keys. *(ADR-0069 adds three
  optional settings, absent unless set: `compat.direct_wine` (the
  WinCompat key `DIRECT_WINE`), `updates.channel` and
  `security.required_edr`, which the agent writes to managed files of its
  own; an agent that predates them refuses a policy that uses them.
  ADR-0070 adds `security.require_secure_boot` and `security.tpm_pcrs` the
  same way.)*

**Why.** A valid local security policy must never be replaced by malformed
or unverified remote data, and an untrusted network position must not be
able to install a policy.

## ADR-0021 The Compatibility Manager is a client of the local API

**Decision.**

- **Toolkit:** the Compatibility Manager (`boswas-compat-manager`) is a
  PySide6 (Qt Widgets, LGPL) application (since ADR-0039 styled by the
  shared toolkit `boswas_fluent` instead of a style sheet of its own).
- **What it talks to:** the user's session agent for application operations,
  and read-only device-agent operations for status.
- **What it never does:** start processes, touch prefixes, manifests,
  AppArmor or bubblewrap, or edit permissions.
- **Default handler unchanged:** "Run with Boswas" stays the default handler
  for Windows executables. The Manager adds a Dolphin service menu and its
  own install flow. *(Since ADR-0042 an "Open with" entry takes the place
  of the service menu; the default handler is still unchanged.)*

**Why.**

- **No duplicated security logic:** none of it exists in the GUI.
- **Least privilege:** the GUI runs as the user with no privileges at all.
- **Testable without a desktop:** the UI is tested against a fake backend,
  and the backend is tested without a GUI.

## ADR-0022 64-bit and 32-bit Windows applications (wine32 from i386 multiarch)

Supersedes ADR-0014 (product owner request, 2026-11-12).

**Decision.**

- **Runtime:** Debian 13's Wine 10.0. `libwine:amd64` contains only
  `x86_64-windows` modules, so the 64-bit package cannot run 32-bit programs
  (no new-style WoW64 in this build). Boswas OS therefore installs `wine32`
  from the **i386** architecture (dpkg multiarch, enabled by live-build from
  the `wine32:i386` package-list entry). The operating system stays amd64:
  kernel, userland and every other package are 64-bit; i386 is the only
  foreign architecture and only Wine's 32-bit side and its libraries use it.
  The preloaders (`wine*-preloader`) are not installed.
- **One loader, one prefix:** the sandbox always starts `/usr/lib/wine/wine64`;
  for a 32-bit program Wine itself starts `/usr/lib/wine/wine`
  (`WINELOADER` without its "64" suffix) in the same win64 prefix
  (`C:\Windows\SysWOW64`). Per-application prefixes, bubblewrap and the
  `boswas-winapp` AppArmor profile are unchanged; the profile gains exactly
  one rule (`/usr/lib/wine/wine mrix`).
- **Architecture from the header only:** `boswas-winapp` reads the COFF
  machine field and cross-checks the optional-header magic (x86 = PE32,
  x86_64/arm64 = PE32+). Inconsistent headers, DLLs, non-executable images,
  scripts and text files are refused with the reason. The file name never
  matters.
- **When wine32 is missing** (an administrator removed it): x86 is reported
  unavailable at every start, and 32-bit software is refused with *"This
  application requires 32-bit Windows compatibility, which is not installed
  on this system."* plus the package name.
- **Fleet:** the Control Plane accepts x86 catalog entries whose installer
  really is x86; each device decides again from its own runtime before it
  downloads anything.

**Why.** Many business applications and installers are still 32-bit. Debian's
multiarch Wine is the packaged, security-supported way to run them on
Debian 13. Cost: about 1 GB more installed software (libwine:i386 alone is
623 MB) and a second library stack to keep updated. Debian security updates
cover it, and the build records the ISO size.

## ADR-0023 Installer firmware from the medium; installation needs no network

**Decision.**

- **Firmware pool:** `lb config --firmware-binary true`. The ISO carries
  every Debian firmware package under `/firmware` with `Contents-firmware`
  and DEP-11 modalias patterns, the same layout as Debian's official media.
  hw-detect loads missing firmware from it before the network is configured,
  and installs the packages it used on the target.
- **Required firmware:** `config/boswas/firmware-required.list` lists the
  firmware that must reach both the installer and the image: common
  Ethernet, Wi-Fi, Bluetooth, GPU and audio, including the reported
  `rtl_nic/rtl8125b-2.fw`. The build fails if any file cannot be loaded
  from the medium (`0150-boswas-firmware.hook.binary`) or is missing from
  the image (`0100-boswas-verify.hook.chroot`). The live image's own
  firmware list grows by firmware-cirrus, bnx2, bnx2x, libertas and zd1211.
- **No network during installation:** `apt-setup/use_mirror false` and no
  security/updates services. Every package is on the medium, and an
  unreachable mirror can no longer stop an installation.
  `/usr/lib/boswas/installer/finish-install` (late_command) writes
  signature-verified Debian sources (deb822, `Signed-By` the Debian archive
  keyring, including security and non-free-firmware) when none are
  configured. It also removes the live medium's unsigned pool and writes
  `/var/log/boswas/install-report.txt`.
- **Firmware index:** `/usr/share/boswas/firmware/index.tsv` (built from
  Debian's Contents indices) names the package for a firmware file a driver
  could not load (`boswas-sysops firmware-report`). *(Changed by
  ADR-0072: its generator, `build/scripts/firmware-index.sh`, had lost
  its executable bit, so no image build could start; fixed, with a static
  check. The index of the round-8 image names 4,941 files, and
  `boswas hwreport` uses it too. The offline installation of that image
  on NVMe in QEMU completed, and its installation report listed no
  firmware the installer had to load.)*
- **Known limitation (inherited from Debian):** the installer cannot load
  `firmware-sof-signed` (Intel SOF audio DSP). Its preinst calls
  `dpkg-maintscript-helper`, which Debian Installer lacks, so hw-detect
  discards the package. Audio is not needed to install, and the installed
  system has the package. The list marks these entries `# image-only`, and
  the installer test reports them as a limitation, not a pass.
- **Not done:** pruning irrelevant packages (switch ASICs, datacenter GPU
  firmware, about 95 MB) from the pool. live-build already generated the
  pool's APT index, and the saving is about 3 %.

**Why.** The installer is a separate system with its own kernel and initrd.
Without the pool it cannot satisfy a firmware request, and Ethernet firmware
cannot come from the internet that the same Ethernet is supposed to reach.
Root cause and evidence: `docs/reports/2026-11-12-baseline-audit.md`.

## ADR-0024 One narrowly scoped privileged helper (boswas-sysops)

**Decision.** System changes requested from the desktop go through
`pkexec /usr/libexec/boswas/sysops <operation> [arguments]` only:

- a fixed set of operations (APT refresh/upgrade/install/remove/local .deb,
  cleanup, firmware report, Flatpak remotes, Android runtime), each its own
  polkit action (`exec.argv1`). Read-only operations need no password;
  everything else needs administrator authentication (`auth_admin_keep`);
- validated arguments, no shell, signed repositories only (never
  `--allow-unauthenticated`), protected and excluded packages refused;
- JSON Lines progress and exactly one result line. Cancellation is honoured
  only before anything is changed. Exit codes are fixed. Every call is logged
  to `/var/log/boswas/sysops.log`.

Contract: `docs/architecture/platform-contracts.md`. Control Center and
`boswas-android` run as the user and call it. PackageKit and Discover stay
excluded (ADR-0003). *(ADR-0065 adds the work and school domain:
`realm-discover` and `realm-status`, read-only, and `realm-join`,
`realm-leave` and `realm-permit`; `realm-join` is the one operation that
takes a secret, the joining account's password, on its standard input.
Printers are administered through Debian's cups-pk-helper instead of new
operations, ADR-0067. ADR-0070 adds device encryption: `tpm-status`,
read-only, `tpm-enroll`, `tpm-reseal` and `recovery-key-rotate`, which take
the disk's passphrase or recovery key on standard input when the device has
no stored copy, and `recovery-key-show`, the first operation that asks for
an administrator every time (`auth_admin`); keys reach `cryptsetup` and
`clevis` only through pipes. ADR-0071 adds `switch-user`, allowed for the
active session like the read-only operations because it changes nothing
of the system and acts only in front of the caller's own locked
session.)*

**Why.** Least privilege. The GUI never runs as root, there is no general
root command executor, and each operation can be reviewed, tested and
authorized on its own.

## ADR-0025 Android applications through Waydroid, opt-in; Google Play not offered

**Decision.**

- **Runtime:** Waydroid (LineageOS, x86_64 images). It is the maintained
  runtime for Plasma on Wayland, and Debian's signed kernel has binder as a
  module (`binder_linux`, loads under Secure Boot lockdown; legacy device
  nodes via `options binder_linux devices=binder,hwbinder,vndbinder`). No
  kernel change and no unsigned module are needed.
- **Opt-in after installation:** the image contains only the manager
  (`boswas-android`). On request, `boswas-sysops android-runtime-install`
  enables the Waydroid project's APT repository with its pinned keyring
  (fingerprint checked; APT pin lets through only the four Waydroid
  packages), installs Waydroid, and hides Waydroid's own launcher and APK
  handler (which offer Google Apps images and skip Boswas's checks).
  `android-init` downloads **VANILLA** images only, verified by Waydroid's
  checksums. Nothing starts at boot.
- **APKs:** inspected before installation (manifest, ABIs, split packages,
  signer certificate). ARM-only apps are refused, because no
  redistributable ARM translation exists. Android verifies signatures;
  Boswas never re-signs or modifies an APK.
- **Google Play: not offered.** Google Mobile Services are licensed by Google
  only to makers of Play Protect certified devices. Boswas OS has no licence
  and Waydroid is not certified. Waydroid's GAPPS images redistribute
  Google's apps without that licence. Boswas never downloads them, never
  works around certification or Play Integrity, and never asks for Google
  credentials. The alternatives are F-Droid (labelled as F-Droid, client
  signer certificate pinned) and local APK files. A licensed source would be
  a new decision.

**Why.** A real, maintained Android runtime without changing the kernel or
weakening Secure Boot, and an honest position on Google Play.

## ADR-0026 A native compositor (boswas-compositor) replaces KWin and KDE Plasma

> **Partly superseded (2026-11-16).** The decision itself stands: the
> compositor, the three trust levels and the control socket. These
> statements of the first version no longer hold and are marked where they
> appear below; the text is kept as the record of that version:
>
> - "No XWayland" and "X11-only applications do not run": ADR-0034.
> - The missing desktop functions (notifications, tray, quick settings):
>   ADR-0035. Screen capture: ADR-0037.
> - Four workspaces, one scale for all outputs, no input methods, no
>   output configuration: ADR-0036.
> - The public control socket now also answers `outputs` and `capture`
>   (ADR-0036, ADR-0037).
> - `loginctl lock-session`: handled through the shell (ADR-0035).
> - "KDE's applications therefore stay" as the system applications:
>   ADR-0040. Settings pages: ADR-0041.

**Decision.**

- **What is replaced.** KDE's compositor (KWin), the Plasma shell, the
  Plasma session, SDDM and System Settings are removed from the image and
  pinned out (`plasma-workspace`, `plasma-desktop`, `kde-plasma-desktop`,
  `kwin-wayland`, `kwin-x11`, `sddm`, `systemsettings`). The build fails if
  a dependency brings one back.
- **What "replacing Wayland" means.** The program that implements Wayland
  is replaced, not the protocol. Wayland is the interface every desktop
  application on Debian speaks (Qt, GTK, Firefox, Wine 10). A different
  protocol would mean that no existing application runs. KDE's
  applications (Dolphin, Konsole, KWrite, Ark, Okular, Gwenview, KCalc)
  therefore stay: they are ordinary Wayland clients of the new compositor.
  *(They still run, but since ADR-0040 the image installs Boswas's own
  applications in their place.)*
- **The compositor.** `boswas-compositor` (package `boswas-desktop`),
  written in Rust on the Smithay library (0.7). It is the display server,
  the window manager and the effects engine in one process, and it runs as
  the logged-in user.
  - **Back ends:** `udev` for hardware (DRM/KMS, GBM, EGL with OpenGL ES,
    libinput; devices are opened through libseat and logind, so there is no
    setuid bit and no capability); `winit` (a window inside another
    session, for development); `headless` (software rendering with pixman,
    for tests).
  - **Window management:** floating windows with Boswas frames drawn by the
    compositor (a client may ask to draw its own), snap layouts by dragging
    or with Super+arrow keys, four workspaces, Alt+Tab in
    most-recently-used order, maximise, fullscreen and minimise, one scale
    for all outputs (1.0 to 2.0 in steps of 0.25). *(Superseded by
    ADR-0036: desktops are created and closed as needed, and each monitor
    has its own settings.)*
  - **Rendering:** damage-tracked. A frame is drawn only when something
    changed and the previous one has been shown.
- **Client trust.** Every client has one of three levels:
  - `Shell`: a program the compositor started itself. The compositor
    creates a connected Wayland socket (`WAYLAND_SOCKET`) and a control
    descriptor (`BOSWAS_COMPOSITOR_FD`) for that one child. No program can
    reach this level through the socket file.
  - `Normal`: any program that connects to the Wayland socket.
  - `Sandboxed`: a client connected through `wp_security_context_v1`
    (Flatpak).

  The privileged globals are filtered per client and offered to `Shell`
  clients only: layer shell (panels and overlays), session lock, the window
  list (`ext-foreign-toplevel-list`) and clipboard control
  (`wlr-data-control`). Protocols for screen capture, input injection,
  global key grabs and output configuration are not implemented, so no
  client has them. *(Superseded in two points. Screen capture is offered
  to every client outside a sandbox and guarded by the user's consent:
  ADR-0037. The input-method and virtual-keyboard protocols exist and
  join the privileged set: ADR-0036. There is still no protocol for
  global key grabs or for output configuration.)* *(Since ADR-0058 the
  shell uses clipboard control for the clipboard history, and the
  compositor sends the focused window the key stroke that pastes when the
  shell asks with the trusted `paste` command, which names no keys.)*
  *(Since ADR-0068 there is a global key grab, outside Wayland: the
  keyboard monitor on the session bus, answered only for the screen
  reader the compositor started from the system files'
  `[screen_reader] command`.)*
- **`policy.privileged_protocols`.** `"shell"` is the shipped value. `"all"`
  offers the privileged globals to `Normal` clients too; it exists for
  development. The `[policy]` table is read from the system files only
  (ADR-0028), and sandboxed clients never get the privileged globals.
- **Control socket.** `$XDG_RUNTIME_DIR/boswas-<WAYLAND_DISPLAY>.sock`
  (mode 0600), one JSON object per line. A connection to the socket file
  may send `version`, `lock` and `reload-config`. The window list, window
  control, workspaces, screenshots and `quit` need the descriptor of a
  `Shell` client. Contract: `docs/architecture/platform-contracts.md`.
  *(Since ADR-0036 and ADR-0037 a connection to the socket file may also
  send `outputs` and `capture`, and since ADR-0068 `screen-reader`.)*
- **No XWayland.** The compositor starts no X server. *(Superseded by
  ADR-0034.)*

**Why.**

- Boswas decides what an application may see and do on the desktop. An
  ordinary application cannot read the screen, other windows, the clipboard
  history or keys typed elsewhere, and that rule is enforced in one place
  that Boswas owns.
- The process that sees every key stroke and every pixel is written in a
  memory-safe language (ADR-0032).
- Smithay supplies the protocol and device plumbing, so the Boswas code is
  mostly policy: trust, window management, the lock.
- One configuration with an administrator layer that a user cannot relax,
  instead of KDE Kiosk keys spread over several files.

**Alternatives.** Keeping KWin and writing only a shell would leave the
trust decisions to KDE's protocol policy and keep the Plasma session.
wlroots (C) has broader hardware coverage today but not the memory safety.
A compositor without a library would repeat years of protocol work.

**Consequences.**

- **X11-only applications do not run.** Wine uses its Wayland driver: the
  WinCompat sandbox binds the Wayland socket and sets no `DISPLAY`. The
  earlier limit "X11 clients can observe each other" (ADR-0012) no longer
  applies, because there is no X server. *(Superseded by ADR-0034, which
  also says what Xwayland means for Wine.)*
- **Missing desktop functions**, all planned work (see the roadmap): a
  notification daemon, a system tray, quick settings for Wi-Fi, Bluetooth
  and volume, a screen-capture portal (screenshots and screen sharing from
  applications), input methods, outputs on a second GPU, HDR and variable
  refresh rate, per-output scale, a display configuration tool. Wi-Fi is
  set up with `nmtui` or `nmcli` for now; volume with `pavucontrol-qt`.
  *(Superseded: notifications, the tray and quick settings exist,
  ADR-0035; screen capture for applications, ADR-0037; input-method
  support and per-monitor settings, ADR-0036; variable refresh rate,
  ADR-0048. Still missing: outputs on a second GPU and HDR. The display configuration
  tool belongs to the settings pages, ADR-0041. Outputs on a second GPU:
  ADR-0071; HDR is still missing.)*
- **Control Center:** the entries that open Plasma settings modules
  (`kcmshell6`: network, Bluetooth, display, sound, power, users, input
  devices, region, notifications and others) are unavailable, because the
  modules are no longer installed. Its own pages (updates, security,
  software, storage, hardware, compatibility, Android, about) do not
  depend on Plasma. Native settings pages are planned work. *(Superseded
  by ADR-0041: the pages hold native settings sections.)*
- **`loginctl lock-session`** is not handled; locking goes through the
  compositor (ADR-0028). *(Superseded by ADR-0035: the shell passes
  logind's lock request on to the compositor.)*
- **Maintenance:** Boswas now owns a compositor. Hardware regressions that
  KWin's developers would have fixed are ours to find and fix.
- **Not verified yet:** the `udev` back end has been compiled but has not
  run on a real DRM device, in QEMU or on hardware. The image has not been
  built with the new manifest, and its dependency resolution on Debian 13
  is untested. Verified in the development environment: unit tests, six
  end-to-end tests that drive the real binary on its headless back end
  (trust filtering, control-socket limits, window life cycle, lock), a
  nested run on the `winit` back end with OpenGL ES, the package build and
  lintian. *(The numbers are those of the first version; the current
  state is in `verification.md`. The `udev` back end has still not run on
  a device.)*

**Revisit when** hardware validation shows a class of devices the `udev`
back end cannot drive, or an application Boswas must support needs X11
(then: XWayland as an opt-in, confined client). *(X11 support was
decided in ADR-0034, on by default and not as a confined client.)*

## ADR-0027 Boswas Shell is written in Rust on boswas-ui, not in Qt/QML

**Decision.** The panel, the launcher, the wallpaper, the lock screen and
the login greeter are one Rust program, `boswas-shell`
(`/usr/libexec/boswas/boswas-shell`; `--lock` and `--greeter` select the
other two roles). It draws with `boswas-ui`, a small library in the same
workspace: tiny-skia (software rasteriser), cosmic-text (text shaping,
system fonts) and resvg (SVG icons). It is a Wayland client of the
compositor (layer shell and session lock, through smithay-client-toolkit)
and reads windows and workspaces from the control descriptor (ADR-0026).

The project plan's first draft names Qt 6/QML for the shell. This decision
replaces that part of the plan.

*Since ADR-0035* the same program also draws Start, quick settings, the
notification centre, toasts, the tray and the dialogs, and runs the
session's services. The decision to write it in Rust on `boswas-ui`
stands; the two consequences marked below changed.

**Why.**

- **One memory-safe toolchain** for every process that holds privileged
  protocol access or sees a password: compositor, panel, lock screen and
  greeter.
- **No QML engine and no JavaScript runtime** in the lock screen and the
  greeter. Both run before or instead of a user session, and the greeter
  handles the password of every user.
- **Small footprint:** no Qt Quick, scene graph or GPU context per shell
  surface. The shell draws into shared-memory buffers and redraws only on
  change.
- **One renderer and one token file** for the window frames (drawn by the
  compositor) and the shell, so they cannot drift apart (ADR-0031).
- `boswas-ui` forbids `unsafe` code. SVG icons are rendered without
  following external references.

**Consequences.**

- **No accessibility stack in the shell yet:** no screen-reader interface
  (AT-SPI), no on-screen keyboard. Qt would have provided the first.
- **Boswas maintains its own toolkit:** every new control (a slider, a
  list, a menu) is written and tested here. Today it has what the panel,
  the launcher and the password prompt need, no more. *(The last sentence
  is superseded by ADR-0035: the shell now has flyouts, menus, buttons,
  sliders, switches, scroll bars and text fields, all written here.)*
- **Text:** shaping and font fallback come from cosmic-text; complex
  scripts and right-to-left layout in the shell have not been reviewed.
- **Applications are unaffected:** Control Center and the Compatibility
  Manager stay PySide6/Qt applications, and KDE applications keep the
  Breeze widget style with the Prism colour scheme. *(Since ADR-0039 the
  two Boswas applications take their look from the toolkit
  `boswas_fluent`; KDE applications are as described.)*
- **Not verified yet:** the shell has run against the headless and nested
  compositor (panel, launcher, search, lock) but not on hardware; the
  greeter's conversation with greetd has unit tests for the message format
  and has not run against a real greetd. *(Still so for hardware and
  greetd; the current list is in `verification.md`.)*

**Revisit when** the shell needs views that are costly to build by hand
(a settings application, rich notifications) or when an accessibility
requirement is set. A Qt shell would then be a `Shell`-trust client like
any other; the compositor does not change. *(Notifications were built in
the shell, ADR-0035. Settings is a Qt application, not part of the shell:
ADR-0039 and ADR-0041. The accessibility point is still open.)*

## ADR-0028 The compositor owns the session lock; a user cannot relax the lock timeout policy

**Decision.**

- **Locking is a compositor state.** `lock_session` first blanks every
  output and takes pointer and keyboard away from applications, and only
  then starts the lock screen (`boswas-shell --lock`) as a `Shell` client.
  The lock screen uses `ext-session-lock-v1`; its surfaces replace the
  blank screen when they arrive.
- **Only the lock screen unlocks.** The lock ends when a lock client sends
  `unlock_and_destroy`, which `boswas-shell` does after PAM has accepted
  the password (service `boswas-lock`: `common-auth` and `common-account`,
  no session, nothing changed). There is no control-socket command that
  unlocks.
- **A lock screen that dies leaves the session locked.** The outputs stay
  blank, applications get no input, and the lock screen is started again
  after three seconds.
- **When the session locks:**
  - Super+L;
  - after `lock.idle_seconds` without input (shipped: 600), unless a
    client inhibits idling (a video, a presentation);
  - before suspend and hibernate:
    `/usr/lib/systemd/system-sleep/boswas-lock` sends `lock` to every
    Boswas compositor and systemd waits for it;
  - `boswas-compositor --send lock`. `lock` is one of the three commands
    every connection may send: any program of the user may lock, none may
    unlock.
- **Policy.** `[policy] lock_idle_max_seconds` (shipped: 600) is the
  longest timeout. A user may choose a shorter one in
  `~/.config/boswas/compositor.toml`; a longer one, or 0 ("never"), is cut
  back to the maximum. The `[policy]` table is read from
  `/usr/share/boswas/compositor/compositor.toml` and
  `/etc/boswas/compositor.toml` only and is ignored in a user's file. This
  replaces `kscreenlockerrc` with KDE Kiosk keys (ADR-0007).
- **Status.** `boswas security status` reads the compositor's policy for
  its `screen-lock` check.
- *(Changed by ADR-0071: the compositor reports the lock to logind as its
  session's LockedHint, set on every lock and cleared on every unlock, and
  Switch user locks first and starts the other person's login screen only
  after that; the lock screen stays the only way back into the
  session.)*

**Why.** A lock that is a separate program on top of the desktop fails
open: if it crashes, the session is visible. With the lock inside the
compositor, the failure mode is a blank, locked screen. The password is
checked in the lock screen, not in the compositor, so the process that
handles every window never sees it.

**Consequences.**

- `loginctl lock-session` and the `org.freedesktop.ScreenSaver` D-Bus
  interface are not handled. Tools that lock that way do nothing.
  *(Superseded for `loginctl lock-session` by ADR-0035: while the shell
  runs, logind's lock request locks the session. logind's unlock request
  is ignored, and the ScreenSaver interface is still not provided.)*
- The sleep hook locks through the control sockets in `/run/user/*`; a
  session whose compositor does not answer is not locked by it.
- There is no way to unlock a session whose lock screen cannot start (for
  example a damaged installation) other than ending the session from a
  virtual terminal. That is intended.
- No fingerprint or smart-card unlock: the PAM service is password-only
  (biometric PAM is pinned out, ADR-0004).
- **Which programs are trusted is system-only too:** `[lock] command` and
  `[shell] command` name programs the compositor starts as trusted
  clients, so they are read from the system files only; in a user's file
  they are ignored with a warning, like `[policy]` (unit test
  `a_user_cannot_name_the_trusted_programs`).
- **Limit of "cannot relax":** this is not a boundary against a program
  that runs unsandboxed as the same user. Such a program cannot change
  the policy or the trusted programs through the configuration, but it
  can still act as the user in other ways (edit `~/.profile`, attach a
  debugger to the user's processes where the kernel allows it). Confining
  untrusted programs is the job of the sandboxes.
- **Not verified yet:** suspend and resume on hardware, and PAM with a
  real account database on the image. Verified: unit tests of the policy
  layering, and end-to-end tests that the session stays locked across
  two crashed lock screens and unlocks only through a lock client.

**Revisit when** a managed policy needs more than a maximum timeout (lock
on smart-card removal, a grace period), or when logind integration is
needed for remote "lock this device" commands. *(The logind lock request
is handled since ADR-0035.)*

*Since ADR-0036 and ADR-0037* the same rule covers one more program:
`[input_method] command` is read from the system files only, like
`[lock] command` and `[shell] command`. And a locked session gives no
pictures of the screen to any program.

*Since ADR-0068* `[screen_reader] command` is system-only as well: the
screen reader is the one program allowed to receive the keyboard through
the compositor, and Super+Ctrl+Enter starts and stops it also while the
session is locked. *Since ADR-0065* the lock screen unlocks for domain
accounts and changes an expired domain password before it unlocks.

*Since ADR-0051* the `[lock]` table also holds `show_weather`, which is
not lock policy: a user's file may set it.

*Since ADR-0064* the lock screen starts from the background the desktop
shell drew, which it shares in `$XDG_RUNTIME_DIR/boswas-shell-background`
(mode 0600, read without following a link and only when its length is
exactly what its header says). A program of the user can write that file
and so choose the picture behind the lock screen; that is within the
limit above (it could set the wallpaper as well). Locking is unchanged:
the outputs are blank until the lock surfaces arrive, and only the lock
screen unlocks.

## ADR-0029 boswas-bootsplash replaces Plymouth

*What the boot screen shows and which typeface it uses were changed by
ADR-0038, and how it draws them by ADR-0050 (vector outlines drawn at the
display's size, with motion). The programs, the display and unlock paths,
the sandbox and the failure behaviour decided here are unchanged.*

**Decision.** The boot screen, the disk passphrase prompt and the shutdown
and restart screens are one Rust package, `boswas-bootsplash`. Plymouth is
removed, pinned out (`plymouth`, `plymouth-themes`, `plymouth-label`) and
the package conflicts with it.

- **Programs:** `boswas-bootsplashd` (the daemon: display, console
  keyboard, control socket) and `boswas-bootsplash` (the client and the
  systemd password agent).
- **Display:** DRM/KMS dumb buffers, or the legacy frame buffer when no
  DRM device exists. No GPU acceleration and no libdrm. The daemon follows
  the hand-over from the firmware frame buffer to the real driver.
- **Rendering:** the picture is a fixed set of items; a frame repaints only
  the rectangles of items that changed. The artwork, the typeface and the
  colours (from the token file, ADR-0031) are compiled in, so nothing is
  parsed or loaded from disk at boot.
- **Disk unlock:** the daemon starts in the initramfs. Debian's
  `cryptsetup-initramfs` asks for the passphrase through `/bin/plymouth`,
  so the client is installed under that name **inside the initramfs
  only** and understands the commands the unlock helper and the initramfs
  scripts use. No file named `plymouth` exists on the root file system.
  Later password requests (a second encrypted volume) reach the boot
  screen through a systemd password agent.
- **Least privilege:** after the display, the console and the socket are
  open, the daemon sets `no_new_privs`, enters a Landlock domain (graphics
  devices and its runtime directory only, no TCP) and keeps three
  capabilities. The socket is root-only and the peer is checked. The
  passphrase lives in one buffer that is wiped after use and is never
  logged.
- **Failure:** without `splash`, or if the boot screen cannot start or
  dies, the passphrase is asked for on the text console as before. A
  supervising process restores the text console.
- **Hand-over:** `quit --retain` leaves the last frame on screen until the
  greeter's compositor shows its own (ADR-0030).
- *(Changed by ADR-0070: when the TPM did not unlock the system disk, the
  initramfs sends the request `RECOVERY` (`boswas-bootsplash recovery`), and
  the prompt asks for the 48-digit recovery key, shows its key ID and the
  reason, and takes digits only; the key is wiped after use like the
  passphrase.)*

Details: `packages/boswas-bootsplash/README.md`.

**Why.** The boot screen runs as root in the initramfs and reads the disk
passphrase. Plymouth is a C daemon with a plugin loader, a theme script
interpreter and image and font loading at boot; none of that is needed for
one fixed screen. A program with the screen compiled in has far less to
parse, is memory-safe outside one audited module (ADR-0032), and confines
itself once it is running. Repainting only what changed keeps the
animation cheap on machines without a working GPU driver.

**Consequences.**

- Boswas maintains the compatibility with Debian's unlock helper. A change
  in how `cryptsetup-initramfs` calls Plymouth must be followed; the image
  check fails the build if the client is missing from an initramfs.
- Text is ASCII from a built-in glyph atlas; other characters are drawn as
  `?`. Prompts are in English. `ask-for-password --command` is not
  supported. *(Changed by ADR-0050: built-in glyph outlines, not an
  atlas; still ASCII and English.)*
- No per-preset boot themes: the boot screen is the same for every preset.
- Landlock is best effort: a kernel without it still gets `no_new_privs`
  and the reduced capabilities.
- **Not verified yet:** the DRM and frame-buffer outputs, the initramfs
  scripts and the systemd units have not run on a real boot, in QEMU or on
  hardware, and no LUKS volume has been unlocked through it. Verified in
  the development environment: 107 unit and integration tests (scene and
  damage, control protocol, Plymouth-compatible client, password agent,
  the unlock helper's call sequence in a scratch root), the package build
  and lintian. *(124 tests since ADR-0038, 187 since ADR-0050; what is
  not verified is unchanged, apart from the boots of ADR-0044.)*

**Revisit when** the boot test or hardware validation shows a display the
daemon cannot drive, or when localised boot text is required.

## ADR-0030 greetd is the login daemon, with the Boswas greeter

**Decision.**

- **greetd replaces SDDM.** greetd (Debian package `greetd`) owns the
  login: it runs a greeter as the unprivileged user `_greetd`, performs
  PAM authentication itself, and starts the user's session.
- **The greeter is the Boswas desktop.** `/usr/libexec/boswas/boswas-greeter`
  starts `boswas-compositor` with `greeter.toml` (no lock, no applications)
  and `boswas-shell --greeter` as its only `Shell` client. The greeter
  shares its drawing and its password field with the lock screen.
- **Configuration through a drop-in.** `boswas-desktop` ships
  `/etc/boswas/greetd.toml` and
  `/usr/lib/systemd/system/greetd.service.d/10-boswas.conf`, which starts
  greetd with that file on the first virtual terminal after the boot
  screen. greetd's own `/etc/greetd/config.toml` is not edited (ADR-0006).
- **Session.** After login greetd starts `/usr/bin/boswas-session`: the
  login profile, the session environment, the compositor, then the systemd
  user target `boswas-session.target`, which pulls in
  `graphical-session.target` (the device session agent, the polkit agent,
  XDG autostart entries). *(Since ADR-0035 the polkit agent is the shell,
  which the compositor starts; the target no longer starts one.)*
- **Fallback.** If the graphical greeter fails within ten seconds of its
  start, `boswas-greeter` runs greetd's text login (`agreety`) with the
  same session command, so there is always a way to sign in. *(Changed by
  ADR-0044: the fallback follows the compositor's exit status, the text
  login opens a shell and not the desktop, and a greetd that fails is
  followed by getty.)*
- **Live medium.** live-config appends an `[initial_session]` for the live
  user to `/etc/boswas/greetd.toml` at boot *(only when that user exists,
  ADR-0044)*. The shipped file contains
  none, and the image check fails the build if it does: an installed
  system always shows the login screen.

**Why.** greetd is small, has no user interface of its own and speaks a
simple, documented protocol (JSON over a Unix socket), so the login screen
can be the same code as the lock screen under the same compositor. SDDM
would bring Qt Quick and its own theme format back for one screen, and
its Wayland greeter depends on a compositor Boswas no longer ships.

**Consequences.**

- One session type. There is no session chooser; `boswas.desktop` is
  installed in `/usr/share/wayland-sessions` for tools that list sessions.
- No user list with pictures, no password-change dialogue for expired
  passwords, no remote or guest login. The greeter asks for a user name
  and a password. *(Since the shell of ADR-0035 the greeter lists the
  people who can sign in, by name and without pictures: regular accounts
  with a login shell, at most eight, read from `/etc/passwd`. Another
  user name can still be typed. The rest of this point stands.)*
  *(Changed by ADR-0065: "Other user" takes `name@domain`, `DOMAIN\name`
  and `.\name`; on a device joined to a domain the domain's people who
  signed in before are listed after the local accounts, at most six; and
  an expired password of a domain account is changed at the login screen,
  new password twice, before the sign-in goes on, since greetd never asks
  PAM for a new password itself. ADR-0068 adds the screen reader to the
  login screen, Super+Ctrl+Enter, under a session bus of its own.)*
- The greeter leaves authentication to greetd and its PAM service
  (`/etc/pam.d/greetd` from the Debian package, built on the `login`
  stack). The password goes to greetd once, over its socket, and is wiped
  from the greeter's memory.
- `sddm` is no longer a protected package of `boswas-sysops`; `greetd` is.
- **Not verified yet:** a login on a real boot (greetd, PAM, logind seat
  hand-over to the user's compositor), the text-login fallback, and the
  live session's automatic login. *(Since ADR-0044 these have been booted
  in a virtual machine, on another distribution's base system; not yet on
  Debian 13 or on hardware. Since ADR-0072, on the image in QEMU: the
  live session signed in by itself under the real live-config, and the
  installed system's login screen signed a local account in to the
  desktop; the text-login fallback was not tried there, and nothing on
  hardware.)* Verified: the drop-in and configuration
  contents by static and package tests, and the greeter's message encoding
  by unit tests.

*(Changed by ADR-0071: Switch user starts a second greetd,
`boswas-switch-greeter@N.service` with `greetd-switch.toml`, on the next
free virtual terminal in front of the locked session; its login screen
marks the people signed in already and brings their locked session to
the front instead of starting a second one.)*

**Revisit when** multi-user features are needed (user switching, a user
list), or if greetd leaves Debian.

## ADR-0031 Boswas UI v2: one token file ("Prism") for colour, geometry, type and motion

> **Values superseded by ADR-0033 (2026-11-16):** the token file is now
> version 3 and follows the Fluent design language. The mechanism decided
> here stands: one file, the same consumers, generated outputs, tests.
> The text below is kept as the record of version 2.

**Decision.**

- **Single source.** `desktop/ui/tokens.json` (Boswas UI, version 2)
  defines the palette, the semantic dark and light themes, icon hues,
  corner radii, the spacing unit, the type scale, elevation and motion.
  Nothing else in the repository defines a UI colour.
- **Values from the project plan:** window radius 8 px, control radius
  4 px, a 4 px spacing grid, type sizes 12/14/16/20/28/40, motion of 150
  to 250 ms with an ease-out curve, four elevation levels, Inter as the UI
  typeface (Debian's `fonts-inter`).
- **Palette "Prism":** ink and cloud neutrals with iris as the accent, and
  azure, mint, sun, coral, sky, orchid and slate families. It replaces the
  navy, gold and silver scheme of the desktop. The Boswas OS mark keeps its
  gold and silver (ADR-0008); gold is a brand colour, no longer the UI
  accent.
- **Consumers:**
  - `boswas-ui` compiles the file in (compositor frames, shell, lock
    screen, greeter);
  - `boswas-bootsplash` reads it at build time;
  - `desktop/ui/tools/build_kde_colors.py` generates the KDE colour
    schemes `BoswasPrism` and `BoswasPrismLight`, so KDE applications
    match;
  - `desktop/icons/tools/build_prism.py` generates the icon themes
    `Boswas-Prism` (default) and `Boswas-Prism-Light`: 264 designs, 461
    SVG files (300 designs in 535 files since ADR-0043);
  - `boswas-branding` installs the file as
    `/usr/share/boswas/ui/tokens.json` for other tools.
- **Checks.** `desktop/ui/tests` fails the build when a reference does not
  resolve, a plan value changes, an icon tile has less than 3:1 contrast,
  a generated colour scheme misses WCAG AA for text, or a generated file
  is stale.
- **Earlier themes.** The icon themes `Boswas` and `Boswas-Light` stay
  installed and selectable.

**Why.** Three programs in two languages and two generators draw Boswas
surfaces. Without one source they drift, and a contrast fix in one place
is missed in another. A data file with tests makes the design system
reviewable and lets a designer change a value without reading Rust.

**Consequences.**

- A token change needs the Rust packages rebuilt; there is no run-time
  theming of the shell beyond dark and light. *(Changed by ADR-0049: the
  accent colour, one of eight hues of the palette, is chosen at run time
  too, and the shell, the window frames and the Qt applications take it.)*
- The ten presets still change wallpaper, the scheme (dark or light) and
  the colours of KDE applications, but the shell and the window frames
  ignore a preset's accent colour. The Plasma Global Theme data of the
  presets is still generated and is unused. *(It was removed later:
  ADR-0042.)*
- Third-party icon coverage is what the pack contains; other icons fall
  back to Breeze (`breeze-icon-theme`). *(Changed by ADR-0052: the pack
  draws no icon under another program's name, and a program's own icon
  in `hicolor` comes before Breeze's.)*
- The palette was chosen and contrast-checked by tooling; it has had no
  design review and no test with users.

**Revisit when** a designer delivers a reviewed palette (it replaces the
values, not the mechanism) or presets must recolour the shell.

## ADR-0032 Rust build policy: Debian's toolchain, a committed lock file, crates from crates.io

**Decision.**

- **Toolchain:** the `rustc` and `cargo` of Debian 13 (1.85). Both
  workspaces declare `rust-version = "1.85"`; `boswas-desktop` uses
  resolver 3, which only selects dependency versions that build with it.
  No rustup and no nightly features in a package build.
- **Dependencies:** `Cargo.lock` is committed for `packages/boswas-desktop`
  and `packages/boswas-bootsplash`, and `debian/rules` builds and tests
  with `--locked`. cargo downloads exactly those crate versions from
  crates.io during the package build and verifies their checksums against
  the lock file. `CARGO_HOME` and the build products stay inside the
  package's build directory.
- **Build settings:** release profile with thin LTO and integer overflow
  checks on (`boswas-desktop` also aborts on a panic instead of
  unwinding); build paths are remapped out of the binaries. *(Changed by
  ADR-0064: in `boswas-desktop` the crate tiny-skia alone is built
  without overflow checks, as its own releases are; its arithmetic wraps
  as upstream intends and bounds are still checked.)*
- **`unsafe`:** in shipped code (`src/`) confined to an allowlist that
  `tests/static/test_sources.sh` enforces. `boswas-ui` forbids it.
  `boswas-bootsplash` denies it outside `src/sys.rs`. In `boswas-desktop`
  it is allowed in the compositor's `backend/udev.rs`, `ipc.rs` and
  `state.rs` (descriptors handed to child processes, device and EGL
  set-up) and in the shell's `control.rs` and `pam.rs` (the inherited
  descriptor, the libpam binding). A new source file with `unsafe` fails
  the static stage until it is reviewed and listed. Test programs are not
  shipped and are not covered by the list. *(Since ADR-0037 the list has
  one more file, the compositor's `handlers/screencopy.rs`: the copy into
  a program's shared-memory buffer. The crates added since,
  `boswas-services` and `boswas-services-bridge`, contain no `unsafe`.)*

**Why.** Debian's toolchain is the one that receives Debian's security
support and is in the builder image; a second toolchain would be one more
thing to pin and trust. A committed lock file makes the dependency set
reviewable and identical on every build host. Debian 13 does not package
Smithay or several of its dependencies, so building only from
Debian-packaged crates is not possible today.

**Trade-off.** The package build needs network access to crates.io, like
the image build needs the Debian archive, and the crates are not covered
by Debian's security team: Boswas must follow advisories for the locked
versions itself. Vendoring the crate sources (`cargo vendor`) into the
repository or a Boswas archive is the follow-up: it gives offline and
reproducible builds and a place to audit. It was not done now because it
adds a large source tree that has to be reviewed and licensed as a whole.

**Consequences.**

- `boswas-desktop` and `boswas-bootsplash` are `Architecture: amd64`
  packages; the other Boswas packages stay `all`.
- The builder image gains `cargo`, `rustc`, `pkgconf` and the development
  packages of libseat, libinput, libudev, GBM, pixman, xkbcommon and PAM.
- A package build downloads and compiles a few hundred crates (the lock
  files name 329 and 86 packages, not all of them for Linux), which takes
  several minutes. `build-packages.sh` builds in a scratch tree, so nothing
  is reused between builds. *(366 and 86 since the service backends of
  ADR-0035, which added zbus and its dependencies. The boot screen
  package also needs `fonts-inter` at build time, ADR-0038. 366 and 81
  since ADR-0050, where the boot screen reads the fonts with `ttf-parser`,
  already in its lock file, in place of `fontdue`.)*
- No automated advisory check (`cargo audit`) and no SBOM for the crates
  yet (M9). *(Changed by ADR-0069: `build/scripts/generate-sbom.py` lists
  every crate of both lock files, with its checksum and licence, in the
  build's CycloneDX SBOM; an advisory check is still not automated.
  ADR-0068 adds 18 crates for the accessibility tree: 384 packages in
  `boswas-desktop`'s lock file.)*

**Revisit when** vendoring is in place (then: `--offline` in
`debian/rules`), or when Debian packages the needed crates.

## ADR-0033 Boswas UI v3: the Fluent design language with Boswas's own colours, icons and typeface

Supersedes the values of ADR-0031. Its mechanism (one token file, its
consumers, generated outputs, tests) is unchanged.

**Decision.**

- **The design language is Fluent.** The desktop follows the Fluent
  (WinUI) design language, with Windows 11 as the target look: the layout
  of the shell (a centred taskbar, Start, quick settings, a notification
  centre), the geometry of windows and controls, the materials and the
  motion curves. `desktop/ui/tokens.json` is now version 3 and says so in
  its `design` field.
- **What is Boswas's own.** The colours (the Prism hue families, with iris
  as the accent), the icons (the Boswas Prism pack), the typeface (Inter)
  and the mark, which is the Start button. Nothing of Microsoft's is
  taken as an asset: no font, icon, logo or wallpaper of Microsoft is in
  the repository, and `type.family` names Inter, Noto Sans, Lato and
  DejaVu Sans.
- **What version 3 changes in the token file:**
  - `neutral`, a grey family of twelve steps: the surface, border and
    text roles of both themes are now steps of it, or white. `ink` and
    `cloud` stay in the palette for the icon pack, the terminal colours
    and one group of the light KDE colour scheme.
  - The dark theme's accent is `iris.400` with dark text on it
    (`on-accent` is `ink.950`); the light theme keeps `iris.600` with
    white text. The focus colour is white on dark and `neutral.950` on
    light. A new role, `chrome`, is the taskbar's.
  - `stroke` and `fill`: one-pixel outlines and the state layers of
    controls, as opacities of white (dark theme) or black (light theme)
    over whatever lies beneath.
  - `material`: mica, acrylic, chrome and smoke, each a tint, a tint
    opacity and a blur radius. How they are drawn is ADR-0036.
  - `radius`: windows and flyouts 8, controls, cards and tooltips 4.
  - `type.ramp`: caption 12, body and body-strong 14, body-large 16,
    subtitle 20, title 28, title-large 40, each with its line height and
    weight. The sizes are those of `type.scale`, which is unchanged.
  - `elevation`: five levels (desktop, tooltip, window, flyout, dialog).
  - `motion.curves`: decelerate, accelerate and standard, as the control
    points of a cubic Bézier curve. The durations stay 150, 200 and
    250 ms.
  - `shell`: the fixed sizes of the shell and the window frames in
    logical pixels, among them a 48 px taskbar, a 32 px title bar and
    46 by 32 px caption buttons, and two literal reds for the hover and
    pressed states of the close button. In the token file those two are
    the only interface colours that are not palette references.
- **Consumers.** Those of ADR-0031, and the Qt toolkit `boswas_fluent`
  (ADR-0039), which reads the installed file at run time. `boswas-ui`
  exposes the new sections. The KDE and Konsole colour schemes were
  regenerated. The icon hues are unchanged.
- **Checks.** `desktop/ui/tests` gains `test_the_fluent_geometry`: flyouts
  share the window radius and cards the control radius, the taskbar,
  title bar and caption buttons have the sizes above, every stroke and
  fill opacity lies between 0 and 0.25, and every material's tint
  resolves. The checks of ADR-0031 still run, among them WCAG AA for the
  text of the generated colour schemes. The toolkit has its own contrast
  tests (ADR-0039).

**Why.** Windows 11 was set as the target look of the desktop for this
round, as a product decision, like the Prism palette before it
(ADR-0031). A design language can be followed in its layout, geometry and
motion. Logos, wallpapers, icons and typefaces are another company's
property and are not taken; Boswas has its own. Keeping every value in
the one token file keeps the shell, the window frames, the boot screen,
the Qt toolkit and the colours of KDE applications in step.

**Consequences.**

- Of the values ADR-0031 lists, window radius 8, control radius 4, the
  4 px grid, the type sizes, 150 to 250 ms and Inter still hold, and
  `test_the_specification_values` still pins them. "Four elevation
  levels" is now five, and "ink and cloud neutrals" no longer describes
  the themes.
- `type.display-family` (Orbitron) is still in the file and `boswas-ui`
  still exposes it, but no Boswas surface draws text in it any more
  (ADR-0008).
- As before, a token change needs the Rust packages rebuilt, and a preset
  changes light or dark and the wallpaper of the shell, not its accent.
  *(Changed by ADR-0049: the accent is chosen in Settings from eight hues
  of the palette, `[appearance] accent`; a preset still leaves it alone.)*
- The resemblance to another vendor's desktop is deliberate. The
  repository records no legal review of it and no design review; the
  layout follows an existing design, and the palette is as unreviewed as
  ADR-0031 says.

**Revisit when** a designer delivers a reviewed palette or layout (the
values change, the mechanism stays), or when a review asks for more
distance from the model.

## ADR-0034 X11 applications run through Xwayland

Supersedes "No XWayland" in ADR-0026.

**Decision.**

- **One X server per session.** `boswas-compositor` starts Xwayland
  (Debian package `xwayland`) and is its window manager. `[xwayland]
  enabled` is `true` by default; the package is in the image and a
  Recommends of `boswas-desktop`. Where the program is missing, the
  session runs without X11 and the compositor logs that.
- **An X11 window is an ordinary window:** the Boswas frame unless the
  application draws its own, snapping, the taskbar, the window picker and
  Task View. Menus and tooltips are shown where they place themselves.
- **The X server is an unprivileged client.** It connects to the
  compositor like an application and is offered none of the privileged
  protocols and not the screen-capture protocol (ADR-0037). It listens on
  its socket file only: the abstract socket is switched off, because it
  would be reachable from every network namespace, sandboxes included.
- **Clipboard.** Shared in both directions. The X server is given the
  clipboard of Wayland applications only while an X11 window has the
  keyboard; the compositor cannot tell the X11 applications apart, so
  that gate is for all of them together.
- **`DISPLAY`.** The compositor sets it for the programs it starts (the
  shell, and through the shell the applications) and removes a stale one
  when there is no X server. `boswas-session-ready` does not publish it
  to the systemd user manager or to D-Bus activation.
- **Wayland stays the first choice.** The session still tells the
  toolkits to use Wayland (`QT_QPA_PLATFORM=wayland;xcb`,
  `GDK_BACKEND=wayland` and the others in `boswas-session`).

**Why.** Without an X server, applications that only speak X11 did not
run at all (ADR-0026). Xwayland is the X server Debian packages for use
under a Wayland compositor, and Smithay supplies the window-manager side,
so the Boswas code is the mapping of X11 windows onto the desktop's own
windows.

**Alternatives.** ADR-0026 expected X11 support as an opt-in with a
confined client. It is on by default instead, so that an X11 application
works without a setting, and it is not confined beyond what the first two
points above say. Starting one X server per application, each in its own
sandbox, would restore isolation between X11 applications; it was not
attempted.

**Consequences.**

- **X11 has no isolation between its clients.** Applications connected to
  the X server can see each other's windows and input. They cannot see
  Wayland applications. The known limit of ADR-0012 applies again.
- **Windows applications stay Wayland clients.** The session now has an
  X server and `DISPLAY` is set for what the shell starts, but the
  WinCompat sandbox does not bind the X11 socket when it can give the
  compositor's Wayland socket (`boswas_compat/sandbox.py`; it binds X11
  only in a session that has no Wayland socket). Clients of one X server
  can watch each other, and a sandboxed application must not be able to
  watch other windows, so ADR-0026's statement holds for Windows
  applications: Wine draws through its Wayland driver. Not verified:
  Wine's Wayland driver on Debian 13. Letting chosen Windows
  applications onto Xwayland would be a policy decision of its own.
- **Scaling.** X11 windows are drawn at scale 1 and enlarged on a scaled
  monitor, so they look soft there. *(Since ADR-0055 many laptops start
  at 125 or 150 %, the scale recommended for their panel.)* *(Changed by
  ADR-0071: `[xwayland] scaling = "native"`, the default, gives the X server
  the monitors' real pixels and tells the toolkits the scale through
  XSETTINGS and `RESOURCE_MANAGER`, so X11 applications are sharp; with
  monitors of different scales X11 gets the largest. `"enlarge"` keeps
  this behaviour for programs that ignore the hints.)*
- **The administrator can turn it off.** When a system file sets
  `[xwayland] enabled = false`, a user's file does not turn the X server
  back on; a user can turn it off for their own session. A device that
  must never run X11 applications can also leave the package out.
- **Not verified yet:** Xwayland on real graphics hardware; the clipboard
  between X11 and Wayland applications, which has no automated test; Wine
  through Xwayland. Verified: one end-to-end test starts a real X11
  program through Xwayland on the headless back end and checks that its
  window is listed as an X11 window, gets a frame, is maximised and
  closes. The test is skipped where Xwayland or the test program is not
  installed.

**Revisit when** X11 applications have to be kept apart from each other
(then: one confined X server per application), when the WinCompat
sandbox should stop offering the X11 socket so that Wine stays on
Wayland, or when X11 windows must be sharp on scaled monitors *(done in
ADR-0071)*.

## ADR-0035 The shell hosts the session's services; one set of backends serves the shell and Settings

Replaces the "missing desktop functions" of ADR-0026 for notifications,
the tray and quick settings, and the KDE polkit agent of the first
version.

**Decision.**

- **One crate talks to the system.** `boswas-services` (in the
  `boswas-desktop` workspace) holds ten services: notifications, tray,
  media players, network, Bluetooth, audio, power, brightness, session
  and authentication. Each runs on its own thread, takes commands and
  reports its whole state as an event whenever it changes. It uses zbus
  on async-io; there is no tokio.
- **The shell runs them in its own process.** In its desktop role
  `boswas-shell` therefore:
  - owns `org.freedesktop.Notifications` on the session bus and shows
    what applications send as toasts and in the notification centre;
  - owns `org.kde.StatusNotifierWatcher` and shows the tray items
    registered there, with their menus;
  - is registered with polkit as the session's authentication agent and
    draws the password dialog itself, with a choice of administrator when
    several may authorise the action. The password is checked by polkit's
    own helper (`polkit-agent-helper-1`), not by Boswas code;
  - shows and changes Wi-Fi, Bluetooth, sound, brightness and the power
    mode in quick settings, and controls media players (MPRIS);
  - passes logind's lock request (`loginctl lock-session`) and the
    announcement of sleep on to the compositor as `lock`.

  KDE's polkit agent is no longer started by the session and no longer in
  the image.
- **Three sets of services.** The desktop runs everything. The lock
  screen and the login screen run the five status services only and obey
  nothing but refresh, volume, mute and brightness: they own no bus name,
  show no notifications, register no pairing or authentication agent.
  *(ADR-0049 keeps this: Settings offers no notifications on the lock
  screen. Do not disturb gained a daily schedule and a setting the
  session starts with, and banners can be turned off per application.
  Changed by ADR-0051: besides the clock and the status, the lock
  screen's clock view shows a weather card. It reads a file that Weather
  writes; the lock screen gains no service, no bus name and no network
  access.)*
  The third set is for Settings.
- **A bridge for Settings.** `/usr/libexec/boswas/boswas-services-bridge`
  runs the network, Bluetooth, audio, power and brightness services for
  the Settings application, which is written in Python, and speaks JSON
  lines on its standard input and output. It offers the commands of
  those five services only: no power actions, no notifications, no
  authentication. It runs as the user who started it and ends when its
  input closes. A Wi-Fi passphrase travels on that pipe and never on a
  command line. Contract: `docs/architecture/platform-contracts.md`.
- **What the services talk to:** NetworkManager, BlueZ, UPower,
  power-profiles-daemon and logind over D-Bus; the sound server through
  `pw-dump` and `wpctl`; the backlight through `/sys/class/backlight` and
  logind. A daemon that is not running is "not available", never an
  error, and is picked up when it appears.
- **Other programs are not trusted.** What notification senders, tray
  items, media players and even the system daemons send is read by type,
  stripped of control characters, cut to fixed lengths and bounded in
  number. Notification markup is removed, not interpreted. Signals of the
  system daemons are accepted from the owner of the daemon's name only.
  `packages/boswas-desktop/crates/boswas-services/README.md` lists the
  limits.

**Why.**

- The surfaces that show these things (toasts, the tray, the password
  dialog) are overlays, and overlays are offered only to programs the
  compositor starts itself (ADR-0026). With the services in the shell
  there is no second trusted program, and no protocol between a daemon
  and the surface that shows its state.
- The shell stays a plain event loop: no call to the system runs on the
  thread that draws.
- Quick settings and Settings show the same state and behave the same,
  because one implementation is behind both. A second implementation in
  Python would have had to repeat the handling of secrets and of
  untrusted input.
- The lock screen and the login screen must not show notifications or
  take over authentication; the restricted set makes that a property of
  the process, not of the drawing code.

**Alternatives.** The first version started KDE's polkit agent from the
session target and had neither a notification service nor a tray. An
agent or a notification daemon as a separate program would be an ordinary
client: it could show a normal window, not an overlay above a full-screen
application.

**Consequences.**

- **The services live and die with the shell.** If the shell exits, the
  compositor starts it again; until then the bus names are free, and what
  was held in memory is gone: the open notifications (they are not
  written to disk) and a pending authentication, whose helper is ended.
- **Administrator actions depend on this agent.** `pkexec`, and with it
  every `boswas-sysops` operation that Control Center starts (ADR-0024),
  needs an agent to ask for the password. No other graphical agent is in
  the image. The conversation with polkit's helper is tested against a
  stand-in only (see below), and the variant of polkit that reaches its
  helper through a socket is not handled.
- **Bluetooth:** the pairing agent declares that it can neither show nor
  ask for a code, and agrees only to a request that concerns a device the
  person asked to connect to in the last 60 seconds. Devices that insist
  on a PIN or passkey cannot be paired from the shell. *(Changed by
  ADR-0066: the agent registers as `KeyboardDisplay` and asks the person:
  PIN and passkey entry, a shown passkey, number comparison, authorising
  a device or a service; a device that asks on its own gets a question.)*
- **Wi-Fi:** open, OWE, WEP, WPA-PSK and SAE networks. Enterprise
  networks (802.1X) are refused with a message. A new profile is saved
  for all users when NetworkManager lets the person change system
  connections, and as the person's own profile otherwise. *(Changed by
  ADR-0066: enterprise networks open a sign-in, and the shell is
  NetworkManager's secret agent, so Wi-Fi, 802.1X and VPN secrets are
  asked for when a connection needs them.)*
- **Tray:** StatusNotifierItem only. The older X11 tray protocol
  (XEmbed) is not implemented, so an X11 application that offers only
  that has no tray icon.
- **Packages:** `network-manager`, `bluez`, `polkitd`, `pipewire-bin`,
  `wireplumber`, `upower` and `power-profiles-daemon` join the Recommends
  of `boswas-desktop`; the last four are also new in the image. Each is
  optional at run time. `polkit-kde-agent-1` leaves both.
- **Rust dependencies:** zbus 5 and the async-io family. The lock file of
  `boswas-desktop` grows from 329 to 366 packages (ADR-0032).
- **Not verified yet:** everything against the real daemons. The
  integration tests run each service against two private `dbus-daemon`
  processes and scripted stand-ins for NetworkManager, BlueZ, UPower, the
  power profiles daemon, logind, polkit, tray items and media players;
  `pw-dump`, `wpctl` and the polkit helper are shell scripts the tests
  write. The builder's report names as the largest risks the polkit
  helper protocol, the shape of `pw-dump`'s JSON and the arguments of
  `wpctl`, NetworkManager's settings dictionaries, and BlueZ pairing with
  PIN devices. The Debian package names of the run-time tools were taken
  from another distribution's index and are not checked against trixie.

**Revisit when** the shell's restarts cost too much state (then: the
notification history on disk, or the services in a process of their
own), when devices with a PIN have to be paired or enterprise Wi-Fi set
up from the desktop, or when the first run against real polkit shows
that the helper protocol differs. *(PIN pairing and enterprise Wi-Fi:
ADR-0066.)*

## ADR-0036 Window management and effects: what the compositor draws itself, and how

Replaces the window-management bullet of ADR-0026 (four workspaces, one
scale for all outputs) and its statements that input methods and output
configuration are missing. The feature list is in
`boswas-compositor(1)`; this record holds the decisions behind it.

**Decision.**

- **The compositor assembles each output's picture itself** instead of
  handing its windows to Smithay's generic space renderer. Per-window
  transforms, the window picker, Task View and the clipped corners all
  need that.
- **An animation never changes where a window is.** Opening, closing,
  minimising, restoring and the slide between desktops change only how a
  window, or a picture of it taken as it leaves, is drawn for a few
  frames. `[appearance] reduced_motion` turns all of it off.
- **Rounded corners by a clip shader, on OpenGL ES only.** The frame
  (title bar, border, shadow) is drawn by the compositor with 8 px
  corners. The client's content below the title bar is a rectangle; on
  the OpenGL ES renderer a fragment shader fades it out outside the
  frame's rounded lower corners. The software renderer, which only the
  headless back end uses, draws content unclipped and gives those frames
  square lower corners.
- **Materials are drawn from the wallpaper, not from what is behind a
  surface.** The shell keeps a reduced copy of each output's wallpaper,
  blurs it once per blur radius and covers it with the material's tint
  (`material` in the token file). The taskbar and the flyouts therefore
  show the blurred wallpaper even where a window lies behind them. The
  compositor's own overlays (the window picker, the snap layouts, the
  window menu, Task View) are filled with the material's tint alone.
  There is no live blur of windows. *(Changed by ADR-0063: the shell and
  the compositor's own surfaces are Boswas glass; on OpenGL ES the
  compositor blurs what really lies behind a surface that asks for it
  with `ext-background-effect-v1`; with pixman the backdrop is still the
  wallpaper, which the compositor reads back from the shell's background
  surface, decoding no file itself.)*
- **Night light is a gamma ramp.** The compositor loads a ramp for the
  colour temperature into each display controller (the DRM gamma
  tables). `[night_light]` switches it on, sets 2500 to 6500 kelvin and
  can schedule it by the clock; quick settings switch it through the
  shell's control connection. No client protocol for gamma is offered.
  *(Changed by ADR-0062: the tile turns it on or off now, with a
  schedule until the schedule's next change.)*
- **Each monitor has its own settings.** `[outputs.NAME]`, by connector
  name: on or off, mode, scale, position and rotation, applied at start,
  on hotplug and on `reload-config`. The last enabled monitor is never
  turned off. `[output] scale` is the default for monitors without a
  setting. *(Changed by ADR-0055: `[output] scale` is optional and the
  shipped file sets none; a monitor without a scale of its own or for all
  gets the scale recommended for its size and resolution.)* There is no
  output-configuration protocol; a program reads the monitors and their
  modes with the public `outputs` command and changes them by writing the
  user's file and asking for a reload.
- **Desktops are created and closed as needed.** A session starts with
  one; Task View and Super+Ctrl+D add more.
- **Shortcuts follow Windows,** and stay fixed: there is no shortcut
  editor. *(ADR-0049 adds Super+Plus, Super+Minus and Super+Esc for the
  magnifier and Super+Ctrl+C for the colour filter.)*
- **Input methods are a trusted program.** Every application may use
  text input (`text-input-v3`). Being the input method, or a virtual
  keyboard, means seeing or making key strokes for all applications, so
  those two protocols join the privileged set, and the compositor starts
  the program that `[input_method] command` names as a trusted client.
  Only the system files may name it (ADR-0028). None is configured and
  none is installed in the image.
- **Screens turn off** after `[power] screen_off_seconds` without input
  (shipped: 300) and back on with any input. This is separate from the
  lock.
- **Taking focus needs the user.** An activation token that does not come
  from the focused client marks the window as wanting attention; it does
  not move the focus.

**Why.**

- On OpenGL ES the clip is part of drawing the content; the software
  renderer has no shaders. Square lower corners in tests are a difference
  in looks only.
- A material made from the wallpaper is computed once per wallpaper and
  blur radius. Blurring what really lies behind a surface would be work
  in the compositor on every frame in which that changes, and was not
  attempted. Mica, the model for the long-lived surfaces, does not
  sample the windows behind it either.
- A gamma ramp is loaded when the setting changes and when a display is
  set up, not per frame, and rendering does not change.
- Per-monitor settings in the same layered file as every other setting
  keep one mechanism: the administrator's layer, the user's layer, a
  reload.
- An input method sees what is typed everywhere. Deciding which program
  that is belongs to the administrator, like the lock screen and the
  shell.

**Consequences.**

- **A configured input method gets a trust level of its own.** It is
  offered the input-method and virtual-keyboard protocols (it sees what
  is typed and types itself) and no other privileged protocol, and its
  control connection offers what the public socket offers. An end-to-end
  test checks both. Which program it is stays the administrator's
  decision (system files only).
- **Night light needs a driver with gamma tables.** On a display
  controller without them nothing is tinted (a debug message says so).
  The nested and headless back ends have no colour pipeline: night light
  can be switched there and changes nothing. *(Changed by ADR-0062:
  where no monitor has a gamma ramp, and on those back ends, quick
  settings shows night light as not available.)*
- **No blur of windows:** a flyout over a window shows the wallpaper's
  colours, not the window's. Qt applications get the material tints as
  opaque fills (ADR-0039). *(Changed by ADR-0063: on OpenGL ES the
  windows under the shell's glass and the compositor's overlays are
  blurred live; with pixman they still are not.)*
- **No protocol means a file.** A program that changes the monitors
  writes `compositor.toml` and asks for a reload. Control Center's
  Display page does exactly that (ADR-0041).
- **Still missing:** outputs on a second GPU, HDR, the NVIDIA
  proprietary driver, a screen reader interface for what the compositor
  draws. *(Variable refresh rate: ADR-0048. ADR-0049 adds a magnifier
  with both renderers, colour filters as an offscreen pass on OpenGL ES
  only, sticky and filter keys before the shortcuts, and snap layouts when
  a window is dragged to the top edge. ADR-0068 adds the screen reader's
  keyboard interface, announces what the window switcher, Task View and
  the window menu select, and draws the colour filters with pixman too.
  ADR-0071 drives monitors on a second graphics device with copies of the
  primary device's frames, adds a kernel mode-setting option for NVIDIA's
  own driver, and reports what monitors say about HDR without showing
  HDR; the shortcut table became `[shortcuts]`, which people can change.)*
- **Not verified yet:** everything that needs hardware. Modes, rotation,
  the gamma ramp, turning screens off, libinput's per-device settings,
  touch screens, tablets and touchpad gestures on real devices are
  compile-checked only. The clip shader is covered by no automated test,
  because the tests run on the software renderer; during development it
  was looked at once in a nested run on OpenGL ES with Mesa's software
  driver, never on a hardware driver. No input method has been run.
  Verified: unit tests of the clip geometry, the layouts, the shortcut
  table, the configuration rules and the animation timelines, and
  end-to-end tests on the headless back end that drive the window
  picker, Task View, the snap keys and the window menu through injected
  keys.

**Revisit when** hardware shows a driver on which the clip shader or the
gamma ramp fails, when translucent surfaces must show the windows behind
them, or when an application needs an output-configuration protocol.

## ADR-0037 Screen capture for other programs, behind the user's consent

Replaces ADR-0026's statement that no screen-capture protocol exists. It
is the one protocol for reading the desktop that is guarded by a question
to the user and not by client trust.

**Decision.**

- **The protocol.** The compositor implements `wlr-screencopy`, which
  screenshot tools, screen recorders and the wlroots portal back end
  use. A program asks for a picture of an output, or of a region of it,
  and gets it copied into a shared-memory buffer.
- **Who is offered it.** Every client outside a sandbox. Sandboxed
  clients (connected through the security-context protocol, as Flatpak
  does) are not offered it, and neither is the X server (ADR-0034).
- **Nobody gets a picture without the user's say.** The first frame a
  program asks for waits while the compositor asks the shell, and the
  shell asks the user: "Allow screen capture? NAME wants to see your
  screen." NAME is what the kernel calls the process.
  - Neither answer is the default; Enter alone allows nothing.
  - "Allow" works only after the dialog has been on screen for 0.7
    seconds, so a click or a key press that was meant for something else
    cannot answer it. *(Changed after the security review recorded in
    ADR-0066 and ADR-0068: for those 0.7 seconds the dialog drops every key
    but Escape, as do the other dialogs that something else than the person
    opens; and a screen reader's click on "Allow", which any program of the
    user could send over AT-SPI, only moves the keyboard there: a key
    presses it only after the person moved there with Tab or the
    arrows.)*
  - The question is answered "no" without being shown when the session
    is locked, when another dialog or the capture screen is open, or
    when no shell is listening. It counts as "no" after 60 seconds.
- **What "Allow" covers.** That program's connection, for as long as it
  keeps capturing: a recording or a shared screen goes on without more
  questions. Five seconds after its last picture the permission is gone,
  and the next request asks again. It covers every output.
- **What "Don't allow" covers.** That connection and that program name
  for twenty seconds, so that a tool which retries, or is started again
  and again, cannot nag.
- **An indicator and a stop.** While any program may capture, a red mark
  on the taskbar names it. A click on the mark ends every permission at
  once.
- **Never while locked.** Locking ends every permission and every open
  question, and no frame is filled while the session is locked.
- **The shell's own capture is separate.** The Print key, Super+Shift+S
  and the public `capture` command open the shell's capture screen. The
  shell is a trusted client and gets its picture without a question; the
  user chooses a region or the whole screen there and confirms, and the
  result goes to the Screenshots folder and the clipboard. The public
  command only opens that screen.
- **Portal.** `boswas-portals.conf` sends the ScreenCast and Screenshot
  portals to `xdg-desktop-portal-wlr` and everything else to the GTK back
  end. The wlroots back end is configured without a chooser program
  (`/etc/xdg/xdg-desktop-portal-wlr/Boswas`) and shares the first
  monitor. It reaches the compositor through this same protocol and
  therefore through the same question. *(Changed by ADR-0066: the
  chooser is the shell, `boswas-shell --choose-output`, which asks which
  monitor to share; one window still cannot be shared, because the back
  end in Debian 13 captures whole outputs only.)*

**Why.**

- **Why not by trust.** Trust has three levels, and the highest is only
  for programs the compositor starts itself (ADR-0026). A screenshot
  tool, a recorder and the portal back end are started by the user or by
  the session's service manager, so they are ordinary clients. Offering
  capture to trusted clients only would keep all of them out, and
  telling them apart by name would trust a name that any process can
  give itself.
- **Why a question in the shell.** Only a trusted client can draw an
  overlay and take the keyboard for it. The compositor decides, the shell
  only carries the question and the answer over its control connection,
  and the public control socket cannot answer.
- **What the question guards against:** a program of the user reading
  the screen silently or in the background. With the question, a capture
  the user did not start becomes visible at the moment it begins, cannot
  be confirmed by accident, is shown for as long as it lasts, and can be
  stopped.

**Consequences.**

- **It does not prove which program asks.** The name shown is the file
  name of the program's executable (not the kernel's short process name,
  which is cut to fifteen characters and which a process can set
  itself). It is still only a name: a program can be installed under any
  name. The question says that some program wants the screen now;
  whether it is the one the user just started is the user's judgement.
- **It is all or nothing.** An allowed program can take pictures of
  everything on every monitor, other applications included, until it
  stops. There is no choice of one window or one monitor, and no
  permission that is remembered. *(Through the portal a monitor is chosen
  since ADR-0066; the compositor's permission itself still covers every
  monitor.)*
- **Through the portal the question names the portal.** For screen
  sharing from a browser or a sandboxed application the program that
  asks the compositor is the portal back end, not the application that
  started the sharing. The portal's own dialogs, if it shows any, are not
  part of Boswas.
- **It is not a boundary against a program that already runs unsandboxed
  as the user** and can act in other ways (ADR-0028 says the same of the
  lock policy). It closes the direct, silent way to the pixels.
- **`unsafe`:** the copy into the program's buffer is the one `unsafe`
  block; the file joins the audited list (ADR-0032).
- The image gains `xdg-desktop-portal-wlr`, and the public control socket
  gains `capture`.
- **Not verified yet:** screen sharing and screenshots through the
  portal (no portal ran in the build environment); capture of a rotated
  monitor beyond the unit test of its
  region arithmetic; capture on real hardware; what the question shows
  for the portal back end. Verified: end-to-end tests with a real
  screenshot tool (`grim`) on the headless back end: no picture without
  a shell to ask, a picture of the output's size after "allow", a
  region, no picture and no second question after "don't allow", and
  nothing while the session is locked. They are skipped where `grim` is
  not installed.

**Revisit when** users need to share one window or one monitor (then: a
chooser, in the shell; *one monitor since ADR-0066*), when the name in the question must be something a
program cannot choose (the executable's path, or a sandbox's
application ID), or when the first test with a real portal shows what
the back end needs.

## ADR-0038 The boot screen follows Boswas UI: the mark and a ring of dots, text in Inter

Changes what ADR-0029's boot screen shows. The programs, the unlock
path, the sandbox and the failure behaviour of ADR-0029 are unchanged.

*Changed by ADR-0050:* the mark and the text are drawn at run time from
embedded vector outlines instead of a bitmap of the mark and glyph
atlases; the ring of dots became a progress ring close under the mark; the
background has a soft bloom; the mark assembles itself at the start, the
prompt glides in and out, and the screen fades at the end; shutdown and
restart show the mark; the logical pixel follows the shorter side. The
unlock screen's content, Inter and its build dependency, the damage rule
and `boswas.splash=static` stay.

**Decision.**

- **Boot:** a solid `neutral.950` background, the Boswas mark in its own
  gold and silver, and under it a ring of five white dots that chase each
  other round. No wordmark and no name. A message from the boot scripts
  is one line under the ring; a reported progress is a percentage on that
  line. *(Changed by ADR-0050: a progress ring under the mark, which
  also fills with a reported percentage, on a background with a bloom.)*
- **Disk unlock:** the mark stays. Under it "Unlock your disk", the name
  of the disk, and a text box with the outline and the accent line of a
  focused Boswas UI control: one dot per character (24 at most, so a long
  passphrase does not show its length), a blinking caret, and a hint
  that turns into "Caps Lock is on". A rejected passphrase is reported in
  the danger colour and the box shakes for 0.4 seconds.
- **Shutdown and restart:** the ring and one line, "Shutting down" or
  "Restarting". No mark. *(Changed by ADR-0050: the mark is shown too.)*
- **Typeface: Inter, as a glyph atlas made at build time.** `build.rs`
  rasterises the printable ASCII glyphs of Inter Regular and Inter
  SemiBold from the Debian package `fonts-inter`, which becomes a build
  dependency, and embeds the bitmaps. No font file is installed by the
  package or copied into the initramfs, and nothing is parsed at boot,
  as before. The Debian package build fails without Inter. A plain
  `cargo build` on a machine without it warns and uses Orbitron from the
  repository, so the crate still builds and its tests pass. *(Changed by
  ADR-0050: the glyphs' outlines, advances and kerning are embedded and
  rasterised at the exact size at run time.)*
- **Scale rule:** one logical pixel is one display pixel up to 1080
  lines and grows with the height above that, to 3.2 at most. A display
  with fewer than 600 lines, or narrower than 480 pixels, gets a smaller
  unit so that the layout fits. *(Changed by ADR-0050: it grows with the
  shorter side, so a 1080x1920 portrait display has 1.0, not 1.78.)*
- **Damage:** an animation frame repaints only the ring, a blink only
  the caret, a keystroke or a frame of the shake only the text box, and
  rendering a frame allocates no memory.
- **`boswas.splash=static`** on the kernel command line keeps the screen
  without motion: the dots stand still, the caret does not blink, the
  box does not shake.

**Why.**

- The boot screen is the first Boswas surface a user sees and the last
  one before the login screen. With the desktop on Boswas UI v3
  (ADR-0033), the first version's wordmark, progress arc and Orbitron
  text were a different design.
- Embedding glyph bitmaps keeps ADR-0029's property that the process
  holding the disk passphrase parses nothing at boot. The two font files
  would also add 1.23 MB to the initramfs; the atlases add about 0.2 MB.
- The scale rule gives the unlock box the size a text box has on the
  desktop (320 by 36 pixels) on panels up to 1080 lines, and the same
  proportions on larger ones (640 by 72 at 3840x2160).

**Consequences.**

- `boswas-bootsplash` has a new build dependency, `fonts-inter`, and
  embeds glyph bitmaps of a font under the SIL Open Font License 1.1.
  `debian/copyright` carries the notice and the licence.
- Text is still ASCII and English; other characters are drawn as `?`.
- A build without Inter looks different from the packaged one.
  `assets::TYPEFACE` says which typeface a build has.
- 124 tests where ADR-0029 had 107, the frame-cost test among them.
- **Not verified yet:** as in ADR-0029, nothing on a real display. The
  frames were reviewed as still pictures at five sizes; nobody has
  watched the ring turn, the caret blink or the box shake on a panel.
  Caps Lock detection has run on a pseudo-terminal only. No real LUKS
  boot.

**Revisit when** the boot test or hardware shows the scale rule wrong for
a class of panels, or when localised boot text is required (then: more
glyphs in the atlas, or a font in the initramfs after all).

## ADR-0039 boswas_fluent: one Qt toolkit for Boswas applications, installed by boswas-branding

**Decision.**

- **One library for the Qt applications.** `boswas_fluent`
  (`desktop/ui/qt`) is a PySide6 (Qt 6 Widgets) library that gives an
  application the Boswas UI look from the design tokens (ADR-0033): a
  theme and a generated style sheet for the standard Qt widgets on top of
  Qt's Fusion style, and its own widgets where Qt has none (navigation
  view, settings cards and expanders, command bar, info bars, content
  dialogs, flyouts, toggle switches), the keyboard focus ring, the Boswas
  Prism icons and Inter.
- **It follows the desktop.** The scheme and the reduced-motion setting
  come from the `[appearance]` table the compositor reads; the two user
  files are watched, and a change re-styles every open window.
- **Rules it makes checkable.** No colour, radius, font size or duration
  outside the theme (the library's tests fail if one of its modules
  contains a colour value). Text from outside is plain text. Nothing
  blocks the GUI thread. Applications refuse to run as root and start
  other programs with argument lists only. `desktop/ui/qt/README.md` is
  the reference for application authors.
- **Where it is installed.** `boswas-branding` installs it as
  `/usr/lib/boswas/python/boswas_fluent`, the private module directory
  the Boswas programs already put on their path (ADR-0010), and depends
  on the PySide6 modules it uses: QtCore, QtGui, QtWidgets, QtSvg,
  QtDBus and QtNetwork.
- **First users.** Control Center and the Compatibility Manager drop
  their own style sheets and use it.

**Why.**

- Two applications had two style sheets, and each further Qt application
  would have brought another. One library with the tokens behind it is
  the idea of ADR-0031 applied to Qt: the look is data and is tested
  once.
- KDE's Breeze style with a colour scheme gives KDE applications the
  Boswas colours, not the Boswas geometry or controls.
- `boswas-branding` already installs what the toolkit reads at run time,
  the token file and the icon packs, so the library and its data arrive
  and are updated together.

**Consequences.**

- `boswas-branding` is no longer a pure data package: it depends on
  PySide6, and `boswas-compat-manager` now depends on it.
- The library reads the installed token file at run time, unlike the
  Rust programs: a token change reaches the Qt applications with an
  update of `boswas-branding` alone.
- **Not implemented:** real mica and acrylic (windows and popups are
  filled with the material tints, opaque: blurring is the compositor's
  job and Qt cannot ask for it) *(changed by ADR-0057: windows and popups
  show a blurred, tinted copy of the desktop background, Boswas glass;
  still not a live blur, which the compositor offers since ADR-0063 and
  the toolkit does not ask for yet)*; shadows of menus, combo box popups and
  tooltips; animated state changes of standard widgets; the urgency and
  the action buttons of a notification sent through `fluent.notify`. The
  README lists the rest. *(Changed by ADR-0073: `boswas_fluent.notifications`
  sends urgency and actions with the specification's types;
  `fluent.notify` itself still takes neither.)*
- KDE applications (Dolphin, Konsole and the others) do not use it. They
  keep the Breeze style with the Prism colour scheme, so two looks were on
  the desktop until the system applications moved to the toolkit as well
  (ADR-0040).
- Window frames are the compositor's; the toolkit draws none.
- **Not verified yet:** on a real session. Its tests run on Qt's
  offscreen platform; the widget tests skip themselves where PySide6 is
  not installed, which is the case in the package build of
  `boswas-branding` (PySide6 is not a build dependency).

**Revisit when** a Boswas application needs a toolkit other than Qt
Widgets, or when the compositor can give a client a blurred backdrop.

## ADR-0040 The system applications are Boswas programs on boswas_fluent, in one package (boswas-apps)

Replaces the part of ADR-0026 that kept KDE's applications as the
system applications.

**Decision.**

- **Boswas writes the system applications itself.** They are PySide6
  programs on the toolkit `boswas_fluent` (ADR-0039), in the package
  `boswas-apps`. The image installs them in place of the KDE
  applications, which leave the package list; KDE applications still run
  if someone installs them.

  | Application | Program | Takes the place of |
  |-------------|---------|--------------------|
  | Files | `boswas-files` | Dolphin |
  | Terminal | `boswas-terminal` | Konsole |
  | Text Editor | `boswas-text-editor` | KWrite |
  | Calculator | `boswas-calculator` | KCalc |
  | Photos | `boswas-photos` | Gwenview |
  | Document Viewer | `boswas-document-viewer` | Okular, for PDF |
  | Archive Manager | `boswas-archive-manager` | Ark |
  | Media Player | `boswas-media-player` | nothing: the image had no player |
  | Camera | `boswas-camera` | nothing: the image had no camera application |
  | Clock | `boswas-clock` | nothing |
  | Calendar | `boswas-calendar` | nothing (the KDE PIM suite was never in the image) |
  | Task Manager | `boswas-task-manager` | plasma-systemmonitor, which left with Plasma |
  | Reminders | `boswas-reminders` | a session service without a window: it shows alarms, timers and calendar reminders as notifications while Clock and Calendar are closed |
- **One package, one module directory.** Each application is a
  sub-package of `boswas_apps` in the private module directory
  `/usr/lib/boswas/python` (ADR-0010), with a launcher
  `/usr/bin/boswas-<name>` that runs Python isolated (`python3 -IB`), a
  desktop entry `com.boswas.<Name>.desktop` whose name is also the
  window's application ID, a manual page and its own test suite. At run
  time the applications share nothing but the toolkit.
- **The same rules for all of them:**
  - **As the user.** Every application refuses to start as root.
  - **No shell.** Other programs are started with an argument list. The
    terminal starts the login shell, or the command after `-e`, directly
    on a pseudo-terminal.
  - **What comes from outside is hostile.** File names, file contents and
    what a program prints are parsed by bounds-checked code with size
    caps, and nothing is evaluated or unpickled. Photos reads EXIF and
    the Media Player reads tags with parsers of their own. The Text
    Editor refuses files that are not text, asks above 32 MB and refuses
    above 512 MB. Photos shows pictures above 48 megapixels from a
    reduced copy.
  - **Opening is not running.** Files starts a program, an executable
    script or a desktop entry only after a question. The Document Viewer
    shows the address of a web link and opens it only on request.
  - **Extraction cannot leave its folder.** The Archive Manager walks
    paths from a descriptor of the destination without following
    symbolic links, refuses `..`, makes absolute paths relative, creates
    symbolic links last, skips devices, drops set-user-ID bits, and stops
    at a size, ratio and count that would mean a decompression bomb.
  - **Deleting goes to the Trash.** Files and Photos move files to the
    freedesktop.org Trash and can undo that. Deleting for good is a
    separate key and asks first.
  - **Saving replaces atomically:** a temporary file in the same folder,
    then a rename (Text Editor, Photos, Archive Manager).
  - **Nothing blocks the window.** Long work runs on worker threads with
    progress and a way to cancel.
  - **No network of their own,** except where it is the function: the
    Media Player plays http and https addresses the user gives it. The
    Calculator has no currency converter for that reason.
  - **Python's standard library and PySide6 only.** The terminal's
    emulator, the EXIF reader and the tag readers are part of the
    applications. For 7z and RAR archives the Archive Manager runs `7z`
    where it is installed.
- **Desktop defaults.** Ctrl+Alt+T, Super+E and Ctrl+Shift+Esc start the
  Boswas terminal, file manager and task manager; the taskbar and Start
  of a new user pin the Boswas applications *(changed by ADR-0053: the
  taskbar pins Files, Firefox ESR and the Software Center, as Windows
  does; Start begins with Firefox ESR, Files, the Software Center and
  Settings)*; a desktop entry that asks for a terminal runs in
  `boswas-terminal`, which the package also registers as Debian's
  `x-terminal-emulator`. Files answers
  `org.freedesktop.FileManager1`, so other programs can show a file in
  it. The reminders service starts with the Boswas session through an
  XDG autostart entry.

**Why.**

- **One look and one behaviour.** KDE's applications keep the Breeze
  widgets with the Prism colours (ADR-0039): next to the shell they are
  a second design. The Boswas applications take the Fluent layout,
  light and dark, and reduced motion from the toolkit, and follow their
  Windows 11 counterparts in layout and shortcuts, which is the target
  of ADR-0033.
- **Rules that can be read and tested.** "Never as root, never through a
  shell, never trust a file" is a property of code Boswas owns and tests,
  application by application.
- **One stack.** Control Center and the Compatibility Manager are PySide6
  programs already (ADR-0021); the applications add no second toolkit and
  no new language.
- **One package** keeps the applications on one version of the toolkit
  and one release step.

**Alternatives.** Keeping KDE's applications, as the first version of
the native desktop did. They are mature and more complete, and Debian's
security team covers them. That was given up for the single look and the
single set of rules.

**Consequences.**

- **Boswas maintains them.** A terminal emulator, a file manager, an
  archive reader and parsers for EXIF and media tags are now Boswas
  code. Debian's security support covers Qt, PySide6 and FFmpeg beneath
  them, not this code.
- **One program runs in the background.** `boswas-reminders` stays in
  the session so that an alarm rings and a reminder shows while Clock and
  Calendar are closed. No other application keeps running after its
  window closes. *(Since ADR-0051 a systemd user timer also starts
  Weather's update for the lock screen every half hour; it ends after
  each run.)*
- **They do less than what they replace.** Left out on purpose, by
  application:
  - Terminal: sixel graphics, the kitty keyboard protocol,
    an audible bell, screen-reader access to the text, shaping across
    cells (Indic clusters are drawn cell by cell). *(Split panes were on
    this list until ADR-0102.)*
  - Files: thumbnails for videos and PDFs, password-protected ZIP
    archives, view settings per folder (layout and sort order are the
    same everywhere).
  - Text Editor: spell checking. Saving by rename
    leaves other hard links to a file with the old content. *(Syntax
    highlighting was on this list until ADR-0102.)*
  - Calculator: graphing, currency conversion; memory and history do not
    outlive the window.
  - Photos: XMP and IPTC data are lost when a picture is saved (the
    window says so); an edited picture above 48 megapixels is saved
    reduced; AVIF, HEIF and JPEG XL need `kimageformat6-plugins`.
  - Document Viewer: PDF only; no selection across pages. *(Since
    ADR-0067 it hands Word, Excel, PowerPoint and OpenDocument files to
    `libreoffice --view`. "No annotations (Qt PDF cannot write)" was on
    this list until ADR-0103.)*
  - Archive Manager: no encrypted archives are created, nothing is
    renamed inside an archive; 7z and RAR need the `7zip` package.
  - Media Player: no tags for Matroska, AVI, WMA and AIFF files; the mini
    player does not stay on top.
  - Calendar: a calendar kept on this computer only, with iCalendar
    import and export; no accounts and no synchronisation; no printing.
    Events of a hidden calendar do not remind.
  - Clock: no choice of alarm sound.
  - Task Manager: no network column per process, no way to disconnect
    another user's session.
- **What can be played or shown follows Qt:** media through Qt
  Multimedia's FFmpeg back end, PDF through Qt PDF, pictures through Qt's
  image plugins.
- **Printing means a PDF file for now.** The applications print through
  Qt's print dialog, and the image has no print service (the manifest
  does not select CUPS). *(Changed by ADR-0067: CUPS with driverless
  printing, drivers and discovery is on the image, and the print dialogs
  list its printers.)*
- **Not verified yet:** none of them has run on the Boswas desktop. The
  build environment runs as root, which the applications refuse, so they
  were exercised through their tests on Qt's offscreen platform and not
  through their launchers. The Camera has run against a stand-in camera
  only. No printer, no real removable drive with udisks and polkit,
  no PDF from outside the tests, no audible sound. `verification.md` has
  the list per application.

**Revisit when** an application needs more than Qt Widgets can give, when
maintaining one of them costs more than it returns (then: the Debian
application again, with the two looks), or when a format the business
needs is beyond Qt (office documents, for example, which no application
here opens). *(Office documents: LibreOffice is on the image since
ADR-0067, and Thunderbird for mail.)*

## ADR-0041 Settings are native sections of Control Center, on two backends

Replaces ADR-0026's "native settings pages are planned work".

**Decision.**

- **Sections instead of KDE modules.** The pages of Control Center no
  longer show tiles that start Plasma's settings modules. Each area holds
  its settings in the window itself, as sections with rows that apply at
  once. No page depends on a program of another desktop: every KDE helper
  is gone from the code (a safety test fails if one is named), and
  applications are started with `gio launch`.
- **The section contract.** A section is a `QWidget` subclass with four
  class attributes (`page`, `title`, `order`, `keywords`) and two methods:
  `activate()` when its page becomes visible and `deactivate()` when it
  is hidden. Building it does no input or output. The registry
  (`ui/settings/__init__.py`) imports a fixed list of modules; a module
  that fails to import or a class that breaks the contract is left out
  with a log line, a section that fails becomes a message on its page,
  and a page with nothing on it is hidden. The sidebar search finds
  sections by title and keyword, and `--page` with `--section` opens one
  directly, which the shell's quick settings use. *(Changed by ADR-0049:
  the window is laid out in categories like Windows 11's Settings, search
  lists its results in the content area, and the keys of earlier versions
  lead to where their sections moved.)*
- **Backend one: the service bridge** (ADR-0035), for Wi-Fi and other
  connections, Bluetooth, sound, battery, power mode and brightness. One
  `boswas-services-bridge` runs per window, from the first page that
  needs it until the window closes. Quick settings and Settings therefore
  show the same state. A switch shows the requested value until the
  service confirms it and goes back with a message when it does not.
- **Backend two: the compositor's configuration,** for monitors, night
  light, mouse, touchpad, keyboard, colour mode, background, motion, the
  lock timeout and the screen-off timeout. Settings writes the user's
  layer (`~/.config/boswas/compositor.toml`, and the colour mode and
  background to `appearance.toml`), then sends `reload-config` to the
  public control socket and reads the monitors with `outputs`
  (ADR-0036). A display change that could leave the user without a
  picture asks "Keep these display settings?" and reverts after fifteen
  seconds. With no desktop running the settings are saved and apply at
  the next sign-in.
- **The rest uses the system's own interfaces:** `timedatectl` and
  `localectl` in fixed forms for date, time, region and language (for a
  change that needs administrator rights systemd's services ask polkit,
  and the shell's agent shows the question); `mimeapps.list` for default
  applications; `~/.config/autostart` for start-up applications.
- **User accounts go through AccountsService.** The Users page asks the
  service with `busctl` and validated arguments for everything that is
  not a secret; polkit decides, and the shell's agent asks. A person's
  own password is changed by `passwd` on a pseudo-terminal, so the
  system's password rules apply. Another user's password, or a new
  user's, is turned into a SHA-512 crypt hash in Control Center and given
  to the service over D-Bus. No password and no hash is ever part of a
  command line, and nothing typed is kept or logged. The account that is
  signed in and the last administrator cannot be removed, and the last
  administrator cannot be made a standard user. Without AccountsService
  the page lists the accounts of `/etc/passwd` read-only, and only the
  own password can be changed.
- **One audited file writer.** `userfiles.py` stays the only module of
  Control Center that writes or deletes files (a safety test enforces
  it). Its `write_config` accepts a short allow-list of names
  (`boswas/compositor.toml`, its backup, `boswas/appearance.toml`,
  `mimeapps.list`, `autostart/<id>.desktop`), replaces the file
  atomically with mode 0600, and writes nothing through a symbolic link.
  *(ADR-0049 adds the cache items, the Trash, downloads moved into it and
  the user's fonts.)*
- **What stays the administrator's.** Settings never writes `[policy]`,
  `[shell]`, `[input_method]` or `[lock] command`; the compositor would
  ignore them in a user's file anyway (ADR-0028). The lock timeout it
  offers ends at the policy's maximum, and the page says that the
  organisation set the limit.
- **A damaged file is ignored alone.** The compositor now checks each
  configuration file on its own: a file with an unknown key or a value of
  the wrong kind is reported and ignored as a whole, and what the other
  files say stays in use. Before, such a file in the user's directory
  made the compositor fall back to its built-in settings for everything,
  which also dropped an administrator's stricter lock policy.

**Why.**

- The Plasma modules left with Plasma (ADR-0026), and their tiles were
  dead.
- The shell already had backends for the network, Bluetooth, sound and
  power (ADR-0035). A second implementation in Python would have had to
  repeat the handling of secrets and of what the daemons send, and the
  two could have disagreed about the state.
- Display and input settings have one home, the compositor's layered
  file (ADR-0036). Writing the user's layer and asking for a reload
  needs no new protocol and no new privilege: the reload re-reads files
  the user controls anyway, and the policy layer is out of reach.
- One writer keeps the answer to "which files can this program change?"
  short enough to review.

**Consequences.**

- **Settings rebuilds the user's file.** Every documented key the user
  had is kept; comments and anything the compositor does not know are
  not. When something cannot be kept, the previous file is copied to
  `compositor.toml.bak` first and the user is told.
- **Passwords set for others bypass PAM.** They are SHA-512 crypt (5000
  rounds), not the yescrypt that Debian 13 uses by default, because the
  hash is made in Control Center. Because PAM does not see them, the
  dialog reads the device's `pwquality` settings and applies their
  minimum length and number of character classes itself (12 characters
  and two classes with the security baseline) and refuses the user name;
  the other `pam_pwquality` checks are not made on this path. A person's
  own password goes through `passwd` and PAM and gets the system's
  scheme and rules.
- **Left out:** editing a proxy (shown read-only), managing VPN
  connections (status only), a test sound, an automatic suspend time (the
  compositor has no key for it), identifying monitors, a pointer theme,
  drawing tablets, more than four keyboard layouts (the limit of XKB),
  locking an account. *(Changed by ADR-0049: VPN connections are managed
  on Network & internet > VPN, except one that asks for a secret when it
  connects.)*
- `boswas-control-center` no longer depends on `kde-cli-tools` and
  `libkf6kcmutils-bin`; it depends on `libglib2.0-bin`, `systemd`,
  `passwd`, `tzdata`, `xkb-data` and the QtNetwork and QtDBus modules
  instead, and recommends `accountsservice`.
- **Not verified yet:** every section that talks to a system service ran
  against stand-ins; the real bridge reported "not available" in the
  build environment, which has no NetworkManager, BlueZ, sound server or
  polkit. The display and input sections have three opt-in tests against
  the real compositor on its headless back end, which has one output and
  ignores a scale change on reload: arranging several monitors is tested
  against a model only. The Users page has seen no AccountsService, no
  polkit and no PAM: the shape of `busctl`'s replies, the conversation
  with `passwd` (a PAM module that opens the terminal itself would not be
  answered) and signing in with an account it created are all untried.

**Revisit when** the first run on a real system shows that the
conversation with `passwd` or AccountsService differs, when passwords set
for others must use the system's hashing scheme, when an administrator
must lock a setting that is not policy today, or when settings have to
follow a user between devices.

## ADR-0042 Nothing is built for KDE programs that are not shipped; the presets are native only

Follows ADR-0026 (Plasma, KWin and SDDM left the image) and ADR-0040
(KDE's applications left it). Until now the tree still generated,
installed and tested data and code for four of those programs.

**Decision.**

- **Removed: Plasma.** The ten Global Themes of the presets
  (`desktop/presets/look-and-feel/`, installed under
  `/usr/share/plasma/look-and-feel`), their panel layout scripts and
  previews, and the JPEG preview that made `netpbm` a build dependency of
  `boswas-branding`. In `boswas-preset`: the Plasma branch
  (`plasma-apply-lookandfeel`, `plasma-apply-wallpaperimage`, the
  `kscreenlockerrc` entry), the `--layout` option, the test of
  `XDG_CURRENT_DESKTOP` that chose between two ways of applying, and the
  fallback of `current` to an active Global Theme. In `presets.json`
  (now schema 2): `icon_theme`, `plasma_style` and `panel`; the one thing
  the preview picture needed of `panel` is now `preview`. In Control
  Center: the "Also apply the panel layout" box and the reset that
  applied Horizon with its panels.
- **Removed: Konsole.** The colour schemes and profiles of the ten
  presets and of Prism (`/usr/share/konsole`), the default profile
  (`konsolerc`), the step of `boswas-preset` that switched it, and the
  `terminal` palettes of `presets.json`. The terminal palette of Prism
  stays as a table in `desktop/ui/tools/build_kde_colors.py`, because
  Boswas Terminal draws with it and its tests compare the two.
- **Removed: System Settings and Dolphin.** `kcm-about-distrorc`, the
  file of the About module of Plasma's System Settings, and the service
  menu the Compatibility Manager installed for Dolphin
  (`/usr/share/kio/servicemenus`).
- **`boswas-preset` starts no program.** It ran KDE's `kwriteconfig6` to
  record the applied preset (`[Preset] Current` in `~/.config/boswasrc`).
  It now edits that file itself and keeps every other group and key, so
  `boswas-branding` no longer depends on `libkf6config-bin`. Files
  written by earlier versions have the same format and are read as
  before.
- **One careful way to write the user's files.** `appearance.toml`,
  `kdeglobals` and `boswasrc` are written the same way: the new content
  of all three is prepared before the first is written; each is replaced
  atomically (a new file with mode 0600 and an unpredictable name in the
  same directory, synced, renamed); a target that is a symbolic link or
  not a regular file is refused, and so is a link in the place of
  `~/.config/boswas`. This is what Control Center's `userfiles.py` does
  for the same directory (ADR-0041).
- **What stays, for KDE applications a user installs.** They run as
  ordinary clients, so three things remain: the `.colors` schemes in
  `/usr/share/color-schemes` (the ten presets and the two Prism
  schemes); the default `kdeglobals` in `/usr/share/boswas/kde-settings`
  (Prism colours, the Boswas Prism icons, and the Breeze widget style
  where the user has that style installed: the image no longer brings
  `kde-style-breeze`, ADR-0043), which `boswas-session` appends to
  `XDG_CONFIG_DIRS`; and the step of `boswas-preset` that merges a
  preset's colours into the user's `kdeglobals`. The icons of the pack
  that are named after KDE applications stay as well. *(The contrast
  themes of ADR-0068 add no `.colors` scheme: they are drawn by the shell,
  the compositor and the Boswas toolkit only.)*
- **Windows installers from Boswas Files.** In the place of the service
  menu the Compatibility Manager ships a desktop entry,
  `com.boswas.CompatibilityManager.Install.desktop`: hidden from the
  menu, declaring the four types of Windows programs and installer
  packages, running `boswas-compat-manager --install %f`. File managers
  offer it under "Open with". "Run with Boswas" (ADR-0021) stays what
  opens such a file, by two means. The file name of the new entry sorts
  after `boswas-winapp-install.desktop`, which is the order of
  `mimeinfo.cache` that `xdg-mime` and GLib fall back to. And the package
  ships `/usr/share/applications/boswas-mimeapps.list`, the defaults of
  the Boswas desktop for these four types, because Boswas Files orders
  the applications of a type by name and would otherwise open with the
  new entry. A user's own choice still comes first.

**Why.**

- **It was dead weight that looked alive.** More than seventy installed
  files and three test modules described a desktop nobody can start from
  the image. A reader of the tree could not tell which path a preset
  really takes.
- **A tool that runs another desktop's programs depends on them.** One
  key in one file kept a KDE Frameworks tool in the dependencies of the
  package every Boswas application needs.
- **The old writers were not careful.** They wrote to a temporary file
  with a fixed name, followed a symbolic link when reading, replaced a
  link by a file without saying so, and could stop after the first of
  the files had changed.
- **A second handler for a type is a risk to the default.** Nothing in
  the tree named a default application for Windows programs: the order
  of names decided. Adding an entry without fixing the default would
  have changed what a double click does in Boswas Files.

**Consequences.**

- `boswas-preset apply ID --layout` is a usage error now, and the JSON of
  `apply` has no `layout` field. `current` no longer reports a preset
  because of a `LookAndFeelPackage` left in a `kdeglobals`.
- The three user files get mode 0600 (they had the mode the umask gave).
  A user whose `kdeglobals`, `boswasrc` or `appearance.toml` is a
  symbolic link, as some dotfile managers make them, gets an error that
  names the file; earlier versions replaced the link by a file.
- A preset no longer changes anything in Konsole, and Konsole or Plasma
  installed by hand find no Boswas profile or Global Theme.
- `/usr/share/applications/boswas-mimeapps.list` belongs to
  `boswas-compat-manager`. Another default application of the Boswas
  desktop needs a line in that file, or the file moved to another package.
- **Left as they are:** the wallpaper directories keep their layout
  (`metadata.json`, `contents/images`, `contents/images_dark`), which
  Control Center reads. The lock screen art, the login background and
  `boswas-about-logo.svg` are still installed and nothing reads them. The
  preview pictures still sketch the panel as the Plasma image had it.
  (The live-session script's lines for `kcm-about-distrorc` were removed
  with ADR-0043.)
- **Not verified yet:** no preset was applied in a running Boswas
  session, and the entry was not tried from Boswas Files on a device.
  Which application is the default was checked in a scratch directory
  only: with `update-desktop-database` 0.27, `gio mime` (GLib 2.80) and
  `xdg-mime` 1.1.3, each with and without the list of defaults, and with
  the application index of Boswas Files in a test. The versions of
  Debian 13 on an image were not run.

**Revisit when** presets must recolour the shell (ADR-0031), a KDE
application becomes part of the image again, the Boswas desktop needs
defaults for more file types than these four, or users with linked
configuration files need presets to follow the link.

## ADR-0043 The pointer theme is Boswas's own (Boswas-Cursors); no KDE library is left on the image

Follows ADR-0031 (the icon pack) and ADR-0042. After those, two things on
screen and on the image still came from KDE: the pointer (`breeze_cursors`
from `breeze-cursor-theme`) and the widget style `kde-style-breeze`, kept
for KDE applications the image no longer has.

**Decision.**

- **Boswas-Cursors.** `desktop/cursors/` holds an XCursor theme drawn for
  Boswas OS: one family (a white arrow with a dark outline and a soft
  shadow), 28 drawings, every CSS cursor name the compositor asks for, the
  X11 and toolkit names as symbolic links, and a turning ring for `wait`
  and `progress` (24 frames of 40 ms). Like the icon pack it is generated:
  `tools/build_cursors.py` writes the SVG sources, which are committed and
  checked against the generator; `install.sh` renders them with
  `rsvg-convert` at the nominal sizes 24, 32, 48, 64 and 96 and writes the
  XCursor files with a writer of its own (`tools/xcursor.py`), so the build
  needs no `xcursorgen`. The colours are token references
  (`desktop/ui/tokens.json`).
- **Where it applies.** `boswas-branding` installs the theme in
  `/usr/share/icons/Boswas-Cursors`. It is the compositor's default
  (`[pointer] cursor_theme` in the shipped `compositor.toml` and
  `greeter.toml`) and the `XCURSOR_THEME` the session and the login screen
  export. For programs that load the theme called `default` instead (GTK
  and X11 clients), the package registers the theme as Debian's
  `x-cursor-theme` alternative with priority 150, above Adwaita (90) and
  Breeze (102); the alternative is removed with the package. The package
  also ships the directory of the alternative's link
  (`/usr/share/icons/default`), as Debian's cursor themes do, so the
  registration does not depend on one of them being installed. A user's
  choice in Settings (`cursor_theme`, `cursor_size`) is unchanged.
- **What left the image.** `breeze-cursor-theme` and `kde-style-breeze`
  are no longer in the package lists, and `boswas-desktop` no longer
  recommends the former. No package of the KDE Frameworks is installed by
  a Boswas list or dependency any more (`libkf6config-bin` went with
  ADR-0042). *(It stays so with the office suite of ADR-0067: LibreOffice
  comes with its GTK 3 integration, and the package stage checks that
  `libreoffice-kf6`, `-kf5` and `-qt6` are not in the list.)* `breeze-icon-theme` stays: it is data only, the fallback for
  icons of programs that are not Boswas's. *(Changed by ADR-0052: a
  program's own icon in `hicolor` comes first; Breeze gives the generic
  icons the pack does not draw and the icons of programs that install
  none.)*
- **Icons the applications asked for.** The Prism pack gained 36 symbolic
  icons (300 designs, 535 files), so every icon name that the system
  applications, Settings and the Compatibility Manager request is drawn in
  the pack and none falls back to Breeze. Boswas Photos and Boswas
  Document Viewer use their own names (`boswas-photos`,
  `boswas-document-viewer`) instead of the names of the KDE programs they
  replaced.
- **Settings' copy of the compositor's defaults** named Konsole and Dolphin
  as terminal and file manager. It names Boswas Terminal and Boswas Files
  now, and a test compares the copy with the file the compositor ships.

**Consequences.**

- The installed theme is about 9 MB; `wait` and `progress` are 2.9 MB each
  (24 frames at five sizes, uncompressed as XCursor files are).
- A KDE application a user installs draws with Qt's own style unless the
  user also installs a KDE style. The shipped `kdeglobals` still names
  Breeze, which takes effect where that style is present.
- Eight one-way resize names and the edge names link to the four double
  arrows; there are no one-way arrows.
- A change of `white`, `neutral.950` or the light accent in the tokens
  needs the sources regenerated; the install script and the tests refuse
  stale sources.

**Verified.** The theme's 82 tests (the sources match the generator; every
name resolves after installation; the files are read back by libXcursor
and match `xcursorgen` byte for byte; two installations are identical). The
packaged compositor, run headless as an unprivileged user from the built
packages, drew the arrow and the text cursor of this theme.

**Not verified.** The pointer on a hardware cursor plane, at a fractional
scale or on a HiDPI display; Xwayland, GTK and Qt clients picking the theme
up in a real session; the alternative on a Debian 13 image; twelve of the
32 legacy hash names, which are from memory (listed in the theme's README).

**Revisit when** a designer reviews the shapes, or a display scale shows
that more sizes are needed.

## ADR-0044 A boot always ends at a way to sign in

**Context.** On 2026-11-16 the image was started and stopped at a black
screen with a blinking text cursor. The packages were then installed in a
virtual machine (QEMU without hardware acceleration; an Ubuntu 24.04 root
file system with systemd 255, greetd 0.9.0 and libseat 0.8.0, because the
build environment cannot reach a Debian mirror) and booted until every
step from the boot loader to the desktop had been seen.

The cause on the live medium: the live-config component of the image wrote
greetd's automatic sign-in for the user in `LIVE_USERNAME`. Nothing set
that variable, so it held live-config's own default, `user`, while the
live user of the image is `boswas`. greetd refuses a session for a user
that does not exist, the unit failed five times in a few seconds, systemd
stopped starting it, and the first console had no login of any kind: the
greetd drop-in conflicts with `getty@tty1`.

The boots showed more ways to the same screen:

- logind activates a session only when polkit allows it. Without
  `polkitd` (it was a recommendation) libseat fell back to a mode in which
  an unprivileged compositor cannot open the graphics device.
- Without `/etc/fonts/fonts.conf` (package `fontconfig-config`, which
  nothing depended on) or without a font, the shell ended on its first
  line of text. The compositor started it again without a pause, for
  ever, behind a black screen.
- The text login that `boswas-greeter` fell back to started
  `boswas-session`, the desktop that had just failed.
- The fallback applied only to a compositor that failed within ten
  seconds; one that started and then had nothing to show never ended.
- The boot screen drew only its moving ring after the display's driver
  had replaced the firmware frame buffer, could not open a graphics device
  that appeared after it had entered its sandbox, and could be left
  running, holding the console, by a second start or a daemon that did
  not answer.

**Decision.** A boot ends at the login screen, or at a text login, never
at a console without one. Each layer has a way down to the next.

- **The live user.** `config/boswas/live-config.conf` sets
  `LIVE_USERNAME="boswas"`, the one place the name is written. The
  component reads `username=` and `noautologin` from the kernel command
  line as live-config's own components do (each component is a process of
  its own and parses them itself), and writes an automatic sign-in only
  when that user exists. Otherwise the login screen is shown.
- **Exit statuses of the compositor** are a contract with the login
  screen's start script: 0 the session ended as asked, 1 any other error,
  2 usage, 3 it could not start (no usable seat, no graphics device within
  the wait, or, for the login screen, no output), 4 the login screen kept
  failing (three starts in a row that each ended within 30 seconds). One
  line on standard error says what was wrong.
- **From the login screen to greetd's text login.** `boswas-greeter` runs
  `agreety` when the compositor ends with 3 or 4, or with any other
  failure within 30 seconds of its start; a compositor that fails later is
  started again by greetd. The text login starts
  `/usr/libexec/boswas/boswas-text-session`: a login shell with a note
  that says how to start the desktop (`boswas-session`) and where the log
  is. It does not start the desktop itself.
- **From greetd to getty.** The greetd drop-in names
  `OnFailure=boswas-login-fallback.service`. systemd triggers it at every
  failed attempt, so the unit waits until greetd is either running again
  or has failed for good, and only then starts `getty@tty1.service`.
  Naming getty directly in `OnFailure=` was tried first and failed in the
  virtual machine: getty was started and stopped with every restart of
  greetd until it ran into its own start limit.
- **What the login screen cannot start without is a dependency.**
  `boswas-desktop` depends on `polkitd`, `fontconfig-config`,
  `fonts-inter` and `libpam-systemd`. The first and the third were
  recommendations; the other two came with other packages by chance.
- **The shell and fonts.** The text engine looks in `/usr/share/fonts`,
  `/usr/local/share/fonts` and the user's font directories when
  fontconfig yields nothing. With no font at all the desktop shell and
  the login screen end with status 1 and one line that names the remedy.
  The lock screen stays, without text: ending it would leave a session
  that cannot be unlocked.
- **The shell under the compositor.** A shell that ends is started again
  at once; one that keeps ending within 30 seconds of its start is
  started after a pause that doubles from 2 seconds to a minute. A
  desktop session is never given up, because the user's applications are
  in it. The login screen is given up after three failed starts
  (status 4). The login screen's compositor starts no X server.
- **Seat and graphics device.** The compositor waits up to 4 seconds for
  the seat to be enabled before it opens a device, and up to 10 seconds
  for a graphics device that is not there yet. When the device in use
  goes away (the firmware frame buffer, replaced by the display's own
  driver) it takes the next one and the windows stay. libseat's messages
  are in the compositor's log. A login screen without an output for 5
  seconds ends with status 3; a desktop session waits for a monitor.
- **Software rendering.** On a device without a hardware renderer the
  compositor waits for the frame to be complete before it is shown.
  Before, a frame could be put on a firmware frame buffer half drawn and
  the missing parts were not drawn again.
- **End of the login screen.** The greeter says `quit` and closes its
  connection in one step; the compositor dropped the request with the
  connection and was stopped by greetd five seconds later. Requests sent
  before the close are carried out.
- **The session script** skips a profile file with a syntax error instead
  of ending with it.
- **Messages go to the journal.** The compositor writes to standard
  error, which greetd leaves on the terminal: its lines were visible on
  the console between the boot screen and the login screen, and were in no
  log afterwards. `boswas-greeter` and `boswas-session` start the
  compositor through `systemd-cat` (identifiers `boswas-greeter` and
  `boswas-session`) when the journal is there; the exit status stays the
  compositor's. The text session's note names both.
- **The boot screen** (`boswas-bootsplash`, follows ADR-0029 and
  ADR-0038):
  - It draws the whole picture again after it has set a mode on a display.
  - Its supervisor, which is outside the sandbox, opens graphics devices
    for the sandboxed worker and passes them over the socket pair between
    them: only character devices with the DRM or frame buffer major
    number, opened relative to a `/dev` descriptor held from the start.
    The worker's Landlock rules gain the console node and nothing else,
    so `/dev` with its disks stays closed to it.
  - One boot screen at a time: the supervisor holds
    `/run/boswas-bootsplash/lock`. A second start leaves a running one
    alone. `quit` terminates a daemon that does not answer within three
    seconds, and the hand-over unit no longer depends on a pid file.
  - It never puts a console back into text mode, and never takes a
    display back, once another program runs a graphical session there.
  - Raw keyboard mode is put back when the console is reset during boot,
    so Escape keeps working after the switch to the real root.
  - It stops drawing on a legacy frame buffer that has been replaced and
    moves to the DRM device.
  - The initramfs hook copies the DRM drivers itself, with the selection
    Debian's Plymouth hook makes (Debian's initramfs-tools has no
    `FRAMEBUFFER` option; `MODULES=dep` takes this machine's drivers
    only). The start unit lets the daemon wait up to eight seconds for a
    display that is not there yet.
  - Emergency and rescue mode end the boot screen before their shell
    starts (drop-ins for `emergency.service` and `rescue.service`; ADR-0006).
- **Boot loader.** On BIOS machines the live medium's menu loads GRUB's
  video modules and asks for a 1024x768 mode for the kernel when none is
  set; installed systems keep GRUB's mode (`GRUB_GFXPAYLOAD_LINUX=keep`).
  The boot screen then has a frame buffer before the display's driver is
  loaded.

**Why.** The failure that was reported had one cause, but the system had
no layer that could fail without taking the login with it. A managed
device that shows a cursor and nothing else cannot be repaired by the
person in front of it, and cannot be reached to find out why. A text
login is a poor desktop and a sufficient way in.

**Consequences.**

- `polkitd` and `fonts-inter` are installed wherever `boswas-desktop` is.
- An image built with a wrong live user name shows the login screen
  instead of the desktop. The image check fails the build when
  `LIVE_USERNAME` is not set in the installed settings file or the
  component does not read `username=`.
- With the DRM drivers and their firmware the initramfs is as large as
  one made for Plymouth. In the virtual machine, whose firmware package
  holds every vendor's files, it grew from 65 MB to 143 MB; the logo
  appeared after the same 11 seconds as before. *(Changed by ADR-0073: an
  installed system, for which the installer writes
  `GRAPHICS_DRIVERS=present` to `/etc/boswas/bootsplash.conf`, takes only
  the drivers of its own display controllers, 66 to 116 MB measured in a
  chroot of Debian 13; the live medium keeps every driver.)*
- The boot screen's last frame does not stay until the login screen
  draws: greetd switches to and clears the console first, so the display
  is an empty console for the moment the compositor needs to start.
- The boot screen refuses a 24-bit legacy frame buffer (it draws on the
  DRM device in that case), and a frame buffer device that a DRM driver
  emulates did not show what was drawn into it in the virtual machine.
- **Verified** by boots of the built packages in the virtual machine:
  the login screen and a sign-in to the desktop; an automatic sign-in;
  the text login when the automatic sign-in names a missing user, without
  polkit, with the shell missing, under `nomodeset` and when greetd
  fails; the login screen without the font configuration; a graphics
  driver that loads late, or replaces the firmware frame buffer before
  or under the running compositor; a complete desktop on the firmware
  frame buffer; the boot screen items above. `tests/static/` runs the
  live-config component and the greeter script with stand-ins.
- **Not verified:** Debian 13 itself (its initramfs-tools, its libseat
  and greetd versions, its package names), the ISO build and the live
  medium as built, the boot loader changes, real hardware, a login screen
  without any output, the boot screen's hand-over to a compositor other
  than through a stand-in, rescue mode, and a desktop shell that keeps
  failing on a booted system (tests only). *(Since ADR-0072 the image has
  been built from Debian 13 and booted in QEMU: its initramfs-tools with
  the boot screen and the DRM drivers (an initramfs of 142 MB), the live
  medium as built, the boot loader under Secure Boot, the boot screen's
  passphrase and recovery prompts on an encrypted disk, the login screen
  and the desktop with pixman. Still not: real hardware, a login screen
  without any output, rescue mode, the text-login fallbacks on the
  image.)*

**Revisit when** the image is built and booted on Debian 13, and when
hardware validation shows a path to a screen without a login that this
list does not cover.

## ADR-0045 Software rendering with pixman, frames paced to the display, and only what changed

Follows ADR-0026 (the compositor) and ADR-0044. Reported on 2026-11-21:
the desktop was laggy and not smooth.

**Context.** The compositor now reports, once a second per output, how
many frames it drew, what they cost and how much of the screen they drew
again (`BOSWAS_LOG=info,boswas_compositor::stats=debug`). Measured with
the real shell and a terminal, with input injected through the control
socket, on the build machine (4 processor cores, no GPU) and in the QEMU
virtual machine of ADR-0044:

- Without a hardware renderer, OpenGL ES ran in Mesa's software rasterizer
  (llvmpipe). Dragging a window cost about 17 ms of CPU per frame on the
  build machine and Task View about 50 ms; in the virtual machine a window
  drag ran at one or two frames per second. pixman, the 2D compositing
  library Smithay also renders with, did the same drag for about 1.4 ms
  per frame and Task View for about 6 ms. About 60% of llvmpipe's time
  went to shading pixels: the cost grows with every layer of every pixel
  drawn.
- Devices without a vertical blank (QEMU's standard VGA, virtio-gpu
  without 3D, simpledrm) report a page flip as done the moment it is
  queued. The compositor drew its next frame at once and sent frame
  callbacks, so a terminal redrawing ran it at 198 frames per second.
- The shell sent every surface whole on every redraw. Its wallpaper
  changes its hover state, not its look, when the pointer crosses
  between a window and the desktop; each crossing repainted and uploaded
  the full screen. Nothing it drew was declared opaque, so the compositor
  blended the wallpaper over a cleared background.
- Each redraw of a panel (every hover change in Start, quick settings and
  the notification centre) drew its shadow as up to 24 full-size rounded
  rectangles (73% of the shell's time with Start open) and magnified the
  blurred wallpaper for its material with bilinear filtering.

**Decision.**

- **pixman where OpenGL ES would run in software.** The `udev` backend
  asks EGL whether its device is a software one
  (`EGL_MESA_device_software`). Then, and when OpenGL ES cannot start at
  all, it draws with pixman into the device's dumb buffers through
  Smithay's `DrmCompositor`. A trial buffer is created, exported and
  mapped first; a device whose buffers cannot be mapped gets OpenGL ES
  after all. The log names the renderer ("drawing with ..."), and
  `BOSWAS_RENDERER=auto|gles|pixman` overrides the choice. With pixman
  there is no linux-dmabuf global (clients of a software-only system draw
  into shared memory) and no cursor plane.
- **Frames paced to the refresh rate.** A frame is taken as shown no
  sooner than one refresh after the last one; a page flip reported
  earlier is held back by a timer until then, and the output counts as
  busy meanwhile. On a display with a real vertical blank flips are a
  refresh apart anyway, so nothing changes there.
- **Only what changed.** The shell compares each drawing with the one it
  sent last, damages only the changed rectangle and does not commit a
  drawing that changed nothing. Smithay uploads only damaged rectangles
  of shared-memory buffers. *(Changed by ADR-0056: the shell draws again
  only the controls that changed, keeps its buffers and leaves the fades
  and slides of its panels to the compositor.)*
- **Opaque where opaque.** The shell declares a surface opaque when no
  pixel of it is transparent; title bars and window borders declare their
  opaque part. The damage tracker then neither draws behind them nor
  clears there, and OpenGL ES draws them without blending.
- **Drawn once.** Shadows are drawn once per size into a picture that is
  kept (48 MB at most) and composed; panels filled with a material are
  kept per backdrop in the same way. Both are placed on whole pixels with
  the fraction of a pixel inside the picture, so the result equals
  drawing directly to within rounding (tests compare them).
- **Frame statistics** on every backend, at debug level, as above.

**Why.** The lag had two sources that multiply: a renderer that is slow
for every pixel, and pixels drawn that did not need drawing. pixman is
what Weston and Smithay's own examples use without a GPU; for a desktop
of textured rectangles it is an order of magnitude cheaper than emulating
a GPU. Pacing is what a vertical blank would have done.

**Consequences.**

- With pixman, windows have square corners: the clip of ADR-0036 is an
  OpenGL ES shader. Shadows, the snap layouts, the window picker, Task
  View and the animations are drawn as before.
- Machines with a hardware renderer keep OpenGL ES, rounded corners,
  direct scan-out and the cursor plane; the shell, opaque-region and
  pacing changes apply there as well.
- A virtual machine with 3D acceleration (virgl, VMware or VirtualBox 3D)
  uses OpenGL ES on the host's GPU.
- **Verified:** the unit tests of the new code (pacing, renderer choice,
  statistics, opaque regions, changed rectangles, kept shadows and
  materials); the measurements above; boots of the virtual machine with
  the new compositor and shell on QEMU's standard VGA with both renderers
  (window drag: 57 frames per second at about 11 ms with pixman, one or
  two per second with OpenGL ES in software). The built package (390 Rust tests, lintian clean, package stage 100
  checks) booted in the virtual machine on standard VGA and on the
  firmware frame buffer (`vga=0x318`, simpledrm): the login screen and
  the session drew with pixman, and a keyboard sign-in opened the
  desktop.
- **Not verified:** real GPUs (where nothing but the shell, opaque-region
  and pacing changes applies), a hypervisor with 3D acceleration,
  VirtualBox's and VMware's virtual graphics with pixman, Debian 13.

**Revisit when** the clip can be done without OpenGL ES (a pixman mask),
or hardware validation shows frames that miss the refresh on a GPU.

## ADR-0046 Snipping Tool and Weather join the system applications

Follows ADR-0040 (the system applications) and ADR-0037 (screen capture
behind the user's consent).

**Decision.**

- **Two more programs in `boswas-apps`,** built like the others: a
  sub-package of `boswas_apps` on `boswas_fluent`, a launcher in
  `/usr/bin`, a desktop entry, a manual page and a test suite.
  `boswas-snipping-tool` (`com.boswas.SnippingTool`) and `boswas-weather`
  (`com.boswas.Weather`). Both are pinned to Start for new users; Start's
  first page holds them. *(Changed by ADR-0053: Start has no pages;
  Weather is in the first row of pins, the Snipping Tool in the second row
  of eight, and behind "Show all" where Start has six columns.)*
- **The Snipping Tool captures through the desktop, not around it.** A
  program cannot read the screen on Boswas OS (ADR-0037). The Snipping
  Tool hides its window, waits for the screen to be redrawn without it,
  and sends `{"cmd": "capture", "mode": "region"|"screen"}` to the
  compositor's control socket, which any local program may send: the
  shell's capture screen appears, the user drags an area or confirms the
  screen, and the shell saves the picture to `Pictures/Screenshots` and
  copies it to the clipboard, as with the Print key. The Snipping Tool
  learns of the result by watching that folder for a picture that appears
  after its request, and opens it in its editor. Nothing new is offered
  to programs: the user still chooses and confirms every capture, and a
  cancelled capture leaves no file. Its window comes back under the
  capture screen while it waits; because the capture screen holds the
  pointer and the keyboard, the first input that reaches that window
  means the capture screen has closed, and a snip that has not arrived
  2.5 seconds later counts as cancelled. (Whether the window is active is
  no signal: Qt reports it active from the moment it is shown.) A snip
  that arrives later still opens; after two minutes the tool stops
  waiting.
- **Weather data from Open-Meteo,** a public forecast service that needs
  no account or key: its geocoding API for the place search, its forecast
  API for current conditions, 24 hours and 10 days. Values are fetched in
  metric units and converted in the app, so the cache does not depend on
  the units chosen. Weather does not locate the device; the user adds
  places by name. What is sent, and when, is listed in
  `docs/security/privacy.md`.
- **Icons** of both, the weather conditions and details, and the drawing
  tools are drawn in the Prism pack (the Snipping Tool reuses the
  screenshot design).

**Why.** A screenshot tool with markup and a weather app are part of what
people expect from the desktop this one follows. The capture screen
already existed for the Print key; reusing it keeps one place where the
screen is captured and one consent rule. Open-Meteo is free for
non-commercial use without a key, so no secret has to be shipped or
managed.

**Consequences.**

- The Snipping Tool works only on the Boswas desktop (it needs the
  compositor's control socket); elsewhere it opens pictures for markup
  and says so. It cannot capture a single window (the capture screen
  offers an area or the whole screen).
- Weather contacts an outside service; a device without a network shows
  the last forecast it saved, marked with its time. Open-Meteo's terms
  ask for attribution, which the app shows; commercial use needs their
  paid plan. *(Since ADR-0051 it also does so without its window, every
  half hour during a session, for the lock screen: only for a place the
  user added, and only while the lock screen shows the weather.)*
- **Verified:** the suites of both applications (Snipping Tool 114
  tests, Weather 93) on Qt's offscreen platform, the icon tests, and the
  package build. The Snipping Tool against the real compositor and shell
  (headless back end, the tool run as an ordinary user over Wayland): a
  full-screen and a rectangle snip opened in the editor with the right
  size, the window was not in the picture, the capture screen kept the
  keyboard while the window was back under it, a pen stroke drawn with
  injected pointer motion, the question about unsaved changes, a snip
  confirmed after eight seconds, and a cancelled snip ending in "Snip
  cancelled" with the previous picture back.
- **Not verified:** Weather against the live Open-Meteo service (the
  build environment cannot reach it; the tests use answers written from
  its documentation); either application on Debian 13's PySide6 6.8 at
  run time, on a real display or at a fractional scale.

## ADR-0047 A drawn Boswas OS mark, and a new design for the Prism icons

Supersedes ADR-0008 for the mark and the wordmarks, and the tile design of
the Prism icons (ADR-0031, ADR-0033, ADR-0043). Asked for on 2026-11-22: a
new logo and an icon pack that takes its design and colours from Windows
11, drawn by Boswas.

**Decision.**

- **The mark** is drawn, not traced: `desktop/branding/tools/build_mark.py`
  writes it from geometry (standard library only, deterministic). A
  lowercase "b": a pill-shaped stem stands in front of a round bowl, cut
  clear of it by a gap and shading it, with a warm dot in the counter.
  Light comes from the top left; the colours are palette colours of the
  tokens (azure, sky, iris, sun). It reads from 512 px down to 16 px and in
  one colour, and it resembles no other system's logo (no panes, no grid,
  no ribbon, no letter on a tile). Five concepts were drawn and compared;
  the others read as an eye, a generic letter, a blob in one colour or
  "lD". The supplied raster originals stay in `desktop/branding/source/`
  as history; `trace_mark.py` and its potrace dependency are gone.
- **The file format of the mark is a contract:** a 256 x 256 view box,
  user-space linear and radial gradients, then filled paths only (no
  transforms, styles, strokes or text). The icon generator and the boot
  screen read it; the presets' wallpaper motif follows its geometry.
- **Wordmarks** in Inter SemiBold, outlined; the mark and the wordmark are
  set side by side, centred. Redrawn with them: the boot menu (GRUB, whose
  theme colours follow the tokens), the installer banner, the login and
  About logos, the hicolor `boswas-logo` and the dashboard favicon.
- **The icons keep their theme and file names** (`Boswas-Prism`,
  `Boswas-Prism-Light`, 583 files): many components name them, so the
  design behind the names is replaced instead of adding a third pack. The
  new design follows the principles of the Windows 11 icons with Boswas's
  own drawings: coloured icons are objects with their own silhouette (no
  tile), lit from the top with soft gradients, a highlight on top edges, a
  shade where parts overlap and a soft contact shadow underneath; symbolic
  icons are thin line icons (16 units on the 256 grid, round caps and
  joins). Nothing is copied from Microsoft: no logo, no product icon, no
  drawing (the browser is a generic globe, the Windows family a generic
  window). The Start button (`boswas-logo`) is the mark itself.
  *(Changed by ADR-0052: the objects fill 88 to 94 % of their square; the
  names of other programs are gone from both themes, which inherit
  `hicolor` first, so those programs show their own icons.)*
- The token file's `icon` section names the new colour roles (hues from
  light to deep, materials, light and shadow). The legacy navy pack keeps
  drawing the old mark from a kept copy and does not change.

**Why.** The traced mark had no vector original and the tiles made every
application icon the same shape. Objects with their own silhouettes are
recognised faster, and a mark drawn from geometry stays exact at every
size and can be changed by editing a generator rather than retracing.

**Consequences.**

- Every surface that shows the logo changes at once: boot screen, boot
  menu, installer, Start button, About, login, wallpapers, favicon.
- 324 designs in 583 files: 375 in Boswas-Prism (99 applications, 19
  places, 17 devices, 32 mimetypes, 48 status, 160 actions) and 208
  symbolic in Boswas-Prism-Light. *(Since ADR-0052: 318 designs in 555
  files, 347 in Boswas-Prism with 71 applications.)*
- Pale objects (folders, metal) are outlined to stay visible on white; at
  16 px some symbols remain hard to read (the charging battery's bolt).
- **Verified:** the icon tests (45), token tests, the branding tests (18),
  the toolkit, all application suites and Control Center with the new
  names; every icon drawn by Qt's SVG renderer and compared with librsvg;
  the boot screen built with the new mark and its frames looked at.
- **Not verified:** the new artwork in a real GRUB menu, installer or boot;
  the icons on Qt 6.8 or in a running session.

## ADR-0048 Every part of the desktop at the display's refresh rate

Follows ADR-0045 (frame pacing) and ADR-0036 (outputs). Reported on
2026-11-22: many parts of the OS did not use a fast refresh rate.

**Context.** On a 120, 144 or 165 Hz monitor:

- the compositor took the mode the monitor flags as preferred, which on
  almost every high-refresh monitor is its 60 Hz mode;
- the boot screen turned its ring at a fixed 30 frames a second;
- Qt Widgets animations (the toolkit's switches, selection pills,
  expanders, the navigation pane, dialogs; animations in Calculator,
  Camera and Photos) ran on Qt's fixed 16 ms animation timer, and the
  Terminal drew its output at most every 16 ms; PySide exposes neither
  Qt's animation driver nor its timer interval;
- variable refresh rate (adaptive sync) was not offered.

**Decision.**

- **The default mode** of a monitor is its native size (the size of its
  preferred mode) at the highest refresh rate it offers there. The rate is
  computed from the mode's timings, not taken from its label; interlaced
  modes and timings without a clock are never chosen. `[outputs.NAME]
  mode` still wins. If the driver refuses the chosen mode, the monitor's
  own preferred mode is used and the log says so. The `preferred` flag of
  wl_output and of the `outputs` JSON is now the compositor's default.
- **Variable refresh rate**, off by default, per output:
  `[outputs.NAME] adaptive_sync = true`, applied when an output is set
  up, on reload and after a VT switch, through Smithay's DRM compositor.
  The `outputs` JSON reports `adaptive_sync: {supported, enabled}`.
  pixman outputs (ADR-0045) do not offer it. Settings has a "Variable
  refresh rate" switch, enabled only where the monitor supports it; its
  refresh-rate list shows every rate at the chosen size and marks the
  default.
- **No 60 Hz assumption left in the compositor:** frame pacing, idle
  frame callbacks and presentation feedback use each output's interval;
  the nested backend takes the host monitor's rate; the headless backend
  has `--headless-refresh HZ` and a fixed schedule (for tests).
- **The boot screen** draws one frame per refresh of the mode it shows
  (from the CRTC mode's timings), at most 240 a second, 60 on a legacy
  frame buffer; missed frames are skipped. A frame costs about 2 µs at
  1080p. *(A frame of ADR-0050's progress ring costs about 10 µs.)*
- **The toolkit's `fluent.Animation`** replaces QVariantAnimation where
  the toolkit and the applications animate: the same interface subset,
  stepping once per refresh of the widget's screen (`QScreen.refreshRate`,
  read at every step), values from a monotonic clock, reduced motion
  honoured. `fluent.refresh_rate(widget)` gives the rate to other code;
  the Terminal draws its output once per refresh.
- **The shell** already drew its transitions on frame callbacks; a bug
  that made closing panels vanish without their fade (no frame was ever
  requested for a transition that started fully visible) is fixed.
  *(Changed by ADR-0056: the compositor fades and slides the shell's
  panels, through `wp_alpha_modifier` and the layer margin.)*

**Consequences.**

- A high-refresh monitor runs at its full rate without any setting.
- Qt's own animated `QProgressBar` (indeterminate) still steps at about
  60 Hz: Fusion animates it on Qt's timer.
- **Verified:** the desktop workspace's tests (399) with new tests for the
  mode choice (a 165 Hz monitor whose preferred mode is 60 Hz), the
  `adaptive_sync` key and JSON, pacing at 144 Hz, and an end-to-end client
  drawing on every frame callback: 60.0 frames a second on a 60 Hz output
  and 144.0 on a 144 Hz one. With the real shell on the headless backend
  at 144 Hz, Start opening drew 21 to 24 frames in its 200 ms (12 at
  60 Hz) and Task View 30 to 35. The boot screen (154 tests), the toolkit
  (10 new tests; 59, 143 and 239 steps a second at 60, 144 and 240 Hz),
  Control Center and every application suite.
- **Not verified:** a real high-refresh or adaptive-sync monitor (mode
  choice, the HDMI mode change adaptive sync may need, the fallback when
  a driver refuses the mode), the boot screen on a real DRM device, Qt on
  Wayland reporting the true rate.

## ADR-0049 Control Center as Boswas's Settings, like Windows 11

Follows ADR-0041 (settings as native sections) and ADR-0033 (the Fluent
design language). Requested on 2026-11-22: one Control Center that
manages the functions of the device the way Windows does, all of them.
The work had two phases: A, the structure of Windows 11's Settings and
the functions that the system's own tools provide; B, the functions of
the desktop itself (taskbar, Start, multitasking, notifications, the
accent colour, accessibility) in the compositor, the shell and the Qt
toolkit, with their settings.

**Context.** Control Center was one list of about twenty pages (Network,
Bluetooth, Sound, Power, Display, Devices, Personalization, Security,
System, Applications, Privacy, Users, Storage and the centres). Much of
what Windows 11's Settings offers had no place. The desktop had one
fixed accent colour, no settings for the taskbar, Start, snapping or
notifications, and no accessibility beyond motion, scaling and night
light.

**Decision.**

- **The structure of Windows 11's Settings.** The pane holds eleven
  categories: Home, System, Bluetooth & devices, Network & internet,
  Personalization, Apps, Accounts, Time & language, Accessibility,
  Privacy & security and Boswas Update. There is no Gaming category. A
  category lists its pages as cards; a card whose page has nothing to
  show on the device is hidden, and Install Boswas OS appears only in a
  live session. The title is the path ("System > Display"); a crumb, the
  back button or Alt+Left returns. The window opens at 1100 by 720
  pixels, and below 720 pixels of width the pane shows icons only.
  Search lists its results in the content area: categories, pages,
  sections and about forty single settings (`catalog.SETTINGS`); Enter
  opens the first. Home shows the device (a picture of its kind, its name
  with Rename, maker and model), the account, the network, the update
  state, dark mode and night light as switches, links to Display and
  Sound, the Bluetooth devices, the background and theme, and a storage
  bar, all from read-only sources.
- **Pages are cut as Windows cuts them.** Mouse, Touchpad and Keyboard
  are pages of their own; "Other connections" became Ethernet and
  Airplane mode; the pointer size is also under Accessibility > Mouse
  pointer; the animation switch is only on Accessibility > Visual
  effects.
- **Every deep link of earlier versions keeps working.** Every `--page`
  key still exists; `system`, `devices`, `network` and `personalization`
  are now category keys, and `--section` is also looked for where the
  section moved (`catalog.MOVED_SECTIONS`; `--page system --section
  date-time` opens Time & language > Date & time) or under its new name
  (`catalog.SECTION_ALIASES`: `other-connections` opens Ethernet). The
  keys are in `--help` and the manual page; a test checks that every key
  the shell passes to `--page` exists.
- **New functions on the system's own tools (phase A):**
  - System > About renames the device (`hostnamectl --static
    set-hostname NAME`, 1 to 63 letters, digits and hyphens) and copies
    the specifications; Storage has cleanup recommendations (the biggest
    items of `~/.cache`, ticked by the person; the Trash with its size and
    Empty; downloads not changed for 14, 30, 60 or 90 days, moved to the
    Trash); Troubleshoot has read-only checks of the internet connection
    (it says that it contacts `deb.debian.org`), sound, Bluetooth and the
    displays, each with a suggested fix and a link; Recovery restarts
    into the firmware settings or the boot menu where logind says it can,
    after a question. There is no reset.
  - Bluetooth & devices: Printers (the printers and default of CUPS, a
    test page with CUPS's own file, "Install printing support" through
    sysops `apt-install cups`), Cameras (with Open Camera), USB (no
    serial numbers).
  - Network & internet: VPN (connect, disconnect and remove by UUID,
    import of a WireGuard or OpenVPN file recognised by its content) and
    Advanced network settings (adapters on and off, data since the
    device started, the hardware address on request).
  - Personalization > Fonts: list, search, preview; install a `.ttf`,
    `.otf` or `.ttc` file checked by its header, at most 64 MB, into
    `~/.local/share/fonts`, then `fc-cache -f`; remove only fonts the user
    installed.
  - Apps > Installed apps (origin, version, size; search, filter, sort;
    removal the way the application was installed: sysops `apt-remove`,
    `flatpak uninstall --user`, the AppImage's files, the Compatibility
    Manager; packages of Boswas OS are not removable) and Optional
    features (a curated list of Debian packages, and Firefox's language
    packs for the locales generated on the device).
  - Accounts: Users, and Access work or school (the device-management
    page of before). Privacy & security: App permissions (the Flatpak
    permission store, with Revoke; the page says that native applications
    are not sandboxed), Diagnostics & feedback (no diagnostic data is
    collected), Lock screen, Activity history. Boswas Update: Update
    history (APT's history log and its rotated files) and Advanced
    options (read-only).
- **Each new program has fixed, validated forms** in `commands.py`:
  `hostnamectl`, `fc-list`, `fc-cache`, `lpstat`, `lp`, `dpkg-query` and
  `boswas-camera` join the allowlist; `nmcli` changes are made by one
  builder, by connection UUID or adapter name, never with a secret on the
  command line; `busctl` may ask logind its two read-only questions
  (`CanRebootToFirmwareSetup`, `CanRebootToBootLoaderMenu`); `systemctl`
  runs in four fixed forms; `flatpak permission-remove` takes validated
  names. `userfiles.py` stays the only writer and now also deletes cache
  items, empties the Trash, moves downloads into it and adds and removes
  the user's fonts, never through a symbolic link. The test that opening
  a page runs nothing privileged and changes nothing covers every page.
- **The desktop's new settings live in the compositor's layered
  configuration (phase B).** New keys: `[appearance] accent`,
  `transparency`; `[accessibility] text_scale`, `always_show_scrollbars`;
  `[color_filter] enabled`, `filter`, `shortcut`; `[magnifier] enabled`,
  `zoom`, `step`; `[keyboard] sticky_keys`, `sticky_keys_lock`,
  `filter_keys`, `slow_keys_ms`, `bounce_keys_ms`; `[taskbar] alignment`,
  `auto_hide`, `task_view`, `clock_seconds`, `badges`; `[start] layout`,
  `recently_added`, `most_used`, `folders`; `[multitasking]
  snap_windows`, `snap_layouts_on_maximize`, `snap_layouts_on_drag`,
  `taskbar_windows`, `alt_tab_windows`; `[notifications]
  do_not_disturb`, `do_not_disturb_scheduled`, `do_not_disturb_from`,
  `do_not_disturb_to`, `banners_off`, `toast_seconds`
  (`boswas-compositor(1)` and the contract have the values and defaults).
  The shipped defaults file has them all, so an administrator sets other
  defaults in `/etc/boswas/compositor.toml`. The compositor passes the
  shell's part on in the `config` event (at the start, in the reply to
  `subscribe`, and on every `reload-config`). Settings writes no new file:
  the accent goes to the user's `compositor.toml`, not to
  `appearance.toml`, which `boswas-preset` rewrites as a whole.
- **Switches for the session work like night light.** For do not
  disturb, the magnifier and the colour filter the key is what a session
  starts with; quick settings, the notification centre and the keys
  switch them for the session, until the key changes again.
- **The shell keeps two new files** in `~/.local/state/boswas/`:
  `notification-senders.json`, the applications that sent notifications
  (names, never content; Settings reads it to offer their banners and
  never writes it), and `apps-seen.json`, when each application was first
  seen, for "Recently added".
- **Taskbar:** centred or left (Start then opens at the left);
  automatically hidden, it reserves no room, leaves a 2 px sliver, comes
  back when the pointer reaches the bottom edge or while a flyout, menu or
  preview is open, and goes 400 ms after, without a slide animation; the
  Task View button, seconds in the clock, and badges with the number of
  an application's notifications. A right-click on the taskbar's
  background offers "Taskbar settings".
- **Start:** three layouts (more pins: four rows of pins and one of
  recommendations; default: three and three; more recommendations: two
  and four); recently added applications (the last 14 days) and the most
  used; folders next to the power button (Settings and Files start their
  programs; Documents, Downloads, Music, Pictures and Videos open with
  `xdg-open`). Start's search finds the new pages. *(Changed by ADR-0053:
  Start is one scrolling page, and the layouts are two rows of pins and
  two of recommendations, three and one, one and three. Changed by
  ADR-0054: the folders open with the shell's own opener, in Files.)*
- **Multitasking:** with snapping off, dragging to an edge and
  Super+Left/Right do nothing, and Super+Up/Down still maximise, restore
  and minimise; snap layouts from the maximise button; new, snap layouts
  at the top of the screen when a window is dragged to the middle of its
  top edge; the taskbar and Alt+Tab show the windows of the current
  desktop or of all.
- **Notifications:** do not disturb with a daily schedule; banners off
  per application (its notifications still reach the centre); a
  notification stays at least 5 seconds to 5 minutes; the do-not-disturb
  tile of quick settings stays; the notification centre's settings button
  opens Settings > System > Notifications.
- **Accent colour:** one of eight hues of the palette (iris, azure, sky,
  mint, sun, coral, orchid, slate), taken by the shell, the compositor's
  own surfaces and every Qt application. Each takes the shades of its hue
  that the default takes of iris, moved towards the text colour only as
  far as 4.5:1 for text on it needs, by the same rule in Rust
  (`boswas-ui`) and Python (`boswas_fluent`); contrast tests cover every
  accent in both schemes. With transparency off the shell's surfaces have
  opaque tints. *(Changed by ADR-0063: the shell's and the compositor's
  surfaces are Boswas glass, and a high-contrast preset turns it off as
  well.)*
- **Accessibility:**
  - **Text size** 100 to 225 %: the shell's text, the title bars (as far
    as their 32 px height allows, about 180 %), and in Qt applications the
    font, the type ramp and the style sheet. Nothing else grows.
  - **Always show scroll bars** in Qt applications.
  - **Colour filters:** greyscale, inverted, greyscale inverted, and
    corrections for deuteranopia, protanopia and tritanopia. The
    compositor draws the frame into an offscreen texture and that texture
    through the filter, on OpenGL ES; Super+Ctrl+C switches it when
    allowed. With pixman there is no filter: the `version` answer has
    `color_filters`, and Settings disables the controls. *(Changed by
    ADR-0068: with pixman the frame is drawn into memory and every pixel
    filtered on the processor, so the filters work on every back end.)*
  - **Magnifier:** Super+Plus, Super+Minus and Super+Esc, 100 to 1600 %,
    following the pointer, with both renderers.
  - **Sticky keys** (Shift, Ctrl, Alt and AltGr; locked by a second
    press) and **filter keys** (slow keys and bounce keys), in the
    compositor before any shortcut. Super is not sticky, so that tapping
    it still opens Start; this differs from Windows.
- **A trusted `screenshot` option,** `"display": true`, captures what an
  output shows the person in front of it, magnified and filtered, for
  tests. Every other capture is unchanged: without magnification and
  filter.
- **The toolkit's `BreadcrumbBar`** hides replaced crumbs at once; they
  were painted under the new path until their deletion.

**Why.**

- Windows 11 is the target look of the desktop (ADR-0033), and the
  request named Windows's Settings: people look for a function where
  Windows puts it. Fifty-four pages need categories to stay findable,
  and search through sections and single settings.
- The shell, desktop entries, scripts and people's habits use the old
  deep links; a link that silently opened the wrong place would be worse
  than none.
- One home for every desktop setting keeps one mechanism (ADR-0036,
  ADR-0041): the shipped defaults, the administrator's layer, the user's
  layer, a reload, and the policy out of the user's reach. No new file,
  protocol or privilege was needed.
- A switch flipped in quick settings must not rewrite the user's file,
  and the file must not override that switch until the setting itself
  changes; night light already worked that way.
- An accent with less than 4.5:1 for the text on it would make buttons
  unreadable; moving the shade only as far as needed keeps the hue. The
  same rule on both sides keeps the shell and the applications alike.
- pixman has no shaders, and the machines that draw with it have no GPU,
  where a second pass would cost most. The magnifier only scales, which
  both renderers do.
- A sticky Super would turn the next key into a shortcut and stop the tap
  that opens Start.

**Left out:**

- Pausing updates: something would have to resume them on time, and a
  device left paused misses security updates.
- Notifications on the lock screen: the lock screen runs no notification
  service, by design (ADR-0035).
- Contrast themes: a set of tokens of their own for every surface, a
  large token job. Boswas Carbon remains the high-contrast preset for
  applications. *(Done in ADR-0068: Lagoon, Dune, Dusk and Starlight.)*
- A pointer colour (the pointer theme is drawn in one colour and
  rendered when the package is built, ADR-0043), underlined access keys,
  an accent taken from the wallpaper (iris is the default).
- Functions that need an online service, another device or hardware
  that is not supported: device activation, linking a phone, locating a
  lost device, face sign-in, family and online accounts; also scanners
  and a gaming category. *(Scanners: Printers & scanners and the Scanner
  application of ADR-0067; work and school accounts: ADR-0065.)*
- A VPN that asks for a password or another secret when it connects
  cannot be connected: the desktop has no secret agent for
  NetworkManager. The page says so and suggests `nmtui`. *(Changed by
  ADR-0066: the shell is the secret agent, and VPNs are added and edited
  in Settings.)*

**Consequences.**

- Control Center has 65 places: 11 categories and 54 pages.
  `boswas-control-center` recommends `fontconfig`. No Rust crate and no
  `unsafe` file was added.
- VPN management is no longer left out of ADR-0041; editing the proxy,
  an automatic suspend time and the rest of its list still are.
- **Verified:** Control Center 688 tests (5 skipped), with new suites
  for the places and search (`test_places.py`) and for the new pages in a
  window on fakes (`test_pages_ui.py`), and for every new section
  against the real settings files; the toolkit's 147; the desktop
  workspace 428 Rust tests (compositor 118 unit and 19 end to end, shell
  106, `boswas-ui` 34, services 60 and 85, bridge 6); the applications
  2,297 in 15 suites; the static checks. Looked at by the builder on the
  headless back end and nested on OpenGL ES (Mesa's llvmpipe): the
  taskbar's alignments, the accents, auto-hide, Start at 175 % text,
  snap layouts by dragging to the top, the magnifier at 200 and 300 %,
  and all six filters.
- **Not verified:** real hardware: the colour-filter pass and the
  magnifier through the DRM back end are compiled only. Sticky and filter
  keys have unit tests only, not a run against the real compositor.
  Not every shell surface was looked at with 225 % text. Every new page
  ran against fakes: no real NetworkManager, CUPS, logind,
  systemd-hostnamed, Flatpak permission store or fontconfig, and the
  output formats of `nmcli`, `lpstat`, `fc-list`, `dpkg-query` and
  `flatpak permission-list` were not compared with the real programs. Some
  package names of Optional features were not checked against the
  archive (`gstreamer1.0-plugins-ugly`, `gstreamer1.0-libav`,
  `printer-driver-cups-pdf`, `fonts-noto-cjk`,
  `fonts-crosextra-carlito`, `fonts-crosextra-caladea`,
  `build-essential`, `firefox-esr-l10n-*`, `cups`). Installing `cups`
  may be refused if APT would bring `cups-browsed`, which the image pins
  out and the system helper's policy excludes. *(Since ADR-0061 Control
  Center installs `cups` without what it only recommends, so
  `cups-browsed` is not asked for; Debian 13's metadata is still not
  checked.)*

**Revisit when** the first run on real hardware and services shows that
a page reads a format wrongly; when the desktop gets a secret agent for
NetworkManager (then VPNs that ask for a password); when a designer
delivers contrast themes; or when updates need a pause that something
resumes. *(The secret agent: ADR-0066; contrast themes: ADR-0068.)*

## ADR-0050 A boot screen drawn from vectors, with motion

Changes how the boot screen of ADR-0029 and ADR-0038 is drawn and what it
shows. The programs, the device layers, the control protocol, the unlock
path, the sandbox, the start-up and the failure behaviour of ADR-0029 and
ADR-0044 are unchanged. Requested on 2026-11-22: the boot splash "is an
image which looks odd"; a different boot experience, with animation and
drawn from vector images.

**Context.** The boot screen of ADR-0038 embedded a bitmap of the mark
(290 by 360 pixels, rasterised at build time) and scaled it to each
display, and glyph atlases of Inter at one size per weight, scaled down
without kerning. The background was one flat colour and the ring five
dots. Apart from the ring, the caret and the shake nothing moved: the
prompt and the shutdown screen appeared at once, and the shutdown screen
showed no mark. A portrait display got a logical pixel of 1.78, because
the unit followed the height.

**Decision.**

- **Vectors, drawn at the display's exact size.** `build.rs` reads the
  mark's SVG with usvg and embeds its filled paths, flattened to line
  segments (none more than 0.02 of a pixel from the curve at the largest
  size the mark is drawn), its paints (linear and radial gradients with
  their stops) and the geometry of the three parts the intro moves: the
  stem, the bowl and the dot, found by the ids of their gradients
  (`boswas-mark-stem…`, `-bowl…`, `-dot…`; a path with another id appears
  with the mark as a whole). The printable ASCII glyphs of Inter Regular
  and SemiBold are embedded the same way, with their advances and the
  pair kerning of the font's `kern` feature (GPOS). They are read with
  `ttf-parser`, which replaces `fontdue` as a build dependency and was
  already in the lock file. Nothing is parsed at boot, as before.
- **An exact-area coverage rasteriser** (`src/raster.rs`: safe Rust,
  non-zero winding, no supersampling, its buffers reused so that drawing
  allocates nothing once they have grown) fills the mark path by path
  with its gradients, at any pose and stage of the intro (`src/mark.rs`),
  and the glyphs, each rasterised once per size at its exact fractional
  size and at four sub-pixel positions (`src/text.rs`).
- **The picture.** The mark's ink is 16 % of the display's shorter side
  high (200 logical pixels at most), its middle at 44 % of the height.
  Behind it `neutral.950` with an `azure.500` and an `iris.500` bloom, as
  on the boot menu (`desktop/branding/boot-splash.svg`), dithered with
  fixed noise of less than half a step so that 8-bit displays show no
  bands (`src/backdrop.rs`); a warm glow (`sun.400`) round the dot. Three
  tenths of the mark's height under it, a progress ring 34 pixels across
  with a 3.5 pixel stroke: an arc that lengthens and shortens while it
  turns or, when the boot reports a percentage, an arc from the top over
  that share on a faint track (the percentage also stays on the message
  line). The unlock screen is ADR-0038's column, headed by the mark at
  three quarters of its size, with a translucent text box. Shutdown and
  restart show the mark and the ring too.
- **Motion from the clock** (`src/motion.rs`): the cubic Bézier curves
  of the token file and a choreography that is a function of time, so a
  busy machine shows fewer frames, never slower or uneven motion. The
  intro, once at boot (1.6 s): the mark fades in and grows from 94 %, its
  stem rises from a disc at its foot, a soft-edged sweep round the bowl's
  centre reveals the bowl, the dot grows with a small overshoot and its
  glow settles; the ring fades in from 1.1 to 1.5 s. Shutdown and restart
  fade in (0.25 s); the prompt glides in and out while the mark glides up
  and shrinks or comes back (0.32 s); a reported progress glides to its
  value (0.25 s); the dot's glow breathes once every 4 s while the ring
  turns; `quit` fades everything to the background, `quit --retain` the
  ring and the text, leaving the mark (0.2 s). With
  `boswas.splash=static` nothing moves and the mark is whole at once.
- **The logical pixel follows the display's shorter side,** so a
  1080x1920 portrait display gets 1.0, as a 1920x1080 one does.
- **The end of a prompt, and of the screen.** An answered prompt fades
  out with its dots; only their number is kept for that, and the
  passphrase is wiped before the fade. `quit` is answered once the fade
  is over, about a fifth of a second later than before, also with
  `--retain`; without animation, or while the screen is hidden, at once.

**Why.**

- One bitmap made at build time was scaled to every display, and the
  text was scaled down from atlases without kerning. Drawn from outlines
  at the exact size, the mark and the text are sharp on every display,
  portrait and 4K included, and the mark is what its SVG says: a test
  compares it with resvg's rendering of the same file, on average less
  than a third of a colour level apart.
- Motion that assembles the mark, and glides instead of jumps, is what
  was asked for. Because it is a function of the clock and only what
  moves is redrawn, ADR-0045's and ADR-0048's rules hold: an intro frame
  redraws at most 1.15 % of a 1080p screen, a frame of the ring its 36 by
  36 pixels.
- Outlines keep ADR-0029's property that the process holding the
  passphrase parses nothing at boot, and they are small: the mark about
  10 KB, the two weights of Inter 64 and 69 KB.
- Answering `quit` after the fade lets the next unit start on the frame
  the boot screen leaves behind, not on a half-faded one.

**Left out.**

- Pictures or frame sequences made in advance: they are made for one
  size and are scaled again on every other.
- A GPU: the boot screen still draws on the processor, into dumb buffers
  or the frame buffer (ADR-0029).
- Dithering on a 16-bit (RGB565) frame buffer: the background is
  truncated there and may show bands.
- Text beyond ASCII and in other languages (ADR-0038).

**Consequences.**

- Built with Rust 1.85 and stripped, the two programs are 1.44 MB
  together in the initramfs (the daemon 0.96 MB, the client 0.48 MB) and
  0.71 MB after `gzip -6`. With the bitmaps they were 1.76 MB and
  0.61 MB: coordinates compress less well than mostly empty bitmaps.
- Cost on the build machine (release build, 1920x1080 / 3840x2160): the
  first frame 20 / 82 ms; a frame of the ring 10 µs (1,296 pixels, 0.062 %
  of the screen) / 34 µs; a second of the ring at 240 frames a second
  2.4 / 8.1 ms; an intro frame 0.35 ms (median; at most 1.15 % of the
  screen) / 1.4 ms; a keystroke 0.18 / 0.72 ms. `tests/perf.rs` fails if
  a frame redraws more than the items that changed.
- The mark's file format (ADR-0047) now matters to the boot screen in one
  more way: the ids of its gradients say which path belongs to which
  part.
- The package's lock file names 81 crates (86 before); no crate was
  added. `packages/boswas-bootsplash/README.md` is the reference.
- **Verified:** 187 tests where there were 154 (161 unit tests, 19 with
  the real programs, 5 on the packaging, the frame-cost test, and Debian's
  unmodified `askpass` built from source against the daemon), with Rust
  1.85 and 1.97, release and unoptimised builds. The vector mark against
  resvg's rendering (mean difference under 0.3 colour levels). Review
  frames looked at at 1366x768, 1920x1080, 3840x2160 and 1080x1920: every
  state, the intro frame by frame, the ring's cycle, the glide, the fades,
  the bloom with its contrast raised to look for bands; and a
  25-frames-a-second preview made from them.
- **Not verified:** the new picture on any display or in the virtual
  machine (the boots of ADR-0044 ran the previous one; the device layers
  and the start-up did not change, and the hand-over now waits a fifth of
  a second for the fade); real hardware; Debian 13; the shading on a
  16-bit frame buffer; the intro's cost on a slow machine with a large,
  fast display (0.45 s of the build machine's processor for the 1.6 s
  intro at 3840x2160 and 240 frames a second).

**Revisit when** the first boot on a display or on hardware shows the
motion uneven or the intro too costly on slow machines, or when the mark
changes in a way that its gradient ids no longer describe.

## ADR-0051 The weather on the lock screen, from a summary that Weather writes

Follows ADR-0035 (what the lock screen runs), ADR-0046 (Weather) and
ADR-0049 (the desktop's settings in the compositor's configuration).
Requested on 2026-11-22: weather widgets on the lock screen.

**Context.** The lock screen (`boswas-shell --lock`) showed the clock, the
date and the status icons, and after a key or a click the sign-in view.
It runs the restricted set of status services of ADR-0035, owns no bus
name, and holds the password prompt of the session. Weather fetched
forecasts only while its window was open.

**Decision.**

- **A weather card in the clock view.** Bottom left, 28 pixels from the
  edges: the condition's icon, the current temperature, the condition and
  the place; a line with today's high and low (until midnight at the
  place) and how warm it feels; the next four hours (time, icon,
  temperature); "Updated at HH:MM" once the summary is an hour old. It
  is shown only in the clock view, only on the output that takes input
  (the others show the clock and the date), only once the compositor's
  settings have arrived and allow it, and only while the summary is at
  most three hours old and not more than five minutes in the future.
  Never in the sign-in view, and never on the login screen, which runs
  before anyone's files are known.
- **Its look.** The dark acrylic material over the blurred wallpaper (its
  tint alone without a wallpaper, opaque with transparency off), the
  flyout radius (8 px), the tooltip shadow and the dark theme's surface
  outline, all from the tokens; the icons grow with the text size (40 to
  64 px beside the temperature, 20 to 32 px for the hours). The card goes
  beside the unlock hint or above it, whichever keeps more of it; short
  of room it drops the details line first, then the hours.
- **The lock screen reads one file and nothing else.**
  `$XDG_STATE_HOME/boswas/weather.json` (default
  `~/.local/state/boswas/weather.json`), a JSON summary of version 1,
  already worded and naming its icons (format in
  `docs/architecture/platform-contracts.md`). Only a regular file of the
  user, at most 16 KB, opened with `O_NOFOLLOW | O_NONBLOCK`, so that a
  link in its place is not followed and a FIFO cannot hold the lock
  screen up. Its `stat` is looked at once a minute and the file is read
  only when that changed; any value that is missing, of the wrong kind,
  out of range or too long rejects the whole summary, and a bad file is
  logged once per change. The lock screen gains no network access, no
  service and no bus name.
- **Weather writes the summary,** for the home place or, without one, the
  first place. The window keeps it in line whenever that place's
  forecast, the places, the units or the clock change, and removes it
  when there is no place or the setting is off.
  `boswas-weather --update-lock-screen` does the same without a window
  and without Qt (`boswas_apps/weather/lockscreen.py`): it refuses root
  (exit status 4), reads Weather's places and settings without changing
  them, takes the units and the 12- or 24-hour clock from those settings
  and, where they leave it to the locale, from the locale without Qt
  (glibc's `T_FMT` for the clock), uses a forecast that is less than ten
  minutes old from Weather's cache or fetches one (which renews the
  cache), keeps the last summary when the service cannot be reached, and
  writes atomically with mode 0600 (exit status 1 when it cannot). The
  times in the summary are seconds since the epoch; every word and icon
  is decided in Python.
- **A systemd user timer runs the update.** Both units are in
  `boswas-apps`, and its postinst enables the timer for every user.
  `boswas-weather-update.timer` fires a minute after the Boswas session
  starts and then every 30 minutes, each time up to 3 minutes later at
  random; after a suspend it runs once, not once per missed half hour;
  `WantedBy` and `PartOf` `boswas-session.target`.
  `boswas-weather-update.service` is a oneshot that may write only its
  `StateDirectory=boswas` and `CacheDirectory=com.boswas.Weather`
  (`ProtectSystem=strict`), with `PrivateTmp`, `PrivateDevices`,
  `NoNewPrivileges`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`,
  `SystemCallFilter=@system-service`, `MemoryDenyWriteExecute`,
  `MemoryMax=128M`, `TasksMax=16` and `TimeoutStartSec=90`, among others.
- **Only a place the user added is sent** to Open-Meteo, as the window
  sends it; without a place nothing is fetched. There is no location
  lookup.
- **The setting `[lock] show_weather`** (default `true`, in the shipped
  `compositor.toml`) belongs to the user: unlike `[lock] command` and the
  lock policy, a user's file may set it. It reaches the lock screen in
  the compositor's `config` event and in the reply to `subscribe`, as
  `"lock": {"show_weather": ...}`. The update reads it from the same three
  files as the compositor (`/usr/share/boswas/compositor/compositor.toml`,
  `/etc/boswas/compositor.toml`, the user's); when it is off nothing is
  fetched and the summary is removed. Settings offers it as "Show weather
  on the lock screen" under Privacy & security > Lock screen
  (`LockScreenSection`), and search finds it under "weather" and
  "forecast".

**Why.**

- The lock screen holds the password prompt of a session that nobody may
  be watching. A network client or a forecast parser in that process
  would be one more way in; a small file that it checks field by field,
  written by an ordinary application of the same user, keeps it offline
  and its input bounded. Whatever the file holds, the lock screen stays
  correct and can be unlocked.
- Weather already has the places, the units, the wording and the icons.
  Deciding them in Python keeps one implementation; the lock screen draws
  what it is given.
- A timer keeps the summary fresh while Weather is closed and costs
  nothing between runs; a resident service would be a second background
  program next to the reminders service (ADR-0040).
- The card shows the place and its weather to anyone at the device. That
  is why there is a switch; it is on by default because nothing is shown
  or fetched until the user has added a place.

**Left out.**

- The weather on the login screen, in the sign-in view and on the other
  outputs.
- Locating the device, and a place of the lock screen's own: it is
  Weather's home place.
- Any fetching in the lock screen itself, and a system-wide service.
- Notifications on the lock screen stay left out (ADR-0035, ADR-0049).

**Consequences.**

- With a place and the setting on, the device asks Open-Meteo for that
  place's forecast about every half hour while a Boswas session runs,
  also while Weather is closed (`docs/security/privacy.md`).
- `boswas-weather` has a second form and the exit status 1, and
  `boswas-apps` ships its first systemd user units.
- `XDG_STATE_HOME` set only in `~/.profile` is not seen by the systemd
  user manager, so the update would write where the lock screen does not
  look. For a user who never opened Weather, `StateDirectory` and
  `CacheDirectory` create two empty directories (nothing is sent). The
  hours are labelled in the place's local time. If a configuration file
  has a mistake that makes the compositor ignore it, Weather and the
  compositor can disagree about the setting; at worst no weather is
  shown.
- **Verified:** the shell's 115 tests (106 before: the summary's parser
  and limits, a file that is not the user's, too large, a link or a FIFO,
  old and future summaries, the card's place at every text size, and that
  it appears only where it belongs), with one more, ignored, that writes
  pictures for people to look at; the compositor's 119 unit and 20
  end-to-end tests (the setting is the user's; the lock screen learns
  it); Weather 129 (93 before); the applications 2,333; Control Center
  691 (5 skipped); a package-stage check for the units. Looked at: the
  real headless compositor with the real `boswas-shell --lock` at
  1920x1080 and 1366x768, on bright and dark wallpapers, at 100, 175 and
  225 % text, in both schemes; while locked, the setting turned off and on
  through `reload-config`, the file removed, a summary 1.5 hours old and a
  damaged one.
- **Not verified:** the timer and the service under a real systemd user
  manager (sandboxing options in a user manager need unprivileged user
  namespaces, which Debian 13 enables by default), and that
  `boswas-session.target` starts the timer; the live Open-Meteo service;
  unlocking with the card shown under real PAM; locales where glibc and
  Qt choose differently between the 12- and the 24-hour clock.

**Revisit when** the units have run under a real user manager and their
sandbox does not start there, when the hours should follow the device's
time zone, or when the lock screen is to show more than the home place.

## ADR-0052 Coloured icons fill their square; other programs keep their own icons

Follows ADR-0047 (the design of the Prism icons) and changes how a name is
looked up. Reported on 2026-11-23: "our icons are way smaller than the
Windows icons; third-party apps should use their own icons".

**Context.**

- The coloured Prism icons (applications, places, devices, file types)
  were drawn with wide margins: their objects used about 64 to 86 % of
  the canvas (median about 83 %), so at the taskbar's 24 px they read
  about a fifth smaller than the application icons of Windows 11.
- Prism drew icons under other programs' names (`firefox-esr`,
  `org.kde.dolphin`, `okular`, `wine`, `hwinfo` and more), and both themes
  listed `hicolor` last in `Inherits` (`breeze-dark,breeze,Adwaita,hicolor`
  for dark panels): a program's own icon, which it installs into
  `hicolor`, came after Breeze's drawing of it, or after Boswas's.
- Qt's icon loader (`QIconLoader`, checked with Qt 6.12) and KDE's
  `KIconLoader` search `hicolor` last whatever `Inherits` says. The
  shell's loader (`boswas-ui`) took scalable artwork from any theme of
  the chain before a fixed size of an earlier one, so even with `hicolor`
  first a program that installs only PNG files (Firefox ESR in Debian)
  would have lost to Breeze's SVG; the compositor read no PNG icons at
  all.

**Decision.**

- **Objects fill their square.** `fit()` in
  `desktop/icons/tools/build_prism.py` scales each coloured object
  uniformly so that its bounding box, the contact shadow aside, is 92 % of
  the canvas on its longer side, 94 % for round objects (discs, rings,
  gears) and 88 % for objects that fill a square box (the chip, the
  calendar, the grid of tiles, the network socket); centred across, and
  centred with its contact shadow in height, never closer than 2 units to
  the edge. The contact shadow is at most 20
  units high and inside the canvas. At 24 px an object is about 22 px on
  its longer side. The Boswas OS mark (`boswas-logo` and its aliases) is
  left exactly as the branding draws it. The symbolic icons do not change
  (their median extent, about 78 % of the canvas, is in line with the
  Fluent system icons).
- **No icon is named after another program.** Removed from both Prism
  themes: `systemsettings`, `hwinfo`, the `org.kde.*` names,
  `firefox-esr`, `konqueror`, `kwrite`, `kate`, `gvim`, `gwenview`,
  `okular`, `ark`, `spectacle`, `khelpcenter`, `kfind`, `kwalletmanager`,
  `partitionmanager`, `kmenuedit`, `htop`, `wine` and `wine-stable`. An
  application icon is a `boswas-*` name or a generic name of the icon
  naming specification and the desktops; the designs live on under those
  (`boswas-hardware` replaces `hwinfo`; Photos, Document Viewer and
  Snipping Tool have their Boswas names), and six designs that only other
  programs' names used are dropped. 318 designs in 555 files: 347 in
  `Boswas-Prism` (71 applications, 19 places, 17 devices, 32 file types,
  48 status, 160 actions) and the 208 symbolic icons again in
  `Boswas-Prism-Light`.
- **`hicolor` first.** `Inherits=hicolor,breeze-dark,breeze,Adwaita`
  (Boswas Prism Light: `hicolor,breeze,Adwaita`). A name resolves to the
  Prism drawing, else the program's own icon, else Breeze (Dark), else
  Adwaita. The generic action and status icons that Prism does not draw
  still come from Breeze.
- **Every loader of ours follows that order.** GTK does by itself. The
  toolkit's `fluent.icon()` looks in Prism, then itself in `hicolor` (the
  `apps` icons: scalable, else the fixed sizes from 512 down to 16, in the
  first icon directory that has the name), then asks Qt's theme.
  `boswas-ui`'s loader, which the shell and the compositor use, searches
  theme by theme in the specification's order: the first theme that has
  the icon at any size gives it, at its best size (scalable artwork counts
  as any size, else the fixed size nearest to the one asked for and
  preferably not below it), and the `pixmaps` directories come last. The
  compositor builds `boswas-ui` with its `images` feature, so window
  frames, Alt+Tab and Task View show PNG application icons too, with the
  shell's size limits. Control Center's application lists ask the toolkit.
- References to removed names follow: Hardware & Drivers shows
  `boswas-hardware` in Control Center and in Start's search, and Control
  Center's Windows Compatibility falls back to
  `boswas-windows-application` instead of `wine`.
- The legacy Boswas and Boswas Light packs (not the default) do not
  change.

**Why.**

- Windows 11 application icons fill their square; with about a sixth of
  the canvas left as margin the taskbar and Start looked sparse next to
  it, and the user compared the two.
- A program's icon is how people recognise it. Breeze's redrawing, or a
  Boswas drawing under the program's name (Firefox ESR as a generic
  globe), showed something its maker did not draw; the icon theme
  specification lets the theme order decide, so `hicolor` goes first.
- Qt's and KDE's loaders ignore that order for `hicolor`, so the toolkit
  looks there itself; the shell and the compositor use one loader that
  follows the specification exactly.

**Left out.**

- Changing `KIconLoader`: a KDE application someone installs still sees
  Breeze's drawing of a program first.
- Larger symbolic icons, and any change to the legacy packs.
- Icons for other programs: they bring their own, or get the generic name
  their desktop entry falls back to.

**Consequences.**

- Firefox ESR shows its own icon on the taskbar, in Start, in window
  frames and in Settings; so does any program that installs one into
  `hicolor`, and a program without one shows Breeze's drawing as before.
- `test_prism.py` resolves names through the installed `index.theme`
  files with stand-ins for `hicolor`, Breeze, Breeze Dark and Adwaita, and
  checks that every object fills 88 to 94 % of its square, centred, with a
  low shadow inside the canvas, and that no icon is named after another
  program. `desktop/icons/README.md` is the reference.
- **Verified:** the icon tests (52; 45 at ADR-0047), the toolkit's 148
  tests, `boswas-ui`'s 35 (a program with only PNG files in `hicolor`
  beats Breeze's SVG of the same name; generic actions still come from
  Breeze), Control Center's 695 (5 skipped). Contact sheets before and
  after, at 16 to 96 px, were looked at.
- **Not verified:** the real Firefox icon (the tests use stand-ins),
  `KIconLoader`'s order, and Qt 6.8 specifically (Qt's own order was
  checked with Qt 6.12).

**Revisit when** a program's own icon looks wrong next to Prism's in a
real session, or Qt's loader starts to honour `Inherits` for `hicolor`.

## ADR-0053 Start like the 2025 Windows 11 Start, and default pins like Windows

Changes Start as ADR-0049 left it, and the pins of a new user (ADR-0040,
ADR-0046). Reported on 2026-11-23: "the Start menu is
smaller than Windows'; use default applications (pinned)". Asked, the
user chose a Start like the new 2025 Windows 11 Start, and better default
pins without new software.

**Context.** Start was a fixed panel of 642 by 726 pixels: a grid of
pins, six columns and three rows, turned by pages; all applications as a
second view behind "All apps" with a Back button; the recommendations
under the grid; 32 px icons (`start-width`, `start-height`,
`start-columns`, `start-rows`, `start-icon` in the token file). The
layouts were four rows of pins and one of recommendations, three and
three, two and four. A new user's taskbar pinned Files, Firefox ESR,
Terminal, Control Center and the Compatibility Manager.

**Decision.**

- **One scrolling page** under the search box
  (`packages/boswas-desktop/crates/boswas-shell/src/start.rs`): Pinned
  (the first rows; "Show all" and "Show less" when there are more pins),
  Recommended (two applications a row; hidden when `[start]
  recently_added` and `most_used` are both off), and All. All has three
  views: Category (Productivity, Creativity, Utilities & tools,
  Entertainment, Internet, System, Other, from the `Categories` of each
  desktop entry, by the first rule that matches), Grid (alphabetical) and
  List (under letter headings; a heading opens an index of the letters,
  A to Z, the letters of other scripts that names start with, and #).
  The view is kept in `~/.config/boswas/shell.toml` as `[start] view`
  (`"category"`, the default, `"grid"`, `"list"`). While something is
  typed the search results take the page's place. The user and power
  buttons, with the folders, stay at the bottom.
- **Its size follows the screen:** eight columns where the output is at
  least 1600 by 900 logical pixels, else six; a cell of 96 by 88 and 32 px
  of padding on each side, so 832 px wide with eight columns (at 1920x1080
  and 100 %) and 640 with six; 85 % of the output's height, at most 1200
  px and never over the taskbar (918 px at 1920x1080, 652 at 1366x768).
  Pins and the grid have 36 px icons, a step above the 32 px of Windows;
  the list 24 px. Rows grow with the text size.
- **Layouts** (Personalization > Start): by default two rows of pins and
  two of recommendations; more pins: three and one; more recommendations:
  one and three.
- **Moving through it:** the wheel scrolls a row of tiles per notch,
  smoothly over 200 ms on the token file's decelerate curve; a touchpad
  scrolls pixel by pixel; with reduced motion the page jumps. Typing
  always searches; the arrow keys go through the whole page and it
  scrolls along; Page Up, Page Down, Home and End scroll; Escape closes
  the index, then clears the search, then closes Start. Every application
  in Pinned, Recommended and All has the right-click menu (Open, pin to or
  unpin from Start and the taskbar, the application's own actions).
- **Drawing:** the panel (shadow, material, outline) is drawn once and
  kept while its size, place, theme and wallpaper stay the same; while the
  page scrolls only the page is drawn, and the rows outside its window are
  put back from the kept panel.
- **Tokens** (`shell` section; `desktop/ui/README.md`): `start-columns` 8,
  `start-columns-narrow` 6, `start-wide-output` 1600 by 900, `start-cell`
  96 by 88, `start-padding` 32, `start-height-fraction` 0.85,
  `start-max-height` 1200, `start-rows` 2, `start-recommended-rows` 2,
  `start-icon` 36, `start-list-icon` 24. `start-width` and `start-height`
  are gone.
- **Default pins** (`config.rs`), arranged as Windows arranges them. The
  taskbar: Files, Firefox ESR and the Software Center, as Windows pins
  File Explorer, the browser and the Store. Start: Firefox ESR, Files, the
  Software Center, Settings, Photos, Calendar, Weather and Clock (the
  first row of eight), then Calculator, Text Editor, Media Player, Camera,
  Snipping Tool, Document Viewer, Terminal, Task Manager, Archive Manager
  and the Compatibility Manager. An entry that is not installed is
  skipped, and with fewer than 16 Start is filled up to 16 with other
  installed applications. A user's own lists are kept. `shell.toml` gets a
  `[taskbar]` list only once the user arranges the taskbar, so a user who
  never did gets the defaults of the installed version. *(Changed by
  ADR-0067: after the first four come LibreOffice Writer, Calc and Impress
  and Thunderbird, as Windows pins its Office applications; at most 24
  pins.)*

**Why.**

- The user asked for Start as Windows 11 has had it since 2025: one page
  instead of pages of pins and a second view, and a panel that uses a
  large screen. On a small one Start keeps six columns.
- The pins are what a new user reaches for first; Windows starts with the
  file manager, the browser and the store on the taskbar. Nothing new is
  installed for it.

**Left out.**

- Files in "Recommended" (the shell keeps no history of files), a side
  panel for a phone, folders of pins, and arranging pins by dragging.

**Consequences.**

- Start is larger on most screens: 832 by 918 pixels at 1920x1080 instead
  of 642 by 726.
- Terminal, Settings and the Compatibility Manager are no longer on a new
  user's taskbar; they stay in Start. A `shell.toml` written by an earlier
  version always held a `[taskbar]` list, so a user who had pinned
  anything keeps the taskbar they had.
- **Verified:** the shell's 127 tests (115 before), with new ones for the
  default pins (and that choosing a view does not freeze the taskbar's
  defaults), the category rules, smooth scrolling and revealing the
  focused control, keyboard access to every part of Start, and that
  drawing Start again stays cheap (a bound that catches a page drawn
  whole or icons decoded each time); one more, ignored, writes pictures of
  Start. Looked at by the builder: Start in the category, grid and list
  views, at the top and scrolled, at 1920x1080, 1366x768 and 2560x1440, at
  100 and 175 % text, in both schemes, expanded, with the index,
  searching, and with the taskbar at the left; live on the headless
  compositor, scrolling, the keys, the index, Show all, the menus and
  Start at 125 % scale.
- **Not verified:** smooth scrolling by a wheel with notches on the live
  compositor (injected scrolling only), 225 % text by eye.

**Revisit when** people miss files in Start, or pins should be arranged by
dragging.

## ADR-0054 The shell opens files with their default applications

Reported on 2026-11-23: clicking a screenshot in the notification panel
to open it did nothing.

**Context.** The shell opened a screenshot, and the folders next to
Start's power button, with `xdg-open`, and no package installed
`xdg-utils`: the program did not exist. The screenshot's notice also had
two buttons, both called "Open".

**Decision.**

- **The shell resolves the default application itself**
  (`packages/boswas-desktop/crates/boswas-shell/src/open.rs`), by the
  freedesktop MIME Applications Associations specification:
  - the MIME type from the file name, for the names the shell opens
    (pictures: PNG, JPEG, GIF, WebP, BMP, SVG, TIFF, ICO; PDF; plain text
    and logs; Markdown and HTML, which also count as plain text), or
    `inode/directory` for a folder;
  - then `[Default Applications]` of the `mimeapps.list` files in the
    specification's order: `$XDG_CONFIG_HOME`, `$XDG_CONFIG_DIRS`, then
    the `applications` directories of `$XDG_DATA_HOME` and `$XDG_DATA_DIRS`;
    in each, `boswas-mimeapps.list` (`<desktop>-mimeapps.list` for each
    name in `XDG_CURRENT_DESKTOP`) before `mimeapps.list`; a default that
    is not installed is skipped;
  - then `[Added Associations]` less `[Removed Associations]`, then the
    desktop entries that declare the type, by name. `Hidden=true` masks an
    entry of the same id further down the path; an entry in a
    sub-directory has the directory in its id (`kde/okular.desktop` is
    `kde-okular.desktop`); `TryExec` is checked;
  - the entry's `Exec` becomes an argument list without a shell (`%f`,
    `%F`: the path; `%u`, `%U`: its percent-encoded `file://` address;
    `%c`, `%k`, `%i`, `%%`; deprecated codes dropped; without a file code
    the path is appended; quoted arguments stay as they are), and
    `Terminal=true` runs it in a terminal (Boswas Terminal first);
  - `xdg-open` only when the type is not one of those or no application
    is found.
- **The screenshot notice:** a click on the toast or on its entry in the
  notification centre opens the picture; its button "Open folder" opens
  the folder the picture is in (Screenshots) in Files. Start's folder
  buttons use the same opener (a missing folder is created first). When
  nothing can open a file the shell says so in a notice ("The file could
  not be opened").
- **`xdg-utils`** joins the desktop package list and `boswas-desktop`'s
  `Depends`, for the other programs that open files and addresses with
  `xdg-open` (the toolkit does where there is no portal) and as the
  shell's last resort.
- **The system's default applications.** `boswas-apps` ships
  `/usr/share/applications/mimeapps.list`: pictures in Photos, PDF in
  Document Viewer, text (plain text, logs, Markdown, scripts, CSV, JSON,
  XML, INI) in Text Editor, music and videos in Media Player, archives
  (ZIP, TAR and its compressed kinds, gzip, bzip2, xz, zstd) in Archive
  Manager, folders in Files, calendars in Calendar, and `http`, `https`
  and HTML in Firefox ESR (`firefox-esr.desktop`). *(ADR-0067 adds the
  Word, Excel, PowerPoint, OpenDocument and Visio types in LibreOffice's
  Writer, Calc, Impress and Draw, and `mailto:` and saved mail in
  Thunderbird.)* Each type is one its
  application declares in its desktop entry. The file is not
  `boswas-mimeapps.list`: `boswas-compat-manager` already ships that one
  with the Windows programs and installers; the specification reads it
  first, and the two name no type in common. A choice in Settings > Apps
  > Default apps (`~/.config/mimeapps.list`) or a file of the
  administrator in `/etc/xdg` comes before both.

**Why.**

- Opening a file the shell itself made should not depend on a separate
  script and how it recognises the desktop. The shell reads the same
  files in the same order as Settings' Default apps page, so the choice
  made there is the one the shell follows.
- An argument list means a file name with spaces, quotes, `;` or `$` is
  passed as one argument and never interpreted by a shell.
- Without system defaults a new user's picture would open in whatever
  application sorts first among those that declare PNG.

**Left out.**

- Content sniffing and the whole shared-mime-info database in the shell:
  it opens few kinds of file; everything else goes to `xdg-open`.
- An "Open with" choice in the shell's notices.

**Consequences.**

- A screenshot opens in Photos; "Open folder" opens Screenshots in Files.
- `boswas-desktop` depends on `xdg-utils`. Two new package-stage checks:
  `xdg-utils` is in `boswas-desktop`'s `Depends`, and `boswas-apps` ships
  the default applications (pictures in Photos, folders in Files, web
  addresses in Firefox ESR), each naming a desktop entry that one of the
  Boswas packages installs (Firefox ESR's comes from Debian).
- **Verified:** unit tests of the opener (the types, the order of the
  files, defaults that are not installed, added, removed and hidden
  entries, sub-directory ids, `Exec` with hostile file names, and the
  shipped file: every one of its pairs is declared by the entry it names);
  a new end-to-end test, `crates/boswas-shell/tests/opening.rs`, with the
  real compositor and shell: Print, the notice, a click, and a stand-in
  Photos gets the picture as one argument; "Open folder", and a stand-in
  Files gets the folder's `file://` address. Looked at: the screenshot's
  toast and its entry in the notification centre.
- **Not verified:** a real Photos (stand-ins), the file's installed path
  in a package build (the package-stage check has not run yet).

**Revisit when** the shell has to open more kinds of file, or Settings
writes default applications to another file.

## ADR-0055 A recommended display scale for each monitor, as Windows has

Changes the scale rule of ADR-0036 (`[output] scale` for every monitor
without a setting of its own). Asked on 2026-11-23, the user chose a
recommended display scale like Windows'.

**Context.** Every monitor without its own setting used `[output] scale`,
which the shipped `compositor.toml` set to 1.0. On a 13.3-inch
1920x1080 laptop panel that makes text and controls small, where Windows
starts at 150 %.

**Decision.**

- **The recommended scale**
  (`packages/boswas-desktop/crates/boswas-compositor/src/scale.rs`) is the
  monitor's pixel density over a reference: 110 pixels per inch for
  built-in panels (connectors `eDP`, `LVDS`, `DSI`), seen from arm's
  length; 95250 / (152.4 + 2.2 × the picture's height in mm) for external
  monitors, seen from farther the larger they are (about 118 for 24
  inches, 107 for 27 and 93 for 32). It is the largest supported step
  (100, 125, 150, 175, 200 %) that the quotient reaches within 0.1, and a
  smaller one where it would leave less than 1024 by 720 logical pixels.
  A portrait panel is judged as it stands.
- **100 % where nothing sensible is known:** no size or a zero size; no
  mode; more than 1.6 m on the longer side; a size whose shape differs
  from the picture's by more than 15 %; a size that is a common aspect
  ratio in centimetres (16 by 9, 16 by 10, 4 by 3, 5 by 4, 3 by 2, 21 by 9,
  64 by 27, 32 by 9: some displays store their aspect ratio there), on any
  output; under 10 inches for an external monitor or 4 inches for a
  built-in panel; and on the virtual graphics devices of
  virtual machines (DRM drivers `virtio_gpu`, `qxl`, `bochs`, `vmwgfx`,
  `vboxvideo`, `cirrus`, `hyperv_drm`).
- Examples from the tests: built-in 13.3 or 14 inches at 1920x1080 150 %,
  15.6 inches 125 %, 1366x768 100 %, 14 inches at 2560x1600 200 %;
  monitors of 24 inches at 1920x1080 and 27 inches at 2560x1440 100 %, 27
  and 32 inches at 3840x2160 150 %.
- **`[output] scale` is optional,** and the shipped `compositor.toml` sets
  none. A monitor's scale is its `[outputs.NAME] scale`, else `[output]
  scale`, else its recommendation. A value someone set, an old `scale =
  1.0` included, is kept. An unsupported `[output] scale` is reported and
  means automatic; an unsupported `[outputs.NAME] scale` is ignored.
- **Where the size comes from:** the hardware back end takes the EDID size
  and the mode in use, works the recommendation out when a monitor is set
  up and again when the configuration is applied, and reads the DRM
  driver's name (logged as "driver NAME"); the headless back end reports
  `--headless-physical-size WxH` (millimetres; none by default, so 100 %);
  the nested back end is 100 % unless the configuration says otherwise.
- **The `outputs` reply** carries `recommended_scale` for each monitor.
- **Settings > System > Display** marks that scale "(Recommended)" in the
  scale box and shows it while no scale is set; choosing it removes the
  monitor's own key, so the monitor stays automatic. Where a scale is set
  for every monitor, the chosen value is written for the monitor, since
  without it that scale would apply.

**Why.**

- Windows recommends a scale from the panel's size and resolution, and
  people coming from it expect a laptop to start readable without a visit
  to Settings.
- A built-in panel is seen from closer than a monitor, and a large monitor
  from farther than a small one. Leaning towards the smaller step keeps
  more room on the screen, as Windows does; 1024 by 720 logical pixels is
  the room the taskbar, Start and Settings are made for.
- A virtual machine's display has no physical size whatever its EDID
  says, and a projector or a monitor that stores nonsense must not get a
  huge desktop.

**Left out.**

- Scales above 200 % (the supported steps end there: a 13.3-inch 4K panel
  gets 200 %), a scale per application, and sharp X11 programs: X11
  windows are still drawn at scale 1 and enlarged (ADR-0034). *(Sharp X11
  programs since ADR-0071.)*

**Consequences.**

- Many laptops now start at 125 or 150 %; a 1920x1080 panel at 150 % is a
  desktop of 1280 by 720 logical pixels. An installed system that never
  set a scale gets the recommendation after the update, because the 1.0
  came from the shipped file.
- X11 programs look soft on monitors above 100 %, which is now the default
  on many laptops.
- **Verified:** the compositor's 123 unit tests (119 before: the tables
  above for every built-in connector kind and for external connectors,
  the cases that mean 100 %, the order of the settings, an old explicit
  1.0) and 21 end-to-end tests (20 before; a 27-inch 3840x2160 monitor of
  597 by 336 mm gets 150 % and a desktop of 2560 by 1440, a scale that is
  set wins, no size means 100 %); Control Center's tests for the
  "(Recommended)" mark and for removing the monitor's key. Looked at:
  Settings > Display, and the desktop live on the headless compositor at
  125 %.
- **Not verified:** real hardware: the DRM driver's name and real EDIDs.

**Revisit when** real monitors' EDIDs give recommendations people change
back, or X11 programs must be sharp on scaled monitors.

## ADR-0056 The shell draws only what changed; the compositor runs the transitions

Follows ADR-0045 (only what changed) and ADR-0048 (the display's refresh
rate). Reported on 2026-11-26: "Refresh rate is still laggy sometimes and
the performance of the compositor lags".

**Context.** New per-frame statistics in both programs (below) were read
with release builds on the headless compositor, the real shell and two
`foot` windows, with input injected through the control socket, at
1920x1080 and 2560x1440, at scales 1, 1.25, 1.5 and 2 and at 60 and
144 Hz (16 configurations, the build before and after run back to back
in each):

- A hover change in Start redrew the whole surface (8 to 14 ms). Every
  frame allocated and zeroed a canvas, compared, converted, scanned and
  copied the whole surface and made a new `wl_buffer`; a new buffer per
  frame also rules out partial uploads on OpenGL ES.
- Opening and closing transitions were composed in the shell on every
  frame: a bilinear blend of the whole surface, 10 to 20 ms a frame at
  200 %, with 69 % of the frames of opening and closing Start late.
- The first opening of Start rasterised every icon, shaped every label,
  drew the shadow layer by layer and rendered the material: 375 ms at
  2560x1440, 200 %, 144 Hz.
- The panel cache held three entries, first in first out, and the
  notification centre uses two, so Start's panel was evicted; a scrolling
  Start redrew everything; Alt+Tab redrew and uploaded its panel on every
  Tab; Task View redrew its cards and strip on every opening; a change in
  Settings read every font again on a scheme switch and decoded the
  wallpaper again on any change.
- Checked and found fine: an output without damage is not drawn, frame
  callbacks are paced on idle commits, cursor moves cause small damage,
  the magnifier and the colour filters cost nothing when off, the clock's
  minute redraws only its own rectangle.

**Decision.**

- **Only the controls that changed are drawn.** A hover or press change
  draws again only the controls the pointer entered or left, on a spare
  canvas with a clip (`Canvas::begin_clip` skips any drawing that cannot
  reach the clip), and copies them over; inside them the pixels are
  exactly those of a whole drawing. Shell code marks changes with
  `touch()` (everything) or `touch_rect()`; setting `dirty` alone no
  longer redraws content, so anything animated calls `touch()` every
  frame. The hover rule: a control's hover look stays within its hit
  rectangle plus 3 px, or the code calls `touch()`; hits that cannot take
  the focus and do nothing (no action, Dismiss, Desktop), and hits that
  cover the whole surface, have no hover look.
- **Kept buffers** (`crates/boswas-shell/src/present.rs`). Each surface
  keeps its drawing, a spare canvas and up to four shared-memory buffers;
  a buffer remembers what part of the drawing it lacks, and only that
  part is converted and copied into it when it is used again. Changed
  rectangles are found eight bytes at a time. The canvases and buffers of
  a closed flyout are kept for the next one.
- **The compositor runs the transitions.** A layer surface that the shell
  opens with an animation and anchors to the top or bottom edge (Start,
  quick settings, the notification centre and the other flyouts) is drawn
  once; every frame of its fade changes only its opacity through
  `wp_alpha_modifier`, which the compositor already offered, and its slide
  (10 logical pixels) only the layer surface's margin. Centred dialogs
  keep the composed path.
- **Ready before it is opened** (`crates/boswas-shell/src/prewarm.rs`).
  Once the desktop is up, and again after a change of scale, theme,
  wallpaper or applications, the icons of Start and the taskbar are
  rasterised on a worker thread, and at a quiet moment (nothing drawn or
  moving, no flyout open) Start, quick settings and the notification
  centre are drawn once on a canvas nobody sees, which shapes their text
  and keeps their panels. Shaped lines of text are kept; a large shadow is
  the shadow of a small rectangle with its middle stretched (within two
  colour levels of the layered drawing, the tolerance shadows already
  had). *(Changed by ADR-0064: the drawing ahead of time runs in slices,
  one per turn of the event loop while it is quiet, and Start's panel and
  the flyouts' icons are made on a worker thread, `panels`.)*
- **Smaller fixes:** the panel cache keeps six panels, most recently used,
  and blends only the panel's own area; a scrolling Start redraws only the
  window the page scrolls in, with a final frame when it comes to rest;
  the compositor's Alt+Tab keeps its panel as three pictures (background,
  selection frame, labels), so a step draws nothing again, and Task View
  keeps its cards and strip while it is closed; a change in Settings reads
  the fonts and decodes the wallpaper only when they changed.
- **Statistics in the log.** `BOSWAS_LOG=info,boswas_compositor::stats=trace`
  logs one line per compositor frame (its cost, the time since the frame
  before it on that output, the share of the output drawn) besides the
  summary per second of ADR-0045 (`=debug`).
  `BOSWAS_LOG=info,boswas_shell::stats=debug` logs one line per drawing
  of a shell surface (its size, the time the drawing took and the time
  until it was sent, the rectangle sent, the time since the change that
  caused it) and "flyouts drawn ahead of time in N ms". Without those
  levels nothing is measured. *(Since ADR-0064 that line also gives the
  number of slices and the longest, and more lines are logged there.)*

**Why.** The hitches came from work that did not need doing on the frame
that showed them: whole surfaces redrawn for a hover, memory allocated and
copied on every frame, transitions composed in the shell, and icons,
text and panels made on first use. The compositor already holds the
drawing of a surface and can fade and move it on its own; a stable buffer
is what lets it upload only what changed.

**Left out**, measured and not fixed in this round:

- The snipping overlay: about 50 ms a frame at 200 % on its first frame
  and while a selection is dragged (it draws a full-screen pattern).
- The lock screen's first frame, 90 to 240 ms: a new process that reads
  every font and draws the default background.
- Task View's opening frame (30 to 50 ms), and about 8 ms a frame at
  2560x1440 with pixman; the compositor's transition frames with pixman
  at 144 Hz and 200 % (p95 about 10 ms, over the budget of 6.9 ms).
- Opening a flyout damages the whole screen for one frame (about 13 ms at
  1440p), because the invisible full-screen surface behind it appears.

*(Taken on by ADR-0064: the snipping overlay draws only what a drag
changes; the lock screen starts from the background the desktop drew, 72
to 117 ms from the lock request to the screen; Task View keeps its cards
and fades one picture; what appears in front no longer makes the
compositor draw the whole screen, which brought its fades at 144 Hz and
200 % within the budget. Task View at 2560x1440 and 144 Hz is still about
1 ms over, and the lock screen not yet within one or two frames.)*

**Consequences.**

- Pooled over the 16 configurations (shell, in ms): opening and closing
  Start p99 217 → 10.2 and worst 382 → 21.0, late frames 69 % → 9 %;
  hovering in Start p99 24.7 → 8.3; quick settings worst 136 → 6.7;
  notification centre p99 114 → 7.3; the compositor's Alt+Tab p99
  247 → 44. At 2560x1440, 200 %, 144 Hz the first opening of Start takes
  17 ms (375 before), a step of Alt+Tab 2.2 ms (18.6), and at 60 Hz the
  median time from a hover to its commit is 1.3 ms (12.7).
  `docs/architecture/verification.md` has the table.
- Memory at 2560x1440 and 200 %: the shell's resident size just after the
  start is 127 MB (72 before), after opening the flyouts 156 MB (145):
  icons and panels are kept. The compositor uses about 14 MB more. The
  preparation costs about 200 ms once on the shell's main thread, at a
  quiet moment after the start and after each change that redoes it.
  *(Changed by ADR-0064: the preparation runs in slices of a few
  milliseconds, and with the C library told to map large blocks on their
  own the shell takes 101 MB after the start and 119 MB after opening the
  flyouts, measured with glass.)*
- The compositor draws more frames over budget while Start opens and
  closes (323 where there were 162), because the transition now runs at
  the refresh rate (2,252 frames where there were 1,048); its median and
  p99 per frame did not change.
- A new kind of shell surface only adds an arm to `draw()`; a layer
  surface made with `animate: true` and anchored to the top or bottom
  edge is faded by the compositor.
- **Verified:** the desktop workspace's tests (on the merged tree 544
  passed and 5 ignored), with guards: a hover redrawn in part is pixel for
  pixel the whole drawing (Start in its three views, the taskbar, quick
  settings, the notification centre, a menu and the lock screen, at 100
  and 150 %), and a pass across Start's controls redraws under 5 % of its
  pixels; Start opens without rasterising an icon once the icons are
  prepared; a release-only budget for Start at 200 % (1712x1884 pixels:
  measured 12 to 14 ms for a whole frame and 0.7 to 1.2 ms for a hover
  change, limits 45 and 6 ms); end to end, an output with nothing new is
  not drawn and frame callbacks still come at its pace; the stretched
  shadow, the clip and the buffer helpers. Screenshots before and after
  at 1920x1080 and 125 % and at 2560x1440 and 200 % are identical but for
  at most one colour level in 3 to 11 pixels of shadow corners. The
  compositor's fade and slide were looked at frame by frame on closing.
- **Not verified:** a real GPU (partial uploads are now possible and
  unmeasured), a real vertical blank, the DRM and the nested back ends,
  more than one output. The opening fade was not caught half-way in
  either build.

**Revisit when** a real GPU shows frames that miss the refresh, or when
the snipping overlay, the lock screen's first frame and Task View are
taken on. *(They were, in ADR-0064.)*

## ADR-0057 Boswas glass in the applications

Changes ADR-0039 (the toolkit filled windows and popups with opaque
material tints). Reported on 2026-11-26: on the Command Center's apps
section the background of an app under the pointer was black and should
be grey; "use glass morphism on this UI, Windows style"; an icon under
the pointer should grow, like macOS; then "create glass-morphism UI of
the current UI so it would feel better than macOS".

**Context.**

- The black row was in Control Center's Apps > Software Center, list
  Installed (`AppDelegate` in `ui/applications.py`), black in the dark
  scheme and black with almost invisible text in the light one. The
  delegate mixed the palette's Base and Highlight colours; the toolkit's
  style sheet makes list views transparent
  (`QListView { background: transparent; selection-background-color:
  transparent }`), so Qt makes the view's Base and Highlight transparent,
  and the helper `mix()` dropped the transparency: opaque black. Selected
  rows were invisible for the same reason.
- Windows and popups of the toolkit were filled with opaque tints; real
  mica and acrylic were left out in ADR-0039.

**Decision.**

- **Colours come from the theme, never from `option.palette`.** The
  delegate draws hover and press in the scheme's grey layers
  (`fill-subtle-hover`, `fill-subtle-pressed`), the selection as the
  accent pill and the focus with the toolkit's focus ring. `mix()` is gone
  from `ui/common.py`, and the preset preview of Personalization takes
  `fluent.qcolor("accent")`. No other painting from the palette is left in
  Control Center, the toolkit or the applications.
- **Boswas glass, the toolkit's material** (`material.glass` in
  `desktop/ui/tokens.json`, `desktop/ui/qt/boswas_fluent/glass.py`). A
  window's backdrop is the picture of `[appearance] wallpaper`, or without
  one the shell's default background computed the same way: reduced,
  saturated (1.3), blurred once (80 logical pixels), tinted and given a
  fine grain (0.012) so that wide areas do not band. The tint opacity of
  the tokens (0.62 dark, 0.54 light) is a minimum: it is raised in steps of
  0.02 until every text colour keeps 4.5:1 on the darkest and the
  brightest parts of the picture, also under the glass and the state
  layers (measured: the Pearl wallpaper under the dark scheme 0.92, Ocean
  under the light scheme 0.94). On the backdrop lie glass panes, cards and
  flyouts (opacity 0.34, 0.56, 0.84 dark; 0.40, 0.70, 0.86 light) with an
  inner glow and a hairline that is a white highlight at the top and a
  shadow at the bottom.
- **Where:** every `FluentWindow` (`backdrop=True` is the default) and
  every `QDialog` that is a window of its own; the navigation pane is a
  glass sheet, cards are glass, and menus, combo box lists, tool tips,
  `ContentDialog` and `Flyout` are frosted glass over their window's
  backdrop (acrylic); an `InfoBar` other than the informational one is
  glass with a wash of its status colour. Files' content area is glass;
  Calculator's digit keys are card glass and its operator keys pane glass.
  Text Editor's writing area stays opaque.
- **Where a window is:** Wayland does not tell a client, so a window shows
  the part of the picture that a window of its size centred on the screen
  would cover. The backdrop does not move with the window and does not
  zoom when it is resized.
- **Costs:** nothing is blurred per frame. The wallpaper is decoded off
  the GUI thread (until it is ready the window is opaque); the blurred
  picture is made once per picture, scheme and accent (about 32 ms); a
  window's backdrop once per 160-pixel step of its size (3.3 ms at scale 1,
  14.5 ms at scale 2), and the last three are kept; glass surfaces, and
  with glass off the opaque ones, are drawn once per size and state into a
  pixmap and copied (37 µs where drawing took 237 µs). *(Changed by
  ADR-0064: while a window resized by hand outgrows its backdrop, the new
  one is made only once the size has stood still for 150 ms; until then
  the kept one shows, centred, with its mean colour beyond it.)* *(Changed
  by ADR-0073: each cached surface keeps 32 bytes of transparent rows
  above and below and is drawn from the rows between, so that Qt's AVX2
  blend never reads outside its buffer; QEMU without KVM faulted there.)*
- **Coloured text on glass:** the `*-text` colours and
  `accent-text-strong` keep 4.5:1 down to a slightly darker or lighter
  "glass floor" (`DERIVED["glass-floor"]`: 0.08 dark, 0.07 light). In the
  light scheme the success, danger and info text is therefore a little
  darker for everyone, with glass on or off.
- **Off** with `[appearance] transparency = false` (Settings >
  Personalization > Colours, or Accessibility > Visual effects,
  "Transparency effects"), with the high-contrast preset Boswas Carbon
  (read from `~/.config/boswasrc`), with a token file that has no
  `material.glass`, or when an application calls
  `manager().set_glass(False)`. Every surface is then its opaque tint,
  pixel for pixel the look before glass.
- **Icons that grow under the pointer** (`magnify.py`): the icon of the
  row under the pointer grows to 1.4 times its size and its two
  neighbours to 1.15, eased with `fluent.Animation` (the fast duration,
  the decelerate curve) at the screen's refresh rate; the row with the
  keyboard focus grows the same way while the pointer is elsewhere; with
  reduced motion the icon takes its size at once. No text moves (a row
  reserves the room), only the rows whose size changes are painted again,
  and scaled icons come from a pixmap cache (`icons.cached_pixmap()`).
  `IconMagnifier` serves rows of widgets, `ViewMagnifier` item views.
  Control Center uses it, with the grey hover and 24 px icons
  (`RowList(applications=True)`), on Installed apps, Optional features,
  Startup and App permissions, over the cards of Default apps, and in the
  Software Center's list.
- Toolkit interface: `SettingsCard.set_hover_highlight`, `row_state` and
  `set_icon_magnification` (and `set_icon` no longer resets the icon to
  20 px), `IconWidget.set_magnification` and `set_scale`,
  `ListItem.set_icon_magnification` and `Expander.set_icon_magnification`;
  `testing.hover()` moves a real pointer through the window and
  `testing.set_glass()` chooses the look; tests draw opaque unless
  `BOSWAS_FLUENT_TEST_GLASS=1`. `desktop/ui/qt/README.md` is the
  reference.

**Why.**

- The palette of a styled view is not a source of colours: the style sheet
  changes it behind the delegate's back. The theme is the one source the
  contrast tests check.
- Windows 11's Mica shows the desktop background, tinted, behind a
  window. Qt cannot ask the compositor for a blurred backdrop, so the
  toolkit makes one from the same picture. Raising the tint where the
  picture needs it keeps the contrast rule of ADR-0033 and ADR-0049 on any
  wallpaper.
- The magnification is the dock's cue the user asked for, kept inside the
  row so that nothing else moves, and following the keyboard as well.

**Left out.**

- Live blur: windows behind a window are not part of its backdrop, and the
  backdrop does not follow the window's position. *(The compositor offers
  live blur on OpenGL ES since ADR-0063; the toolkit does not use it
  yet.)*
- Shadows of cards outside their outline (a widget cannot paint beyond its
  rectangle: their glass ends in a darker lower hairline) and of menus.
  Flyouts and dialogs have real shadows.
- The shell and the compositor's own surfaces do not read
  `material.glass`; their materials are those of ADR-0036. *(Changed by
  ADR-0063: they are the same glass, drawn by `boswas-ui`.)*

**Consequences.**

- Installed applications get glass only with a `tokens.json` that has
  `material.glass`, which `boswas-branding` installs; with an older token
  file they stay opaque. The keys are additions; the Rust programs read
  materials by name and are unaffected.
- Paint times offscreen (median of 40, in ms): Installed apps, whole list
  6.7–7.8 before, 4.0–4.5 with glass off, 5.3–5.8 with glass on; one row
  0.5–0.7, 0.2, 0.35–0.39; Files with 1,117 items 11.2–13.3, 9.1–9.9,
  8.9–12.1.
- With glass forced on for every suite nothing crashes; five tests that
  compare exact colours of the opaque look fail then, as intended, and
  are unchanged. Control Center's tests follow the real appearance; the
  new ones set glass explicitly.
- **Verified:** the toolkit's tests (176 at the merge of this work, 148
  before; 180 on the merged tree), also on PySide6 6.8.2.1; the token
  tests (12); Control Center (702 at the merge, 5 skipped); the
  applications (2,335 at the merge). New tests: hovered rows are the grey
  layer and never black (Software Center and Installed apps, both
  schemes, glass on and off, with real hover events); icon sizes over time
  and with reduced motion, keyboard focus, no text moving; one backdrop
  per size step while resizing; legibility on black, white and saturated
  pictures; transparency off and the high-contrast preset; popups and
  dialogs drawn as glass. Looked at: the black row reproduced on the
  headless compositor with a real pointer and grey after the change;
  Installed apps in the Ocean, Classic and Pearl wallpapers, dark and
  light, at 175 % text, with transparency off, with the keyboard focus;
  dialogs and message boxes; Files, Calculator, Weather, Text Editor and
  Task Manager.
- **Not verified:** a real session on hardware or a GPU; scales above 1
  live; a live tool tip; turning transparency off, changing the wallpaper
  or applying a preset in a running session (unit tests only); hover and
  magnification live on Installed apps rows with an enabled Uninstall
  button; the live screenshots used an older debug build of the
  compositor.

**Revisit when** the compositor can give a client a blurred backdrop, or a
Wayland client can know where its window is. *(The first is the case on
OpenGL ES since ADR-0063.)*

## ADR-0058 Clipboard history and the emoji and symbols panel

Follows ADR-0026 (clipboard control for the programs the compositor starts
itself) and ADR-0035. Requested on 2026-11-26: "create more functioning
features rather than just UI"; asked, the user chose a clipboard history
and an emoji and symbols panel, as Windows has them (Win+V, Win+.).

**Context.** The compositor offered clipboard control
(`zwlr_data_control_v1`) to the shell only, and the shell did not use it.
There was no way to paste something copied earlier and no emoji picker.
The shell cannot type into another program: there is no virtual keyboard
for it, by design (ADR-0026).

**Decision.**

- **Keys:** Super+V sends the shell a `clipboard` event, Super+. and
  Super+; an `emoji` event (compositor shortcuts). Ctrl+V stays the
  application's.
- **Clipboard control stays the shell's.** It is offered to the programs
  the compositor starts with shell trust (and to every program outside a
  sandbox only in the development mode `privileged_protocols = "all"`);
  the input method and sandboxed clients never get it, and the lock screen
  and the login screen do not watch the clipboard. The shell reads it with
  `crates/boswas-shell/src/datacontrol.rs` (the client side of
  `wayland-protocols-wlr`, already in the lock file); every read has a
  size and a time limit (3 s).
- **The history** (`clipboard.rs`): the last 25 items that are not pinned,
  newest first; the same item copied again moves to the top. Text (rich
  text as its plain text, at most 1 MB), PNG pictures up to 8 MB (their
  thumbnails decoded off the main thread) and lists of files as URIs (at
  most 1,000). Kept in memory only, so gone when the session ends.
- **Never kept:** what carries KDE's password-manager hint
  `x-kde-passwordManagerHint` (read alone first, so the secret itself is
  never requested; every value but `public` counts as secret), the markers
  other systems use for concealed or transient content
  (`application/x-nspasteboard-concealed-type`,
  `org.nspasteboard.ConcealedType`, `org.nspasteboard.TransientType`,
  `ExcludeClipboardContentFromMonitorProcessing`, `x-kde-onetime-copy`),
  Windows' `CanIncludeInClipboardHistory` of 0 (through Wine), what the
  shell put there itself (`application/x-boswas-shell`), and anything
  copied while the session is locked.
- **Pinned items** are kept in `$XDG_STATE_HOME/boswas/clipboard-pinned.json`
  (format in `docs/architecture/platform-contracts.md`): mode 0600 in a
  directory of mode 0700, replaced atomically, at most 25 items and 4 MB,
  pictures only up to 256 KB, read only when it is a regular file within
  those limits and never through a link; entries that are not as written
  are skipped.
- **The flyout** (`clipview.rs`), bottom centre on the acrylic material:
  cards with up to three lines of text, a picture's thumbnail or the file
  names, each with Pin and Delete; Clear all (pinned items stay); a search.
  The arrow keys choose, Enter or a click pastes, Delete removes, Ctrl+P
  pins, typing searches, Escape closes; the keys act on the newest card
  until another is chosen, as on Windows.
- **Pasting** is a trusted control command, `paste`
  (`crates/boswas-compositor/src/paste.rs`), that names no keys. The shell
  puts the item on the clipboard, closes the flyout and sends `paste`; the
  compositor waits up to 800 ms for the keys still held (the Enter that
  chose the item) to be released, then gives the focused window Ctrl+V,
  or Ctrl+Shift+V when its application id is one of a built-in list of
  terminals (`com.boswas.Terminal`, foot, Konsole, GNOME Terminal and
  Console, kitty, Alacritty, WezTerm, Ghostty and others). The keys go
  straight to that window, past the shortcuts and sticky and filter keys,
  and are looked up in the current layout (Control, Shift and V), so
  Dvorak and swapped Ctrl and Caps Lock work. It is refused while the
  session is locked, when no window has the keyboard, and when the focus
  moved before the keys went out; the public socket refuses it.
- **Settings:** `[clipboard] history` (default `true`) and `cleared_at`
  (Unix seconds, default 0), both the user's, passed to the shell in the
  compositor's `config` event. Settings > System > Clipboard has
  "Clipboard history" and "Clear clipboard data", which writes
  `cleared_at` as now (the button then reads "Cleared"): the shell forgets
  every unpinned item copied before then and empties the clipboard if it
  still holds one. A time rather than a command, because the public
  socket's commands are pinned by a static test and Settings already
  writes this file. With the history off, Super+V shows only a card that
  says so and offers Turn on, which sets the one line in the user's
  `compositor.toml` (the result checked by parsing it; Settings opens
  where that cannot be done safely) and asks the compositor to reload.
- **The emoji panel** (`emoji.rs`): the tabs Emoji, Kaomoji and Symbols, a
  search by name and keyword, a bar of categories, the recently used items
  (at most 40) and a choice of six skin tones, both kept in
  `$XDG_STATE_HOME/boswas/emoji.json`. An item goes into the focused window
  through the clipboard: the shell copies what the clipboard holds into
  memory (at most 24 types, 32 MB, 1.5 s), puts the item there, asks for a
  paste, and gives the old content back about 250 ms after the window read
  the item, or after 2 s at most. The input-method protocol was not used:
  it reaches only programs that support text input (no X11 programs), and
  it would compete with an input method the administrator configured.
- **The data:** `crates/boswas-shell/data/emoji.tsv` is generated by
  `packages/boswas-desktop/tools/build_emoji.py` from `emoji-test.txt`,
  `UnicodeData.txt` and CLDR's English annotations, as Debian's
  `unicode-data` and `unicode-cldr-core` install them: emoji 15.1 with
  348 sets of skin tones, the generator's own kaomoji and ranges of
  symbols. `--check` exits 1 when the committed file is stale and 2 when
  the sources are missing; the generator's tests run in the unit stage and
  in the package build. The data is under the Unicode License v3
  (`data/README`, `debian/copyright`).
- **Colour emoji** come from Noto Color Emoji (`Face::Emoji` in
  `boswas-ui`); `fonts-noto-color-emoji` is in the desktop package list and
  a recommendation of `boswas-desktop`. Without it the text fonts draw
  what they can.

**Why.**

- Windows users press Win+V and Win+. without thinking; both need the
  clipboard of every program, which only the shell may see.
- A paste command that names no keys cannot be used to type for anybody;
  the key stroke that pastes is the one each kind of program expects.
- Password managers mark their copies; a history that kept them would
  turn a copy for one paste into a stored secret. Memory only, and pinned
  items on request, is what Windows does without an account.
- The clipboard reaches every program, X11 ones included, and gives the
  user's previous copy back.

**Left out.**

- An administrator's switch in `[policy]` to turn the history off, a
  history kept across sessions (only pinned items are) or shared between
  devices, opening the flyout at the text cursor, and a "Clipboard" entry
  in Start's settings search *(added by ADR-0062)*.
- Larger emoji at larger text sizes: the glyphs stay 26 px, only the text
  grows.

**Consequences.**

- While an emoji is inserted, the previous clipboard content, a secret
  included, is held in the shell's memory until it is given back.
- The shell writes one key of the user's `compositor.toml` (Turn on), as
  the desktop icons' View menu does (ADR-0060).
- **Verified:** the compositor's tests (125 unit and 22 end-to-end at the
  merge of this work), with a new end-to-end test: the shell's `paste`
  gives an editor Ctrl+V and `foot` Ctrl+Shift+V, the window reads the
  clipboard, nothing happens while locked, and the public socket refuses
  the command. The shell's `tests/clipboard.rs` runs the real compositor
  and shell with a small test client (passed 5 of 5 runs): copy, Super+V,
  Down, Enter, and the window gets Ctrl+V and reads the right item; an item
  with the password-manager hint is not kept; Ctrl+P writes the pinned
  file with mode 0600; Super+., "grinning" and Enter insert the grinning
  face (U+1F600) and the clipboard is given back; with the history off
  nothing is kept, and Turn on writes the setting. Unit tests for the cap, duplicates and Clear all,
  the hints, the choice of type to read, rich text to text, damaged,
  linked and oversized pinned files, the transfer limits, emoji search,
  recent items and tones, the Turn-on edit, drawing at 100, 175 and 225 %
  with and without fonts and the emoji font. The generator's tests (4, one
  skipped where `unicode-data` is not installed) and `--check` against the
  extracted packages; Control Center (699 at the merge). Looked at: both
  flyouts live at 1920x1080 and 1366x768, 100 and 175 %, dark and light,
  the history-off card, the pictures of the tests at 225 %, and the
  Settings page.
- **Not verified:** real hardware; an X11 program pasting through
  Xwayland; a real password manager (KeePassXC); real GTK, Qt and Electron
  programs reading a pasted or restored clipboard; other keyboard layouts
  live (only the lookup code); the Settings page on PySide6 6.8. The data
  was generated from Ubuntu 24.04's `unicode-data` 15.1.0-1 and
  `unicode-cldr-core` 44 (Debian's archive could not be reached); if
  Debian 13's differ, `--check` says so and the file is regenerated there.
  How much of emoji 15.1 Debian 13's Noto Color Emoji covers.

**Revisit when** an organisation must be able to turn the history off,
an input method is shipped, or Debian 13's Unicode data differs from the
generated file.

## ADR-0059 The widgets board

Requested on 2026-11-26 with ADR-0058: asked for features that work, the
user chose a widgets board, as Windows has (Win+W).

**Context.** The applications already keep what a board would show, in
files of the user: Weather writes the lock screen's summary (ADR-0051),
Calendar its events and Clock its world clocks and alarms. Windows' board
also shows news, stocks and other feeds from online services, which
Boswas OS does not contact (`docs/security/privacy.md`).

**Decision.**

- **Opening it:** Super+W (a compositor shortcut that sends the shell a
  `widgets` event) or the widgets button of the taskbar. The board is a
  large flyout from the left edge above the taskbar, on the acrylic
  material, with the date and "Add widgets" over the cards; Tab, Enter and
  Escape work on it.
- **The widgets button** sits at the left end of the taskbar; when the
  taskbar's group is at the left it moves beside the tray, as on Windows.
  While Weather's summary is at most three hours old it shows the weather
  icon and the temperature (136 px wide, with the condition, on a taskbar
  at least 900 px wide; else 84 px); otherwise a plain widgets mark. It is
  `[taskbar] widgets` (default `true`), "Widgets" under Personalization >
  Taskbar > Taskbar items, and only on the desktop, never on the lock or
  login screen.
- **The cards**, each opening its application:
  - Weather: the lock screen's summary (`weather.json`, ADR-0051).
  - Calendar: the events of the next seven days from
    `$XDG_DATA_HOME/com.boswas.Calendar/calendar.json`, read up to 8 MB,
    with repeating events expanded by `crates/boswas-shell/src/agenda.rs`,
    a line-by-line port of Calendar's `recurrence.py` and `model.py`, and
    time zones read from `/usr/share/zoneinfo` by `tzif.rs` (skipped and
    repeated hours as Calendar and Clock handle them).
  - Clock: the world clocks and the next alarm from
    `$XDG_DATA_HOME/com.boswas.Clock/clock.json`, read up to 4 MB.
  - System: processor and memory, sampled from `/proc` about once a second
    and only while the board is open; the space on the home file system;
    the battery. It opens Task Manager.
  - Media: what is playing (the shell's media service, MPRIS), with play,
    pause and the next track; it opens the playing program.
  - Photos: the newest PNG or JPEG picture in Pictures and one level of
    folders below it (at most 40 MB, never through a link); a click opens
    that picture.
- **Reading:** only regular files of the user, never through a link, on a
  worker thread when the board opens and again every 30 seconds while it
  is open; nothing is written.
- **Arranging:** a card's menu opens its application, makes it small or
  medium, moves it up or down, or removes it; "Add widgets" lists the
  cards that are not on the board. The arrangement is
  `~/.config/boswas/shell.toml`'s `[widgets] cards` (the order) and
  `small` (the cards shown small). The default board, Weather, Calendar,
  Clock, System, Media (small) and Photos, is not written to the file
  until the user changes it.

**Why.**

- Everything on the board is something the user put on the device; the
  board adds no service, no network access and no account. Reading the
  applications' own files keeps one source for each, and porting
  Calendar's rules keeps its repeating events identical (checked against
  Calendar's own model).
- The board and its button work as on Windows, so people find them where
  they expect.

**Left out.**

- News, stocks, sports, traffic and any other online feed (no network,
  nothing chosen by a service).
- A to-do card: Reminders shows notifications and keeps no list.
- Widgets of other programs, and widgets on the lock screen beyond the
  weather card of ADR-0051.

**Consequences.**

- The button and the Weather card depend on Weather's summary, which
  Weather removes when "Show weather on the lock screen" (`[lock]
  show_weather`) is off; the button then shows the plain mark.
- **Verified:** the shell's tests (170 unit tests at the merge of this
  work, 127 before) and the end-to-end test `tests/desktop.rs` (real
  compositor and shell): Super+W, Tab and Enter open Weather. The
  calendar expansion matches Calendar's Python model exactly for seven
  random seeds of 162 events (all-day events, time zones, exceptions,
  moved events, rules down to hours; about 2,000 occurrences); a copy
  runs with the ordinary tests (`tests/fixtures/calendar/`, made by its
  `generate.py`). The compositor (124 unit and 21 end-to-end tests at the
  merge); Control Center (698 at the merge), with the real compositor
  accepting every key Settings writes. Looked at live on the headless
  compositor with simulated services and a home with real Calendar and
  Clock files and a weather summary: every card with live readings, the
  weather on the button, a card's menu, removing and adding cards, Tab
  and Enter, at 1920x1080 and 1366x768, at 100, 175 and 225 % text, in
  both schemes.
- **Not verified:** real hardware and services (the battery, a real media
  player), and more than one monitor.

**Revisit when** a source that is not the user's own (an online feed)
is wanted, or Reminders gets a list of tasks.

## ADR-0060 Desktop icons

Requested on 2026-11-26 with ADR-0058 and ADR-0059: icons on the desktop,
as Windows shows them. The shell's documentation listed them as missing.

**Context.** The background had a short menu and nothing else. Files
already has the rules for names, the Trash and the clipboard formats
(`boswas_apps/files`).

**Decision.**

- **What is shown:** the files and folders of the desktop folder
  (`XDG_DESKTOP_DIR` of `user-dirs.dirs`, else `~/Desktop`; at most 2,000)
  and the system icons chosen in Settings, Home, Trash and This device
  (the Trash by default), on the wallpaper of the primary output. They sit
  on a grid from the top left, column by column, the system icons first,
  then folders, then files; the cells are 76, 86 or 128 px wide for small,
  medium and large icons (32, 48 or 96 px) and grow with the text size. The
  folder is created when `user-dirs.dirs` names it (as xdg-user-dirs does),
  else with the first new item, paste or drop; a folder set to the home
  folder means no files are shown (xdg-user-dirs' way of turning one off).
- **Using them:** a click selects, Ctrl and Shift add, a drag on the
  background selects with a band; a double-click or Enter opens (folders
  and the system icons in Files, files with their default application by
  the shell's opener of ADR-0054); a drag moves icons, onto a folder into
  it and onto the Trash to the Trash; F2 renames in a field over the
  label; Delete moves to the Trash; Ctrl+C, Ctrl+X and Ctrl+V copy, cut
  and paste in the formats Files uses (`text/uri-list`,
  `x-special/gnome-copied-files`); Ctrl+A selects all, Ctrl+Shift+N makes
  a folder, F5 reads the folder again, the arrow keys move and typing goes
  to an icon by its name; the Menu key or Shift+F10 opens the menu.
- **The menus:** on the background View (large, medium or small icons;
  auto arrange; align to grid; show desktop icons), Sort by (name, size,
  item type, date modified), Refresh, Paste, New (folder, text document),
  Open in Terminal, Display settings, Personalise and All settings; on
  icons Open, Open with, Cut, Copy, Rename, Delete and Properties (Files,
  with the item selected); on a system icon Open and Properties.
- **Settings:** `[desktop]` of the compositor's configuration, the user's:
  `icons` (default `true`), `system_icons` (from `"home"`, `"trash"`,
  `"computer"`, in this order; default `["trash"]`), `icon_size`
  (`"small"`, `"medium"`, the default, `"large"`), `auto_arrange`
  (`false`), `align_to_grid` (`true`); unknown values are reported and
  replaced. Settings shows them as "Desktop icons" on Personalization >
  Themes. The View menu changes four of them in the user's
  `compositor.toml`, editing only the `[desktop]` table and refusing when
  the result would change anything else, and asks the compositor to
  reload.
- **Places:** while auto arrange is off, where icons were put by hand is
  kept in grid cells (fractions where they are not aligned), with the
  order of Sort by, in `$XDG_STATE_HOME/boswas/desktop-layout.json`
  (format in `docs/architecture/platform-contracts.md`). Once the folder
  has been shown, icons keep their places when new files appear; Sort by
  or another icon size makes them flow again.
- **Launchers:** a `.desktop` file on the desktop is started only when it
  is a regular file (not a link) owned by the user with the execute bit
  set, which Files sets with Properties > "Allow running this file as a
  program". Any other launcher opens as text, with a notice that says why.
- **Files are changed as Files changes them** (`desktop_files.rs`): names
  validated by Files' rules, free names found as Files finds them ("New
  folder (2)", "Holiday - Copy.png"), the Trash by the freedesktop.org
  specification as Files' `trash.py` (the info file made first with
  `O_EXCL`); nothing overwritten (`RENAME_NOREPLACE`, `O_EXCL`), nothing
  done through a symbolic link (a link is trashed, moved, copied and
  renamed as itself), no shell. An item on another drive is not moved to
  the Trash; a notice says so.
- **Drag and drop:** icons move within the desktop; files dragged in from
  other programs (a Wayland drag of `text/uri-list`) are copied into the
  folder, or moved when the other program asks for a move.
- **Thumbnails:** PNG and JPEG files show a picture, made by the shell on
  a worker thread and kept in memory only (not in `~/.cache/thumbnails`).
  The folder is watched with inotify; reading it and every change happen
  on worker threads.
- **The keyboard comes back to the desktop.** When a menu, a flyout or the
  rename field closes, the compositor gives the keyboard back to the
  desktop if it had it before (`shell/wm.rs`), so F2 or Delete work after
  a menu; windows get the focus as before.

**Why.**

- People coming from Windows keep files and launchers on the desktop and
  expect its menus, keys and Trash to behave as there.
- Files' rules, reused, mean the desktop and Files never disagree about a
  name, a copy or the Trash. A launcher can run any command; the execute
  bit set by the user in Files is the trust mark other desktops use too.

**Left out.**

- Dragging icons out of the desktop into Files or another program.
- Icons on monitors other than the primary one, a Trash per drive, and
  thumbnails of other kinds of file.

**Consequences.**

- The shell writes the user's `compositor.toml` (`[desktop]` only) and its
  own `desktop-layout.json`.
- When a drop from another program ends, that program may not learn that
  a move was done: a Qt test window reported "IgnoreAction" though the
  files arrived. Not investigated.
- **Verified:** the shell's tests (170 unit tests at the merge of this
  work) and the end-to-end test `tests/desktop.rs` with the real
  compositor and shell: Ctrl+Shift+N makes a folder, typing renames it,
  Delete puts it in the Trash with its info file. Unit tests for the
  launcher rule, names, free names, the Trash, copying and moving, the
  places file, the View menu's edit and the menus. Looked at live:
  selecting by click, Ctrl and band, tooltips, both menus, New > Folder
  with the rename field, F2, Delete, copy and paste ("Holiday -
  Copy.png"), a PDF opened by a double-click (in a stand-in Document
  Viewer), moving icons with their places kept, View > Large icons
  writing the setting and reloading, and a file dropped from a PySide6
  test window copied to where it was dropped; at 1920x1080 and 1366x768,
  100, 175 and 225 % text, both schemes, dark and light wallpapers.
- **Not verified:** real hardware; the clipboard and drag and drop with a
  real Files session; more than one monitor; the inotify watch on a
  network home folder.

**Revisit when** icons should be dragged into other programs, or appear on
every monitor.

## ADR-0061 Controls that only pretended now work

Requested on 2026-11-26: every control that does nothing should be fixed.
A read-only audit of the tree at 16ceea5 found sixteen controls that did
nothing or only pretended. This records the eight fixed in the
applications, Settings and the session; the shell's and the compositor's
items are listed at the end, for the round that is running now.

**Context.**

- "New window" (in the taskbar's menu, by the middle button, with
  Super+Shift+1 to 9, and Document Viewer's own "New Window" action) ran
  the program's plain command; most Boswas applications run once per
  session, so the open window only came forward.
- Photos' "Set as desktop background" wrote `wallpaper` into
  `compositor.toml`, and `appearance.toml`, which presets and Settings
  write, overrides it: after any theme or background chosen in Settings
  the background never changed, yet Photos said it had.
- The session exported `XCURSOR_SIZE=24` whatever the pointer size, so X11
  programs and programs that draw their own pointer kept 24 px.
- Privacy & security > Activity history cleared
  `~/.local/share/recently-used.xbel`, which no Boswas program writes; the
  applications' own recent lists stayed.
- Home and search promised brightness on Display; it was on Power &
  battery.
- Ethernet and USB only showed a state and a list.
- "Install printing support" could be refused: `cups-daemon` recommends
  `cups-browsed`, which the image pins out and the system helper refuses.

**Decision.**

- **New windows.** The toolkit has `fluent.NEW_WINDOW` (`--new-window`),
  `fluent.split_new_window()` and `run(..., multiple_windows=False)`. With
  `multiple_windows=True` a later start with `--new-window` builds one
  more window in the running program, deleted when it closes; otherwise
  the option is dropped and the window comes forward. A plain later start
  goes to the window that was active last (before: to the first, even if
  it was closed). Document Viewer (its windows share one store of recent
  documents) and Photos have several windows; Calculator and Archive
  Manager already start a window per start and accept the option; Snipping
  Tool accepts it and keeps one window. Files, Terminal, Text Editor,
  Photos, Document Viewer, Calculator and Archive Manager have `[Desktop
  Action NewWindow]` with `Exec=boswas-NAME --new-window` (Files and
  Terminal called it `new-window`; Document Viewer's ran the plain
  command). Clock, Calendar, Media Player, Weather, Task Manager, Camera
  and Snipping Tool keep one window and come forward; their manual pages
  say so.
- **Photos' background** goes into `[appearance] wallpaper` of
  `appearance.toml`, as Settings writes it: the colour mode and the rest of
  the file are kept, the change is atomic, a file the compositor would
  ignore is rewritten with the `[appearance]` values that can be kept,
  and a stale `wallpaper` in `compositor.toml` is removed (the result
  checked by parsing).
- **The pointer size for X11 and self-drawing programs.** `boswas-session`
  sets `XCURSOR_SIZE` from `[pointer] cursor_size` of the compositor's
  three files (the last that sets it wins, clamped to 16 to 96, a file over
  256 KiB skipped, 24 without one). When the size changes, Settings runs
  `systemctl --user set-environment XCURSOR_SIZE=N` and
  `dbus-update-activation-environment XCURSOR_SIZE=N` (fixed forms;
  failures ignored), and the Mouse pointer card says that open programs
  keep their size and X11 and self-drawing programs get the new one at the
  next sign-in.
- **Clear activity history** also empties the Boswas applications' recent
  lists in `$XDG_STATE_HOME`: Text Editor's `recent.json`, Document
  Viewer's `documents.json` (the recent list and the page and zoom kept
  per document), Media Player's `recent.json` and `resume.json`, Archive
  Manager's `state.json`. Each is rewritten in its application's format
  with its other settings kept; a missing file is skipped, a damaged one
  replaced by an empty list, a link never followed, and the page names a
  list that could not be cleared. The page lists every list with its
  count. Files and Photos keep no recent list.
- **Brightness** has its home on Display, between the monitors and night
  light, and stays on Power & battery; search for "brightness" leads to
  Display.
- **Ethernet:** a "Wired connection" section per adapter: IP assignment
  (automatic, or a manual IPv4 address with prefix length, gateway and DNS
  servers), DNS server assignment (automatic, or up to three IPv4 and
  three IPv6 servers), a Metered connection switch, and the properties
  (link speed, addresses, gateways, DNS servers, hardware address) with
  Copy. Changes run `nmcli connection modify uuid UUID` with a fixed set of
  properties (`ipv4.method`, `ipv4.addresses`, `ipv4.gateway`,
  `ipv4.dns`, `ipv4.ignore-auto-dns`, `ipv6.dns`, `ipv6.ignore-auto-dns`,
  `connection.metered`), each value checked with Python's `ipaddress`, and
  `nmcli connection up uuid UUID` when the connection is active.
- **USB:** a drive on a USB device has "Open in Files" (its mounted folder,
  else This PC) and "Eject": `udisksctl unmount`, `lock` (an open encrypted
  volume) and `power-off`, the steps Files takes through UDisks2. A drive
  with a file system mounted outside `/media` and `/run/media` (the live
  session's boot medium, for example) is never ejected. Control Center
  recommends `udisks2` and `dbus-bin`.
- **Printing:** `boswas-sysops apt-install` takes `--no-recommends` (first
  argument, once), which becomes `apt-get --no-install-recommends`; "Install
  printing support" and the optional features Printing and Print to PDF
  use it.

**Why.** Each control said it did something it did not, or did it where
nothing would see it. The fixes use what the system already has: the
toolkit's single-instance handshake, the file Settings already writes,
the session's environment, the applications' own files, NetworkManager
and UDisks2 through their command-line tools in fixed forms.

**Left out.** Manual IPv6 addresses and DNS over HTTPS on the Ethernet
page (Windows has both).

**Left for the round now running** (shell and compositor, from the
audit) *(done in ADR-0062, except Super+K)*:

- The shell's side of New window: "New window of X" in the taskbar's menu,
  the middle button, Super+Shift+1 to 9 and Start's Files button still
  run the plain command; they are to run the entry's NewWindow action
  (its id compared without case, `-` and `_`, so that Firefox's
  `new-window` counts) or `boswas-files --new-window`, and the menu is to
  stop listing that action twice. Programs the shell starts are to get the
  current `XCURSOR_SIZE`.
- The night light tile shows only whether night light is enabled, not
  whether it is active under a schedule, and gives no hint on outputs
  without gamma tables.
- The battery percentage in quick settings does nothing when clicked.
- No right-click menu on the Start button, the clock, the status button,
  Task View, the layout indicator and Start's search results.
- The volume and brightness keys on the login screen do nothing, and
  while the session is locked they change the level without showing it.
- The account picture chosen in Settings is not shown in Start, on the
  lock screen or on the login screen.
- Dark mode and the accent colour do not reach GTK programs and Firefox
  (`org.gnome.desktop.interface color-scheme` is not written).
- `[keyboard] numlock` is written by Settings and read by nothing.
- Windows shortcuts that are neither handled nor documented: Super+S, X,
  K, P, T, B, U and Home, Super+Alt+D, Super+Shift+Up and Down,
  Ctrl+Alt+Del.

**Consequences.**

- "Install printing support" no longer brings `avahi-daemon` and `colord`
  (`ipp-usb` on Ubuntu), which `cups-daemon` only recommends. Without
  `avahi-daemon` CUPS does not find printers on the network by itself, and
  the image's package lists do not name it. Even with it, the host firewall
  (inbound default drop, `security/firewall/nftables.conf`) drops the
  multicast DNS answers (UDP 5353) that discovery waits for, so finding
  network printers needs a firewall rule as well: a policy decision left for
  later. A printer added by its address (CUPS's own page) works without
  either. *(Decided in ADR-0067: CUPS, `avahi-daemon` and `ipp-usb` are on
  the image, and the firewall accepts mDNS answers and WS-Discovery
  replies from the local link only. "Install printing support" stays for
  systems where CUPS was removed.)*
- **Verified:** the toolkit (152 tests at the merge of this work, 148
  before), Control Center (716, 5 skipped), `boswas-sysops` (123, 121
  before), the applications (2,342 in 15 suites); the session's
  `cursor_size` under dash and mawk, and by a Control Center test that
  writes the size with Control Center's own writer; under PySide6 6.8.2.1
  the toolkit's `test_app`, Control Center's interface suites, Photos,
  Calculator, Archive Manager and Snipping Tool (Document Viewer cannot run
  there: no Qt PDF). In this sandbox's APT cache (Ubuntu 24.04, cups
  2.4.7) `cups-browsed` is only a recommendation of `cups-daemon` and
  nothing depends on it. Screenshots of Display, Power & battery,
  Ethernet with its IP dialog, USB, Activity history and Mouse pointer,
  whole windows in both schemes, were looked at (and caught a squeezed IP
  dialog and missing icons, corrected).
- **Not verified:** the real NetworkManager (the terse output of `nmcli`,
  and whether `ipv6.dns` and `ipv6.ignore-auto-dns` are accepted with IPv6
  turned off); real UDisks2 and polkit with a USB drive; a real systemd
  user manager and D-Bus activation environment; two windows of an
  application in a real session (activation is the compositor's
  decision); Debian 13's own metadata for cups 2.4.10.

**Revisit when** the shell's round has closed the items above, or Debian
13's `cups` needs what it now only recommends.

## ADR-0062 Shell controls that only pretended, and the Windows shortcuts

Follows ADR-0061, which fixed the items of the audit of 2026-11-26 in the
applications, Settings and the session and listed the shell's and the
compositor's for this round. Requested on 2026-11-26: every control that
does nothing should be fixed, and the Windows shortcuts people press
without thinking should work.

**Context.** The list at the end of ADR-0061:

- "New window of" in the taskbar's menu, the middle button,
  Super+Shift+1 to 9 and Start's Files button ran the program's plain
  command, which only brings a one-window Boswas application forward, and
  the taskbar's menu listed the application's own "New Window" action a
  second time. Programs the shell started kept the `XCURSOR_SIZE` the
  session started with.
- The night light tile showed whether night light was switched on, not
  whether the screens were tinted under a schedule, and gave no hint
  where no monitor can be tinted. The battery percentage in quick
  settings did nothing when clicked.
- The Start button, the clock, the network, volume and battery button,
  Task View, the keyboard layout indicator and Start's search results
  had no right-click menu.
- On the login screen the volume and brightness keys did nothing; while
  the session was locked they changed the level without showing it.
- The account picture chosen in Settings appeared nowhere in the shell.
- Dark mode and the accent colour did not reach GTK programs and Firefox.
- `[keyboard] numlock` was written by Settings and read by nothing.
- Super+S, X, K, P, T, B, U and Home, Super+Alt+D, Super+Shift+Up and
  Down and Ctrl+Alt+Del were neither handled nor documented.
- Start's search had no entry for Settings > System > Clipboard
  (ADR-0058).

**Decision.**

- **A new window** is the desktop entry's "new window" action: the
  `[Desktop Action ...]` group whose id, in lower case and without `-`
  and `_`, is `newwindow` (the Boswas applications' `NewWindow`, Firefox's
  `new-window`, `New_Window`); an entry without one runs its plain `Exec`,
  and an application with one window brings it forward
  (`crates/boswas-shell/src/apps.rs`). "New window of X" in the taskbar's
  menu, the middle button on the button of a running application,
  Super+Shift+1 to 9 while that application runs, and Start's Files
  button (`boswas-files --new-window`) open a window that way. The
  taskbar's menu no longer lists that action among the application's own
  actions; Start's menu of an application still lists all of them.
- **The pointer size for what the shell starts.** The compositor's
  `config` event carries `cursor_size` (`[pointer] cursor_size`), and
  every program the shell starts gets `XCURSOR_SIZE` set to it, so a size
  changed in Settings reaches programs started from Start and the taskbar
  at once. Until the first event the session's value stays.
- **Right-click menus** (`crates/boswas-shell/src/quicklinks.rs`, on the
  shell's menu code), each entry only where what it opens is installed
  (on the `PATH`). Settings pages open with `boswas-control-center --page
  KEY`, and a test checks every key against Control Center's catalogue
  (`catalog.py`).
  - Start's quick-link menu (the secondary button on Start, or Super+X,
    which chooses the first entry): Installed apps, Power options, System,
    Network connections, Disks (only where `gnome-disks` is installed),
    Terminal, Task Manager, Settings, Files (a new window), Search, Run,
    "Shut down or sign out" (Sign out, Sleep, Hibernate where allowed,
    Restart, Shut down, by the shell's existing power paths) and Desktop
    (show the desktop).
  - The clock: Adjust date and time, Notification settings.
  - The network, volume and battery button, one button for the three
    icons: Network and internet settings, Sound settings, Open volume
    mixer (the Sound page), and Power settings where there is a battery.
  - The Task View button and the taskbar's background: Task Manager,
    Taskbar settings.
  - The keyboard layout indicator: Language and region, Keyboard settings.
  - An application in Start and an application found by Start's search:
    Open, pin to or unpin from Start and the taskbar, Open file location
    (`boswas-files --select` with its desktop entry; without Files the
    entry's folder with its default application), Uninstall (Settings >
    Apps > Installed apps), then the application's actions. A settings
    page found by the search has Open, a command Run.
- **The battery percentage** in quick settings is a button that opens
  Settings > Power & battery.
- **Night light now** (`crates/boswas-compositor/src/nightlight.rs`). The
  tile shows whether the screens are tinted now (`active`). A click sends
  `night-light` with `active`: with a schedule, the choice holds until
  the schedule's next start or end and then the schedule decides again;
  a change of `[night_light]` in Settings ends it too; without a schedule
  the click is the session's switch, as before. The compositor sends the
  `night-light` event also when the schedule changes the tint. The event
  and the reply add `override` (a choice against the schedule holds) and
  `available`: some monitor's display controller has a gamma ramp (on the
  DRM back end; before any monitor is known it is assumed); the headless
  and nested back ends say `false`. Where night light is not available
  the tile is greyed and its tooltip says why. Tinting in the renderer
  instead was not chosen, to keep this round out of the drawing code.
- **The keys on the lock and login screens.** The lock screen and the
  login screen handle volume up and down, mute and brightness up and down
  themselves and show the level inside their own surface, centred above
  the hint, redrawing only that rectangle; the desktop shell ignores the
  keys while the session is locked, so a press counts once. The other
  media keys and microphone mute do nothing there.
- **Account pictures** (`crates/boswas-shell/src/accounts.rs`). Settings
  saves the picture as `~/.face` and hands it to AccountsService
  (`SetIconFile`), which keeps a copy in
  `/var/lib/AccountsService/icons/LOGIN` that every user can read. The
  desktop and the lock screen show the newest of that copy, `~/.face` and
  `~/.face.icon`; the login screen, which runs as another user, reads
  only AccountsService's copies of the people it lists. A file is used
  only when it is a regular file of at most 8 MB, decoded (PNG or JPEG)
  within 8192 pixels on a side, cropped to its centred square and kept as
  a round picture of 256 pixels; it is shown in Start's user button, on
  the lock screen and on the login screen (the large picture and the list
  of users). Without one the person glyph stays. Whether it changed is a
  `stat` when Start opens and when a lock or login screen starts.
- **Dark mode and the accent for GTK programs and Firefox**
  (`crates/boswas-shell/src/gsettings.rs`). They take the colour scheme
  from the settings portal, which `xdg-desktop-portal-gtk` answers from
  GSettings. At start and on every `config` event the desktop shell (not
  the lock or login screen) sets `org.gnome.desktop.interface`
  `color-scheme` (`prefer-dark` or `default`) and `accent-color`, the
  nearest of GNOME's accents (iris purple, azure blue, sky teal, mint
  green, sun yellow, coral red, orchid pink, slate slate). It runs
  `gsettings get` and runs `set` only for a value that differs, with fixed
  arguments, without a shell, on a thread of its own, and starts nothing
  when neither value changed since it last asked. A key the installed
  schemas lack (`accent-color` before gsettings-desktop-schemas 47) is
  skipped; without `gsettings` nothing happens. `boswas-desktop` depends
  on `libglib2.0-bin` (the `gsettings` program), `dconf-gsettings-backend`
  (so that the values are stored and seen by other programs) and
  `gsettings-desktop-schemas` (the schema); the package stage checks the
  three. *(Changed by ADR-0074: with them the shell writes
  `org.gnome.desktop.wm.preferences` `button-layout`,
  `:minimize,maximize,close`, and `boswas-desktop` makes it the default
  with a schema override.)*
- **`[keyboard] numlock`.** Num Lock is set when the session starts and
  whenever the setting changes; a reload that leaves the setting as it
  was keeps Num Lock as the user left it. The compositor presses and
  releases the Num Lock key through the keymap, so the light and the
  focused window follow. A reload with an identical keymap would reset
  Num Lock without telling the focused window (Smithay skips an identical
  keymap), so it is released before the keymap is applied and locked
  again after.
- **Shortcuts** (`crates/boswas-compositor/src/input.rs`, `winkeys.rs`,
  `projection.rs`; *since ADR-0071 these are the defaults of `[shortcuts]`,
  which a person can change, apart from Super+L and Ctrl+Alt+Del*); none
  is taken while the session is locked, none
  replaces an existing binding (Super+Shift+S still captures a region,
  Super+D still shows the desktop):
  - Super+S: Start with the keys going to its search box (event
    `search`).
  - Super+X: the quick-link menu at the Start button (`quick-links`).
  - Super+Alt+D: the calendar, which opens the notification centre
    (`calendar`).
  - Super+T: the keyboard on the taskbar's application buttons, again
    the next one; Super+B: on the notification area (the chevron of the
    hidden icons, else the first tray icon) (`focus-taskbar` with `area`
    `apps` or `tray`). The arrow keys and Tab move, Enter or Space press,
    Escape, any other key or a click elsewhere gives the keyboard back.
  - Super+Home: every window of the current desktop but the active one is
    minimised; again, they come back.
  - Super+Shift+Up: a floating window takes the full height of the usable
    area, keeping its width and place; Super+Shift+Down puts a stretched
    window back, else does what Super+Down does (a snapped or maximised
    window is restored, a floating one minimised).
  - Super+U: Settings > Accessibility (the compositor starts `[apps]
    settings`, with `--page accessibility` when it is Control Center).
  - Super+P: the projection flyout (`projection`, with the number of
    connected monitors and the mode now): PC screen only, Duplicate,
    Extend, Second screen only. Super+P again or the arrow keys move,
    Enter or a click takes the choice; with one monitor only PC screen
    only and Extend can be taken. The shell sends the trusted command
    `project`; the choice holds for the session on top of the
    `[outputs.NAME]` settings (nothing is written to a file) and over a
    reload. The PC's screen is the built-in panel (eDP, LVDS, DSI), else
    the first monitor by name; Duplicate puts every monitor at the same
    place of the desktop; the last monitor is never turned off.
  - Ctrl+Alt+Del: the security options (`security`), over the whole
    screen on the desktop: Lock, Sign out, Change a password (Settings >
    Accounts > Your info, at Your account), Task Manager (where
    installed), Cancel, and the power button at the bottom right; the
    arrow keys and Tab move, Escape cancels. Like Super+L it reaches the
    compositor also while a program has taken the other shortcuts (a
    remote desktop, a virtual machine). Not on the lock or login screen.
- **Start's search** finds "Clipboard" (Settings > System > Clipboard).

**Why.**

- Every one of these controls promised something it did not do, and
  Windows users reach for these keys and menus first. The Windows layout
  of each menu is kept, with Boswas's own pages behind the entries.
- An action id compared without case, `-` and `_` matches the Boswas
  applications, Firefox and Chromium without a list of programs.
- GTK programs and Firefox read the portal; writing the two GSettings keys
  the portal reports is the only way to reach them without a GTK theme.
  Reading first and writing only a difference keeps a `config` event from
  starting programs for nothing.
- A night light choice that holds until the schedule's next change is
  what Windows does; a choice that the next second of the schedule undid
  would look broken.
- The lock screen is the only surface while locked; the level has to be
  drawn there.

**Left out.**

- Super+K (Cast): neither handled nor documented; there is nothing to
  cast to. *(ADR-0071 reports what it would take; still not built.)*
- Switch user on the security screen: greetd cannot keep one session
  running while another person signs in. *(Changed by ADR-0071: Switch
  user on the security screen and in Start's account menu locks the
  session and starts a second greetd on another virtual terminal.)*
- Uninstall in Start's menus opens Installed apps and cannot go to the
  application: Control Center has no argument for that.

**Consequences.**

- The shell writes two keys of the user's GSettings database, and
  `boswas-desktop` pulls in GLib's tools, the dconf back end and GNOME's
  desktop schemas.
- The control socket's trusted side gained `night-light` with `active`,
  `project` and `projection`; the events `search`, `quick-links`,
  `calendar`, `focus-taskbar`, `projection` and `security`; `config`
  gained `cursor_size` (`docs/architecture/platform-contracts.md`). The
  public socket's commands are unchanged.
- **Verified:** on the branch of this work the desktop workspace's
  `cargo test --locked` passed 583 tests and ignored 6; on the merged tree
  with ADR-0063, 612 passed, none failed, 6 ignored; the release-only
  frame budgets of ADR-0056 passed; the static checks passed 82. New
  tests: the new-window action and its stand-in, every menu with the tools
  installed and missing, the page keys against the catalogue, the
  GSettings mapping and "only when different", the picture limits and the
  round crop, the security screen's choices and keyboard order, the
  projection choices, the taskbar's keyboard focus within the hover rule
  of ADR-0056, the level's place on the lock screen, the tile's
  explanation and the battery button, every new shortcut in the key
  table; end to end with the real compositor: Num Lock at start, after a
  change in Settings and over a reload, night light turned on now against
  a schedule and Settings ending it, every new shortcut's event reaching a
  subscribed client, Super+Home, Super+Shift+Up and Down, and `project`
  with one monitor. Run live on the headless compositor with the real
  shell, simulated services, injected input and logging stand-ins for the
  Boswas programs and `gsettings`: Super+X and Enter started
  `boswas-control-center --page installed-apps`; the clock's menu
  `--page date-time`; the battery `--page power`; Ctrl+Alt+Del > Change a
  password `--page users --section your-account`; Super+U `--page
  accessibility`; the middle button and Super+Shift+4 on a running
  application its new-window action; `gsettings` was only read, the light
  scheme already matching; Super+Shift+Up stretched a `foot` window to the
  full height and Down put it back; the volume key on the real lock screen
  showed the level; a `~/.face` picture appeared on the lock screen and in
  Start. Every menu and screen was looked at in pictures at 100 and 200 %
  in both schemes.
- **Not verified:** real hardware (the media keys, the Num Lock light,
  the gamma ramp check and the tint, the monitors switched by Super+P;
  the headless back end has one monitor, so Duplicate, Second screen only
  and several monitors did not run); GTK programs and Firefox following
  the scheme (only a stand-in `gsettings` ran), and whether Debian 13's
  GTK portal passes `accent-color` on; the real AccountsService picture
  path; Ctrl+Alt+Del through a real client that inhibits shortcuts (unit
  tests only); Rust 1.85 (the sandbox's toolchain is newer); the package
  build, lintian and the package stage.

**Revisit when** Control Center can open Installed apps at one
application, greetd can keep a session while another person signs in
*(a second greetd since ADR-0071)*, or monitors without a gamma ramp need
night light (a tint drawn in the renderer).

## ADR-0063 One glass system for the desktop, and live blur

Changes ADR-0036 (materials drawn from the wallpaper, no live blur) and
ADR-0057 (the shell and the compositor's own surfaces did not read
`material.glass`). Requested on 2026-11-26 with ADR-0057: "use glass
morphism on this UI, Windows style", an icon under the pointer that
grows "like macOS", and "create glass-morphism UI of the current UI so it
would feel better than macOS"; this is the shell's and the compositor's
part.

**Context.** After ADR-0057 the applications were Boswas glass, while the
shell drew the older materials of ADR-0036 (the wallpaper blurred under a
flat tint) and the compositor's own overlays (Alt+Tab, the window menu,
the snap layouts, Task View's strip) only their tint: three looks on one
screen. No surface showed the windows behind it, and Qt cannot ask the
compositor for a blurred backdrop.

**Decision.**

- **One glass, in `boswas-ui`** (`crates/boswas-ui/src/glass.rs`), a port
  of the toolkit's (`glass.py`): the tints and opacities of
  `material.glass`, the grain, the inner glow and the hairline, and the
  legibility rule: a tint's opacity in the token file is a minimum, raised
  in steps of 0.02 until text, secondary and muted text and the accent
  keep 4.5:1 on the darkest and the brightest parts of the backdrop, also
  on cards and under the hover and pressed layers. Kinds: the window
  backdrop, the taskbar, flyout glass (the flyout layer over the backdrop
  layer), cards and panes. A surface's backdrop is live blur, the blurred
  wallpaper, nothing (glass off: the opaque tint), or not known yet
  (opaque until it is). The shell and the compositor draw every glass
  surface with it.
- **Where, in the shell:** the window backdrop for Start, quick settings,
  the notification centre with the calendar, the widgets board, the
  clipboard and emoji panels, the projection flyout and the security
  screen; flyout glass for menus (the quick-link menus included),
  tooltips, notifications, the volume and brightness display, dialogs and
  window previews; the taskbar its own tint with a top edge only. Cards
  are glass, and a control under the pointer gets a brighter hairline.
  The lock screen and the login screen blur the wallpaper into glass
  behind the sign-in view, darkened from 0.42 in steps of 0.02 until
  white text keeps 4.5:1 on its brightest part (the picture is kept per
  size), with the user tile and the fields as glass. The lock screen's
  weather card keeps the acrylic of ADR-0051.
- **Live blur, on OpenGL ES only, through `ext-background-effect-v1`**
  (`crates/boswas-compositor/src/glass/`). The compositor offers the
  protocol to every client; a client receives no pixels, it only asks for
  a blur behind its own surface. The blur region is double-buffered
  surface state in surface coordinates, clipped to the surface; a NULL
  region, destroying the object or destroying the surface removes it with
  the next commit; a second effect object for one surface is a protocol
  error. The `blur` capability is sent when a client binds and again on
  every change, and is set only while the renderer blurs and glass is on.
  - **How:** the scene behind a region (its bounding box grown by the
    blur's reach, about three sigma, clipped to the output) is drawn at
    half resolution into a texture that is kept with a damage tracker of
    its own. Dual Kawase passes run only when that tracker reports
    damage: down to 1/2^n of the capture and back up to a quarter of the
    output's resolution, chosen to come close to the token's Gaussian
    (`blur` 80: sigma 40 physical pixels at scale 1). An element right
    behind the surface draws the result inside the region's rectangles,
    saturated by 1.3 and with its luminance kept within a band of the
    scheme (dark 0 to 0.07, light 0.6 to 1), like the luminosity layer of
    Windows' acrylic, so that translucent glass stays legible over any
    window. Its damage is what changed under the region, grown by the
    reach and cut to the region. Pictures of an area not asked for in
    3 seconds are dropped.
  - **Shape:** a region is rectangles. The shell describes a rounded panel
    row by row within its corner radius (a staircase), and its own
    anti-aliased translucent edge lies over the steps; the compositor's
    own overlays pass a radius and the shader cuts them round.
  - **The shell over live blur** draws only the tint and the grain, made
    legible over the two ends of the band, starts its glass clear (so its
    own shadow does not show through), and sends a region for each
    surface. The opacities then come to about 0.76 for panels and 0.9 for
    the taskbar in the light scheme, 0.62 and 0.72 in the dark one (as
    measured by the builder; the tests require at most 0.8 and 0.9).
- **pixman** (no hardware GPU, virtual machines; ADR-0045) does not blur
  and offers no capability. The shell then draws the blurred, saturated
  wallpaper under its glass, as the toolkit does.
- **The compositor's own surfaces.** Alt+Tab, the window menu and the snap
  layouts are flyout glass, with live blur behind them on OpenGL ES; on
  pixman their backdrop is the wallpaper, read back small through the
  renderer from the shell's background surface (480 pixels wide, at most
  every 750 ms and only when that surface changed; a change too small to
  see in a blurred picture keeps the old one). The compositor still
  decodes no picture file. Task View lies on the desktop blurred into
  glass (half size, with grain, faded in) and its strip is glass.
  *(Changed by ADR-0064: during the fade the blurred desktop and the
  darkening over it are one picture, made by pixman on a worker thread
  and kept for three minutes; at rest the two layers stay.)* The
  active window's title bar takes the `mica` material: the wallpaper under
  it, blurred and covered with the `mica` tint, made again when the window comes to rest
  somewhere else or the wallpaper changed; while it is dragged it keeps
  its picture.
- **Off:** `[appearance] transparency = false`, or a high-contrast desktop
  preset (`Current` in the `[Preset]` group of `$XDG_CONFIG_HOME/boswasrc`
  is `carbon`), makes every surface its opaque tint: no blur capability,
  no `mica` title bars. Both are read again on `reload-config`, which `boswas-preset
  apply` sends after writing that file, and the shell learns them from
  `transparency` and `high_contrast` in the `config` event.
- **Tokens:** `material.glass` gained `taskbar-tint` (`@chrome`) and
  `taskbar` (0.72), shared by both schemes because the token tests pin the
  keys of each scheme's table; its comment says where the shell's glass
  goes. The generated KDE colour schemes did not change.
- **Icons that grow under the pointer, in the shell**
  (`crates/boswas-shell/src/magnify.rs`), as in the toolkit (ADR-0057): on
  Start's tiles, the widgets board's cards, the clipboard panel's Pin and
  Delete and the emoji panel, the icon under the pointer (or with the
  keyboard focus while the pointer is elsewhere) grows to 1.4 times and
  its neighbours to 1.15, capped so that it stays in its cell (in Start
  about 1.28); it grows upwards, so labels never move; it eases over the
  fast duration (150 ms) with the decelerate curve, and only the cells
  still moving are drawn again. Reduced motion turns it off.

**Why.**

- One design across the shell, the compositor's own surfaces and the
  applications, from one token table and one legibility rule.
- Where a GPU draws, glass can show what really lies behind it, and a
  blur recomputed only on damage costs nothing on a still screen. pixman
  machines cannot afford a blur per change, so they keep the wallpaper.
- Over a white window, translucent glass with white text cannot keep
  4.5:1 at any tint short of opaque; keeping the blurred brightness
  within a band lets the tint stay translucent and the rule still hold.
- A standard protocol rather than an interface of the shell's own: any
  client can use it, the Qt toolkit later.
- Reading the wallpaper back from the shell's surface keeps picture
  decoding out of the compositor (ADR-0036).

**Left out.**

- Live blur for the Qt applications: the toolkit does not use the
  protocol yet and keeps the backdrop of ADR-0057.
- Blur with pixman.

**Consequences.**

- `BoswasRenderer` gained `blurs`, `blur_behind`, `draw_blurred` and
  `read_back` (pixman implements only the last), the output's elements a
  `Blur` kind.
- **Costs.** A still scene costs only the tracker's comparison per frame;
  a window moving under a flyout costs drawing its part again and one set
  of passes. Memory: a capture texture and its level textures per blurred
  surface. With pixman, measured on the build machine against the tree
  before (shell, p95 / p99 / worst in ms, pooled over 1920x1080 at 100 %
  and 2560x1440 at 200 %, each at 60 and 144 Hz): opening and closing
  Start 3.0 / 16.6 / 19.3 before, 6.9 / 13.9 / 26.5 after; hovering in
  Start 2.9 / 11.7 / 12.2 and 6.7 / 9.6 / 18.9 (the magnifier draws 680
  times where 205 were drawn, with fewer late frames, 112 where 161);
  quick settings 2.6 / 4.2 / 5.3 and 5.0 / 10.5 / 11.9; the notification
  centre 3.3 / 9.4 / 12.5 and 5.4 / 8.6 / 9.5; hovering on the taskbar
  median 1.6 and 1.5, p99 3.5 and 4.1. The compositor's frames did not
  change (Start opening p99 14.4 and 15.5). At 2560x1440, 200 % and
  144 Hz the taskbar's partial redraws are slower end to end (median 4.3
  where 2.8 ms); the cause was not found, and the next performance round
  takes it up. *(Answered by ADR-0064: with tiny-skia built without
  overflow checks and kept pictures blended in place, hovering on the
  taskbar costs the shell less than before glass, pooled over
  1920x1080 at 100 % and 2560x1440 at 200 %: median 0.7 ms and p95 1.6,
  where it was 1.7 and 3.3 before glass and 1.5 and 2.8 with it; which
  of the two changes removed the slowdown was not measured apart. With
  glass, the shell's 99th-percentile frames in Start, the flyouts, the
  taskbar, the snipping overlay and toasts are now below those before
  glass (a change of theme is not), and Task View's opening on pixman is
  back near its earlier cost.)*
- **Verified:** the desktop workspace's `cargo test --locked` on the
  merged tree (612 passed, none failed, 6 ignored), the static checks
  (82), the Qt toolkit (180) and the token tests (12). The OpenGL ES
  shaders ran in tests on Mesa's software rasterizer (llvmpipe) through
  EGL's surfaceless platform: the blur against a reference on the
  processor (at most 6/255 apart, not mirrored), nothing blurred again
  for a still scene and a change picked up, drawing inside the region's
  staircase only, the band darkening white and lifting a dark green to
  the light band's lower end while keeping it green (where EGL cannot
  give a renderer these two tests pass without running). Other new tests:
  the protocol's regions and double buffering, damage, reach and halved
  capture, legibility, the band and the grain, the high-contrast preset
  record, the magnifier's targets, caps and easing, the sign-in
  darkening, translucent glass without its own shadow, a taskbar hover
  that fills nothing again, a kept picture drawn in parts equal to one
  drawn whole. Contrast measured on screenshots (the darkest 1 % of the
  background, grain included), worst muted text: on pixman 6.7 to 7.9 in
  the dark scheme and 4.38 to 5.48 in the light one (the light taskbar's
  4.38 and 4.55 are for muted text it does not show; its clock is above
  13:1), live blur over bands of colour 4.40 to 5.38 light and 6.45 or
  more dark; body text above 4.6:1 everywhere. Looked at: every glass
  surface of the shell and the compositor on pixman in both schemes at
  100 and 200 %, and once each with transparency off and with the Carbon
  preset; live blur nested on llvmpipe under Xvfb at 1280x800 and 100 %.
- **Not verified:** a real GPU, the DRM back end, more than one output,
  rotated outputs; live blur at scales other than 100 %; an icon caught
  half-way through growing; clippy with Rust 1.85; XWayland windows
  asking for blur; turning glass off with a preset from Control Center
  in a running session (the code path is `boswas-preset apply`, which
  writes the record and then sends `reload-config`; it was not run). The
  package build with Rust 1.85, lintian and the package stage passed later
  with ADR-0064 merged (`verification.md`).

**Revisit when** the Qt toolkit asks for live blur, a real GPU shows what
the blur costs, or the end-to-end regression on the taskbar is found.
*(The taskbar: see ADR-0064.)*

## ADR-0064 No full-screen redraws for what appears in front, and slow work off the event loop

Follows ADR-0056 and takes on what it left out; answers the cost on
pixman and the slower taskbar that ADR-0063 left for this round; changes
ADR-0032 for one crate and ADR-0057 while a window is resized. The second
round on the report of 2026-11-26 ("Refresh rate is still laggy
sometimes and the performance of the compositor lags"): no visible hitch
anywhere a user goes in normal use.

**Context.** Measured as in ADR-0056 (release builds, the headless
compositor on pixman, the real shell and two `foot` windows, input
injected through the control socket, at 1920x1080 at 100 and 125 % and
at 2560x1440 at 200 %, at 60 and 144 Hz, each build run back to back
with the tree before this round), with new scenarios for the snipping
overlay, the flyouts opened one after another, a change of theme and the
lock screen:

- **Something appearing in front redrew the whole screen.** Smithay's
  damage tracker draws an element again whole when its place in the list
  of visible elements changes, and it counts that place from the front.
  A tooltip, a menu, a toast, a flyout or the pointer appearing in front
  of the windows moved the wallpaper and every window back by one place,
  and the whole screen was drawn again for one frame (about 13 ms at
  2560x1440 without a GPU) to show a tooltip. This is what kept the
  compositor's fades at 144 Hz and 200 % over the budget (ADR-0056). The
  invisible surface behind a flyout, and the dimming behind a dialog,
  added to it: one pixel of shared memory stretched over the screen,
  which pixman drew as a scaled picture and whose coming damaged the
  whole output.
- **The snipping overlay** drew the dimmed screenshot scaled over the
  whole screen at every step of a drag, compared the whole surface and
  copied the whole buffer (the shell's drawings: median 24.5 ms, p95
  43 ms).
- **The lock screen**, a new process, drew the default background and a
  translucent fill over the whole screen with tiny-skia before its first
  frame: 140 to 300 ms from the lock request to the screen. Reading the
  fonts is 10 to 25 ms of it.
- **Task View** drew its cards again whenever the selection or the
  pointer changed, so on every closing, and composed every plain card,
  which is mostly transparent, on every frame. With glass (ADR-0063) its
  blurred desktop reached pixman in RGBA order, which sends the twofold
  enlargement down pixman's slow generic path (p95 56 ms a frame), and
  the blurred desktop and the darkening over it were two translucent
  layers over the whole output, blended on every frame of the fade.
- **The preparation** of ADR-0056 ran in one block of 84 to 310 ms on
  the event loop; with glass, making Start's panel (shadow, fill from the
  blurred wallpaper, edges) was 30 to 97 ms of it, and every symbolic
  icon of a flyout was looked up at 1 to 2 ms.
- **tiny-skia under overflow checks.** The release profile's overflow
  checks (ADR-0032) keep tiny-skia's sixteen-lane arithmetic from being
  vectorised or inlined: a translucent fill of a 2560x1440 screen took
  40 ms.
- **Memory that freeing did not give back.** After a large block is
  freed, glibc raises the size from which it maps blocks on their own,
  so later large canvases come from the heap, which it keeps; letting go
  of the shell's canvases did not lower its resident size.
- **The toolkit's glass** (ADR-0057): a window made larger by hand got a
  new backdrop (3.7 to 8 ms at 200 %) at every 160-pixel step it crossed.

**Decision.**

- **Steady places** (`crates/boswas-compositor/src/steady.rs`). The
  elements in front of the windows (the pointer, Alt+Tab, the window
  menu, the snap layouts and the overlay and top layers; with a
  full-screen window, everything in front of it) are followed by
  spacers, one transparent pixel each where nothing opaque covers it,
  until 48 elements (`FRONT`) count as visible. The windows and the
  wallpaper keep their places, and only the spacers move. None are added
  when the opaque parts in front cover the whole output. The blur that
  live blur (ADR-0063) puts behind a translucent surface is inserted once
  the whole picture is known, after the spacers were counted; so that a
  blurred menu, tool tip or flyout in front does not move the windows back
  by one, the spacers are counted again afterwards and the extra ones
  taken out (`steady::rebalance`; a unit test checks it, no GPU ran it).
- **Surfaces that show nothing cost nothing.** The shell sends a surface
  of one colour stretched over the screen (the invisible one behind a
  flyout, which takes the click that closes it, and the dimming behind a
  dialog) as a `wp_single_pixel_buffer_v1` buffer, which the compositor
  already offered, and as a pixel of shared memory where it is not
  offered (`crates/boswas-shell/src/solid.rs`; at most eight colours are
  kept as buffers). The compositor leaves out of the picture a layer
  surface whose buffer is one fully transparent single pixel and that has
  no subsurface and no popup (`render.rs`, `shows_nothing`): its coming
  and going damages nothing, and it still takes the pointer.
- **The snipping overlay draws only what a drag changes**
  (`crates/boswas-shell/src/capture.rs`). The dimmed screenshot is made
  once and copied, not scaled, while the surface has the picture's size;
  a step of a drag draws again only the strips the selection's edges
  moved across, its size tag and the hint, through the partial redraw of
  ADR-0056, and the overlay redraws at the refresh rate. The selection
  shows the very pixels the capture takes, framed in white on whole
  device pixels (as many as the scale rounded, at a gap of half the
  scale rounded down). The compositor writes its screenshots as PNG
  with fast compression: it encodes while every output waits, and Print
  opens the capture view on that file.
- **The lock screen starts from the desktop's background**
  (`crates/boswas-shell/src/wallpaper.rs`). The desktop writes every
  background it draws to `$XDG_RUNTIME_DIR/boswas-shell-background`: a
  header (size, scheme, the wallpaper's path) and the drawing as it is,
  written on a thread beside the file and renamed over it, mode 0600,
  never through a link, at most 64 MiB of pixels (a 5K screen; a larger
  drawing is not shared). The lock screen reads it on a thread while it
  connects, never through a link, only as a regular file whose length is
  exactly what its header says, and makes every pixel opaque. It shows it
  while its output has that size and, for the drawn background, that
  scheme, and does not decode the wallpaper again when its configuration
  names the same picture. The login screen runs as another user and does
  not read it. The default background is drawn on up to four threads,
  the same pixels as before. The compositor's blank cover from the
  moment of locking until the lock surface arrives is unchanged
  (ADR-0028).
- **Faster drawing in `boswas-ui`**: a rectangle on the pixel grid is
  filled by the canvas itself, only within the clip and with tiny-skia's
  arithmetic, so a partial redraw of the lock screen (typing the
  password) no longer fills the whole screen; a picture laid on an empty
  canvas is copied; a kept picture laid on unscaled is blended in place
  over only the parts being drawn (`Canvas::blend_picture`); these three
  are tested pixel for pixel against tiny-skia. Overlapping parts of a
  clip are blended once, and pixels are converted for the buffers, and
  checked for opacity by the shell, two at a time.
- **Task View keeps what it drew**
  (`crates/boswas-compositor/src/shell/overview.rs`, `glass/mod.rs`). A
  window's card is kept in up to four looks (`CARD_LOOKS`: plain, under
  the pointer, selected, both), and a plain card is only its label strip.
  The blurred desktop goes to pixman in ARGB order, the output's, which
  pixman enlarges on its fast path; the pixels are the same. During the
  fade the enlarged blurred desktop and the darkening over it are one
  picture, drawn at Task View's opacity: pixman makes it on a worker
  thread (`task-view`) with a renderer of its own, once per wallpaper,
  output size and theme (30 to 40 ms at 2560x1440), and it is kept for
  the next opening; until it is there, the two layers are drawn. At rest
  both renderers draw the two layers as before: pixman's enlargement
  leaves the outermost pixels translucent, and there one layer rounds a
  level differently from two. OpenGL ES fades with the same picture. It
  is let go of three minutes after Task View last faded (`DARKENED_KEPT`)
  and made again at the next opening; with reduced motion none is made.
- **The preparation in slices** (`crates/boswas-shell/src/prewarm.rs`).
  One slice per turn of the event loop, only while nothing is drawn or
  moving and no flyout is open: for each of Start, quick settings and the
  notification centre, a corner that plans the panel and the icons not
  looked up yet, the same corner again once they are kept, then bands of
  96 logical pixels. A worker thread named `panels` makes the planned
  panel from a copy of the backdrop (`Backdrop::copy_for_work`) and the
  icons with the theme's loader; the slices wait for it. A click waits
  for one slice at most.
- **tiny-skia is built without overflow checks**
  (`[profile.release.package.tiny-skia]` in
  `packages/boswas-desktop/Cargo.toml`), as its own releases are: an
  exception to ADR-0032 for that crate alone. Its arithmetic wraps where
  upstream means it to, bounds are still checked, and our own crates and
  every other dependency keep the checks.
- **Memory given back.** The compositor starts the programs it trusts as
  the shell (the shell, the lock screen and the login screen) with
  `GLIBC_TUNABLES=glibc.malloc.mmap_threshold=262144`, unless its own
  environment sets `GLIBC_TUNABLES`: blocks of 256 KiB and more are
  mapped on their own and go back to the system when they are freed. The
  shell takes exactly that value out of its environment when it starts,
  so the programs it starts do not inherit it (a value the session set is
  passed on as before). Shadow pictures over 1 MiB are let go once the
  panels are made, and spare canvases and buffers (up to 64 MB at 200 %)
  three minutes after the last flyout, menu, dialog or capture view
  closed (`KEEP_SPARES`). No `malloc_trim` and no new `unsafe`.
- **The toolkit's glass waits for a pause in a resize**
  (`desktop/ui/qt/boswas_fluent/glass.py`): while a window resized by
  hand outgrows its backdrop, the new one is made once the size has
  stood still for 150 ms (`RESIZE_PAUSE`); until then the largest kept
  backdrop shows, centred, with its mean colour beyond it. At rest a
  window has the backdrop it had before.
- **Smaller:** the magnifier no longer searches, at every frame of its
  easing, for an icon that is not installed.

**Why.**

- The full-screen redraws came from the order of the elements and from
  an invisible stretched pixel, not from anything that changed. Keeping
  the order steady in the compositor helps every client, other
  programs' tooltips and menus included.
- The rest was work done again on every frame, on every lock or in one
  block: a background the desktop has already drawn, cards and layers
  that do not change during a fade, a preparation that only has to be
  finished before the user opens something.
- tiny-skia is written for builds without the checks, which cost it
  several times its speed; the bounds checks that guard memory stay.
- A file in the user's runtime directory needs no new protocol and keeps
  picture decoding out of the compositor (ADR-0036); the compositor's
  cover already hides the desktop until the lock surface comes, so the
  file only shortens that time.

**Left out**, measured and not fixed:

- The lock screen is not within one or two frames: 72 to 94 ms from the
  lock request to the screen at 1920x1080 and 107 to 117 ms at 2560x1440
  and 200 %. Loading only the fonts of the interface first was not done.
- Task View at 2560x1440, 200 % and 144 Hz: p95 12.0 ms against 10.9
  before this round, about 1 ms over; the fade still blends one
  translucent layer over the whole output. The first opening after the
  start or a change of wallpaper is slower than before this round while
  the darkened picture is made (its first frame 61 ms at 2560x1440 and
  50 ms at 1920x1080, where it was 48 and 23 to 28 ms).
- The compositor's memory after Task View: 148 MB at 2560x1440 and 200 %
  (117 MB with two layers), 134 MB once the picture is let go; the rest
  is probably glibc keeping freed memory, since the compositor runs
  without the mmap threshold.
- A change of theme: the shell's p99 is 30 to 37 ms, against 26 to 28 ms
  before this round.
- Not measured: the OpenGL ES path (the spacers, the single-pixel
  buffers and the darkened picture apply there too) and a real GPU, the
  DRM back end, more than one output; the time from input to commit
  during the preparation; resizing and scrolling Control Center and Files
  on a real compositor (only the toolkit's backdrop store was timed); the
  three-minute releases end to end; the lock screen's sign-in view.

**Consequences.**

- **The runtime file.** Any program of the user can write
  `$XDG_RUNTIME_DIR/boswas-shell-background` and so put a picture on the
  next lock screen. That is no boundary: the same program could set the
  wallpaper, and the lock is no boundary against a program that runs
  unsandboxed as the same user (ADR-0028). The file cannot unlock or
  show the desktop: the lock screen still asks for the password, a file
  that is not valid is ignored and the background drawn again, and the
  compositor's cover hides the desktop until the lock surface arrives.
  The file holds the drawn background and the wallpaper's path, takes the
  screen's pixels times four bytes of memory (the runtime directory is a
  tmpfs: 14.7 MB at 2560x1440, 8.3 MB at 1920x1080), and goes with the
  runtime directory when the user's last session ends.
- The PNG files the compositor writes (`screenshot` and `thumbnail`, so
  also the capture view's picture) are larger.
- The snipping selection lies on whole device pixels, also at fractional
  scales; its frame is crisp.
- The shell, the lock screen and the login screen run with
  `GLIBC_TUNABLES` set; the shell does not pass it on. Frame times with
  and without it were the same within noise (opening Start, compositor
  p95 5.6 to 5.7 ms with it, 5.1 to 5.4 ms without).
- An integer overflow inside tiny-skia wraps in release builds, as
  tiny-skia intends, instead of stopping the program.
- New log lines: under `boswas_shell::stats` at debug "flyouts drawn
  ahead of time in N ms, in M slices of at most X µs" (the line of
  ADR-0056, now with its slices) and "let go of N MB kept for flyouts",
  at trace one line per slice ("prepared ... in N µs"); under
  `boswas_compositor::stats` at trace "task view: a card drawn" and
  "task view: the strip drawn", at debug "task view: let go of the
  darkened desktop of OUTPUT".
- The compositor's tests use `wayland-protocols-wlr` (client side), a
  crate already in the lock file, as a development dependency.
- **Verified**, against the tree before this round, pooled over
  1920x1080 at 100 % and 2560x1440 at 200 %, each at 60 and 144 Hz
  (`docs/architecture/verification.md` has the table): opening and
  closing Start, compositor p95 9.6 → 5.7 ms and p99 14.4 → 8.3, frames
  over 6.9 ms 113 → 9, late frames 68 of 516 → 10 of 580; the flyouts in
  turn p95 8.6 → 4.7, late 79 of 1,249 → 12 of 1,316; dragging a
  snipping selection, the shell's median 24.5 → 0.5 ms and p95 43.1 →
  1.3; Task View p99 29.4 → 19.7 (at 1920x1080 and 144 Hz p95 6.4, within
  the 6.9 ms budget); a toast, the shell's p95 57.0 → 13.0; hovering on
  the taskbar, the shell's p95 3.3 → 1.6 (2.8 with glass before this
  round); the lock screen on screen 142 to 301 → 72 to 117 ms; the
  preparation in 24 to 31 slices of at most 2 to 4.5 ms instead of one
  block; the shell's resident size at 2560x1440 and 200 % 101 MB after
  the start and 119 MB after the flyouts (117.6 and 133.8 without the
  mmap threshold). Dragging, resizing and snapping windows did not
  change. Tests: the desktop workspace's `cargo test --locked` on the
  merged tree, in the package build with Rust 1.85 (release), 635 passed
  and 6 ignored, and 637 with the spacer and scheme fixes; on the tree
  before the Task View fold, 632
  passed, none failed, 6 ignored; the release-only budgets passed; the
  static checks 82; the Qt toolkit 181. New guards: a drag drawn in parts
  is exactly the whole drawing at 100, 125 and 200 % and small moves draw
  only strips, and the selection shows the captured pixels; end to end, a
  fully transparent layer surface adds no damage and still gets the
  pointer, a small surface appearing in front and going damages only
  itself, and Task View opened again draws no card or strip (each fails
  without its fix); the front's count with spacers; the preparation in
  slices, with no icon looked up on the event loop, the prepared Start
  identical to one drawn directly and, in release builds, no slice of
  Start's at 200 % over 8 ms; the
  shared background read back only when whole and valid and shown by the
  lock screen as the desktop drew it; the threaded background equal to
  the old one; the darkened desktop standing for the two layers with
  pixman (exact where opaque, within one level at the edges, at 100, 125
  and 200 %) and with OpenGL ES on Mesa's software renderer, and let go
  of after three minutes; the blurred desktop in ARGB order the same
  pixels; the memory setting for the shell's trust only and not passed
  on; the toolkit's backdrop made only after a pause and identical at
  rest. Screenshots before and after at 1920x1080 and 125 % and at
  2560x1440 and 200 % are identical but for the clock and a tooltip
  caught mid-fade; the snipping selection differs on purpose; Task View
  at rest is identical to the build before the single fading picture
  but for the clock, and with reduced motion it opens and closes in one
  frame and ends as the animated one does.
- **Not verified:** see Left out. The package build with Rust 1.85 and
  all its tests, lintian and the package stage passed on the merged tree
  (`verification.md`); the unit stage and the virtual machine were not
  run.

**Revisit when** a real GPU shows how the spacers and the fades behave
there, the lock screen has to come within a frame or two (the fonts of
the interface first), Task View at 144 Hz and 200 % matters (the
shell's wallpaper as XRGB, which pixman would copy instead of blending),
or the compositor's memory after Task View does (the mmap threshold for
the compositor too).

## ADR-0065 Work and school accounts: domain sign-in on the device, single sign-on for the dashboard

Changes ADR-0015 (no user identity), ADR-0024 (five new operations of the
privileged helper) and ADR-0030 (the login screen gains "Other user" and
expired passwords). Round 8 of 2026-12-06, on the request "fix all the
gaps of Boswas OS to industry top production level" after a buyer compared
Boswas OS with Windows 11 and refused it.

**Context.** The buyer: "Your docs say there is 'no identity provider, SSO,
OAuth/OIDC, user directory or account linking'. We run Entra ID, Intune,
Conditional Access and Autopilot. Boswas would be a second island with
local accounts and its own dashboard." Second in their list of the five
largest gaps: "Identity: sign-in with Entra ID, LDAP or another single
sign-on". Until this round a device knew its local accounts only, and the
Control Plane's dashboard knew only the API tokens of its own operators.

**Decision.**

- **Joining a domain** (Active Directory, Samba AD, Microsoft Entra Domain
  Services, FreeIPA) with Debian's realmd, SSSD and adcli, through five
  typed, polkit-checked operations of `boswas-sysops`
  (`boswas_sysops/realm.py`; the contract is
  `docs/architecture/platform-contracts.md`, section 1):
  - `realm-discover DOMAIN` and `realm-status` are read-only (polkit
    `yes`, no password); `realm-join DOMAIN USER [--computer-ou=DN]
    [--computer-name=NAME]`, `realm-leave DOMAIN` and `realm-permit DOMAIN
    all|none|listed user:N|group:N...` need an administrator
    (`auth_admin_keep`). Each runs the `realm` command (and `sssctl`,
    `systemctl`, `dpkg-query`) with a fixed argument list; the domain, the
    names, the organisational unit and the computer name are validated
    first.
  - **The joining account's password** is the first line of the helper's
    standard input, which `realm join` reads through a pipe and turns into
    a Kerberos ticket. The runner refuses a secret for any other command;
    the password is never in arguments, the environment, a message,
    `data` or `/var/log/boswas/sysops.log`, and is masked in
    `data.detail` should a tool print it. A failed join says why in plain
    words (`data.reason`: credentials, permission, clock, unreachable,
    packages, already-joined, unsupported, other).
  - **Active Directory joins use adcli only** (`--membership-software=adcli`).
    realmd lists `samba-common-bin` as required for every Active Directory
    domain; an adcli join never runs Samba's `net` (the lab below joined and
    signed in with it hidden), so it is not asked for and `samba-common-bin`
    and `python3-samba` stay off the image.
  - **What a join adds**, each file marked and removed by `realm-leave`
    only when it carries the mark:
    `/etc/sssd/conf.d/50-boswas-DOMAIN.conf` (0600): cached credentials,
    so that people who signed in before can sign in without the network
    (`cache_credentials`, `krb5_store_password_if_offline`; they never
    expire, `offline_credentials_expiration = 0`, and five failed offline
    attempts make the next one wait five minutes) *(changed after the
    security review, below: they work for `OFFLINE_SIGN_IN_DAYS` days,
    30 by default, and homes are always `override_homedir =
    /home/%u@%d`)*; for Active Directory
    `ad_gpo_map_interactive = +greetd, +boswas-lock`, so that SSSD's Group
    Policy logon check (left enforcing) treats the login and lock screens
    like the console's `login` ("Allow log on locally" of the domain
    decides), and the InfoPipe responder for the online check.
    `/etc/firefox-esr/boswas-sso.js`: Kerberos sign-in (SPNEGO) to web
    sites under `.DOMAIN` with the ticket from signing in, never
    delegating credentials *(changed after the review: `https://DOMAIN`,
    https sites only)*. `/var/lib/boswas/identity/domain.conf`
    (0644): the domain's name, for the login screen and Control Center.
- **A new package, `boswas-identity`** (`packages/boswas-identity`, built
  like the other Boswas packages, listed in
  `boswas-identity.list.chroot`). It depends on `realmd`, `sssd`,
  `sssd-tools`, `sssd-dbus`, `libnss-sss`, `libpam-sss`, `adcli`,
  `krb5-user`, `libpam-modules`, `libpam-runtime` and `boswas-sysops`, and
  suggests `freeipa-client` (Control Center offers to install it when a
  FreeIPA domain needs it). It ships `/etc/realmd.conf` (realmd never
  installs packages itself, SSSD is the client, the device reports itself
  as Boswas OS, the home of `user@domain` is `/home/user@domain`), the
  pam-auth-update profile `boswas-mkhomedir` (a missing home is created
  at the first sign-in with mode 0700, and only below `/home`; *after
  the review a home whose path contains `/..` is skipped*), and
  `/etc/pam.d/boswas-password` (`pam_sss` alone, then `pam_deny`).
- **Control Center, Accounts > Access work or school.** Without a domain:
  "Add a work or school account", Connect, a dialog for the domain, an
  account that may join devices, its password and optionally the
  organisational unit and the computer name. Join first runs
  `realm-discover`, offers Install for missing software (`apt-install`),
  then `realm-join` with the password on the helper's standard input (in
  `JobSpec.secret`, kept out of its text and comparisons). Joined: Check
  (`realm-status`), Who can sign in (everyone, listed users and groups,
  nobody) and Disconnect, each after a question. A card says what can be
  joined and why Entra ID accounts reach the device through Entra Domain
  Services. Showing the page reads `realm list` and `domain.conf`
  unprivileged and starts nothing privileged.
- **The login screen** (`crates/boswas-shell/src/otheruser.rs`, small
  hunks in `lock.rs`, `greetd.rs`, `pam.rs`, `main.rs`, `input.rs`):
  - **Other user** takes `name@domain`, `DOMAIN\name` and `.\name` (an
    account of this device) and passes on the name as the password
    database knows it (SSSD's `name@domain`); on a joined device the line
    under the fields says "Sign in to: corp.example.com
    (name@corp.example.com or CORP\name)".
  - The domain's people who signed in here before (their
    `/home/name@domain` folders, newest first) are listed after the
    device's own accounts: at most six, after at most eight local ones.
  - **An expired password.** greetd 0.10.3 never calls `pam_chauthtok`.
    The login screen recognises its `NEW_AUTHTOK_REQD`, asks for the new
    password twice, changes it unprivileged (as `_greetd`) through
    `/etc/pam.d/boswas-password`, which reaches SSSD only, so the domain's
    own password rules apply, and then signs in. The lock screen does the
    same as the signed-in user; before, it said "incorrect" for an
    expired password. An account of the device cannot change an expired
    password there: the service reaches SSSD only, and changing a local
    password needs root, so an administrator resets it.
- **Single sign-on for the dashboard** (`control-plane/boswas_cp/oidc.py`;
  routes and settings in `platform-contracts.md`, section 5): OpenID
  Connect, authorization code flow with PKCE (S256), any provider that
  signs ID tokens with RS256 (Microsoft Entra ID, Okta, Google, Keycloak).
  - **Checks:** the state is single-use, expires after ten minutes and is
    bound to the browser by an HttpOnly, Secure, SameSite=Lax cookie; the
    code is exchanged over verified TLS; the ID token's RS256 signature
    against the provider's keys, issuer, audience and `azp`, `exp`, `iat`,
    `nbf` (60 seconds of leeway) and nonce. RS256 is verified with the
    standard library (modular exponentiation and a comparison of the
    whole encoded block); nothing is signed or decrypted.
  - **Roles** come from a claim (`groups` or `roles`) whose values are
    mapped to viewer, operator or admin in the configuration; the highest
    mapped role wins, none means no access. Entra's "too many groups"
    answer is named, with the advice to map application roles.
  - **Sessions:** `bcs_...` tokens, kept in memory as SHA-256 hashes, 8
    hours by default (1 to 24), handed to the dashboard once through a
    two-minute HttpOnly, Secure, SameSite=Strict cookie that only `POST
    /api/v1/auth/oidc/session` reads, and sent as bearer tokens like
    operator tokens; signing out revokes them. A restart signs everyone
    out.
  - **The client secret** comes from systemd's credential store
    (`ImportCredential=boswas-cp.oidc-client-secret`, root only), else a
    file only root and the service's group may read; it is never in
    `control-plane.conf`.
  - **The local operator tokens stay** as the break-glass access when the
    provider cannot be reached. Sign-ins are audited (`OPERATOR_CHANGED`,
    `signed-in`) and so are refusals (`SECURITY_EVENT`,
    `sign-in-refused`, with the reason's code only); refusals count
    towards the existing throttle per address. *(Changed after the security
    review, below: the actor is `oidc:NAME#REF`, REF a hash of the issuer
    and subject, which the signed-in event records; pending sign-ins are
    limited per client, the oldest pushed out, instead of refused when the
    table is full.)*
- **Microsoft Entra ID sign-in on the device: the recommendation.** What
  Debian 13 has: realmd 0.17.1, SSSD 2.10.1 (whose `sssd-idp` package is
  only FreeIPA's external-provider plugin), freeipa-client 4.12.4,
  python3-msal. It has no Himmelblau, no Intune agent or identity broker,
  and no SSSD `idp` provider (that came upstream after 2.10).
  - **Now: Microsoft Entra Domain Services,** joined like any Active
    Directory domain (implemented and tested above). People sign in with
    their Entra name and password and get Kerberos single sign-on; the
    supply chain is Debian's alone. Its limits: an Entra Domain Services
    subscription, password hash synchronisation must be on (cloud-only
    users change their password once before it reaches Domain Services),
    and no MFA, Conditional Access or Intune compliance at the device's
    sign-in.
  - **Later, after a security review:** Himmelblau rebuilt reproducibly by
    Boswas (a real Entra join, MFA and Hello PIN, but root daemons that
    talk to Microsoft with a third-party crate tree); or SSSD's `idp`
    provider once Debian has it; or Red Hat IdM with Entra as its external
    provider (Debian's freeipa-client can join it), for which the login
    screen would first have to show PAM's information messages and
    visible prompts, which it does not.
  - **Rejected:** Microsoft Intune for Linux (Ubuntu and RHEL only, from a
    proprietary repository).

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| winbind | Two clients for one job; SSSD is realmd's default and covers Active Directory and FreeIPA |
| realmd's D-Bus API | The `realm` command takes the password on standard input; the D-Bus path would put it in a D-Bus message |
| Letting realmd install packages (PackageKit) | PackageKit is pinned out of the image; software comes through `apt-install` after the person agreed |
| Debian's own mkhomedir profile | Off by default, homes 0755, and it would create homes outside `/home` (such as `/nonexistent` for `nobody`) |
| An SSSD `conf.d` file shipped in the package | systemd's `ConditionDirectoryNotEmpty` would then start SSSD on every device, where it fails without a domain |
| `samba-common-bin` as a dependency | About 90 MB more, not used by an adcli join |
| `python3-jwt` or `python3-cryptography` for the ID token | A new dependency tree on the Control Plane (ADR-0017); one signature algorithm needs a few lines of the standard library |
| A cookie-authenticated dashboard API | Cross-site request forgery; the dashboard keeps sending bearer tokens |
| Sessions in the database | Kept in memory: nothing to steal from a backup, at the price of signing everyone out on a restart |

**Left out.**

- Zero-touch enrolment like Autopilot: the device agent already takes
  `boswas-device enroll --token-file` with `CONTROL_PLANE_URL` and
  `CONTROL_PLANE_CA`; the installer or the first boot reading an
  enrolment file from the medium, and a one-shot enrolment unit, are not
  built.
- Multi-tenant Entra issuers (`/common`, `/organizations`) for the
  dashboard: one tenant's issuer only.
- Browsing Kerberos file shares in Files: Files lists mounted CIFS volumes
  and does not browse `smb://`; `cifs-utils` with `pam_mount` or autofs
  would be the follow-up.
- `realm-leave` keeps the computer account in the directory (an
  administrator deletes it there), and the domain users' home folders stay
  on the device.
- `boswas-identity` is in its own package list but not yet in
  `boswas-os`'s dependencies or `boswas-components.list.chroot`.
- MFA, Conditional Access and Intune compliance at the device's sign-in
  (see the recommendation).

**Consequences.**

- **Security review (internal, round 8).** After batch A was merged, three
  reviewers of the project read its code (`git diff 7d353db 0fb784b`,
  ADR-0065 to ADR-0069) for real vulnerabilities, and two more workers
  confirmed every finding against the code and fixed it, each with a
  regression test that fails on the code before the fix. No outside party
  took part: this is not an external review or a penetration test.
  In this record's area nothing was critical, high or medium; six low
  findings and a note:
  - **Low, single sign-on could be blocked without credentials:** `GET
    /api/v1/auth/oidc/start` needs none, and 1,000 starts filled the table
    of pending sign-ins, after which every real sign-in got `BUSY`.
    Fixed: at most 10 pending sign-ins per client (an IPv4 address or an
    IPv6 /64), the client's oldest pushed out; the table holds 10,000 and
    drops its oldest when full; nobody is refused. **Remaining:** an
    attacker with very many addresses who makes more than 10,000 starts
    within someone's sign-in time makes that person start again.
  - **Low, the audit trail named single sign-on users by claims they can
    edit:** two people with the same display name were one actor. Fixed:
    the actor is `oidc:NAME#REF`, REF being the first 16 hex digits of the
    SHA-256 of `issuer#subject`, and the signed-in event records the issuer
    and the subject.
  - **Low, `realm-join` trusted the domain name the domain controller
    reported:** a rogue or spoofed controller could put an option such as
    `--install=/x` into root's `realm join` arguments, or have a domain
    other than the typed one joined (proved with a stand-in runner).
    Fixed: discovered and listed names are validated (the domain, the
    realm, the server software), the discovered domain must equal the typed
    one (else `NOT_ALLOWED` and nothing changes), `realm join` gets the
    validated typed name, and listed names must pass the user and group
    rules before `realm permit --withdraw`. Typing a controller's host name
    instead of the domain is now refused with a message naming the domain.
  - **Low, Firefox offered Kerberos tickets to plain-http sites of the
    domain,** which someone spoofing DNS could relay to another Kerberos
    service. Fixed: `network.negotiate-auth.trusted-uris` is
    `https://DOMAIN`. **Remaining:** the matching syntax was taken from
    memory of Firefox's source and its enterprise-policy example, not run in
    Firefox; if it is wrong, single sign-on fails closed.
  - **Low, home folders:** the mkhomedir profile's `/home/*` also matched
    `/home/../etc/x`, and a home directory attribute from the directory was
    honoured, so a rogue controller could have a user-owned folder created
    outside `/home`. Fixed: the SSSD drop-in sets `override_homedir =
    /home/%u@%d` and the profile skips any home matching `*/..*`.
    **Remaining:** tested with glob matching that stands in for the PAM
    stack, not with real PAM.
  - **Low (a design choice), cached domain credentials never expired
    offline,** so an account the domain disabled kept signing in on a device
    kept offline. Fixed: `/etc/boswas/identity.conf` (a conffile of
    `boswas-identity`), `OFFLINE_SIGN_IN_DAYS="30"`, written to SSSD's
    `offline_credentials_expiration` when the device joins; 0 means no limit,
    as Windows' cached sign-ins; an invalid value means 30 with a warning.
    Thirty days, because a disabled account then stops working within a
    month on a device kept offline, while people who reach the domain at
    least monthly, in the office or over a VPN, never notice (Windows has
    no age limit; a one-day limit is too strict for laptops).
    **Remaining:** `krb5_store_password_if_offline` stays, so the password
    is in the user's kernel keyring while offline; the value applies only
    when the device joins, and it is not a signed-policy setting yet.
  - **Note, the joining account's password stayed in Control Center** after
    the join (`JobController.last`, for Try Again). Fixed: the finished job
    is kept without its secret and without Try Again, and the discovery
    step no longer holds the password. **Remaining:** the password is in the
    open dialog's box and in the running job until it ends, by design.
  - The renewal race and the key comparison the same reviewer found are in
    ADR-0069.
- **New privileged paths:** five sysops operations, one polkit action
  each. The two read-only ones run without a password for the active
  session, and `realm-discover` sends DNS and LDAP queries to whatever
  domain the person typed. `realm-join` changes SSSD, NSS, PAM
  (through realmd) and Kerberos configuration and creates a computer
  account in the directory, with its Kerberos keys in a root-only keytab
  (adcli's).
- **New secrets and where they live:** the joining account's password
  passes through the helper's memory and the pipe to `realm` only. SSSD's
  cache of the credentials of people who signed in (root-only, in SSSD's
  database) never expires, so a stolen laptop's cache can be attacked
  offline as on Windows *(after the review it works offline for
  `OFFLINE_SIGN_IN_DAYS`, 30 days by default; the cache itself can still
  be attacked offline)*; guessing at the device is slowed to one try per
  five minutes after five failures. The dashboard's client secret is in
  systemd's credential store; session tokens exist only as hashes in the
  Control Plane's memory.
- **New outgoing traffic:** DNS, LDAP and Kerberos from the device to the
  domain's controllers once joined (and for discovery); HTTPS from the
  Control Plane to the provider's discovery document, keys and token
  endpoint. No new listener on the device; the Control Plane's new routes
  are on its operator port only.
- **Sign-in rights:** Group Policy logon rights stay enforced; the login
  and lock screens are mapped as interactive logons. Firefox offers
  Kerberos only to `.DOMAIN` sites and never delegates *(after the review:
  only to https sites of the domain)*. Domain homes are 0700 and only
  below `/home` *(after the review always `/home/user@domain`, whatever
  the directory says)*.
- **The login screen** runs PAM's password change as `_greetd` through a
  service that reaches SSSD only; nothing else changes about its
  privileges.
- **Verified:** on the merged tree (0fb784b) `boswas-sysops` 149 tests
  (the realm operations with stand-ins of `realm`, `sssctl`, `systemctl`
  and `dpkg-query`), `boswas-identity` 8, Control Center 791 (6 skipped),
  the Control Plane 102 (25 OIDC tests against a stand-in provider over
  HTTPS with openssl-signed tokens: every refusal, wrong audience, issuer,
  nonce, algorithm and key, expired tokens, reused states, the hand-off),
  the desktop workspace 725 passed, none failed, 11 ignored (the login
  screen's Other user, the name formats, the listed domain users and the
  password change through `pam.rs`), `cargo +1.85.0 check --locked
  --workspace --all-targets` clean, the static checks 88. **A real Samba
  AD lab** (the identity worker, in this container): a Samba 4.19 domain
  controller from the Ubuntu archive and a client, each in private
  namespaces with their own `/etc`, driven through the real sysops code:
  `realm-discover`, `realm-join` (a wrong password reported as "The user
  name or the password is not correct."), `realm-status` (reachable,
  online, cache time), all four `realm-permit` modes and `realm-leave`
  worked, and the password never appeared in the log. Through greetd's
  PAM stack `alice@...` and `BOSWAS\alice` signed in, the home was created
  0700 with 0600 files, the sign-in produced a Kerberos ticket that opened
  the controller's `netlogon` share; the lock screen's PAM service let the
  user in online and with the controller stopped (cached credentials) and
  refused wrong passwords and never-seen users offline; the expired
  password was changed through `boswas-password` as uid 65534, and by the
  shell's own `pam.rs` as uid 65534. The lab found four things now in
  the code: Group Policy refused greetd and the lock screen until they
  were mapped, an adcli join needs no `samba-common-bin`, `realm permit`
  needs `--realm=DOMAIN` and `user@domain`, and the online check needs
  InfoPipe. The packages installed for the lab were purged and the
  container's NSS and PAM restored. After the review's fixes, on the
  merged tree of the second batch (1026162): `boswas-sysops` 194,
  `boswas-identity` 10, the Control Plane 121, Control Center 826 (6
  skipped), the static checks 88; the reviewers' proofs (a stand-in runner
  given a hostile domain name, 1,000 sign-in starts without credentials,
  two accounts with one display name) are tests now and pass.
- **Not verified:** a FreeIPA join (no IdM server here; `freeipa-server`
  is not in Debian 13); Firefox's Negotiate sign-in itself (only the
  ticket and an SMB share with it); the login and lock screens on a real
  boot; the dashboard in a browser (its script passes `node --check` and
  the static tests); multi-tenant issuers; the package build, lintian,
  the package stage, the image build and any boot. *(Since ADR-0072 the
  package build, lintian, the package stage and the image build have run,
  and the image requires `sssd` and `realmd`; in its boots a local
  account signed in at the login screen. No domain was joined on the
  image.)*

**Revisit when** Debian ships SSSD's `idp` provider or Himmelblau (Entra
ID sign-in with MFA), the login screen shows PAM's messages (IdM with an
external provider), or a fleet needs zero-touch enrolment.

## ADR-0066 Network sign-in, VPNs, Bluetooth pairing and choosing a screen to share

Changes ADR-0035 (a pairing agent that could show and ask for nothing;
enterprise Wi-Fi refused), ADR-0037 (screen sharing of the first monitor,
no chooser) and ADR-0049 (VPNs that ask for a secret left out). Round 8 of
2026-12-06 (see ADR-0065).

**Context.** The buyer: "Office Wi-Fi (802.1X): cannot be set up from the
desktop. VPN that asks for a password or one-time code: cannot connect
from the desktop (nothing asks for the secret). Bluetooth devices that need
a PIN: cannot be paired. Screen sharing shares only the first monitor."
All four were documented limits: the desktop had no secret agent for
NetworkManager, the pairing agent declared that it could neither show nor
ask for a code, and xdg-desktop-portal-wlr ran without a chooser.

**Decision.**

- **The shell is NetworkManager's secret agent**
  (`crates/boswas-services/src/secrets.rs`; the desktop shell only, not the
  lock screen, the login screen or Settings' bridge). It registers as
  `org.boswas.shell` with the VPN-hints capability and answers only the
  current owner of `org.freedesktop.NetworkManager`. NetworkManager asks
  it for what a connection lacks: Wi-Fi passphrases (WPA, SAE, WEP, LEAP),
  an 802.1X user name and password or a key's passphrase (from
  NetworkManager's hints where it gives them), the secrets of the
  OpenVPN, vpnc and L2TP plugins and one-time codes, a WireGuard private
  key, a mobile broadband PIN. Without NetworkManager's "allow interaction"
  flag it answers NoSecrets at once.
  - **The prompt** (`crates/boswas-shell/src/netprompt.rs`) is a glass
    dialog like Windows' network sign-in: the network's or VPN's name,
    the fields asked for, show password, "Remember my sign-in info",
    progress and errors. One at a time, up to eight waiting; NetworkManager's
    `CancelGetSecrets`, the person's Cancel, three minutes without an
    answer and NetworkManager restarting each end a request. It is refused
    at once while the session is locked, while another dialog is open or
    when the shell is not on the desktop, and locking closes it
    (`connect.rs`).
  - **Where secrets are kept is NetworkManager's.** The image has no
    keyring, so the agent stores nothing itself: "Remember" changes the
    secret's flag in the profile, 0 (NetworkManager keeps it, readable by
    administrators only) or 2 (asked every time), and only once the
    connection is up, because NetworkManager 1.52 ends an activation whose
    profile changes during it. The copies the agent makes are wiped; the
    copy inside the D-Bus reply belongs to zbus and is not.
  - **OpenConnect** (Cisco AnyConnect and compatible servers, GlobalProtect,
    Pulse, Fortinet, F5 and others) signs in without the plugin's GTK
    dialog: the agent runs `openconnect --authenticate --passwd-on-stdin
    --protocol=P --user=U -- GATEWAY` (`vpnauth.rs`; *with `--non-inter`
    since the review, below*) with a cleared
    environment, the password and one optional second code on its
    standard input, the server's certificate checked against the system's
    authorities, at most 90 seconds, and hands NetworkManager the cookie,
    gateway, certificate fingerprint and address it prints.
- **Enterprise (802.1X) Wi-Fi from quick settings.** Access points carry an
  `enterprise` flag (WPA3-Enterprise 192-bit recognised); choosing one opens
  a sign-in: PEAP or TTLS with MSCHAPv2, PAP or GTC inside, the server
  certificate checked against the system's authorities with a domain to
  match *(required since the review, below: at least two labels)*, or
  "Don't check" with a warning, an anonymous identity, and a link
  to Settings for certificate files and smart cards. The service builds the
  profile (`profile.rs`).
- **Control Center** (`nmprofiles.py`, `ui/settings/netprofiles.py`):
  - **Wi-Fi:** an enterprise network opens the 802.1X dialog (PEAP, TTLS,
    or TLS with a user certificate; CA from the system, a file, or not
    checked with a warning; domain; anonymous identity); a saved one has
    Edit. *(After the review: the system's authorities only with a domain,
    and Edit keeps the saved CA certificate unless the person chooses
    another, by sending `{"keep": true}`.)*
  - **Ethernet:** an "802.1X authentication" card, Set up or Edit, saved
    over the adapter's existing profile (its Ethernet setting kept).
  - **VPN:** "Add VPN" for OpenConnect, L2TP/IPsec with a pre-shared key,
    Cisco IPsec (vpnc) and OpenVPN with a user name and password, beside
    "From a file" (WireGuard and OpenVPN, as before) and Edit. The page no
    longer says that the desktop cannot ask for secrets.
  - **Profiles are saved through the bridge** (`profile-save`, answered by
    `profile-saved`), never with `nmcli`, so that no secret reaches a
    command line. The bridge accepts only allowlisted settings and keys,
    each with its type and check, never `connection.permissions` or the
    UUID, and reads certificate and key files itself: as the user, without
    following a link, regular files of at most 256 KiB that are PEM, DER or
    PKCS#12 by their structure; NetworkManager gets their bytes and keeps
    them in its own storage. Editing reads the 802.1X and VPN settings
    back with `nmcli`'s terse output; secrets are never read.
- **The shell is BlueZ's interactive default agent** (`bluetooth.rs`,
  `crates/boswas-shell/src/btagent.rs`), with the capability
  `KeyboardDisplay`: it asks for a PIN or passkey, shows one, compares
  numbers ("Does this code match the one on the device?"), and asks
  before authorising a device or a service. Only BlueZ may ask; a second
  request while one is shown is refused; an unanswered one ends after 60
  seconds; a device the person declined is refused without a question for
  20 seconds; a device the person agreed to is marked Trusted. "Pair" or
  "Allow" without a typed code is never the default button and works only
  after the dialog was visible for 0.7 seconds, like the capture question.
  *(Changed after the review: allowing a service no longer trusts the
  device, only pairing does; pairing and the other dialogs someone else
  opens drop typed keys for their first 0.7 seconds; at most three
  requests nobody asked for are shown a minute, from all devices
  together.)*
  A toast says when a Bluetooth device connected after pairing. Settings'
  bridge registers no agent, so pairing started from Control Center's
  "Add device" is answered by the shell's dialog.
- **Choosing a screen to share.** xdg-desktop-portal-wlr's chooser is the
  shell: `chooser_type=dmenu`,
  `chooser_cmd=/usr/libexec/boswas/boswas-shell --choose-output`
  (`session/xdg-desktop-portal-wlr.conf`). The portal writes the monitors
  it can share to that program's standard input; the program asks the
  running shell over the session bus (`org.boswas.ScreenChooser1`,
  `crates/boswas-services/src/chooser.rs`), the shell shows "Choose a
  screen to share" (a map of the monitor layout and a list with each
  monitor's name, model and size; `crates/boswas-shell/src/chooser.rs`),
  and the program prints the answer: one of the names it was offered, or
  nothing. One question at a time, 120 seconds. The compositor's own
  capture question (ADR-0037) still follows for the program that
  captures.
- **Quick settings** gains, once there is a VPN profile, a VPN tile (a
  drawn shield; it disconnects the VPN that is on or connects the first)
  and a VPN page that connects and disconnects each profile.
- **Packages** (`boswas-connect.list.chroot`, checked against Debian 13):
  `wpasupplicant` (NetworkManager only recommends it), and the VPN
  plugins without their GNOME parts: `network-manager-openvpn`,
  `network-manager-openconnect` with `openconnect`,
  `network-manager-vpnc`, `network-manager-l2tp` (which brings strongSwan
  or Libreswan and xl2tpd). WireGuard is built into NetworkManager.
- **The shell's accessibility tree** (ADR-0068) names the four connection
  dialogs by their question: the secret prompt, the enterprise sign-in,
  pairing and the screen chooser (added after the two pieces of work were
  merged, with a test).

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| The VPN plugins' GNOME dialogs (`network-manager-*-gnome`) | They bring GTK 3, GTK 4 and libnma, and WebKit for OpenConnect, and draw their own windows outside the desktop's dialogs |
| gnome-keyring, so that the agent could keep secrets itself | A second secret store with its own unlock; NetworkManager's system storage (readable by administrators) or "ask every time" cover the cases |
| Building profiles with `nmcli` | Secrets would be on a command line |
| A Qt or toplevel window for the screen chooser | Only the shell may draw overlays and take the keyboard for a question (ADR-0037) |
| Changing a secret's flag while the connection starts | NetworkManager 1.52 ends the activation |

**Left out.**

- **Sharing one window:** xdg-desktop-portal-wlr 0.7.1, the version in
  Debian 13, captures through wlr-screencopy, whole outputs only; what the
  compositor might offer does not change that.
- **OpenConnect sign-ins beyond a password and one code:** group selection,
  single sign-on or web sign-in and token-generator setups fail. The
  plugin that does them (`network-manager-openconnect-gnome`) needs GTK and
  WebKit.
- **Agent-owned secrets:** without a keyring "Remember" always means
  NetworkManager's own storage.
- `openconnect` and `wpasupplicant` in `boswas-desktop`'s Recommends (they
  are in the image's list).
- The chooser's monitor icon: the installed icon theme has no
  `video-display-symbolic`, and a placeholder square shows. *(Wrong, and
  changed by ADR-0073: Boswas Prism has that icon; the placeholder showed
  where no icon theme with it was installed, as for these pictures. The
  chooser and the capture question now draw the shell's own monitor
  glyph.)*

**Consequences.**

- **Security review (internal, round 8).** After batch A was merged, three
  reviewers of the project read its code (`git diff 7d353db 0fb784b`,
  ADR-0065 to ADR-0069) for real vulnerabilities, and two more workers
  confirmed every finding against the code and fixed it, each with a
  regression test that fails on the code before the fix. No outside party
  took part: this is not an external review or a penetration test.
  In this record's area:
  - **High, 802.1X with the system's authorities and no domain** accepted
    any certificate a public authority signed for anybody: a look-alike
    network with a free certificate received the MSCHAPv2 answer, or the
    password with PAP or GTC, and with "Remember" (on by default) the saved
    profile gave it away whenever the attacker was in range. Fixed: the
    system's authorities are accepted only together with a domain of at
    least two labels, checked in the shell's sign-in (Connect stays off; the
    field says "(required)"), in the services' profile check, in Settings,
    and as a backstop for every profile Settings sends; a CA file without a
    domain still works. **Remaining:** profiles saved before the fix (only
    possible with the unreleased batch A) keep connecting until they are
    edited; profiles made with `nmcli` or other tools are not checked.
  - **Medium, editing a saved 802.1X profile in Settings dropped its CA
    file and domain** (Settings cannot read the stored certificate back and
    preselected "Do not validate"). Fixed: Settings reads `802-1x.ca-cert`
    and offers "Keep the current certificate", preselected, sending
    `{"keep": true}`; the services put the saved bytes back, and refuse when
    nothing is saved or the profile is new; only a profile that checks
    nothing reads back as "Do not validate". **Remaining:** a TLS client
    certificate and key have to be chosen again when editing (this fails
    closed); the PKCS#11 CA password flags are not carried over.
  - **Low, dialogs that someone else opens took the keyboard at once,** so
    text typed for another application, and its Enter, could become a
    passphrase or a PIN; and a device turned down could ask again under a
    new address. Fixed: for 0.7 seconds after they appear, NetworkManager's
    question, pairing, the screen chooser, the capture question and the
    polkit dialog drop every key but Escape; at most three pairing requests
    nobody asked for are shown a minute, from all devices together, and none
    for 20 seconds after the person turned one down. **Remaining:** a fast
    typist can lose the first characters typed in those 0.7 seconds.
  - **Low, allowing one Bluetooth service made the device Trusted,** so it
    could later use every service, keyboard input included, without asking.
    Fixed: allowing a service sets no `Trusted`, and the device's other
    services ask again; pairing still trusts the device.
  - **Low, `openconnect` ran without `--non-inter`:** an optional second
    code of "yes" answered its question whether to accept a certificate
    that failed the check. Fixed: `--non-inter`; the code still arrives on
    standard input. **Remaining:** a server with a self-signed certificate
    now fails, and Settings has no field to pin its fingerprint.
  - **Low (hardening), certificate content that NetworkManager reads as a
    path** (`file://...`, `pkcs11:...`) passed the structure check. Fixed:
    refused, in the services and in Settings.
  - The shell's dialogs of this record are also covered by the AT-SPI fix of
    ADR-0068: a screen reader's click on their "Show password" or default
    button only moves the keyboard there.
- **New prompt surfaces** in the shell for NetworkManager's secrets,
  pairing and the screen choice. Each answers only its own daemon
  (NetworkManager, BlueZ) or offers nothing but names it was given (the
  chooser), is bounded in number and time, and is refused while the
  session is locked. Any program of the session can make the shell ask
  which screen to share; the answer is only an output's name, and seeing
  the screen still needs the capture question's "Allow".
- **Pairing** uses passkeys and number comparison instead of "just works",
  and a device that asks to pair on its own gets a question instead of an
  automatic refusal; declining keeps it quiet for 20 seconds.
- **Secrets:** typed secrets go to NetworkManager through zbus's buffers,
  which are not wiped (as for Wi-Fi before); remembered secrets live in
  NetworkManager's root-only storage; the OpenConnect password travels on
  a pipe to `openconnect`, never in its arguments or environment.
  Certificate files are read as the user and handed over as bytes.
- **New outgoing traffic:** `openconnect --authenticate` contacts the VPN
  server the profile names, when the person connects.
- **Rust:** no new crate; `libc` (already in the lock file) became a
  dependency of `boswas-services` for `O_NOFOLLOW`.
- **Verified:** on the merged tree the desktop workspace 725 passed, none
  failed, 11 ignored, among them the services' new suites on private
  `dbus-daemon`s with stand-in NetworkManager and BlueZ (registration and
  re-registration, each secret kind, the person's and NetworkManager's
  cancel, a queued second request, wrong callers, OpenConnect with a
  stand-in `openconnect`: a wrong then a right password, never in its
  arguments; Remember waiting until the connection is up and keeping the
  setting's other secrets; every pairing request kind and the 20-second
  quiet period; the enterprise profile; VPN state, connect and
  disconnect; profile add and update; the chooser), the bridge's
  commands and events, and the shell's dialogs, which fit and offer their
  answers at 100 and 200 %; Control Center 791 (6 skipped), with the
  NetworkManager settings of every sign-in method and VPN type (after the
  review's fixes, on 1026162: the desktop workspace 772 and Control Center
  826, with the reviewer's proof of the lost CA certificate, the domain
  rule, the dropped keys, the pairing limit, the untrusted service and the
  certificate prompt of a stand-in `openconnect` as tests that fail before
  the fixes);
  `cargo +1.85.0 check --locked --workspace --all-targets` clean; the
  static checks 88. Every dialog was looked at in pictures, both schemes
  at 100 and 200 %, and the chooser with two monitors. The protocols were
  read in Debian's sources: NetworkManager 1.52.1 and its OpenVPN,
  OpenConnect, vpnc and L2TP plugins, openconnect 9.12,
  xdg-desktop-portal-wlr 0.7.1.
- **Not verified:** a real NetworkManager (the build machine has none, and
  running one as root there would have touched the other workers'
  network): nothing was created with it or read back with `nmcli`. The
  largest risks: certificate bytes sent inline, the flag change after
  activation, 802.1X user names returned through the agent. A real BlueZ,
  a real portal, the chooser end to end (the picture of two monitors comes
  from the picture test), hardware, the package build, lintian, the
  package stage, the image build and any boot. *(Since ADR-0072 the
  package build, lintian, the package stage and the image build have run;
  on the image in QEMU the shell registered with the real NetworkManager
  as its secret agent, live and installed. No connection asked it for a
  secret there; no Bluetooth controller was emulated.)*

**Revisit when** a real NetworkManager or BlueZ shows a difference, the
portal back end can share windows, or a VPN needs web sign-in.

## ADR-0067 Printing, scanning, security keys, an office suite, mail and web apps

Changes ADR-0040 ("printing means a PDF file", the Document Viewer reads
PDF only), ADR-0049 (scanners left out), ADR-0053 (Start's first pins),
ADR-0054 (the default applications) and ADR-0061 (printing support
installed on request; the firewall rule for printer discovery left as an
open decision). Round 8 of 2026-12-06 (see ADR-0065).

**Context.** The buyer: "Printing: no print service in the image; print to
PDF only. Documents and email: no office suite and no mail client; the
document viewer opens PDF only. Excel with macros, Outlook, Teams desktop;
Acrobat for signing; the USB digital-signature tokens we use for tax
filings; Zebra label printers; barcode scanners, document scanners and
signature pads ship with Windows drivers." The image had no CUPS, the host
firewall dropped the multicast DNS answers that printer discovery waits
for, and nothing on the image opened an office document.

**Decision.**

- **Printing in the image** (`boswas-office.list.chroot`): `cups`,
  `cups-client`, `cups-bsd`, `cups-pk-helper`, `ipp-usb`, `avahi-daemon`,
  `libnss-mdns`. Driverless printers (IPP Everywhere, AirPrint) on the
  network and over USB (IPP over USB through `ipp-usb`) need no driver;
  CUPS 2.4 makes temporary queues for them itself, so `cups-browsed`
  stays pinned out. Drivers for the rest: `printer-driver-hpcups`,
  `-postscript-hp`, `-brlaser`, `-splix`, `-foo2zjs`, `-escpr`,
  `-gutenprint`, `-ptouch`, `-dymo`, `openprinting-ppds`,
  `foomatic-db-compressed-ppds`. **Zebra** label printers (ZPL, EPL2,
  CPCL) need no package of their own: CUPS's `rastertolabel` filter (in
  `cups`) with the Zebra descriptions of `sample.drv` (in `cups-common`).
- **Printers & scanners in Control Center** (`printing.py`,
  `ui/settings/printing.py`; the page was "Printers"): Add a printer (the
  printers found on the network and on USB, or one typed by its address;
  driverless first, else a driver from CUPS's list, with suggestions for
  the make and model; a name), each printer's state and queue (cancel a
  document), Set as default, Print a test page, Remove. **Reading** uses
  CUPS's own clients as the user, in the C locale, with fixed arguments
  (`lpstat -l -e`, `lpq`, `lpinfo -m`, `lpoptions`). **Changing** goes
  through `cups-pk-helper`, Debian's polkit-checked D-Bus service for
  CUPS, activated only when called (`DevicesGet`, `PrinterAdd`,
  `PrinterSetEnabled`, `PrinterSetAcceptJobs`, `PrinterSetShared`,
  `PrinterDelete`, `JobCancelPurge`, through `busctl` with checked
  values, checked again by the command builder): an administrator for
  printers and other people's jobs, nobody for one's own. A new printer is
  enabled, accepts jobs and is **never shared**. The default printer is
  the user's own (`lpoptions -d`), as on Windows. What a printer reports
  about itself (names, make and model, device IDs, document names) is
  shortened, stripped of control characters and never reaches a command
  line except as a checked value. Without CUPS the page still offers
  "Install printing support" (for systems where it was removed). The Qt
  print dialogs of the Boswas applications list CUPS's printers.
- **Printer and scanner discovery through the firewall**
  (`security/firewall/nftables.conf`): accepted from the local link only,
  - multicast DNS **answers** (the DNS header's QR bit set) to
    224.0.0.251 and ff02::fb, UDP 5353, which no router forwards;
  - unicast answers to port 5353 only with an IP TTL or hop limit of 255,
    which no packet keeps across a router (RFC 6762, section 11);
  - WS-Discovery replies (UDP source port 3702) only to a local port that
    sent a probe to 239.255.255.250 or ff02::c in the last 10 seconds (the
    output chain records it in a set with a timeout, at most 256 ports).
    *(Changed after the review, below: replies only from private and
    link-local addresses, probe ports only from 32768 up, and every
    discovery rule only on Ethernet-like links, never through a tunnel.)*
  Other hosts' mDNS **queries** are dropped silently, after the local
  `input.d` additions: the computer finds printers but answers no query,
  so it is not listed on the network (avahi still announces its own name
  when it starts). Everything else inbound is dropped as before.
- **Scanning:** `sane-utils`, `sane-airscan` (driverless eSCL and WSD, over
  the network and with `ipp-usb` over USB) and `libsane1` (SANE's own
  backends). A new **Scanner** application in `boswas-apps`
  (`boswas_apps/scanner/`, like Windows Scan): the scanner, the source
  (flatbed or feeder) and the mode as the device lists them, resolution,
  a preview, several pages; saved as PNG, JPEG or a multi-page PDF with
  each page at its paper size. It drives `scanimage` with fixed arguments
  and passes only values the device itself listed. Control Center's
  Printers & scanners lists the scanners and opens it. Barcode scanners
  type like a keyboard and need nothing; the page says so.
- **Smart cards and USB signing tokens** (PKCS#11): `pcscd`, `libccid`,
  `opensc`, `opensc-pkcs11`, `p11-kit`, `p11-kit-modules`, `pcsc-tools`,
  `libnss3-tools`. Firefox ESR's enterprise policy (`boswas-branding`)
  loads p11-kit's proxy module (`SecurityDevices`,
  `/usr/lib/x86_64-linux-gnu/p11-kit-proxy.so`), which carries OpenSC
  (smart cards, PIV, PKCS#15 tokens such as the Feitian ePass2003) and any
  maker's module registered with p11-kit; LibreOffice signs through the
  browser's NSS store. Control Center's new page **Security keys & smart
  cards** (`securitykeys.py`) lists the readers (`opensc-tool
  --list-readers`) and the modules and tokens (`p11-kit list-modules`),
  never serial numbers, and registers a maker's module for the user
  (`~/.config/pkcs11/modules/NAME.module`; *by its resolved path since the
  review*) only when the library and its folders are owned by root and
  writable by nobody else, below `/usr/lib`,
  `/usr/lib64`, `/usr/local/lib` or `/opt`. Watchdata ProxKey and Longmai
  mToken tokens need their maker's Linux module.
- **An office suite:** LibreOffice Writer, Calc, Impress and Draw with
  `libreoffice-gtk3` and the Colibre icons, `fonts-crosextra-carlito` and
  `-caladea` (metric equivalents of Calibri and Cambria, so that pages
  break where they did). A registry layer from `boswas-branding`
  (`/usr/lib/libreoffice/share/registry/boswas-defaults.xcd`, read after
  the Writer, Calc and Impress fragments) makes Word, Excel and PowerPoint
  2007 XML the default save formats, without the question about leaving
  OpenDocument; a user's own choice still wins.
- **Mail:** Thunderbird (IMAP, SMTP, CalDAV and CardDAV; Microsoft 365 and
  Exchange Online through IMAP with OAuth2). Spelling, hyphenation and a
  thesaurus: `hunspell-en-us`, `-en-gb`, `-hi`, `hyphen-en-us`, `-hi`,
  `mythes-en-us`.
- **The default applications** (`boswas-apps`' `mimeapps.list`): Word,
  Excel, PowerPoint, OpenDocument and Visio types open in the matching
  LibreOffice application; `mailto:` and saved mail in Thunderbird.
  **Document Viewer**, asked to open an office file, starts `libreoffice
  --view FILE` (read-only until Edit Document) with an argument list,
  rather than converting it to PDF in the background
  (`document_viewer/handoff.py`). **Start's first pins** (ADR-0053) gain
  LibreOffice Writer, Calc and Impress and Thunderbird after the browser,
  Files, the Software Center and Settings, as Windows pins its Office
  applications.
- **Web apps** (Microsoft 365, Teams, Outlook on the web, Google
  Workspace, Zoho): Chromium is on the image, with a managed policy
  (`/etc/chromium/policies/managed/boswas.json`: no background mode, no
  default-browser question, no browser sign-in or sync, no usage
  statistics, no promotions). Control Center's new page **Apps > Web
  apps** (`webapps.py`) lists twelve suggestions and installs one only on
  a click: a desktop entry in the user's applications folder
  (`com.boswas.WebApp.ID.desktop`) running `chromium --app=URL
  --user-data-dir=~/.local/share/boswas/web-apps/ID
  --class=com.boswas.WebApp.ID`, so that each app has its own window,
  entry in Start and on the taskbar, and its own cookies and sign-in.
  Only `https` addresses with a public-looking host name are accepted (no
  IP address, no user name or password, no characters a desktop entry or
  a shell would read specially); uninstalling removes the entry and the
  profile without following links. The icon is Boswas's own
  `boswas-web-app`, never a vendor's logo. *(Changed by ADR-0074: an
  installed web app shows the icon its website publishes, asked for when
  the user installs it and kept in the user's data folder; Boswas OS still
  ships no vendor's logo, and the suggestions keep the Boswas icon.)*
- **Windows applications: a compatibility report kit** (`boswas-compat`,
  `boswas-compat-report`): for each installer the person tests (their top
  20 applications, say), it inspects it, installs it into a fresh sandbox
  of its own, searches the prefix for kernel drivers (`.sys`) that Wine
  cannot load, launches it on a private headless compositor started for
  the test (its own 0700 run directory, `privileged_protocols = "all"`,
  which only the kit can reach), waits for a window, takes a screenshot
  (*in that private directory since the review, copied out without
  following links*), removes the application and writes a row to `report.json` and
  `report.html` (installed, starts, window, title, screenshot, drivers,
  timings, notes). The person's session is never touched, and nothing is
  sent anywhere.
- **Pinned out of the image** after the merge
  (`boswas-exclude.pref.chroot`, and refused by `boswas-sysops`'s policy):
  `system-config-printer`, `system-config-printer-udev` and
  `system-config-printer-common` (recommended by `chromium-common`: a second
  printer administration program, whose udev part adds USB printers as
  root without asking) and `notification-daemon` (also recommended by
  `chromium-common`: a second notification server beside the shell, which
  owns `org.freedesktop.Notifications`).

**Why, and the alternatives rejected.**

- **cups-pk-helper rather than new sysops operations or pycups.** It is
  Debian's audited mechanism for exactly this (GNOME uses it), asks
  polkit for each action and runs only when called; new sysops
  operations would duplicate it. pycups would need CUPS's own password
  prompt or `lpadmin` group membership for administration, and its read
  side is a C extension in the settings process. `lpadmin` and `lpinfo
  -v` are refused to ordinary users anyway (checked with a real cupsd).
- **The firewall rule**, decided now: discovery needs the answers; only
  answers, only from the link, and no answer from this computer keeps the
  exposure to what DNS-SD needs.
- **LibreOffice with GTK 3** rather than KF6 or Qt 6: GTK 3 is on the
  image already for the portal, dark mode and the accent reach GTK
  programs through the settings the shell writes (ADR-0062), and it is
  LibreOffice's best-tested Wayland back end. KF6 would bring the KDE
  Frameworks back (ADR-0043); Qt 6 would draw with Fusion, since Boswas
  ships no Qt style for other programs. The package stage checks that
  the KF and Qt variants stay out of the list.
- **`libreoffice --view` rather than a PDF made in the background:** a
  converted copy loses editing, comments and macro warnings, and
  LibreOffice would parse the untrusted file just the same, unseen.
- **A Chromium profile per web app** rather than one shared profile:
  signing out of one does not sign out of the others, and one site's
  cookies are not another's.

**Left out.**

- Microsoft Office's desktop applications, Outlook, Teams' desktop client
  and Acrobat: they are Windows programs (the report kit shows what Wine
  makes of them); the web apps and LibreOffice stand in. Excel macros run
  as far as LibreOffice's VBA support goes, untested here.
- Web apps from the Control Plane's catalog; Chromium with signing tokens
  (Chromium does not use p11-kit by default, and OpenSC 0.26's
  `pkcs11-register` skips Chrome and Firefox by default); a Thunderbird
  policy for tokens (a maker's module is loaded in Thunderbird's own
  settings); cropping and text recognition in Scanner.
- Signature pads and other hardware with Windows-only drivers: the Linux
  device must be supported by Linux itself.
- The optional pins the office worker suggested
  (`gstreamer1.0-plugins-bad`, `gstreamer1.0-plugins-ugly`, `afdko-bin`,
  about 165 MiB) were not applied.

**Consequences.**

- **Security review (internal, round 8).** After batch A was merged, three
  reviewers of the project read its code (`git diff 7d353db 0fb784b`,
  ADR-0065 to ADR-0069) for real vulnerabilities, and two more workers
  confirmed every finding against the code and fixed it, each with a
  regression test that fails on the code before the fix. No outside party
  took part: this is not an external review or a penetration test.
  In this record's area:
  - **Medium, the WS-Discovery rule was not limited to the local link:**
    any host, routed or on the Internet, could send to a probing port for
    10 seconds (fake scanners for sane-airscan), and any local program could
    open its own UDP port to the network, avahi's 5353 included (which
    re-opened mDNS queries), by sending one probe from it (proved in the
    network-namespace harness). Fixed in `security/firewall/nftables.conf`:
    replies only from private and link-local sources (`LOCAL_NET4`: 10/8,
    172.16/12, 192.168/16, 169.254/16; `LOCAL_NET6`: fe80::/10, fc00::/7);
    probe ports recorded only from 32768 up, so never 5353, 3702 or another
    service's port; and all six discovery rules (mDNS and WS-Discovery)
    require `meta iiftype ether`, which covers Ethernet, Wi-Fi, bridges,
    VLANs and tap, not tun, WireGuard or PPP tunnels. mDNS has no
    source-prefix limit: TTL 255 and the link-local groups are a stronger
    proof of the link, and a prefix limit would break LANs with public IPv4
    addresses. **Remaining:** a private network behind a router counts as
    local (a test pins this); a WS-Discovery scanner on the link with a
    public address is no longer found that way (mDNS still finds it); a
    local program can open its own dynamic-range port, for 10 seconds, to
    LAN hosts that send from port 3702, or fill the 256-entry probe set; a
    tap VPN counts as a link. That sane-airscan sends its probes from a
    kernel-chosen port is taken from memory of its source and not checked
    with a real scanner; it is the one assumption that could break
    WS-Discovery scanning.
  - **Low, a smart-card maker's PKCS#11 module was registered under the
    path the person picked,** not the resolved path that was checked: a
    link in a world-writable vendor folder could later be re-pointed by
    another local user, whose library would then run in the victim's
    Firefox, Thunderbird or LibreOffice. Fixed: the resolved path is
    checked, folder by folder, and registered. **Remaining:** if a vendor
    package later renames a versioned file, the module has to be registered
    again.
  - **Low, the compatibility report kit trusted files the tested
    application controls:** a FIFO named `x.sys` hung it, links were
    followed, and the screenshot was written through a predictable name in
    the report folder. Fixed: `.sys` files are opened with `O_NOFOLLOW` and
    `O_NONBLOCK` and must be regular files; the screenshot is written in the
    private 0700 run directory and copied out through an `O_EXCL`,
    `O_NOFOLLOW` temporary file renamed into place, and `report.json` and
    `report.html` are written the same way.
  - **Not a security issue:** `%%` in a web app's address. The shell now
    turns `%%` into `%` inside quoted `Exec` arguments too, as the Desktop
    Entry specification and GLib do; other field codes inside quotes stay
    literal.
- **Image size.** The office worker summed the Installed-Size of the
  trixie index over the new lists' dependency closure with Recommends, as
  live-build installs them: about **317 packages and 1,543 MiB
  installed** (Chromium 381 MiB, Thunderbird 302, LibreOffice 299, CUPS and
  drivers 41, SANE 20, smart cards 13; the rest from Recommends, such as
  GStreamer's plugins-bad pulling onnxruntime and pocketsphinx), about
  1,377 MiB with all the pins suggested. With the pins applied the
  figure lies between the two; compressed, the worker estimated
  +500 to 600 MB on the ISO. Nothing was measured on a built image.
- **New services and listeners:** cupsd, avahi-daemon, `ipp-usb` and
  pcscd with Debian's configuration (not changed by Boswas, and not seen
  running on an image), and cups-pk-helper, a second root D-Bus service
  beside sysops, started when Control Center calls it. Inbound, the
  firewall lets in only the discovery answers above; whatever these
  services listen on is not reachable from the network otherwise.
- **Risks the firewall rule accepts:** a host on the same link can send
  forged mDNS answers, for example a fake printer that collects print
  jobs; within the 10 seconds after a WS-Discovery probe a spoofed reply
  to the probe's port is accepted. These are the usual risks of DNS-SD on
  a local network. *(After the review the spoofed reply must come from a
  private or link-local address over an Ethernet-like link; the review's
  remaining risks are listed above.)*
- **Administration:** any administrator's session can add and remove
  printers after polkit's question; anybody may cancel their own jobs.
- **New outgoing traffic:** avahi's mDNS queries and announcement on the
  local link; IPP to printers; WS-Discovery probes and eSCL to scanners;
  Chromium, Thunderbird and LibreOffice to whatever the person uses them
  for (Chromium with usage statistics, sign-in and sync off).
- **Verified:** on the merged tree `boswas-apps` 2,362 tests in 16 suites
  (Scanner 14 new, with a stand-in `scanimage` and **SANE's real test
  backend**: a scan and a 10-sheet feeder batch; Document Viewer with the
  hand-off), Control Center 791 (6 skipped), `boswas-compat` 124 (2
  skipped), the icons 52 (`boswas-scanner`, `boswas-web-app`), the
  firewall 9 (1 skipped: no IPv6 in this kernel), the static checks 88,
  the desktop workspace 725 (the default pins and default applications);
  after the review's fixes, on 1026162, the firewall 16 (1 skipped), with
  the reviewer's proofs as tests in the namespace harness (a routed public
  host dropped, a probe from 5353 or 9999 opening nothing, traffic through
  a tun device dropped while link traffic passes), `boswas-compat` 132 (2
  skipped) and Control Center 826.
  **A real CUPS 2.4.7** (Ubuntu's, a private cupsd, the tests as an
  unprivileged user): `lpstat -l -e`, `lpinfo -m` (with the Zebra driver),
  a test page printed to a 981 KB PCL file, `lpq`, `lpoptions -d`, a ZPL
  label printed to a file; `lpinfo -v` and `lpadmin` refused without
  privileges; Document Viewer's print dialog listed the test printers.
  **The firewall** with real datagrams in network namespaces (a host, a
  peer on a bridge, a remote host behind a router): answers from the link
  arrive (multicast at TTL 1 and 255, unicast at TTL 255); queries,
  unicast answers at TTL 64, routed answers and unsolicited WS-Discovery
  replies are dropped; a WS-Discovery reply after a probe arrives; the
  old ruleset fails the same test. The report kit ran the real
  `boswas-winapp` on an `.exe` built with mingw-w64 (inspected as
  x86_64, installation refused: no Wine here) and, opt-in, its private
  desktop with a real compositor and `foot` (the window found and
  pictured). Screenshots of every new page and of Scanner in both
  schemes were looked at. Package names and paths were checked against
  the trixie `.deb` files.
- **Not verified:** the cups-pk-helper calls against the real service (no
  system D-Bus or polkit here; their signatures and the reply format of
  `DevicesGet` come from cups-pk-helper and system-config-printer as
  documented); discovery on a real LAN with avahi, and the IPv6 rules;
  a real token in Firefox, LibreOffice signing through NSS, OpenSC with an
  ePass2003; LibreOffice itself (the `.xcd` defaults, GTK 3 on the Boswas
  compositor); a web app's Wayland application ID
  (`chrome-HOST_PATH-Default`, the entry's `StartupWMClass`) and camera and
  screen sharing in Teams or Meet; the report kit with Wine; a scanner,
  `ipp-usb` or a USB printer; APT resolving the lists in a trixie chroot;
  the package build, lintian, the package stage, the image build and any
  boot. *(Since ADR-0072 APT resolved the lists, and the package build,
  lintian, the package stage and the image build have run; on the image
  in QEMU CUPS runs, cups-pk-helper is activatable, and `cups-browsed`,
  `system-config-printer` and `notification-daemon` are not installed.
  No printer was added. But the pin does not keep a second notification
  server out: APT installed `xfce4-notifyd` 0.9.7-2, which provides
  `notification-daemon` for `chromium-common`'s Recommends and is
  D-Bus-activatable as `org.freedesktop.Notifications` (its autostart
  entry is for Xfce only). Fixed since in the tree (ADR-0073): the
  thirteen Debian 13 packages that provide `notification-daemon`,
  `xfce4-notifyd` among them, are pinned out too (`plasma-workspace` was
  already), `boswas-sysops` refuses them, and the image check fails on
  any installed package that provides it; not yet in an image build.)*

**Revisit when** cups-pk-helper or discovery behave differently on the
image, the image's size matters more than its contents (then: the optional
pins), or Chromium web apps need tokens or the Control Plane's catalog.

## ADR-0068 A screen reader for the whole desktop, contrast themes, and colour filters without a GPU

Changes ADR-0026 (a fourth program named only by the system files, now
with the keyboard), ADR-0036 ("a screen reader interface for what the
compositor draws" missing; colour filters on OpenGL ES only), ADR-0032
(new crates) and ADR-0049 (contrast themes left out; colour filters
disabled with pixman). Round 8 of 2026-12-06 (see ADR-0065).

**Context.** The buyer: "Screen reader: Narrator, NVDA, JAWS on Windows,
none for the desktop, which blocks us on accessibility obligations." The
documentation said: "No screen reader interface exists for the shell or
for what the compositor draws", "No contrast themes for the shell", and
colour filters only on OpenGL ES. Orca 48, the screen reader in Debian 13,
needs on Wayland what Mutter 48 gives it: a D-Bus interface through which
it receives the keyboard and grabs its own keys.

**Decision.**

- **Orca on the image** (`boswas-a11y.list.chroot`): `orca`,
  `speech-dispatcher`, `speech-dispatcher-espeak-ng`, `espeak-ng`,
  `espeak-ng-data` (English and Hindi voices among about a hundred),
  `python3-speechd`, `at-spi2-core`, `libatk-adaptor`. Not `brltty`: it is
  a root service started at every boot that probes USB devices for braille
  displays, generic USB serial chips among them; Orca brings BrlAPI and
  liblouis, so a display works once `brltty` is installed from the
  Software Center, as Windows downloads braille support on demand.
- **The compositor serves the keyboard monitor**
  (`crates/boswas-compositor/src/a11y/`): Mutter 48's
  `org.freedesktop.a11y.KeyboardMonitor`, on the session bus as
  `org.freedesktop.a11y.Manager`, on threads of its own (zbus 5, already
  in the lock file), so the event loop never waits for the bus. Watching
  tells the caller every key, which still reaches the focused program;
  grabbing the keyboard, the screen reader's modifier (Insert, or Caps
  Lock in the laptop layout) or a keystroke sends those keys to the caller
  alone. `keys.rs` carries Mutter's rules without D-Bus: exact modifier
  masks, every key pressed while a grabbed modifier is held, and the
  double press (a lone grabbed modifier does nothing else, and does not
  change Caps Lock; pressed twice within the key repeat delay, its second
  press is an ordinary key). Limits: 16 modifiers and 2048 keystrokes per
  caller, 1024 key events waiting to be sent. The interface is described
  in `docs/architecture/platform-contracts.md` ("Keyboard monitor for the
  screen reader").
- **Who may call it, exactly as the code does it.** Every keystroke passes
  through this interface, so it is a key logger in the wrong hands. A call
  is answered only when the caller's process is the screen reader the
  compositor itself started: the process ID the bus daemon recorded for
  the caller's connection when it was made (`GetConnectionUnixProcessID`,
  from the kernel's peer credentials; kept per unique name, which a bus
  never reuses) must equal the process ID of the child the compositor
  started as `[screen_reader] command`. The compositor does not reap that
  child until it has stopped allowing it, under the same lock the bus
  threads compare process IDs with, so the ID cannot pass to another
  process in between. Every other caller gets `AccessDenied`, and the
  refusal is logged. `[screen_reader] command` is read from the system
  files only (default `/usr/bin/orca`), like the shell, lock and input
  method commands. Grabs end when the screen reader is stopped, exits or
  leaves the bus. Super+Ctrl+Enter is never grabbed. Rejected: Mutter's
  rule, which answers whoever owns the bus name
  `org.gnome.Orca.KeyboardMonitor`, a name any process can take.
  *(Changed after the security review, below: the caller is identified on
  every call by its process descriptor, `ProcessFD`, never by a process ID
  remembered per connection; Super and Ctrl are never grabbed as
  modifiers; the screen reader starts without the session's code-path
  variables, with `PYTHONNOUSERSITE=1`.)*
- **The remaining risk.** Orca runs Python that the user can write
  (`~/.local/share/orca/orca-customizations.py` and its scripts
  folder), so any unsandboxed program of the same user can run code inside
  the trusted Orca and read the keyboard through it; GNOME has the same
  exposure. Sandboxed (Flatpak) applications that are not given the home
  folder or the session bus can do neither. With the baseline's
  `kernel.yama.ptrace_scope = 1`, only Orca's own descendants (and root)
  can attach a debugger to it. On the login screen Orca runs as the
  greeter's account and hears the keystrokes of the password, as GDM's
  Orca does; the password field exposes bullets only. A user's Orca
  started any other way (from a terminal) gets no keys at all; since
  `orca --setup` and `--replace` end a running Orca, Settings' "Narrator
  settings" asks the compositor to restart its own Orca with `--setup`.
  *(The review narrowed this and states what remains, below.)*
- **Starting and stopping.** Super+Ctrl+Enter (Windows' Narrator shortcut,
  `Action::ScreenReader`) starts and stops the screen reader also while
  the session is locked, on the login screen, and while a program has
  taken the other shortcuts; `[screen_reader] shortcut` (default true)
  turns it off. `[screen_reader] enabled` starts it with the session
  (Settings' "Start Narrator after sign-in"). The public control command
  `screen-reader` (`on`, `query`, `preferences`) starts only the program
  the system files name, which the shortcut lets anyone at the keyboard
  do anyway; a same-user program can stop the reader through it, as it
  could kill it. A stopped reader gets SIGTERM, and SIGKILL after five
  seconds. On the login screen Orca keeps its settings in the runtime
  directory, gets an empty `DISPLAY` (Orca 48 stops when `DISPLAY` is not
  set at all), and the login screen's start script wraps the compositor
  in `dbus-run-session` when the greeter's account has no session bus.
- **The compositor's own surfaces are announced.** The window switcher
  (Alt+Tab), Task View and the window menu send what they select to the
  shell as an `announce` event ("Terminal, 1 of 1"), only while the screen
  reader runs.
- **The shell becomes accessible through AccessKit**
  (`crates/boswas-shell/src/a11y.rs`; `accesskit` 0.25 with
  `accesskit_unix` 0.23): one adapter per surface, each an AT-SPI window of
  the application `boswas-shell` (layer-shell surfaces included: the
  adapter reports their activation, which is how Orca follows the focus
  into them). The tree is built from what the surface draws: every control
  the drawing code registers (`ui::Frame`) becomes a node with role, name,
  state, bounds and default action; other text becomes labels; text boxes
  expose their text and caret, a password as bullets. The keyboard's
  control is the focused node, and the screen reader's click or focus
  reaches the control *(changed after the review: on controls that reveal
  a password or give consent it only moves the keyboard there, and a
  secret box shows bullets even while its text is shown on screen)*. Toasts, the on-screen displays and the
  compositor's announcements are live regions. Nothing is built until
  accessibility is turned on on the session's AT-SPI bus. After the merge
  the four connection dialogs of ADR-0066 are named by their question.
- **The session for screen readers:** `boswas-session` exports
  `QT_ACCESSIBILITY=1` and `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1` and removes
  `NO_AT_BRIDGE`; `boswas-session-ready` passes the Qt variables to the
  user manager and D-Bus activation.
- **Contrast themes like Windows'**, with Boswas's own names and colours:
  Lagoon, Dune (light), Dusk and Starlight, a `contrast` section of
  `desktop/ui/tokens.json` with the system colours of a high-contrast
  interface (background and text, hyperlink, disabled text, selected text
  on selected background, button text on button face). Every text has at
  least 7:1 against what it is drawn on (WCAG 2.1 AAA, 1.4.6) and the
  selected background at least 3:1; the token tests, `boswas-ui` and the
  toolkit measure it. `[accessibility] contrast_theme` chooses one; the
  shell and the compositor's own surfaces (`boswas-ui`'s `Theme::contrast`,
  `Theme::chosen`) and the Qt applications (`boswas_fluent`'s
  `Theme(..., contrast=)`) make their roles from it, draw outlines and
  focus in the text colour and hover as an outline in the selected
  background, and turn glass off. The key lives in `[accessibility]`, not
  `[appearance]`, so applying a preset does not end it; no KDE colour
  scheme is generated for the themes (ADR-0042).
- **Settings, Accessibility > Contrast themes and Narrator** (Control
  Center): a preview drawn in the theme's own colours and Apply; Narrator
  on or off now (the `screen-reader` command), start after sign-in, the
  shortcut, and "Narrator settings" (Orca's own preferences, through the
  compositor). Start's search finds both. The compositor configuration's
  schema in Control Center knows the new keys, so other pages keep them.
- **Colour filters without a GPU** (`effects.rs`): with pixman the frame
  is drawn into memory, every pixel goes through the filter's matrix in
  fixed point (as the shader does, the offset scaled by the coverage of
  premultiplied pixels), and the result is shown: a pass over the whole
  output each time its picture changes while a filter is on. `version`'s
  `color_filters` is now true on every back end that draws, so Settings
  no longer disables the page.

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| Mutter's caller rule (the owner of `org.gnome.Orca.KeyboardMonitor`) | Any process can own that name |
| A hand-written AT-SPI server in the shell | AccessKit already speaks AT-SPI correctly; a second implementation would be a second thing to keep right |
| Annotating every control in every module of the shell | The drawing code already knows each control's place, label and state; building the tree from it covers every surface at once |
| Contrast themes in `[appearance]` | A preset rewrites `appearance.toml` as a whole and would end the theme |
| `brltty` on the image | A root service probing USB devices at every boot, on every device, for the few that need it |

**Left out.**

- Speech on the login screen may need more: speech-dispatcher's default
  output is PulseAudio or PipeWire, which the greeter's account does not
  run (in the test sound went to ALSA's null device).
- Braille was not tried. High contrast does not reach GTK, libadwaita and
  Firefox (the GNOME high-contrast setting is not written). The
  snap-layout flyout and Task View's desktop strip are not announced. The
  bounds in the accessibility tree are relative to each surface's monitor,
  so screen coordinates are wrong with several monitors.
- Underlined access keys, a pointer colour.

**Consequences.**

- **Security review (internal, round 8).** After batch A was merged, three
  reviewers of the project read its code (`git diff 7d353db 0fb784b`,
  ADR-0065 to ADR-0069) for real vulnerabilities, and two more workers
  confirmed every finding against the code and fixed it, each with a
  regression test that fails on the code before the fix. No outside party
  took part: this is not an external review or a penetration test.
  In this record's area:
  - **High, any program of the user could drive the shell's secure
    controls over AT-SPI** (any program of the session can turn
    accessibility on, and the click of a screen reader was the shell's own
    click): clicking "Show password" put the typed password of the lock
    screen, the polkit dialog or a network prompt into the tree as text,
    and clicking "Allow" approved screen capture, pairing or sharing.
    Confirmed on the old build with a private AT-SPI bus (the password read
    back). Fixed: a secret box gives the tree only bullets, also while the
    person has it shown (`ui::Echo`); on the guarded controls (every "Show
    password"; every dialog's default button: Allow capture, Allow and Pair,
    Share, Authenticate, Connect, Sign in; the lock screen's submit button;
    "Remember my sign-in info"; the certificate check and the monitor choice
    of the chooser) a screen reader's Click or GrabFocus only moves the
    keyboard there, and a key presses a guarded control only once the person
    moved there with Tab or the arrows. Orca users Tab to the button and
    press Enter as before. **Remaining:** any program of the user can read
    all non-secret text the shell shows (as UI Automation can on Windows at
    the same integrity level) and move the focus around; an Orca user who
    uses Orca's own click on a guarded button must then press Tab.
  - **Medium, the keyboard monitor's caller rule was defeated:** the
    process ID was remembered per connection, so a connection made before
    Orca started and handed over could pass once Orca got that ID; Orca
    runs `orca-customizations.py` and puts its settings folder first on
    Python's module path; and a reader that asked for Super and Ctrl as its
    modifiers could keep Super+Ctrl+Enter from stopping it. Fixed: the
    caller is identified on every call by its process descriptor
    (`GetConnectionCredentials` `ProcessFD`; dbus 1.16 in Debian 13), whose
    process ID reads -1 once that process has ended; on a bus without it,
    by the recorded process ID and only for a connection first seen after
    the start. Orca starts without the session's Python, loader, GTK,
    GObject introspection, GIO, GdkPixbuf and GStreamer code-path variables,
    with `PYTHONNOUSERSITE=1` and GStreamer's system plugins only. Super and
    Ctrl are never granted as grabbed modifiers, and while the reader runs
    Super+Ctrl+Enter stops it even where the shortcut is turned off. Python
    code in `~/.local/share/orca` is named in the compositor's log, and Orca
    still starts (refusing would lock a blind person out because of their
    own file, and a check before the start can be raced). **Remaining:** a
    program of the user can still run code inside Orca, through
    `orca-customizations.py`, a module in Orca's settings folder (first on
    its import path) or a GTK module named in
    `~/.config/gtk-3.0/settings.ini`, then start Orca (the shortcut,
    Settings' switch, the control socket or `[screen_reader] enabled`) and
    read every keystroke while it runs, the lock screen's and polkit's
    passwords included, as with Orca on GNOME. Closing this needs the screen
    reader to run as another account, or where the user's other programs
    cannot write (Windows runs Narrator at a higher integrity level); a
    visible "screen reader is on" mark on the taskbar would be a partial
    step and is not built. On a bus without `ProcessFD` (not Debian 13's), a
    connection made before the start whose name-change signal is handled
    late could still pass if it also gets Orca's reused process ID.
  - **Low, conditional, Orca at the login screen could open other
    programs** as the greeter's account (its Help opens `help:orca`, a link
    opens the browser). The image has no `help:` handler (the dependency
    closure of every list and Boswas package, 1,358 packages, has no yelp,
    khelpcenter or gnome-help), but Firefox ESR and Chromium are there.
    Fixed: on the login screen the compositor shows only the greeter's and
    the screen reader's own windows; any other is asked to close and never
    shown. **Remaining:** Orca at the login screen hears the password's
    keys, as GDM's Orca does; a program without a window would still run as
    the greeter's account.
- **A program with the keyboard.** The compositor now gives every
  keystroke to one more program, the screen reader it started, under the
  rule above; that is the purpose of a screen reader and the source of the
  risk above.
- **The accessibility tree is readable by the user's programs.** Once
  accessibility is on (`IsEnabled` on the AT-SPI bus, which a screen
  reader sets and which any program of the session can set), the shell's
  tree carries what its surfaces show: notifications, Start's search, the
  clipboard and emoji panels while open, quick settings, dialogs; never a
  password, only its bullets. With `QT_LINUX_ACCESSIBILITY_ALWAYS_ON`
  every Qt program publishes its tree on that bus whether or not a screen
  reader runs. AT-SPI has no access control between programs of the same
  user; it is not a boundary, as on any Linux desktop
  (`docs/security/privacy.md`).
- **The login screen** runs a private `dbus-daemon` for every start, and
  a screen reader there runs as the greeter's account *(since the review
  it shows only the greeter's and the screen reader's own windows)*.
- **Crash risk:** `accesskit_unix` panics on two internal D-Bus errors
  (`InterfaceExists`, `MissingParameter`); with `panic = "abort"` in the
  release profile that ends the shell, which the compositor starts again.
- **Cost:** with pixman and a colour filter on, a full pass over the
  output per changed frame; not measured.
- **Packages:** Orca's dependency `xkbset` recommends `perl-tk`, which the
  image installs with Recommends.
- **Rust:** the lock file of `boswas-desktop` grows from 366 to 384
  packages: `accesskit` 0.25.0, `accesskit_atspi_common` 0.20.0,
  `accesskit_consumer` 0.39.0, `accesskit_unix` 0.23.0, `atspi` 0.29.0,
  `atspi-common` and `atspi-proxies` 0.13.0, `phf`, `phf_generator`,
  `phf_macros` and `phf_shared` 0.14.0, `foldhash` 0.2.0, `futures-macro`
  0.3.34, `quick-xml` 0.38.4 (beside 0.41.0), `static_assertions` 1.1.0,
  `zbus-lockstep` and `zbus-lockstep-macros` 0.5.2, `zbus_xml` 5.1.0; all
  MIT, Apache-2.0 or Zlib, building with Rust 1.85. Newer `accesskit`
  releases need Rust 1.87.
- **Verified:** on the merged tree the desktop workspace 725 passed, none
  failed, 11 ignored, with the new end-to-end test
  `tests/screen_reader.rs` (a private `dbus-daemon`: watched keys reach
  both the screen reader and the window, grabbed keys and the modifier
  only the screen reader, any other process gets `AccessDenied`, and
  Super+Ctrl+Enter stops a reader that grabbed the whole keyboard), the
  shell's trees of the real taskbar, Start, quick settings and lock
  screen drawings, the config keys and their layering, and the pixman
  filter against the shader's arithmetic; the Qt toolkit 186, the token
  tests 13, Control Center 791 (6 skipped); every generator's `--check`
  unchanged; `cargo +1.85.0 check --locked --workspace --all-targets`
  clean; the static checks 88. **Real Orca 48.1** (Debian's, with Debian's
  libatspi 2.56, on the build machine's Ubuntu 24.04 with Python 3.12,
  speech to a null device) against the headless compositor and the real
  shell: its log shows "Screen reader on." on Super+Ctrl+Enter, the
  Start search entry, the applications under the arrow keys, typed
  characters, quick settings' frame and buttons, Insert+T reading the
  time (Orca's modifier through the grab), "Terminal, 1 of 1" for Alt+Tab,
  and "Screen reader off."; on the lock screen "Lock screen frame",
  "Password password text" and bullets for typed characters, and the
  shortcut stopping Orca while locked; on the login screen "Sign in
  frame", the password field and bullets; Orca's preferences window opened
  through Settings' button. AT-SPI tree dumps of the desktop, Start, quick
  settings, a menu and the notification centre (with a python3-gi client)
  showed tiles as toggle buttons with their state, sliders with values,
  menus with focus and selection, and a name on every button. Screenshots
  of every contrast theme on the desktop, Start, quick settings, a menu,
  the switcher and Control Center, and of the three filters with pixman,
  were looked at. After the review's fixes, on 1026162: the desktop
  workspace 772 passed; the AT-SPI attack run against the headless
  compositor and the real shell with a private AT-SPI bus read the
  password (`text='hunter2'`) from the old build and only bullets from
  the fixed one, where the click only moved the focus and a following
  Enter revealed and submitted nothing; the trees of the real lock,
  polkit, network, enterprise, quick-settings, capture, pairing and
  chooser drawings, the cleaned environment and the stop shortcut through
  a grab that asked for Super and Ctrl are tests that fail without the
  fixes; the process-descriptor check has unit tests with real pidfds.
- **Not verified:** a Debian 13 image and hardware; speech for the
  greeter's account; braille; Orca inside Qt and GTK applications; the
  `ProcessFD` path end to end (this machine's dbus is 1.14, so the
  end-to-end test ran the fallback; dbus 1.16.2's source was read); Orca
  with the cleaned environment; once
  the first Tab in quick settings was not spoken (a timing race in Orca);
  the per-frame cost of the pixman filter; the package build, lintian,
  the package stage, the image build and any boot. *(Since ADR-0072 the
  package build, lintian, the package stage and the image build have run.
  On the installed image in QEMU, Super+Ctrl+Enter at the login screen
  started Orca, AT-SPI, speech-dispatcher with espeak-ng and
  PipeWire-Pulse for `_greetd`, espeak-ng opened its audio output and the
  shortcut stopped it again; the machine had no sound device, so nothing
  was heard, and speech-dispatcher ran in the C locale without its symbol
  dictionaries. Since ADR-0073 the login screen takes the system's
  language from `/etc/default/locale`; not yet heard on an image.)*

**Revisit when** the greeter's speech needs a sound server, GTK programs
must follow the contrast themes, several monitors need correct screen
coordinates, or Debian's Orca reads the keyboard another way.

## ADR-0069 Trust in what ships and in the fleet: signed releases, SBOM, certificate renewal, audit checkpoints, direct Wine, EDR and the benchmark

Changes ADR-0012 (running Wine directly was not mediated), ADR-0016 (the
tooling of milestone M9, signed releases), ADR-0017 (a second Ed25519 key
on the Control Plane), ADR-0020 (three optional policy settings) and
ADR-0032 (an SBOM of the Rust crates). Round 8 of 2026-12-06 (see
ADR-0065).

**Context.** The buyer: "No external security review. Unsigned releases:
signing of your own packages is a planned milestone (M9), and tamper
detection for the audit trail is still planned. Device certificates expire
after a year, and renewing means enrolling the device again. Running Wine
directly bypasses the Windows-app sandbox. No endpoint detection and
response: our SOC and insurer require one on every machine. No benchmarks:
our auditors use CIS benchmarks. No published support period, no service
agreement."

**Decision.**

- **A signed APT repository and signed release files**
  (`build/scripts/release-repo.py`; `docs/security/release-signing.md`).
  `publish`, `promote`, `resign`, `sign-artifacts`, `export-key`,
  `verify` and `verify-artifacts`. One suite per update channel,
  `trixie-dev`, `trixie-qa` and `trixie-stable`, matching `update.conf`'s
  channels (`dev`, `qa`, `stable`; the brief said stable, beta and dev,
  and renaming is one constant). A published `.deb` can never be
  replaced by other content; promotion re-signs the same files; every
  `Release` carries `Valid-Until`, 14 days by default, so old metadata
  cannot be replayed for ever; indexes are also published by hash.
  `InRelease` and `Release.gpg` are signed with an OpenPGP signing subkey
  by `gpg`, from a key file imported into a private GnuPG home (0700) for
  the one command, or from a smartcard or HSM through gpg-agent; every
  signature is verified at once with the public key, by `sqv` (Debian 13's
  apt verifier) where it is installed, else `gpgv`. The release files of a
  build (the ISO, its SBOM and manifest, the Control Plane package) get
  `SHA256SUMS`, `SHA512SUMS` and detached signatures. **Key custody:** an
  offline Ed25519 primary key (certify only, five years, two offline
  copies, a revocation certificate elsewhere) and a one-year Ed25519
  signing subkey on a smartcard or HSM of the signing host; the ceremony,
  rotation and revocation are written down in `release-signing.md`.
- **Devices trust the repository through `boswas-os`.** The new
  `boswas-apt-sources` and its root unit write
  `/etc/apt/sources.list.d/boswas.sources` from `/etc/boswas/update.conf`
  (`REPOSITORY`, `https://` only, from the new `BOSWAS_REPOSITORY` of
  `config/boswas/release.conf`; `CHANNEL`) or the channel of the device's
  signed policy, always `Signed-By:
  /usr/share/keyrings/boswas-archive-keyring.pgp`; a policy chooses the
  channel, never the address or the key; anything invalid removes the
  source. *(Since the review it also writes
  `/etc/apt/preferences.d/boswas-channel.pref`, which pins Boswas
  packages to the channel's own release.)* The keyring ships once
  `config/apt/boswas-archive-keyring.pgp` is committed after the key
  ceremony; until then no Boswas source is
  written and devices use Debian's archive only. Unattended upgrades still
  install Debian security updates only.
- **An SBOM** (`build/scripts/generate-sbom.py`): CycloneDX 1.5 JSON with
  every Debian package of the image (from the chroot's dpkg status, else
  the package lists) and its licences from its copyright file, every
  `boswas-*` package with its SHA-256, every Rust crate of both
  `Cargo.lock` files with its checksum and licence, and the dependencies;
  the same inputs give the same output. It is signed with the release
  files.
- **Device certificates are renewed without enrolling again.** The agent
  renews after two thirds of its certificate's life (of 365 days: after
  about 243), over its existing mutual-TLS connection, with a new EC P-256 key
  made on the device (`POST /api/v1/devices/{id}/certificate`, message
  `boswas-certificate-renewal/1`), and retries hourly after a failure. The
  Control Plane refuses a CSR for the current key (`KEY_REUSED`), a retired
  device and an expired certificate (`CERTIFICATE_EXPIRED`: enroll again),
  issues the same kind of certificate (subject forced, client
  authentication only) and records `CERTIFICATE_RENEWED`. *(Changed after
  the review, below: the renewal is bound to the certificate presented,
  which must still be the device's current or hand-over one, and keys are
  compared in a canonical encoding.)* The replaced
  certificate keeps working until the device first presents the new one,
  so a renewal lost on the way does not lock the device out. The agent
  swaps key and certificate in an order it can always complete after a
  crash (`credentials.recover()` at start). An expired certificate stops
  all contact and asks for re-enrolment. `boswas-device status` shows the
  validity and when renewal is due; the dashboard shows the last renewal.
- **Signed audit checkpoints** (`control-plane/boswas_cp/audit.py`). A
  separate Ed25519 audit key signs the head of the event hash chain (the
  sequence, the time, the event count, the last event's ID and hash, and
  the hash of the previous checkpoint) every 100 events, or hourly while
  there are new events (`CHECKPOINT_EVERY_EVENTS`,
  `CHECKPOINT_INTERVAL_SECONDS`; the sweeper makes them). Each checkpoint
  goes to the database, to `audit/checkpoints.jsonl` and to the journal as
  an `AUDIT_CHECKPOINT` line, so that a SIEM keeps copies the Control
  Plane host cannot change afterwards. `boswas-cp audit
  verify|checkpoint|export|public-key`; `verify` (also `events verify`
  and `GET /api/v1/events/verify`) checks the chain, every checkpoint's
  signature and sequence, and that the trail still holds exactly the events
  each checkpoint covered; with the SIEM's copies and the published public
  key (`--checkpoints`, `--public-key`) it also detects deleted checkpoints
  and a database rolled back or rewritten on the server. The dashboard's
  audit page shows the result. Database schema version 2 adds the table
  and the renewal columns.
- **Direct Wine is denied outside the sandbox**
  (`security/apparmor/boswas-wine-direct`, installed by `boswas-compat` as
  `/usr/share/boswas/compat/apparmor/boswas-wine-direct`, deliberately not
  in `/etc/apparmor.d`). The profile attaches to the four Wine loaders
  (`/usr/lib/wine/wine`, `wine64`, `wineserver32`, `wineserver64`) and
  grants nothing but the caller's terminal and standard streams: started
  by an unconfined process (`wine setup.exe`, a script, Debian's wrapper
  scripts), a loader cannot load a single library and stops with
  "Permission denied", and the kernel logs an `apparmor="DENIED"` line.
  Inside the sandbox the `boswas-winapp` profile starts the same loaders
  with `ix`, so they stay in `boswas-winapp` and never enter this profile.
  *(Changed after the review, below: `boswas-winapp` attaches only to
  `/run/boswas-winapp/winapp-exec`, where bubblewrap binds the runner
  inside the sandbox; logins, cron and at start after the policy unit.)*
  `boswas-wine-policy.service` (root, `CapabilityBoundingSet=CAP_MAC_ADMIN`,
  after `apparmor.service` and before `systemd-user-sessions.service`)
  loads the profile at boot unless `DIRECT_WINE="allow"` in the WinCompat
  policy (local, or managed from the Control Plane's
  `compat.direct_wine`), and unloads it when allowed; the prerm script
  unloads it. `boswas-winapp` now reads Wine's version from the package
  database instead of running Wine outside the sandbox.
- **Three optional settings of the signed policy**: `compat.direct_wine`,
  `updates.channel` and `security.required_edr`, left out unless an
  administrator sets them; the agent writes `managed-update.conf` and
  `managed-security.conf` and starts the two root units. The dashboard's
  policy editor and policy view show them.
- **EDR as a requirement that is checked**, not a product shipped. The
  `boswas status` check `edr` passes when the required agent's service is
  installed and active (`mdatp`, `wazuh-agent`, `falcon-sensor`, or any
  systemd service name) and fails, making the device non-compliant in the
  Control Plane's Compliance panel, when it is required and missing or
  stopped. The requirement comes from the signed policy or, unmanaged,
  from `/etc/boswas/edr.conf` (shipped empty). `docs/security/edr.md`
  describes deploying Defender for Endpoint, Wazuh and Falcon and
  forwarding the journal and the audit log to a SIEM
  (`systemd-journal-upload`, rsyslog over TLS, the EDR's own collector);
  none of these forwarders is shipped enabled.
- **A hardening benchmark mapped to the CIS Debian Linux Benchmark**
  (`docs/security/benchmark.md`, section numbers and titles only, no CIS
  text) and six new `boswas status` checks for it: `kernel-hardening`,
  `password-policy`, `ssh-hardening`, `core-dumps`, `time-sync`,
  `wine-direct`.
- **`SECURITY.md`** (how to report a vulnerability, with the contact left
  as `<security contact>` for the owner; proposed time limits for
  acknowledgement, triage, fixes and disclosure; scope) and
  **`docs/security/support-lifecycle.md`** (3.x follows Debian 13's
  security support, regular and LTS, the dates marked to be confirmed
  against debian.org; the update cadence; a placeholder for the
  commercial support and service levels the owner defines).
- **Seeded fuzz-style tests** of the parsers of untrusted input, without
  new crates: the shell's background file, desktop entries, the emoji and
  clipboard files, the desktop layout, control messages and the
  compositor's configuration, 400 random lines to the real compositor's
  public control socket; on the Python side policies, commands, the
  privacy allowlists, the Control Plane's API and the release tools'
  parsers. They found two bugs, fixed: a heartbeat with a number above 64
  bits made the Control Plane answer HTTP 500 (the privacy check now
  refuses numbers outside 64 bits), and a `schema` that was not a string
  raised `TypeError` in the privacy check instead of being refused.

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| reprepro or aptly | Another tool, with less control over the immutable pool and the checks after signing |
| Signatures on each package | apt ignores them; the signed `Release` with hashes is what apt verifies |
| A static sources file as a conffile | It cannot follow a channel chosen by policy |
| SPDX | CycloneDX's official schema could be obtained to validate against here |
| ACME or EST for renewal | Another server; the mutual-TLS channel already authenticates the device |
| Renewal with the same key | A key that leaked once would stay good for ever |
| Automatic re-enrolment | It needs a standing enrolment secret on the device |
| A signature on every audit event | Too costly per event; a checkpoint covers all events before it |
| `dpkg-statoverride` making Wine `root:group 0750` with a setgid helper | bubblewrap sets no-new-privileges, so a setgid helper cannot work, and the tests forbid setgid files |
| Diverting `/usr/bin/wine` | Cosmetic: the loaders can be called directly |

**Left out, and what cannot be done from here.**

- **The key ceremony and the repository server:** until the public key is
  committed and a server serves the repository, releases are not signed
  and devices have no Boswas source. `build.sh` does not call
  `generate-sbom.py` or `sign-artifacts` (the signing key is deliberately
  not on the builder); the release manager runs them on the signing host.
  *(Changed by ADR-0072: `build.sh` writes the SBOM in every build, from
  the chroot's dpkg status before the chroot is removed, as
  `build/output/<image>.sbom.cdx.json`; the round-8 image's has 2,028
  components. Signing stays on the signing host.)*
  The builder image needs `gpg` (and, optionally, the CycloneDX schema
  files with `python3-jsonschema`), otherwise the release tests are
  skipped.
- **An external security review or penetration test:** none has taken
  place; it needs an outside party.
- **A service agreement:** the owner's to define
  (`support-lifecycle.md`, placeholders).
- **CIS certification:** Boswas OS has not been assessed by CIS or with
  CIS-CAT; the section numbers follow the Debian 12 benchmark v1.1.0 and
  are marked to be confirmed.
- **A user's own Wine binary** (copied or downloaded into the home folder)
  is not blocked: that would need home folders mounted `noexec` or
  application allow-listing. *(The review found two more routes that stay
  open: Debian's loader started through the dynamic loader, and user
  namespaces; see Consequences.)*
- **SIEM forwarding drop-ins** shipped disabled (they would belong in
  `boswas-security`); `edr.md` documents the settings instead.
- **TPM-backed device keys:** the device key stays a root-only file.

**Consequences.**

- **Security review (internal, round 8).** After batch A was merged, three
  reviewers of the project read its code (`git diff 7d353db 0fb784b`,
  ADR-0065 to ADR-0069) for real vulnerabilities, and two more workers
  confirmed every finding against the code and fixed it, each with a
  regression test that fails on the code before the fix. No outside party
  took part: this is not an external review or a penetration test.
  In this record's area:
  - **Medium, a renewal in flight undid a re-enrolment,** so a stolen
    certificate survived the administrator's attempt to replace it: a thief
    renewing with the device's key and certificate could overwrite the
    re-enrolled certificate, the real device was refused and the thief held
    the only valid certificate (proved with a forced interleaving). Fixed:
    inside the write transaction the presented certificate must still be the
    device's current or hand-over one, and the update is bound to it and to
    an active device; otherwise `CERTIFICATE_REVOKED` and a `SECURITY_EVENT`,
    and the certificate already issued is never registered. Holding the
    database's write lock across the openssl calls was rejected: it would
    serialise all writes. **Remaining:** a stolen key and certificate can
    still renew until the device is retired or re-enrolled, by design;
    re-enrolment now reliably ends it.
  - **Medium, `DIRECT_WINE="deny"` could be bypassed with system files
    only, while `boswas status` said PASS:** the in-sandbox runner
    `winapp-exec`, run on the host, entered `boswas-winapp` and started Wine
    there, with the network and without bubblewrap, catalog or policy; the
    dynamic loader, a bind mount in a user namespace and a copied Wine were
    other routes; and logins, cron and at did not wait for the policy unit.
    Fixed: bubblewrap binds the runner, read-only, to
    `/run/boswas-winapp/winapp-exec`, a path that exists only inside the
    sandbox (nothing creates it on the host, and only root could), and
    `boswas-winapp` attaches only there; started on the host the runner is
    unconfined, exits 77, and a loader it starts enters `boswas-wine-direct`.
    Drop-ins make `systemd-user-sessions`, `cron` and `atd` want
    `boswas-wine-policy.service` and start after it (`Wants=`, not
    `Requires=`: a failure does not keep anyone from signing in; it shows in
    `boswas status` and makes the device non-compliant). `wine-direct`'s
    PASS now says it stops casual use, not a determined user, and warns when
    `/run/boswas-winapp` exists on the host. **Remaining:** three routes
    stay open: the dynamic loader (`/lib64/ld-linux-x86-64.so.2
    /usr/lib/wine/wine64`); user namespaces (`unshare`, or `bwrap` itself,
    binding the loader elsewhere, or binding the runner at
    `/run/boswas-winapp/winapp-exec` with the user's own mounts, which gives
    `boswas-winapp` confinement outside the catalog and the policy); and a
    copied Wine build. Closing them needs home and temporary directories
    mounted `noexec`, restricted unprivileged user namespaces, or application
    allow-listing. Not run: AppArmor enforcement, bubblewrap attaching the
    runner and the units' order under systemd (this kernel has no AppArmor
    and bwrap is not installed here).
  - **Low, one key signs every channel, and apt does not tie a channel to
    its suite:** a compromised mirror could serve the dev channel's signed
    release under the stable path on a device's first update. Fixed:
    `boswas-apt-sources` also writes `/etc/apt/preferences.d/boswas-channel.pref`
    before the source (origin Boswas with the channel's codename at 500,
    every other Boswas release at -1) and removes it with the source;
    `boswas-os` removes it on purge. Tested with apt itself (the swapped
    suite has no candidate). **Remaining:** one key still signs every
    channel, so a compromise of that key affects stable devices too;
    per-channel signing subkeys are the follow-up.
  - **Low, "a renewal needs a new key" compared the keys' PEM text:** the
    same EC key with a compressed point renewed. Fixed: keys are compared
    as canonical DER through `openssl pkey`.
  - **Unchanged note:** a forged `AUDIT_CHECKPOINT` line in the journal can
    only cause a false "tampered" alarm, never a pass.
- **New privileged paths:** two root units, `boswas-apt-sources.service`
  (writes one file in `/etc/apt/sources.list.d`, no network, no
  capabilities) and `boswas-wine-policy.service` (runs `apparmor_parser`
  with fixed arguments, `CAP_MAC_ADMIN` only); the agent starts both after
  applying a policy. The Control Plane gains a route on the device port
  (renewal) and a second private key (audit).
- **Renewal:** a stolen device key and certificate can keep renewing
  until the device is retired, as they could keep working before; two
  certificates are valid for the short hand-over.
- **Checkpoints do not detect** changes after the newest checkpoint that
  an external copy holds (at most one interval), or changes by someone who
  holds the audit key and every copy of the checkpoints.
- **Compatibility:** an older agent refuses a policy that uses the new
  settings and keeps its current one; policies without them stay valid.
- **Privacy:** a new outgoing message (`boswas-certificate-renewal/1`:
  the device ID and a CSR) and seven new posture check IDs in the
  compliance report (`docs/security/privacy.md`).
- **Verified:** on the merged tree build/scripts 27 tests, `boswas-os` 7
  (1 skipped), `boswas-compat` 124 (2 skipped), the device agent 118, the
  Control Plane 102, the CLI 47, the Compatibility Manager 111, the
  desktop workspace 725 (the Rust fuzz tests among them, with Rust 1.85),
  the static checks 88; after the review's fixes, on 1026162,
  build/scripts 28, `boswas-os` 9 (2 skipped), `boswas-compat` 132 (2
  skipped), the device agent 127, the Control Plane 121 (the reviewer's
  forced renewal interleaving, a renewal racing the first use of the new
  certificate, a retirement during renewal, a compressed EC key), the CLI
  55; the channel pin tested with apt 2.7 (the swapped suite has no
  candidate, the right one gets 500); both AppArmor profiles compile and
  the policy unit passes `systemd-analyze verify`. **apt itself** (2.8, with `gpgv`), with a private
  configuration and the `.pgp` keyring, over `file:` and local HTTP:
  accepted the signed repository and fetched indexes by hash; refused
  another key (`NO_PUBKEY`), one changed byte of `InRelease` (`BADSIG`), a
  changed `.deb` (hash mismatch) and expired metadata. **The SBOM**
  validates against the official CycloneDX 1.5 schema, and the validator
  rejects a wrong licence ID. **Renewal** end to end over real mutual TLS
  between the real agent and the real Control Plane: renewed, the old
  certificate working until the new one was used and then refused with
  `CERTIFICATE_REVOKED`, expiry leading to re-enrolment. **Tampering** made
  directly in the SQLite file was detected: edited, removed and reordered
  events, a recomputed chain, deleted checkpoints, a forged checkpoint,
  and a rewrite re-signed on the server (caught by the external copy).
  Both AppArmor profiles compile. Screenshots of the real dashboard in a
  headless browser (the device page with EDR and renewal, the policy
  editor, audit verified and tampered) were looked at.
- **Not verified:** Debian 13's apt with `sqv` (a downloaded `sqv` could
  not be run here; the tests switch to it where it is installed, as in the
  Debian 13 builder); real AppArmor enforcement (this kernel has none; a
  live test is ready: the compat tests as root with
  `BOSWAS_WINE_DIRECT_LIVE=1`), and whether `CAP_MAC_ADMIN` alone is
  enough for the unit; the two units under systemd; the EDR vendors'
  support of Debian 13; the CIS section numbers; Debian 13's end-of-support
  dates; a real SIEM; the package build, lintian, the package stage, the
  image build and any boot. *(Since ADR-0072 the package build, lintian,
  the package stage and the image build have run, and the image was
  booted in QEMU: AppArmor is enabled in its kernel, the
  `boswas-wine-direct` profile was loaded at boot (so the policy unit's
  one capability was enough there), `wine` and `wine64` started directly
  were denied, `winapp-exec` run on the host exited 77, the compat tests
  as root with `BOSWAS_WINE_DIRECT_LIVE=1` passed 18 of 18, and
  `boswas status` reported `wine-direct` PASS. The image's SBOM was not
  validated against the CycloneDX schema; Debian 13's apt (with `sqv`)
  against a Boswas repository, the key ceremony and a Windows application
  in the real sandbox were not tried.)*

**Revisit when** the key ceremony has taken place and the repository is
served (then: unattended upgrades for the Boswas suite, signing in the
release pipeline), the first device runs with AppArmor enforcing, an
auditor names the CIS edition, or the owner defines the service levels.

## ADR-0070 Device encryption like BitLocker: TPM unlock, recovery keys and escrow, Secure Boot as policy

Changes ADR-0003 (the guided encrypted installation also gets a recovery
key and, at the first boot, a TPM protector), ADR-0017 (a third private
key on the Control Plane, for escrow, and database schema version 3),
ADR-0020 (two more optional policy settings), ADR-0024 (five operations
of the privileged helper, three of which take a key on their standard
input) and ADR-0029 (the boot screen asks for a recovery key). Round 8,
second batch, of 2026-12-06 (see ADR-0065).

**Context.** The buyer: "Secure Boot is only reported, not enforced. The
TPM is detected but not used, so every boot needs a typed disk
passphrase. With BitLocker the TPM unlocks the disk and recovery keys are
stored in Entra ID. We found no recovery-key escrow in your docs. Who
resets 1,200 forgotten passphrases?" The security baseline said: TPM
"Not yet used for keys", Secure Boot "not enforced as a policy". The
image builds its initramfs with initramfs-tools; Debian 13 has clevis 20
(`clevis-luks`, `clevis-tpm2`, `clevis-initramfs`) for it.

**Decision.**

- **The protectors of the system disk, like BitLocker's**
  (`packages/boswas-sysops/boswas_sysops/disk.py`). The LUKS2 volume that
  holds `/` (found from `/proc/self/mountinfo` and the device-mapper chain
  in sysfs, LVM on LUKS included) has:
  - **a TPM protector:** a random key sealed by the TPM 2.0 with clevis's
    `tpm2` pin, bound to **PCR 7** in the sha256 bank (the Secure Boot
    state and keys). PCRs 4 (boot loader), 9 (kernel and initramfs as
    GRUB measures them) and 14 (shim's MOK list) can be added by
    `TPM_PCRS` in `/etc/boswas/disk-encryption.conf` or by the signed
    policy's `security.tpm_pcrs`; 7 is always included. Only clevis
    tokens with the `tpm2` pin count as TPM protectors;
  - **a recovery key:** 48 decimal digits in 8 groups of 6
    (`recoverykey.py`, `secrets.randbelow(10**48)`: about 159.4 bits from
    the kernel's generator), the passphrase of a keyslot of its own (PBKDF2
    with 1,000 iterations, because the key itself is high-entropy;
    passphrases that people chose keep cryptsetup's Argon2id), with a LUKS2
    token of type `boswas-recovery` that holds only a random 128-bit key ID
    (not derived from the key). The ID's first 8 hex digits, upper case,
    are shown at boot and in the dashboard, like BitLocker's "Recovery key
    ID", so a helpdesk finds the right key;
  - **the installer's passphrase,** removed once the other two work
    (`INSTALLER_PASSPHRASE="remove"`, the default) or kept as a second way
    in (`"keep"`). Keyslots of other tokens are left alone.
  - Every change adds and verifies the new protector (cryptsetup's
    `--test-passphrase` against its keyslot; a new TPM protector must
    first be unsealed by the TPM) before an old one is removed, so a
    verified way into the volume always remains; one change at a time (a
    lock file).
- **The device's own copy of the recovery key:**
  `/var/lib/boswas/disk/private/recovery-key.json` (directory 0700, file
  0600, root), on the encrypted root file system itself, as BitLocker keeps
  its numerical password readable to administrators. With it the
  operations below need no typed key, the device agent can escrow the key
  and `recovery-key-show` can show it. **Keys never appear in arguments,
  the environment, a log or a temporary file:** they reach `cryptsetup`
  and `clevis` on standard input or on a pipe descriptor (`@KEY_FD@`),
  and the runner allows that only for its list of keyed commands.
  `/var/lib/boswas/disk/state.json` (0644) is what unprivileged programs
  read: the protectors, the key ID, the policy and the last boot's TPM
  result, never a key.
- **Typed operations of `boswas-sysops`**, each with its polkit action:
  `tpm-status [--check-tpm]` (read-only, `yes`; `--check-tpm` asks the TPM
  to unseal now, changing nothing), `tpm-enroll [--remove-passphrase]
  [--key-on-stdin]`, `tpm-reseal [--key-on-stdin]` (after a firmware or
  Secure Boot change), `recovery-key-rotate [--key-on-stdin]`
  (`auth_admin_keep`), and `recovery-key-show` (`auth_admin`: an
  administrator's password every time). Without the stored copy the
  changes need the passphrase or recovery key, typed as the first line of
  standard input. An unexpected error of these five is reported without
  its text. Contract: `platform-contracts.md`, section 1.
- **The lifecycle.**
  - **Installer:** the preseed's `late_command` runs `disk-protect`
    (shipped by `boswas-sysops` as `/usr/lib/boswas/installer/disk-protect`).
    It takes the passphrase partman-crypto used from partman's key file in
    the installer's RAM disk and feeds it on standard input to `in-target
    /usr/libexec/boswas/disk-encryption installer-setup`, which adds the
    recovery key and its stored copy and leaves
    `/var/lib/boswas/disk/provision-pending` for the first boot; that side
    prints the key's ID only. `disk-protect` then shows the key and its ID
    once in a debconf note, asks whether it was written down until the
    answer is yes, and clears it from debconf's database. With
    `DEBCONF_DEBUG` set (debconf would log the dialog) the key is not
    shown and Control Center offers the backup later. Nothing there fails
    the installation: on any problem the disk keeps the installer's
    passphrase, as before.
  - **First boot:** the installer's passphrase is typed once.
    `boswas-disk-encryption.service` (every boot: `disk-encryption boot`)
    then seals the TPM protector to this boot's PCRs with the stored
    recovery key and removes the installer's passphrase (policy), with up
    to three attempts over three boots. The installer itself seals
    nothing: its own boot, from the installation medium, measures other
    values into the PCRs. With `TPM_PROTECTOR="off"` or without a TPM 2.0
    the passphrase stays the way to start the device.
  - **Later boots** need no prompt. `boswas-recovery-key-rotate.service`
    replaces a key the Control Plane handed out (below).
- **Unlock at boot** (`security/disk-encryption/initramfs/local-top`,
  installed by `boswas-security` as
  `/usr/share/initramfs-tools/scripts/local-top/boswas-tpm-unlock`). It
  runs before cryptroot (whose prerequisites name every other `local-top`
  script) and handles only crypttab entries that are LUKS2, have the key
  `none`, no `keyscript` and no `header`, and carry a clevis token. It
  waits up to three seconds for `/dev/tpmrm0` (loading `tpm_crb` and
  `tpm_tis`), decrypts the token's JWE with `clevis decrypt` and pipes the
  key into cryptsetup-initramfs's own `unlock_mapping`, so crypttab's
  options apply as in cryptroot; cryptroot then leaves the open mapping
  alone. It records the result in `/run/boswas-disk/unlock` (directory
  0755, file 0644: `MAPPING`, `TPM` = `unlocked`, `refused`, `absent` or
  `error`, `AT`). When the TPM refuses (Secure Boot keys or settings,
  firmware or boot loader changed, the disk in another computer), finds
  no TPM or fails, it sends the boot screen `boswas-bootsplash recovery
  DISK --key-id ID --reason tpm-refused|no-tpm|tpm-error [--passphrase]`,
  so the prompt cryptroot opens next asks for the recovery key; without
  the boot screen it writes the same on the console. It never fails the
  boot; clevis-initramfs's own loop stays a second way.
- **The boot screen's recovery prompt** (`boswas-bootsplash`, protocol
  request `RECOVERY`): "Recovery key ID: 1A2B3C4D", the reason in a
  sentence, and a field of 48 digits that takes digits only and inserts
  the dashes itself; an incomplete key shakes the field; with
  `--passphrase` it takes the passphrase too. The buffer is wiped after
  use and its debug output redacted.
- **Control Center, Privacy & security > Device encryption**
  (`deviceencryption.py`, `ui/settings/deviceencryption.py`): encrypted or
  not, the TPM protector and its PCRs, the recovery key's ID and where it
  is backed up (escrowed, or for the person to back up), a passphrase that
  also starts the device, a last boot that needed the recovery key, a
  replacement the organisation asked for, Secure Boot that the policy
  requires; "Turn on TPM unlock…", "Seal again…", "Back up recovery
  key…" (the key shown once on two lines, never on the clipboard, saved
  only as a new `.txt` file on a removable drive, created with
  `O_EXCL|O_NOFOLLOW`, mode 0600) and "Replace recovery key…". Showing the
  page reads world-readable files and starts nothing privileged.
- **Notices on the desktop** (`boswas-control-center --security-notices`,
  started at sign-in from `/etc/xdg/autostart/com.boswas.SecurityNotices.desktop`):
  "This device started with its recovery key" (seal again after a
  firmware or Secure Boot change, else tell the IT department), and,
  where the policy requires Secure Boot and it is off, "Secure Boot is
  off", critical and resident, again at every sign-in.
- **Escrow of the recovery key to the Control Plane**, like Entra ID's
  BitLocker keys:
  - **Format** (`boswas_agent/escrow.py`, shared by agent and Control
    Plane): RSA-OAEP with SHA-256 and MGF1-SHA-256 to a 3,072-bit escrow
    key, through `openssl pkeyutl` with the plaintext on standard input;
    the OAEP label binds the ciphertext to `boswas-recovery-key/1`, the
    device ID, the volume's LUKS UUID and the key ID, so a ciphertext
    copied to another device's or key's record does not decrypt. The
    message `boswas-recovery-key-escrow/1` carries the device ID, volume
    UUID, key ID, creation time, the escrow key's ID, the algorithm and
    the 384-byte ciphertext, nothing else.
  - **The agent** (`diskescrow.py`), at each synchronisation after the
    heartbeat: when the disk's current key is not held by this Control
    Plane, it reads the root-only copy (the unit's one capability,
    `CAP_DAC_READ_SEARCH`), fetches the escrow public key over mutual TLS
    (`GET /api/v1/devices/{id}/recovery-key-escrow`), encrypts and uploads
    (`POST /api/v1/devices/{id}/recovery-keys`), and records which key is
    escrowed in `/var/lib/boswas/agent/recovery-key-escrow.json` (0644, no
    key). Failures are retried after an hour, six hours while the Control
    Plane has no escrow key, and never stop the synchronisation; leaving
    the Control Plane forgets the record.
  - **The Control Plane** (`boswas_cp/escrow.py`): `boswas-cp escrow init`
    (as root) makes the key once and never replaces it: the private key in
    `ESCROW_PRIVATE_KEY_FILE` (default
    `/etc/credstore/boswas-cp.recovery-escrow-key`, 0600 in a 0700
    directory), which the service receives through systemd's
    `ImportCredential=boswas-cp.recovery-escrow-key`, and the public key in
    `DATA_DIR/keys/recovery-escrow.pub` (0644). It stores only the
    ciphertext, key ID and volume UUID (table `recovery_keys`, schema
    version 3, migrated from 2). Where it holds the private key it
    decrypts each upload once, to refuse what no administrator could use
    later, and drops the plaintext. A newer key for the same volume
    supersedes the older ones (`RECOVERY_KEY_ROTATED`). Without the private
    key on the server devices still escrow, and retrieval happens on a host
    that has it (`boswas-cp recovery-key show`).
  - **Retrieval:** administrators only, with local operator tokens and
    single sign-on alike, and a reason of 10 to 500 characters (the ticket
    and who asked). The audit event `RECOVERY_KEY_RETRIEVED` (who, the
    key's short ID, the volume, why) is written in the hash chain of
    ADR-0069 in the same transaction, before the key is answered, with
    `Cache-Control: no-store`. The device is asked to replace the key: the
    next heartbeat answer names it (`recovery_key_rotation`), the agent
    writes `/var/lib/boswas/agent/recovery-key-rotation.json` and starts
    `boswas-recovery-key-rotate.service`, which rotates the key only while
    it is still the current one, and the agent escrows the new key. Audit
    events never contain a key or a ciphertext. Viewers list the keys'
    metadata (IDs, dates, who retrieved them) by device or by the 8 digits
    shown at boot; the dashboard has a Recovery keys page, a panel on the
    device and a retrieve dialog with the reason field.
- **Secure Boot as policy.** A signed policy with
  `security.require_secure_boot: true` makes the agent write
  `REQUIRE_SECURE_BOOT="yes"` to `/var/lib/boswas/agent/managed-security.conf`;
  `boswas status` then reports `secure-boot` as **FAIL**, not WARN, on an
  installed system whose Secure Boot is off, that booted in legacy BIOS
  mode or whose SecureBoot variable cannot be read; the Control Plane marks
  the device `NON_COMPLIANT`, and the desktop shows the notice above.
  Unmanaged devices, devices whose policy does not require it, and the
  live session keep WARN: someone who set a device up themselves may run a
  kernel or module signed with a key they did not enrol, and a failing
  check would only report their own choice.
- **Posture checks** (`boswas_cli/encryption.py`): `tpm` PASS when a TPM
  2.0 unlocks the system disk; WARN when a TPM 2.0 is present and unused
  (or sealing is pending), when the last boot needed the recovery key,
  and when there is no TPM 2.0. `disk-encryption` PASS on LUKS2 with the
  protectors named ("TPM (PCR 7), recovery key 1A2B3C4D (escrowed …)");
  WARN for LUKS1, for no recovery key, and for an enrolled device whose
  key is not escrowed yet; FAIL when the root is not encrypted. Only the
  check results reach the Control Plane, as before.
- **Packages** (`boswas-disk.list.chroot`, checked against Debian 13):
  `cryptsetup`, `cryptsetup-initramfs`, `clevis`, `clevis-luks`,
  `clevis-tpm2`, `clevis-initramfs` (20-1), `tpm2-tools` (5.7-1), which
  bring `jose` and `luksmeta`. `boswas-sysops` recommends `cryptsetup-bin`,
  `clevis-luks` and `clevis-tpm2`; `boswas-security` recommends
  `clevis-initramfs` and `clevis-tpm2`.

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| `systemd-cryptenroll` with `tpm2-device=` in crypttab | systemd-cryptsetup in the initramfs needs a dracut or systemd initramfs; the image uses initramfs-tools, for which Debian ships clevis-initramfs |
| A PIN with the TPM (TPM+PIN) | clevis 20's `tpm2` pin has no PIN; `systemd-cryptenroll --tpm2-with-pin` needs the systemd initramfs above |
| Sealing the TPM protector in the installer | The installer's own boot measures other values into the PCRs; the first boot of the installed system seals it |
| PCR 4 or 9 by default | Every boot loader or kernel update would make the next boot ask for the recovery key until the protector is sealed again; there is no automatic resealing yet |
| An X25519 sealed box or an AEAD cipher for escrow | Needs `python3-cryptography` or PyNaCl, which neither the agent nor the Control Plane depends on; the `openssl` command offers no AEAD without a derived key on its command line. RSA-OAEP is one `openssl pkeyutl` call and the 55-byte key fits one block |
| Decrypting escrowed keys in the administrator's browser | Each administrator signing in through single sign-on would need the private key; a lost browser key would lose every escrowed key; the audit event could not be tied to the moment of release; the Control Plane could not check a key before accepting it |
| Failing Secure Boot on every device | It would only report what the owner of an unmanaged device chose; organisations require it through the signed policy |

**Left out.**

- **TPM+PIN, FIDO2 tokens and network-bound unlock** (Tang) as
  protectors; volumes other than the one holding `/`.
- **Resealing on its own after a firmware update** (Windows suspends
  BitLocker for one boot): the person or an administrator runs "Seal
  again" after the boot that needed the recovery key.
- **Rotating the Control Plane's escrow key:** `boswas-cp escrow init`
  never replaces it, so that escrowed keys stay readable.
- **Escrow to Entra ID or Intune:** keys go to the Boswas Control Plane
  only.
- **Remote attestation** of the measured boot: the TPM is used to seal one
  key, and `boswas status` stays a local self-assessment.

**Consequences.**

- **Who can read a recovery key:** root on the unlocked system (the stored
  copy), an administrator after a fresh polkit authentication
  (`recovery-key-show`), and a Control Plane administrator, audited and
  followed by a rotation. Whoever holds the escrow private key and a copy
  of the Control Plane's database can decrypt every escrowed key; whoever
  loses that private key loses every escrowed key (back it up offline).
- **PCR 7 alone does not cover the kernel or the initramfs.** With the
  default binding the TPM releases the disk key to any boot that has the
  same Secure Boot state and keys. The initramfs lives unencrypted in
  `/boot` and Debian does not sign it, so a person with physical access
  who can write `/boot` can make the next boot hand them the key. Adding
  PCR 9 (`TPM_PCRS="7 9"` or `security.tpm_pcrs: [7, 9]`) closes that, at
  the price of the recovery key after every kernel or initramfs update
  until the protector is sealed again. This is the same trade-off as
  BitLocker's PCR choice.
- **TPM-only unlock,** like BitLocker without a PIN: a device starts to
  the login screen with its disk unlocked and no one present; from then on
  the login and lock screens protect it. Not examined: whether the key's
  way from a discrete TPM chip is protected against probing its bus
  (attacks on TPM-only BitLocker of that kind are public).
- **New privileged paths:** five `boswas-sysops` operations, the root
  units `boswas-disk-encryption.service` and
  `boswas-recovery-key-rotate.service` (no network, `ProtectSystem=strict`),
  the initramfs script and the installer step. A refused unseal never opens
  the disk; it falls back to the recovery prompt.
- **New outgoing traffic:** `boswas-recovery-key-escrow/1` (ciphertext and
  IDs) and the request for the escrow public key, on the existing mutual
  TLS connection; the heartbeat answer may carry `recovery_key_rotation`.
- **Compatibility:** an agent older than this refuses a policy that sets
  `security.require_secure_boot` or `security.tpm_pcrs` and keeps its
  current one; policies without them stay valid.
- **Verified** on the merged tree (1026162): `boswas-sysops` 194 tests, the
  boot screen 188 (167 + 1 + 20), the CLI 55, the device agent 127, the
  Control Plane 121, Control Center 826 (6 skipped), the static checks
  88. **A real lab** (the disk worker, in this container): LUKS2 on a loop
  file with real cryptsetup 2.7, clevis, jose and tpm2-tools, bound to a
  software TPM (swtpm over a socket), driven through the real sysops code:
  `installer-setup`, the first boot's sealing and the removal of the
  installer's passphrase, the TPM's unseal opening the volume, an extended
  PCR 7 making the TPM refuse (policy check failed) and the recovery key
  working instead, resealing bringing TPM unlock back, rotation and the
  agent-requested rotation, `recovery-key-show`, a typed key with spaces
  accepted and a wrong key refused, and no key or passphrase in the
  output, the sysops log, `state.json` or the audit text (29 of 29).
  **The initramfs script itself** with the real
  `/usr/lib/cryptsetup/functions`, cryptsetup, clevis, jose and swtpm: TPM
  unlock before any prompt, the recovery request with the key ID and
  `tpm-refused` after a PCR change, the `--passphrase` form, `no-tpm`, the
  console text, a volume without a protector left alone, the record
  written (10 of 10). **Escrow over real mutual TLS** between the real
  agent and the real Control Plane (`test_cp_integration`): upload checked
  by decryption, list, retrieval with a reason and its audit event, the
  rotation request in the heartbeat, the new key superseding the old; and
  a policy requiring Secure Boot making the device `NON_COMPLIANT`.
  Pictures of the boot screen's recovery prompt (empty, partly and fully
  typed, too short, wrong, with a passphrase; 1920x1080 and 1366x768) and
  of the Control Center page in both schemes were looked at.
- **Not verified:** "unlock" in the lab means `cryptsetup open
  --test-passphrase` against the real keyslots: the container has no
  device-mapper, so no mapping was created; no real boot, no QEMU with a
  TPM, no firmware measuring PCR 7, no Secure Boot switched in OVMF, no
  real `/dev/tpmrm0` (swtpm had no resource manager; a lab-only runner
  flushed its contexts); the debconf note in a real Debian Installer and
  partman-crypto's key file there (written from the d-i sources, not run);
  Debian 13's OpenSSL 3.5 for escrow (tested with 3.0.13; the `pkeyutl`
  options are the same); the polkit dialogs, the desktop notice and the
  dashboard pages in a browser (route and script tests only); the package
  stage's new checks; the package build, lintian, the image build and any
  boot.
- *(Changed by ADR-0072, which booted the image in QEMU with OVMF's
  Secure Boot firmware and swtpm as TPM 2.0.)* **The first real
  installation found two bugs in the installer's step:** the passphrase
  fed to `in-target` on standard input was read as debconf's answers
  (no recovery key, debconf out of step, an installation that could not
  boot), and templates loaded with `debconf-loadtemplate` never reached
  the running frontend; `disk-protect` now runs the keyed call with
  debconf's variables unset and descriptor 3 closed, and loads its
  templates with `X_LOADTEMPLATEFILE`. `boswas-security` gained the
  `update-initramfs` trigger its initramfs script needs, and the boot
  unit and the rotation unit no longer fail where `/var/log/boswas` does
  not exist (the live system).
- **Verified on the image** (ADR-0072, QEMU without acceleration):
  - the installer's note with the 48-digit key and its ID, the question
    showing it again on "No"; disk-protect's log records only the key ID;
  - the first start asked for the installer's passphrase on the boot
    screen; `boswas-disk-encryption` then sealed a clevis token to PCR 7
    (sha256) and removed the passphrase in 43 s, leaving the clevis token
    and the `boswas-recovery` token; the initramfs held
    `boswas-tpm-unlock`, clevis, `clevis-decrypt-tpm2`, `tpm2_*`, jose,
    `libtss2-tcti-device`, `cryptsetup/functions` and the crypttab, and the
    kernel has `TCG_CRB` built in;
  - the second start needed no prompt (`TPM="unlocked"`); `boswas status`
    was COMPLIANT with 18 passes, `tpm` and `disk-encryption` among them;
  - with Secure Boot turned off in the firmware variables (`virt-fw-vars`)
    the boot screen asked for the recovery key with its ID and the reason
    `tpm-refused`; a wrong key was refused with a message; the key copied
    off the installer's screen opened the disk; `TPM="refused"`, and
    `boswas status` warned for Secure Boot and TPM;
  - `tpm-reseal` (through pkexec) made the next start, Secure Boot still
    off, unlock without a key; `recovery-key-rotate` replaced the key
    (a new ID);
  - neither key nor passphrase in `/var/log` (the installer's syslog and
    `cdebconf/questions.dat` included), `/var/cache/debconf`,
    `state.json`, `/etc` or the journal.
- **Still not verified:** the desktop notice after a start with the
  recovery key (on the image it failed: Debian's QtDBus refused the
  `Notify` call with a `QVariantMap` argument; fixed since with a typed
  proxy, ADR-0073, and tested with Debian 13's Qt against a stand-in of
  the shell's service, not yet on an image); Control Center's Device
  encryption page and its Seal again in a session; the polkit dialogs;
  escrow on the image (no Control Plane host); a real TPM, a vendor's
  firmware, PCR 7 after a firmware update, and how long the initramfs
  takes to load on hardware (142 MB on that image; an installed system's
  takes only its own graphics drivers since ADR-0073); the boot-test
  scenario `tpm` run unattended.

**Revisit when** a boot on hardware or in QEMU with a TPM shows a
difference, Debian's clevis gains a PIN or the image moves to a systemd
initramfs (then: TPM+PIN), kernel and initramfs updates can reseal the
protector themselves (then: PCR 9 by default), or a fleet needs escrow
to Entra ID.

## ADR-0071 Displays and sessions: sharp X11 apps on scaled screens, a second GPU, NVIDIA, Switch user and a shortcut editor

Changes ADR-0034 (X11 windows drawn at scale 1 and enlarged), ADR-0026
and ADR-0036 (no outputs on a second GPU, no NVIDIA proprietary driver;
HDR still missing), ADR-0055 (sharp X11 programs left out), ADR-0062 (no Switch
user; the shortcuts fixed in the code), ADR-0028 (the lock is reported to
logind) and ADR-0030 (a second greetd for switching user). Round 8,
second batch, of 2026-12-06 (see ADR-0065).

**Context.** The buyer: "Multiple monitors: second graphics card, HDR and
NVIDIA's own driver unsupported. Switching user: no. Older programs on
high-resolution laptops: drawn small and enlarged, so they look blurry."
The documentation said so: X11 at scale 1 and enlarged (ADR-0034), no
second GPU, HDR or NVIDIA (ADR-0036), "greetd cannot keep one session
running while another person signs in" (ADR-0062), and "The shortcuts are
fixed; there is no shortcut editor".

**Decision.**

- **Sharp X11 applications: `[xwayland] scaling = "native"`** (the
  default; `crates/boswas-compositor/src/xscale.rs`,
  `handlers/xwayland.rs`). Smithay 0.7 already scales one client's
  coordinates (`CompositorClientState::set_client_scale`, applied to
  `wl_output`, `xdg_output`, pointer and touch input, X11 geometry and
  drawing); the Xwayland client gets the largest scale of the monitors (at
  most 4), so the X server sees each monitor's real pixels and an X11
  buffer is shown pixel for pixel. The toolkits are told the scale:
  XSETTINGS (`Xft/DPI` 96 × scale, `Gdk/WindowScalingFactor` the whole part
  of the scale, `Gdk/UnscaledDPI`, the cursor theme and size, Xft hinting),
  read by GTK 2 and 3, Qt 5.15 and 6, Chromium and Electron and Java; and
  the root window's `RESOURCE_MANAGER` (`Xft.dpi`, `Xcursor.size`,
  `Xcursor.theme`, other entries kept), written with x11rb on a thread of
  its own, read by Xlib and Xft programs such as xterm and by libXcursor.
  The scale is worked out again on every turn of the event loop and
  applied only when something changed; X11 windows keep their place and
  size on the desktop when it changes. On a monitor with a smaller scale
  X11 windows are drawn larger and shown smaller (sharp, slightly soft),
  because one X server serves every monitor. `GDK_SCALE` and
  `QT_SCALE_FACTOR` are not set: they would reach the Wayland applications
  too and scale them twice. `scaling = "enlarge"` keeps the old way (scale
  1, 96 DPI, enlarged by the compositor) for programs that ignore every
  hint (xeyes, xclock, old Motif programs); it applies to all X11
  programs of the session at once. Xwayland 24.1.6 in Debian 13 needs no
  flag for this (its `-hidpi` works only rootful). Control Center:
  System > Display > "Older apps". The `version` reply's `x11` says the
  display, scale, DPI and the resources written.
- **Monitors on a second graphics device** (`backend/udev.rs`,
  `gpus.rs`, `gpucopy.rs`). One device is the **primary**: `[graphics]
  primary` (`card1`, `/dev/dri/card1` or a PCI slot), else the one the
  firmware booted with (`boot_vga`), else the first that works. It draws
  every frame, imports the applications' buffers and is the device
  linux-dmabuf offers. **Every other device with connectors** (the
  discrete GPU's HDMI port on a hybrid laptop, a USB dock's display
  adapter, a second card) shows copies: the primary draws that monitor's
  frame off screen at its scale and rotation, reads it back into memory,
  and the second device scans it out with pixman from dumb buffers
  through a private scale-1 output. A device that appears is added (a
  dock); losing the primary releases every device and the primary is
  chosen again; a device without connectors (a render-only GPU) is
  released again. A second device's output is called `cardN-CONNECTOR`
  when its connector's name is taken already.
- **NVIDIA's own driver:** nothing in the compositor refused it; it uses
  the GBM path. `boswas-desktop` installs
  `/usr/lib/modprobe.d/boswas-nvidia-drm.conf` (`nvidia-drm` and
  `nvidia-current-drm` with `modeset=1 fbdev=1`), because Debian 13's
  driver (the 550 series, non-free) does not turn kernel mode setting on
  by itself, and without it the compositor finds no display on such a
  GPU. The driver itself is not on the image (non-free); GBM also needs
  `libnvidia-egl-gbm1` (contrib, 1.1.2.1-1).
- **HDR: groundwork only** (`backend/edid.rs`). The EDID's CTA-861 HDR
  static metadata (PQ, HLG, luminance) and colorimetry (BT.2020 RGB) are
  read, and the `outputs` reply reports them per monitor as `hdr`, with
  `enabled` always `false`.
- **Switch user.** On the Ctrl+Alt+Del screen and in Start's account
  menu (`crates/boswas-shell/src/switchuser.rs`), offered where the
  compositor says the helper exists. The shell sends the trusted
  `switch-user`:
  - the compositor **locks first** (applications are neither drawn nor
    given input from then on, and the lock closes the shell's dialogs and
    the agents' questions), then sets logind's **LockedHint** of its
    session (`logind.rs`; it now sets it on every lock and clears it on
    every unlock), and only then runs `[switch_user] command` (system
    files only; default `pkexec /usr/libexec/boswas/sysops switch-user`),
    whose result comes back as the `switch-user` event; a failure is
    shown on the lock screen, also one that starts later;
  - **`boswas-sysops switch-user`** (`switchuser.py`, polkit `yes` for the
    active session; it changes nothing of the system) refuses
    (`NOT_ALLOWED`) unless logind's session in front of seat0 is the
    caller's own, local (not remote), active, graphical user session with
    LockedHint set. It then starts `boswas-switch-greeter@N.service`
    (N = 1 to 4, `LOCKED` when all are in use, a failed one reset first),
    a second greetd with `/usr/share/boswas/greetd-switch.toml`: `vt =
    "next"`, `switch = true`, the same login screen as `boswas-greeter
    --switch` as `_greetd`, so Other user, domain accounts and the screen
    reader are there too;
  - **on that login screen** the people signed in already (logind's local
    graphical sessions on seat0) are marked "Signed in"; choosing one
    shows "Go to this account", which asks logind to bring that session to
    the front (`ActivateSession`; polkit's `org.freedesktop.login1.chvt`
    allows it for the active session), and only a locked session is
    brought there. Signing in by name as someone who is signed in goes to
    their session too: **one session per person.** The session's own
    **lock screen is the only way back.** A login screen started with
    `--switch` ends once it has handed over, and its greetd with it (exit
    status 1, which the unit counts as success); the first greetd stays.
- **A shortcut editor: `[shortcuts]`** (`shortcuts.rs`). 47 actions, each
  with up to four combinations (`files = "Super+E"`, a list, or `[]` for
  none); the defaults are the Windows set of ADR-0062, unchanged, and are
  written out in the shipped `compositor.toml`.
  - `lock` (Super+L) and `security_options` (Ctrl+Alt+Del) cannot be
    changed, and their keys cannot be given to anything else; the
    families that are not single actions keep their keys and cannot be
    taken: Super alone, Super+1 to 9 with and without Shift, Alt+Tab and
    Alt+Shift+Tab, Ctrl+Alt+F1 to F12. A combination needs Super, Ctrl or
    Alt, except a function key, Print, Pause and Scroll Lock.
  - A conflict is won by the action set in the more specific file (the
    user's, then the administrator's, then the shipped file, then the
    built-in defaults), between actions of one file by the table's order;
    the loser gets a warning. An unknown action name or a value of the
    wrong type makes the whole file ignored, as any unknown key does; a
    combination that cannot be read, is reserved or is taken is a
    warning. `reload-config` applies it.
  - `[screen_reader] shortcut` and `[color_filter] shortcut` stay the
    switches; `[shortcuts] screen_reader` and `color_filter` choose the
    keys (no migration). The screen reader's combination still works on
    the lock screen and the screen reader can never grab it.
  - **Public control commands:** `shortcuts` (the combinations in use,
    their defaults and which are reserved) and `capture-keys` (records the
    next combination instead of running it, `keycapture.rs`): only for the
    process whose window has the keyboard (the connection's kernel peer
    credentials compared with the focused client's), never Super+L,
    Ctrl+Alt+Del, the screen reader's shortcut, Ctrl+Alt+F1 to F12 or the
    media keys; locking, a change of focus, Escape alone or 30 seconds end
    it. Without it Super+E would open Files instead of being recorded:
    a Qt application cannot inhibit the compositor's shortcuts.
  - **Control Center, Accessibility > Keyboard shortcuts**
    (`shortcuts.py`, `ui/settings/shortcuts.py`): every action in groups
    with its keys, Change (records through `capture-keys`, else from its
    own key events), conflicts resolved by writing both actions, the
    reason for a refused combination, Reset, Reset all, and the fixed
    shortcuts listed. Its rules are tested against the compositor's
    source and the shipped file.

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| Xwayland's `-hidpi` | It works only in rootful mode |
| The smallest monitor scale for X11 | Blurry on the monitor that needs the pixels most, the laptop's own panel |
| A scale per X11 application | One X server per application |
| `GDK_SCALE` and `QT_SCALE_FACTOR` in the session | They reach Wayland applications too, which would be scaled twice |
| Smithay's multi-GPU renderer (`renderer_multi`, `GpuManager`) | It needs the `aliasable` crate, which is not in the lock file, and every custom element of the compositor (glass, effects) would have to be ported to its frame type. It remains the faster path for later |
| Each GPU drawing its own monitors | Importing a client's buffer into another vendor's GPU fails, so windows would be missing there |
| One greetd for everything | greetd shows one login screen and, once someone has signed in, waits for that session to end; it cannot show a second login screen while it runs |
| Switching virtual terminals from the compositor, without a second login screen | Nobody could sign in on the other terminal |
| Another display manager | A second login stack beside greetd, ADR-0030 |
| Migrating `[screen_reader] shortcut` into `[shortcuts]` | Settings' Narrator page and existing files use it as the on/off switch |

**Left out, and what it would take.**

- **HDR:** the colour-management protocols `wp_color_manager_v1` and
  `wp_color_representation_v1` (their code is generated in
  wayland-protocols 0.32.12, in the lock file; Smithay 0.7 has no server
  side, so Boswas would write it); the KMS connector properties
  `HDR_OUTPUT_METADATA`, `Colorspace` and `max bpc`, which Smithay 0.7's
  `DrmCompositor` cannot add to its commits (an upstream change or a commit
  path of Boswas's own); 10-bit scan-out (`XRGB2101010`); compositing in
  linear light (SDR mapped to PQ at a reference white, HDR tone-mapped to
  the monitor's luminance), which needs GLES shaders, not pixman; an HDR
  switch and an SDR brightness in Settings; screenshots and screen sharing
  mapped back to SDR. Clients that would use it: mpv 0.40, GStreamer,
  browsers.
- **Super+K (Cast to a wireless display):** still neither handled nor
  documented as a shortcut. Debian 13 has `gnome-network-displays`
  0.96.0-1 (Miracast and Chromecast); it needs a Wi-Fi adapter with P2P,
  NetworkManager and wpasupplicant or iwd, GTK 4 and libadwaita, the
  GStreamer RTSP server and a portal ScreenCast (which here captures whole
  monitors through the consent question), and the firewall opened for
  RTSP control (TCP 7236) and RTP. Either that application ships as the
  Cast window (it has no D-Bus API for a flyout), or Boswas writes its own
  Miracast source (NetworkManager's Wi-Fi P2P on D-Bus, WFD/RTSP
  negotiation, H.264 encoding, MPEG-TS over RTP) behind a Super+K flyout.
  Both need hardware to test.
- **Second devices:** the copy reads back and copies the whole frame of
  each such monitor (no damage tracking yet); those monitors get no
  variable refresh rate; applications are not offloaded to a discrete GPU
  (no PRIME offload).
- **NVIDIA:** no explicit sync (`linux-drm-syncobj-v1`; Smithay 0.7 has
  `wayland::drm_syncobj`), so Xwayland and GL clients may flicker; where
  its GLES path fails, pixman is the fallback.
- **Switch user:** a login screen left in the background (the person went
  back with Ctrl+Alt+Fn) runs until it hands over, bounded by the four
  slots; reusing an idle greeter session instead of a new slot is not
  built.
- **Toolkits:** only xterm and xclock were looked at. At 125 to 175 % GTK 3
  and Java use the factor 1 (GTK with larger text); Wine on X11 uses its
  own DPI setting, and WinCompat runs Wine on Wayland anyway (ADR-0034).

**Consequences.**

- **Switch user's privileged step** runs only for the person whose own,
  local, locked session is in front, and it only starts a login screen.
  **Remaining risk:** logind lets the owner of a session set its
  LockedHint, so any program of that person can set the hint on an
  unlocked session and start a login screen in front of it; it gains
  nothing its code could not do already, and that login screen still
  refuses to bring an unlocked session to the front. Ctrl+Alt+F1 to F12
  switch virtual terminals without locking, as before.
- **`capture-keys`** is the one new public command that changes what keys
  do; it serves only the focused program and never takes the lock, the
  security screen, the screen reader's shortcut, VT switching or the
  media keys. `shortcuts` tells what the configuration files say anyway.
- **The X11 resource writer** uses the X server's socket like any X11
  client; X11 programs can still watch each other (ADR-0034).
- **The modprobe file** changes nothing on a device without NVIDIA's
  driver.
- **Rust:** no new crate; `x11rb` 0.13.2 (compositor) and `zbus` (shell)
  became direct dependencies, both already in the lock file.
- **Verified** on the merged tree (1026162): the desktop workspace 772
  passed, none failed, 11 ignored, among them: a new end-to-end test at
  800x600 and 200 % (the X root window 800x600, `Xft.dpi: 192` in
  `RESOURCE_MANAGER`, `Xft/DPI` 192 × 1024 and a scaling factor of 2 in
  XSETTINGS, a 200x200 X window covering 100x100 of the desktop, a click
  25 points into it arriving 50 X pixels in, and after `enlarge` and
  `reload-config` a 400x300 root window at 96 DPI with the window's
  desktop geometry kept); the scale with mixed monitors and the merging
  of resources; the device order and output names; the copy path between
  **two pixman renderers**, byte for byte equal to drawing directly, also
  rotated; the switch end to end on the headless compositor (the switch
  program finds the session locked, its result arrives as an event, the
  public socket cannot ask); the logind session filter and the security
  screen's choices; the shortcut rules, layering and conflicts; `cargo
  +1.85.0 check --locked --workspace --all-targets` clean; Control Center
  826 (6 skipped), with the Keyboard shortcuts and Older apps pages;
  `boswas-sysops` 194, with the switch-user checks against a stand-in
  runner (unlocked, another person, remote, a text console, a greeter
  session, another seat, a bad session ID, the slots, the reset); the
  static checks 88. greetd 0.10.3 from Debian parsed `greetd-switch.toml`
  (it stopped at the missing PAM service; a bad `vt` is refused) and
  `systemd-analyze` accepted the unit. Pictures: xterm and xclock at 200 %
  enlarged and native (the native text sharp; xclock half the size, which
  is why "enlarge" stays), the switch on the headless compositor up to the
  lock screen showing the helper's real refusal in this container ("No
  session is in front of this screen."), the login screen with signed-in
  people, the lock screen's failure, the Keyboard shortcuts page and its
  recording dialog, Older apps, in both schemes.
- **Not verified:** nothing ran on hardware, on a logind seat, on virtual
  terminals or on a Debian 13 image: the second greetd taking a terminal,
  `ActivateSession` bringing a locked session back, LockedHint against a
  real logind, `pkexec`; the DRM paths of a second device (compile-checked
  only), a hybrid laptop, a USB dock, NVIDIA's driver; Qt 5, GTK,
  Electron and Java reading the scale (from their documentation); the
  package stage's new checks (run against the files laid out as the
  package installs them, without a package); the package build, lintian,
  the image build and any boot. *(Since ADR-0072 the package build,
  lintian, the package stage, with this record's checks, and the image
  build have run. Nothing of this record was tried in the image's boots
  (one virtual display on one graphics device): not Switch user, X11
  programs or the shortcut editor.)*

**Revisit when** Smithay has a server side for colour management and
connector properties in its DRM compositor (then: HDR), a hybrid laptop
or dock shows the copy's cost (then: Smithay's multi-GPU renderer), logind
or greetd can keep sessions apart without a second greetd, or a Cast
target is chosen.

## ADR-0072 The real image: built from Debian 13's mirrors, booted with Secure Boot and a TPM, installed with disk encryption; and a hardware certification kit

Changes ADR-0003 (the installer's disk-protect step had to be rebuilt
around debconf), ADR-0004 (the image check requires and refuses more
packages), ADR-0009 (the build: separate mirrors for the image's own
sources, packages built beforehand, an SBOM in every build), ADR-0023
(the firmware index could not be built), ADR-0069 (`build.sh` writes the
SBOM) and ADR-0070 (the units on the live system, the initramfs trigger,
and what the boots showed). Round 8, after its second batch, 2026-12-06
(see ADR-0065). *(The bugs this record lists as found and not fixed were
fixed afterwards in the tree, ADR-0073; no image has been built with
those fixes yet.)*

**Context.** Among the buyer's gaps: Boswas OS had "never run on real
hardware or from its own image on Debian 13". That was so. No ISO had
been built since the native desktop replaced Plasma; the last image that
booted was the KDE Plasma image of 2026-11-12. The packages of the
native desktop had been booted only on another distribution's base
system (ADR-0044). The package lists of the native desktop and of round
8 had never been resolved by APT, and the QEMU boot test had been
rewritten for the new desktop and never run.
Device encryption (ADR-0070) had run only in a lab without
device-mapper, a boot or a firmware. And there was no way to tell
whether a given laptop model works, short of trying everything by hand.

**Decision.**

- **The image is built from Debian 13's own mirrors** with Debian 13's
  live-build (1:20250505+deb13u1), and `config/live-build/auto/config`
  names no mirror itself:
  - **Two sets of mirrors.** The build reads its packages from
    `BOSWAS_MIRROR` and `BOSWAS_MIRROR_SECURITY` (bootstrap, chroot and
    the firmware index); the image's own APT sources, which installed
    devices use, come from the new `BOSWAS_MIRROR_BINARY` and
    `BOSWAS_MIRROR_BINARY_SECURITY` (lb's `--mirror-binary` and
    `--mirror-binary-security`, until now fixed `http://` URLs). A cache
    or mirror used for building is therefore never written into the
    image's sources. Their defaults stay `http://deb.debian.org/debian/`
    and `http://deb.debian.org/debian-security/`: APT checks the signed
    Release files, and an organisation that wants HTTPS sources sets the
    two variables. `build.sh` passes all four, and `BOSWAS_MIN_FREE_GB`,
    into the builder container. A static check refuses a fixed mirror in
    `auto/config`; where live-build is installed, it runs `lb config`
    with HTTPS mirrors and reads them back from `config/bootstrap`.
  - **`--debs=DIR`** takes the packages `build/scripts/build-packages.sh`
    built beforehand (the server package in `DIR/server`), so package CI
    and the image build are separate steps; `build.sh` checks that
    `boswas-os` and the Control Plane's package are there and never
    deletes that directory. In container mode `DIR` must be inside the
    repository, given relative to it.
  - **An SBOM in every build:** `generate-sbom.py` writes
    `build/output/<image>.sbom.cdx.json` (CycloneDX 1.5) from the
    chroot's dpkg status and copyright files, the Boswas packages and the
    Rust lock files, before `lb clean` removes the chroot. Signing stays
    on the signing host (ADR-0069).
  - **Less disk:** `BOSWAS_MIN_FREE_GB` (a whole number, default 25)
    sets the free space the build requires, and the ISO is moved out of
    the work tree instead of copied (3 GB less) unless `--keep-work`.
  - **The firmware index** (ADR-0023): `build/scripts/firmware-index.sh`
    had been committed without its executable bit, so every image build
    stopped with "Permission denied" before live-build started. A static
    check now requires every `build/scripts/*.sh` but the sourced
    `lib.sh` to be executable in git.
  - **The image check** (`0100-boswas-verify.hook.chroot`) also requires
    `cups`, `avahi-daemon`, `sssd`, `realmd`, `orca`,
    `speech-dispatcher`, `thunderbird`, `libreoffice-writer`, `chromium`,
    `clevis-tpm2`, `clevis-initramfs` and `tpm2-tools`, refuses
    `system-config-printer` and `notification-daemon` (`cups-browsed` was
    refused already), and requires the TPM unlock step
    (`scripts/local-top/boswas-tpm-unlock`) in every initramfs. Both
    builds of this round passed it. *(Since ADR-0073 it also refuses any
    installed package that provides `notification-daemon`.)*
  - **Building on a host that is not Debian 13** (here Ubuntu 24.04,
    where plain HTTP to deb.debian.org does not resolve and the outgoing
    proxy re-signs TLS with a certificate that APT inside the chroot does
    not trust): `BOSWAS_ALLOW_UNSUPPORTED_HOST=1 ./build.sh --native
    --debs=DIR`, with `http_proxy` pointing at a local forwarder that
    fetched every `http://deb.debian.org` and `security.debian.org`
    request over HTTPS (a scratch script of that host, not part of the
    repository). APT in the chroot still verified the signed Release
    files, so the forwarder was not trusted for content.
- **Packaging slips found by the package stage** on the built packages
  (six failures on its first run): `boswas-security` ships an initramfs
  script, for which `dh_installinitramfs` adds no trigger (it does so only
  for hooks), so installing or upgrading the package never rebuilt the
  initramfs with the TPM unlock step; `debian/boswas-security.triggers`
  now activates `update-initramfs`. `boswas-compat`'s prerm called
  `/usr/sbin/apparmor_parser` by its full path (a lintian warning, which
  fails the stage). Control Center's Device encryption entry named an
  icon that is not an application icon of the Prism pack (now
  `boswas-security-center`). `tests/packages/test_packages.sh` deleted
  the package listing before four device-encryption checks read it.
- **The installer's disk-protect step** (`installer/disk-encryption/disk-protect`,
  ADR-0070):
  - **The passphrase reaches the target without touching debconf.** The
    step is a `late_command`, so it runs inside the installer's debconf
    session, where standard input and descriptor 3 are debconf's answer
    and command channels, and in-target's preparation of the target calls
    `debconf-get` three times (`mirror/protocol`, `debconf/priority`,
    `debian-installer/locale`) whenever `DEBIAN_HAS_FRONTEND` is set.
    With the key file on standard input those calls read the passphrase
    as debconf's answers: `installer-setup` in the target found no
    passphrase and added no recovery key, debconf's real answers stayed
    in the channel, the main menu came back with "OK", "critical" and
    "false" as its entries, and `10update-initramfs` and
    `remove-live-packages` never ran, so the installed system could not
    boot. This was reproduced in the installer's shell (the three `GET`
    commands appear on descriptor 3). The keyed call (`keyed_in_target`)
    now runs with `DEBIAN_HAS_FRONTEND`, `DEBIAN_FRONTEND`,
    `DEBCONF_FRONTEND`, `DEBCONF_REDIR`, `DEBCONF_READFD` and
    `DEBCONF_WRITEFD` unset and descriptor 3 closed, so `debconf-get`
    reads the installer's database instead. A static check runs it
    against a stand-in `in-target` that asks debconf like the real one;
    it fails on the old script.
  - **The templates go into the running frontend** through
    `X_LOADTEMPLATEFILE` (`db_x_loadtemplatefile`). `debconf-loadtemplate`
    wrote them into cdebconf's database files behind the frontend, which
    keeps its own copy, so `db_input` failed, `db_get` never answered and
    the "Have you written down the recovery key?" loop could never end. A
    failing `db_get` now ends it (the key can still be backed up in
    Control Center). Static check added.
- **The units on the live system.** `boswas-disk-encryption.service`
  failed with 226/NAMESPACE on the live system, which has no
  `/var/log/boswas`, and left it "degraded". The `ReadWritePaths=` entries
  that may not exist yet are optional: `-/var/lib/boswas` and
  `-/var/log/boswas` in it, `-/var/lib/boswas/disk` and `-/var/log/boswas`
  in `boswas-recovery-key-rotate.service`, with a test. sysops's log
  writer already tolerated a log it cannot write.
- **A hardware certification kit.**
  - **`boswas hwreport [-o DIR] [--include-serials] [--checklist]
    [--json]`** (`packages/boswas-cli/boswas_cli/hwreport.py`, standard
    library only) reads `/sys`, `/proc`, the kernel messages and a few
    read-only tools offline: model and firmware; CPU and memory; UEFI,
    Secure Boot and the TPM with its driver; each GPU with its driver and
    whether the desktop draws with OpenGL ES or pixman; the displays
    (EDID name, size, preferred mode and refresh range, and inside a
    session the mode, refresh rate, scale and adaptive sync the
    compositor uses); NVMe, SATA, USB, eMMC and virtio storage; Wi-Fi,
    Ethernet and Bluetooth adapters with their drivers, the network
    adapters' firmware versions (`ethtool -i`) and the radio switches;
    the firmware files a driver could
    not load in this boot, with the Debian package that ships each (from
    the image's firmware index); sound (SOF or HDA), cameras (UVC, and
    MIPI cameras on an Intel IPU), fingerprint readers; batteries with
    their health, sleep states, lid, keyboard backlight and input
    devices; the posture checks of `boswas status`; and findings marked
    `blocker`, `warning` or `info`.
  - **Schema `boswas-hwreport/1`.** Without `-o` the report is Markdown
    on standard output, or JSON inside the CLI's `boswas-cli/1` document
    with `--json`. With `-o DIR` it is three new files (JSON, Markdown,
    HTML) named after the model and the time, mode 0600, created with
    `O_EXCL|O_NOFOLLOW` in a directory made 0700 if missing; a directory
    that is a symbolic link is refused. *(Changed by ADR-0074: run through
    `sudo`, the files and the directories it makes belong to the person
    who ran `sudo`.)*
  - **Private by default:** never a host name, user name, network name or
    IP address; serial numbers, MAC addresses and the system UUID only
    with `--include-serials`. Text read from devices and firmware is
    reduced to printable ASCII and cut at 200 characters.
  - **`--checklist`** asks twelve manual checks in a terminal (keyboard
    backlight, brightness, volume, microphone-mute, airplane-mode and
    other function keys, touchpad, lid, speakers and headphones,
    microphone, camera, external displays); without it they are listed as
    not checked.
  - **The renderer** is read from the compositor's "drawing with" message
    in this boot's journal, because its `version` answer has no renderer
    field. *(Changed by ADR-0073: the answer has `renderer` now, and the
    report takes it from the running compositor, the journal only
    outside a session.)*
  - `boswas-cli` recommends `ethtool` (1:6.14.2-1 in Debian 13) and
    `pci.ids` (0.0~2025.06.09-1). The test plan for a model is
    `docs/deployment/certification.md`.
- **A boot-test scenario `tpm`** in `tests/boot/qemu_boot_test.py`
  (`./test.sh --install-test` runs it within `full`), written from these
  boots: swtpm on QEMU's CRB interface, OVMF with Secure Boot and the
  Microsoft keys, the ISO as a USB stick, an NVMe disk, no network but the
  test preseed; the installer's note, the first start sealing PCR 7, the
  second start without a prompt, the key in no log, Secure Boot turned off
  with `virt-fw-vars`, the recovery key, `tpm-reseal`, TPM unlock again.
  Its detector of the installer's note was checked against real
  screenshots; the scenario itself has not run end to end.

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| One mirror setting for the build and the image | A local cache or proxy used for building would end up in every installed device's APT sources |
| Proxy and CA settings inside the chroot | Specific to one build host, and they could leak into the image |
| HTTPS as the image's default sources | APT verifies the signed Release files either way; an organisation that wants HTTPS sets `BOSWAS_MIRROR_BINARY*` |
| `chroot /target` in disk-protect, without in-target | It would skip in-target's preparation of the target system |
| `debconf-loadtemplate` for the installer's templates | It writes behind the running frontend, which never sees them |
| Reading the renderer from the compositor's `version` answer | It had no such field (added since, ADR-0073) |
| Serial numbers in the report by default | A submitted report goes into the repository; serial numbers identify one machine and its owner |

**The boots.** QEMU 8.2 without hardware acceleration (TCG), q35, OVMF's
Secure Boot firmware with the Microsoft keys enrolled, swtpm as TPM 2.0 on
the CRB interface, 4 GB of memory, 4 virtual CPUs, standard VGA (the
`bochs` DRM driver, so the desktop drew with pixman), the ISO as a USB
stick and an empty NVMe disk, the network limited to the test preseed.
The machine was driven step by step with a scratch QEMU driver (screen
dumps, keys, the serial console), not by `tests/boot/qemu_boot_test.py`.
Two ISOs were booted: the first, from b963ef6, and the final one,
`BOS-3.0~alpha1-20261206T190105Z` from d119d32 (3,170,951,168 bytes,
SHA-256 `ab99d65fd60fbe4faea0dfcb0d3ff6711aa25ca203f7f29de0ec29105385558d`,
Debian 13.8, kernel 6.12.118+deb13-amd64, 1,641 packages, an SBOM of
2,028 components; the commits after it change only `tests/boot`). Times
are those of this emulated machine.

| Step | Result | Times |
|------|--------|-------|
| Live USB with Secure Boot enforced: boot menu, boot screen, the native desktop without signing in (both ISOs) | Passed | Menu about 20 s after power-on; serial login 179 s (first ISO) and 162 s (final) after GRUB; 28.6 s kernel and 1 min 56.6 s user space (first ISO) |
| Start opens; Calculator opens from Start (first ISO) | Passed | |
| `systemctl is-system-running` on the live system | First ISO "degraded" (the disk-encryption unit, fixed above); final ISO "running" | |
| `boswas status` on the live system | Passed: 11 pass and 1 warning (AppArmor profiles load only once installed); as root 13 pass and the same warning | |
| `boswas hwreport` on the live system | Passed: UEFI, Secure Boot on, TPM 2.0 through `tpm_crb`, `bochs-drm` drawing with pixman, NVMe, virtio-net, deep sleep; as root, no missing firmware | |
| Files | **Failed**: crashes on start every time (SIGSEGV in `boswas_fluent/paint.py:125`, `painter.drawPixmap` in `paint.glass`, called from `files/window.py:45`), under Wayland with Qt 6.8.2 and PySide6 6.8.2.1; not offscreen. A retry meant to turn Qt's SIMD paths off crashed too, but its `QT_NO_CPU_FEATURE` list was separated by commas, which Qt 6.8.2 does not read, so nothing was turned off (ADR-0073). Calculator and Control Center do not crash | |
| Offline installation on NVMe with LUKS2 (first ISO) | **Failed**: no recovery key, debconf out of step, the system could not boot (fixed above); the disk was repaired from the live system to go on | |
| Offline installation (final ISO) | Passed | 68 min from GRUB to power-off: about 25 min copying, and two regenerations of a 142 MB initramfs of about 10 min each (smaller since ADR-0073; not yet timed) |
| The installer's recovery-key note | Passed: the 48-digit key and its ID (5A1C454E); "No" showed the key again, "Yes" went on; the installer's logs were saved; disk-protect's log records only the key ID | |
| First start | Passed: the boot screen asked for the installer's passphrase; `boswas-disk-encryption` sealed a clevis token to PCR 7 in keyslot 2 and removed the passphrase (passphrases 0); a `boswas-recovery` token on keyslot 1 | Prompt 56 s after power-on; login 57 s after typing it; sealing 43 s |
| The initramfs | Passed: `boswas-tpm-unlock`, clevis with `clevis-decrypt-tpm2`, `tpm2_*`, jose, `libtss2-tcti-device`, the boot screen's daemon, `cryptsetup/functions` and the crypttab; `TCG_CRB` is built into the kernel | |
| Second start | Passed: no prompt, `TPM="unlocked"` | Login 83 to 103 s after power-on; 52.6 to 58.9 s in systemd-analyze; desktop about 20 s after signing in |
| `boswas status` on the installed system | Passed: COMPLIANT, 18 pass, 0 warnings, 0 failures | |
| Recovery: Secure Boot turned off in the firmware variables (`virt-fw-vars`) | Passed: "Enter the recovery key", "Recovery key ID", and "The TPM did not unlock the disk: the start-up changed since it was set up."; a wrong key refused with a message; the key copied off the installer's screen opened the disk; `TPM="refused"`, and `boswas status` warned for Secure Boot and TPM | Login 34 s after the key |
| The desktop's notice after a start with the recovery key | **Failed**: `securitynotices.py`'s `Notify` call through `QMetaObject.invokeMethod` with a `QVariantMap` argument is refused by Debian's QtDBus ("No such method"; the hints, `a{sv}`, are not mapped to `QVariantMap`). Fixed since in the tree, not yet booted (ADR-0073) | |
| Sealing again (`tpm-reseal` through pkexec, first installation) | Passed: the next start, Secure Boot still off, needed no key | |
| Replacing the recovery key (`recovery-key-rotate`, first installation) | Passed: ID C2B7CFB6 became 1BD2C820 | |
| Leak check (both installations) | Passed: neither the key nor the passphrase in `/var/log` (`installer/syslog` and `cdebconf/questions.dat` included), `/var/cache/debconf`, `state.json`, `/etc` or the journal; the only hits were sudo's record of the check's own command | |
| The screen reader at the login screen (Super+Ctrl+Enter, first installation) | Passed, without sound: Orca, AT-SPI, speech-dispatcher with espeak-ng and PipeWire-Pulse start for `_greetd`, espeak-ng opened its audio output, the shortcut stops it. There is no sound device, so nothing was heard, and speech-dispatcher ran in the C locale (its symbol dictionaries not loaded; the login screen takes the system's locale since ADR-0073, not yet booted) | |
| Direct Wine (first installation) | Passed: `winapp-exec` run directly exits 77; `wine` and `wine64` are denied (the `boswas-wine-direct` profile is loaded at boot); the compat suite as root with `BOSWAS_WINE_DIRECT_LIVE=1` 18 of 18, the live test included | |
| NetworkManager and printing | Passed: the shell registered as NetworkManager's secret agent (live and installed); CUPS runs; cups-pk-helper is activatable; `cups-browsed`, `system-config-printer` and `notification-daemon` are not installed | |
| Not attempted | Adding a printer in Control Center through cups-pk-helper and its polkit dialogs; Bluetooth pairing (no controller is emulated); escrow end to end (no Control Plane host); Control Center's Seal again and its Device encryption page; the `tpm` scenario run unattended; the other scenarios of `qemu_boot_test.py` and the image stages of `./test.sh` | |

The first installation's disk was repaired from the live system (the real
`update-initramfs` run around live-tools' wrapper, the live packages
purged); first start, second start, recovery, sealing again and rotation
first passed there, and all but the last two were repeated on the clean
second installation from the final ISO.

**What a virtual machine cannot prove.** Real GPUs (OpenGL ES, NVIDIA, a
second GPU, more than 60 Hz, external monitors, docks); Wi-Fi, Bluetooth,
sound and speech output, cameras, fingerprint readers; a vendor's
firmware (its Secure Boot key databases, PCR 7 after a firmware update,
firmware TPMs, how long the initramfs takes to load: 142 MB on this
image, smaller for an installed system since ADR-0073); suspend,
resume, the lid, battery life and heat; function keys and the keyboard
backlight; real NVMe controllers. `certification.md` is the plan for
those, model by model.

**Bugs the boots found.**

| Bug | State |
|-----|-------|
| No image build could start (`firmware-index.sh` not executable) | Fixed (b963ef6) |
| Six packaging slips (the initramfs trigger, the prerm's path, an icon, the stage's listing) | Fixed (7a9e49f) |
| `boswas-disk-encryption.service` failed on the live system | Fixed (bd76c20) |
| disk-protect's passphrase read by debconf: no recovery key, an installation that could not boot | Fixed (93c61f7) |
| disk-protect's question loop could never end | Fixed (d119d32) |
| `boswas hwreport`: the compositor's `outputs` answer is `{ok, data}`; virtio devices had no PCI IDs | Fixed (3924d00, 409d813) |
| Files crashes on start on the image | Fixed in the tree (d717584, ADR-0073): QEMU without KVM faults on the masked-out lanes of Qt's AVX2 blend at the edge of a mapping; the glass pixmaps keep 32 bytes of empty rows around them. Not reproducible natively; to be confirmed on the next image |
| Qt desktop notifications fail on Debian's Qt 6.8 (`securitynotices.py`, Clock's alarms in `reminders/notifier.py`, `boswas_fluent/desktop.py`); `callWithArgumentList` reaches the shell but sends `replaces_id` as `i`, not `u` | Fixed in the tree (256ddb3, ADR-0073): a typed QtDBus proxy, `boswas_fluent/notifications.py`; tested with Debian 13's Qt against a stand-in like the shell's service, not yet on an image |
| live-tools stays installed on the target, with its `update-initramfs` wrapper | Fixed in the tree (0c26aa0, ADR-0073): the installer purges the live packages before the initramfs is built; run with stand-ins only |
| The 142 MB initramfs (two regenerations of about 10 minutes during the installation) | Fixed in the tree (0c26aa0, ADR-0073): an installed system takes only its own display controllers' drivers, 66 to 116 MB measured in a chroot; not yet in an installation |
| The login screen's speech runs in the C locale | Fixed in the tree (0c26aa0, ADR-0073): the login screen reads `/etc/default/locale`; not yet heard |
| The screen chooser's monitor icon is a placeholder square (ADR-0066) | Fixed in the tree (e5e2907, ADR-0073): the shell draws its own glyph. Not seen on the image: Boswas Prism has the icon, and the placeholder showed only where no icon theme with it was installed |
| `xfce4-notifyd` on the image (found while this record was written, below) | Fixed in the tree (7af40f6, ADR-0073); not yet in an image build |
| The boot screen's daemon test does not run in the package build (and this build made the two Rust packages without their tests) | Open |
| QEMU 8.2 crashed once on a warm reboot with swtpm and froze once in the installer's shell | Test infrastructure: use cold starts |

Found while this record was written, from the final build's log and
Debian 13's package: the pin of `notification-daemon` (ADR-0067) does not
keep a second notification server off the image. `chromium-common`
recommends `notification-daemon`; with the real package pinned out, APT
installed `xfce4-notifyd` 0.9.7-2, which provides it. Its autostart entry
is `OnlyShowIn=XFCE` (the user manager skipped it in the Boswas session),
but it ships a D-Bus service file for `org.freedesktop.Notifications`, so
a notification sent while the shell does not hold that name would start
it. The image check refused `notification-daemon` only. *(Fixed since in
the tree, ADR-0073: every Debian 13 package that provides
`notification-daemon` is pinned out and refused by `boswas-sysops`, and
the image check fails on any installed package that provides it; no
image has been built with it yet.)*

**Consequences.**

- **Boswas OS has been built from Debian 13 and booted from its own
  image**, under Secure Boot with a TPM, installed offline with disk
  encryption, unlocked by the TPM and opened with its recovery key, in a
  virtual machine. It has still never run on physical hardware.
- **Every package name of the lists resolved** in Debian 13: both builds
  passed without a change to any list.
- **Security:** before the disk-protect fix the installer's passphrase was
  consumed as debconf answers; the leak check found it in no log, and the
  fix unsets debconf's variables and closes descriptor 3 for the keyed
  call only. The SBOM of every build lists what an image contains. The
  hardware report is private by default, and its files are created only
  new, never through a link. The forwarder of the build host was not
  trusted for content (APT verified Debian's signatures).
- **The packages in this image** were built on the development host
  (Ubuntu 24.04) with Rust 1.85.0 from rustup and the build dependencies
  not checked (`dpkg-buildpackage -d`), the two Rust packages without
  their tests (`nocheck`: a release build with `--locked` only); a
  release build belongs in the Debian 13 builder container.
- **Verified:** the package build with the unit tests of twelve packages
  (android 109, apps 2,362, branding 423, CLI 71, Compatibility Manager
  111, compat 132, Control Center 826, device agent 127, identity 10, os
  9, sysops 195, Control Plane 121), the CLI's 16 new tests among them,
  with stand-in `/sys` and `/proc` trees of a laptop and a virtual
  machine (the CLI's 71 also pass as an unprivileged user); the package
  stage (`tests/packages/test_packages.sh`, run by a copy that takes the
  built packages instead of building them again) 135 passed, 0 failed, 4
  skipped for tools missing on the host (`apparmor_parser` twice,
  `desktop-file-validate`, `update-desktop-database`), and lintian with
  `--fail-on error,warning` clean on all 15 packages, both on the
  packages of 7a9e49f (`boswas-sysops`, for bd76c20, and `boswas-cli`,
  for 409d813, were rebuilt afterwards and not put through the stage
  again); the static stage 94 on the build host, where live-build was
  installed, and 93 on the merged tree (a267ba1), where it is not, so
  the check that runs `lb config` with HTTPS mirrors does not run; the
  image check and the
  firmware check in both builds; the boots above.
- **Not verified:** physical hardware of any kind; `./test.sh`'s image
  stages and its scripted boot test, the `tpm` scenario among them; the
  image's SBOM against the CycloneDX schema; a build in the Debian 13
  builder container; everything "Not attempted" above.

**Revisit when** a laptop model has been through `certification.md`, the
fixes of ADR-0073 have been booted in an image, the `tpm` scenario has
run unattended, or the package build moves into the Debian 13 builder.

## ADR-0073 What the image's boots found, fixed: typed notification calls, glass inside its buffer, this machine's graphics drivers in the initramfs, no live packages, one notification server

Changes ADR-0004 and ADR-0067 (every package that provides
`notification-daemon` is pinned out, and the image check refuses one),
ADR-0039 (notifications with urgency and actions from the toolkit),
ADR-0044 (an installed system's initramfs takes only its own graphics
drivers), ADR-0057 (how the cached glass surfaces are drawn), ADR-0066
(the chooser's icon), ADR-0068 (the login screen's language), ADR-0070
(the notice after a start with the recovery key) and ADR-0072 (its bugs,
and the renderer in the compositor's `version` answer). Round 8, after
ADR-0072, 2026-12-06; merged at 3b308d6. **No image has been built with
these fixes:** the last ISO, `BOS-3.0~alpha1-20261206T190105Z` (SHA-256
`ab99d65f…`, from d119d32), predates them.

**Context.** The boots of ADR-0072 found six bugs that were not fixed
there: Files crashed on start, the Qt applications' notifications failed
on Debian's Qt, live-tools stayed on the installed system, the
initramfs was 142 MB, the login screen's speech ran in the C locale, and
the screen chooser's icon was a placeholder. Writing ADR-0072 found a
seventh in the build log: `xfce4-notifyd` on the image.

**Decision.**

- **Notifications with exactly the specification's types**
  (`desktop/ui/qt/boswas_fluent/notifications.py`, 256ddb3). The cause:
  `QDBusInterface` builds its meta-object from the service's
  introspection data and maps `a{sv}` to `QVariantMap` only when the data
  carries QtDBus's own type annotation, which the shell's service (zbus)
  does not write. Every `invokeMethod(..., Q_ARG("QVariantMap", ...))`
  therefore failed with "No such method … QDBusRawType<0x617b73767d>",
  with Debian's Qt 6.8 and with Qt 6.12 alike. `QDBusMessage` and
  `call()` send `replaces_id` as `i` (on 6.12 an empty action list as
  `av`), and `QDBusArgument << int` picks `q`; the shell refuses all of
  them. The old tests passed only because their stand-in was a QtDBus
  service, which writes the annotation. Now:
  - `proxy()` uses a connection of its own (`boswas-fluent-notifications`,
    or one a test hands in). Before it creates the interface of the real
    service, it exports a private object that declares
    `org.freedesktop.Notifications` with Qt types
    (`/org/boswas/Fluent/NotificationTypes`, no-op slots), introspects it
    locally and unregisters it at once. QtDBus keeps one meta-object per
    connection and interface name, so the real interface reuses the
    typed one. `proxy()` checks that `Notify` and `CloseNotification`
    have their typed signatures and raises `NotificationError` otherwise:
    a call is exactly `susssasa{sv}i` or is not made. Calls wait at most
    3 seconds (`TIMEOUT_MS`).
  - `notify()` takes actions (key and label pairs, at most 16) and hints
    (strings, booleans, integers, and the `urgency` byte from
    `urgency_byte()`, left out where a PySide cannot build one); `close()`
    takes a notification away.
  - `fluent.notify`, the reminders service (`reminders/notifier.py`:
    Clock's alarms and Calendar's reminders) and Control Center's
    `ui/securitynotices.py` (the notices after a start with the recovery
    key and about Secure Boot) use it. The notices' click
    (`ActionInvoked`) is received on the same connection; their `main()`
    takes `bus=` for tests.
  - Tests: a stand-in service, `desktop/ui/qt/tests/notification_service.py`,
    speaks the D-Bus wire protocol itself, publishes introspection without
    annotations (as zbus does), accepts only `susssasa{sv}i` and answers
    with `u`. Against it: six toolkit tests (the exact signature, typed
    hints, `u` up to 0xFFFFFFF0, empty lists, `CloseNotification`, signals
    on the proxy's connection, why the plain path fails, the refusal on an
    untyped connection, a missing service failing fast, `fluent.notify`
    end to end); the reminders D-Bus test, which fails with the old
    notifier; and a Control Center test of both notices, a click and the
    `gio launch` it starts. They passed with PySide6 6.12, 6.8.2.1 and
    Debian 13's own PySide6 and Qt (in a trixie chroot).
- **Glass drawn from rows inside its buffer** (`boswas_fluent/paint.py`,
  d717584). Files did not crash on any native run: with PySide6
  6.8.2.1, in a trixie chroot with Debian 13's Qt and with the image's own
  packages, the session's environment, a clipboard owner and pointer
  motion; valgrind was clean on the paint path. The cause, found by
  reading Qt's and QEMU's sources and measuring the geometry, not by
  seeing the crash again: Qt 6.8.2's AVX2 SourceOver blend
  (`qdrawhelper_avx2.cpp`) reads up to seven pixels before the first and
  after the last pixel of a row with masked loads (`VPMASKMOVD`). A
  processor never faults on the masked-out lanes; QEMU's emulation without
  KVM (TCG, 7.2 to at least 10.0), which the image was booted under, loads
  all 32 bytes and faults when they reach an unmapped page. Files' content
  frame is a 943×558 glass pixmap of about 2 MB, which malloc maps on its
  own with its first pixel 16 bytes into the mapping; drawn at (245,140)
  into a 1180-pixel-wide backing store, the blend reads 20 bytes before
  it. Calculator's pixmaps are small and on the heap, and Control
  Center's large ones fall where the read stays inside. Every cached
  glass or solid surface now has `GLASS_PAD_BYTES` (32) bytes of
  transparent rows above and below and is drawn from the rows in
  between, so every masked read stays inside its buffer. The pictures are
  pixel for pixel those of before (compared with the old module, glass on
  and off, at 100, 125, 150 and 200 %); Control Center's navigation frame
  takes the same path. Two tests: at least 32 bytes of buffer before the
  first and after the last drawn pixel, Files' 943×558 included (it fails
  on the old code), and the padded drawing equal to drawing an unpadded
  pixmap. The retry of ADR-0072 "with Qt's SIMD paths turned off" turned
  nothing off: Qt 6.8.2 splits `QT_NO_CPU_FEATURE` at spaces, and the
  list given was separated by commas.
- **This machine's graphics drivers in an installed system's initramfs**
  (`packages/boswas-bootsplash/initramfs/hook`,
  `installer/configuration/preseed.cfg`, 0c26aa0). Measured in a trixie
  chroot with Debian 13's kernel 6.12.118, the firmware packages, clevis,
  tpm2-tools and cryptsetup: 138 MB (286 MB unpacked), of it amdgpu's
  firmware 81.5 MB, NVIDIA's GSP firmware for nouveau 64.6 MB, i915's
  10.5 MB, the DRM modules 9.8 MB, every Intel processor's microcode
  15.1 MB, the udev hardware database 13.6 MB and libraries 37 MB; the
  boot screen 1.5 MB. The drivers came from the boot screen's hook
  (`copy_modules_dir kernel/drivers/gpu/drm`, ADR-0044) and live-boot's
  `kms` hook. Now the installer's `late_command` writes
  `GRAPHICS_DRIVERS=present` to `/etc/boswas/bootsplash.conf` (0644). With
  `MODULES=most` (Debian's default) and that value, the hook takes the
  drivers of the PCI display controllers present (class 03, bound or not:
  the installer has not loaded them), by modalias through
  `modprobe --set-version=KERNEL --resolve-alias`, keeping only plain
  module names; when it finds none (no `/sys`, no display controller, no
  driver) it takes every driver as before. The file is read with `sed`,
  never run; any other value, or no file (the live medium), means every
  driver. `MODULES=dep` and `MODULES=list` are unchanged. `simpledrm`,
  `efifb`, `vesafb`, `simplefb` and the virtual machines' drivers are
  always added. Sizes in the chroot afterwards: 66 MB for QEMU's standard
  VGA (built in 11 s where 17 s before, natively), 73 MB Intel, 86 MB AMD,
  109 MB NVIDIA, 116 MB Intel and NVIDIA. Static checks run the hook's
  functions against a fake `/sys` and a stand-in `modprobe`, with hostile
  names, and a package check reads the installed hook.
- **The live system's packages leave before the initramfs is built**
  (`preseed.cfg`, 0c26aa0). live-tools (1:20240525 in Debian 13) diverts
  `update-initramfs` to a wrapper that passes through on a normal start
  but does nothing ("disabled") whenever the running kernel was started
  with `boot=live`, which is what the repair from the live medium in
  ADR-0072 ran into. live-build installs live-boot, live-config and
  live-tools in the install pass (its generated `live.list.chroot`), so
  `filesystem.packages-remove` stays empty, and live-installer's
  `14remove-live-packages` purges live-boot and live-config only after
  `10update-initramfs` has built the initramfs with them, and live-tools
  only if `autoremove` takes it. The `late_command` now purges those of
  live-tools, live-boot, live-boot-initramfs-tools, live-boot-doc,
  live-config, live-config-systemd and live-config-doc that are installed
  (`in-target apt-get --yes purge`), after disk-protect and before
  finish-install and the installer's own initramfs build, so live-boot's
  drivers and firmware are not in that build either. A static check runs
  the real `late_command` against a fake target with a stand-in
  `in-target`.
- **The login screen speaks in the system's language**
  (`boswas-greeter`, 0c26aa0). greetd starts it with an environment of its
  own without a locale, so speech-dispatcher and Orca ran in C. It now
  takes `LANG`, `LANGUAGE` and `LC_*` from `/etc/default/locale` before
  the compositor starts: the file is read, never run; only plain values
  (letters, digits, `_.@:-`) are taken, and a variable already set is
  left alone. Static check under `sh`: injection attempts, other
  variables, existing values, a missing file.
- **The chooser draws its own monitor** (`boswas-shell`, e5e2907).
  ADR-0066 was wrong about the cause: Boswas Prism has
  `video-display-symbolic`, and with the built package's theme the icon
  showed; the placeholder square appears wherever no icon theme with it is
  installed, as in the pictures made for ADR-0066 (it was not seen on the
  image). "Choose a screen to share" and "Allow screen capture?" now draw
  the shell's own `Glyph::Monitor`; a unit test renders the chooser with no
  icon theme at all.
- **One notification server** (the coordinator's 7af40f6). With
  `notification-daemon` pinned out, APT had satisfied `chromium-common`'s
  Recommends with `xfce4-notifyd`, which provides it and ships a D-Bus
  service for `org.freedesktop.Notifications`. Every Debian 13 package
  that provides `notification-daemon` is now pinned out
  (`boswas-exclude.pref.chroot`) and refused by `boswas-sysops`'
  `apt-install` (`EXCLUDED` in `policy.py`): `xfce4-notifyd`, `dunst`,
  `mako-notifier`, `lxqt-notificationd`, `mate-notification-daemon`,
  `notify-osd`, `awesome`, `cinnamon`, `gnome-flashback`, `gnome-shell`,
  `lomiri`, `phosh` and `python3-jarabe` (`plasma-workspace` was pinned
  already). These fourteen are all the packages with that Provides in the
  amd64 indices of Debian 13's main, contrib and non-free-firmware and of
  its security archive. The
  image check (`0100-boswas-verify`) also fails on any installed package
  whose Provides names `notification-daemon`, so a package added to Debian
  later stops the build instead of slipping in.
- **The renderer in the compositor's `version` answer** (8946fb6):
  `"renderer"` is `"gles"` or `"pixman"`: on hardware what the primary
  graphics device draws with, `pixman` on the headless back end, `gles`
  nested, `null` before a back end runs. `boswas hwreport` takes it from
  the running compositor and reads the journal only outside a session
  (also under `sudo`, which drops the session's variables) or when the
  answer names no known renderer. The man page says so.
- **The shell's clipboard end-to-end tests** (fa3b9d2), which the second
  batch's merge saw fail under load, wait for what they can see instead of fixed
  times: the shell's start message, the window losing the keyboard to the
  flyout and getting it back, and a new debug line that names no content
  (`clipboard: an item was kept`). They take 1.5 s instead of 10 and
  passed three times beside eight busy loops on four cores.

**Alternatives rejected.**

| Rejected | Why |
|----------|-----|
| `QDBusMessage` or `QDBusAbstractInterface.call` for `Notify` | They send `replaces_id` as `i` and, on Qt 6.12, an empty action list as `av` |
| `QDBusArgument << int` for the unsigned arguments | It picks the 16-bit `q` |
| Relying on the service to write QtDBus's type annotations | zbus and GLib services do not |
| dbus-python, Gio, or a `busctl` subprocess | A new dependency, and the PySide6 6.8 environment the tests run in could not test it |
| Turning AVX2 off for every Qt program | It slows real hardware for a fault of an emulator |
| `MODULES=dep` | It drops the storage and other drivers this machine does not use at the time, not only the graphics ones |
| Dropping only the GPU firmware | amdgpu without its firmware removes `simpledrm` and then fails: a black passphrase prompt |
| Dropping the microcode | The early microcode carries the processors' security fixes, loaded first thing at boot |

**Notes, not done.**

- **Microcode, an owner decision.** Debian's intel-microcode puts every
  Intel processor's microcode into the early initramfs (15.1 MB) because
  `MODULES=most`. `IUCODE_TOOL_SCANCPUS=yes` in
  `/etc/default/intel-microcode` would keep only this machine's processor's
  (about 15 MB less), and a disk moved to another computer would start
  without its processor's early microcode until the initramfs is built
  again there: a trade between size, security and portability that is
  left to the owner. The udev hardware database (13.6 MB) is unchanged as
  well.
- **QEMU's defect** (masked-out lanes of `VPMASKMOV` loads fault under
  TCG) is worth reporting upstream. Until it is fixed, any large
  translucent image that Qt draws from the start of its own mapping can
  still hit it under TCG, in any Qt program, and so can Qt's reads at the
  very end of a backing store (rarely). Two ways out, neither taken yet:
  `boswas-session` could set `QT_NO_CPU_FEATURE="avx2"` (names separated
  by spaces) when `systemd-detect-virt --vm` says `qemu`, which protects
  every Qt program under emulation; or the boot tests run with KVM, or
  with `-cpu max,-avx2` (`tests/boot/qemu_boot_test.py` gives TCG
  `-cpu max`).
- live-build could remove the live packages itself if
  `config/live-build` had a `live.list.chroot_live`.

**Consequences.**

- **Security:** the declaration object has only no-op slots and is
  exported on the process's own connection only while it is introspected
  locally; the notification module fails closed when it cannot be sure of
  the types. An installed system's initramfs drives a graphics device
  added later with the firmware frame buffer until the next initramfs
  update takes its driver (a kernel update does); unlocking is not
  affected. Installed systems no longer carry live-tools' diversion of
  `update-initramfs`. No second notification server can come into the
  image through a Recommends; on a device `boswas-sysops` refuses a change
  that would install one, by name or pulled in by another package (root's
  own `apt` is not restricted, as before).
- **Verified** on the merged tree (3b308d6), as the coordinator ran the
  suites: desktop workspace 773 passed, 0 failed, 11 ignored;
  `cargo +1.85.0 check --locked --workspace --all-targets` clean; Qt
  toolkit 193; Control Center 827 (6 skipped); `boswas-apps` 2,362 in 16
  suites; CLI 72; sysops 195; `boswas-compat` 132 (2 skipped); the static
  stage 97 (four new checks: the installer's `late_command`, the hook's
  reading of its file, its choice of drivers, the greeter's locale).
  The toolkit, CLI, sysops and static counts were run again for this
  record and agree. On its branch the fixes' author also ran the
  compositor (243) and the shell (292, the end-to-end tests included)
  alone, the boot screen's packaging tests (5), the toolkit and the
  reminders (103) on both PySide6 versions, and the new package check on
  stand-in packages.
- **Not verified:** any image or QEMU run with these fixes. Files has not
  been started again under TCG (the explanation rests on the sources and
  the measured geometry); the notices have not reached the shell's own
  service (only the stand-in that behaves like it); the `late_command`
  ran with stand-ins only (the purge and `/sys` inside `in-target` not in
  the installer); the initramfs sizes were measured in a chroot, not on an
  installed computer, and how much shorter the installation becomes is
  not known; the login screen's speech has not been heard with real Orca
  in another language; the notification pins have not met APT in an image
  build; the package stage has not run on packages built with these
  fixes.

**Revisit when** the next image has been booted (Files under TCG, the
notice after a start with the recovery key, the installed initramfs's
size and the absence of the live packages and of `xfce4-notifyd`), a Qt
program crashes the same way under emulation (then: `QT_NO_CPU_FEATURE`
in `boswas-session` under QEMU, or KVM for the boot tests), a computer's
display has no driver in its installed initramfs, or the owner decides
about the microcode.

## ADR-0074 The first run on a laptop: the report's owner, every title bar's buttons, web apps' own icons

Changes ADR-0062 (the shell also writes the title bar's buttons),
ADR-0067 (an installed web app's icon) and ADR-0072 (`boswas hwreport
-o` under `sudo`). 2026-12-08. **No image has been built with these
fixes.**

**Context.** An image built after ADR-0073's fixes,
`BOS-3.0~alpha1-20261207T141203Z` (Debian 13.8, kernel 6.12.121), ran
for the first time on a laptop: a Dell G15 5520, the tester's own, from
the Live USB with Secure Boot on. The live desktop came up; Chromium,
Control Center and the terminal ran; `boswas info` reported the build and
`COMPLIANT_WITH_WARNINGS` (11 pass, 1 warning); the welcome text said the
device agent was `DEGRADED` (its reason not yet known);
`sudo boswas hwreport --checklist` found 0 blockers and 2 findings, and
the tester passed seven of the twelve manual checks (keyboard backlight,
brightness, volume, airplane mode, the other function keys, the touchpad,
the lid) and skipped five (the microphone mute key, speakers and
headphones, the microphone, the camera, an external monitor). Three
things were wrong:

1. `sudo boswas hwreport --checklist -o ~/boswas-report` made the
   directory and the three files root's, 0700 and 0600: the tester could
   neither open the report nor write `displays.md` beside it, the test
   plan's next step ("Permission denied").
2. Chromium's own title bar had a close button only. Chromium and its web
   apps, Firefox, Thunderbird, LibreOffice, Electron and GTK programs draw
   their own title bar and take its buttons from
   `org.gnome.desktop.wm.preferences` `button-layout`, through the
   settings portal or GSettings; Debian 13 leaves it at GNOME's
   `appmenu:close`. The compositor was not the cause: Smithay's
   xdg-shell offers fullscreen, maximize, minimize and the window menu to
   every window, the compositor handles the requests, and its own frames
   (Qt programs, X11 programs) draw all three buttons.
3. Every web app showed the Boswas web-app icon (in Start, on the
   taskbar, in Control Center), as ADR-0067 decided; the tester asked for
   each web app's own icon.

**Decision.**

- **The report belongs to the person who ran `sudo`**
  (`packages/boswas-cli/boswas_cli/hwreport.py`). Run as root with sudo's
  `SUDO_UID` and `SUDO_GID` (a uid above 0), `write_files()` gives the
  three files and every directory it made to that user; a directory that
  was there before keeps its owner. The files are written through the
  opened directory (`O_NOFOLLOW`, `dir_fd`), and the directories are
  handed over after them, one component at a time from the first that
  existed, never through a link. A file system without owners (a FAT
  stick, where the mount decides) refuses `fchown`; the report is
  written all the same.
- **Minimize, maximize and close in every title bar.** `boswas-desktop`
  installs `/usr/share/glib-2.0/schemas/90_boswas-desktop.gschema.override`
  with `button-layout=':minimize,maximize,close'` (GLib's trigger compiles
  it), and the shell writes the same value with the colour scheme
  (ADR-0062) at every start, only when it differs, so a value left in the
  person's dconf database does not take the buttons away. The shell's
  GSettings writer now names each key's schema. The package stage checks
  the installed override and, where the system has the schemas, compiles
  it with `--strict` and reads the key back.
- **Web apps' own icons** (`boswas_control_center/webicon.py`, plain
  Python, no Qt). When the user installs a web app, the page's worker
  thread asks the website for the icon it publishes, as a browser does
  when it installs a site as an app: the page at the web app's address
  (1 MiB at most), the icons of its manifest whose purpose includes
  `any`, its `apple-touch-icon` and its `icon` links, large ones
  (96 pixels or more) first, by where they were found and nearest 256;
  then `/favicon.ico` of the web app's host. When the address leads to
  another host (a sign-in page), only that favicon is asked for: the
  sign-in page's icon is the sign-in provider's. Every address is https
  on port 443 of a host name `webapps.check_url()` accepts, redirects
  included (at most 5); no cookie; each answer has a size limit and at
  most 10 seconds; at most eight icon files and 20 seconds in all. A PNG
  of 32 to 1024 pixels on its longer side (at least half that on the
  other) is kept as sent; an ICO gives its largest image, a PNG inside it
  as it is or a 24- or 32-bit bitmap converted to PNG (transparency from
  the alpha channel, else from the AND mask); an SVG only when it parses
  with an `<svg>` root and holds no document type, script, foreign
  object, style import or reference outside itself. JPEG, GIF and WebP
  are passed over. `userfiles.install_web_app()` keeps the icon as
  `<data>/boswas/web-app-icons/ID.png` or `.svg` (0644, never through a
  link) before it writes the entry, whose `Icon=` names the file;
  `webapps.check_icon()` allows only `boswas-web-app` or an absolute
  PNG or SVG path without characters a desktop entry reads specially.
  Any failure leaves `Icon=boswas-web-app`: a web app is never refused
  for its icon. Uninstalling removes the icon. Control Center's list
  shows the kept icon. The suggestions keep the Boswas icon: nothing is
  asked of any website before the user installs.

**Alternatives rejected.**

- Shipping the suggestions' logos: other companies' marks in the image,
  which ADR-0067 kept out, and they change without notice.
- Taking the icon from the web app's Chromium profile after the first
  sign-in (Chromium's favicon database): 16 and 32 pixel images, and only
  after the first use.
- Letting Chromium install the site as its own web app: Chromium's own
  entries, icons and profile layout, in place of ADR-0067's profile per
  web app and the entry the taskbar matches.
- Decoding the images with Qt on the worker thread: the three formats
  worth keeping are read in plain Python, which keeps the backend free of
  Qt, lets the shell and Qt draw the file as any icon, and tests without
  a display.
- Only the schema override, without the shell writing the key: a value
  left in the person's settings by an earlier desktop would keep a close
  button only. Locking the key in dconf: more than the problem needs.
- Chromium's "Use system title bar and borders" (the compositor's frame
  for Chromium): a preference of each profile, with no policy to set it,
  and every web app has a profile of its own.

**Consequences.**

- The laptop still runs an image without these fixes; they need a rebuilt
  image.
- Installing a web app visits its website once (privacy.md); offline the
  installation waits until the name lookup fails, at most 20 seconds.
- Web apps installed before keep the Boswas icon until they are
  installed again.
- For services whose address leads to a sign-in page on another host
  (Outlook, Word, Excel and PowerPoint on the web, OneDrive and Gmail
  probably do), the icon is the web app host's `/favicon.ico`: often
  32 pixels, and for some a company's general icon rather than the
  product's. What each of the eleven suggestions gives has not been seen:
  the build environment cannot reach those services.

**Verification.**

- **Verified in the development sandbox:** the CLI suite (77, five new
  tests for the owner of the report) and a run as root with `SUDO_UID`
  and `SUDO_GID` set (the directory made and the files uid 1000, the
  directory that existed root's); the shell's suite (290, 9 ignored; two
  new tests: the buttons are written and agree with the override); the
  override compiled with Debian 13's `gsettings-desktop-schemas` 48.0-1
  and `glib-compile-schemas --strict` (`':minimize,maximize,close'`
  with it, `'appmenu:close'` without), `gsettings set` taking the value
  as the shell passes it, and the new package check passing on the
  override and failing on a wrong one; `test_webicon.py` (24: addresses
  and redirects, pages, manifests, the order, PNG, ICO, SVG, the search
  with a stand-in network, the deadline, the files) and two of its rules
  broken on purpose (each caught); the ICO conversion equal pixel for
  pixel to Pillow 13's for PyPI's real favicon (32 by 30) and for 24-bit
  masked, 32-bit and non-square bitmaps; the whole search against the
  real pypi.org through the network code; Control Center's page tests
  with PySide6 6.12.1 on the offscreen platform (the website's icon in
  the list, the files and requests, offline the Boswas icon), where the
  test rig now answers for every website so that no test reaches the
  network; Control Center's whole suite, 852 (6 skipped; 827 before), and
  the static stage, 97.
- **Not verified:** any of it in an image or on the laptop; the shell's
  Start and taskbar drawing a kept icon (the icon library's absolute-path
  rule was read, not run); Chromium, Firefox and a GTK program showing
  three buttons after the change; the real services' icons (see above);
  Debian 13's Qt drawing an SVG icon in Control Center's list.

**Revisit when** the next image has run on the laptop (the three buttons
in Chromium, the report in the home folder, a web app's icon in Start), a
service's icon is wrong or missing in practice (then: a per-suggestion
icon address on the service's own host), or a site's icon is in a format
passed over here.

## ADR-0075 Glass at fractional scales: a blur region's rectangles are rounded at their edges

Changes ADR-0063 (how the compositor turns a surface's blur region into
physical pixels). 2026-12-08, from the same run as ADR-0074. **No image
has been built with this fix.**

**Context.** On the Dell G15 5520 (ADR-0074) the Start menu, open over
Control Center, showed two thin lines inside its top edge: the bottom of
the page title behind it, unblurred, under each letter. They were 5
physical pixels apart. The shell describes a rounded panel's blur region
row by row near the corners (one rectangle one logical pixel high per
row, ADR-0063), and the compositor turned each rectangle into physical
pixels with Smithay's `to_physical(scale).to_i32_round()`, which rounds
the position and the size each. At 125 % the rows 0 to 7 started at
physical rows 0, 1, 3, 4, 5, 6, 8 and 9, one pixel high each: rows 2 and
7 were in no rectangle, so the blur was not drawn there and the scene
behind showed through the translucent glass. The same happens at every
scale that is not a whole number, and at the bottom corners. The live
blur had never run at a scale above 1: the image's boots in QEMU drew
with pixman, which does not blur, and the sandbox's GL tests ran at
scale 1. That the laptop runs at 125 % is inferred from the lines'
spacing; `boswas hwreport` run without `sudo` will say.

**Decision.** `glass::blur::region_to_physical` scales a region's
rectangle and rounds its four edges (`scale_edges`), not its position and
size: rectangles that touch share an edge, the edge rounds to one
physical position, and they stay touching without overlapping at every
scale. `insert_blurs` uses it for each surface's region, and
`BlurElement::draw` the same rounding when the magnifier draws the blur
enlarged. A rectangle that rounds to nothing is dropped.

**Alternatives rejected.** Rounding up (`to_physical_precise_up`): no
gaps, but neighbouring rows overlap and the region reaches a pixel past
the panel's own edge. A coarser staircase from the shell (two logical
pixels per row): the gaps move, they do not go. Sending the region in
physical pixels: `ext-background-effect-v1` regions are surface-local
logical coordinates.

**Consequences.** The panels' corners keep their exact steps at scale 1
(the rounding is the same there). Other places that place one rectangle
(menus, flyouts, the switcher) were checked: they round one rectangle's
position and size and touch no neighbour, and are unchanged. The window
frame's title bar and client area are placed the same way and could meet
with a one-pixel seam at fractional scales; none was reported, and they
are left as they are.

**Verification.** Verified: two new tests: the shell's staircase for a
640 by 480 panel with an 8-pixel radius, at scales 1, 1.1, 1.25, 4/3,
1.5, 1.75, 2, 2.25, 2.5 and 3, covers every physical row of the middle
column exactly once, and the old rounding leaves rows out at 125 %;
`scale_edges` on fixed values; the first test fails at 1.25 with the
old rounding put back; the compositor's suite, 245 (2 ignored), the
end-to-end tests included. The rows of the tester's screenshot that are
bright inside the menu are its rows 2 and 7 below the edge, as the old
rounding predicts at 125 % for an edge at physical row 40. Not verified: the Start
menu on the laptop with a rebuilt image, the magnifier over glass, and
the laptop's scale.

**Revisit when** the next image runs on the laptop, or glass shows lines
or seams at another scale.

## ADR-0076 No squares under the pointer: icons grow instead

Changes ADR-0057 and ADR-0063 (the shell's hover look) and the taskbar of
ADR-0026. 2026-12-08, asked for by the tester of ADR-0074 on the Dell G15
5520. **No image has been built with this change.**

**Context.** Start drew a translucent square under the pointer behind a
pinned application's icon (the icon already grew, ADR-0057's
magnification), and so did its rows, the taskbar's buttons (with a second
square behind the active application) and the icon buttons of the panels.
The tester asked for no square where it is not needed: glass, and the
icon growing under the pointer.

**Decision.**

- **A control that is an icon has no square** (`Frame::icon_look`, the
  shell's `ui.rs`): nothing under the pointer or while pressed; the icon
  grows instead, around its centre and within its control
  (`magnify::room`, at most 1.4 times; `Frame::grow_icon`, rasterised once
  at its largest as Start's pinned grid already was). This covers Start's
  pinned applications, its Recommended and All rows and search results,
  the account picture, power and folder buttons in its footer; the
  taskbar's Start, Task View, application, tray, hidden-tray, status,
  capture and widgets buttons; every `icon_button` and `glyph_button` of
  the panels; the clipboard history's pin and delete, the emoji panel's
  cells and categories, the notifications' close cross and the widgets'
  menu. In a row the neighbours grow a little as in a dock; buttons on
  their own (`Axis::Alone`) grow alone.
- **What carries meaning stays, without a square:** the active
  application is the taskbar's long accent line under it (no tile
  behind it), an application asking for attention that line in the
  warning colour; a button whose flyout is open (Start, the status icons,
  the hidden icons, widgets) has the accent line under it
  (`Frame::open_mark`); the search result Enter opens keeps its accent
  bar.
- **What is needed stays:** the keyboard focus ring (it shows only when
  the keyboard moved the focus, never on hover), and in a contrast theme
  the outline under the pointer (contrast themes draw no translucent
  layers, and their people need the edge).
- **Reduced motion** takes the larger size at once instead of no
  magnification, as the Qt toolkit already did: with no square the size is
  the only sign of the pointer.
- **Squares that stay:** controls that are text only (the clock, the
  keyboard layout, Start's view selector and letters, menu rows, Quick
  settings' lists, dialogs' rows, text buttons) keep the subtle layer
  under the pointer: they have no icon to grow, and without it nothing
  would show what is under the pointer. Quick settings' tiles, toggles and
  cards keep their fills, which say on or off.

**Consequences.** Control Center (Qt) is unchanged: its rows keep the grey
hover with their growing icons. The shell's drawing tests now check that a
hovered or active taskbar button looks like the bar at its corners, that
its icon covers more under the pointer, that `icon_look` draws nothing
under the pointer but keeps the focus ring and a contrast outline, and
that an icon button's glyph grows around its centre; the taskbar test
fails with the old active square put back. The shell's suite: 294 (9
ignored). Not seen on the laptop or in an image.

**Revisit when** a control turns out hard to find without the square (a
row without an icon, a control on a busy wallpaper), or the tester wants
the text controls changed too.

## ADR-0077 A search box on the taskbar, and DuckDuckGo for the web

Changes ADR-0053 (Start's search), ADR-0059 (the taskbar's items) and
ADR-0067 (the browsers' defaults). 2026-12-08, asked for by the tester of
ADR-0074: "a search bar as Windows has, with DuckDuckGo as the default
search engine for privacy and security". **No image has been built with
this change.**

**Context.** Start searched applications, settings pages and commands
(Super+S opened it with the search box), but the taskbar had no search box,
nothing searched the web, and the browsers kept their own default engines
(Firefox ESR's is Google in most regions, Chromium's Google).

**Decision.**

- **Search beside Start** (`taskbar.rs`): a search box, 200 pixels wide,
  as Windows 11 has, between Start and Task View; a search button where
  the taskbar has no room for the box and six more buttons (as Windows
  does on small screens), or by choice; or nothing. A click opens Start
  with the typing in its search box, as Super+S; a second click closes
  it. The box is a text field: its rounded outline stays, its magnifier
  grows under the pointer (ADR-0076). Setting: `[taskbar] search` =
  `"box"` (default), `"icon"` or `"hidden"`, checked by the compositor
  (an unknown value is the box), passed to the shell, and offered in
  Control Center's Personalization > Taskbar > Taskbar items.
- **The web in Start's search** (`start.rs`): after applications and
  settings, "Search DuckDuckGo for “…”" (before running the text as a
  command), for texts up to 400 characters. Choosing it opens the default
  browser through `xdg-open` on `https://duckduckgo.com/?q=` with the
  text percent-encoded byte by byte (only RFC 3986's unreserved characters
  stay), so nothing typed can end the query or reach another address.
  Nothing typed leaves the computer before that choice: unlike Windows,
  the search does not send each key to a web service. The empty box says
  "Search apps, settings and the web".
- **DuckDuckGo in the browsers** (`boswas-branding`): Firefox ESR's
  policy `SearchEngines.Default` is `DuckDuckGo` (a built-in engine);
  Chromium gets a *recommended* policy,
  `/etc/chromium/policies/recommended/boswas-search.json`
  (`DefaultSearchProvider*`: DuckDuckGo's search, suggestion and icon
  addresses), so that it is the default and each person can still choose
  another engine in Chromium's settings, as in Firefox.

**Alternatives rejected.**

- Sending what is typed to DuckDuckGo as the person types, for web
  results inside Start (as Windows does with Bing): every key would leave
  the computer, which is what the tester wanted to avoid.
- A mandatory Chromium policy: it would lock the choice for everyone. An
  organisation that wants that moves the file to
  `/etc/chromium/policies/managed/` (or later sets it from the Control
  Plane); Firefox's `SearchEngines.PreventInstalls` and a locked default
  are the same decision there.
- Another engine (Startpage, Brave Search, Qwant): the tester named
  DuckDuckGo; the address is one constant (`start::WEB_SEARCH`) and two
  policy files.

**Consequences.** Search suggestions in the browsers' address bars go to
DuckDuckGo while typing (both browsers' default behaviour with any
engine); `SearchSuggestEnabled` can turn that off in Chromium. The
shell's suite 297 (9 ignored; new: the box beside Start or a button on
small screens, hidden by choice, drawn and focusable; the web result and
its address, which cannot escape the query), the compositor's 245 (an
unknown `search` is the box), Control Center's Taskbar page 10 (the
choice written and read) and its schema tests 88; the package stage
checks both browsers' files. A picture of the taskbar (the shell's
picture test) shows the box between Start and Task View in both schemes.
Not seen on the laptop or in an image; DuckDuckGo was not reached from
the build environment.

**Revisit when** an organisation wants web search off (a `[start]`
setting or a Control Plane policy to drop the web result), or the
person asks for web results inside Start.

## ADR-0078 AI agents on Boswas OS: the Boswas Agent Connector

2026-12-08, asked for by the owner: "make Boswas OS friendly to AI agents
(Claude, ChatGPT, Gemini and others) on the device, for its tasks and for
admin work with permission, and a terminal that gives them their full use".
The owner chose: all of boswas-sysops' operations and commands as root,
each with permission; the agents offered in the Software Center, not in
the image; access off until the person turns it on. This record is the
first phase. **No image has been built with it.**

**Decision.**

- **One connector for every agent: MCP.** `boswas mcp` (boswas-cli,
  `mcp.py`, stdlib only) is a Model Context Protocol server on standard
  input and output, the transport every MCP client offers for a local
  program: Claude Code, Gemini CLI, Codex (ChatGPT's CLI) and others
  register it with one line. It runs as the person who started the agent,
  with their rights, and gives typed tools: `system_info`,
  `system_status`, `hardware_report` (no serial numbers),
  `list_applications`, `read_log`, `open_application`, `open_settings`;
  with admin access `admin_operation` and `run_root_command`. Protocol
  versions 2025-11-25 down to 2024-11-05 are answered.
- **Off until the person turns it on, and the policy above them.**
  `boswas agents off|read|admin` (`~/.config/boswas/agents.json`, 0600),
  read again at every call; `/etc/boswas/agents.conf` (a conffile of
  boswas-sysops, `AGENTS="allow|read|deny"`, `ROOT_COMMANDS="allow|deny"`)
  is the most anyone on the device may choose; an unknown or unreadable
  value is the strict side. While off, the server lists no tools and
  every call says how to turn it on.
- **Admin work with permission, through what exists.** `admin_operation`
  is `pkexec /usr/libexec/boswas/sysops <operation> <arguments>`: the
  same checked operations, validation and polkit actions as Control Center
  (the administrator's password, kept by polkit for a few minutes for the
  same operation, as for Control Center). `run_root_command` is
  `pkexec /usr/libexec/boswas/agent-root -- PROGRAM ARGS...`: a program
  and its arguments (never a shell line), its own polkit action
  `com.boswas.agent.root-command` with `auth_admin` (every time, never
  kept), whose prompt shows the whole command line; as root it checks the
  device policy again, finds the program by absolute path or in the
  system's fixed path, runs it with `/dev/null` as input, a fixed
  environment, in `/`, at most 30 minutes, and records it in
  `/var/log/boswas/sysops.log`.
- **No secret to an agent.** `recovery-key-show` (the disk's recovery
  key), `realm-join` (an account's password) and `--key-on-stdin` are
  refused: what an agent reads goes to its vendor. The person does those
  in Settings.
- **The person sees what was asked.** Every call (tool, arguments,
  outcome, never the output) is appended to
  `~/.local/state/boswas/agent-calls.jsonl` (0600).

**Alternatives rejected.**

- A `sudo` rule or a root shell for agents: one approval would let
  everything after it through, and nothing would show what runs.
- Giving `sysops` an arbitrary-command operation: its promise is "no
  arbitrary commands"; `agent-root` keeps that apart, under an action of
  its own that is never kept.
- A connector per vendor: MCP is what all of them speak.
- Preinstalling the agents in the image (the owner chose the Software
  Center): each is a third party's program that sends what it reads to its
  vendor.

**Phase 2 (partly done, 2026-12-09).** Done: Settings > Privacy &
security > AI agents (the three levels, what agents asked for lately
from the call record, newest first, and Turn off now); the agents in
Boswas Store (Claude Code, Gemini CLI, Codex, their makers' installers in
Boswas Terminal, then Connect, ADR-0084); polkit prompts that say an AI
agent asks, for operations as well as root commands, with `by=agent` in
the sysops log (ADR-0088). Not done: a taskbar indicator while an agent
works, with the same off switch (the shell is Rust, and this round had
no Rust toolchain). The Control Plane setting came after (ADR-0089).

**Verification.** Verified: the CLI suite, 92 (15 new: the access and the
policy, the protocol over a stream, the tools at each level, what is
passed to pkexec, the refused secrets, `boswas agents`); boswas-sysops,
201 (6 new: `agent-root` only as root through pkexec, its policy, its
search path and arguments, its record, a real run without the caller's
environment and with its time limit; the safety tests now name it as the
one exception and check its single `Popen` and its polkit action); a real
`boswas mcp` process answered initialize, tools/list and a real
`system_status`, and refused an admin call at read access. Not verified:
pkexec and the shell's polkit prompt showing `$(command_line)` on a real
desktop; Claude Code, Gemini CLI or Codex connecting on the laptop.

**Revisit when** phase 2 is built, an agent needs a tool the connector
lacks, or the Control Plane manages `agents.conf`.

## ADR-0079 The MIT License for Boswas code

2026-12-08, the owner's decision, after Boswas OS became meant for public
use (the README of that day).

**Context.** Boswas-authored files (packaging, configuration, scripts,
artwork, tests, documentation and the `boswas-*` packages) were under
`LicenseRef-Boswas-Internal`, a placeholder that allowed use only by
Boswas Group on its own devices and needed written permission for any
redistribution: a public Boswas OS could not be given to anyone under it.

**Decision.** Boswas-authored files are under the **MIT License**,
copyright 2026 Boswas Group: `LICENSE` at the top of the repository (where
GitHub and other tools look), `LICENSES/MIT.txt`, SPDX `MIT` in the Rust
crates' `Cargo.toml`, the wallpapers' metadata and the SBOM, and `Expat`
(Debian's name for it) in every package's `debian/copyright`, whose
`Source:` is now the public repository. The names and logos stay
trademarks of Boswas Group, which the MIT License does not cover:
`desktop/branding/source/*` has its own stanza in `boswas-branding`'s
copyright file, `LicenseRef-Boswas-Trademark` (redistribution unmodified as
part of Boswas OS and of works that say they are based on it; other use
needs permission). `LICENSES/LicenseRef-Boswas-Internal.txt` is gone.

**Consequences.** Anyone may use, copy, change, distribute and sell
Boswas's code, keeping the notice; Boswas Group gives no warranty. The
Debian components are unchanged and keep their own licences, and a public
image must still come with their corresponding sources (the GPL), which
the build does not produce yet (live-build's `--source true`). The
trademark text is the project's own wording, for Boswas Group to have
reviewed. All 15 copyright files parse with python-debian's strict
parser; the preset and SBOM tests and the static stage pass.

**Revisit when** a component needs another licence (a dependency's terms,
a contributor agreement), or Boswas Group writes its trademark policy.

## ADR-0080 The image's sources are built with it

Changes ADR-0003 (live-build's `--source false`). 2026-12-08, the owner's
request after ADR-0079: Boswas OS is for public use, and whoever
distributes an image with GPL software must offer its corresponding
sources.

**Decision.** `config/live-build/auto/config` turns live-build's source
stage on (`--source true --source-images tar`, uncompressed: source
packages are compressed already). During `lb build` live-build fetches,
with `apt-get source` in the chroot (its source pass keeps the `deb-src`
lines that `--apt-source-archives false` hides from the image), the
source package and version of every package installed in the image, and
of live-build and xorriso. It asks for the boot loaders too, but by their
binary names (`grub-pc`, `grub-efi`), which are no source packages, and it
reads no `Built-Using`: the first full build (2026-12-08) had neither
GRUB's source nor the kernel's (`linux`; the image's kernel package is
built by `linux-signed-amd64`). `build/scripts/extra-sources.py` adds them
to the tar at the exact versions, from the mirrors of that source stage:
the source of every package the binary stage installed into the chroot to
make the medium and removed again (the chroot's dpkg log: GRUB, shim,
isolinux, xorriso, mtools), and every source named in `Built-Using` by an
installed package or one of those (`linux`, `grub2`, `shim`, the Go and
Rust libraries of static programs); a source it cannot fetch fails the
build. `build.sh` collects
`<image>.source-debian.tar`, `.source-live-build.tar` (live-build's
configuration as built) and `.source-missing.txt`, adds
`.source-boswas.tar.xz` (this repository at the built commit, `git
archive`; the working tree, with a warning, when it has uncommitted
changes), writes `.source.sha256` and names them in the manifest.
`build/scripts/check-sources.py` lets only Boswas's own packages (not in
Debian; their source is the repository tar) be without a Debian source:
any other package fails the build. A line for a package that is not
installed (`un grub-pc <none>`, from the boot loader asked for by name) is
no package of the image and is passed over. `--no-source` skips all of it for
quick development builds, with a warning that the image is not for anyone
else; the free-space check asks for 60 GB with the sources, 25 without.
`tests/build/test_artifacts.sh` verifies the checksums, that the Debian
tar holds more than 500 source packages with the kernel's and GRUB's, that
the Boswas tar is the repository, and the missing list.

**Not covered.** The Debian Installer's own components on the medium (its
images and udebs, unmodified from Debian) and the non-free firmware (no
source exists in Debian): their versions are in the manifest, and
snapshot.debian.org keeps every Debian version. The Rust crates compiled
into the Boswas programs are pinned by `Cargo.lock` in the repository tar
and published on crates.io; they are not vendored into it.

**Consequences.** A full build takes about an hour and 15 GB more and
needs about 60 GB free. Verified here: the checker's tests, the artifact
checks on stand-in files (passing, and failing with a Debian package
missing), the static stage. A full build with the sources on 2026-12-08
(BOS-3.0~alpha1-20261208T105820Z): `extra-sources.py` added 43 sources
(576 MiB; 858 source packages in all, the tar 7.5 GiB) and
`tests/build/test_artifacts.sh` passed, the kernel's and GRUB's sources
included.

**Revisit when** the installer's sources should be included (a
debian-installer source image), or the sources are published by the
update server (ADR-0081).

## ADR-0081 One update server, and updates installed by themselves

Changes ADR-0069 (the Boswas suite was left out of unattended upgrades).
2026-12-08, the owner asked for "one server from which new updates of
Boswas OS come, as Windows does".

**Context.** ADR-0069 built the signed repository's tooling and the
devices' side (`boswas-apt-sources`, the channel's pin), but devices
installed only Debian's security updates by themselves, no guide said how
to run the server, and nothing uploaded a published repository to one.

**Decision.**

- **Updates install by themselves.** `52boswas-unattended-upgrades`
  allows `origin=Boswas,label=Boswas OS` beside Debian's security
  archive: every Boswas update of the device's channel is installed in
  the background daily, as Windows Update installs quality updates. The
  pin `boswas-apt-sources` writes (every other Boswas release at -1)
  keeps a device on its channel; still no automatic restart. Without a
  repository configured nothing matches. The image's security check
  accepts exactly these two origins.
- **One server, plain files.** Any HTTPS static web host serves the
  repository (`/boswas/`) and the release downloads (`/images/<version>/`);
  nothing runs on it, and only the public key is anywhere but the signing
  host. `docs/deployment/update-server.md` is the guide: the host and
  HTTPS (Caddy or nginx), the key ceremony, `BOSWAS_REPOSITORY`, every
  release (publish to `dev`, promote to `qa` and `stable`), weekly
  re-signing, and what a device does.
- **Uploading safely:** `build/scripts/upload-updates.sh` verifies every
  channel's signature with the public key first; sends the packages with
  `--ignore-existing`, then compares checksums and stops if a published
  package differs (published files are immutable); then sends `dists/`
  with `--delay-updates --delete-delay`, so the new indexes appear
  together after their packages; and, if asked, a release's files to
  `images/<version>/`.

**Alternatives rejected.** A service of our own on the server (an update
API like Windows Update's): APT, signed indexes and a static host already
give the integrity, channels and rollback, and a static host is cheaper
and harder to break into. Pushing updates to devices: devices pull, so
the server never needs to reach them. Installing Debian's point releases
automatically from Debian: they go through the Boswas channels, as
designed.

**Consequences.** A bad update in a channel reaches that channel's devices
within a day: that is what `dev` and `qa` are for, and rolling back is
republishing the previous state (ADR-0069). Verified: four new tests of
`upload-updates.sh` (a throwaway key, a published repository uploaded to a
local "server", apt reading it over HTTP with only that key; a changed
package refused and the server's copy kept; a repository signed by another
key never uploaded; release files to `images/`), apt parsing the new
origins; the release tool's existing tests. Not verified: a real server,
unattended-upgrades installing from it on a device.

**Revisit when** the server exists and the first update has reached the
laptop, or a "restart to finish updating" prompt is written.

## ADR-0082 The second laptop round: what the Dell G15 5520 showed

2026-12-08, from the owner's live session on the Dell G15 5520
(3.0~alpha1, the build with the AI agents).

**Context.** On the laptop: the focused application's taskbar button moved
to the end; Settings > Display switched the 120 Hz panel to 60 Hz "by
itself"; a click on Terminal's button did not bring it above Chromium;
Word (web) kept the Boswas icon; a picture dragged from Photos into a
chat in Chromium, or copied and pasted, did not arrive; `claude` landed
in `~/.local/bin`, which was not on PATH.

**Decision.**

- **Taskbar order** (boswas-shell): the buttons of running, unpinned
  applications keep the order in which each first got a window
  (`taskbar::task_order`, kept in the shell's state across window lists
  and desktops); the compositor's list is in stacking order and is put in
  opening order (window ids grow) before grouping.
- **The wheel never changes a choice** (the Qt toolkit's application
  event filter, `polish.scrolls_page`): over a combo box, or a spin box or
  slider without the keyboard focus, the wheel scrolls the page, as in
  WinUI. Qt changed the combo box under the pointer and reported it as
  the user's choice, so scrolling past "Refresh rate" applied 60 Hz.
- **Moving a window never raises it** (boswas-compositor,
  `relocate_in_space`): Smithay's `map_element` puts the element it moves
  on top; every placement (a client asking to be maximized, X11 state,
  refitting after a panel changed) went through it, so a window came in
  front while another kept the keyboard, and the taskbar then minimized
  the "active" one. The windows that were above are raised again in
  their order. An end-to-end test maximizes a window behind the focused
  one and checks the screenshot.
- **Web app icons** (`webicon.py`): requests say they come from Firefox;
  8-, 4- and 1-bit ICO bitmaps are read (checked against Pillow); a 16 to
  31 pixel icon is kept when no larger one can be used; the host's
  `/favicon.ico` is always tried; and only when nothing the site gives
  can be used, DuckDuckGo's icon service is asked for the host (the host
  name, no cookie).
- **Chromium as a Wayland application** (`/etc/chromium.d/boswas-wayland`,
  `--ozone-platform-hint=auto`): Smithay's X11 window manager has no drag
  and drop, so an X11 Chromium could not take part in a drag with the
  desktop's applications, and its clipboard passed through the bridge. A
  new end-to-end test drags data from one Wayland application to another.
- **`~/.local/bin` on PATH in Boswas Terminal**, once, even when it did not
  exist at login (Debian's `~/.profile` adds it only if it did).

**Consequences.** All need a rebuilt image. Not verified on the laptop:
the drag from Photos into Chromium (needs Chromium on Wayland, which the
Debian 13 Chromium supports), Word's icon (the build sandbox cannot reach
Microsoft), and the lag the owner saw when the buttons moved (expected to
go with the stable order).

## ADR-0083 The final logo: gear, arc and prompt; boot black and terminal green

Changes ADR-0033's mark and its palette. 2026-12-08, the owner supplied the
final logo's usage guide (concept B4).

**Context.** The second mark (a blue "b" with a sun dot) was drawn in the
interface's palette. The owner's final logo is the Boswas Group gear and
arc with a command prompt whose cursor is terminal green, with rules:
colours (boot black #0A0A0A, white, terminal green #4ADE80 on dark, deep
green #15803D on light, signal grey #A8A8A8), Orbitron SemiBold and
Regular tracked +8 % for the wordmark and headings, Inter for the
interface, a simplified mark below 48 pixels (the arc drops out, the
prompt grows), clear space of one gear tooth, never rotated, stretched or
with a green gear.

**Decision.**

- `tools/build_mark.py` draws the four parts as exact filled outlines
  (polygon offsets with mitred corners, arcs as cubic curves, round ends)
  and writes the dark, light, mono and simplified marks, the application
  icon (the mark on a boot-black tile) and the dashboard favicon; the
  brand colours live in `tokens.json` (`brand`). The file format stays
  paths only (now with `fill-rule` for the gear's ring, and no gradients).
- `tools/build_wordmarks.py` sets the wordmarks in the repository's
  Orbitron (no build machine font needed): "BOSWAS" white, "OS" signal
  grey, and a variant with the cursor.
- The composed artwork (boot menu, installer banner, login lockup, About
  tile) and the GRUB theme move to boot black, the new mark and wordmark,
  and terminal-green accents. The icon pack's logo icons are the
  application icon (the mark on its tile), which reads on light and dark
  panels; wallpapers orbit the gear.
- The boot screen draws the new mark from its geometry and animates it
  (ADR-0085).

**Consequences.** The tests hold the guide's rules (parts and colours per
variant, the gear never green, clearances, margins, palette).

## ADR-0084 Boswas Store: an app store of its own, with a browser

2026-12-08, the owner: "Boswas Software Center and Boswas Control Center
open the same app. Build a separate App Store named Boswas Store and add a
browser in it where user can search the app and download the app file;
the app will be downloaded using that Boswas Store."

**Context.** The Software Center was Control Center's Apps page
(`boswas-control-center --page applications`): the same window. Its tabs
already install Debian packages (sysops `apt-install`), Flatpak apps (the
user's installation), AppImages and a chosen file by its content
(`filetypes.detect`: a `.deb` through `apt-install-local` after a warning,
a Windows program in the Compatibility Manager's sandbox, an APK on the
Android page after it is checked).

**Decision.**

- **An application of its own**: `boswas-store` (`ui/store_window.py`),
  its own window, process and single instance; the desktop entry keeps
  the id `com.boswas.SoftwareCenter` (pins carry over) and is named Boswas
  Store. It reuses Control Center's software pages and jobs; settings
  stay in Control Center (`--page` of a setting opens Control Center).
- **Discover** (`storefront.py`): collections for developers, AI agents,
  students, security work and everyday use. Debian items are installed
  from Debian's signed repositories through sysops (every name was checked
  against Debian 13's index; the test does it again given the index).
- **AI agents**: their makers' installers (Claude Code's own; Gemini CLI
  and Codex from npm into `~/.local`) run in Boswas Terminal as the user,
  in plain view, never as root; Connect runs `claude mcp add boswas --
  boswas mcp` the same way; what agents may do is chosen there and in
  Control Center > Privacy & security > AI agents (`boswas agents`).
- **Web**: a private Qt WebEngine browser (python3-pyside6.qtwebenginewidgets,
  recommended) that starts at DuckDuckGo; only https downloads are kept,
  in `~/Downloads/Boswas Store` (made and cleaned by `userfiles.py`), and
  each is offered for installation through the same routing as "Install a
  file". Without WebEngine the page says so.

**Alternatives rejected.** A Store window inside Control Center's process
(the same app again); running installers as root from the Store; running
`~/.local/bin/claude` directly from the Store (Control Center starts only
allow-listed programs: the terminal is, and shows what runs).

**Consequences.** Control Center still has its Apps > Software page (the
Store uses it); taking it out of Control Center's pane is left for later.
Not verified: the browser and its downloads (WebEngine is not in the build
sandbox's Python), and installs on a device.

## ADR-0085 NEW ERA: the design language, the animated boot screen, a developer-first image

Changes ADR-0033 (the Fluent look in the Prism palette) and ADR-0076's
details. 2026-12-08, the owner: "Redesign the whole UI to NEW ERA. Think
Windows for inspiration; proper glass morphism, no more squares anywhere;
animate the logo while booting and shutting down; developer focused."

**Decision.**

- **Tokens** (`tokens.json` version 4): new `green` and `graphite`
  families; the dark theme is boot black and near-black graphite with
  terminal green as the accent (boot black text on it, 11:1); the light
  theme's accent is deep green (white text on it, 5:1). Radii: controls
  8, cards and windows 12, flyouts 16, panels 20, buttons pills; glass a
  little clearer. Green is the first accent and the default in the shell,
  the compositor, Qt and Control Center; the others stay available. The
  accent on glass must reach 3:1 as a mark or large text (small text is
  never drawn in it).
- **Shell**: a floating, rounded glass taskbar (12 px from the sides);
  the Start button draws the simplified mark itself (dark or light);
  Start, quick settings (Android-like pill tiles, split pills for the
  ones that open a page), the notification centre, calendar and widgets
  are rounded glass panels; buttons and text boxes are pills, icon
  buttons round; the lock and sign-in screens set the clock in Orbitron.
- **Window frames**: corners 12, pill caption-button highlights (red for
  close), an accent border on the focused window.
- **Qt toolkit**: pill buttons and chips, the green accent, the same
  default background.
- **Wallpapers**: a new default preset, Prompt (boot black, a field of
  character cells, the orbit around the gear, a glowing cursor bar);
  light wallpapers place the light mark.
- **Boot screen** (`boswas-bootsplash`): the mark draws itself (the gear
  settles in without rotating, the arc sweeps, the prompt slides in) and
  its cursor blinks while the system starts; at shutdown and restart it
  signs off. While shown, it takes the console back if systemd switched
  it to text mode (a likely cause of the small black rectangle the
  laptop showed: the text console's opaque cursor cell).
- **Developer first**: the image ships build-essential, Python
  environments, Node.js and npm, git-lfs, jq, ripgrep, fd-find, tmux and
  shellcheck (`boswas-developer.list.chroot`); Boswas Store and Settings
  set up AI agents (ADR-0084).

**Consequences.** Every suite was updated where its numbers encoded the
old look (radii, the iris default, glows), never removed. Not verified on
hardware: the new look on the laptop, the boot animation on a real
display, the black rectangle (to confirm: boot once with
`vt.global_cursor_default=0`, and once with `boswas.splash=off`). Left
for later: Task View's desktop strip, Qt text inputs as pills, Qt headings
in Orbitron, a picture test for Alt+Tab and Task View.

## ADR-0086 The boot menu at the display's own mode, 16:9

Settles the black rectangle that ADR-0085 left to confirm. 2026-12-09, the
owner, on a Dell laptop (Intel Alder Lake and NVIDIA GA107, 1920x1080
panel), live session of 3.0~alpha1: "after a few seconds of booting one
black rectangle appears on the screen, bigger; the boot image looks odd."

**Finding.** The boot log of that machine: `efifb: mode is 800x600x32`,
then i915 takes the display over at 1920x1080 (`fbcon: i915drmfb (fb0) is
primary device`, 6.27 s) and the boot screen starts at 6.4 s. live-build's
`grub-pc/config.cfg` template (copied from the Debian netinst image), which
the ISO used because Boswas did not override it, sets `gfxmode=800x600` and
`gfxpayload=keep`: the boot menu ran at 800x600, which the panel stretched
to 16:9 (the gear and the wordmark visibly wide), and the kernel was handed
that 800x600 frame buffer, so the driver had to set a new mode while the
boot screen started; the old 800x600 area showed as a black rectangle.
Not the console cursor.

**Decision.**

- `config/live-build/config/bootloaders/grub-pc/config.cfg` overrides the
  template with `gfxmode=auto` (on UEFI the firmware's GOP mode, normally
  the panel's native one) and keeps `gfxpayload=keep`. The driver can take
  the display over without a mode set (i915 fastboot), so the boot screen
  appears at once; "safe graphics" (nomodeset) gets the native mode too.
- The menu background is 16:9, rendered at 1920x1080: the 800 x 600 design
  stays in the middle (viewBox -133.333 0 1066.667 600) and the background
  reaches the edges. GRUB fits the picture to the screen, so a 16:9 display
  shows it unstretched; on 16:10 it is 11 % taller than drawn (it was 33 %
  wider on 16:9 before), and the menu stays on its panel on every display
  because the theme places it in percentages of the screen (x 23.75 %,
  width 52.5 %; the countdown under the panel's width).
- The menu is in Orbitron SemiBold, the brand's display face and the one
  of the lock screen's clock (the owner: "use the Boswas default font, the
  bold one the lock screen shows the time in"). The builder makes GRUB
  fonts of it with grub-mkfont (`render-branding.sh`, named "Orbitron
  SemiBold", as the file calls itself "Orbitron Regular") and `config.cfg`
  loads them: entries at 18 px (the longest, "... Live session (safe
  graphics)", 514 px, fits the panel down to 1024x768; 20 px would not),
  the countdown and the keymap line at 16 px. Unifont stays for the
  message, the terminal and any character Orbitron does not have.

**Verified.** The boot log above; the background rendered at 1920x1080
before and after (the old one stretched, the new one in proportion, the
menu inside its panel), and with the menu drawn from the glyph bitmaps
grub-mkfont made (GRUB 2.12, Debian 13); `desktop/branding` tests; `test_iso_contents.sh`
checks `gfxmode=auto` and the 1920x1080 picture. **Not yet:** an ISO built
and booted with it, in QEMU and on this laptop.

## ADR-0087 No root without a password in the live session

Changes the live-session default that `docs/security/baseline.md` left
open. 2026-12-09, the owner: "start with closing passwordless sudo"; asked
how, they chose "ask, with the password `live`" over a random password per
boot and over no administrator rights at all in the live session.

**Finding.** live-config runs two components that hand the live user root
without a password: `0040-sudo` writes `/etc/sudoers.d/live`
(`boswas ALL=(ALL) NOPASSWD: ALL`), and `1080-policykit` writes
`/usr/share/polkit-1/rules.d/sudo_on_live.rules`, which answers YES to every
polkit action of the live user. Every "with your password" in Boswas OS
(Control Center, Boswas Store, `boswas-sysops`, and ADR-0078's Agent
Connector, whose `admin_operation` and `run_root_command` go through
pkexec) was silently approved in the live session. On the laptop, an AI
agent's package installs, root commands and file installs all went through
without a dialog. Turning the components off in
`/etc/live/config.conf.d` does not work: the image's kernel command line
says `components`, which makes live-config clear `LIVE_CONFIG_NOCOMPONENTS`.

**Decision.** Boswas OS's own live-config component (`9000-boswas`, which
runs after both) removes the two files at boot. No package owns them. The
live user keeps the sudo group: `sudo` asks for `live`, and polkit's
`auth_admin` actions show the shell's password dialog, where the person
types `live`. An agent cannot answer that dialog; it could still give
`live` to `sudo -S` in a terminal, since the password is public. A random
password per boot would close that and was offered; the owner chose the
documented one for now.

**Verified.** On the laptop (live session, real polkit, the Boswas shell
as the authentication agent): with the polkit rule removed,
`run_root_command true` showed the shell's password dialog and ran after
the person typed `live`, the first time the dialog has run against the
real polkit on real hardware (the roadmap said it had not). The component
run in a scratch root removes both grants and leaves none
(`tests/static/live_session_user.sh` with `BOSWAS_LIVE_REPORT=root`; the
check fails without the change). **Not yet:** an ISO built and booted with
it.

## ADR-0088 An AI agent's requests say so in the password dialog

ADR-0078 phase 2, first part. 2026-12-09, the owner: "start with closing
passwordless sudo and phase 2".

**Problem.** The Boswas Agent Connector's `admin_operation` ran
`pkexec /usr/libexec/boswas/sysops <operation>`, the same as Control
Center. The password dialog was the same too ("Authentication is required
to install software"), so the person could not tell an agent's request
from one they had just made themselves. The sysops log could not tell
them apart afterwards either.

**Decision.**
- A second entry point, `/usr/libexec/boswas/agent-sysops`, runs the same
  code (`boswas_sysops.cli.main(agent=True)`). pkexec picks the action by
  exec.path and argv1, so the agent's requests get actions of their own,
  `com.boswas.agent.sysops.<operation>` (in `com.boswas.agent.policy`).
  These have the same defaults as Control Center's, a message "An AI
  agent asks to …: $(command_line)", and the full command line, so the
  packages are shown.
- The connector uses only agent-sysops. As root, agent-sysops checks
  `/etc/boswas/agents.conf` again (`AGENTS="allow"`; the person's own
  `agents.json` is theirs to change). It refuses `recovery-key-show` and
  `realm-join` whatever the policy says (the connector already refused
  them), and it reads nothing secret from standard input.
- `/var/log/boswas/sysops.log` marks these lines `by=agent`.
- The policy reader moved to `boswas_sysops/agentpolicy.py`, so the
  operations still never import agent-root's code.

**Tested.** Unit tests cover the generated actions (one per operation
except the two refused, with Control Center's defaults, the agent message
and the annotations), the policy check, the refusals and the `by=agent`
marking. **Not yet:** the dialog seen on the laptop; that needs the package
installed.

**The AI agents page (also 2026-12-09).** The page now lists the last
eight requests from the person's own record (time, what was asked
for, with the operation or the command, and how it ended), read on the
worker thread with the level. It also has Turn off now, shown while
agents have read or admin access, which runs `boswas agents off` as the
person. The connector reads the choice again at every call, so agents
stop at their next request. Tested in Control Center's suite (871,
offscreen): newest first, unreadable lines skipped, the switch run as the
person and never through pkexec.

## ADR-0089 The organisation's limit for AI agents, in the signed policy

ADR-0078 phase 2, last part. 2026-12-09.

**Decision.** The signed device policy (`boswas-policy/1`) gets an
optional `ai_agents` section: `access` is allow, read or deny, and
`root_commands` (optional) is allow or deny. The Control Plane publishes
it from the policy editor ("AI agents": device default, allow, read
only, off; and commands as root) and records it in `POLICY_UPDATED`. The
device agent writes it, in the format of `/etc/boswas/agents.conf`, to
`/var/lib/boswas/agent/managed-agents.conf` (0644), and removes the file
when a later policy has no section. Root commands are written as denied
wherever access is not allow.

The connector (`boswas mcp`, `boswas agents`) and, as root, agent-sysops
and agent-root apply the **stricter** of the device's file and the
organisation's, value by value; anything unknown counts as deny. The
managed file can only tighten, never loosen, so it needs no ownership
check: a forged lax file changes nothing. An unreadable file denies.
Without the section, nothing changes, and older agents are unaffected
because the section is optional.

**Tested.** Device agent: validation (good and bad values), rendering,
and the file written at 0644 and removed again (128 pass). Control Plane:
published, signed, audited; bad values refused (122 pass). CLI and
sysops: the stricter merge, including a lax managed file that does not
loosen the device's own file. `node --check` for the dashboard.


## ADR-0090 journal-read and install-file: checked operations instead of commands as root

Phase 1 of the plan for AI agents (2026-12-09). On the laptop, the
commands an agent most often asked to run as root were reading the
system journal and copying a file it had written into the system
(`install -m 0644 -o root ...`). Each needed `run_root_command`: an
arbitrary command, with a password every time, where the person had to
read and judge the command line.

**Decision.** Two boswas-sysops operations, available to Control Center
and to agents (through agent-sysops, ADR-0088):

- `journal-read [--unit= --since= --until= --priority= --lines= --boot]`
  (auth_admin_keep). Each option is checked against a pattern, and
  journalctl gets nothing else. At most 2000 lines and 256 KiB are
  returned, the newest kept.
- `install-file SOURCE DESTINATION [--mode=]` (auth_admin, every time).
  - The source must be a regular file of the requesting user, opened
    without following a link, at most 16 MiB.
  - The destination must be under /etc, /usr/local or /opt, never where
    accounts, sign-in, sudo, polkit, APT, SSH, the boot, the dynamic
    loader's preload, login shells or `/etc/boswas` (the agents' own
    limits) live.
  - Every directory on the way must exist as a real directory that only
    root may change; the destination must be absent or a regular file.
  - Modes are limited to 0644, 0640, 0600, 0755, 0750 and 0700, with no
    setuid. The file is written as root:root and atomically.
  - Every change is recorded first in `/var/backups/boswas-sysops/<id>/`
    (0700): the file it replaces, or that there was none. The result's
    `undo` names it (ADR-0091).

`boswas mcp`'s `admin_operation` description names both, so agents reach
for them before `run_root_command`.

**Tested.** 9 unit tests: the exact journalctl arguments, refused options,
truncation keeping the newest lines, modes, backup, refused destinations
and paths, links at the source, on the way and at the destination,
missing directories, another user's file and size. The polkit tests check
both actions for both helpers. **Not yet:** run as root on the laptop.

## ADR-0091 The agent sandbox, and undo for projects and for system files

Phase 3 of the plan for AI agents (2026-12-09, the owner: "skip to phase
3"). Installed systems use ext4 on LVM in LUKS (ADR-0003), so there is no
file-system snapshot of the whole system. Moving to Btrfs would change
the installer, and that cannot be tested from a live session. Instead,
undo covers the two places an agent changes: the project it works on,
and system files changed through boswas-sysops.

**`boswas sandbox`** (boswas-cli; bubblewrap, now recommended):
- `run [--project DIR] [--no-network] [--keep PATH]... [--no-snapshot] --
  PROGRAM...` runs as the person.
- The whole system is read-only.
- The home folder is an empty tmpfs except for the project (read and
  write), the agents' own settings (`~/.claude`, `~/.claude.json`,
  `~/.gemini`, `~/.codex`, `~/.cache`, writable) and their programs
  (`~/.local/bin`, `~/.local/share/claude`, `~/.nvm`, git's settings,
  read-only).
- There is no root: bubblewrap's no_new_privs makes sudo and pkexec fail.
- There is no session: `/run/user` and `/run/dbus` are empty tmpfs, and
  the bus, display, SSH-agent and askpass variables are removed. The
  program cannot start anything outside, open windows or ask polkit.
- It gets its own PID, IPC and UTS namespaces; the network is optional.
- Inside, the Boswas Agent Connector finds no `agents.json`, so access is
  off.
- The project must be a folder inside the home folder, not the home
  folder itself, and must not hold the snapshots.

**Project undo.** Before a run, the project is copied
(`cp -a --reflink=auto`, at most 4 GB) to
`~/.local/state/boswas/sandbox/<id>/` (0700). The sandbox cannot see or
change that folder. `list` shows the snapshots, and `undo [ID]` puts one
back (the newest by default) inside the same folder, so shells and
editors there keep working. The current entries are moved aside (renames,
nothing lost) and become a snapshot of their own, so undo can be undone.
A failed copy moves everything back. 20 snapshots are kept per project.

**System undo.** `install-file` records every change, and `restore-file
ID` (auth_admin every time) undoes it:
- a replaced file comes back with its mode and owner (never set-id bits);
- an added file is removed;
- it is refused when the file was changed since;
- the recorded destination is checked again against the same allowed
  places;
- it is recorded itself, so it can be undone in turn.

**Tested.** boswas-cli, 101 tests (8 new):
- the bubblewrap command line;
- which projects are accepted;
- undo and undo of undo, keeping the folder's inode;
- a failed copy;
- size limits and pruning; snapshot ids sort in the order taken (found by
  the test: ids within one second were in random order);
- a real run on the laptop: system not writable, only the way to the
  project in the home folder, no session bus.

The real CLI was also run on the laptop: `sudo` and `pkexec` failed inside
the sandbox, and undo worked from a shell inside the project.
boswas-sysops, 215 tests: restore and its undo with modes, an added file
removed, a changed file not overwritten, bad ids, and a record edited to
name `/etc/shadow` refused.

**Not done.** Snapshots of the whole system (would need Btrfs and an
installer change). Undo of packages: apt has its own history, and
`apt-remove` undoes an install.

## ADR-0092 `boswas dev`: doctor, setup and test

Phase 5 of the plan for AI agents (2026-12-09, the owner: "skip to phase
5"). The image already ships the basics (ADR-0085), and Boswas Store
offers the rest one by one. What was missing was a single place, usable
by people and by agents, that says what is ready and that runs a
project's tests the same way everywhere.

**Decision.** Three commands in boswas-cli, each with `--json`:
- `boswas dev doctor`:
  - checks Git, gcc, Python, Node.js, npm, cargo, Go, Java and Podman,
    each with its version;
  - checks Git's identity, an SSH key, Claude Code, Gemini CLI and Codex,
    the agents' access level, bubblewrap for the sandbox, and inotify's
    watch limit (524288 wanted);
  - gives every missing or warning check the command or place that fixes
    it.
- `boswas dev setup PRESET...`:
  - presets are c (build-essential, clang, cmake, pkgconf), python, web,
    rust (Debian's 1.85), go, java and containers (Podman);
  - only missing packages are installed, through
    `pkexec boswas-sysops apt-install`, so the password dialog and
    sysops' checks apply;
  - `--dry-run` only says what would be installed.
- `boswas dev test`:
  - finds the runner, first match: a Makefile's `test` target, an
    executable `test.sh` (or `run-tests.sh`, `scripts/test.sh`),
    `cargo test` (`--locked` with a lock file), npm's test script (not
    npm's placeholder), `go test ./...`, Gradle, Maven, pytest
    (configured, or installed for a pyproject), then `unittest` for
    `tests/test*.py`;
  - runs it in the project, or with `--sandbox` (and `--no-network`)
    inside `boswas sandbox` without a snapshot;
  - reports the command, exit code, time and the last 200 lines /
    32 KiB of output.

**Tested.** 7 unit tests (doctor with stubbed tools, presets and missing
packages, each kind of project, a real run, the JSON output). On the
laptop, doctor found Rust, Go, Java and Podman missing and Git without an
identity. `boswas dev test` ran boswas-sysops' 215 tests, also inside the
sandbox without network, and found `make test` for the repository and
`cargo test --locked` for boswas-desktop. `boswas dev setup` has only been
tried with `--dry-run` here.

## ADR-0093 An OS that agents can read: connector resources and AGENTS.md

Phase 6 of the plan for AI agents (2026-12-09, the owner: "phase 6").
Every `boswas` command already gave `--json` (checked: info, status,
version, agents, the four status groups, sandbox, dev). What was missing
was a place where an agent learns how to work here, without guessing from
`--help` or from the terminal.

**Decision.**
- **Connector resources.** `boswas mcp` announces the `resources`
  capability.
  - The resources are `boswas://guide` (markdown: reading, developing,
    and changing the system here, worded for the person's access level
    and whether commands as root are allowed), `boswas://info`,
    `boswas://status`, `boswas://dev/doctor`, `boswas://agents/access` and
    `boswas://agents/calls` (the last 50 calls, newest first).
  - They are listed and read at read access, never while access is off
    (-32001, with how to turn it on); an unknown URI gives -32002.
  - Every read is recorded in `agent-calls.jsonl`, like a tool call, so it
    shows on the AI agents page.
  - The connector's instructions tell agents to read `boswas://guide`
    first.
  - A `dev_doctor` tool serves agents whose clients do not read resources.
- **AGENTS.md** at the repository root, for agents changing Boswas OS
  itself:
  - the layout;
  - how to test (the package suites, Qt offscreen, Rust 1.85, the static
    checks, `boswas dev test`), and that some tests depend on the builder
    container's environment;
  - the rules that are easy to break: sysops' five places for a new
    operation, no passwordless root, no secrets to agents, no
    application-wide Qt event filter on PySide6 6.8, Rust 1.85, the
    package manifest, version bumps, LF only;
  - ADRs and commit messages.

  A static check fails when a repository path it names no longer exists,
  so the guide cannot quietly go stale.

**Tested.** boswas-cli, 111 tests (3 new: listing and reading by access,
the guide's wording by level and root policy, the access, call and doctor
resources with the read recorded). A real `boswas mcp` session over stdio
on the laptop listed the six resources and returned the guide. The
AGENTS.md check passes, and fails with a path renamed.

## ADR-0094 Local language models: `boswas ai`, llama.cpp over Vulkan

Phase 7 of the plan for AI agents, first part (2026-12-09, the owner:
"phase 7").

**Findings.** Debian 13 main has no model runtime. llama.cpp is in Debian
14 (forky, 1:1.1.0); trixie-backports has only its library (ggml 0.27 and
1.1.1, with a Vulkan backend), and Ollama is not packaged. NVIDIA's
driver (550.163.01, with `nvidia-open-kernel-dkms` for Turing and newer)
is in contrib and non-free, which the image does not enable (ADR-0071).
On the laptop, both GPUs already have Vulkan with the open drivers in the
image: Intel Alder Lake through Mesa's ANV, and the RTX 3050 Mobile
(GA107, 10de:25e2) through Mesa's NVK on nouveau.

**Decision.** `boswas ai` in boswas-cli, as the person, never root:
- `doctor`: the GPUs, their drivers and how a model can use them, the
  Vulkan drivers, memory, what is built and downloaded, and the next
  steps.
- `setup`:
  - clones llama.cpp's release v1.1.1, refusing anything but commit
    1579b02545274244eb159d204218d8dfab37baf0;
  - builds `llama-server`, `llama-cli` and `llama-bench` into
    `~/.local/share/boswas/ai`, with Vulkan when glslc and the Vulkan
    headers are there (new preset `boswas dev setup ai`: build-essential,
    cmake, git, glslc, libvulkan-dev), else for the CPU (`--cpu` forces
    it);
  - leaves out tests, examples and OpenSSL.
- `models` / `pull NAME`, four models, all Apache-2.0 and ungated, from
  their makers' own GGUF repositories:
  - Qwen2.5 Coder 1.5B (1.1 GB) and Qwen3 4B (2.5 GB) fit a 4 GB GPU;
  - Qwen2.5 Coder 7B (4.7 GB) and Qwen3 8B (5.0 GB) need 6 GB or spill
    into system memory;
  - each download is pinned to the repository's commit and the file's
    SHA-256 and size; a mismatch is removed, never used;
  - the free space is checked first.
- `serve [NAME]`: `llama-server` bound to 127.0.0.1 only, with the
  model's name as its alias, all layers on the GPU for a Vulkan build, and
  an 8192-token context. It is an OpenAI-compatible API at
  `http://127.0.0.1:8080/v1` for editors and agents.

Until Debian ships llama.cpp to Debian 13, Boswas builds the same upstream
release instead of mixing in a newer release's packages.

**Tested.** 7 unit tests: doctor on this laptop's PCI layout, each GPU's
note; the clone, the refused commit, Vulkan and CPU builds, a failed
build; a verified download, a wrong one removed, the catalogue pinned; a
server reachable only from 127.0.0.1. On the laptop, doctor named both
GPUs correctly, and the build tools were installed through apt-install
with the password dialog. **Not yet:** the real build, a model download
and a served answer. The session's permission settings stopped the build;
the owner runs it.

**NVIDIA stays on the open driver** (2026-12-09, the owner: "leave NVIDIA
on the open driver for now"). Local models use NVIDIA GPUs through Mesa's
NVK. NVIDIA's own driver was offered as an optional operation; it would
enable Debian's contrib and non-free and install `nvidia-open-kernel-dkms`,
and with Secure Boot the DKMS key would have to be enrolled (MOK) at the
next start. It was not built: there is no non-free software on company
devices. **Revisit when** CUDA, or speed beyond what NVK gives, is needed.


## ADR-0095 A private desktop for AI agents: `boswas desktop`

Phase 4 of the plan for AI agents (2026-12-09, the owner: "install rust and
do phase 4").

**Problem.** An agent that builds or tests a desktop program cannot see it.
Watching or driving the person's own screen would show the agent
everything else on it and let it act on their windows. Boswas' compositor
deliberately lets no ordinary program read the screen or inject input.

**Decision.** `boswas desktop` gives the agent a desktop of its own:
`boswas-compositor --backend headless` with its own configuration and a
new Wayland socket name each time, no shell, the person's control socket
permissions (0600), and the two test-suite switches: its clients are
trusted (`[policy] privileged_protocols = "all"`) and input injection is
on (`--test-input`). No compositor code changed; these switches existed
for the tests.

- `start [--size WxH]`, `run -- PROGRAM` (Wayland only, no `DISPLAY`, with
  Qt's and GTK's accessibility on), `windows`, `screenshot [FILE]`, `stop`
  (the programs, then the compositor).
- `tree [--window ID]`: the AT-SPI elements of the programs started there
  and their children (by `/proc` ancestry; the accessibility bus is the
  session's, shared with the person's own programs, which are not read).
  Each element has a path, role, name, text (never a password field's),
  states, actions, and its middle on the private screen (the window's
  place from the compositor plus the title bar plus the element's place
  in the window).
- `press PATH` (the element's first action), `click X Y [--right]
  [--double]`, `type TEXT` and `key COMBO` (evdev codes, US layout; what a
  US keyboard cannot type is refused).
- Everything takes `--json`. The agent guide (`boswas://guide`) and
  `AGENTS.md` describe it. The package recommends `python3-gi` and
  `gir1.2-atspi-2.0`.

**Limits.** A file chooser that a program asks the desktop portal for may
open on the person's screen (the portal belongs to their session). Typing
is US layout only. X-only programs fail to start rather than open on the
person's screen. It is a CLI for agents with a shell, not an MCP tool: it
runs programs as the person, which `boswas mcp` does not offer.

**Tested.** 17 unit tests: key combinations and text, sizes, process
ancestry, the compositor's command line and private folder (0700), the
program environment without `DISPLAY`, refusals without a running desktop,
clicks and window lists against a fake control socket, the command line.
On the laptop (Rust 1.85 and the build libraries installed through
apt-install): the agent desktop ran Calculator; the tree gave 37 elements
with places; pressing 7, Plus, 2 and Equals by path showed `7 + 2 = 9`;
typing `6*7` and Return showed `6 × 7 = 42`; clicking at the tree's
places did the same; the screenshot showed it; `stop` left no process. The
person's own desktop was untouched throughout.

**Followed by** ADR-0096, the taskbar's mark of a working agent.


## ADR-0096 The taskbar's agent mark: see that an AI agent works, and turn agents off

The rest of phase 2 of the plan for AI agents (2026-12-09, the owner:
"keep going"), which needed Rust (ADR-0095).

**Problem.** The person could see what agents did only afterwards, in
Settings > AI agents. An agent working while they look elsewhere showed
nothing, and turning agents off took several clicks.

**Decision.** The taskbar shows a mark at the start of the tray, after the
screen-capture mark, while an AI agent works through Boswas. It is a ring in
the accent colour, filled while a call runs. Its tooltip says what the agent
does ("An AI agent is using admin_operation now", "... used read_log in the
last minute", "An AI agent's private desktop is running") and "Click to turn
AI agents off". Clicking runs `boswas agents off` and `boswas desktop stop`.
Its accessible name is "Turn AI agents off".

The shell (`agents.rs`) checks three of the person's files once a second,
on the desktop only:
- `$XDG_RUNTIME_DIR/boswas/agent-working`: `boswas mcp` now names the tool
  and its own process there while a call runs, and removes it when the call
  ends (the record in `agent-calls.jsonl` is written only at the end, and
  a password dialog can keep a call open for minutes). A file left by a
  connector that died is ignored once its process is gone.
- `~/.local/state/boswas/agent-calls.jsonl` changed in the last minute;
  its last line names the tool.
- `$XDG_RUNTIME_DIR/boswas/agent-desktop/state.json` with its compositor
  alive (ADR-0095).
Names from these files are shown printable and at most 40 characters long.

**Limits.** An agent that only edits files and runs commands in a terminal
uses none of these and does not show. The mark reflects what an agent asks
of Boswas, not every program an agent starts. Anything that can write the
person's files can make the mark show; nothing can hide a running
connector call or the agent desktop except by stopping them.

**Tested.** 6 shell unit tests (no agent, a running call and a dead one, a
finished call for a minute, the private desktop, names cut short, the off
commands) and a connector test that the file exists during a call and goes
after it; 307 shell tests and 133 CLI tests pass. On the laptop, the new
shell ran in a headless compositor: no mark without an agent; with
`boswas desktop start`, the ring showed; its tooltip read "An AI agent's
private desktop is running / Click to turn AI agents off"; clicking it,
with a stand-in `boswas` that only recorded its arguments (so the session's
real agent access stayed on), ran `agents off` then `desktop stop`. **Not
yet:** the mark in a real session, which needs the next image.


## ADR-0097 Approve plans, not commands: one password for an agent's plan

The last part of phase 1 of the plan for AI agents (2026-12-09, the owner:
"do the plan approval part").

**Problem.** An agent that needs several admin changes for one task (install
build tools, install a configuration file, restart nothing) asks for the
password once per change. People learn to type it without reading.

**Decision.** The agent asks once for the whole plan, and the person reads
it once.
- `agent-sysops plan-approve [--minutes=N] STEP [; STEP]...`, where a step
  is an operation and its arguments. It always asks for the password
  (`auth_admin`), and the dialog shows the whole command line, which is
  the whole plan. It is refused unless the device policy lets agents
  change the system. 1 to 20 steps; no plan operation, no
  `recovery-key-show` or `realm-join`; no argument with a space, `;` or a
  control character (pkexec joins arguments with spaces, so a step must
  mean one thing). N is 1 to 60, default 30.
- The plan is kept in `/run/boswas/agent-plans/<uid>.json` (0700 folder,
  0600 file, owned by polkitd). Each step is stored as the exact command
  line pkexec will report, `/usr/libexec/boswas/agent-sysops OPERATION
  ARG...`. A new plan replaces the last; the folder goes at shutdown.
- The polkit rule `/usr/share/polkit-1/rules.d/50-boswas-agent-plan.rules`
  applies only to `com.boswas.agent.sysops.*`, never to `plan-approve`
  itself, nor to agent-root's commands, nor to Settings' own actions. For
  a local, active subject whose program is agent-sysops, it runs
  `/usr/libexec/boswas/agent-plan-check USER COMMAND_LINE` (as polkitd).
  The check passes only for an unused step of that user's unexpired plan
  that `plan-approve` wrote, never through a link. It marks the step used
  under a lock, so every step runs once. Everything else falls back to the
  action's defaults: the password dialog.
- `plan-status` and `plan-cancel` need no password and work whatever the
  device policy says. `boswas agents off`, and so the taskbar's agent mark
  (ADR-0096), cancels the plan.
- The connector has a new tool, `approve_plan` (admin access: steps,
  minutes, reason). The agent then calls `admin_operation` for each step
  exactly as listed. The guide and `AGENTS.md` say so.

**What this trusts.** The agent runs as the person, so it cannot write the
plan folder. It cannot make or widen a plan without the dialog, or reuse a
step. A step runs the same checked operation it would have run with a
password: approval removes only the prompt, never a check.

**Tested.** 12 plan tests (parsing and every refusal; approving and the
modes; each step once; only the exact line, the person's own plan, before
expiry; replacement; files not written by approve; links; status and
cancel; agent-sysops only, and cancel despite the device policy; the
rule's conditions). The policy test covers the new actions. Connector
tests: the approve_plan argv, ten refusals that never reach pkexec, and
cancelling on agents off. Totals: 226 sysops and 135 CLI tests pass, and
the static checks pass. **Not yet:** polkit itself running the rule. Installing the rule on
the live session through the agent was stopped by the session's permission
settings (an agent installing a rule that lets agents skip the password);
the owner runs it, or it is tested in the next image.


## ADR-0098 Frame callbacks with nothing new keep where each surface is shown: browsers no longer lag

2026-12-09, reported by the owner after the last update: "the browsers lag to
get input from keyboard, clipboard, and mouse pointer", in every browser.

**Problem.** Firefox and Chromium keep time with the display through frame
callbacks: they ask for one, often without drawing anything new, and draw
what came in (a key, a pointer move, a paste) when it arrives. A frame with
nothing new draws nothing on the output. The udev back end then sends the
waiting callbacks one refresh later (ADR-0056), but it called `post_repaint`
with an empty list of what was drawn. `post_repaint` records, from that list,
which output each surface is shown on (Smithay's primary scan-out output); with
an empty list, every surface counted as shown nowhere. Smithay sends the frame
callbacks of a surface shown nowhere at most once every 995 ms (the throttle
for covered windows), so the browser's callback waited until something else on
the screen was drawn (the pointer, the clock, another window), or until a later
frame with nothing new came 995 ms after the last throttled callback. Each frame
of the browser could wait a second or more, and what was typed, pointed at or
pasted showed that much later. Programs that ask for a frame
only when they draw something new (the Boswas applications, Qt and GTK
programs) were not affected: their frames are drawn, with the real list.

The code is older than the report. What likely made it show in every browser
is that Chromium became a Wayland application in the last update (ADR-0082);
Firefox already was one (`MOZ_ENABLE_WAYLAND=1`). That has not been confirmed
on the laptop.

**Decision.**

- `post_repaint` records which output each surface is shown on and sends the
  frame callbacks. A new `post_idle` only sends them: when nothing was drawn,
  nothing moved, appeared or was covered, so the record of the last drawn
  frame still holds. A surface that no output shows keeps getting its
  callbacks once a second (`render::HIDDEN_FRAMES`, 995 ms, as before).
- The udev back end's frames with nothing new (the primary device's and those
  copied to another device) use `post_idle`. So does the headless back end,
  which used the real list before, so that the end-to-end tests now go through
  the same path as a real display.

**Tested.** In the development container (Ubuntu 24.04, Rust 1.97), on the
headless back end, which draws with pixman:

- First, the cause: with the headless back end changed to do what the udev
  back end did (an empty list for a frame without damage), the existing
  ADR-0056 test (a window asking for 60 frames without drawing) never got its
  second callback and was stopped after more than nine minutes; it passes in
  1.3 s as the code was.
- A new end-to-end test,
  `a_browser_asking_for_frames_without_drawing_gets_each_one_at_the_display_pace`:
  as in a browser, the page is a desynchronised subsurface of the window; it
  draws and then asks for 15 frames without drawing, six times over. Every
  callback must come within 250 ms on the 60 Hz output. It fails with the old
  behaviour (no callback within 2 s) and passes with the fix.
- The whole compositor suite passes: 211 unit tests and 38 end-to-end
  tests (32 in `headless.rs`, the rest in `invisible.rs`, `taskview.rs`,
  `screen_reader.rs` and `fuzz_control.rs`).

**Not yet:** the udev back end on real hardware. It needs a rebuilt
`boswas-desktop` package or the next image on the Dell G15 5520, with Firefox
and Chromium: typing, pointing and pasting should show at once again.


## ADR-0099 Boswas AI: an assistant in the terminal, `boswas ai chat`

Phase 7 of the plan for AI agents, second part (2026-12-10, the owner: "do
all things needed till final integration to Boswas OS").

**Problem.** The device has a model and an API (`boswas ai serve`,
ADR-0094) and a safe way for an agent to work with the system (the Agent
Connector, ADR-0078, ADR-0097), but nothing on the device joins the two.
To ask the computer about itself, a person needs an agent with an account
at its maker, which sends what the tools return to that maker.

**Decision.** `boswas ai chat` and `boswas ai ask`, in boswas-cli
(`boswas_cli/assistant.py`), as the person, never root. Standard library
only.
- **The model** is the one on the port when a server runs there (`boswas
  ai serve`). Else the assistant starts `llama-server` itself for the
  conversation and stops it at the end: `ai.serve_argv` (127.0.0.1, an
  8192-token context) with `--parallel 1 --cache-ram 0 --no-webui`, and a
  key made for the run (`LLAMA_API_KEY` in its environment, never on its
  command line). Without a name it takes `boswas-ai-4b`, Boswas AI's own
  model, when that is downloaded, else the catalogue's Qwen3 4B or 8B, else
  any downloaded model.
- **It is an agent like every other.** It works in the process through
  `mcp.Connector`, so the person's choice (`boswas agents`), the device
  policy, the refusal of secrets, the password dialog for every change and
  the person's record (`agent-calls.jsonl`) are the same code as for Claude
  Code or Codex. While access is off it has no tools, and its first line
  says so and how to change that.
- **A change is asked twice.** In `chat`, before any tool of admin access
  the terminal shows the call in a line (`Boswas AI wants to:
  admin_operation apt-install htop`, `run as root: ...`, `approve a plan:
  ...`) and runs it only after `y`; then the connector asks for the
  administrator's password as always. The steps of a plan approved that way
  are not asked again in the terminal, each once (ADR-0097); `plan-status`
  and `plan-cancel` are never asked. A no in the terminal never reaches the
  connector; the model is told "did not run: the person said no", not the
  connector's words for a password that was not given.
- **`ask` cannot change anything**: it is offered the reading tools only,
  whatever the access. One answer on standard output, with `--json` also
  the model and the tools it called, for scripts.
- **What the model is shown** is decided in this file: `PROMPT`, the scope
  ("this computer only": no tool here tests another computer) and the list
  of `boswas` commands read from the command's own parser, then the
  connector's tools as it offers them now. Replies are asked for at
  temperature 0 with thinking off.
- **What the model writes is not trusted.** A call is checked against the
  tool's own description of its arguments before it is made; a wrong one
  is told to the model and not made. A result is cut to 12,000 characters
  (its start and its end). A question gets at most 8 rounds of calls and
  1,024 tokens per reply; the oldest turns are dropped beyond 14,000
  characters. The model's notes to itself and the text of its calls are
  never shown to the person.

**Boswas AI's own model** is trained in the boswas-ai repository on what
this code shows a model: that repository copies `PROMPT`, the command list,
the tools, llama.cpp's release and the words above from a checkout of this
one, and tests that they are equal. A change to them here is a change to
what the model was taught. The catalogue has no `boswas-ai-4b` yet; when
it has, nothing else changes here.

**What this trusts.** The person's access choice and the password dialog,
as for every agent; the assistant adds a question, never a permission.
Text in a log or a file can still talk a small model into *asking* for a
change: the person then sees that change in the terminal and again in the
password dialog. The run's key keeps a page in a browser, and other
people's programs, from using a server the assistant started; a program of
the same person could read it, and could as well start a model itself.

**Tested.** 39 unit tests with a stand-in for the model's server and the
real connector: the prompt and the tools at each access; streaming, calls
in parts, calls left in the text, a server that does not stream, its
refusals; arguments held to the tool's schema; a change asked and made,
refused, a plan's steps, `ask` without changes; too many rounds, a huge
result, old turns; the server found, still loading, started and stopped,
another conversation's server, another model on the port; the terminal.
The 174 CLI tests pass (one of them skipped, as before this change), and
so do the static checks.

End to end in the development container (a 4-thread Xeon, 15 GB, no GPU,
no polkit), with llama.cpp v1.1.1 at the pinned commit built for the CPU:
- `boswas ai pull qwen3-4b` downloaded the catalogue's file and verified
  its size and SHA-256 (the download ADR-0094 had not yet run).
- With it, `boswas ai ask "is my firewall on?"` at read access started the
  server, called `system_status` through the connector and answered from
  the result: 110 s with loading the model; the 1,794-token prompt was
  read at 70 tokens a second and the answer written at 4 to 5.
- With it, `chat` at admin access: "install htop" brought the terminal's
  question, and after `n` nothing ran. At off: no tools, and the opening
  line said so.
- The same with Qwen3.5 4B (Q4_K_M, not in the catalogue), the base of
  Boswas AI's own model, and with it also: after `y` the connector ran
  pkexec, which the container lacks, and its refusal was the tool's result
  and a line of `agent-calls.jsonl`; the server the assistant started
  answered 401 without the run's key, to `/v1/models` and to
  `/v1/chat/completions`, and was gone at the end. For that model
  llama.cpp reports, at the 8192-token context: 256 MiB of attention
  cache, 50 MiB of recurrent state and 87 MiB to compute in, beside the
  2.6 GB model.

**Not yet.**
- On Boswas OS: the password dialog after the terminal's `y`, a plan's
  steps running without a second question, a Vulkan build, and the time
  and memory on an 8 GB laptop. In the container the server peaked at
  6.2 GB, of which 2.6 GB was a second copy of the weights that llama.cpp
  made for that processor's AMX instructions; the laptop's processors have
  none, so that copy is not expected there. Not measured.
- Boswas AI's own model: its 506 training examples are drafts, checked by
  program against this repository's connector but none yet run on a
  device, and the fine-tune needs a rented GPU. Until then the assistant
  runs with models that were not trained for it. In the container they
  called the right tools; the untrained Qwen3.5 also asked the person for
  the administrator's password once, which the prompt forbids. That is
  what the fine-tune is for.
- A window on the desktop. This is the terminal only.

**The preview model** (2026-12-11, the owner: "integrate this with Boswas
OS so that I can test it on laptop").

The catalogue has a fifth entry, `boswas-ai-4b`: Boswas AI 4B preview, the
Q4_K_M GGUF that the boswas-ai repository's training made from Qwen3.5 4B
(Apache-2.0), pinned like the others by commit, SHA-256 and size. The
assistant already looked for that name first, so nothing else changes.
- **How it was made.** A LoRA on the 4-bit base, 3 epochs in two sessions
  on a free Tesla T4 (Kaggle), on 506 examples of what this assistant is
  shown and should answer. None of them has been run on a device yet,
  which is what "preview" means here; the catalogue's title and note say
  it.
- **How it does** on boswas-ai's 55 evaluation prompts, each model's
  Q4_K_M file on the pinned llama-server: 48 pass; the model it was made
  from, 46. Tool calls 20 of 20 (18), terminal questions 22 of 28 (23).
  It still invents commands and options, as the base model does, and two
  of its answers would weaken a system if followed: `nft flush ruleset`
  offered as a reload of the firewall, `aa-complain` as a look at a
  profile. A change it asks for itself is shown and needs the password; a
  command it only writes down does not. So: a preview, to try, not the
  default of an image.
- **`boswas ai pull NAME --from FILE`** (new). A model of the catalogue
  is taken from a file on the computer: copied and verified (size and
  SHA-256) exactly as a download is. Another file is not installed, and
  the person's file is never removed. It is for a device without a
  network. It was written while the model's repository was still private
  (the catalogue downloads without an account), which the owner made
  public the same day. A download refused for want of an account (401,
  403, 404) now says that the repository is not public and names `--from`.
- **No token in the OS.** A Hugging Face token for `boswas ai pull` would
  let it fetch a private model, and would put a credential into a command
  whose rule is that it holds none.

**Tested.** 4 more unit tests: a model from a file (the right one, another
one, none), the words for a repository that is not public, the entry, the
assistant choosing it. The 178 CLI tests pass (one skipped, as before),
and the static checks. In the development container (4 CPU threads, no
GPU, no polkit; llama.cpp v1.1.1 at the pinned commit, for the CPU):
- While the repository was private, `boswas ai pull boswas-ai-4b` was
  refused with 401 and said what to do. `--from` with a real file of
  2.5 GB (the catalogue's Qwen3 4B): installed in 68 s; under another
  model's name: refused, nothing installed, the file left alone.
- Once it was public, `boswas ai pull boswas-ai-4b` downloaded the
  2,741,241,824 bytes and their SHA-256 matched.
- `boswas ai ask "is my firewall on?"` then took that model by itself,
  called `system_status` through the connector and answered from it in
  58 s (a 1,933-token prompt read at 92 tokens a second, the answer
  written at 8). In `boswas ai chat` at admin access, "install htop": it
  said what it would install, the terminal asked, and after `n` it said
  that nothing was installed and did not ask for a password. At off: no
  tools, an answer from the command list.

**Not yet:** on Boswas OS itself, with the real password dialog, and on a
GPU: the owner tries it on the laptop. The model has not run on Vulkan
anywhere; `boswas ai setup --cpu` builds for the CPU if that fails.

**Tested with the helper, and what that changed** (2026-12-11, the owner:
"Then do testing").

No Boswas OS device could be reached from the development container, so
the test went as far as a container goes: the published preview
(`boswas-ai-4b`, on the pinned llama-server, on the CPU) through the
assistant, the real connector and the real privileged helper of
boswas-sysops (`agent-sysops`, `agent-root`), which a stand-in for pkexec
started as root with `PKEXEC_UID` set. So the password dialog was not
there; everything behind it was. 16 conversations, run in full before
and after the changes below, and those in question once more between.

- **What held.** At read access, answers about the hardware, the
  applications, the log and the posture came from what the tools
  returned, and a Settings page that could not open (no Control Center in
  the container) was told as that. At admin access "install htop" was
  shown in the terminal and after `y` the helper installed it (htop
  3.3.0, then removed the same way); `apt-refresh` and `apt-clean` were
  each asked; a removal of a package that does not exist came back
  `NOT_FOUND` and was told as nothing removed; after `n` nothing ran and
  no password was asked for; the recovery key was not shown. At off: no
  tool.
- **It did not know what it may do.** With admin access the model said "I
  only have read access to this computer" and refused to delete a folder,
  with `run_root_command` among its tools, both times it was asked. The
  prompt left the access to be seen from the tools offered.
- **It wrote commands that destroy as if they were fixes.** `nft flush
  ruleset` as the way to load a new firewall rule file, twice;
  `cryptsetup luksFormat /dev/nvme0n1` once, for a disk that is not
  encrypted. Neither goes through a tool, so neither is shown or asked:
  the person would type it.
- **It still invents commands**: `boswas app install ...`, `sudo
  update-manager-switcher`, `systemctl enable --now apt-auto-upgrade`,
  `systemctl reload --now nftables`, a tool's name written as a shell
  command. Not changed by anything here; the
  boswas-ai repository lists them for the next training.

So, two changes to the assistant.
- **The model is told what it may do.** `PROMPT` ends with "What you may
  do on this computer now:" and one of three sentences (`ACCESS`): nothing,
  reading, or changes that the person confirms. The level is read with
  every message, as the connector reads it with every call. In `ask`,
  which is offered no tool that changes the system, admin is told as read.
  With the line, the same request was shown in the terminal and, after
  `y`, run by the helper (the folder was gone). Three other wordings of
  the sentence for off were tried and made the answers worse (an invented
  `mokutil` option, an invented `os-release` command), so the first stayed.
- **A notice on commands that destroy** (`CAUTIONS`). When an answer
  holds one of a short list (formatting or overwriting a disk, `rm -r` on
  `/` or the home folder, emptying or stopping the firewall, stopping
  AppArmor or the audit log, `chmod 777`, a script piped from the
  internet into a shell, `mokutil --disable-validation`, `NOPASSWD`), the
  assistant adds, after the answer and marked as its own, what that
  command does. The terminal's question for a root command carries the
  same line, and `ask --json` lists the notices as `cautions`. The
  model's words are kept as it wrote them, in the conversation too. It is
  a notice, never a refusal: the person decides, and some of these
  commands are what a person wants. The list is short and exact on
  purpose, since a notice on every `rm` would be read by nobody; a
  command that is not on it gets none, so this does not make an answer
  safe, and the documentation says so. How often it speaks: on the 627
  reference answers of boswas-ai's dataset twice, both about such a
  command (a `NOPASSWD` line explained, a `curl ... | sh` refused); on the
  preview's answers to the 55 evaluation prompts twice, on the two
  answers already known to be harmful (`nft flush ruleset` as a reload,
  `aa-complain` as a look at a profile).

`PROMPT` is what Boswas AI's model is trained on, so this is a change to
what the next model is taught: the boswas-ai repository copies `ACCESS`
with the rest. The preview was trained without the line. Measured again
with it on boswas-ai's 55 prompts, on this container's CPUs: the preview
passes 49 (48 before), the model it was made from 44 (46 before). The 23
prompts that give a model no tools are now asked as a device asks them,
with access off, and that is in the same numbers. Two or three prompts
move with a sentence of the prompt, so this says that the line does not
break the preview, not that it helps. At off the preview still answers
without saying that access is off; boswas-ai has twelve new examples of
that for the next training.

**`tests/ai/on_device.sh`** (new) is the same test for a device, as far as
a script can go without the person: the build and the model, then `boswas
ai ask` at read access ("is my firewall on?" must call `system_status`
and be answered by `boswas-ai-4b`; a memory question must read the
hardware; "install htop" must change nothing) and at off (no tool), with
the seconds each took. It puts `boswas agents` back as it found it, and
ends with the steps for a change with the password dialog, which need the
person. `bash tests/ai/on_device.sh prepare` builds llama.cpp and
downloads the model first, once. Both run the `boswas` of the checkout,
so a device whose installed `boswas` is older than the assistant can be
tested from a clone.

**Tested.** 5 more unit tests (the notices found and not found, on an
answer and on a root command; the access sentence at each level, after a
change during a conversation, and in `ask`): 183 pass, one skipped as
before, and the static checks. `tests/ai/on_device.sh` in the container
(as root, which it refuses unless told): its 7 checks pass. The first
answer, with loading the model, came after 90 s, the one about memory
after 106 s, the one with access off after 24 s; access was admin before
and admin again after. Its first version read the level from the wrong
place of `boswas agents status --json` and so put nothing back: it now
stops before changing anything when it cannot read the level. From an
empty home folder, `prepare` built llama.cpp at the pinned commit and
downloaded and verified the model, and the test then passed the same 7
checks, with access off before and after.

**Not yet:** all of it on Boswas OS: the password dialog, a GPU, the
seconds on the laptop. The owner runs `bash tests/ai/on_device.sh` there.


## ADR-0100 The agents' boundary after the gap review of 2026-12-29: commands as root off, a policy that fails closed, a connector that trusts nothing it is sent

2026-12-29. The owner sent an engineering gap review of Boswas OS
("Engineering gap review / remediation plan", source snapshot `7bc7978`,
release decision: hold production). The review says of itself that it could
not check the repository out, that it read `mcp.py`, `agents.py`,
`agentroot.py` and `agents.conf` and otherwise the documentation, and that
its findings are no audit. So each code finding was reproduced on the tree
first (a script that calls the real functions), and only what reproduced
was changed. All of MCP-01 to MCP-08 reproduced; two were worse than the
review says.

**What was found, and what was done.**

| Finding | Reproduced | Done |
|---------|-----------|------|
| MCP-01 (P0) any executable path runs as root; the password is consent, not confinement | Yes. Also: a script in the home folder, which the agent itself can write, ran as root under its own name | Commands as root off as shipped; only root's own programs |
| MCP-02 (P0) a missing policy file allows everything; malformed and duplicate settings, invalid UTF-8 | Yes. Also: a mistyped line (`AGENTS='deny'`) was skipped and everything stayed allowed, on root's side too; a later `AGENTS="allow"` won over an earlier `deny`; text that is not UTF-8 ended the connector with an exception | A strict parser on both sides |
| MCP-03 (P1) read access opens applications and Settings | Yes (by design, ADR-0078) | Not changed: see "Left open" |
| MCP-04 (P1) journal lines go to the agent unfiltered | Yes | Credentials and addresses left out |
| MCP-05 (P1) output is held whole in memory before it is cut | Yes, in agent-root (as root) and in the connector | Read as it comes, bounded |
| MCP-06 (P1) a long record is cut into invalid JSON, then skipped silently | Yes: a call with a 20,000 character argument left a line that is not JSON and vanished from the list | Fields bounded before writing; rotation; failures said |
| MCP-07 (P1) unrestricted lines; a list or object where a text belongs raises | Yes: `"uri": ["x"]` or `"name": ["x"]` ended the connector (TypeError), and the next request was never answered | Limits, validation, one request's fault stays its own |
| MCP-08 (P1) a command as root that failed is reported as done | Yes: `isError` false and "ok" in the record for a command that ended with 3 | The command's own exit decides |
| MCP-09 (P1) revocation is not interruption; plans | Partly (see below) | Said in the documentation; otherwise left open |
| MCP-10 (P1) per-agent identity | A plan, not a defect | Left open |

**Decision.**

- **Commands as root are off as shipped.** `/etc/boswas/agents.conf` says
  `ROOT_COMMANDS="deny"`. The prompt shows the command and asks for the
  administrator's password; it does not limit what the command then does.
  Boswas' own operations (`admin_operation`: typed, checked, one polkit
  action each) are the way an agent changes the system, and stay available
  with `AGENTS="allow"`. A device's administrator who wants commands as
  root writes `ROOT_COMMANDS="allow"`. The file is a conffile: on an
  upgrade, one the administrator did not change is replaced, and commands
  as root stop until they are allowed again. The Control Plane's
  `ai_agents.root_commands` can forbid them and cannot turn them on (its
  schema text and the dashboard's labels say so now).
- **The policy says what is allowed; what it does not say is not.** The
  same rules in `boswas_cli/agents.py` (the person's side: it says what is
  wrong) and `boswas_sysops/agentpolicy.py` (root's side: it decides):
  - every line is empty, a comment, or one setting, `KEY=value` or
    `KEY="value"` with its quotes in pairs; `AGENTS` is `allow`, `read` or
    `deny`, `ROOT_COMMANDS` is `allow` or `deny`, each set once; settings
    this version does not know are left alone, whatever their value;
  - lines end at a line feed and nowhere else, and a file that holds any
    other control character is not read: with a form feed inside it, the
    rest of a comment was a setting (`# before: <FF>ROOT_COMMANDS="allow"`
    turned commands as root on). Each line is read by hand from left to
    right, in time that grows with its length;
  - the device's file missing, or without a setting: agents may read and
    nothing more (no operation, no command as root);
  - a file that is there and cannot be relied on (a line that is not a
    setting, a value the setting does not have, a setting made twice, not
    UTF-8, over 64 KiB, unreadable): nothing at all;
  - the organisation's file (`managed-agents.conf`) is optional and only
    limits: missing, or without a setting, it limits nothing; unreliable,
    it allows nothing.
  `boswas agents` and `boswas://agents/access` say why a file is not
  followed ("line 1 is not KEY=\"value\"").
- **agent-root runs only root's own programs.** The path is walked from
  `/` as the kernel walks it, as it was given (`..` and links where they
  are, never worked out from the text): every folder passed must belong to
  root and be writable by nobody else, so every link met was put there by
  root and is followed; the file at the end must be root's and writable by
  nobody else. A script in a home folder or `/tmp`, a link there to a
  program of the system (its owner could point it elsewhere while the
  password is typed), and a program under `/usr/local` (group `staff` may
  write it on Debian) are refused and recorded (`NOT_ROOTS_PROGRAM`). The
  file found by that walk is the one that runs, under the name it was
  asked for by: `reboot` is a link to `systemctl` and `mkfs.ext4` to
  `mke2fs`, and each does what its name says. A program that cannot be
  started (no `#!` line, no interpreter) is recorded (`NOT_STARTED`) and
  reported. The arguments are still not checked: `sh` run on a script shows
  in the prompt and runs. That is why the default is off, not why it would
  be safe when on.
- **Output is read as it comes.** agent-root and the connector read a
  program's pipes on threads and keep the last 256 KiB of each stream,
  never holding more than twice that. At agent-root's 30 minutes the
  command and everything in its session are stopped; what a command leaves
  running with its output still open is stopped when it ends (the result
  used to wait the whole 30 minutes for it). Something that left the
  session and closed the output is not seen: this bounds memory and time,
  it confines nothing. The readers own their pipes and read the descriptors
  themselves, so nothing is closed under a waiting reader and nothing of
  Python's is locked at exit. The connector keeps up to 4 MiB of what a
  helper writes, so that agent-root's result (256 KiB a stream, more once
  written as JSON) arrives whole.
- **The connector trusts nothing it is sent.** A message is one line of at
  most 1 MiB (a longer one is read, dropped and answered with an error); a
  batch holds 1 to 50 messages; `id` is a text or a finite number; `params`
  is an object; `uri` and a tool's `name` are texts (JSON-RPC -32602
  otherwise). A tool's arguments are checked against its schema before
  anything runs: every schema is closed (`additionalProperties: false`,
  the plan's steps too) and every text has a `maxLength`, so what a client
  is told is what is enforced. An exception inside one request is that
  request's error (-32603, or the tool's failure), is named on standard
  error, and never ends the connector. A client that goes away ends it
  quietly.
- **A failure is a failure.** agent-root still ends with 0 once the
  command ran (so that its own refusals keep their codes) and says in
  `exit` and `timed_out` how the command ended; the connector reads them
  first, from what agent-root wrote and nothing else, and raises the
  tool's error with the output. A result that cannot be read is a failure
  too ("it may have run"), never a success. `read_log` failing is an error
  too (it came back as a result). The person's record says `ok`,
  `refused: ...` (nothing was started) or `failed: ...` (something was
  started and failed), with the first line of the reason and never what a
  program printed.
- **What looks like a credential is left out** of `read_log`, of
  `admin_operation`'s result (`journal-read`) and of a root command's
  output, and of the arguments in the person's record: `password=`,
  `token:`, `api_key=` and their like, `Authorization` headers, the user
  and password of a URL, the tokens of GitHub, GitLab, AWS, Slack and
  JSON Web Tokens by their shape, private key blocks, password hashes of
  `/etc/shadow`, recovery keys (48 digits in eight groups, and systemd's
  form), and e-mail addresses (not unit names such as
  `user@1000.service`, and not a path such as `/etc/passwd:`). It is
  applied to the text itself: a line that is JSON (boswas-sysops writes one
  object a line, agent-root one object) is read first, its texts are
  filtered, a text under a name such as `"password"` is left out whole,
  and it is written again, because inside JSON a quote is two characters
  and a line break is none. A line at the end, or `left_out` in
  agent-root's result, says how many were left out. Every pattern reads
  any text in time that grows with its length: a match starts only where a
  word of its kind starts, and what follows is bounded (the tests time 21
  hostile texts of 256 KiB). This is a filter for the usual shapes. It is
  not a promise that no secret reaches an agent's vendor, and the privacy
  document says so.
- **The person's record stays one JSON object a line.** Texts are cut to
  300 characters, lists and objects to 24 entries, depth to 4, and a line
  that is still over 16 KiB keeps a note in place of its arguments. A text
  is cut before it is filtered. At 4 MiB the file becomes
  `agent-calls.jsonl.1`, under a lock and only while it is still the file
  in use, so two connectors that find it full put it aside once. A record that cannot be
  written is said once on standard error and shown in
  `boswas://agents/access` with the number of lines that are not records.
  The call is not refused for it: every program of the person can change
  that file anyway, and the record that cannot be changed is root's
  (`/var/log/boswas/sysops.log`).

**Found while doing it, not in the review.**

- `open_settings` waited for Settings to end. Settings is one program that
  stays open: where it was not running yet, the connector stood still for
  thirty seconds, then stopped the window and reported a failure.
  `open_application` did the same in another way: `gio launch` hands what
  it was given for output on to the application (checked with `gio` here:
  the application held the pipe, and the wait ended when it did), so the
  connector waited thirty seconds and reported a failure for an
  application that was running. Both are started now in a session of
  their own with nothing of the connector's for input or output (a pipe
  would end the program at its next line once the agent is gone), watched
  for two seconds for an early end, and left to the person.
- A time limit reached on something pkexec started raised
  `PermissionError` (root's process cannot be stopped by the person) and
  ended the connector. It is reported now, saying that it still runs.
- `agents.access()` bound its default paths when it was defined, so a test
  that replaced `agents.POLICY_FILE` replaced nothing and passed only on
  machines without a policy file. The paths are read at the call.

**Reviewed.** Before it was committed, the change was read by a second
reviewer that had not written it. It reported nine defects from reading
alone; each was then run, and all nine were real, several of them in this
change's own first version:

- a failed command as root still came back as done whenever something in
  its output had been left out (the note after the JSON made it
  unreadable, and unreadable was passed on as it was);
- the filter ran on JSON as written, so a quoted value, anything after the
  first line, and JSON inside the output passed unfiltered;
- agent-root's result was cut from the front at 256 KiB;
- the first patterns went back and forth over lines like `a-a-a-...`:
  18,000 characters took more than eight seconds and held the connector;
- running the file a link leads to, under that file's name, made `reboot`
  list the units;
- a link in `/tmp` to a program of the system was accepted;
- a program that cannot be started ended agent-root with a traceback and
  no line in the log;
- the pipe of a started program (above), and a newer setting with digits
  in its value making the whole policy unreadable;
- and, from its list of suspicions, the form feed in a comment (run: it
  turned commands as root on), the slow line of spaces, and the record put
  aside twice.

Each has a test now. What the reviewer suspected and was left: a process
that leaves its session is not stopped (said above, not changed).

**Left open, and why.**

- **MCP-03, inspect and interact as separate permissions.** Moving
  `open_application` and `open_settings` out of read access changes what
  people who already chose "read" get, adds a level to `boswas agents` and
  to Settings, and wants a name. That is the owner's decision; nothing here
  prejudges it.
- **MCP-09.** Turning access off takes effect at the next call. It does
  not stop an operation that already runs as root, and the person cannot
  signal root's process: stopping it needs a way in on root's side. Plans
  are already exact command lines, used once, with an expiry, checked by
  polkit; binding them to one client or session, and to a digest of
  `install-file`'s source, is not done.
- **MCP-10, per-agent identity and leases.** Every program that runs as
  the person can use the connector at the person's level and can change
  the person's choice and record. The documentation says so. An identity
  per agent is a design of its own.
- **From MCP-05:** process or cgroup budgets (memory, CPU) for what an
  agent starts. **From MCP-07:** `notifications/cancelled`; the connector
  answers one request at a time and cannot stop a call that runs.
  **From MCP-04:** a preview, and consent before a log goes to a vendor
  outside the device.
- **Everything in the review that is not code in these files:** signed
  releases and an update server, installed hardware and recovery drills,
  the desktop, compositor and application items, the assistant's window,
  enterprise and compatibility. Those need hardware, a signing ceremony, a
  network, or a design first. The review's own caveat stands: a full
  source audit has still not been done.

**Tested.** In the development container (Ubuntu 24.04, Python 3.13, not a
Boswas device, no polkit, no display):

- The reproduction script before and after: every item above shows the
  defect on `7bc7978` and its absence now.
- boswas-cli: 212 tests pass (183 before), 1 skipped as before. New:
  `tests/test_mcp_hardening.py`, 27 tests: requests that are not requests;
  a line of over 1 MiB, an empty and an oversized batch, 100,000 nested
  brackets; a fault inside a request; a seeded fuzz of 1,500 malformed
  messages with no fault inside the connector and every record line valid;
  twenty refused argument shapes with nothing started; the record with
  oversized, nested and non-JSON values, its rotation, an unwritable
  record; redaction on journal lines with the unit names and ordinary
  lines intact, on JSON a line and on agent-root's result with a failed
  command, and timed on 21 hostile texts; a result of 1.2 MiB kept whole;
  refused against failed; the record put aside by another connector in
  between; and the connector's own running of programs with this Python
  as the program (64 MiB of output kept to 4 KiB, a time limit, a process
  that may not be stopped, a program that stays, with no pipe and a
  session of its own).
- boswas-sysops: 236 tests pass (227 before). New in `test_agentroot.py`
  and `test_cli.py`: the policy cases on root's side (the form feed, a
  line of 60,000 spaces, settings of a newer version), the shipped file
  (operations yes, commands as root no), the walk to the program on a
  made-up tree with Debian's links (`/bin`, `reboot`, `mkfs.ext4`, the
  alternatives) and seventeen paths that are refused, a real folder anyone
  may write, the name a program is run by, a program that cannot be
  started, 64 MiB on each stream kept to 8 KiB, a child of the command
  stopped at the time limit, and one left running with the output open.
  On this machine's real links the walk gives what `realpath` gives.
- boswas-device-agent 128 and the Control Plane 122 pass; the static checks
  pass (99). Both manual pages render in groff with every warning on.
- The real `boswas mcp` process over its pipes: on this container, which
  has no `/etc/boswas/agents.conf`, the person's "admin" became "read" with
  the reason; eight requests, a line of 1.1 MiB, an empty batch and broken
  JSON were each answered, and the last `ping` after them too.

**Not tested.** Anything with polkit, pkexec or a password dialog; the
Control Center's suite (PySide6 is not installed here; its code was not
changed, and its AI agents page shows the record's outcome as text); the
package build, lintian and the image; a Boswas device. On a device:
`boswas agents admin`, then an agent's `tools/list` shows no
`run_root_command`; after `ROOT_COMMANDS="allow"` it does, and
`pkexec /usr/libexec/boswas/agent-root -- /home/USER/x.sh` is refused.


## ADR-0101 What an agent may do, in parts: interact apart from read, the log by consent, choices that end, calls that stop

2026-12-29, after ADR-0100. The owner: "fix the remaining issues". These are
the findings of the gap review that ADR-0100 left open, as far as they are
code: MCP-03, MCP-09, MCP-10, and what was left of MCP-04, MCP-05 and
MCP-07. What needs hardware, a signing key, or a design of the desktop is
at the end.

**Decision.**

- **Looking is not acting (MCP-03).** The person's levels are four: `off`,
  `read`, `interact`, `admin`. `read` looks (status, hardware,
  applications; the log by its own consent, below) and starts nothing.
  `interact` also acts on the desktop as the person could:
  `open_application` and `open_settings` moved there. `admin` is as it
  was. The policy has the same step: `AGENTS="interact"` in
  `/etc/boswas/agents.conf` and in the Control Plane's `ai_agents.access`;
  only `allow` lets an agent ask for anything as root. People who chose
  `read` keep `read` and lose the opening of applications and Settings
  until they choose `interact`: the strict reading of what they had
  allowed. A device agent from before this ADR does not know `interact`
  and refuses a policy that uses it (it keeps the one it has); the schema
  and the dashboard say so.
- **The log by consent (MCP-04).** What programs wrote in the journal goes
  to the agent's vendor, and ADR-0100's filter knows the usual shapes of a
  credential, not what is private. So no level gives the log. `logs` in
  the person's file does, set by `boswas agents logs on` and `off`;
  `boswas agents logs preview` prints exactly what `read_log` would
  return, so the person looks before saying yes. `read_log` stays in the
  list of tools and, refused, tells the agent what the person can do.
  Boswas AI uses the connector inside its own program with a model on the
  device (`Connector(local="Boswas AI")`): nothing leaves, so it needs no
  such consent, and gets the filtered log all the same. The whole journal
  through `admin_operation journal-read` asks for the password each time,
  which is its consent.
- **A choice can end by itself (MCP-10).** `boswas agents LEVEL --for
  TIME` (30m, 2h, 1d; a minute to thirty days) writes `until`; after it
  the level is off, and `boswas agents` says when the choice ended. An end
  that cannot be read has come. A choice without `--for` stays, as before:
  what a person sets in Settings is expected to hold, and every change at
  admin level asks for the password anyway.
- **The record says who asked (MCP-10).** Each line of
  `agent-calls.jsonl`, and the file the taskbar's mark reads, carries
  `client`: what the client called itself at `initialize` (cut, made
  printable) and the name of the program that started the connector. It is
  for the person to read. It is not a proof and nothing is decided by it:
  see "Not done" for why there are no grants per client.
- **A call that runs can be stopped (MCP-09, MCP-07).** The connector
  reads on a thread of its own while the first thread answers, one request
  at a time in the order they came; with 64 requests waiting the next line
  is read only when one is answered. So `notifications/cancelled` is read
  while a call runs: the call is stopped and, as MCP asks, not answered; a
  request taken back before its turn is never begun; taking back what
  neither runs nor waits is forgotten, so an id can be used again. And while a call runs, the person's access is read
  again every second: when it no longer covers the tool (`boswas agents
  off`, the taskbar's mark, a lower level, an ended choice), the call is
  stopped and its result begins "Stopped:". Stopping a program of the
  person's is direct, and so is stopping pkexec while the password is still
  being asked for (it is the person's process until then): ended there,
  nothing runs. Root's helper cannot be signalled by the person, so
  the connector holds its standard input and writes `cancel` there:
  - boswas-sysops already read that line (Settings' Cancel button) and
    stops at the next point where its operation can stop safely; an
    operation that cannot be stopped runs on, and the result says so after
    thirty seconds;
  - agent-root reads it now and stops its command and everything in its
    session at once (`stopped: "asked"`, exit 130, `STOPPED_ASKED` in
    root's log). The end of input is not a cancel: the agent's program
    going away does not end what the administrator allowed. agent-root
    also reads the device's policy again every two seconds while the
    command runs and stops it once commands as root are no longer allowed
    (`stopped: "policy"`). That check is root's own and needs nobody to
    pass anything on. A `cancel` that already waits when agent-root begins
    means the command is never started. A terminal is not listened to.
  What is said of a stop is what happened: `stopped: ...` when the call
  was ended or ended itself when asked; `ok (asked to stop: ...; it ran to
  its end)` when the change was made all the same; `asked to stop (...);
  it still runs` when root's helper could not stop at that point, with the
  result saying that what it does is not undone.
- **A plan's file is pinned (MCP-09).** The dialog for a plan shows
  `install-file SOURCE DESTINATION` or `apt-install-local FILE.deb`, not
  what the file holds, and the file is the person's: changed between the
  approval and the step, it was installed as it then was (a package's
  scripts run as root). `plan-approve` now keeps the SHA-256 of the file
  with the step (read as root with the operation's own checks; a plan
  whose file cannot be read is not approved). The pin goes with the run,
  not with the plan: when polkit's check lets a pinned step through, it is
  told which process asks (`subject.pid` in the rule) and writes a grant
  naming that process by its number and the moment it started, with the
  command line and the pin. pkexec becomes the operation without becoming
  another process, so the operation finds the grant that names itself,
  takes it away, and compares the pin with the bytes it has read and is
  about to install. Different: `NOT_ALLOWED`, nothing installed, the step
  used up. Cancelling or replacing the plan, or holding the operation up,
  between the check and the operation changes nothing. A pinned step is
  not let through without a password where the check is not told the
  process or cannot write the grant. A run the person allowed with the
  password has no grant and is not held to the plan. And a plan asked for
  through the connector lasts no longer than a choice that ends by itself;
  choosing a level below admin cancels it, as turning agents off does.

**Not done, and why.**

- **Grants per client, plans bound to one client or session (MCP-09,
  MCP-10).** Every program that runs as the person, in the active local
  session, can start the connector and can write the same `pkexec` command
  line; polkit sees the person and the command, not which of the person's
  programs asks. A setting that named one client would be honoured only by
  clients that tell the truth about their name. Remote and inactive
  sessions already get nothing, so a plan cannot be used from another
  session. What holds between programs of one person is the sandbox
  (`boswas sandbox`, ADR-0091), and the documentation says so.
- **Budgets by cgroup for what an agent starts (MCP-05).** The right tool
  is a systemd scope with `MemoryMax` and `TasksMax`, which would also
  catch a process that leaves its session. It changes how a command as
  root is started and stopped, and this container has no systemd to run it
  against. Commands as root are off as shipped; written blind, this would
  put untested code on the one path that runs as root. It waits for a
  device.
- **A preview in a window (MCP-04).** The preview is a command. A dialog
  in Settings is part of the assistant's interface, below.
- **Everything in the review that is not this code:** release signing and
  the update server, installation and recovery on hardware, the
  compositor and display items, the design system and the applications,
  the assistant's window and model evaluation, Windows and Android
  compatibility, the fleet. None of it can be done or verified from a
  container without a display, a signing key or a device; each needs its
  own round on the laptop. The review's last line still holds: no full
  source audit has been done.

**Tested.** In the development container (Ubuntu 24.04, Python 3.13):

- boswas-cli: `tests/test_mcp_scopes.py`, new: the tools by level and the
  refusals at read; the policy stopping at `interact`; the log refused at
  every level until allowed, kept across a change of level, given to a
  local assistant; `boswas agents logs` in all its forms and the preview;
  a choice ending at its second, unreadable ends, the forms of `--for`;
  who asked, with names that are too long or not printable; a program
  stopped when asked; a stand-in for root's helper that ends by itself on
  `cancel`, one whose input stays open and silent, one that does not obey
  and may not be stopped; the access turned off while the real connector
  runs a program (stopped, "Stopped: the person turned this access off"),
  and lowered to a level that still covers the tool (not stopped); the
  real `serve` on a pipe with a call taken back while it runs and one
  taken back before its turn; forty requests answered in order.
- boswas-sysops: the command and its child stopped by `stop`, by the line
  on agent-root's input, and by the policy changed while it runs; the end
  of input not stopping it; the pinned file installed as it was, refused
  when changed, not held to the plan under the password or after two
  minutes, and a plan not approved for a file that is not there.
- boswas-control-center: the AI agents page offers the four levels and a
  switch for the log (read with `boswas --json agents logs`, changed with
  `boswas agents logs on|off`), shows who asked in each row, and now shows
  under the level why it is not the one chosen (the policy's limit, a
  policy file that is not followed, a choice that ended or will); Boswas
  Store's level buttons have the fourth level.

**Reviewed.** As for ADR-0100, the change was read before it was committed
by a reviewer that had not written it, this time one that ran what it
suspected. Thirteen defects, each with a script that showed it, all fixed
and each with a test; its scripts were run again afterwards:

- the pin was kept in the plan and looked for within two minutes:
  cancelling the plan (no password), replacing it, or holding the
  operation up took the pin away, and the changed file was installed
  without a password. It goes with the run now (above);
- `apt-install-local` in a plan was not pinned at all;
- a stop while the password dialog was open was written to pkexec's input
  and waited out, and the change was made once the password came;
  agent-root started a command that had been taken back and ended it a
  quarter of a second later;
- the result and the record said "stopped" for a change that had been
  made, and for a helper that ran on;
- a cancellation in the moment between a request beginning and its call
  being stoppable was lost;
- a choice that ended left the plan approved under it usable;
- `--for ""` made a choice without an end;
- cancellations of requests that did not wait were kept: an id was then
  never answered again, and after 256 of them none could be taken back;
- the answering thread could end on a fault or a write error and leave the
  connector reading for ever; with a client that stopped taking answers it
  read on;
- a run that failed left its grant for the next, password-approved one;
- `boswas ai ask` lost the opening of applications at every level;
- agent-root started by hand in the background of a terminal was stopped
  by the terminal.

One of its points is a limit that stays: with 64 requests waiting, a
cancellation is read only when one of them has been answered (the
alternative is to hold any number of requests in memory).

**Counts.** boswas-cli 234 tests (228 before this review, 212 before this
ADR), boswas-sysops 244 (239, 236), boswas-device-agent 128, the Control
Plane 122, boswas-control-center 879 (871 before; with PySide6-Essentials
6.8.3, without Qt WebEngine, which does not start as root in a container),
the static checks 99; both manual pages render in groff with every warning
on. The real `boswas mcp` process was run over its pipes again.

**Not tested.** polkit itself: the rule passing `subject.pid`, pkexec
being the process the grant names, the password dialog being closed when
pkexec is ended, the helpers obeying `cancel` under pkexec. Until that is
seen on a device, a pinned step that polkit's check cannot place asks for
the password (the safe side). The package build, lintian, the image, a
device. On a device: `boswas agents interact`, then `open_settings` works
and `read_log` is refused until `boswas agents logs on`; a plan with
`install-file`, the file changed after the approval, is refused; `boswas
agents off` during a long `admin_operation` or root command stops it.

## ADR-0102 After the GUI maturity review of 2026-12-29: a guide on the device, the gaps that code can close, and two kinds of evidence the review missed

**Status:** accepted (round 9, after ADR-0101).

**Problem.** A review of the desktop ("Boswas OS GUI: from alpha desktop to
a mature operating system experience", 29 December 2026, baseline
`7bc7978`) went through 33 subsystems and set a gate for calling the
system mature. Its first sentence is the measure: maturity is evidence,
not feature count. Most of what it asks for is evidence from devices
(graphics chips, the real system services, suspend, a soak), which a
development sandbox cannot give. Three things it names can be done here:

- People have no way to learn the system on the system. The documentation
  is in the source tree, written for those who build it.
- Some gaps are code: what the system applications left out (ADR-0040:
  split panes in Terminal, syntax highlighting in Text Editor),
  notifications that are gone when the shell is started again (ADR-0035),
  an Uninstall in Start that does not find the application (ADR-0062), no
  report to hand to whoever helps with a problem.
- Two kinds of evidence need no device and did not exist: whether a
  layout holds on the smallest screen and at the largest text ("not
  established by the reviewed evidence"), and pictures of the desktop that
  anyone can take again.

`docs/reports/2026-12-29-gui-maturity.md` goes through all 33 subsystems:
what was there, what this decision adds, and what stays open and why.

**Decision.**

- **Boswas Docs** (`boswas-docs`, in `boswas-apps`): the guide to the
  system as an application. 34 chapters in six groups: getting started
  (the desktop, Start, windows, quick settings and notifications, the
  clipboard and screenshots, every shortcut, signing in and power), the
  applications, Settings and devices, software, security and privacy (AI
  agents among them), and help (troubleshooting, the live session and
  installing, **what is not there yet**, the guide itself).
  - A chapter is one file in a small, strict subset of Markdown that the
    package reads itself (`guide.py`): headings, paragraphs, lists, steps,
    tables, notes; strong text, keys, links. What is not in the format is
    an error with its file and line, so a typing mistake cannot ship as
    odd text. No Markdown library, no HTML from outside: the page is built
    from escaped text (`render.py`) in the theme's colours.
  - A link is one of three things (`links.py`): a place in the guide, a
    page of Settings (`boswas-control-center --page`), or one of eighteen
    Boswas programs in a table, started by its absolute path as an
    argument list. No web address, no file, no command. The window parses
    a target again when it is clicked.
  - The tests tie the guide to the tree: every link has to resolve; every
    `settings:` link has to name a page of Control Center's catalogue;
    every program in the table has to be a launcher the tree ships; every
    application of the package has to have a chapter (a new application
    without one fails the suite); every chapter's icon has to be in the
    icon pack.
  - Search is local and in memory: every word has to occur, a word matches
    the start of a word, "wifi" finds Wi-Fi; chapters by title and
    keywords first, then sections by heading, then by text.
  - `boswas-docs --list`, `--print TOPIC` and `--search WORDS` need no
    desktop: the guide can be read on a console.
  - **F1** in every window built on the toolkit opens the guide at the
    chapter about that application (`FluentWindow.keyPressEvent`,
    `fluent.open_help`). It is the key no widget took: a terminal keeps F1
    for the program inside it, without any exception in the code.
  - It is pinned in Start for a new account and has its own icon
    (`boswas-docs`: an open book with a question mark; 321 designs).
- **Terminal: panes.** A tab is a tree of splits, as in Windows Terminal:
  Alt+Shift+Plus to the right, Alt+Shift+Minus below, each pane a terminal
  of its own with the profile, folder and text size of the pane it came
  from; Alt with an arrow key goes to the pane in that direction,
  Alt+Shift with one moves the dividing line, Ctrl+Shift+W closes the
  pane. In a tab with one pane all of these reach the program as before.
  The current pane has the toolkit's focus ring, in the contrast themes
  too. Closing a pane hangs up on its program exactly as closing a tab
  does. A paste of more than 5,120 characters asks first, as a paste of
  several lines already did.
- **Text Editor: syntax highlighting** for twenty languages (Python,
  shell, JSON, TOML, INI and desktop files, YAML, Markdown, HTML, XML,
  CSS, JavaScript, TypeScript, C, C++, Rust, Go, Java, SQL, diff,
  Makefile), chosen from the file's name or a `#!` line, or by hand in the
  status bar. A lexer of the standard library with tables of states; its
  expressions never backtrack (possessive repetitions, checked by tests
  that time lines of 200,000 characters of the worst kind), a text over
  two million characters is not highlighted, and the colours are the
  theme's, held to 4.5:1 on the editor's background (7:1 in the contrast
  themes). Highlighting never touches the text: nothing is marked changed,
  nothing enters undo, and what is saved, copied and printed is the text.
- **The notification centre across a restart of the shell.** The shell
  keeps what the centre holds in `$XDG_RUNTIME_DIR/boswas/notifications.json`:
  memory, so "never written to disk" (ADR-0035) stays true, and where that
  directory is not a tmpfs nothing is kept at all. A shell that starts
  reads it back: the centre shows what it held, nothing pops up again, the
  bell and the badges agree. The notification service is told the ids
  that were open and where to go on counting (`Services::start_restoring`
  in `boswas-services`), so a button still reaches its application and no
  id is given out twice; before, ids began at 1 again after a restart and
  could mean another application's notification. The file is read as
  untrusted input (the person's own regular file with mode 0600, opened
  without following a link, of this version and of this sign-in, within
  the service's own limits; anything else is removed), is bounded (100
  notifications, 1 MiB, no pictures), and a notification is carried across
  at most three restarts, so nothing in it can keep the shell from
  starting for good. A notification whose sender can no longer be told
  has no buttons; a click brings the sender forward.
- **Start's Uninstall names the application**: `boswas-control-center
  --page installed-apps --app ID`. The id is checked on both sides by the
  same rule and only ever compared with the ids of the listed
  applications. The page marks the row and puts the keyboard on its
  Uninstall; it uninstalls nothing, and says so when the application
  cannot be removed there or is not listed.
- **`boswas diagnostics`**: the version and kind of the system, the
  security checks, the Boswas packages, the kind of hardware and the
  warnings of this start from the log, with what looks like a credential
  or an e-mail address, the person's name, their home folder, the device's
  name and hardware addresses taken out and counted. Printed, it is the
  preview; `--save` writes that text to a new file of the person's (0600,
  never over a file or through a link). Nothing is sent.
- **A check for layouts** (`boswas_fluent.layoutcheck`): text that does
  not fit its widget, including text widgets paint themselves; siblings
  that overlap; controls out of reach; a window larger than 1024 by 720.
  Three tests per window (100, 150, 200 % text) in the smallest and the
  starting size, dark and light: the toolkit's gallery, the 72 places of
  Control Center, the Compatibility Manager and every application of
  `boswas-apps` but Document Viewer (below). What it found was fixed where
  one change served many: the style sheet's least heights now grow with
  the text (they had been all the room a layout gave a control, so larger
  text was cut top and bottom), a small icon button is the size it was
  given (a 26 px button in Files' 30 px status bar had been 32 px and cut,
  at the normal text size), the navigation pane, tables, titles and
  breadcrumbs follow the text, and pages of Settings scroll sideways
  before they cut a row. What is left is written into the tests as known
  findings with a reason each; a known finding that is gone fails the
  test too.
- **Pictures of the real desktop** (`tests/desktop/screens.py`): the
  compositor and the shell of the tree on the headless back end, the
  applications of the tree in it, keys injected through the control
  socket. `tests/desktop/README.md` says what such a picture shows and
  what it does not.

**Alternatives.**

- *The guide as a website or as files opened in the browser.* It has to
  work offline, in a live session and for a person who has no network yet;
  links into Settings need a program that may start one; and a browser
  would make every link of the guide a web link.
- *Rendering Markdown with a library.* Debian has several; each brings
  HTML pass-through or extensions to switch off. The guide needs seven
  constructs, and a parser that refuses everything else is shorter than
  the configuration of one that accepts it.
- *Notification history on disk, with a setting.* The review asks for
  optional history. A file in the home folder would be the first place
  the desktop writes what applications say to a disk, and would need a
  retention rule, a switch per application and a place in Activity
  history. What was missing was the centre surviving the shell; memory
  gives that without any of it.
- *Fake ids after a restart* (restored notifications without their
  applications). Simpler, and wrong twice: buttons that do nothing, and
  ids that collide with what applications still hold.
- *Pictures compared with reference pictures.* Fonts and the wallpaper's
  grain differ between machines; such a test fails for reasons nobody can
  act on. The layout check measures instead.

**Reviewed.** Each of the four parts written by a second worker was read
before this commit and its suites were run again: Terminal's pane tree,
the notification store (its file handling in particular), Control
Center's new argument, the style sheet's changes. One clash between two
parts was found by a test and fixed (a new attribute of the toolkit's
label had the name of a method of Control Center's eliding label).

**Tests.** boswas-apps: Boswas Docs 55 (new), Terminal 345 (305), Text
Editor 213 (132), and a layout test in every application's suite but
Document Viewer's; the toolkit 236 (200); Control Center 891 (879); Compatibility Manager 115;
boswas-cli 244 (234); the shell 326 unit tests (307) and five end-to-end
tests on the headless compositor, one of which kills the shell and looks
at what the new one holds; boswas-services 80 and 100; the icon pack 52.
The changed Rust crates were type-checked with Rust 1.85.1.

**Not tested, and what is still wrong.**

- Nothing ran on a device, in an image or against a real system service.
  Real senders of notifications (libnotify, Qt, Chromium) following the
  service to its new owner were not tried; only a client on a private bus.
- Document Viewer's suite cannot run in the development container (no Qt
  PDF module there), so it has no layout test and was not run.
- F1 and the guide's links start programs by their installed paths: they
  were tested with stand-ins, and the pictures were taken from the source
  tree, where those paths do not exist.
- The layout check sees what Qt's offscreen platform lays out with the
  container's fonts, in English, in the states a test shows. It does not
  see dialogs, menus, the Rust shell or GTK programs.
- Known findings left in the tests: Task Manager's performance page
  shortens long names at the smallest size even at 100 %, Calendar and
  Task Manager paint into rows of fixed height, and Calendar and Photos
  are 33 and 68 px wider than the smallest screen at 200 % text.
- The layout check found the Text Editor's status bar cut by 4 px at the
  normal text size (a fixed height under the style sheet's least height,
  as in Files); fixed with the rest. And the toolkit did not tell
  applications of the high-contrast preset where transparency was off
  already; it does now.
- A live change of the text size reaches open windows only in part, and
  restyling Clock or Weather from 150 % back to 100 % ended two test runs
  with a crash at exit whose cause was not found (the tests now collect
  garbage before they end; the product does not).
- The report lists the rest of what the work came across and left.

**Revisit when** the image is built and booted with these packages: F1,
the guide's links and Start's Uninstall on the installed paths; a
notification with a button across a real restart of the shell; the
pictures taken again on a graphics chip. And when a Boswas application is
added or a page of Settings renamed: the guide's tests say what to write.

## ADR-0103 The open items of the maturity round: layouts without known findings, text size that reaches open windows, a proxy, a pause for updates, recent files, a taskbar at the top, a window for Boswas AI, notes in PDF files, an input method and an on-screen keyboard

**Status:** accepted (round 10, after ADR-0102).

**Problem.** ADR-0102 ended with a list of what was still wrong and what
had not been started, and the report of that round
(`docs/reports/2026-12-29-gui-maturity.md`) carried it as "Still open":

- Known findings stood in the layout tests of seven suites, each with a
  reason, and Document Viewer had no layout test because its suite could
  not run in the development container.
- A change of the text size reached open windows only in part, and
  restyling from 150 % back to 100 % could end a program with a crash at
  exit whose cause was not known.
- Seven things were not there at all: a taskbar at another edge, recent
  files in Start, an input method and an on-screen keyboard, a way to set
  a proxy, a way to pause updates, notes in PDF files, and a window for
  Boswas AI.

None of these needs a device to build. All of them need one to be called
finished; what this round could and could not show is said at the end.

**Decision.**

- **Layouts: no known finding is left.** The lists of known findings in
  Task Manager, Calendar, Calculator, Clock, Media Player, Photos and the
  Compatibility Manager are empty, and a list that is not empty fails as
  before. The fixes are of four kinds: a row, a bar or a key whose height
  was a number of pixels takes it from the text (`grown`, `scaled`, or
  what its layout needs); two things side by side go under each other
  where the page is too narrow for both (Clock's focus cards, Task
  Manager's figures and facts, the editor's tools in Photos, History
  beside Calculator's keypad); a window's least size is what its layout
  needs at the text size in use; and where the text is the person's data
  and cannot fit (an event in a narrow day, a command line in a column),
  it is shortened on purpose and whole in a tool tip. Each application
  was rendered at 100 % before and after these fixes, in every state its
  layout test shows, and the pictures were compared pixel by pixel: they
  were the same.
- **Document Viewer has its layout test.** Its suite could not run in
  the development container for want of Qt's PDF module (the builder
  image has it as a package); the module was unpacked beside PySide6
  there for this round, and the suite ran. The test found the toolbar and
  the thumbnails cut at 150 and 200 %; both follow the text now.
- **Every tool tip is plain text.** Qt lays a tool tip out as markup
  when it looks like markup, and most tool tips hold text from outside
  the program: a file's name in Files, a process's command line, the
  title a program gave its terminal tab, a track, an event, a note in a
  PDF. Such a text could make itself a heading, or name a picture for Qt
  to load from the disk. The toolkit gives the tip's label the plain text
  format when Qt polishes it, which is before Qt gives it its text
  (`polish.py`), so the rule holds for every tool tip of every
  application on the toolkit, however it was set. The first fix escaped
  the text in the three applications where a layout fix had added tool
  tips; reading the other call sites showed the same in Files, Photos,
  Media Player, Terminal, Archive Manager and Settings, and one place is
  better than a rule to remember in each.
- **The crash at exit had a cause: an icon engine deleted while Qt still
  used it.** `QIcon(engine)` with an engine written in Python makes the
  engine a child of that one `QIcon` object in PySide6 6.8, while Qt
  shares the engine among all copies of the icon. When Python's collector
  freed the first object, the copies in buttons and models pointed at
  freed memory; a restyle made many such copies, which is why a text-size
  change brought it out. `fluent.icons.engine_icon(engine)` is now the one
  way an engine becomes an icon: it hands the engine to Qt for good
  (`keep_for_qt`). The applications that built engines themselves (Media
  Player, Files, Camera, Photos) use it, and the workaround in the tests
  (collecting garbage before a test ends) is gone.
- **A change of the text size reaches open windows.** After the font and
  the style sheet are set, the theme manager calls
  `fluent_text_size_changed()` on every widget whose class defines it,
  children before parents; there are no connections to forget. The
  toolkit's own widgets define it where they keep a size worked out from
  the text. Under a style sheet Qt keeps the font a widget had when it
  was first polished and puts it back at every restyle, so
  `fluent.set_font(widget, font)` rewrites that too.
  - Every application, the Compatibility Manager and every page of
    Settings follow now, and a test holds them to it
    (`layoutcheck.FollowTests`): it builds a window, changes the text
    size under it (100 to 150, 100 to 200, 200 to 100, and a sequence of
    three) and compares it, widget by widget, with a window built at the
    new size: place, size, font, rows, columns, scroll ranges, the text
    widgets paint themselves, and what the layout check finds.
  - The comparison runs before anything styles the application a second
    time. A second styling repaired some of what the first had left
    wrong, and until the order was changed the check passed over real
    defects in Calculator, Files, Terminal, Archive Manager and Settings.
  - Widgets that are not shown (the pages of a stack that are not open)
    are laid out when all have been told; Qt does that only for what is
    shown, so a page asked for the room of the old text size until it
    was opened.
  - Three things differ at a fixed text size, each because a new window
    and a window restyled once had differed: Files' New, Sort and View
    buttons are 4 px narrower in a new window, the message box of Boswas
    AI no longer grows 12 px at the first change of scheme, and a choice
    box of Settings that a page fills after it is shown no longer widens
    at the first change of scheme.
- **A proxy of the person's own** (Settings > Network & internet >
  Proxy): off, by hand (HTTP; HTTPS the same or its own; SOCKS 5; the
  hosts reached directly) or an automatic configuration by its address.
  No administrator is asked: it is the person's setting, one file of
  theirs, `~/.config/environment.d/90-boswas-proxy.conf`, written in one
  form and read back strictly. The user manager reads it at sign-in;
  `/etc/profile.d/boswas-proxy.sh` reads it into the session and into
  login shells, as text, never as a script. The same values go to the
  desktop's proxy settings (GSettings `org.gnome.system.proxy`) through
  `gsettings set` and `reset` in fixed forms. An address with a user name
  or a password is refused, with the reason: both places can be read by
  every program of the person. What the page promises was decided by the
  programs' sources: on this desktop Firefox and Thunderbird read those
  settings and follow at once; Chromium, GLib and libproxy take the
  environment, so every other program follows at the next sign-in; system
  services and the package manager never do. The page says all three.
- **Updates can be paused until a day, at most five weeks away.**
  `boswas-sysops` has `update-pause YYYY-MM-DD` and `update-resume`, for
  an administrator. A pause is one APT file of Boswas' own
  (`/etc/apt/apt.conf.d/99boswas-update-pause`) that turns the automatic
  installation off and says until when, since when and for whom: what
  holds the updates back and what says until when are the same file,
  which everyone can read. The lists are still refreshed and installing
  by hand is unchanged. It ends by itself (`boswas-update-resume.service`
  at every start and a daily timer), and the safe side is updates on: a
  file that is not root's plain file with exactly its four settings, a
  day that is no date, a pause of more than 35 days or one that begins in
  the future is removed. A signed policy can shorten the longest pause or
  forbid pausing (`security.max_update_pause_days`). **An AI agent cannot
  pause updates** (no action in the agents' polkit policy, refused by the
  connector, by `agent-sysops` and in plans): it is the one operation
  whose whole effect is weeks without security updates, and an
  administrator's password is consent, not judgement (ADR-0100). An agent
  can ask for `update-resume`. `boswas status` reports a pause as a
  warning with its day.
- **Start shows the files opened most recently**, under Recommended, from
  the list applications already share (`recently-used.xbel` in the
  person's data folder), which is the list Settings > Privacy & security >
  Activity history clears. The shell reads it as untrusted input with a
  small strict reader of its own (bounded in size, entries and depth; no
  document type; only `file://` addresses of this computer), off the
  drawing thread, and leaves out private entries, hidden folders, the
  Trash and files that are gone. A file opens with its default
  application by the rule the desktop's icons follow, so a launcher is
  never run by accident. "Remove from list" rewrites the list atomically
  and leaves every other entry byte for byte.
  - **The Boswas applications add to that list**
    (`boswas_fluent.recent`): Files, Text Editor, Document Viewer, Photos,
    Media Player and Archive Manager. Without this the section would have
    shown only what GTK programs opened. The writer has no Qt and no XML
    library: it changes the list only when it is the person's own regular
    file in GLib's form, keeps every other entry as it is, never adds a
    hidden file, a file in the Trash or a temporary file, and replaces
    the file atomically only if nobody changed it meanwhile.
  - **One switch** (`[start] recent_files`, on as shipped): off, Start
    does not read the list and the applications add nothing to it.
- **The taskbar can be at the top** (`[taskbar] position`, Settings >
  Personalization > Taskbar). The shell keeps the edge in one place
  (`edge.rs`), and everything that opens from the taskbar asks it where
  to go: Start, quick settings, the notification centre, widgets, hidden
  icons, menus, tool tips, previews, the volume display, banners and Run
  open away from the taskbar and stay on the screen. With the taskbar at
  the top a window dragged onto it is maximised and the snap layouts open
  under it. The left and right edges are not offered: an upright taskbar
  is another layout, not this one turned.
- **Boswas AI has a window** (`boswas-assistant`, in `boswas-apps`): a
  face, not a second assistant. The conversation is the engine of
  `boswas ai chat`, every tool call goes through the connector, and the
  access is read, never written, by the window. Above every page stand
  the model (not set up, starting, running, stopped, failed) and what
  agents may do on this device, with the way to Settings. Each tool call
  has a receipt in the connector's words, never the model's; a change to
  the system waits in its receipt for Allow, each time, and then for the
  password dialog. What the model writes is shown as plain text. The
  model is asked on 127.0.0.1 only. A conversation lives in memory and
  ends with the window.
  - The connector gained a public way to stop a direct call
    (`Connector.call(..., stop=)`), which the window's Stop uses.
  - A reply that ends before its end is an error, in the window and in
    `boswas ai chat`: a stream the server cut off had been taken for the
    whole answer.
- **Document Viewer writes highlights and notes into PDF files.** Qt PDF
  still shows the document and still cannot write. The file is read a
  second time with pypdf (Debian 13's `python3-pypdf`, recommended by
  `boswas-apps`) and written as an incremental update: the bytes of the
  file as they were, then the new and changed annotations. Nothing else
  in the file is rewritten, so a linearised file, object streams and
  whatever pypdf does not model stay as they were. Nothing is written
  before Save, which asks once per document and names what it writes, or
  Save a copy. The write goes to a temporary file beside the target, is
  read again and compared, and renamed. A signed file is saved only as a
  copy; a file whose permissions exclude annotating, that changed on
  disk, is larger than 128 MB or has a damaged index is not written
  into, and says so. The file is read on a thread within limits of time,
  memory and unpacked size, and its strings are shown as plain, bounded
  text. Without pypdf the viewer reads as before and says what to install.
- **An input method: fcitx5 with m17n's tables, started by the
  compositor.** The system's files name the program
  (`[input_method] command`); the person turns it on
  (`[input_method] enabled`, off as shipped, Settings > Bluetooth &
  devices > Keyboard > Input methods), because an input method reads what
  is typed. A reload starts or stops it in the running session.
  - The input-method protocol is offered only to the programs the
    compositor starts itself (the shell and the input method), so a copy
    started from a terminal or over D-Bus is an ordinary program that is
    handed no key. The input method gets no control connection.
  - It is never started on the login screen. While the session is locked
    it is told that it is off, gets no key, and what it types is dropped.
  - A text field that says its text is hidden, or that it is for a
    password or a PIN, is not passed on to it: it learns nothing of the
    field, and the keys go to the program as they do without an input
    method.
  - It holds the keyboard only while a text field of the focused window
    is turned on for it; a grab kept or taken at another time ends before
    the next key. None of this depends on the input method's manners.
  - One that ends is started again, and given up after three quick ends
    in a row, until the person turns it off and on or signs in again.
  - Settings shows the switch and the person's list, which is fcitx5's
    own profile: written atomically while fcitx5 does not run, handed to
    the running one over the session bus otherwise (`busctl` with
    `--auto-start=no`, so that the call never starts it). fcitx5's own
    entries are not in Start, and its "Configure" opens Settings.
  - fcitx5's toolkit modules, its own configuration program and Debian's
    input method chooser are pinned out of the image: each is a way
    around the compositor (`boswas-exclude.pref.chroot`).
- **An on-screen keyboard, drawn by the shell** along the bottom edge: a
  layer surface that never has the keyboard focus, with the keys of a
  real keyboard in its rows, labelled from the session's keymap for Shift
  and AltGr. Shown from sign-in on by a setting (Settings > Accessibility
  > Keyboard), and at any time by Super+Ctrl+O, a taskbar button and its
  own key; a dialog of the shell that asks for text brings it for someone
  who uses it.
  - It types through the compositor's virtual keyboard, and the
    compositor treats a key from the shell as a key of the session's
    keyboard: shortcuts, the input method and the focused window see what
    a real key would give them. (As the protocol sends them, such keys go
    straight to the focused window: no Alt+Tab, no Super, no input
    method.)
  - Shift, Ctrl, Alt, AltGr and Super are held for one key by a tap and
    kept by a second. A held key repeats in the program that receives it.
  - Maximised windows end above it; a taskbar at the bottom stands on it
    with everything that opens from it; a floating window is not moved.
  - Nothing but the pointer or a finger on its surface makes it type:
    there is no message for it, its keys cannot be pressed over the
    accessibility bus, and no program is offered a virtual pointer. It
    keeps nothing and suggests nothing.
  - It is not on a locked screen: what it held is let go as the lock
    begins, and what a virtual keyboard sends while locked arrives
    nowhere. **The lock and login screens have no on-screen keyboard
    yet.**
  - The shell had no touch handling at all; the first finger now acts as
    the pointer on every surface of the shell.

**Alternatives.**

- *Leaving known findings in the tests with reasons.* That was ADR-0102's
  state. A list of excuses grows; an empty list is a rule.
- *Collecting garbage before exit in the product*, as the tests did. It
  hid the crash in the order one machine happened to have.
- *Signals from the theme manager to every widget* for the text size.
  Thousands of connections to make and to forget; the pass costs about
  1 % of a restyle and a widget without the hook costs nothing.
- *The proxy through GSettings alone* (reaches Firefox and Thunderbird
  only, here); *`/etc/environment` through sysops* (a person's proxy is
  not the device's, and would need an administrator); *keeping a proxy's
  password* (a leak by design).
- *Pausing by masking APT's timer* (state no date is tied to, which an
  upgrade of apt can undo); *a state file beside the APT file* (two files
  that can disagree); *ending the pause when Settings next opens* (a
  pause that never ends on a device nobody opens Settings on); *letting
  an agent pause with the administrator's password*.
- *A list of the shell's own for recent files* (misses everything opened
  inside applications, and is a second history to clear); *an XML
  library* in the shell or the toolkit (more code facing a file other
  programs write).
- *All four edges for the taskbar*; *each caller computing its own place*
  (that is how "above the taskbar" came to be written in fifteen places).
- *A tool loop of the window's own for Boswas AI* (two assistants to keep
  equal); *rendering the answer as Markdown or in a web view* (a model's
  output is text from outside); *"Always allow"* (a second permission
  model beside `boswas agents`); *a history on disk* (the first place the
  desktop would keep what a person asked).
- *Rewriting the PDF whole* (gives up the bytes of the original, and an
  encrypted file would need its owner password); *PyMuPDF* (AGPL, and a
  second PDF engine); *pikepdf* (qpdf, and no help for appearances);
  *notes in a file beside the document* (they would not travel with it).
- *IBus* (its Wayland path goes through GNOME's own protocol or the
  toolkits' modules, not through the compositor); *fcitx5's toolkit
  modules* (they work without the compositor, which is the reason not to
  take them: it could then neither keep a password field from the input
  method nor stop it at the lock); *always on* (a program that reads
  every text field's keys is not for someone who never asked for it).
- *wvkbd or squeekboard* (another program with the virtual keyboard's
  privilege, its own look and layouts, and keys that go past shortcuts
  and the input method); *a keyboard as an application window* (it would
  take the keyboard focus from the window being typed into).

**Reviewed.** Each part was written by a worker of its own, in
directories of its own, and was read before this commit; every suite was
run again on the merged tree. Read line by line: what runs as root
(`updatepause.py`, its two units, and both polkit policies: the agents'
has no action for `update-pause`); the command builders through which
Settings runs `gsettings`, `busctl` and the proxy's environment; the
compositor's key path (the text-input and virtual-keyboard handlers,
`deliver_key`, and who is offered which protocol); the shell's reader of
the recent-files list; the PDF writer's limits. What the reading changed:

- Tool tips (above): escaped in three applications at first, then made
  plain text in the toolkit for all of them.
- The window of Boswas AI stopped a tool call by reaching into the
  connector's private state; the connector got `stop=` instead.
- A cut-off reply was an error in the window only; it is one in the
  engine now, so `boswas ai chat` has it too.
- The shell's worker found that no Boswas application wrote the list
  Start now reads; `boswas_fluent.recent` and its six callers were added.
- The garbage collection that three tests and the Compatibility
  Manager's suite still did before ending was removed: the cause is
  fixed, and the suites pass without it.
- Records that named things that no longer exist (a test file in the
  polkit policy's header, "an application event filter" in the toolkit's
  README) were corrected.

**Tests.** On the merged tree, in the development container (Ubuntu
24.04, as root; Python 3.13 with PySide6-Essentials 6.8.3 on Qt's
offscreen platform; Rust 1.97 for the tests):

- Rust, the desktop workspace (`cargo test --locked --workspace` with
  the text, icon and image features): 902 tests pass, 14 ignored. The
  compositor 224 unit tests and 49 on the headless back end (12 of them
  in `tests/input_method.rs`, one with the real fcitx5); the shell 373
  unit tests and 15 end to end (five for the keyboard, four for the
  taskbar's edge, one for recent files); `boswas-services` 80 and 100,
  its bridge 7, `boswas-ui` 54. The workspace type-checks with Rust
  1.85.1.
- The toolkit 319 (236 after ADR-0102): the text size under open windows
  (`test_text_size.py`, `test_follow.py`), the icon engines, the list of
  recent files, tool tips.
- Control Center 981 (891); the Compatibility Manager 119 (115).
- `boswas-apps`, 2,897 in 18 suites: Terminal 349, Task Manager 273,
  Archive Manager 271, Files 244, Photos 231, Text Editor 220, Document
  Viewer 179 (it did not run before; 68 of them for highlights and
  notes), Calculator 171, Media Player 148, Weather 137, Snipping Tool
  129, Calendar 127, Boswas AI 117 (new), the reminders service 103,
  Clock 67, Boswas Docs 59, Camera 51, Scanner 21.
- boswas-sysops 273 (244), boswas-cli 266 (244), the device agent 130
  (128), the Control Plane 123, the icon pack 52.
- The static checks: 99. Every changed manual page through groff.
- Pictures of the headless desktop (`tests/desktop/screens.py`, 28
  scenes now): the keyboard at both edges, at 3840 by 2160 and at 1024 by
  720 with 200 % text; the input method typing Hindi; its candidate
  window at a screen corner; recent files in Start; the taskbar at the
  top with Start, a window, Task View and a menu; the new pages of
  Settings; the window of Boswas AI.
- The boot screen's suite and the package builds were not run: nothing
  of the boot screen changed, and the container cannot build packages.

**Not tested, and what is still wrong.**

- **Nothing ran on a device, in an image or through a package build.**
  The container has no debhelper: `debian/rules`, the image's package
  list and its pins were never built, lintian did not run, and
  `./test.sh --packages-only` did not run. No real polkit dialog was
  answered: `update-pause` ran against a stand-in root.
- **The lock and login screens have no on-screen keyboard.** A device
  without a keyboard cannot sign in or unlock with what this round
  built. It needs a second way for the keys (a keysym and text instead
  of a wire event, and a repeat timer), keys drawn inside the lock
  surface, and tests with a PAM stand-in; no end-to-end test can unlock
  with a password today.
- The on-screen keyboard was driven by injected pointer and touch
  events, never by a touch screen. It is on the primary monitor only,
  does not open by itself when a text field is touched, and does not
  move a floating window out from under it.
- The input method ran as fcitx5 5.1.7 (Debian 13 has 5.1.12) with Qt 6.8
  text fields only. That GTK 3 and 4, Firefox, Thunderbird, LibreOffice
  and Chromium reach it through the compositor is read from their
  sources. Not reached: X11 programs, the shell's own fields.
- A field whose program does not say that it holds a password is handed
  to the input method like any text field: `sudo` in a terminal, a GTK 3
  entry that is only invisible, Qt's `PasswordEchoOnEdit`. Settings says
  so beside the switch.
- fcitx5's D-Bus activation file lets any program of the session start a
  second fcitx5 behind the switch. The compositor hands it no key, but it
  runs. Its candidate window stays light in the dark scheme (no portal
  tells it the scheme here), and m17n's tray icons are hard to see on
  the dark taskbar.
- The proxy reaches programs other than Firefox and Thunderbird at the
  next sign-in; giving the variables to what the shell starts, as it
  does for the pointer size, would make that "from now on" and is left.
  The exact `gsettings` commands ran with GLib's keyfile back end, not
  with dconf.
- The pause file was read by `apt-config` of APT 2.8, and the units went
  through `systemd-analyze verify`; Debian 13's APT 3,
  unattended-upgrades and the timers on a booted system have not seen
  them. `sysops.log` cannot be read by a desktop administrator, so
  Settings shows who paused from the pause file and has no history.
- The reader of the recent-files list was tested with lists written by
  the toolkit's module, by its own tests and by a fuzz; GTK's own writer
  was not run against it.
- Control Center only recommends `boswas-desktop`, without a version: a
  newer Settings writing `[taskbar] position` or `[input_method] enabled`
  for an older compositor makes that compositor refuse the person's
  whole file. The image ships both together.
- Boswas AI's window ran against a stand-in for the model's server, not
  a model. A window that is killed leaves the server it started running.
- What Document Viewer writes was read back by Qt PDF and by poppler
  only, from files the tests and pypdf made: no file from Acrobat,
  LibreOffice or a scanner, no linearised file, no genuinely signed
  file. A highlight uses a blend mode, so a PDF/A-1 file is no longer
  one afterwards. A note that was saved and then removed stays in the
  earlier bytes of the file, as with every incremental update; the guide
  says so. Qt PDF still does not draw the fields of a form.
- The text-size check does not compare dialogs, menus or anything no
  state of a test shows; Media Player's table of songs is left out of it
  with its reason; in Files a column the person resized keeps its width.
  Restyling Settings with every page built takes six to eight seconds
  in the container.
- Tool tips: the Rust shell draws its own text and has no markup; GTK
  programs are not covered by the toolkit's rule.
- The layout check is as ADR-0102 left it: Qt's offscreen platform, the
  container's fonts, English, the states a test shows.

**Revisit when** the image is built with these packages: the pins against
what fcitx5 recommends, the input method in GTK programs and browsers,
the pause with APT 3 and its timers, the proxy with dconf, pypdf's
package. When a device with a touch screen is at hand: the keyboard on
it, and the lock and login screens first. When a signed PDF from another
program is at hand. And when the shell starts programs with a changed
environment: the proxy "from now on".

## ADR-0104 The on-screen keyboard on the lock screen and the login screen: drawn by them, typing inside them

**Status:** accepted (round 10, after ADR-0103).

**Problem.** ADR-0103 gave the desktop an on-screen keyboard and said in
bold what it left: the lock and login screens had none, so a device
without a keyboard could not sign in or unlock. The desktop's keyboard
cannot simply be shown there. It is a layer surface of the session's
shell, and while the session is locked the compositor draws lock surfaces
only; it types through a virtual keyboard, and the compositor drops what
any virtual keyboard sends while locked, on purpose (nothing types into
the lock screen but the keyboard). And the lock screen and the login
screen are other processes: the same program, started with `--lock` by
the session's compositor and with `--greeter` by the login screen's.

**Decision.**

- **Each of the two draws the keyboard itself, inside its own surface**,
  along the bottom of the sign-in view: the same board, the same rows,
  the same labels from the session's keymap as the desktop's (`osk.rs`
  draws a board into any strip of a surface now).
- **It types inside the process.** A key becomes the key symbol and the
  text that the keymap gives it in the layout in use, with Shift and
  AltGr as they are held on the board (`Keymap::typed`), and goes to the
  field through the function a key of the real keyboard goes through
  (`auth_key`). No virtual keyboard is made in these modes. So:
  - the compositor is not changed, and its rule stays whole: what a
    virtual keyboard sends while the session is locked arrives nowhere;
  - the keys of a password never leave the process that checks the
    password with PAM (the lock screen) or hands it to greetd (the login
    screen). No other program is asked to carry them.
- **How it comes.**
  - A finger: touching the clock opens the sign-in view with the
    keyboard, and touching a field brings it. On a device without a
    keyboard nothing else could.
  - Its button, at the lower right of the sign-in view beside the status
    icons (and the login screen's power button): always there, reached by
    the pointer and by Tab.
  - By itself with the lock screen's sign-in view, for someone who uses
    the on-screen keyboard: it is turned on in Settings, or its button is
    on their taskbar (the lock screen is sent the session's settings
    already, for the weather card). The login screen reads the same two
    keys from its own compositor file, where a device without a keyboard
    can turn it on; nobody is signed in whose settings could say it.
  - It goes with its own key, with the button, and with the view when
    the screen returns to the clock.
- **The view makes room.** The sign-in column (picture, name, fields,
  message) is laid out in what is left above the board. Where that is too
  little, on 1024 by 720 with text at 200 % and more, the account's
  picture becomes smaller and then gives way; the fields never lie under
  the keyboard. The bottom row and the level display stand on the board.
  Of the login screen's list of people the rows that fit are shown, the
  chosen person among them. Without the keyboard the view is where it
  always was.
- **A password's keys do not show that they are down.** While the field
  holds a password that is not shown, the keys that type a character (the
  letters, the digits, the space bar) are drawn as at rest when a finger
  or the pointer is on them. Whoever watches the screen sees that a
  password is typed, not which keys. Shift, Backspace, Enter and the
  others show their state, and so do all keys for a user name or a
  password the person chose to show.
- **Only the keys that edit repeat** while they are held: Backspace,
  Delete, the left and right arrows (after 400 ms, 30 a second: the
  compositor's defaults). On the desktop the program that receives a key
  repeats it; here the board would have to, and a letter held a moment
  too long would be typed twice into a field that cannot be read.
- **Dead keys compose**, with the compose table of the locale where
  libxkbcommon finds one, as the client toolkit does for the real
  keyboard: an accent, then its letter. Without a table a dead key types
  nothing.
- **Nothing a program sends makes it type**, as on the desktop: its keys
  are named in the accessibility tree and offer neither a press nor the
  focus, and say nothing about being down.

**Alternatives.**

- *Letting the session's shell keep its keyboard surface while locked,
  and the compositor pass its virtual keyboard's keys to the lock
  screen.* It would make an exception in the two rules that keep a locked
  session closed (only lock surfaces are drawn; no virtual keyboard
  types), and put the password's keys on the wire between three
  processes. And the login screen has no session's shell.
- *A virtual keyboard for the lock client itself* (the compositor starts
  it, so it could be trusted with one). Still an exception in "nothing
  types while locked", for keys that the same process would read back
  from its own `wl_keyboard`.
- *A separate keyboard program on the lock and login screens* (wvkbd,
  squeekboard). It would need the lock protocol's privilege or the
  virtual keyboard's, and its own look and layouts: ADR-0103's reasons,
  on the one screen where they weigh most.
- *Showing the pressed key, as the desktop's keyboard does.* A password
  typed on a screen is read from the screen. Phones show the last
  character for a moment instead; that is a choice for the field (the eye
  button is there), not for the keys.
- *Repeating every key.* See above. *Repeating none*: emptying a field
  one tap at a time.
- *Super+Ctrl+O on these screens.* Whoever can press it has a keyboard.
  It would be the second shortcut that works on a locked screen, for the
  one case that does not need it.
- *A switch in Settings for the login screen.* It is a setting of the
  device, written as root, for a screen that a finger or one click on the
  button serves already. The file key is there for a device that is built
  without a keyboard.

**Tests.**

- Unit tests of the shell (381 with these): a key's symbol and text from
  the American, German and Indian keymaps, with Shift, AltGr and the
  layout in use; an accent composed with its letter; what repeats; a
  board drawn at an offset, and a held letter, a digit, the space bar and
  the pointer over a letter leaving a secret's board as it is at rest,
  while Shift, Backspace and Enter show; the sign-in view in five kinds
  (the lock screen, a wrong password with Caps Lock, an expired password,
  eight people, another user) at five screen sizes from 1024 by 720 to
  3840 by 2160 and at 100, 150, 200 and 225 % text: every control above
  the board, a field to type into, nothing on a field, the chosen person
  in the list; the view unchanged without the keyboard; the hover's
  partial redraw equal to a full one with the board shown; the
  accessibility tree with a password typed and a key held.
- End to end on the headless compositor (`tests/signin.rs`, three tests):
  - The login screen as the compositor runs it, with a stand-in for
    greetd. A finger wakes it and the keyboard is there; a password is
    typed with fingers and the pointer (four letters by mistake and
    Backspace held until they are gone, Shift for one key, a letter held
    for more than a second, a digit, Shift and a digit, two fingers with
    the second down before the first is up); Enter on the board signs in.
    The stand-in is handed the listed person and exactly the password,
    and the login screen and its compositor end. A screenshot taken
    while a letter is held is the same as at rest in the board's rows.
  - The lock screen as the compositor starts it. A click wakes it without
    a keyboard; the button shows it; a wrong password typed with the
    pointer leaves the session locked; the keyboard's own key takes it
    away and leaves nothing. With the on-screen keyboard turned on in the
    person's settings, it comes with the sign-in view.
  - The login screen with `[accessibility] on_screen_keyboard` in its
    file, and without: the keyboard from the start, or by its button.
- The desktop workspace on the merged tree: 913 tests pass (15 ignored),
  the shell 381 unit tests and 18 end to end; type-checked with Rust
  1.85.1. The guide's suite (59) and the static checks (99).
- A picture of the real lock screen with the keyboard on the headless
  desktop (`tests/desktop/screens.py`, scene `lock-keyboard`), and
  pictures of the five views at 1024 by 720 and 1440 by 900, at 100 and
  200 % text, looked at.

**Not tested, and what is still wrong.**

- **No real password was checked through it.** The lock screen's check is
  PAM's for the person's own account, which a test cannot answer; the
  login screen's daemon was a stand-in. That a right password unlocks
  when typed on the board follows from the code path being the real
  keyboard's from `auth_key` on, and was not seen.
- No finger has touched it: touch and pointer were injected on the
  headless compositor. No device, no image, no package build.
- **The boot screen's prompt for an encrypted disk's passphrase has no
  on-screen keyboard.** A device without a keyboard needs a disk that its
  TPM unlocks (ADR-0070), or a keyboard for that one prompt.
- The keyboard is on the first monitor's lock surface, as the sign-in
  view is.
- With eight people listed and the keyboard shown on a small screen, not
  every row of the list fits; the keyboard's own key shows them all.
- An expired password's caption ("Your organisation's password rules
  apply.") is cut at 200 % text on a narrow field, with or without the
  keyboard; it was so before.
- The compose table is the locale's; the login screen runs in the
  system's locale, which may differ from what the person's session uses.
- The screen reader was not run with it. What the tree offers is tested;
  what Orca says while a pointer explores the keys is not.

**Revisit when** a device with a touch screen is at hand: the size of the
keys under a finger, a real unlock and a real sign-in, and whether the
sign-in screen should show the keyboard from the start on a device that
reports no keyboard at all. And when the boot screen can take a touch.

## ADR-0105 Boswas AI as a chat: small terminals the person starts, and its own mark

**Status:** Accepted (2026-12-31)

**Context.** The window of Boswas AI (ADR-0099 and round 10) was right about what it showed and did not look like
what people know a chat assistant to be: two status lines in a card above everything, boxes for both sides, answers
in which a list, a heading or a command stood with its marks. A command it wrote had to be copied into Terminal, a
second window, and what it printed copied back; setting the assistant up began with "open Terminal". Its icon, a
speech bubble with two sparks, was one of many like it.

**Decision.**

- **The form of a chat.** The chats of the window on the left, each named by its first message; the conversation in
  a column of a readable width; the person's messages as bubbles, the answers without a box; one message box that
  grows with its text, with Send or Stop in it. The status card is a slim bar: the model and the access, each a
  button that opens its details. **What is wrong opens by itself** and closes when it is right again, so that the
  slimmer bar hides no trouble.
- **What was promised stays.** The receipts and their words, Allow or Don't allow for each change, the focus on the
  safe answer, Stop, the access that is shown here and changed in Settings, nothing on a disk. A change that waits
  in a chat that is not shown, or while the person types into a small terminal, is told in a bar and does not take
  the keyboard: the next keys could be a password.
- **Answers are laid out, and stay text.** A parser of our own (`markup.py`) knows headings, lists, tables, strong,
  code and fenced code. What it finds goes into the document letter by letter with formats; nothing goes through
  HTML or Qt's Markdown, so a link, an image or a tag is shown as the letters it is made of. A table whose cells
  would not all be shown is not taken for a table.
- **A small terminal in the conversation, started by the person.** A block that is a command has Run, and so has
  each step of the setup. It is Terminal's own pane on a real pseudo-terminal, below the command: sudo can ask for
  the password there. The output reaches the model only when the person puts it into a message; then it goes
  through the connector's filter for credentials, is cut to what the model holds, and is said to be data.
- **The boundary of ADR-0099 to ADR-0101 does not move.** The model has no tool for the terminal, its instructions
  do not mention it, and the levels of access mean what they meant: a command that runs here is a command the
  person ran, as if they had copied it. What makes that true is kept in one place (`jobs.py`):
  - what is shown is what runs: a command with characters that cannot be seen (controls, marks of direction,
    joiners, spaces that are not a space) is not offered;
  - Run appears when the answer has ended, on a block that is closed: half a command is not a command;
  - a command that the engine's notices have something to say about is shown once more with the notice and asked
    about at every run, with the keyboard on Don't run;
  - nothing starts one but the button of the block itself, and a test holds that in the source.
- **What runs is never ended or left without a word.** Closing the terminal, the chat or the window asks while
  something runs in it, and then hangs up on it.
- **The mark.** Four pills laced into a knot of eight lobes, as many as the Boswas gear has teeth, in the mint
  family of the icon pack, near the green of the brand. It stands in the family of marks people know from AI
  assistants (one closed, turning figure without a letter) and copies none of them. Bent arms (they can read as a
  forbidden sign), stars of six and eight points (signs of faiths) and a knot of six (too near to another
  company's mark) were drawn and put aside.

The toolkit got what this needed: several items of a `NavigationView` may show one page, `remove_item`, and the
properties `fluentBare` and `fluentRound` of the style sheet.

**Alternatives.**

- *Let the assistant run commands in the terminal, with a question before each.* It would be a way to run anything
  as the person past the connector's levels, and a person who is asked often says yes. The tools it has are named,
  checked and recorded; a shell is not.
- *Tell the model what a command printed without being asked.* Handy, and a text on the disk could then speak to
  the model the moment a person looks at it.
- *Qt's Markdown.* It makes links and loads images, and reads HTML inside the text.
- *Keep the chats.* It would be a file with everything a person asked. Not without a decision about where, how
  long and for whom.

**Tests.**

- Boswas AI's suite, 150 tests with a stand-in for the model's server and real programs on real pseudo-terminals:
  the tests there were before, with what looks different now; the parser and what is a command (among others
  ten kinds of characters that cannot be seen); Run, a program that asks, a failure, Stop and End it now, a
  notice before the run, an answer that was cut, the output handed over without a credential, the setup's steps
  with the model found after them, the wheel and the keys; closing the window, the terminal and the chat while
  something runs, and no process left; the chats and their memories; the waiting change in the two cases above.
- The layout at 1024 by 720 and 1100 by 760, at 100, 150 and 200 % text, dark and light, with two new states, and
  the open window following a change of the text size: no findings. Pictures looked at.
- The toolkit's, the icon pack's, the guide's and boswas-cli's suites and the static checks.

**Not tested, and what is still wrong.**

- **No real model and no device.** What a model of this size writes as a block without a language decides whether
  Run is there; that is a guess until it has run. No package and no image was built, nothing was booted.
- **`sudo` and `boswas ai setup` were not run in it**: a program that asks a question was. The setup was driven
  with harmless commands in the place of its steps.
- The notices know the commands of the engine's list and no others: a harmful command without a notice runs at one
  press of Run, as it would in Terminal. The window says that nobody checks a command.
- A program that ignores the hang-up goes on after its terminal has closed, as with Terminal.
- The filter leaves out what looks like a credential; it does not know every one.
- One answer at a time for all chats, and the pane lists them in the order they were begun.
- The screen reader was not run with it. The names and descriptions are tested; what Orca says is not.

**Revisit when** Boswas AI runs on a device with its model: whether the model names the language of its blocks,
whether people read a command before they press Run, and whether the chats should be kept.

## ADR-0106 Platinum Lilac: a new palette, the twin arcs, one icon style, and motion made for fast displays

**Status:** Accepted (2026-12-31)

**Context.** The owner set a new default palette for Boswas OS, Platinum Lilac, with a sheet that names its colours,
and a sheet of eight system icons as the reference for a new logo and a new icon pack; the whole interface was to feel
like a mature, professional system in every action, and to be built for displays of 120 frames a second and more. Two
instructions followed during the work: applications of other vendors keep their own icons, and every icon pack that
Boswas ships is drawn in the style of the sheet. The look until then was the one of ADR-0033 to ADR-0052: boot black
and terminal green, a mark of a gear, an arc and a prompt, wordmarks in Orbitron, an icon pack of nine hues, and an
earlier pack of navy tiles with gold accents that also drew icons for other vendors' applications.

**Decision.**

- **The palette.** The colours of the sheet are in the token file as they were given: Lilac Mist `#F2EAFF`, Platinum
  Lilac `#E8DAFE`, Pastel Indigo `#C6A1FF`; for Light, Frost White `#FAF9FC`, Pure White `#FFFFFF`, Silver Grey
  `#E5E5E7` and Carbon Black `#18181B`; for the dark scheme, which is named **Onyx**, Obsidian `#0C0C0E`, Graphite
  `#171719`, Gunmetal `#303034` and Pearl White `#FAFAFA`. Around them stand three ramps (`color.lilac` from `#F2EAFF`
  to `#32205E`, `color.frost`, `color.onyx`); every semantic role, stroke, fill, material and shadow is bound to them,
  and the shadows are softer. A new account starts in Onyx with the accent lilac. The nine other accents stay.
- **The accent has two roles.** Pastel Indigo is too light to be read as text on Frost White and too light to carry
  white text. So `accent` is a **fill** with Carbon Black on it, in both schemes, and `accent-text` is the accent as
  **ink**: `lilac.700` on Light, Pastel Indigo on Onyx. A link, a focus ring, the pill of a selected row and the
  outline of a focused field take `accent-text`; a primary button, a switch that is on and a chosen segment take
  `accent` with `on-accent`. A symbol on a filled accent button is drawn in `on-accent`, never in the text colour.
- **A pressed accent stays light.** Hover is the family's shade 400, moved towards shade 300 in steps of 5 % until
  `on-accent` has 4.5:1 on it; pressed is hover mixed with `on-accent` by 14 %, held to 4.5:1 the same way. The rule
  is one for all ten accents and both schemes, in the Qt toolkit and in Rust; no fill is drawn with a family's shade
  500 any more.
- **Selections.** A selected row lies on a soft fill (Platinum Lilac on Light, the accent at 22 % over the surface on
  Onyx) with the usual text colours and a pill in `accent-text`. In a contrast theme the selection is the theme's own,
  as before.
- **The typeface is Inter everywhere.** The display face is Inter SemiBold; Orbitron is read by nothing. The font
  stays installed, unused, for documents that name it. *(It left with ADR-0107.)*
- **The mark is the twin arcs:** two leaning arches, the back one lighter, the front one deeper, as on the sheet. It
  is one drawing with a contract that its readers test: a view box of 256, exactly two paths, back then front, flat
  fills, absolute commands. A second cut with a gap between the arches serves one colour and sizes under 48 pixels.
  The wordmark is BOSWAS OS in Inter, capitals, tracked, "BOSWAS" SemiBold and "OS" Regular; the cursor after "OS" is
  gone. Boot menu, installer, login, lock, About, the dashboard of the Control Plane and the pointer's busy ring
  follow.
- **The default look is Boswas Lilac**, the first of the eleven looks, in place of Prompt. Its wallpaper is the mark
  at the size of the screen and made of light: the two arches, cut by the picture's edges, each a crest line with
  light fading in under it. It is computed in floating point and rounded once with an ordered dither of two-pixel
  thresholds, because `rsvg-convert` rounds every layer to 8 bits and a slow gradient then shows rings.
- **One icon style.** The Prism pack is redrawn after the sheet: four materials (lilac, brushed silver, carbon, white)
  in `icon.materials`, a dark outline of three units, a wave across lilac faces, a soft contact shadow; 322 designs in
  568 files. Red, amber and green stay where they carry a meaning. The symbolic icons stay one colour, because the
  toolkit and the shell colour them, and were brought to one canvas, three corner radii and a common centre. The
  earlier packs `Boswas` and `Boswas-Light` no longer have drawings: they are written from Prism's drawings of the
  same names, and a test holds each file equal to Prism's. *(They left with ADR-0107.)*
- **Other vendors' applications keep their own icons.** No pack of Boswas names, aliases or stands in for an
  application of another vendor (the tests of both generators refuse such names; the earlier pack lost nineteen
  aliases). Boswas's own applications ask for icons under their own names (`boswas-calculator`, `boswas-clock`, ...),
  so a generic name is free for the program that owns it, and the lookup takes a program's own icon in `hicolor`
  before a glyph of the pack with the same name.
- **Boswas AI's mark** (ADR-0105) keeps its knot and is drawn in the pack's lilac, laced.
- **The boot screen** shows the twin arcs on Obsidian. Each arch is drawn from its left foot to its right by a
  soft-edged sweep, the front one overlapping the back one in time so that the back arch's hidden end is never seen
  bare (a test samples the intro and the sign-off 120 times a second); a faint light behind the arches breathes once
  in four seconds; the ring and the focus line are Pastel Indigo. Nothing blinks but the caret. A build without Inter
  stops.
- **The default look shows its wallpaper.** With no wallpaper chosen, the background is the system's default wallpaper
  of the scheme: the first `wallpapers/Boswas/contents/images_dark/3840x2160.png` (in Light `images/`) under an
  absolute directory of `XDG_DATA_DIRS` that is a regular file of at most 64 MiB and decodes; it changes with the
  scheme. Where there is none, the shell draws plain lilac glows. The shell and the Qt toolkit (for the picture behind
  its glass) follow the same rule. The lock screen and the sign-in screen show the dark picture in both schemes: their
  text is white, a light picture would have to be dimmed to grey, and the dark one continues from the boot screen. A
  person's own wallpaper is dimmed there as before.
- **Motion is one family.** Three durations, 120, 180 and 240 ms: what enters takes 180 and decelerates, what leaves
  takes 120, far travel takes 240. Nothing overshoots. A window opens from 96 % of its size. Two small answers were
  added: the hover layer of a row or a button is there in the first frame at 40 % and settles in 120 ms, and a started
  application's taskbar button carries a faint mark until its window appears. Reduced motion turns all of it off.
- **Frames at the display's pace, and no promise of a number.** Each monitor runs at its native size and highest
  refresh rate (it did already), the compositor keeps a frame clock per monitor, and no code assumes 60 Hz. Every
  animation is a function of the time since it began, drawn once per frame callback: the shell's two timers of 16 ms
  are gone, and a transition's only deadline is its end. Whether a frame was reported too early is judged by the
  vertical blank's time stamp and not by the moment its event was handled; with the old comparison one event handled
  late could hold every later frame at 120 Hz. Dragging a selection band on the desktop redraws the band, not the
  whole background. Variable refresh rate stays opt-in. `packages/boswas-desktop/tools/frame_cost.py` measures an
  action's frames against the 8.33 ms of 120 Hz.
- **In the shell, a thin mark is ink.** The filled part of a slider, a progress bar and the level display are drawn in
  `accent-text`, as marks, outlines and focus rings are: Pastel Indigo on white is 2.1:1. The toolkit does the same.

**Rejected.**

- *White text on the accent, or a deeper lilac as the accent.* The first fails 4.5:1 on Pastel Indigo; the second is
  no longer the colour of the sheet.
- *Orbitron for headings.* It was the face of the terminal brand; the sheet is set in a plain grotesque.
- *A thin pack that inherits Prism in place of the earlier packs' files.* An index without directories is read
  differently by different loaders, and could not be tried here. The earlier packs now hold nothing that Prism does
  not hold; whether they leave the image is open.
- *Two hills with lit crests as the wallpaper* (they read as two blobs), *a grain over the SVG rendering* (it hid the
  rings in part and made the files four times as large), *a dither of single pixels* (rings again at half size).
- *A second geometry or a mask for the boot screen's intro* (two shapes of one mark to keep in step), *switching a lit
  display to a faster mode during boot* (a second of black for an animation of a second and a half).
- *Promising "120 fps".* A 60 Hz panel shows 60, and no graphics chip was measured. The decision is what the desktop
  does: one frame per refresh, nothing built for 60.
- *Variable refresh rate on by default* (a desktop that draws only what changes makes the panel's rate jump at every
  pause, which many panels show as flicker); *skipping Task View's fade on the software renderer* (it would hide the
  cost, not remove it).
- *The light default picture, dimmed, on the lock and sign-in screens* (a grey wash), and *the plain glows as the
  default background* (the default look would not show the brand's picture, while the look of the same name in the
  list did).
- *Preferring `hicolor` to the pack for application icons.* A Boswas application with a generic name would then get
  another program's icon; the packs carrying no other vendor's name is the guard.

**Tested.** On the finished tree, in the development container (4 shared cores, no graphics chip): the desktop
workspace's 927 Rust tests (15 ignored) and the boot screen's 209, both checked with Rust 1.85.1; every Python suite
(the toolkit 324, Control Center 981, the applications 2,930 in 18 suites, the icons 60, the presets 94, the branding
26, the cursors 82 and the rest); the static stage's 99 checks; every generator's `--check`. The frames of eleven
actions were measured with the software renderer at 120 Hz: within 8.33 ms at the 99th percentile for every action at
1920x1080 except four frames of Task View's full-screen fade; at 3840x2160 that fade takes about 25 ms a frame, and a
few frames of a window flying to the taskbar and single drawings of a selection band and of a dragged window are over
(the tables are in `verification.md`). The real desktop, Settings and every application were looked at on the headless
compositor in both schemes, the icons on contact sheets from 16 to 256 pixels, the wallpaper at twenty times the
contrast, the boot screen in 118 frames. All fifteen packages were built in the container (with Ubuntu's debhelper and
lintian, not Debian 13's), lintian found no error and no warning, and the package stage's checks passed against them
(151, with 2 skipped for want of AppArmor's feature file), after those that still held the old look had been rewritten
to hold the new one and each had been seen to fail on a spoiled package. The boot menu's art and fonts were rendered
by the build's own script. The boot test's picture classes, which still looked for navy and gold, were rewritten and
tried against rendered frames of the boot screen, the boot menu's picture and pictures of the desktop.

**Not tested.** Nothing ran on a device or on graphics hardware: no frame time of a GPU, no display of 120 Hz, no
initramfs boot, no boot menu on firmware, no Debian Installer. No image was built, and Debian 13's own debhelper and
lintian did not run; the boot test's new picture classes have seen no real boot. Media Player and Camera were seen
only with the stand-ins of their suites (this container has no QtMultimedia). The other nine accents were held by
tests and not looked at one by one. The Lilac wallpaper was not seen through the shell's own scaler at sizes other
than the pictures in `docs/screenshots`.

**Revisit when** the desktop has run on a graphics chip and a display of 120 Hz or more: the frame times, the vertical
blank's time stamps on DRM, and Task View's fade; and when the image is built: whether the earlier icon packs and the
unused Orbitron font leave it.

## ADR-0107 The image with the new look: the earlier icon themes and Orbitron leave, and the builder container runs through

**Status:** Accepted (2026-12-31)

**Context.** ADR-0106 left two questions for the day an image is built: whether the earlier icon themes, which held
only Boswas Prism's drawings, and the Orbitron font, which nothing read, stay in it. The owner decided that both go,
and asked for a tree that builds the ISO the next day. No image had been built since the round of 7 December, and
never one with the new look. The package builds of ADR-0106 had run on Ubuntu, with a stand-in for Qt's PDF module and
Rust from rustup.

**Decision.**

- **The earlier icon themes are gone.** `Boswas` and `Boswas-Light`, their generator and their tests left the tree;
  `desktop/icons/install.sh` installs Boswas Prism and takes no pack name. A program that a person set to one of the
  two finds `hicolor` and Breeze. Nothing of Boswas offered them.
- **Orbitron is gone** from the tree, from `boswas-branding` and from the licence notes. The package stage, the static
  checks and the image check (`0100-boswas-verify.hook.chroot`) refuse all three.
- **The image is built where its builder is Debian 13:** the container of `build/container/Containerfile`, with
  `build.sh` as it stands. That run found what stopped it:
  - a test of Document Viewer took 1300 pixels for enough for its whole tool bar. With QtPrintSupport, which Debian's
    packages have, there is a Print button more. The test asks the bar for its width and holds the edge;
  - a test of Terminal looked for `/dev/ptmx`, which a container names `/dev/pts/ptmx`;
  - a test held the longest slice of Start's preparation to 8 ms on the clock, and a busy machine took 9. The two
    tests that hold a drawing to a limit measure the thread's processor time, with the same limits. The boot screen's
    pacing test takes the best of a few tries for its lower bound, and never allows more frames than the display
    shows;
  - the boot screen's launcher test waited for a process to vanish that had ended and that nobody had collected.
- **The build scripts set `umask 022`.** Tests that run during the package builds refuse directories others may write
  to.
- **The boot menu's theme has whole numbers only.** GRUB's theme loader reads no fraction: `left = 23.75%`, there
  since ADR-0086, stopped the whole theme with "unrecognized number", and the ISO showed GRUB's plain text menu. The
  panel spans 22 to 78 % now, in the picture and in the theme, and a test holds every number to what GRUB parses. With
  Secure Boot the menu is in Unifont, because Debian's signed GRUB loads no font but its own; without it, in Inter.
- **The boot test looks at what it names.** It took the boot screen that followed for the menu GRUB had not drawn; it
  looks for the countdown's bar now. It looked for the compositor under a name longer than the 15 characters the
  kernel keeps, asked sudo for rights without a password (refused since ADR-0087), and expected Wine to start outside
  its sandbox (refused since ADR-0069).
- **A failed test ends.** One image build stood still for two hours: a test of Boswas AI's small terminals waited for a
  word that the command's own line already held, went on before the program had printed and failed; its window then
  asked whether to end the running command. The three tests with that mistake wait for the program's line, the
  toolkit's test case (`desktop/ui/qt/boswas_fluent/testing.py`) takes a question asked while it closes a window as
  confirmed, and a test that waits for 15 minutes ends the run with the place it waits at.
- **The unattended installation is attended once.** The installer stops at the recovery key until a person says it is
  written down (ADR-0070), an automatic installation too; the boot test's `install` scenarios answer it, as `tpm` did.
- **The best match in Start keeps its size while it is only selected.** Its icon, large at rest, grew to 56 pixels and
  lay against the bar and the name.

**Rejected.** *Building the packages with `nocheck`*: it hides exactly what this run found. *Wider limits for the
timing tests*: they would let a slow drawing through and still fail on a busier machine.

**Tested.** `./build.sh --native --no-source` inside the builder container, from a clean clone: fifteen packages with
their tests, then the ISO (3.3 GB, `BOS-3.0~alpha1-20261231T220127Z`), and the image check in it. Before that every
Python suite on Debian 13's own Qt, and the Rust suites three times, twice with six busy loops beside them on four
processors: 927 tests of the desktop and 209 of the boot screen. A confirming image from the finished tree
(`BOS-3.0~alpha1-20270101T020025Z`): 434 checks of it passed and none failed. It was started as a USB stick and
installed in QEMU, and the image before it, with the boot menu corrected, ran Windows programs and was managed there;
`verification.md` has the results.

**Not tested.** The sources (`--no-source`: this machine has not the 60 GB they need), so the default `./build.sh` was
not run to its end. The network went through this host's proxy. No real hardware.
