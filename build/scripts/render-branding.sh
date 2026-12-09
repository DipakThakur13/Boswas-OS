#!/usr/bin/env bash
# Render the boot-menu and installer branding (SVG -> PNG) for the live ISO.
# Desktop assets (wallpapers, icons, login screen) are rendered by the
# boswas-branding package itself (packages/boswas-branding/debian/rules).
#
# Usage: render-branding.sh OUTPUT_DIR
#   OUTPUT_DIR/splash.png          1920x1080  GRUB menu background (16:9)
#   OUTPUT_DIR/installer-banner.png  800x75   Debian Installer banner
#   OUTPUT_DIR/orbitron-semibold-{16,18}.pf2   GRUB fonts: the brand's display
#                                    face, Orbitron SemiBold, as on the lock
#                                    screen's clock (boot menu text, ADR-0086)
set -euo pipefail
# shellcheck source=build/scripts/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require_cmds rsvg-convert python3 grub-mkfont

out="${1:?usage: render-branding.sh OUTPUT_DIR}"
mkdir -p "$out"
scripts="$BOSWAS_REPO_ROOT/build/scripts"

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

# Inline the traced Boswas Group artwork, then fill release placeholders.
python3 "$scripts/inline-svg.py" "$BOSWAS_REPO_ROOT/desktop/branding/boot-splash.svg" "$stage/splash.inlined.svg"
"$scripts/subst-release.sh" < "$stage/splash.inlined.svg" > "$stage/splash.svg"
python3 "$scripts/inline-svg.py" "$BOSWAS_REPO_ROOT/installer/branding/installer-banner.svg" "$stage/banner.svg"

rsvg-convert --width 1920 --height 1080 "$stage/splash.svg" -o "$out/splash.png"
rsvg-convert --width 800 --height 75 "$stage/banner.svg" -o "$out/installer-banner.png"

# The menu in Orbitron SemiBold (named explicitly: the file calls itself "Orbitron Regular"). 18 px fits the
# longest entry in the menu panel down to 1024x768; the countdown line is 16 px.
for size in 16 18; do
	grub-mkfont -s "$size" -n "Orbitron SemiBold" -o "$out/orbitron-semibold-$size.pf2" \
		"$BOSWAS_REPO_ROOT/desktop/fonts/orbitron/static/Orbitron-SemiBold.ttf"
done
