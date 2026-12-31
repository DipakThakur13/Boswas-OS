# Licensing and attribution model

Boswas OS combines two clearly separated kinds of components.

## 1. Debian upstream components

Every package in the image that is not named `boswas-*` is an
**unmodified Debian package**, downloaded from the Debian archive at build
time. Each keeps its own licence. The licence and copyright of each package
are installed on every device in `/usr/share/doc/<package>/copyright`, and
the full list of packages and versions of an image is in its build manifest.

- **Source availability.** Sources for every Debian package version are
  available from Debian (https://sources.debian.org/ and
  https://snapshot.debian.org/). Since ADR-0080 every build also writes the
  corresponding sources next to the image, as the GPL and other copyleft
  licences require of whoever distributes it: the source packages of every
  Debian package installed in the image (live-build's `--source true`),
  live-build's configuration, and this repository at the built commit.
  Publish them with the image (the same place, for as long as the image
  is offered). The build fails when a Debian package's source is missing.
  Not in them: the Debian Installer's own components on the medium (the
  installer images and their udebs, unmodified from Debian) and the
  non-free firmware, whose sources Debian does not have; their versions
  are in the build manifest, and Debian keeps every version on
  https://snapshot.debian.org/.
- **Non-free firmware** comes from Debian's `non-free-firmware` archive
  area. It is redistributable firmware, the same Debian ships on its
  official installation media. Its terms are in each firmware package's
  copyright file.
- **Debian identity and trademarks.** Boswas OS keeps Debian's
  `/etc/os-release` and states that it is "based on Debian". It does not use
  the Debian logo as its own identity. The Debian Installer banner is
  replaced by the Boswas banner, and installer and system text continue to
  name Debian where it is upstream software.

## 2. Boswas-specific components

Everything in this repository (packaging, configuration, scripts, artwork,
tests and documentation), and the `boswas-*` packages built from it:

- **Licence:** the **MIT License** (SPDX `MIT`; `Expat` in the packages'
  `debian/copyright`), see [MIT.txt](MIT.txt) and the repository's
  [LICENSE](../LICENSE). Copyright 2026 Boswas Group. Anyone may use, copy,
  modify, distribute and sell it, keeping the copyright and licence notice
  (ADR-0079).
- **Boswas OS logo** (`desktop/branding/source/boswas-os-logo.png`, and the
  mark traced from it) and the **Boswas Group logo** (also in
  `desktop/branding/source/`, no longer used in artwork): trademarks and
  property of Boswas Group, not covered by the MIT License, see
  [LicenseRef-Boswas-Trademark.txt](LicenseRef-Boswas-Trademark.txt): they
  may be redistributed unmodified as part of Boswas OS and of works that
  say they are based on it; other uses need Boswas Group's permission. The
  MIT License grants no right to the Boswas names and logos wherever they
  appear.

## Third-party material used at build time

| Material | Licence | Use |
|----------|---------|-----|
| Orbitron typeface (`desktop/fonts/orbitron/`, © 2018 The Orbitron Project Authors) | SIL Open Font License 1.1, Reserved Font Name "Orbitron" | The display typeface of the earlier brand (the brand's lettering is Inter since ADR-0106): installed unmodified by `boswas-branding` (static weights) with the licence in its copyright file |
| Lato typeface (Debian `fonts-lato`) | SIL Open Font License 1.1 | Rendered into raster artwork (secondary text); installed as a Debian package |
| Inter typeface (Debian `fonts-inter`, © 2016 The Inter Project Authors) | SIL Open Font License 1.1 | The Boswas UI typeface and the face of the brand's lettering, installed as a Debian package. The wordmarks in `desktop/branding/` are outlines of Inter SemiBold and Regular (a drawing made with the font, not a font), and the boot menu's two GRUB fonts are made from Inter SemiBold at image build time (`build/scripts/render-branding.sh`). In addition, bitmaps of the printable ASCII glyphs of Inter Regular and Inter SemiBold are built into `boswas-bootsplashd` at build time (`fonts-inter` is a build dependency of `boswas-bootsplash`); no font file is in this repository or in that package. The notice and the licence are in the package's copyright file |
| live-build, debootstrap, Debian Installer, GRUB, shim | Their Debian licences | Unmodified build tooling and boot components |
| fontTools (Debian `python3-fonttools`) | MIT | One-time tool that outlines the Inter wordmarks (not shipped) |
| Rust crates named in `packages/boswas-desktop/Cargo.lock` and `packages/boswas-bootsplash/Cargo.lock` | Their own licences (from crates.io) | Compiled into the desktop programs and the boot screen at package build time (ADR-0032). The `debian/copyright` files of the two packages name the main crates and their licences; there is no SBOM yet |

> Until 2026-12-08 Boswas-authored files were under the placeholder
> `LicenseRef-Boswas-Internal` (internal use by Boswas Group only). Since
> Boswas OS is for public use, the owner chose the MIT License for them
> (ADR-0079). This does not change the Debian components, which keep their
> own licences; distributing an image publicly still means offering their
> corresponding sources (above).
