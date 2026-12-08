#!/usr/bin/env bash
# Build artifacts: ISO, checksum and manifests exist and are consistent.
set -uo pipefail
. "$(dirname "$0")/../lib.sh"

iso="${ISO:?ISO not set}"
base="${iso%.iso}"

if [ ! -s "$iso" ]; then
	fail "ISO exists ($iso)"
	finish
fi
pass "ISO exists ($(du -h "$iso" | cut -f1))"
check "ISO is a bootable hybrid ISO 9660 image" bash -c "file -b '$iso' | grep -q 'ISO 9660' && file -b '$iso' | grep -q 'bootable'"
check "ISO volume label is BOSWAS_OS_*" bash -c "file -b '$iso' | grep -q \"'BOSWAS_OS_\""

check "SHA-256 checksum file exists" test -s "$base.sha256"
check "SHA-256 checksum verifies" bash -c "cd '$(dirname "$iso")' && sha256sum --quiet -c '$(basename "$base").sha256'"

# The sources (ADR-0080): a public image must come with them.
if [ -s "$base.source.sha256" ]; then
	check "source checksums verify" bash -c "cd '$(dirname "$iso")' && sha256sum --quiet -c '$(basename "$base").source.sha256'"
	check "the Debian source tar holds the image's source packages (more than 500 .dsc)" \
		bash -c "[ \"\$(tar -tf '$base.source-debian.tar' | grep -c '\.dsc\$')\" -gt 500 ]"
	check "the kernel's and GRUB's sources are among them" \
		bash -c "t=\$(tar -tf '$base.source-debian.tar'); grep -q '/linux_[^/]*\.dsc\$' <<<\"\$t\" && grep -q '/grub2_[^/]*\.dsc\$' <<<\"\$t\""
	check "the Boswas source is this repository" bash -c "xz -dc '$base.source-boswas.tar.xz' | tar -t | grep -q '/build.sh\$'"
	check "only Boswas's own packages lack a Debian source" \
		python3 "$BOSWAS_REPO_ROOT/build/scripts/check-sources.py" "$base.source-missing.txt"
	contains "manifest names the sources" "$base.manifest.txt" "source-debian.tar"
else
	skip "no sources next to the image (built with --no-source: not for anyone else)"
fi

manifest="$base.manifest.txt"
check "build manifest exists" test -s "$manifest"
for field in "Build ID:" "Git commit:" "Config hash:" "live-build:" "Debian suite:        trixie" "Architecture:        amd64" "Kernel:"; do
	contains "manifest records '${field%%:*}'" "$manifest" "$field"
done
count="$(awk -F'\t' 'NF == 2' "$manifest" | wc -l)"
[ "$count" -gt 1000 ] && pass "manifest lists $count installed packages" || fail "manifest package list too short ($count)"

latest="$BOSWAS_REPO_ROOT/build/manifest/latest.json"
check "machine-readable build record exists" test -s "$latest"
check "build record ISO hash matches the checksum file" python3 - "$latest" "$base.sha256" <<'EOF'
import json, sys
record = json.load(open(sys.argv[1]))
expected = open(sys.argv[2]).read().split()[0]
sys.exit(0 if record["iso"]["sha256"] == expected and record["debian"]["suite"] == "trixie" else 1)
EOF

finish
