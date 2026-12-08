#!/usr/bin/env bash
# Upload the signed Boswas repository (and, if asked, a release's images) to the update server (ADR-0081).
#
#   build/scripts/upload-updates.sh --repo DIR --keyring FILE --to DEST [--images DIR --version VERSION]
#
#   --repo DIR       the repository release-repo.py published (pool/, dists/)
#   --keyring FILE   the public key devices trust (config/apt/boswas-archive-keyring.pgp): every channel is
#                    verified with it before anything is uploaded
#   --to DEST        an rsync destination: user@host:/srv/www/updates or a local directory; DEST/boswas/ is
#                    the repository devices name (REPOSITORY="https://<host>/boswas" when DEST is the web root)
#   --images DIR     also upload a release's files from DIR (build/output: the ISO, its checksums and
#                    signatures, its SBOM and manifest, its sources) to DEST/images/VERSION/
#   --version V      the release's version for --images (3.0~alpha1)
#   --dry-run        show what would be sent, send nothing
#
# The order keeps every device consistent while it runs: the packages go first and are never replaced or
# deleted (a published file is immutable; one with the same name and other content is an error, not an
# overwrite); then the indexes, put in place together at the end (--delay-updates), so a device never reads
# an index that names a package not there yet, and an old index's by-hash files stay until the new ones are in.
# Nothing here signs: signing happens on the signing host (docs/security/release-signing.md).
set -Eeuo pipefail

repo="" keyring="" dest="" images="" version="" dry=()
while [ $# -gt 0 ]; do
	case "$1" in
		--repo) repo="${2:?}"; shift 2 ;;
		--keyring) keyring="${2:?}"; shift 2 ;;
		--to) dest="${2:?}"; shift 2 ;;
		--images) images="${2:?}"; shift 2 ;;
		--version) version="${2:?}"; shift 2 ;;
		--dry-run) dry=(--dry-run); shift ;;
		-h|--help) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*) echo "upload-updates: unknown option: $1" >&2; exit 2 ;;
	esac
done
die() { echo "upload-updates: $*" >&2; exit 1; }
[ -n "$repo" ] && [ -n "$keyring" ] && [ -n "$dest" ] || die "--repo, --keyring and --to are needed (see --help)"
[ -d "$repo/pool" ] && [ -d "$repo/dists" ] || die "$repo is not a published repository (no pool/ or dists/)"
[ -s "$keyring" ] || die "no keyring at $keyring"
if [ -n "$images" ]; then
	[ -d "$images" ] || die "no directory $images"
	[[ "$version" =~ ^[0-9][A-Za-z0-9.~+-]*$ ]] || die "--images needs --version (like 3.0~alpha1)"
fi
command -v rsync >/dev/null || die "rsync is not installed"
# --mkpath: rsync 3.2.3 or later (Debian 13 has 3.4).
# (Read whole, not piped into grep -q: with pipefail, rsync's broken pipe would fail the check now and then.)
rsync_help="$(rsync --help 2>&1 || true)"
[[ "$rsync_help" == *--mkpath* ]] || die "rsync is too old (3.2.3 or later is needed)"
here="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"

echo "upload-updates: verifying every channel with $(basename "$keyring")"
python3 "$here/release-repo.py" verify --repo "$repo" --keyring "$keyring"

# 1. The packages: new files only. --ignore-existing never replaces a published file; a file that is there
#    with other content is found by the checksum pass below and stops the upload.
echo "upload-updates: packages (pool/)"
rsync -rlt --mkpath --chmod=D0755,F0644 --ignore-existing "${dry[@]}" "$repo/pool/" "$dest/boswas/pool/"
if [ ${#dry[@]} -eq 0 ]; then
	changed="$(rsync -rlt --checksum --dry-run --itemize-changes "$repo/pool/" "$dest/boswas/pool/" | grep '^>f' || true)"
	[ -z "$changed" ] || die "published packages differ on the server (never replaced):
$changed"
fi

# 2. The indexes and their signatures, put in place together at the end; files of channels that are gone
#    are deleted after the new ones are in.
echo "upload-updates: indexes (dists/)"
rsync -rlt --mkpath --chmod=D0755,F0644 --delay-updates --delete-delay "${dry[@]}" "$repo/dists/" "$dest/boswas/dists/"

# 3. A release's files, for the download page.
if [ -n "$images" ]; then
	echo "upload-updates: release files of $version (images/$version/)"
	files=()
	for f in "$images"/*.iso "$images"/*.sha256 "$images"/SHA256SUMS* "$images"/SHA512SUMS* "$images"/*.sig \
		"$images"/*.manifest.txt "$images"/*.sbom.cdx.json "$images"/*.source-*; do
		[ -e "$f" ] && files+=("$f")
	done
	[ ${#files[@]} -gt 0 ] || die "no release files in $images"
	rsync -rlt --mkpath --chmod=D0755,F0644 "${dry[@]}" "${files[@]}" "$dest/images/$version/"
fi
echo "upload-updates: done"
