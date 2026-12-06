#!/usr/bin/env bash
# Behaviour checks of the installer's last step, the boot screen's initramfs hook and the login screen's
# locale, run from the source tree (tests/static/test_sources.sh calls one subcommand per check):
#
#   late-command      the preseed late_command, run with a stand-in in-target on a fake target: it asks
#                     for the drivers of this machine only (in the format the hook reads) and removes the
#                     live packages (live-tools' update-initramfs diversion with them) before finish-install
#   graphics-choice   the hook's reading of /etc/boswas/bootsplash.conf
#   present-modules   the hook's choice of drivers: display controllers only, by modalias
#   greeter-locale    the login screen takes the system language from /etc/default/locale, nothing else
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK:?}"' EXIT
HOOK="$ROOT/packages/boswas-bootsplash/initramfs/hook"
GREETER="$ROOT/packages/boswas-desktop/session/boswas-greeter"

# The functions between "# BEGIN name" and "# END name" of a script, loaded into this shell.
load() {
	local text
	text="$(sed -n "/^# BEGIN $2\$/,/^# END $2\$/p" "$1")"
	[ -n "$text" ] || { echo "no $2 block in $1" >&2; exit 1; }
	eval "$text"
}

late_command() {
	local cmd
	cmd="$(sed -n 's/^d-i preseed\/late_command string //p' "$ROOT/installer/configuration/preseed.cfg")"
	[ -n "$cmd" ] || { echo "no late_command" >&2; exit 1; }
	# The installer's paths, moved into the work directory.
	cmd="${cmd//\/target/$WORK/target}"
	cmd="${cmd//\/var\/log\/firmware-summary/$WORK/firmware-summary}"
	mkdir -p "$WORK/bin" "$WORK/target/var/lib/dpkg/info"
	for p in live-tools live-boot live-boot-initramfs-tools live-config live-config-systemd; do
		: > "$WORK/target/var/lib/dpkg/info/$p.list"
	done
	: > "$WORK/target/var/lib/dpkg/info/live-config-doc.md5sums"         # not installed: no .list
	cat > "$WORK/bin/in-target" <<EOF
#!/bin/sh
echo "\$*" >> "$WORK/calls"
EOF
	chmod 0755 "$WORK/bin/in-target"
	PATH="$WORK/bin:$PATH" sh -c "$cmd"
	printf '%s\n' "apt-get --yes purge live-tools live-boot live-boot-initramfs-tools live-config live-config-systemd" \
		"/usr/lib/boswas/installer/finish-install" | diff - "$WORK/calls"
	# What the installer writes is what the hook reads.
	load "$HOOK" graphics_choice
	[ "$(graphics_choice "$WORK/target/etc/boswas/bootsplash.conf")" = present ]
	[ "$(stat -c %a "$WORK/target/etc/boswas/bootsplash.conf")" = 644 ]
	# Nothing installed: nothing to remove, finish-install still runs.
	rm -f "$WORK/calls" "$WORK"/target/var/lib/dpkg/info/*.list
	PATH="$WORK/bin:$PATH" sh -c "$cmd"
	[ "$(cat "$WORK/calls")" = /usr/lib/boswas/installer/finish-install ]
}

graphics_choice_check() {
	load "$HOOK" graphics_choice
	local f="$WORK/conf"
	[ "$(graphics_choice "$WORK/missing")" = all ]
	printf 'GRAPHICS_DRIVERS=present\n' > "$f"; [ "$(graphics_choice "$f")" = present ]
	printf '# a comment\n  GRAPHICS_DRIVERS = "present"  \n' > "$f"; [ "$(graphics_choice "$f")" = present ]
	printf 'GRAPHICS_DRIVERS=present\nGRAPHICS_DRIVERS=all\n' > "$f"; [ "$(graphics_choice "$f")" = all ]
	printf 'GRAPHICS_DRIVERS=$(touch %s/ran)\n' "$WORK" > "$f"; [ "$(graphics_choice "$f")" = all ]
	[ ! -e "$WORK/ran" ]
	printf '#GRAPHICS_DRIVERS=present\nGRAPHICS_DRIVERS=presently\n' > "$f"; [ "$(graphics_choice "$f")" = all ]
}

present_modules_check() {
	load "$HOOK" graphics_choice
	local sys="$WORK/sys"
	mkdir -p "$WORK/bin"
	device() {          # device NAME CLASS MODALIAS
		mkdir -p "$sys/bus/pci/devices/$1"
		echo "$2" > "$sys/bus/pci/devices/$1/class"
		echo "$3" > "$sys/bus/pci/devices/$1/modalias"
	}
	# A stand-in modprobe: the drivers of a few modaliases, for the kernel asked for only.
	cat > "$WORK/bin/modprobe" <<'EOF'
#!/bin/sh
[ "$1" = --set-version=6.12.0-test ] && [ "$2" = --resolve-alias ] || exit 1
case "$3" in
	pci:v00008086d0000A7A0*) printf 'i915\nxe\n' ;;
	pci:v000010DEd00002520*) echo nouveau ;;
	pci:v00001002d000015BF*) echo amdgpu ;;
	pci:v00008086d000015F3*) echo igc ;;
	pci:v0000BAD0*) printf 'evil;rm -rf /\n../../x\n' ;;
	*) exit 1 ;;
esac
EOF
	chmod 0755 "$WORK/bin/modprobe"
	device 0000:00:02.0 0x030000 pci:v00008086d0000A7A0sv000017AAsd000022E6bc03sc00i00
	device 0000:01:00.0 0x030200 pci:v000010DEd00002520sv000017AAsd00003A48bc03sc02i00
	device 0000:00:1f.6 0x020000 pci:v00008086d000015F3sv000017AAsd000022E6bc02sc00i00     # a network card
	device 0000:02:00.0 0x038000 pci:v0000BAD0d00000001sv00000000sd00000000bc03sc80i00     # odd driver names
	device 0000:03:00.0 0x030000 usb:v1234p5678                                         # not a PCI alias
	[ "$(PATH="$WORK/bin:$PATH" present_graphics_modules "$sys" 6.12.0-test | tr '\n' ' ')" = "i915 nouveau xe " ]
	[ -z "$(PATH="$WORK/bin:$PATH" present_graphics_modules "$WORK/nothing" 6.12.0-test)" ]
	# The hook falls back to every DRM driver when nothing is found.
	grep -q 'copy_modules_dir kernel/drivers/gpu/drm ${MODULE_EXCLUDE}' "$HOOK"
	grep -q 'present="$(present_graphics_modules /sys "${version}")"' "$HOOK"
}

greeter_locale_check() {
	local f="$WORK/locale" fn="$WORK/system_locale.sh" out
	sed -n '/^# BEGIN system_locale$/,/^# END system_locale$/p' "$GREETER" > "$fn"
	[ -s "$fn" ]
	# Only the locale variables, only plain values; what is set already stays. Run by sh, as the greeter is.
	printf '%s\n' '# written by the installer' 'LANG=de_DE.UTF-8' 'LANGUAGE="de_DE:de"' "LC_TIME='en_GB.UTF-8'" \
		'LC_ALL=$(touch '"$WORK"'/ran)' 'PATH=/tmp/evil' 'LD_PRELOAD=/tmp/evil.so' 'lc_x=y' 'LC_PAPER=a b' \
		'export LC_NAME=de_DE.UTF-8' > "$f"
	out="$(env -i PATH="$PATH" LC_TIME=fr_FR.UTF-8 sh -c ". '$fn'; system_locale '$f'; echo rc=\$?; env")"
	grep -qx 'rc=0' <<<"$out"
	grep -qx 'LANG=de_DE.UTF-8' <<<"$out"
	grep -qx 'LANGUAGE=de_DE:de' <<<"$out"
	grep -qx 'LC_TIME=fr_FR.UTF-8' <<<"$out"
	! grep -q '^LC_ALL=' <<<"$out"
	! grep -q '^LC_PAPER=' <<<"$out"
	! grep -q '^LD_PRELOAD=' <<<"$out"
	! grep -q '^lc_x=' <<<"$out"
	grep -qx "PATH=$PATH" <<<"$out"
	[ ! -e "$WORK/ran" ]
	# No file: nothing changes, nothing fails.
	out="$(env -i PATH="$PATH" sh -c ". '$fn'; system_locale '$WORK/missing'; echo rc=\$?; env")"
	grep -qx 'rc=0' <<<"$out"
	! grep -q '^LANG=' <<<"$out"
	# It runs before the compositor starts, with the system's file.
	awk '/^system_locale \/etc\/default\/locale$/ { s = NR } /^\$log \$bus \/usr\/bin\/boswas-compositor/ { c = NR }
		END { exit !(s && c && s < c) }' "$GREETER"
}

case "${1:-}" in
	late-command) late_command ;;
	graphics-choice) graphics_choice_check ;;
	present-modules) present_modules_check ;;
	greeter-locale) greeter_locale_check ;;
	*) echo "usage: $0 late-command|graphics-choice|present-modules|greeter-locale" >&2; exit 2 ;;
esac
