#!/usr/bin/env bash
# The Debian 13 package manifest resolves (apt simulation against the live
# Debian archive) with the Boswas exclusion pins applied. Needs network.
set -uo pipefail
. "$(dirname "$0")/../lib.sh"

if ! getent hosts deb.debian.org >/dev/null 2>&1; then
	skip "package manifest resolution (no network)"
	finish
fi

root="$(mktemp -d)"
mkdir -p "$root/etc/apt/preferences.d" "$root/etc/apt/sources.list.d" "$root/var/lib/apt/lists/partial" \
	"$root/var/cache/apt/archives/partial" "$root/var/lib/dpkg"
touch "$root/var/lib/dpkg/status"
keyring=/usr/share/keyrings/debian-archive-keyring.pgp
[ -e "$keyring" ] || keyring=/usr/share/keyrings/debian-archive-keyring.gpg
cat > "$root/etc/apt/sources.list.d/debian.sources" <<EOF
Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main non-free-firmware
Signed-By: $keyring

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: trixie-security
Components: main non-free-firmware
Signed-By: $keyring
EOF
cp "$BOSWAS_REPO_ROOT/config/live-build/config/archives/boswas-exclude.pref.chroot" \
	"$root/etc/apt/preferences.d/boswas-exclude.pref"
# amd64 system with i386 as the only foreign architecture (wine32:i386, ADR-0022).
apt_opts=(-o "Dir=$root" -o "Dir::State::status=$root/var/lib/dpkg/status" -o APT::Architecture=amd64
	-o APT::Architectures::=amd64 -o APT::Architectures::=i386 -o Debug::NoLocking=1)

if ! apt-get "${apt_opts[@]}" update -qq >/dev/null 2>&1; then
	skip "package manifest resolution (Debian archive unreachable)"
	rm -rf "$root"
	finish
fi

pkgs="$(manifest_packages | grep -v '^boswas-' | tr '\n' ' ')"
# shellcheck disable=SC2086
if out="$(apt-get "${apt_opts[@]}" install -s -qq linux-image-amd64 live-boot live-config live-config-systemd $pkgs 2>&1)"; then
	pass "manifest resolves on Debian 13 ($(grep -c '^Inst ' <<<"$out") packages incl. dependencies)"
else
	fail "manifest does not resolve: $(grep -E '^E:|Depends:' <<<"$out" | head -5 | tr '\n' ';')"
fi
# Every pinned package, in either architecture: an i386 package that is
# Multi-Arch: foreign satisfies an amd64 dependency (mako-notifier:i386 once
# came in for chromium-common's Recommends: notification-daemon).
for p in $(sed -n 's/^Package: //p' "$BOSWAS_REPO_ROOT/config/live-build/config/archives/boswas-exclude.pref.chroot" \
	| tr ' ' '\n' | sed 's/:any$//'); do
	check_not "excluded package '$p' is not pulled in (amd64 or i386)" grep -qE "^Inst $p[: ]" <<<"$out"
done
check "wine32 resolves from the i386 architecture" grep -qE '^Inst wine32:i386 ' <<<"$out"
check_not "no Android runtime or Google component is pulled in" grep -qE '^Inst (waydroid|lxc|python3-gbinder)[: ]' <<<"$out"
rm -rf "$root"
finish
