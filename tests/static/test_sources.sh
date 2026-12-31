#!/usr/bin/env bash
# Static checks of the repository: script syntax, Python syntax, version
# consistency, line endings, and that no secrets or private keys are committed.
set -uo pipefail
. "$(dirname "$0")/../lib.sh"
. "$BOSWAS_REPO_ROOT/build/scripts/lib.sh"
load_release
cd "$BOSWAS_REPO_ROOT"

# Shell syntax
bad=""
for f in build.sh clean.sh test.sh build/scripts/*.sh tests/lib.sh tests/*/*.sh; do
	bash -n "$f" 2>/dev/null || bad="$bad $f"
done
for f in config/live-build/auto/* config/live-build/config/hooks/live/*.hook.chroot \
	packages/*/debian/postinst packages/*/debian/postrm \
	packages/boswas-desktop/session/boswas-session packages/boswas-desktop/session/boswas-session-ready \
	packages/boswas-desktop/session/boswas-greeter packages/boswas-desktop/session/boswas-lock-on-sleep \
	packages/boswas-desktop/session/boswas-text-session packages/boswas-desktop/session/boswas-login-fallback \
	config/boswas/live-config-boswas \
	packages/boswas-bootsplash/initramfs/hook packages/boswas-bootsplash/initramfs/init-premount \
	packages/boswas-bootsplash/initramfs/init-bottom packages/boswas-bootsplash/initramfs/panic \
	packages/boswas-bootsplash/tests/build-askpass.sh \
	compatibility/runners/* packages/boswas-device-agent/bin/agent-update \
	config/apt/boswas-apt-sources packages/boswas-compat/debian/boswas-compat.prerm; do
	[ -f "$f" ] && { sh -n "$f" 2>/dev/null || bad="$bad $f"; }
done
[ -z "$bad" ] && pass "shell scripts parse" || fail "shell syntax errors:$bad"

# Python syntax (compile to a throwaway location, never into the tree)
pyfail=""
while IFS= read -r f; do
	python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])" "$f" 2>/dev/null || pyfail="$pyfail $f"
done < <(find build packages desktop tests control-plane -name '*.py' -not -path '*/build/output/*'
	printf '%s\n' packages/boswas-cli/bin/boswas packages/boswas-compat/bin/boswas-winapp \
		packages/boswas-device-agent/bin/boswas-device packages/boswas-device-agent/bin/boswas-device-agent \
		packages/boswas-device-agent/bin/boswas-session-agent packages/boswas-compat-manager/bin/boswas-compat-manager \
		packages/boswas-sysops/bin/sysops packages/boswas-android/bin/boswas-android \
		control-plane/bin/boswas-cp packages/boswas-compat/bin/boswas-wine-policy \
		build/scripts/release-repo.py build/scripts/generate-sbom.py)
[ -z "$pyfail" ] && pass "Python sources parse" || fail "Python syntax errors:$pyfail"

# Versions: release.conf is the single source of truth
mismatch=""
for cl in packages/*/debian/changelog control-plane/debian/changelog; do
	v="$(dpkg-parsechangelog -l "$cl" -S Version 2>/dev/null)"
	[ "$v" = "$BOSWAS_VERSION_ID" ] || mismatch="$mismatch $(basename "$(dirname "$(dirname "$cl")")")=$v"
done
for mod in packages/boswas-cli:boswas_cli packages/boswas-compat:boswas_compat \
	packages/boswas-device-agent:boswas_agent packages/boswas-compat-manager:boswas_manager control-plane:boswas_cp \
	packages/boswas-control-center:boswas_control_center packages/boswas-sysops:boswas_sysops \
	packages/boswas-android:boswas_android; do
	v="$(python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); print(__import__(sys.argv[2]).__version__)' \
		"${mod%%:*}" "${mod#*:}" 2>/dev/null)"
	[ "$v" = "$BOSWAS_VERSION_ID" ] || mismatch="$mismatch ${mod#*:}=$v"
done
# The Rust crates carry the same version in Cargo's notation (3.0~alpha1 is
# 3.0.0-alpha.1).
cargo_version="$(sed -E 's/^([0-9]+)\.([0-9]+)~([a-z]+)([0-9]+)$/\1.\2.0-\3.\4/' <<<"$BOSWAS_VERSION_ID")"
for manifest in packages/boswas-desktop/Cargo.toml packages/boswas-bootsplash/Cargo.toml; do
	v="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$manifest" | head -1)"
	[ "$v" = "$cargo_version" ] || mismatch="$mismatch $(basename "$(dirname "$manifest")")(cargo)=$v"
done
[ -z "$mismatch" ] && pass "package versions match release.conf ($BOSWAS_VERSION_ID)" \
	|| fail "version mismatch vs release.conf $BOSWAS_VERSION_ID:$mismatch"

# Line endings: everything executed or shipped must be LF
crlf="$(grep -rlI $'\r' build.sh clean.sh test.sh Makefile build compatibility config desktop installer packages security tests control-plane 2>/dev/null \
	| grep -v -E '^build/(output|logs|manifest|cache)/' || true)"
[ -z "$crlf" ] && pass "no CRLF line endings" || fail "CRLF line endings in: $crlf"

# No key material or credentials in the repository. The marker is assembled
# at runtime so this file does not match its own pattern.
priv="PRIVATE"" KEY"
keys="$(grep -rlI -E -- "-----BEGIN ([A-Z]+ )?${priv}( BLOCK)?-----" \
	--exclude-dir=.git --exclude-dir=output --exclude-dir=logs --exclude-dir=cache . 2>/dev/null || true)"
[ -z "$keys" ] && pass "no private keys in repository" || fail "private key material found: $keys"
# Unit-test fixtures deliberately contain fake secrets (to prove redaction).
creds="$(grep -rnI -i -E '(password|passwd|secret|token)[[:space:]]*=[[:space:]]*"[^"$@]+"' \
	--exclude-dir=tests config installer packages security desktop control-plane 2>/dev/null || true)"
[ -z "$creds" ] && pass "no hard-coded credentials in configuration" || fail "possible hard-coded credential: $creds"
check_not "preseed contains no passwords" grep -E -i '^d-i[[:space:]]+(passwd/.*password|partman-crypto/passphrase)' installer/configuration/preseed.cfg

# JSON data and schemas parse
badjson=""
while IFS= read -r f; do
	python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$f" 2>/dev/null || badjson="$badjson $f"
done < <(find compatibility packages/*/schemas -name '*.json' 2>/dev/null)
[ -z "$badjson" ] && pass "JSON files parse (compatibility/, agent schemas)" || fail "invalid JSON:$badjson"

# Compatibility manifests: catalog and examples validate against format v1
manifests=(compatibility/manifests/catalog/*.json compatibility/manifests/examples/*.json)
existing=()
for f in "${manifests[@]}"; do [ -e "$f" ] && existing+=("$f"); done
if out="$(python3 -B -c '
import sys
sys.path.insert(0, "packages/boswas-compat")
from boswas_compat.cli import main
sys.exit(main(["manifest", "validate", *sys.argv[1:]]))' "${existing[@]}" 2>&1)"; then
	pass "compatibility manifests valid (${#existing[@]} files)"
else
	fail "compatibility manifests: $out"
fi

# WinCompat: runtime facts, AppArmor profile and code agree; the profile
# keeps its denials and grants nothing that escapes confinement.
profile=compatibility/policies/apparmor/boswas-winapp
loader="$(sed -n 's/^WINE_LOADER="\(.*\)"/\1/p' compatibility/wine/runtime.conf)"
loader32="$(sed -n 's/^WINE_LOADER32="\(.*\)"/\1/p' compatibility/wine/runtime.conf)"
server="$(sed -n 's/^WINE_SERVER="\(.*\)"/\1/p' compatibility/wine/runtime.conf)"
check "AppArmor profile grants exactly the runtime's Wine loaders (64-bit, 32-bit) and server" \
	bash -c "[ -n '$loader32' ] && grep -qF '$loader mrix,' '$profile' && grep -qF '$loader32 mrix,' '$profile' &&
		grep -qF '$server mrix,' '$profile'"
wine_exec="$(grep -E '^[[:space:]]*/usr/lib/wine/[^ ]+ [a-z]*x[a-z]*,' "$profile" | awk '{ print $1 }' | sort | tr '\n' ' ')"
check "AppArmor profile executes only the two loaders, wineserver64 and the wineserver wrapper (no preloaders, no wineserver32)" \
	test "$wine_exec" = "/usr/lib/wine/wine /usr/lib/wine/wine64 /usr/lib/wine/wineserver /usr/lib/wine/wineserver64 "
check "runner path agrees between profile, code and package (attached only at its in-sandbox path)" \
	bash -c "grep -q 'profile boswas-winapp /run/boswas-winapp/winapp-exec ' '$profile' && grep -q 'RUNNER = \"/run/boswas-winapp/winapp-exec\"' packages/boswas-compat/boswas_compat/paths.py && grep -q 'RUNNER_FILE = \"/usr/lib/boswas/compat/winapp-exec\"' packages/boswas-compat/boswas_compat/paths.py && grep -q 'usr/lib/boswas/compat/winapp-exec' packages/boswas-compat/debian/rules && ! grep -q 'profile boswas-winapp /usr/' '$profile'"
for rule in 'deny capability,' 'deny mount,' 'deny pivot_root,' 'deny userns,' 'deny dbus,' 'audit deny @{HOME}/** rwklmx,' 'audit deny /home/** rwklmx,' 'deny /etc/machine-id r,' 'deny @{sys}/devices/**/net/** r,' 'deny @{sys}/devices/virtual/dmi/** r,'; do
	contains "AppArmor profile keeps '$rule'" "$profile" "$rule"
done
check_not "AppArmor profile grants no capability" grep -qE '^[[:space:]]*capability' "$profile"
rules="$(grep -vE '^[[:space:]]*#' "$profile")"
check_not "AppArmor profile has no exec transitions out of the profile (px/cx/ux)" \
	grep -qE '[[:space:]][a-zA-Z]*[pPcCuU]i?x[a-zA-Z]*,' <<<"$rules"
check_not "AppArmor profile is neither unconfined nor complain mode" grep -qE 'flags=.*(unconfined|complain)' <<<"$rules"
check_not "AppArmor profile lets nothing in the prefix run as a Linux program" \
	grep -qE '/(var/lib/boswas/wine|tmp|dev/shm)/[^ ]* [a-z]*x[a-z]*,' <<<"$rules"
check "Windows code never starts as root (runner refuses unless confined; tool refuses root)" \
	bash -c "grep -q 'boswas-winapp (enforce)' compatibility/runners/winapp-exec && grep -q 'os.geteuid() == 0' packages/boswas-compat/boswas_compat/ops.py"

# 64-bit and 32-bit Windows applications (ADR-0022, supersedes ADR-0014): the
# runtime declares both; the only i386 package the manifest names is wine32
# (its i386 libraries follow as dependencies); i386 is enabled by live-build
# from that entry, never by build scripts or hooks; the OS itself stays amd64.
check "Wine runtime declares x86_64 and x86" grep -qx 'ARCHITECTURES="x86_64 x86"' compatibility/wine/runtime.conf
check "the image manifest installs wine32 from the i386 architecture" \
	grep -rqx 'wine32:i386' config/live-build/config/package-lists
check_not "no other i386 package is named in the image manifest" \
	bash -c "grep -rhE '^[^#]*:i386' config/live-build/config/package-lists | grep -vx 'wine32:i386' | grep -q ."
check_not "no WoW64 or wine32 preloader package in the image manifest" \
	grep -rqiE '^[[:space:]]*[^#]*(wow64|wine32-preloader|wine64-preloader)' config/live-build/config/package-lists
check_not "the image architecture stays amd64 (no i386 base, no add-architecture in scripts and hooks)" \
	grep -rqE 'add-architecture|--architecture[[:space:]]+"?i386|BOSWAS_ARCH="i386"' build.sh build/scripts \
	build/container config/live-build/auto config/live-build/config/hooks config/boswas/release.conf
check "32-bit refusals (wine32 missing) use the product message" python3 -B -c '
import sys
sys.path.insert(0, "packages/boswas-compat")
from boswas_compat import UNSUPPORTED_32BIT_MESSAGE as m
assert m == "This application requires 32-bit Windows compatibility, which is not installed on this system."'

# Device management: no remote shell, no shell execution, no Boswas ID.
pysrc=(packages/boswas-compat/boswas_compat packages/boswas-device-agent/boswas_agent
	packages/boswas-compat-manager/boswas_manager control-plane/boswas_cp
	packages/boswas-control-center/boswas_control_center packages/boswas-sysops/boswas_sysops
	packages/boswas-android/boswas_android)
check_not "no shell execution primitives in the Boswas Python components (shell=True, os.system, os.popen, eval, exec)" \
	grep -rqE 'shell=True|os\.system\(|os\.popen\(|[^_.a-z]eval\(|[^_.a-z]exec\(' "${pysrc[@]}"
# (The toolkit's dialog has a method named exec(), as Qt's dialogs do: its
# definition and the mention in its documentation are not Python's exec.)
check_not "no shell execution primitives in the system applications and the Qt toolkit" \
	bash -c "grep -rnE --include='*.py' 'shell=True|os\\.system\\(|os\\.popen\\(|[^_.a-z]eval\\(|[^_.a-z]exec\\(' \
		packages/boswas-apps/boswas_apps desktop/ui/qt/boswas_fluent |
		grep -vE 'widgets/dialogs\\.py:[0-9]+:.*(def exec\\(self\\)|\`\`exec\\(\\)\`\`)' | grep -q ."
check_not "no shell-like remote command type" \
	grep -qE '^[[:space:]]+[A-Z_]*(SHELL|EXEC|SCRIPT|RUN_COMMAND|TERMINAL)[A-Z_]* = ' packages/boswas-device-agent/boswas_agent/commands.py
check "the only identity provider is NoIdentityProvider (Boswas ID not implemented)" \
	bash -c "[ \"\$(grep -rhoE 'class [A-Za-z]+\\(IdentityProvider\\)' ${pysrc[*]})\" = 'class NoIdentityProvider(IdentityProvider)' ]"
check_not "no OAuth/OIDC/SAML/JWT libraries imported" \
	grep -rqE '^[[:space:]]*(import|from)[[:space:]]+[A-Za-z_.]*(oauth|oidc|openid|saml|jwt)' "${pysrc[@]}"
agent_unit=packages/boswas-device-agent/systemd/boswas-device-agent.service
for key in NoNewPrivileges=yes ProtectSystem=strict ProtectHome=read-only CapabilityBoundingSet=CAP_DAC_READ_SEARCH \
	MemoryDenyWriteExecute=yes SystemCallFilter=@system-service RestrictNamespaces=yes; do
	contains "device agent unit keeps $key" "$agent_unit" "$key"
done
cp_unit=control-plane/systemd/boswas-control-plane.service
check "Control Plane service runs unprivileged (User=boswas-cp, no capabilities)" \
	bash -c "grep -qx 'User=boswas-cp' '$cp_unit' && grep -qx 'CapabilityBoundingSet=' '$cp_unit' && grep -qx 'NoNewPrivileges=yes' '$cp_unit'"
# Brand: the Boswas OS mark and its Inter wordmarks, drawn by generators (desktop/branding/README.md).
brand_src=(desktop installer config/live-build/config/bootloaders control-plane/dashboard
	packages/boswas-compat-manager/data packages/boswas-compat-manager/boswas_manager)
check_not "brand sources no longer use the retired teal accent (#17C6C0/#2ED3CD; docs and tests may name it)" \
	bash -c 'grep -rliE "#17C6C0|#2ED3CD|23,198,192|46,211,205" "$@" | grep -v -e "/README.md$" -e "/tests/" | grep -q .' _ "${brand_src[@]}"
check_not "brand sources no longer use the Boswas Group gear logo" \
	grep -rqE 'boswas-symbol\.svg|boswas-group-logo\.svg' "${brand_src[@]}" packages/boswas-branding/debian
check "brand mark is drawn by build_mark.py and current (mark, mono, flat, dashboard favicon); the traced mark is retired" \
	bash -c "python3 -B desktop/branding/tools/build_mark.py --check && test ! -e desktop/branding/tools/trace_mark.py &&
		for f in boswas-os-mark boswas-os-mark-mono boswas-os-mark-flat; do grep -q 'build_mark.py' desktop/branding/\$f.svg || exit 1; done &&
		grep -q 'build_mark.py' control-plane/dashboard/favicon.svg"
check "brand wordmarks are Inter outlines (build_wordmarks.py; Platinum Lilac, ADR-0106), without the cursor of the mark before" \
	bash -c "for w in boswas-os boswas-os-light boswas os; do grep -q 'Inter SemiBold and Regular' desktop/branding/wordmark-\$w.svg &&
		grep -q 'build_wordmarks.py' desktop/branding/wordmark-\$w.svg && ! grep -q '<text' desktop/branding/wordmark-\$w.svg || exit 1; done &&
		test ! -e desktop/branding/wordmark-boswas-os-cursor.svg"
check "user-facing Boswas sources do not brand the system as Debian (ADR-0005)" python3 -B -c '
import glob, json, re, sys
bad = []
def visible_lines(path):
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        s = line.strip()
        if s and not s.startswith(("#", "//", "/*", "*")):
            yield n, s
# Identity files, KDE defaults, live session, terminal: every non-comment line
# (ID_LIKE=debian is the intended technical compatibility marker).
for path in ["config/boswas/os-release.in", "config/boswas/issue.in", "config/boswas/issue.net.in",
             "config/boswas/motd.in", "config/boswas/live-config.conf", "config/boswas/live-config-boswas",
             "desktop/terminal/bashrc", "desktop/terminal/boswas-welcome",
             "packages/boswas-desktop/session/boswas.desktop", "packages/boswas-desktop/session/greetd.toml",
             "packages/boswas-desktop/session/boswas-greeter",
             *glob.glob("desktop/defaults/kde-settings/*")]:
    for n, s in visible_lines(path):
        if "debian" in s.lower() and s != "ID_LIKE=debian":
            bad.append(f"{path}:{n}: {s}")
# Artwork: rendered text only (titles and comments are not shown).
for path in glob.glob("desktop/**/*.svg", recursive=True) + glob.glob("installer/**/*.svg", recursive=True):
    for m in re.finditer(r"<text[^>]*>([^<]*)", open(path, encoding="utf-8").read()):
        if "debian" in m.group(1).lower():
            bad.append(f"{path}: {m.group(1)}")
# Names users see in settings (the wallpaper packages).
for path in glob.glob("desktop/**/metadata.json", recursive=True):
    plugin = json.load(open(path, encoding="utf-8")).get("KPlugin", {})
    for key, value in plugin.items():
        if key.startswith(("Name", "Description")) and "debian" in str(value).lower():
            bad.append(f"{path}: {key}={value}")
if bad:
    sys.exit("\n".join(bad))
'
check "live USB: the default boot entry is the live session; the installer is a separate entry" \
	bash -c "grep -m1 '^menuentry' config/live-build/config/bootloaders/grub-pc/grub.cfg | grep -q 'Live session' &&
		grep -q 'splash' config/live-build/auto/config && ! grep -qE 'auto=true|priority=critical' config/live-build/auto/config"
# Debian mirrors: none is fixed in the live-build configuration, so a build can
# use HTTPS mirrors or a local cache, and the image's own APT sources can name
# another mirror than the build. Where live-build is installed, lb config is
# run with HTTPS mirrors.
check "live-build: every mirror comes from BOSWAS_MIRROR, BOSWAS_MIRROR_SECURITY, BOSWAS_MIRROR_BINARY(_SECURITY)" \
	bash -c "! grep -qE -- '--mirror-[a-z-]+ \"?https?://' config/live-build/auto/config &&
		for v in BOSWAS_MIRROR BOSWAS_MIRROR_SECURITY BOSWAS_MIRROR_BINARY BOSWAS_MIRROR_BINARY_SECURITY; do
			grep -qF -- \"\\\"\\\${\$v}\\\"\" config/live-build/auto/config || exit 1
		done"
if command -v lb >/dev/null 2>&1; then
	lbtest="$(mktemp -d)"
	cp -a config/live-build/. "$lbtest/"
	check "lb config uses the HTTPS mirrors it is given (bootstrap, chroot, security, the image's sources, installer)" \
		bash -c "cd '$lbtest' && BOSWAS_MIRROR=https://deb.debian.org/debian/ \
			BOSWAS_MIRROR_SECURITY=https://security.debian.org/debian-security/ \
			BOSWAS_MIRROR_BINARY=https://deb.debian.org/debian/ \
			BOSWAS_MIRROR_BINARY_SECURITY=https://security.debian.org/debian-security/ lb config >/dev/null 2>&1 &&
			for k in BOOTSTRAP CHROOT BINARY DEBIAN_INSTALLER; do
				grep -qx \"LB_MIRROR_\$k=\\\"https://deb.debian.org/debian/\\\"\" config/bootstrap || exit 1
			done &&
			for k in CHROOT_SECURITY BINARY_SECURITY; do
				grep -qx \"LB_MIRROR_\$k=\\\"https://security.debian.org/debian-security/\\\"\" config/bootstrap || exit 1
			done"
	rm -rf "${lbtest:?}"
fi
# The installer's disk-protect step hands the disk passphrase to the target on
# standard input through in-target, inside the installer's debconf session.
# in-target's chroot_setup asks debconf over stdin and fd 3 while
# DEBIAN_HAS_FRONTEND is set (debconf-get): that read the passphrase as
# debconf's answers and left debconf's real answers in the installer's channel
# (boot test). The stand-in in-target below behaves like chroot_setup.
dp_work="$(mktemp -d)"
mkdir -p "$dp_work/bin"
cat > "$dp_work/bin/in-target" <<'EOF'
#!/bin/sh
if [ -n "${DEBIAN_HAS_FRONTEND:-}" ]; then
	echo "GET mirror/protocol" >&3 && read -r _answer
fi
exec "$@"
EOF
chmod 0755 "$dp_work/bin/in-target"
printf 'disk-passphrase-of-the-test' > "$dp_work/key"
check "installer disk-protect: the passphrase reaches the target program, debconf's channels are not touched" \
	bash -c "cd '$dp_work' && eval \"\$(sed -n '/^keyed_in_target() {/,/^}/p' '$BOSWAS_REPO_ROOT/installer/disk-encryption/disk-protect')\" &&
		[ \"\$(type -t keyed_in_target)\" = function ] &&
		out=\$(PATH='$dp_work/bin':\$PATH DEBIAN_HAS_FRONTEND=1 DEBCONF_REDIR=1 keyed_in_target cat < key 3>fd3) &&
		[ \"\$out\" = disk-passphrase-of-the-test ] && [ ! -s fd3 ] &&
		! grep -nE '^[^#]*[^_]in-target [^|]*<' '$BOSWAS_REPO_ROOT/installer/disk-encryption/disk-protect'"
# Templates go into the running frontend (X_LOADTEMPLATEFILE); debconf-loadtemplate
# would write them behind its back and the question loop would never end.
check "installer disk-protect: templates are loaded into the running debconf frontend" \
	bash -c "f='$BOSWAS_REPO_ROOT/installer/disk-encryption/disk-protect'
		grep -q '^db_x_loadtemplatefile ' \"\$f\" && ! grep -qE '^[^#]*debconf-loadtemplate' \"\$f\""
rm -rf "${dp_work:?}"
# The installer's last step, the boot screen's initramfs hook and the login screen's language
# (tests/static/installer_initramfs.sh runs each against stand-ins).
check "installer: the installed initramfs takes this machine's graphics drivers; the live packages (live-tools' update-initramfs diversion) go before finish-install" \
	bash tests/static/installer_initramfs.sh late-command
check "boot screen initramfs hook: GRAPHICS_DRIVERS=present is read from its file, never run" \
	bash tests/static/installer_initramfs.sh graphics-choice
check "boot screen initramfs hook: the drivers of the display controllers present, by modalias, and every driver when none is found" \
	bash tests/static/installer_initramfs.sh present-modules
check "login screen: the system language from /etc/default/locale (locale variables only, plain values, read not run)" \
	bash tests/static/installer_initramfs.sh greeter-locale
# build.sh and build-packages.sh run these scripts directly: they must be
# executable in the repository (lib.sh is sourced).
check "build/scripts/*.sh (except lib.sh) are executable in git" \
	bash -c "! command -v git >/dev/null || ! git rev-parse --git-dir >/dev/null 2>&1 ||
		! git ls-files -s -- 'build/scripts/*.sh' | awk '\$4 != \"build/scripts/lib.sh\" && \$1 != \"100755\"' | grep -q ."
# The image build calls the SBOM generator with the chroot's dpkg status,
# before the chroot is removed, and keeps the SBOM next to the ISO.
check "build.sh writes the SBOM from the image's dpkg status before lb clean" \
	bash -c "awk '/generate-sbom.py/ { s = NR } /dpkg-status .*lbdir\\/chroot\\/var\\/lib\\/dpkg\\/status/ { d = NR }
		/lb clean noauto/ { c = NR } END { exit !(s && d && c && s < c && d < c) }' build.sh &&
		grep -q 'sbom.cdx.json' build.sh"
# The native desktop (ADR-0026 to ADR-0030): KDE Plasma and Plymouth are
# replaced, not accompanied.
lists=config/live-build/config/package-lists
check_not "the image manifest names no Plasma shell, KWin, SDDM or Plymouth package" \
	bash -c "sed 's/#.*//' $lists/*.list.chroot | grep -qxE '[[:space:]]*(kde-plasma-desktop|plasma-(workspace|desktop|nm|pa)|kwin-(wayland|x11)|sddm[a-z-]*|kde-config-sddm|systemsettings|powerdevil|bluedevil|kscreen|xdg-desktop-portal-kde|plymouth[a-z-]*)[[:space:]]*'"
check "Plasma, KWin, SDDM and Plymouth are pinned out of the image" \
	bash -c "pins=config/live-build/config/archives/boswas-exclude.pref.chroot
		for p in plasma-workspace plasma-desktop kwin-wayland kwin-x11 sddm plymouth; do
			grep -E '^Package:' \$pins | grep -qw -- \"\$p\" || exit 1
		done"
check "the image manifest installs the Boswas desktop, the boot screen and greetd" \
	bash -c "for p in boswas-desktop boswas-bootsplash greetd; do grep -rqx \"\$p\" $lists || exit 1; done"
# ADR-0042: nothing is generated, installed or run for KDE programs that are
# not shipped (Plasma, Konsole, System Settings, Dolphin). What stays serves
# KDE applications a user installs: the colour schemes and the kdeglobals
# defaults.
check_not "no Plasma Global Theme, Konsole profile or colour scheme, konsolerc, System Settings module file or service menu is in the tree" \
	bash -c "test -e desktop/presets/look-and-feel || test -e desktop/presets/konsole || test -e desktop/ui/konsole ||
		[ \"\$(ls desktop/defaults/kde-settings)\" != kdeglobals.header ] ||
		find desktop packages compatibility -path '*/target' -prune -o \\( -name '*.colorscheme' -o -name '*.profile' -o -name konsolerc \
			-o -name 'kcm-about*' -o -name '*servicemenu*' \\) -print | grep -q . ||
		grep -rlE --include='*.desktop' --exclude-dir=target 'Type=Service|KonqPopupMenu' desktop packages compatibility | grep -q ."
check_not "no package installs into /usr/share/plasma, /usr/share/konsole or /usr/share/kio (rules and install scripts)" \
	grep -qE 'share/(plasma|konsole|kio)|/konsole/|look-and-feel|servicemenus|kcm-about|konsolerc' \
	packages/*/debian/rules desktop/presets/install.sh desktop/icons/install.sh
check_not "boswas-preset starts no program and names no KDE program (it writes the user's files itself)" \
	grep -qiE 'subprocess|os\.system|os\.popen|os\.exec|os\.spawn|Popen|kwriteconfig|kreadconfig|plasma|konsole|kscreenlocker|qdbus|lookandfeel|systemsettings|kcmshell|dolphin' \
	desktop/presets/boswas_preset/__init__.py desktop/presets/boswas_preset/cli.py desktop/presets/bin/boswas-preset
check_not "nothing shipped runs KDE's configuration tools, and no package depends on them or builds with netpbm" \
	bash -c "grep -rIlE 'kwriteconfig|kreadconfig' packages desktop config build installer \
			--exclude-dir=target --exclude-dir=tests --exclude-dir=__pycache__ --exclude='*.md' | grep -q . ||
		grep -qE 'libkf6config-bin|libkf6kcmutils-bin|kde-cli-tools' packages/*/debian/control ||
		grep -q netpbm packages/boswas-branding/debian/control"
check "the Compatibility Manager's \"Open with\" entry cannot take the place of \"Run with Boswas\" (file name order, shipped defaults)" \
	bash -c "d=packages/boswas-compat-manager/data; e=\$d/com.boswas.CompatibilityManager.Install.desktop
		grep -qx 'NoDisplay=true' \$e && grep -qx 'Exec=boswas-compat-manager --install %f' \$e &&
		[ \"\$(grep -rlE --include='*.desktop' --exclude-dir=target '^MimeType=(.*;)?application/x-msdownload;' packages compatibility desktop |
			sed 's|.*/||' | LC_ALL=C sort | tr '\\n' ' ')\" = 'boswas-winapp-install.desktop com.boswas.CompatibilityManager.Install.desktop ' ] &&
		for t in \$(sed -n 's/^MimeType=//p' \$e | tr ';' ' '); do
			grep -qx \"\$t=boswas-winapp-install.desktop\" \$d/boswas-mimeapps.list &&
				grep -qE \"^MimeType=(.*;)?\$t;\" compatibility/desktop/boswas-winapp-install.desktop || exit 1
		done"
state=packages/boswas-desktop/crates/boswas-compositor/src/state.rs
check "compositor: the privileged protocols are offered by client trust (layer shell, session lock, window list, clipboard control)" \
	bash -c "grep -q 'WlrLayerShellState::new_with_filter::<Self, _>(&dh, privileged)' $state &&
		grep -q 'SessionLockManagerState::new::<Self, _>(&dh, privileged)' $state &&
		grep -q 'ForeignToplevelListState::new_with_filter::<Self>(&dh, privileged)' $state &&
		grep -q 'DataControlState::new::<Self, _>(&dh, Some(&primary_selection_state), privileged)' $state &&
		grep -q 'SecurityContextState::new::<Self, _>(&dh, not_sandboxed)' $state"
check "compositor: shipped defaults enforce the ten-minute lock and shell-only trust" python3 -B -c '
import tomllib
c = tomllib.load(open("packages/boswas-desktop/config/compositor.toml", "rb"))
assert c["lock"]["idle_seconds"] == c["policy"]["lock_idle_max_seconds"] == 600
assert c["policy"]["privileged_protocols"] == "shell"
g = tomllib.load(open("packages/boswas-desktop/config/greeter.toml", "rb"))
assert g["policy"]["privileged_protocols"] == "shell" and g["shell"]["command"][-1] == "--greeter"'
# "outputs" tells what every client already sees as wl_output (plus the modes
# Settings offers); "capture" only opens the capture screen, where the user
# chooses and confirms. Windows, input and screenshots stay with the shell.
# (The screen reader on or off: what Super+Ctrl+Enter does, for Settings' switch; the program is the one the
# system files name.)
# (Settings' shortcut editor: "shortcuts" lists the combinations in use, which the files say anyway;
# "capture-keys" records one combination, only for the program whose window has the keyboard and never
# Super+L, Ctrl+Alt+Del or VT switching: keycapture.rs.)
# ("input-method" answers whether an input method can be turned on here, whether it is and whether it runs, for
# Settings' section; it changes nothing: inputmethod.rs.)
check "compositor: public control connections get version, lock, reload-config, the monitor list, the capture screen, the screen reader switch, the input method's state and the shortcut editor's two only" \
	bash -c "ipc=packages/boswas-desktop/crates/boswas-compositor/src/ipc.rs
		awk '/Available to every connection/,/if !trusted/' \$ipc | grep -oE '^            \"[a-z-]+\" =>' | tr -d ' \"=>' | sort | tr '\n' ' ' | grep -qx 'capture capture-keys input-method lock outputs reload-config screen-reader shortcuts version '"
# unsafe is confined to the files that need it (a foreign library, a raw
# descriptor, an EGL context, the copy into a client's shared memory);
# everything else is safe Rust. This covers the
# code that is shipped (src/); test programs are not part of any package.
unsafe_files="$(grep -rlE '(^|[^a-zA-Z_])unsafe[[:space:]]*(\{|fn|extern|impl)' --include='*.rs' \
	packages/boswas-desktop/crates/*/src packages/boswas-bootsplash/src | sort | tr '\n' ' ')"
check "Rust: unsafe code only in the audited modules" test "$unsafe_files" = \
	"packages/boswas-bootsplash/src/sys.rs packages/boswas-desktop/crates/boswas-compositor/src/backend/udev.rs packages/boswas-desktop/crates/boswas-compositor/src/handlers/screencopy.rs packages/boswas-desktop/crates/boswas-compositor/src/ipc.rs packages/boswas-desktop/crates/boswas-compositor/src/state.rs packages/boswas-desktop/crates/boswas-shell/src/control.rs packages/boswas-desktop/crates/boswas-shell/src/pam.rs "
check "Rust: the design system forbids unsafe code and the boot screen denies it outside sys.rs" \
	bash -c "grep -q '^#!\[forbid(unsafe_code)\]' packages/boswas-desktop/crates/boswas-ui/src/lib.rs &&
		grep -q '^#!\[deny(unsafe_code)\]' packages/boswas-bootsplash/src/lib.rs"
check "Rust: Cargo.lock is committed and both workspaces build with Debian 13's toolchain (rust-version 1.85)" \
	bash -c "for d in packages/boswas-desktop packages/boswas-bootsplash; do
			test -s \$d/Cargo.lock && grep -q '^rust-version = \"1.85\"' \$d/Cargo.toml || exit 1
		done"
check "login: greetd is configured by a drop-in; its own configuration file is not shipped or edited" \
	bash -c "r=packages/boswas-desktop/debian/rules
		grep -q 'greetd.service.d/10-boswas.conf' \$r && grep -q 'etc/boswas/greetd.toml' \$r && ! grep -q 'etc/greetd/' \$r &&
		grep -qx 'ExecStart=/usr/sbin/greetd --config /etc/boswas/greetd.toml' packages/boswas-desktop/session/greetd-boswas.conf"
check "screen lock: the session is locked before suspend (sleep hook) and by the idle policy" \
	bash -c "grep -q -- '--send lock' packages/boswas-desktop/session/boswas-lock-on-sleep &&
		grep -q 'system-sleep/boswas-lock' packages/boswas-desktop/debian/rules"
check_not "login: the shipped greetd configuration signs nobody in automatically" \
	grep -q 'initial_session' packages/boswas-desktop/session/greetd.toml
check "boot loader: the kernel gets a graphics mode on BIOS machines too (live medium and installed system)" \
	bash -c "g=config/live-build/config/bootloaders/grub-pc/grub.cfg;
		grep -q 'grub_platform}\" = \"pc\"' \$g && grep -q 'set gfxpayload=1024x768x32,1024x768,auto' \$g &&
		grep -qx 'GRUB_GFXPAYLOAD_LINUX=keep' config/boswas/grub-boswas.cfg"
# The greeter script: every way the login screen can fail to come up ends at the text login, and a
# compositor that fails after it has run for a while is simply started again.
check "login: the greeter ends normally after a login, and falls back to the text login when the compositor cannot start (status 3), the login screen keeps failing (status 4) or anything fails right after the start" \
	bash -c "t=tests/static/greeter_fallback.sh; want='text-login: --cmd /usr/libexec/boswas/boswas-text-session';
		[ \"\$(\$t 0 5)\" = done ] && [ \"\$(\$t 3 2)\" = \"\$want\" ] && [ \"\$(\$t 3 300)\" = \"\$want\" ] &&
		[ \"\$(\$t 4 70)\" = \"\$want\" ] && [ \"\$(\$t 1 4)\" = \"\$want\" ] && [ \"\$(\$t 101 12)\" = \"\$want\" ]"
check "login: a compositor that fails after running for a while is started again by greetd, not replaced by the text login" \
	bash -c "[ \"\$(tests/static/greeter_fallback.sh 1 200)\" = 'exit: 1' ] && [ \"\$(tests/static/greeter_fallback.sh 139 500)\" = 'exit: 139' ]"
check "login: if greetd fails for good, the text login of the first virtual terminal takes its place" \
	bash -c "d=packages/boswas-desktop/session; grep -qx 'OnFailure=boswas-login-fallback.service' \$d/greetd-boswas.conf &&
		grep -qx 'ExecStart=/usr/libexec/boswas/boswas-login-fallback' \$d/boswas-login-fallback.service &&
		sh -n \$d/boswas-login-fallback && grep -q 'start getty@tty1.service' \$d/boswas-login-fallback"
# The live session signs in the live user that exists. (live-config hands components the default
# name "user"; a component must read username= from the kernel command line itself. With the wrong
# name greetd ends with an error and the screen stays empty.)
live_cmdline="$(sed -n 's/.*--bootappend-live "\([^"]*\)".*/\1/p' config/live-build/auto/config)"
live_user="$(sed -n 's/.*username=\([^ "]*\).*/\1/p' <<<"$live_cmdline")"
check "live session: the image's kernel command line names the live user" test -n "$live_user"
check "live session: the automatic sign-in is for the user named on the kernel command line ($live_user)" \
	bash -c "[ \"\$(tests/static/live_session_user.sh '$live_cmdline' '$live_user')\" = '$live_user' ]"
check "live session: also when the Boswas settings file does not name the user" \
	bash -c "[ \"\$(BOSWAS_LIVE_CONF=/dev/null tests/static/live_session_user.sh '$live_cmdline' '$live_user')\" = '$live_user' ]"
check "live session: another name on the kernel command line is followed" \
	bash -c "[ \"\$(tests/static/live_session_user.sh 'boot=live components username=anita' anita)\" = anita ]"
# Root asks for the password in the live session too (ADR-0087): the component removes live-config's
# NOPASSWD sudo rule and its polkit rule that answers yes to everything.
# AGENTS.md (ADR-0093) guides AI agents through the tree: every path it names must exist.
check "AGENTS.md: every repository path it names exists" python3 -c "
import os, re, sys
text = open('AGENTS.md', encoding='utf-8').read()
paths = {p.rstrip('/') for p in re.findall(r'\\x60([A-Za-z0-9_./-]+)\\x60', text) if '/' in p}
missing = sorted(p for p in paths if not os.path.exists(p))
sys.exit('missing: ' + ', '.join(missing) if missing else 0)"
check "live session: no root without a password (live-config's sudo and polkit grants are removed)" \
	bash -c "[ \"\$(BOSWAS_LIVE_REPORT=root tests/static/live_session_user.sh '$live_cmdline' '$live_user')\" = none ]"
check "live session: no automatic sign-in for a user that does not exist, or with noautologin (the login screen is shown)" \
	bash -c "[ \"\$(tests/static/live_session_user.sh '$live_cmdline' nobody-else)\" = none ] &&
		[ \"\$(tests/static/live_session_user.sh '$live_cmdline noautologin' '$live_user')\" = none ]"
check "boot screen: conflicts with plymouth and puts its client under that name only inside the initramfs" \
	bash -c "grep -qx 'Conflicts: plymouth' packages/boswas-bootsplash/debian/control &&
		! grep -qE 'usr/(s?bin)/plymouth' packages/boswas-bootsplash/debian/rules &&
		grep -q 'plymouth' packages/boswas-bootsplash/initramfs/hook"
check "icons: Boswas Prism is the default icon theme and reads its colours from the token file" \
	bash -c "grep -qx 'Theme=Boswas-Prism' desktop/defaults/kde-settings/kdeglobals.header &&
		grep -q 'tokens.json' desktop/icons/tools/build_prism.py"
check "the earlier brand's typeface and icon themes are gone from the tree and from the packaging (ADR-0107)" \
	bash -c "! ls -d desktop/fonts desktop/icons/Boswas desktop/icons/Boswas-Light desktop/icons/tools/build_icons.py 2>/dev/null | grep -q . &&
		! grep -rqi orbitron packages/*/debian/rules packages/*/debian/control packages/*/debian/copyright config/live-build/config/package-lists &&
		! grep -rqE 'icons/Boswas(-Light)?/' packages/*/debian/rules desktop/icons/install.sh"

check "agent and Control Plane share one command set (schema enum == model)" python3 -B -c '
import json, sys
sys.path[:0] = ["packages/boswas-device-agent", "packages/boswas-compat"]
from boswas_agent.commands import CommandType
schema = json.load(open("packages/boswas-device-agent/schemas/device-command-v2.schema.json"))
assert schema["properties"]["type"]["enum"] == [c.value for c in CommandType]'

# Host firewall: printer and scanner discovery answers from the local link only (the ruleset's text, nft's
# own check, and real datagrams in network namespaces where the tests run as root).
check "firewall: inbound default drop; mDNS answers and WS-Discovery replies from the local link only" \
	python3 -B -m unittest discover -s security/firewall/tests
# Direct Wine (security/apparmor/boswas-wine-direct): the profile attaches to
# the Wine loaders and grants nothing but the caller's terminal; it is not in
# /etc/apparmor.d (only boswas-wine-policy loads it, by DIRECT_WINE).
wine_direct=security/apparmor/boswas-wine-direct
check "direct Wine: the profile attaches to the Wine loaders and wineservers" \
	grep -qx 'profile boswas-wine-direct /usr/lib/wine/{wine,wine64,wineserver32,wineserver64} {' "$wine_direct"
check_not "direct Wine: the profile grants no library, execution, capability, network or include inside it" \
	bash -c "sed -n '/^profile /,/^}/p' '$wine_direct' | sed 1d | grep -v '^[[:space:]]*#' | grep -qE ' [a-z]*[mx][a-z]*,|capability|network|include|/usr/|/lib/'"
check "direct Wine: shipped outside /etc/apparmor.d; boswas-winapp's profile keeps inheriting the loaders (ix)" \
	bash -c "grep -q 'security/apparmor/boswas-wine-direct \$(SHARE)/apparmor/boswas-wine-direct' packages/boswas-compat/debian/rules &&
		grep -qx '  /usr/lib/wine/wine64 mrix,' compatibility/policies/apparmor/boswas-winapp"
# Release signing: the device's Boswas source is generated and always signed;
# no keyring file in the repository holds anything but public keys.
check "release: the Boswas APT source is written with Signed-By only, never trusted=yes" \
	bash -c "grep -q 'Signed-By: \$KEYRING' config/apt/boswas-apt-sources && ! grep -qi 'trusted=yes\|trusted: yes' config/apt/boswas-apt-sources"
check_not "release: no secret key packet in a committed keyring" \
	bash -c "for k in \$(find config packages -name '*.pgp' -o -name '*.gpg' 2>/dev/null); do
		python3 -B -c 'import sys; d=open(sys.argv[1],\"rb\").read(); t=d[0] if d else 0; sys.exit(0 if (t & 0x80) and (((t & 0x3f) if t & 0x40 else (t >> 2) & 15) in (5, 7)) else 1)' \"\$k\" && exit 0; done; exit 1"

finish
