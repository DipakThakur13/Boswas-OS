#!/usr/bin/env bash
# Render the boot-menu and installer branding (SVG -> PNG) for the live ISO.
# Desktop assets (wallpapers, icons, login screen) are rendered by the
# boswas-branding package itself (packages/boswas-branding/debian/rules).
#
# Usage: render-branding.sh OUTPUT_DIR
#   OUTPUT_DIR/splash.png          1920x1080  GRUB menu background (16:9)
#   OUTPUT_DIR/installer-banner.png  800x75   Debian Installer banner
#   OUTPUT_DIR/inter-semibold-{16,18}.pf2   GRUB fonts: Inter SemiBold, the
#                                    face of the interface and of the wordmark
#                                    (boot menu text, ADR-0086, ADR-0106), from
#                                    Debian's fonts-inter
set -euo pipefail
# shellcheck source=build/scripts/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require_cmds rsvg-convert python3 grub-mkfont

out="${1:?usage: render-branding.sh OUTPUT_DIR}"
mkdir -p "$out"
scripts="$BOSWAS_REPO_ROOT/build/scripts"

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

# Inline the mark and the wordmark, then fill release placeholders.
python3 "$scripts/inline-svg.py" "$BOSWAS_REPO_ROOT/desktop/branding/boot-splash.svg" "$stage/splash.inlined.svg"
"$scripts/subst-release.sh" < "$stage/splash.inlined.svg" > "$stage/splash.svg"
python3 "$scripts/inline-svg.py" "$BOSWAS_REPO_ROOT/installer/branding/installer-banner.svg" "$stage/banner.svg"

rsvg-convert --width 1920 --height 1080 "$stage/splash.svg" -o "$out/splash.png"
rsvg-convert --width 800 --height 75 "$stage/banner.svg" -o "$out/installer-banner.png"

# The menu in Inter SemiBold (named explicitly: the file's family is "Inter" and its style "Semi Bold";
# GRUB then calls it "Inter SemiBold Regular <size>", as the theme does). 18 px fits the longest entry in
# the menu panel down to 1024x768; the countdown line is 16 px. The font is Debian's (fonts-inter), which
# the build container has; BOSWAS_INTER_SEMIBOLD names another file.
inter="${BOSWAS_INTER_SEMIBOLD:-}"
if [ -z "$inter" ]; then
	for candidate in /usr/share/fonts/opentype/inter/Inter-SemiBold.otf /usr/share/fonts/truetype/inter/Inter-SemiBold.ttf; do
		if [ -f "$candidate" ]; then
			inter="$candidate"
			break
		fi
	done
fi
[ -n "$inter" ] && [ -f "$inter" ] || die "Inter SemiBold not found: install fonts-inter (or set BOSWAS_INTER_SEMIBOLD)"
for size in 16 18; do
	grub-mkfont -s "$size" -n "Inter SemiBold" -o "$out/inter-semibold-$size.pf2" "$inter"
done
