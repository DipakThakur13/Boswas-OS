# Building Boswas OS

## TL;DR

```sh
./build.sh     # → build/output/Boswas-OS-v3-alpha-amd64.{iso,sha256,manifest.txt,sbom.cdx.json}
               #   and its sources: .source-debian.tar, .source-live-build.tar, .source-boswas.tar.xz
./test.sh      # static, package, image and QEMU boot tests
```

`make build`, `make test`, `make test-quick`, `make clean` and `make help`
wrap the same scripts.

## Build hosts

| Host | How it builds | Requirements |
|------|---------------|--------------|
| Debian 13 (trixie) | Natively (`./build.sh` as root, or `sudo ./build.sh`) | `apt install live-build debootstrap xorriso squashfs-tools mtools dosfstools grub-efi-amd64-bin grub-pc-bin dpkg-dev debhelper dh-apparmor build-essential librsvg2-bin fonts-lato python3 openssl rsync git cargo rustc pkgconf libgbm-dev libinput-dev libpam0g-dev libpixman-1-dev libseat-dev libudev-dev libxkbcommon-dev fonts-inter`; for `test.sh` also `lintian apparmor gcc-mingw-w64-x86-64-win32 qemu-system-x86 ovmf python3-pyside6.qtwidgets qt6-qpa-plugins` (for the boot test's `tpm` scenario also `swtpm`, `qemu-utils` and `python3-virt-firmware`); 25 GB free (`BOSWAS_MIN_FREE_GB`) |
| Anything else (Windows + Docker Desktop/WSL2, macOS, other Linux) | Automatically inside `build/container/Containerfile` (`debian:trixie`) | Docker or Podman; the container runs `--privileged` because live-build mounts `/proc`, `/sys` and `/dev` in its chroot |
| Another Linux, without a container | Natively at your own risk: `BOSWAS_ALLOW_UNSUPPORTED_HOST=1`, from packages built beforehand (`--debs`); see [Building on a host that is not Debian 13](#building-on-a-host-that-is-not-debian-13) | Debian 13's `live-build` and `debian-archive-keyring`, debootstrap and the image tools above; how the round-8 image was built (on Ubuntu 24.04) |

On Windows, run the scripts from Git Bash or WSL. `./build.sh` detects that
the host is not Debian 13 and builds the `boswas-os-builder:trixie` image. It
then re-runs itself inside that container with the repository bind-mounted at
`/src`.

Force a mode with `--container` or `--native`.

Network access during a build: deb.debian.org (the image, or the mirrors
named by `BOSWAS_MIRROR` and `BOSWAS_MIRROR_SECURITY`) and, since the
native desktop, **crates.io** (the Rust packages, see below). Both are
needed on every build host and inside the container; with `--debs`,
crates.io only where the packages are built.

## What `build.sh` does

1. **Preflight.** Checks the host (Debian 13, root), the required tools and
   the free disk space (25 GB unless `BOSWAS_MIN_FREE_GB` says otherwise).
2. **Packages.** Builds the fourteen Boswas device packages (every
   directory of `packages/`) with `dpkg-buildpackage`, and the Control
   Plane server package into `server/` (never part of the image). The
   unit tests of the CLI, WinCompat, the device agent, the Compatibility
   Manager, Control Center, the system applications, the Control Plane,
   the native desktop and the boot screen run during the build.
   `boswas-desktop` and `boswas-bootsplash` are compiled with cargo from
   their committed `Cargo.lock` (see [Rust packages](#rust-packages)).
   With `--debs=DIR` it builds nothing and takes the packages that
   `build/scripts/build-packages.sh DIR` built beforehand (the Control
   Plane's in `DIR/server`): it checks that `boswas-os` and the Control
   Plane's package are there, and never deletes `DIR`. In container mode
   `DIR` must be inside the repository, given relative to it.
3. **Metadata.** Writes `/usr/lib/boswas/image-info`: build ID, date, git
   commit, dirty flag, configuration hash, live-build version.
4. **Firmware index.** `build/scripts/firmware-index.sh` reads the
   Contents indices of Debian's `non-free-firmware` area from
   `BOSWAS_MIRROR` and writes the index the image installs as
   `/usr/share/boswas/firmware/index.tsv` (which package ships which
   firmware file; 4,941 files in the round-8 build). `boswas-sysops
   firmware-report` and `boswas hwreport` read it.
5. **Staging.** Assembles the live-build tree in an isolated work directory
   from `config/live-build`, adding:
   - the Boswas `.deb` files
   - the boot menu splash and installer banner rendered from SVG
   - the installer preseed
   - `image-info` and the firmware index

   Host file modes are normalised.
6. **Image.** Runs `lb config` and `lb build`, pulling everything else from
   the build mirrors (`BOSWAS_MIRROR`, `BOSWAS_MIRROR_SECURITY`, by
   default deb.debian.org). The image's own APT sources name
   `BOSWAS_MIRROR_BINARY` and `BOSWAS_MIRROR_BINARY_SECURITY` instead, so
   a local cache used for building never ends up in the image.
7. **Collect.** Moves the ISO to `build/output/` (copies it with
   `--keep-work`), writes the SHA-256 file, the human-readable manifest,
   `build/manifest/<build-id>.json` and the **SBOM**,
   `Boswas-OS-v3-alpha-amd64.sbom.cdx.json` (see [The SBOM](#the-sbom)),
   and copies the Control Plane's package next to them. With the sources
   (the default, ADR-0080) it also writes
   `Boswas-OS-v3-alpha-amd64.source-debian.tar` (the source packages of
   every Debian package installed in the image, and of live-build and
   xorriso, which live-build fetched with `apt-get source` during
   `lb build`; `build/scripts/extra-sources.py` then adds what that stage
   misses: the source of every package its binary stage installed to make
   the medium, such as GRUB (`grub2`), shim and isolinux, and every source
   named in `Built-Using`, such as the signed kernel's `linux`, all at the
   exact versions; a source it cannot fetch fails the build),
   `.source-live-build.tar` (live-build's configuration
   as built), `.source-boswas.tar.xz` (this repository at the built commit,
   `git archive`; the working tree when it has uncommitted changes),
   `.source-missing.txt` (live-build's list of binary packages whose source
   it could not fetch) and `.source.sha256`. Only the Boswas packages may be
   on that list, whose source is the repository tar
   (`build/scripts/check-sources.py`); any other package fails the build,
   because the image could not be given to anyone.
8. **Cleanup.** Removes the chroot and binary trees. The package cache is
   kept to speed up the next build.

Logs go to `build/logs/build-<timestamp>.log`. A failed build prints the log
location and keeps the work tree for inspection.

### Guard rails

`config/live-build/config/hooks/live/0100-boswas-verify.hook.chroot` runs
inside the image and **fails the build** if:

- a required package is missing, among them (since ADR-0072) `cups`,
  `avahi-daemon`, `sssd`, `realmd`, `orca`, `speech-dispatcher`,
  `thunderbird`, `libreoffice-writer`, `chromium`, `clevis-tpm2`,
  `clevis-initramfs` and `tpm2-tools`
- an excluded package slipped in, among them `cups-browsed`,
  `system-config-printer` and `notification-daemon`, or any installed
  package provides `notification-daemon` (since ADR-0073: the round-8
  image had `xfce4-notifyd`, which provides it; a pin stops a package by
  name, not a package that provides the excluded name)
- nftables, auditd or AppArmor is not enabled
- sudoers does not validate
- `boswas info` does not run
- `boswas-winapp` does not run, or the `boswas-winapp` AppArmor profile does
  not compile against Debian's kernel feature set
- the device agent is not enabled, `boswas-device` cannot validate the
  shipped `device.conf`, the session agent is not enabled for user sessions,
  or the Compatibility Manager does not import
- `wine32`, a foreign dpkg architecture (i386 multiarch) or the Control
  Plane appears in the image
- the native desktop is incomplete: `boswas-compositor`, `boswas-shell` or
  `boswas-session` is missing or does not run, the session entry is
  missing, a Plasma session is installed, greetd is not enabled or does
  not read `/etc/boswas/greetd.toml`, the greeter user or the text-login
  fallback is missing, the image signs a user in automatically, the lock
  screen's PAM service is missing, or the shipped compositor defaults do
  not enforce the lock and trust policy
- the boot screen is missing from an initramfs, its client is not there
  under the name the disk-unlock helper calls, Plymouth is in an
  initramfs, or `boswas-bootsplashd --self-test` fails
- an initramfs lacks the TPM unlock step
  (`scripts/local-top/boswas-tpm-unlock`, ADR-0070)
- the Boswas Prism icon themes are missing or are not the default

### Where state lives

| | Native mode | Container mode |
|-|-------------|----------------|
| Work tree | `/var/tmp/boswas-os-build` (`BOSWAS_WORK_DIR`) | volume `boswas-os-build` → `/var/cache/boswas/work` |
| live-build cache | `build/cache` (`BOSWAS_CACHE_DIR`) | volume `boswas-os-build` → `/var/cache/boswas/lb-cache` |
| Outputs, logs, manifests | `build/output`, `build/logs`, `build/manifest` | same (bind-mounted repository) |

`./clean.sh` removes outputs and work trees. `./clean.sh --cache` also drops
the cache and the volume. `./clean.sh --all` also removes the builder image.

### Options and environment

| Option / variable | Effect |
|-------------------|--------|
| `--keep-work` | Keep the live-build tree (chroot, binary) after the build; the ISO is then copied out of it, not moved |
| `--clean-cache` | Drop cached packages and the bootstrap before building |
| `--no-source` | Do not fetch the sources (about 15 GB and an hour more): for quick development builds only. An image given to anyone must come with its sources (ADR-0080); the build says so, and the manifest records "not built" |
| `--debs=DIR` | Build the image from the packages `build/scripts/build-packages.sh DIR` built beforehand (the Control Plane's in `DIR/server`) instead of building them; in container mode `DIR` must be inside the repository, given relative to it. Package CI and the image build become separate steps |
| `BOSWAS_MIRROR`, `BOSWAS_MIRROR_SECURITY` | The Debian mirrors the build reads (bootstrap, chroot, the firmware index): a local Debian mirror or caching proxy (e.g. apt-cacher-ng), HTTP or HTTPS. Never written into the image |
| `BOSWAS_MIRROR_BINARY`, `BOSWAS_MIRROR_BINARY_SECURITY` | The Debian mirrors the image's own APT sources name, which installed devices use (default `http://deb.debian.org/debian/` and `http://deb.debian.org/debian-security/`; APT checks the signed Release files either way). Set them for HTTPS sources or an organisation's mirror |
| `BOSWAS_MIN_FREE_GB` | Free space the build requires in the work directory before it starts, a whole number of GB (default 60 with the sources, 25 with `--no-source`). The round-8 build ran with 14; at its lowest point 7 GB were left, with the package cache deleted by hand during the build |
| `BOSWAS_ALLOW_UNSUPPORTED_HOST=1` | Allow `--native` on a host that is not Debian 13, at your own risk |
| `BOSWAS_CONTAINER_RUNTIME` | `docker` or `podman` |
| `BOSWAS_BUILDER_IMAGE` | Builder image tag; pin a digest for release builds |

The four mirror variables and `BOSWAS_MIN_FREE_GB` are passed into the
builder container. `tests/static/test_sources.sh` checks that
`config/live-build/auto/config` names no mirror itself and, where
live-build is installed, runs `lb config` with HTTPS mirrors and reads
them back.

### The SBOM

Every build writes `build/output/Boswas-OS-v3-alpha-amd64.sbom.cdx.json`
with `build/scripts/generate-sbom.py`: CycloneDX 1.5 JSON with every
Debian package of the image (from the chroot's dpkg status, before the
chroot is removed) and its licences from its copyright file, every
`boswas-*` package with its SHA-256, and every Rust crate of both
`Cargo.lock` files with its checksum and licence (ADR-0069, ADR-0072). The
round-8 image's SBOM has 2,028 components. Signing it, with the ISO and
the manifest, is the release manager's step on the signing host
([release-signing.md](../security/release-signing.md)).

### Building on a host that is not Debian 13

The builder container is the supported way. Round 8's image was built
natively on Ubuntu 24.04 instead, and this is what it took:

1. **The packages first:** `build/scripts/build-packages.sh DIR`, with
   Rust 1.85 and the build dependencies of each `debian/control`. On that
   host they came from rustup and pip, which dpkg cannot see, so the
   packages were built with `dpkg-buildpackage -d`; a release build
   belongs in the Debian 13 builder container.
2. **Debian 13's live-build and `debian-archive-keyring`**, installed from
   their `.deb` files from deb.debian.org (debootstrap needs Debian's
   keyring to check trixie), and `xorriso`, `squashfs-tools`, `mtools`,
   `dosfstools`.
3. **Plain HTTP to Debian.** live-build's default mirrors are
   `http://`. Where plain HTTP to deb.debian.org does not resolve, or an
   outgoing proxy re-signs TLS with a certificate that APT inside the
   chroot does not trust, run a local caching proxy that takes the
   chroot's plain-HTTP requests for `deb.debian.org` and
   `security.debian.org` and fetches them over HTTPS, and point
   `http_proxy` at it; live-build, debootstrap and the firmware index use
   it. APT in the chroot still checks Debian's signed Release files, so
   that proxy is not trusted for content. Do not put proxy or CA settings
   into the chroot: they belong to one host and could leak into the
   image.
4. **The build:**

   ```sh
   sudo env BOSWAS_ALLOW_UNSUPPORTED_HOST=1 BOSWAS_MIN_FREE_GB=14 \
       http_proxy=http://127.0.0.1:3142 ./build.sh --native --debs=DIR
   ```

   (`BOSWAS_MIN_FREE_GB=14` and the proxy's address are those of that
   host.) The ISO took about 16½ minutes and 1.5 GB of downloads; the
   Rust packages 5½ minutes and the others, with their tests, 12.

## Reproducibility

Every build records:

- the Debian suite and every installed package with its version (manifest)
- the git commit and the dirty flag
- the build timestamp
- the live-build and debootstrap versions
- the builder image
- a hash of all build inputs (`config_hash`: relative paths and content, so
  checkouts in different directories hash identically)
- the SBOM of the image (CycloneDX 1.5)

`SOURCE_DATE_EPOCH` is the commit time for clean, committed trees.

**Not yet.** Bit-for-bit identical rebuilds also need the package inputs
pinned to a `snapshot.debian.org` timestamp (see the roadmap). Until then, a
rebuild picks up newer Debian (security) updates, and the manifest shows
exactly which versions were used.

## Changing the image

| To change | Edit |
|-----------|------|
| Packages | `config/live-build/config/package-lists/*.list.chroot`. Document why in `docs/architecture/package-manifest.md` |
| Exclusions | `config/live-build/config/archives/boswas-exclude.pref.chroot` |
| Version or name | `config/boswas/release.conf`, then `debian/changelog` of each package and `boswas_cli/__init__.py` (`test.sh` checks they match) |
| Security settings | `security/…`, installed by `packages/boswas-security/debian/rules` |
| Desktop defaults and artwork | `desktop/…`, installed by `packages/boswas-branding/debian/rules` |
| Colours, radii, type, motion | `desktop/ui/tokens.json`, then `python3 desktop/ui/tools/build_kde_colors.py` and `python3 desktop/icons/tools/build_prism.py` to regenerate the colour schemes and icons (the tests fail on stale files). The Rust packages pick the file up when they are rebuilt; the Qt applications read the installed file |
| The look of the Boswas Qt applications | `desktop/ui/qt/boswas_fluent` (the toolkit, installed by `packages/boswas-branding/debian/rules`); `python3 -m boswas_fluent.gallery` shows every widget ([README](../../desktop/ui/qt/README.md)) |
| Compositor defaults and policy | `packages/boswas-desktop/config/compositor.toml` (shipped defaults); on a device `/etc/boswas/compositor.toml` |
| Login, session, lock | `packages/boswas-desktop/session/` |
| The emoji panel's data | `packages/boswas-desktop/tools/build_emoji.py` regenerates `crates/boswas-shell/data/emoji.tsv` from Debian's `unicode-data` and `unicode-cldr-core`; `--check` fails on a stale file (ADR-0058) |
| Boot screen | `packages/boswas-bootsplash/` (artwork from `desktop/branding/`) |
| Installer policy | `installer/configuration/preseed.cfg` |
| Boot menu | `config/live-build/config/bootloaders/grub-pc/` and `desktop/branding/boot-splash.svg` |

## Test stages

`./test.sh` runs these stages in order and writes one report:

1. static checks, including 64-bit-only, no shell execution, no Boswas ID
   implementation and service hardening
2. Boswas packages (lintian, contents, packaging checks for the agent, the
   Compatibility Manager and the Control Plane, CLI unit tests; for the
   desktop: the programs, the service bridge, the session and portal
   files; for `boswas-apps`: every application's launcher, desktop entry,
   manual page, module and icon, the reminders autostart entry and the
   `x-terminal-emulator` alternative)
3. unit tests: WinCompat, device agent, Compatibility Manager and Control
   Center (Qt offscreen), the system applications, and Control Plane,
   including the real agent against the real Control Plane over mutual
   TLS; the design tokens, the Qt toolkit and the icon packs; and the two
   Rust workspaces (`cargo test --locked`), which include the compositor's
   end-to-end tests on its headless back end and the service backends'
   integration tests against private `dbus-daemon` processes. Without
   cargo the Rust suites are reported as SKIP
4. WinCompat test fixtures: compiles the Windows test application from
   `tests/compatibility/fixtures/` with MinGW-w64, writes manifests pinned to
   its hash, and packs them into a fixtures ISO
5. package manifest resolution
6. image tests: artifacts, extraction, ISO contents, packages, security,
   compatibility, device management (no identity baked in, enabled units,
   64-bit and 32-bit Windows runtime)
7. **WinCompat runtime** (`tests/compatibility/test_winapp_runtime.sh`)
8. **Device management runtime** (`tests/device/test_device_runtime.sh`):
   in the image, the device agent, a user's session agent, the
   Compatibility Manager window (offscreen) and a Control Plane started from
   the sources. It covers local and remote install, launch, stop, repair and
   remove with real Wine, policies, offline operation and the audit trail
9. QEMU boot test: the boot screen, the login screen, the Boswas desktop
   (shell, a window, the lock), the Boswas terminal, file manager and
   calculator, the device agent, the session agent, the Compatibility
   Manager on the desktop and a Control Plane round trip under the real
   kernel's AppArmor. `--install-test` adds the installations (scenario
   `full`): with and without internet access, and `tpm` (below). **This
   stage has not been run since the native desktop replaced Plasma**; its
   checks were rewritten for the new desktop. In round 8 the image was
   booted, installed and unlocked in QEMU step by step with a scratch
   driver, not by this script (ADR-0072), and stages 5 to 8 did not run
   either

A stage that exits non-zero without recording a failure, such as a crashed
test script, is itself recorded as a FAIL. Tests that never ran can therefore
not pass silently.

The WinCompat runtime stage installs and launches the test application as an
unprivileged user, with the image's own Wine, bubblewrap and boswas-compat:

- **Mounts:** the image root goes through a throw-away overlay and is entered
  with `pivot_root`, not `chroot`, because the kernel refuses the user
  namespaces bubblewrap needs inside a chroot.
- **AppArmor:** Docker Desktop's WSL2 kernel has no AppArmor, so this stage
  reports the AppArmor layer as SKIP. The QEMU boot test attaches the
  fixtures ISO as a second CD and checks enforcement with the real kernel.

## Rust packages

`packages/boswas-desktop` (five crates: `boswas-ui`, `boswas-compositor`,
`boswas-services`, `boswas-services-bridge` and `boswas-shell`) and
`packages/boswas-bootsplash` are Rust (ADR-0032).

| | |
|-|-|
| Toolchain | `rustc` and `cargo` 1.85, the versions in Debian 13. Both workspaces set `rust-version = "1.85"`. A newer toolchain works for development; code and dependencies must still build with 1.85 |
| Dependencies | The crates named in each `Cargo.lock`, downloaded from **crates.io** by cargo during the build and checked against the lock file. `debian/rules` and the tests use `--locked`: a build fails instead of changing the lock file |
| System libraries | `libseat-dev`, `libinput-dev`, `libudev-dev`, `libgbm-dev`, `libpixman-1-dev`, `libxkbcommon-dev`, `libpam0g-dev`, found through `pkgconf` |
| Fonts at build time | `fonts-inter` for `boswas-bootsplash`: its `build.rs` embeds the outlines of Inter's glyphs (ADR-0050). Every build fails without it and says what to install: the fallback to Orbitron from the repository is gone (ADR-0106) |
| Programs the tests start | `dbus-daemon` for the service backends' integration tests (they fail without it). `grim`, `Xwayland` and `xclock` for three of the compositor's end-to-end tests, which skip themselves without them |
| Where build products go | Package build: `build/` inside the staged package (cargo home and target directory; removed with the stage). Tests: the test work directory. Development: `target/` in the workspace (git-ignored) |
| Adding or updating a crate | Change `Cargo.toml`, run `cargo update -p NAME` (or `cargo build`) with network access, check that `cargo +1.85.0 build --locked` still works, and commit `Cargo.lock` with the change |
| Release profile | Thin LTO, integer overflow checks on, and in `boswas-desktop` an abort on a panic (ADR-0032). One exception: `boswas-desktop` builds tiny-skia without overflow checks (`[profile.release.package.tiny-skia]` in its `Cargo.toml`), as tiny-skia's own releases are; with the checks its pixel pipelines are neither vectorised nor inlined and drawing costs several times as much (ADR-0064). Debug builds keep the checks everywhere |
| `unsafe` | In shipped code (`src/`) only in the files listed in `tests/static/test_sources.sh`; the static stage fails on any other |

A build host without access to crates.io cannot build these two packages.
Vendoring the crates is planned (ADR-0032).

```sh
cd packages/boswas-desktop
cargo build --locked                                  # debug build of all five crates
cargo test --locked --workspace \
    --features boswas-ui/text,boswas-ui/icons,boswas-ui/images
cd ../boswas-bootsplash && cargo test --locked
```

The desktop workspace has unit tests in every crate and four sets of
tests that start real programs:

- `crates/boswas-compositor/tests/headless.rs`, `invisible.rs` and
  `taskview.rs`: end-to-end tests that start the real
  `boswas-compositor` binary on its headless back end and drive it with
  real clients, injected keys and the control socket.
  They check that an ordinary client is offered no privileged protocol
  and a program the compositor starts is; that the public control socket
  answers `version`, `lock`, `reload-config`, `outputs` and `capture`
  only; a window's life from mapping to closing, with a screenshot; the
  window picker, Task View, the snap keys and the window menu; that a
  program (`grim`) gets a picture of the screen only after the answer
  "allow" and never while the session is locked; an X11 program
  (`xclock`) through Xwayland; and that a locked session stays locked
  when the lock screen dies and unlocks only through a lock client;
  that a fully transparent single-pixel layer surface and a small
  surface in front damage no more than themselves, and that Task View
  opened again draws nothing it drew before (ADR-0064). They need
  `xkb-data` and a writable `/tmp`, no graphics device and no fonts.
- `crates/boswas-services/tests/it`: the service backends against two
  private `dbus-daemon` processes per test and scripted stand-ins for the
  system daemons (`crates/boswas-services/README.md`). Sockets go under
  `/tmp`, because socket paths are short.
- `crates/boswas-services-bridge/tests/bridge.rs`: the bridge program
  itself.
- `crates/boswas-shell/tests/`: the real compositor with the real shell:
  opening a screenshot from its notice (`opening.rs`), the clipboard
  history and the emoji panel (`clipboard.rs`), and the desktop icons and
  the widgets board (`desktop.rs`).

[verification.md](../architecture/verification.md) has the counts and
what the tests do not reach.

## Developing the desktop

The compositor runs without a virtual terminal in two ways:

```sh
cd packages/boswas-desktop

# In a window inside your own Wayland or X11 session (OpenGL ES):
cargo run -p boswas-compositor -- --backend winit

# Without any display, rendering in software into memory:
cargo run -p boswas-compositor -- --backend headless --headless-size 1280x800 --print-env
```

- `--print-env` prints `WAYLAND_DISPLAY` and `BOSWAS_COMPOSITOR_SOCKET`
  once the compositor is ready. Start clients with that `WAYLAND_DISPLAY`
  (`WAYLAND_DISPLAY=wayland-1 firefox-esr`).
- The compositor starts the shell from `[shell] command`, by default
  `/usr/libexec/boswas/boswas-shell`. From a checkout, pass a
  configuration that names your build:
  `--config dev.toml` with `[shell] command = ["target/debug/boswas-shell"]`
  and `[lock] command = ["target/debug/boswas-shell", "--lock"]`, or use
  `--no-shell`.
- `-- COMMAND` starts a program as an ordinary client once the compositor
  is ready.
- Under an X11 session the `winit` back end also needs `libxkbcommon-x11-0`
  (a Suggests of the package).
- `boswas-compositor --send version|lock|reload-config|outputs|capture
  [--control-socket PATH]` talks to a running compositor. Everything else
  on the control socket (window list, screenshots, input injection with
  `--test-input`) needs a trusted connection; for development,
  `[policy] privileged_protocols = "all"` in the `--config` file makes
  the socket file trusted. Never set that on a device. The protocol is in
  `docs/architecture/platform-contracts.md`.
- `BOSWAS_LOG=debug` (or `boswas_compositor=trace`) sets the log filter;
  messages go to standard error. `info,boswas_compositor::stats=debug`
  adds, once a second per output, the frames drawn, their cost and how
  much of the screen they drew again (any backend).
- `BOSWAS_RENDERER=auto|gles|pixman` chooses how the `udev` backend draws
  (ADR-0045).
- A debug build of the shell runs without the real system services when
  `BOSWAS_SHELL_FAKE_SERVICES` is set: a stand-in inside the shell reports
  a plausible system, so every flyout can be tried on a development
  machine. Release builds do not contain it.
- X11 applications need `Xwayland` on the development machine; without it
  the compositor logs that and runs without X11.
- The lock screen authenticates with PAM service `boswas-lock`. Without
  `/etc/pam.d/boswas-lock` on the development machine every password is
  refused and a locked nested session can only be ended by stopping the
  compositor.

The `udev` back end (real hardware) needs a free virtual terminal and a
logind or seatd session: log in on a text console and run
`boswas-session`. It has not been run on hardware yet.

Review frames of the boot screen (every state, the intro, the ring, the
glide and the fades as PNG files, a contact sheet, and an animated preview
where `ffmpeg` is installed):
`cargo run --release --example frames -- OUTDIR 1920x1080` in
`packages/boswas-bootsplash` (see its README).

## Boot test speed

`./test.sh` boots the ISO in QEMU twice:

- UEFI with Secure Boot enforced, through the GRUB menu, to the desktop
- direct kernel boot with a serial console, for functional checks

Screenshots and serial logs are saved to `build/logs/boot-test/`. With
`/dev/kvm` this takes a few minutes. Without it, QEMU emulates the CPU (TCG)
and the test can take 30–60 minutes. Docker Desktop does not expose
`/dev/kvm` to containers. For fast boot tests, use a Linux host with KVM and
Docker/Podman, or a Debian 13 machine (native mode). `./test.sh --no-boot`
skips the boot test.

**Qt programs under TCG.** Without KVM the boot test gives QEMU
`-cpu max`, which offers AVX2. QEMU's emulation loads all 32 bytes of an
AVX2 masked load and faults where a processor does not, and Qt 6.8's AVX2
blend uses such loads at the edges of an image, so a Qt program can end
with SIGSEGV there that it never meets on a computer (Files did on the
round-8 image; the toolkit's glass is padded against it since ADR-0073).
Repeat such a crash with KVM before calling it a bug of the program.
`-cpu max,-avx2`, or `QT_NO_CPU_FEATURE=avx2` in the session (Qt reads
names separated by spaces, not commas), would avoid it; neither is set
yet.

**Scenario `tpm`** (device encryption, ADR-0070 and ADR-0072), part of
`./test.sh --install-test`, or alone:

```sh
python3 tests/boot/qemu_boot_test.py --iso build/output/Boswas-OS-v3-alpha-amd64.iso \
    --out build/logs/boot-test --scenario tpm
```

It needs `swtpm`, `qemu-img` and OVMF's `OVMF_CODE_4M.secboot.fd` (it
reports SKIP without one of them) and `OVMF_VARS_4M.ms.fd`, and
`virt-fw-vars` (`python3-virt-firmware`) for the recovery part, which it
skips without it. A software TPM 2.0 on
QEMU's CRB interface, OVMF with Secure Boot and the Microsoft keys, the
ISO as a USB stick and an NVMe disk, no network but the test preseed. It
checks that the offline installation shows the recovery key once with its
ID (it answers the note and then "Yes" to "Have you written down the
recovery key?"), that the first start asks for the installer's passphrase
and seals the TPM protector to PCR 7 with the passphrase removed, that the
initramfs has the TPM unlock step, clevis and the crypttab, that the
second start needs no passphrase and `boswas status` passes, that the key
is in no log, debconf database or journal, that with Secure Boot turned
off in the firmware variables the boot screen asks for the recovery key
and the key opens the disk, and that `tpm-reseal` brings TPM unlock back.
Each start is a cold start of QEMU (a warm reboot with swtpm crashed QEMU
8.2 once). Without KVM the installation alone took 68 minutes in round 8;
the scenario allows it at least four hours. The scenario was written from
the manual boots of round 8 and its detector of the installer's note was
checked against their screenshots; **it has not run end to end**.

## Troubleshooting

- **"The repository … is not signed" / "Not live until …".** The host clock
  is wrong. APT rejects signatures from the future. Sync the clock (on
  Windows: Settings → Time & language → Date & time → Sync now). Docker
  Desktop and WSL take their time from the host.
- **`cargo` fails with "failed to get … from crates.io" or "the lock file
  needs to be updated but --locked was passed".** The first means the build
  host cannot reach crates.io. The second means `Cargo.toml` changed
  without `Cargo.lock`: update the lock file on a machine with network
  access and commit it.
- **The build stops in `0100-boswas-verify`.** The message names what
  differs from the manifest. That is intentional; fix the cause and do not
  remove the check.
- **"Permission denied" before live-build starts.** A script in
  `build/scripts/` lost its executable bit (until b963ef6,
  `firmware-index.sh` had it in no checkout). `git ls-files -s
  build/scripts/` shows `100755` for every script but `lib.sh`; the
  static stage checks it.
- **"need at least 25 GB free".** Free space in the work directory, or
  set `BOSWAS_MIN_FREE_GB` lower if you know the build fits: the round-8
  build ran with 14, and its package cache was deleted by hand during the
  build to keep 7 GB free.
- **apt in the chroot cannot fetch** (a name that does not resolve, or a
  TLS error behind a proxy that re-signs certificates). See
  [Building on a host that is not Debian 13](#building-on-a-host-that-is-not-debian-13):
  a local proxy that fetches over HTTPS, or a reachable mirror in
  `BOSWAS_MIRROR` and `BOSWAS_MIRROR_SECURITY`.
- **Leftover mounts after an interrupted native build.** The scripts unmount
  everything below the work tree before deleting it, and refuse to delete if
  anything is still mounted.
