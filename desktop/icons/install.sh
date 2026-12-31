#!/bin/sh
# Install the Boswas icon themes under DESTDIR:
#
#   $DESTDIR/usr/share/icons/Boswas-Prism/        (dark panels)
#   $DESTDIR/usr/share/icons/Boswas-Prism-Light/  (light panels)
#
# The two themes get the same coloured icons, from Boswas-Prism/, as real
# files (no symlinks). The symbolic icons (status, actions) differ per theme
# and come from the theme's own directory. Files are installed 0644 and
# directories 0755. Nothing else is touched: no icon cache is built (dh_icons
# or the packaging does that).
#
# Usage: desktop/icons/install.sh DESTDIR
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
	echo "usage: $0 DESTDIR" >&2
	exit 2
fi
destdir=$1
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
umask 022

# copy_icons SOURCE_THEME TARGET_THEME CONTEXT: every SVG of one context.
copy_icons() {
	install -d -m 0755 "$destdir/usr/share/icons/$2/scalable/$3"
	for svg in "$src/$1/scalable/$3"/*.svg; do
		[ -f "$svg" ] || { echo "install.sh: no icons in $src/$1/scalable/$3" >&2; exit 1; }
		install -m 0644 "$svg" "$destdir/usr/share/icons/$2/scalable/$3/"
	done
}

for theme in Boswas-Prism Boswas-Prism-Light; do
	install -D -m 0644 "$src/$theme/index.theme" "$destdir/usr/share/icons/$theme/index.theme"
	for context in apps places devices mimetypes; do
		copy_icons Boswas-Prism "$theme" "$context"
	done
	for context in status actions; do
		copy_icons "$theme" "$theme" "$context"
	done
done
