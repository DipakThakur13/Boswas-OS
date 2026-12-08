#!/usr/bin/env bash
# Build the Boswas OS live/installer ISO.
#
#   ./build.sh                 build (container mode automatically on non-Debian-13 hosts)
#   ./build.sh --container     always build inside the boswas-os-builder container
#   ./build.sh --native        build on this Debian 13 host (requires root)
#
# Options:
#   --keep-work      keep the live-build working tree after the build
#   --clean-cache    drop the live-build package/bootstrap cache first
#   --no-source      skip the source tars (quick development builds only: an
#                    image given to anyone must come with its sources)
#   --debs=DIR       use the Boswas packages already built into DIR by
#                    build/scripts/build-packages.sh (the server package in
#                    DIR/server) instead of building them; in container mode
#                    DIR must be inside the repository, given relative to it
#   -h, --help       show this help
#
# Environment:
#   BOSWAS_MIRROR / BOSWAS_MIRROR_SECURITY   Debian mirrors used during the build
#   BOSWAS_MIRROR_BINARY / BOSWAS_MIRROR_BINARY_SECURITY
#                                            Debian mirrors the image's APT sources name
#   BOSWAS_MIN_FREE_GB                       free space required in the work directory
#                                            (60 with the sources, 25 without)
#   BOSWAS_WORK_DIR, BOSWAS_CACHE_DIR        native-mode work and cache locations
#   BOSWAS_CONTAINER_RUNTIME                 docker | podman (auto-detected)
#   BOSWAS_BUILDER_IMAGE                     builder image tag (boswas-os-builder:trixie)
#
# Output (build/output/):
#   Boswas-OS-v3-alpha-amd64.iso, .sha256, .manifest.txt, .sbom.cdx.json (CycloneDX SBOM)
#   Boswas-OS-v3-alpha-amd64.source-debian.tar      the sources of its Debian packages
#   Boswas-OS-v3-alpha-amd64.source-live-build.tar  live-build's configuration, as built
#   Boswas-OS-v3-alpha-amd64.source-boswas.tar.xz   this repository at the built commit
#   Boswas-OS-v3-alpha-amd64.source-missing.txt     binary packages without their source
#   Boswas-OS-v3-alpha-amd64.source.sha256          their checksums
#   boswas-control-plane_<version>_all.deb (server package, not in the ISO)
# Build records: build/manifest/   Logs: build/logs/
set -Eeuo pipefail
# shellcheck source=build/scripts/lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/build/scripts/lib.sh"
load_release

mode="auto" keep_work=false clean_cache=false prebuilt_debs="" with_source=true
for arg in "$@"; do
	case "$arg" in
		--container) mode="container" ;;
		--native) mode="native" ;;
		--keep-work) keep_work=true ;;
		--clean-cache) clean_cache=true ;;
		--no-source) with_source=false ;;
		--debs=?*) prebuilt_debs="${arg#--debs=}" ;;
		-h|--help) sed -n '2,38p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*) die "unknown option: $arg (see ./build.sh --help)" ;;
	esac
done

if [ "$mode" = "auto" ]; then
	if [ -n "${BOSWAS_IN_CONTAINER:-}" ] || is_supported_build_host; then
		mode="native"
	else
		mode="container"
	fi
fi

OUT="$BOSWAS_REPO_ROOT/build/output"
LOGS="$BOSWAS_REPO_ROOT/build/logs"
MANIFESTS="$BOSWAS_REPO_ROOT/build/manifest"
mkdir -p "$OUT" "$LOGS" "$MANIFESTS"

# --- container mode: re-run this script inside the Debian 13 builder ---------
if [ "$mode" = "container" ]; then
	rt="$(container_runtime)"
	[ -n "$rt" ] || die "this host is not Debian 13 and no docker/podman was found; see docs/development/building.md"
	image="${BOSWAS_BUILDER_IMAGE:-boswas-os-builder:trixie}"
	log "building builder image $image ($rt)"
	"$rt" build -q -t "$image" -f "$BOSWAS_REPO_ROOT/build/container/Containerfile" "$BOSWAS_REPO_ROOT/build/container" >/dev/null
	image_id="$("$rt" image inspect -f '{{.Id}}' "$image")"
	pass=()
	$keep_work && pass+=(--keep-work)
	$clean_cache && pass+=(--clean-cache)
	$with_source || pass+=(--no-source)
	[ -n "$prebuilt_debs" ] && pass+=("--debs=$prebuilt_debs")
	log "starting containerised build (privileged: live-build needs mounts inside its chroot)"
	# Keep Git Bash on Windows from rewriting container paths.
	export MSYS_NO_PATHCONV=1
	exec "$rt" run --rm --privileged \
		-v "$(host_repo_path):/src" \
		-v boswas-os-build:/var/cache/boswas \
		-e BOSWAS_IN_CONTAINER=1 \
		-e BOSWAS_BUILDER_IMAGE="$image ($image_id)" \
		-e BOSWAS_HOST_UID="$(id -u)" -e BOSWAS_HOST_GID="$(id -g)" \
		-e BOSWAS_MIRROR -e BOSWAS_MIRROR_SECURITY -e BOSWAS_MIRROR_BINARY -e BOSWAS_MIRROR_BINARY_SECURITY \
		-e BOSWAS_MIN_FREE_GB -e NO_COLOR \
		-w /src "$image" ./build.sh --native "${pass[@]}"
fi

# --- native mode ----------------------------------------------------------------
[ "$(id -u)" -eq 0 ] || die "native builds need root (live-build creates a chroot). Use sudo, or ./build.sh --container"
if ! is_supported_build_host && [ -z "${BOSWAS_ALLOW_UNSUPPORTED_HOST:-}" ]; then
	die "native builds are supported on Debian 13 (trixie) only; use ./build.sh --container (or set BOSWAS_ALLOW_UNSUPPORTED_HOST=1 at your own risk)"
fi
require_cmds lb debootstrap dpkg-buildpackage dh rsvg-convert python3 xorriso mksquashfs sha256sum rsync git

if [ -n "${BOSWAS_IN_CONTAINER:-}" ]; then
	WORK="${BOSWAS_WORK_DIR:-/var/cache/boswas/work}"
	CACHE="${BOSWAS_CACHE_DIR:-/var/cache/boswas/lb-cache}"
else
	WORK="${BOSWAS_WORK_DIR:-/var/tmp/boswas-os-build}"
	CACHE="${BOSWAS_CACHE_DIR:-$BOSWAS_REPO_ROOT/build/cache}"
fi
mkdir -p "$WORK" "$CACHE"

# The sources need about 35 GB more: the downloaded source packages and the
# tar made of them.
if $with_source; then min_free_gb="${BOSWAS_MIN_FREE_GB:-60}"; else min_free_gb="${BOSWAS_MIN_FREE_GB:-25}"; fi
case "$min_free_gb" in ''|*[!0-9]*) die "BOSWAS_MIN_FREE_GB must be a whole number of GB" ;; esac
free_gb=$(( $(df -Pk "$WORK" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
[ "$free_gb" -ge "$min_free_gb" ] || die "need at least $min_free_gb GB free in $WORK (have ${free_gb} GB)"

git_meta
if [ "$BOSWAS_GIT_COMMIT" != "none" ] && [ "$BOSWAS_GIT_DIRTY" = "false" ] && [ -n "$BOSWAS_GIT_COMMIT_EPOCH" ]; then
	SOURCE_DATE_EPOCH="$BOSWAS_GIT_COMMIT_EPOCH"   # reproducible: tied to the commit
else
	SOURCE_DATE_EPOCH="$(date +%s)"                 # uncommitted tree: wall clock
fi
export SOURCE_DATE_EPOCH
stamp="$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y%m%dT%H%M%SZ)"
BUILD_ID="BOS-${BOSWAS_VERSION_ID}-${stamp}"
LOG="$LOGS/build-${stamp}.log"
exec > >(tee -a "$LOG") 2>&1

on_error() {
	local code=$?
	warn "build FAILED (exit $code). Full log: build/logs/$(basename "$LOG")"
	[ -f "$WORK/lb/build.log" ] && tail -n 30 "$WORK/lb/build.log" >&2 || true
	exit "$code"
}
trap on_error ERR

lb_version="$(dpkg-query -W -f='${Version}' live-build 2>/dev/null || lb --version)"
log "$BOSWAS_NAME $BOSWAS_VERSION - build $BUILD_ID"
log "base: $BOSWAS_BASE_NAME $BOSWAS_BASE_VERSION ($BOSWAS_BASE_CODENAME) $BOSWAS_ARCH, live-build $lb_version"
log "git: $BOSWAS_GIT_COMMIT (dirty: $BOSWAS_GIT_DIRTY); work dir: $WORK"

if $clean_cache; then
	log "dropping live-build cache $CACHE"
	rm -rf "${CACHE:?}"/*
fi

# 1. Boswas packages -----------------------------------------------------------------
if [ -n "$prebuilt_debs" ]; then
	debs="$(cd "$prebuilt_debs" 2>/dev/null && pwd)" || die "--debs: no directory $prebuilt_debs"
	ls "$debs"/boswas-os_*.deb >/dev/null 2>&1 && ls "$debs"/server/boswas-control-plane_*.deb >/dev/null 2>&1 \
		|| die "--debs: $debs holds no boswas-os package or no server/boswas-control-plane package"
	log "using the Boswas packages built beforehand in $debs"
else
	debs="$WORK/debs"
	rm -rf "$debs"
	"$BOSWAS_REPO_ROOT/build/scripts/build-packages.sh" "$debs"
fi

# 2. Image metadata ------------------------------------------------------------------
image_info="$WORK/image-info"
cat > "$image_info" <<EOF
# Boswas OS image build metadata (generated by build.sh)
BOSWAS_NAME="$BOSWAS_NAME"
BOSWAS_VERSION="$BOSWAS_VERSION"
BOSWAS_VERSION_ID="$BOSWAS_VERSION_ID"
BOSWAS_CHANNEL="$BOSWAS_CHANNEL"
BOSWAS_ARCH="$BOSWAS_ARCH"
BOSWAS_BUILD_ID="$BUILD_ID"
BOSWAS_BUILD_DATE="$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y-%m-%dT%H:%M:%SZ)"
BOSWAS_SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH"
BOSWAS_DEBIAN_SUITE="$BOSWAS_BASE_CODENAME"
BOSWAS_GIT_COMMIT="$BOSWAS_GIT_COMMIT"
BOSWAS_GIT_DIRTY="$BOSWAS_GIT_DIRTY"
BOSWAS_CONFIG_HASH="$(config_hash)"
BOSWAS_LIVE_BUILD_VERSION="$lb_version"
EOF

# 3. Firmware index (which Debian package ships which firmware file) ------------------
log "firmware index (Debian non-free-firmware Contents)"
"$BOSWAS_REPO_ROOT/build/scripts/firmware-index.sh" "$WORK/firmware-index.tsv" "$CACHE/boswas-contents"

# 4. live-build tree -----------------------------------------------------------------
lbdir="$WORK/lb"
if [ -d "$lbdir/chroot" ]; then
	log "cleaning previous live-build state"
	(cd "$lbdir" && lb clean noauto >/dev/null 2>&1) || true
fi
"$BOSWAS_REPO_ROOT/build/scripts/prepare-live-config.sh" "$lbdir" "$debs" "$image_info" "$WORK/firmware-index.tsv"
ln -sfn "$CACHE" "$lbdir/cache"

# 5. live-build ---------------------------------------------------------------------------
BOSWAS_SOURCE="$with_source"
export BOSWAS_BASE_CODENAME BOSWAS_ARCH BOSWAS_IMAGE_TAG BOSWAS_MIRROR_BINARY BOSWAS_MIRROR_BINARY_SECURITY BOSWAS_SOURCE
export BOSWAS_ISO_VOLUME="BOSWAS_OS_$(echo "$BOSWAS_IMAGE_TAG" | tr 'a-z-' 'A-Z_')"
log "lb config"
(cd "$lbdir" && lb config)
if $with_source; then
	log "lb build (this takes a while: bootstrap, ~1400 packages, squashfs, ISO, then the sources of every package)"
else
	log "lb build (this takes a while: bootstrap, ~1400 packages, squashfs, ISO; no sources: --no-source)"
fi
(cd "$lbdir" && lb build)

iso_src="$lbdir/Boswas-OS-${BOSWAS_IMAGE_TAG}-${BOSWAS_ARCH}.hybrid.iso"
[ -s "$iso_src" ] || die "live-build finished but produced no ISO ($iso_src)"

# 6. Artifacts ------------------------------------------------------------------------------
iso="$OUT/${BOSWAS_IMAGE_BASENAME}.iso"
log "collecting artifacts into build/output/"
# The previous image is kept, not deleted, until the new one has passed
# ./test.sh: build/previous/<its build ID>/ (one generation; images promoted
# by hand to build/known-good/ are never touched).
if [ -s "$OUT/${BOSWAS_IMAGE_BASENAME}.iso" ]; then
	prev_id="$(sed -n 's/^Build ID: *//p' "$OUT/${BOSWAS_IMAGE_BASENAME}.manifest.txt" 2>/dev/null | head -1)"
	prev_dir="$BOSWAS_REPO_ROOT/build/previous/${prev_id:-unknown-build}"
	rm -rf "$BOSWAS_REPO_ROOT/build/previous"
	mkdir -p "$prev_dir"
	mv "$OUT/${BOSWAS_IMAGE_BASENAME}".* "$prev_dir/"
	mv "$OUT"/boswas-control-plane_*.deb "$prev_dir/" 2>/dev/null || true
	log "previous image kept in build/previous/$(basename "$prev_dir")/"
fi
rm -f "$OUT/${BOSWAS_IMAGE_BASENAME}".* "$OUT"/boswas-control-plane_*.deb
# Moved, not copied, unless the work tree is kept: the image is several GB.
if $keep_work; then cp "$iso_src" "$iso"; else mv "$iso_src" "$iso"; fi
(cd "$OUT" && sha256sum "$(basename "$iso")" > "${BOSWAS_IMAGE_BASENAME}.sha256")
# The Control Plane is a server package: delivered next to the ISO, never in it.
cp "$debs"/server/boswas-control-plane_*.deb "$OUT/"

# The sources (ADR-0080): what a public image must come with. live-build
# fetched the source of every package installed in the image (and of the
# boot loaders, live-build and xorriso) with apt-get source; the Boswas
# packages are not in Debian, so their source is this repository at the built
# commit. A Debian package without its source fails the build: the image
# could not be given to anyone.
source_files=()
if $with_source; then
	log "collecting the sources"
	lb_name="Boswas-OS-${BOSWAS_IMAGE_TAG}"
	[ -s "$lbdir/${lb_name}-source.debian.tar" ] || die "live-build made no source tar ($lbdir/${lb_name}-source.debian.tar)"
	mv "$lbdir/${lb_name}-source.debian.tar" "$OUT/${BOSWAS_IMAGE_BASENAME}.source-debian.tar"
	# What live-build's source stage leaves out: the boot loaders and the other
	# tools its binary stage put on the medium (it asks for them by binary name),
	# and every source named in Built-Using (the signed kernel's is linux).
	python3 "$BOSWAS_REPO_ROOT/build/scripts/extra-sources.py" "$lbdir" "$OUT/${BOSWAS_IMAGE_BASENAME}.source-debian.tar" \
		|| die "the sources of the boot loaders or of a Built-Using package could not be added (see above)"
	source_files+=("${BOSWAS_IMAGE_BASENAME}.source-debian.tar")
	if [ -s "$lbdir/${lb_name}-source.live.tar" ]; then
		mv "$lbdir/${lb_name}-source.live.tar" "$OUT/${BOSWAS_IMAGE_BASENAME}.source-live-build.tar"
		source_files+=("${BOSWAS_IMAGE_BASENAME}.source-live-build.tar")
	fi
	missing="$OUT/${BOSWAS_IMAGE_BASENAME}.source-missing.txt"
	if [ -s "$lbdir/source/missing-source.txt" ]; then cp "$lbdir/source/missing-source.txt" "$missing"; else : > "$missing"; fi
	source_files+=("$(basename "$missing")")
	not_ours="$(python3 "$BOSWAS_REPO_ROOT/build/scripts/check-sources.py" "$missing")" \
		|| die "Debian packages in the image without their source (see $(basename "$missing")):
$not_ours"
	boswas_src="$OUT/${BOSWAS_IMAGE_BASENAME}.source-boswas.tar.xz"
	g=(git -c safe.directory='*' -C "$BOSWAS_REPO_ROOT")
	if [ "$BOSWAS_GIT_COMMIT" != "none" ] && [ "$BOSWAS_GIT_DIRTY" = "false" ]; then
		"${g[@]}" archive --format=tar --prefix="boswas-os-${BOSWAS_VERSION_ID}/" "$BOSWAS_GIT_COMMIT" | xz -T0 -6 > "$boswas_src"
	else
		# An uncommitted tree: its tracked and new files as they were built.
		warn "the source tree has uncommitted changes: source-boswas is the working tree, not a commit"
		"${g[@]}" ls-files -z --cached --others --exclude-standard \
			| tar -C "$BOSWAS_REPO_ROOT" --null -T - --transform "s,^,boswas-os-${BOSWAS_VERSION_ID}/," -cf - \
			| xz -T0 -6 > "$boswas_src"
	fi
	source_files+=("$(basename "$boswas_src")")
	(cd "$OUT" && sha256sum "${source_files[@]}" > "${BOSWAS_IMAGE_BASENAME}.source.sha256")
fi

kernel="$(basename "$(ls "$lbdir"/chroot/boot/vmlinuz-* | sort -V | tail -1)" | sed 's/^vmlinuz-//')"
python3 "$BOSWAS_REPO_ROOT/build/scripts/generate-manifest.py" \
	--image-info "$image_info" \
	--iso "$iso" \
	--packages "$lbdir/Boswas-OS-${BOSWAS_IMAGE_TAG}-${BOSWAS_ARCH}.packages" \
	--output-dir "$OUT" \
	--manifest-dir "$MANIFESTS" \
	--set "debian_version=$(cat "$lbdir/chroot/etc/debian_version")" \
	--set "kernel=$kernel" \
	--set "debootstrap=$(dpkg-query -W -f='${Version}' debootstrap)" \
	--set "builder=${BOSWAS_BUILDER_IMAGE:-native $(. /etc/os-release && echo "$PRETTY_NAME")}" \
	--set "sources=$($with_source && echo "${source_files[*]}" || echo "not built (--no-source)")"

# Software bill of materials, from the image's own package database (before
# the chroot is removed): Debian packages with licences, the Boswas packages
# with their SHA-256, and the Rust crates (docs/security/release-signing.md).
log "SBOM (CycloneDX 1.5)"
python3 "$BOSWAS_REPO_ROOT/build/scripts/generate-sbom.py" \
	--output "$OUT/${BOSWAS_IMAGE_BASENAME}.sbom.cdx.json" \
	--dpkg-status "$lbdir/chroot/var/lib/dpkg/status" --chroot "$lbdir/chroot" \
	--debs "$debs" --image-info "$image_info"

# 7. Clean temporary state -------------------------------------------------------------
if $keep_work; then
	log "keeping work tree in $lbdir (--keep-work)"
else
	log "removing live-build chroot and binary trees (package cache kept in $CACHE)"
	(cd "$lbdir" && lb clean noauto >/dev/null 2>&1) || true
	safe_rm_tree "$lbdir"
	rm -rf "$WORK/debs" "$image_info" "$WORK/firmware-index.tsv"   # never a --debs directory
fi

if [ -n "${BOSWAS_HOST_UID:-}" ]; then
	chown -R "$BOSWAS_HOST_UID:${BOSWAS_HOST_GID:-$BOSWAS_HOST_UID}" "$OUT" "$LOGS" "$MANIFESTS" \
		"$BOSWAS_REPO_ROOT/build/previous" 2>/dev/null || true
fi

ok "ISO:       build/output/$(basename "$iso") ($(du -h "$iso" | cut -f1))"
ok "SHA-256:   build/output/${BOSWAS_IMAGE_BASENAME}.sha256"
ok "Manifest:  build/output/${BOSWAS_IMAGE_BASENAME}.manifest.txt, build/manifest/${BUILD_ID}.json"
ok "SBOM:      build/output/${BOSWAS_IMAGE_BASENAME}.sbom.cdx.json"
if $with_source; then
	ok "Sources:   build/output/${BOSWAS_IMAGE_BASENAME}.source-*.tar* ($(du -ch "${source_files[@]/#/$OUT/}" | tail -1 | cut -f1)), checksums in ${BOSWAS_IMAGE_BASENAME}.source.sha256"
else
	warn "Sources:   not built (--no-source): do not give this image to anyone"
fi
ok "Server:    build/output/$(basename "$(ls "$OUT"/boswas-control-plane_*.deb)") (Control Plane, not in the image)"
ok "Next:      ./test.sh"
