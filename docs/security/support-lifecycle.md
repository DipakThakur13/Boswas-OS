# Support lifecycle and update cadence

How long a Boswas OS release receives security updates, how often updates
ship, and where the commercial terms (support and service levels) belong.

## Boswas OS 3.x follows Debian 13 "trixie"

Boswas OS 3.x is built on Debian 13. Every package that is not a `boswas-*`
package is an unmodified Debian package, so the security support of
Boswas OS 3.x is Debian 13's security support plus Boswas's own support of
its packages.

Confirmed from the Debian archive (`https://deb.debian.org/debian/dists/trixie/`,
`Release` and `ChangeLog`, read on 2026-12-06):

| Fact | Value |
|------|-------|
| Debian 13.0 released | 9 August 2025 |
| Current point release | 13.8, 21 November 2026 (`trixie` is Debian's `stable` suite) |
| Point releases so far | 13.1 (Sep 2025), 13.2 (Nov 2025), 13.3 (Jan 2026), 13.4 (Mar 2026), 13.5 (May 2026), 13.6 (Jul 2026), 13.7 (Sep 2026), 13.8 (Nov 2026): about every two months |
| Security archive | `trixie-security` on `security.debian.org`, metadata valid for 7 days (`Valid-Until`) |

Debian's support periods, stated as Debian's general policy (**to be
confirmed against debian.org**: the Debian security pages,
https://www.debian.org/security/, and the LTS pages,
https://wiki.debian.org/LTS, were not reachable from where this document
was written):

| Phase | Who | Duration under Debian's general policy | For Debian 13 |
|-------|-----|----------------------------------------|---------------|
| Regular security support | Debian Security Team | about three years from the release, until about one year after the next stable release | to be confirmed against debian.org |
| Long Term Support (LTS) | Debian LTS team | extends security support to about five years from the release, for a subset of architectures (amd64 is included in Debian's practice) and packages | to be confirmed against debian.org |
| Extended LTS | commercial offers outside Debian | beyond five years, by contract | not planned for Boswas OS 3.x |

**Boswas OS 3.x is supported for as long as Debian 13 receives security
support (regular and LTS)**, provided the owner commits to supporting the
Boswas packages for the same period (see [Commercial support and
SLA](#commercial-support-and-sla)). The next major release, Boswas OS 4.x
on the following Debian release, is expected before Debian 13's regular
security support ends, leaving at least a year to migrate.

Limits worth knowing:

- **Debian's LTS phase covers fewer packages** than regular support. Before
  the LTS phase begins, check the image's package list (the SBOM) against
  Debian LTS's list of unsupported packages.
- **Firefox ESR, the kernel and Wine** follow Debian's handling for them:
  Firefox ESR moves to new ESR versions within the release; Wine receives
  security fixes as Debian ships them. Wine's 32-bit library stack
  (`wine32:i386`) must be kept current alongside the 64-bit one.
- **Rust crates** compiled into the Boswas desktop and the boot screen are
  Boswas's responsibility: they come from crates.io, not from Debian
  (ADR-0032). The SBOM lists them for advisory matching.

## Supported Boswas OS versions

| Version | Base | Status |
|---------|------|--------|
| 3.0 alpha (3.0~alpha1) | Debian 13 | Pilot devices only; not production-ready. Fixes ship as new images and package versions |
| 3.x stable releases | Debian 13 | Supported until the end of Debian 13's security support (see above), subject to the owner's commitment |
| 1.0 alpha releases | Debian 13, KDE Plasma image | Not supported |

Only the newest 3.x release is supported: devices follow it through the
update channels (`stable`, `qa`, `dev`; `docs/architecture/update-architecture.md`).

## Update cadence

| What | How it reaches devices | Cadence |
|------|------------------------|---------|
| Debian security updates | unattended-upgrades from `trixie-security`, origin Debian-Security only (`boswas-security`) | daily check; installed automatically, no automatic reboot (the desktop does not yet say when a restart is needed) |
| Debian point releases (13.x) | new images; the Boswas repository may carry them after testing | about every two months (Debian's schedule) |
| Boswas packages | the Boswas repository, signed (`docs/security/release-signing.md`): `dev`, then `qa` (pilot), then `stable` after approval. **Not yet in place:** the key ceremony and the repository server are still to come; until then Boswas packages reach devices with new images | monthly to `stable`; security fixes out of band, as soon as they are tested (the intended cadence, to be confirmed by the owner) |
| Boswas security fixes | the same packages, promoted to `stable` without waiting for the monthly release; announced as a security advisory (`SECURITY.md`) | within the time limits of `SECURITY.md` |
| Images (ISO) | new build, signed, with SBOM (once the signing key exists) | with each Boswas release; at least after each Debian point release |
| Control Plane | `boswas-control-plane` package for the server, signed with the release files | with each Boswas release; security fixes out of band |

Devices refuse repository metadata older than its `Valid-Until`, so a
device that has not received fresh, signed metadata for 14 days stops
installing Boswas packages from that repository and `boswas status` warns
about stale package lists.

## Commercial support and SLA

**To be defined by the owner (Boswas Group).** This section is a
placeholder for the commercial terms; nothing here is a commitment until the
owner fills it in.

- Support provider and contact: `<support contact>`
- Support hours and channels: `<hours, phone, portal>`
- Severity levels and response times: `<e.g. critical: response within N
  hours, workaround within N hours; high; medium; low>`
- Security fix commitments for Boswas packages: `<time from report to fix
  per severity; must be compatible with SECURITY.md>`
- Support period of each Boswas OS major version: `<end date, not later
  than Debian's security support of its base>`
- Hardware: the Hardware Compatibility List (`docs/deployment/hardware-compatibility.md`)
  and the certification process: `<to be defined>`
- Escalation and service credits: `<terms>`
