#!/bin/sh
# Install the Boswas OS visual presets into DESTDIR.
#
# Renders the artwork from the generated SVG sources (inlining the brand
# assets with build/scripts/inline-svg.py, which Qt and the renderers need)
# and installs, for every preset in presets.json:
#   /usr/share/color-schemes/Boswas<Label>.colors          for KDE applications
#   /usr/share/wallpapers/Boswas-<Label>/                  wallpaper package
#   /usr/share/boswas/presets/lock/<id>.png                lock screen art
#   /usr/share/boswas/presets/previews/<id>.png            Control Center preview
# plus /usr/share/boswas/presets/presets.json, the default wallpaper package
# "Boswas" (a copy of the default preset's), a copy of the default preset's
# lock screen art as /usr/share/boswas/branding/login-background.png, and
# the boswas-preset tool.
#
# The pictures of Lilac, the default, are computed by tools/lilac_wallpaper.py
# (floating point, dithered: no rings), not rendered from its SVG sketch.
#
# Needs python3 and rsvg-convert (librsvg2-bin).
#
# Usage: install.sh DESTDIR
set -eu
umask 022

if [ $# -ne 1 ] || [ -z "$1" ]; then
	echo "usage: install.sh DESTDIR" >&2
	exit 2
fi
dest=$1
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
inline="$repo/build/scripts/inline-svg.py"

for tool in python3 rsvg-convert; do
	if ! command -v "$tool" >/dev/null 2>&1; then
		echo "install.sh: $tool is required" >&2
		exit 1
	fi
done

# Never ship generated sources that do not match presets.json.
python3 "$here/tools/build_presets.py" --check

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
trap 'exit 1' HUP INT TERM

share="$dest/usr/share"
data="$share/boswas/presets"

inst() {
	install -D -m 0644 "$1" "$2"
}

# render SOURCE.svg OUTPUT.png WIDTH HEIGHT
render() {
	python3 "$inline" "$1" "$stage/inlined.svg"
	rsvg-convert --width "$3" --height "$4" "$stage/inlined.svg" -o "$stage/rendered.png"
	python3 "$here/tools/repack_png.py" "$stage/rendered.png" "$2"
}

# compute VARIANT OUTPUT.png WIDTHxHEIGHT [--lock]
# Lilac's pictures are not rendered from an SVG: tools/lilac_wallpaper.py adds
# their light up in floating point and dithers when it rounds to 8 bits, so
# that the slow gradients show no rings (rsvg-convert rounds every layer where
# it draws it).
compute() {
	python3 "$here/tools/lilac_wallpaper.py" --presets "$here/presets.json" --variant "$1" --size "$3" \
		${4:+"$4"} -o "$2"
}

# Second name for an installed file: a plain copy (Debian packages should
# not contain hard links; lintian package-contains-hardlink).
alias_file() {
	mkdir -p "$(dirname "$2")"
	install -m 0644 "$1" "$2"
}

python3 -c '
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
for p in data["presets"]:
    print(p["id"], p["label"], p["variant"], "default" if p["id"] == data["default"] else "-",
          "computed" if p["wallpaper"]["motif"] == "lilac" else "drawn")
' "$here/presets.json" > "$stage/presets.txt"

default_id=
default_label=
while read -r id label variant default kind; do
	echo "install.sh: $id" >&2
	scheme="Boswas$label"
	wall="Boswas-$label"
	primary=dark
	[ "$variant" = light ] && primary=light
	[ "$default" = default ] && default_id=$id && default_label=$label

	# Colour scheme (KDE applications a user may install read it)
	inst "$here/color-schemes/$scheme.colors" "$share/color-schemes/$scheme.colors"

	# Wallpaper package: images/ holds the light artwork and images_dark/
	# the dark one. boswas-preset and Control Center name these paths.
	w="$share/wallpapers/$wall"
	inst "$here/wallpapers/$wall/metadata.json" "$w/metadata.json"
	if [ "$kind" = computed ]; then
		compute light "$stage/light.png" 3840x2160
		compute dark "$stage/dark.png" 3840x2160
		compute "$primary" "$stage/screenshot.png" 480x270
		compute "$primary" "$stage/lock.png" 3840x2160 --lock
	else
		render "$here/wallpapers/$wall/light.svg" "$stage/light.png" 3840 2160
		render "$here/wallpapers/$wall/dark.svg" "$stage/dark.png" 3840 2160
		render "$here/wallpapers/$wall/$primary.svg" "$stage/screenshot.png" 480 270
		render "$here/wallpapers/$wall/lock.svg" "$stage/lock.png" 3840 2160
	fi
	inst "$stage/light.png" "$w/contents/images/3840x2160.png"
	inst "$stage/dark.png" "$w/contents/images_dark/3840x2160.png"
	inst "$stage/screenshot.png" "$w/contents/screenshot.png"

	# Lock screen art
	inst "$stage/lock.png" "$data/lock/$id.png"

	# Control Center preview
	render "$here/previews/$id.svg" "$stage/cc.png" 480 270
	inst "$stage/cc.png" "$data/previews/$id.png"
done < "$stage/presets.txt"

if [ -z "$default_id" ]; then
	echo "install.sh: presets.json names no default preset" >&2
	exit 1
fi

# "Boswas", the default wallpaper name, is the default preset's.
src="$share/wallpapers/Boswas-$default_label"
inst "$here/wallpapers/Boswas/metadata.json" "$share/wallpapers/Boswas/metadata.json"
for file in contents/images/3840x2160.png contents/images_dark/3840x2160.png contents/screenshot.png; do
	alias_file "$src/$file" "$share/wallpapers/Boswas/$file"
done
# The default preset's lock screen art under the name of the login background.
alias_file "$data/lock/$default_id.png" "$share/boswas/branding/login-background.png"

# Preset list and the boswas-preset tool
inst "$here/presets.json" "$data/presets.json"
inst "$here/boswas_preset/__init__.py" "$dest/usr/lib/boswas/python/boswas_preset/__init__.py"
inst "$here/boswas_preset/cli.py" "$dest/usr/lib/boswas/python/boswas_preset/cli.py"
install -D -m 0755 "$here/bin/boswas-preset" "$dest/usr/bin/boswas-preset"
