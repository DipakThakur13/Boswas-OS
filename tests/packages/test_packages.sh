#!/usr/bin/env bash
# Boswas packages: build, lintian, contents, CLI unit tests.
set -uo pipefail
. "$(dirname "$0")/../lib.sh"
. "$BOSWAS_REPO_ROOT/build/scripts/lib.sh"
load_release

debs="${TESTWORK:?TESTWORK not set}/debs"
rm -rf "$debs"
if "$BOSWAS_REPO_ROOT/build/scripts/build-packages.sh" "$debs" > "$TESTWORK/build-packages.log" 2>&1; then
	pass "Boswas packages build with dpkg-buildpackage (incl. CLI unit tests)"
else
	fail "Boswas packages build (see $TESTWORK/build-packages.log)"
	finish
fi

for p in boswas-os boswas-cli boswas-branding boswas-security boswas-compat boswas-device-agent boswas-compat-manager \
	boswas-control-center boswas-apps; do
	check "${p}_${BOSWAS_VERSION_ID} .deb produced" test -s "$debs/${p}_${BOSWAS_VERSION_ID}_all.deb"
done
# The native desktop and the boot screen are compiled programs (amd64).
for p in boswas-desktop boswas-bootsplash; do
	check "${p}_${BOSWAS_VERSION_ID} .deb produced (amd64)" test -s "$debs/${p}_${BOSWAS_VERSION_ID}_amd64.deb"
done
server_deb="$debs/server/boswas-control-plane_${BOSWAS_VERSION_ID}_all.deb"
check "boswas-control-plane_${BOSWAS_VERSION_ID} .deb produced (server; not in the device package set)" \
	bash -c "test -s '$server_deb' && ! ls '$debs'/boswas-control-plane_*.deb >/dev/null 2>&1"

# Lintian: errors and warnings fail the suite.
if lintian_out="$(lintian --fail-on error,warning "$debs"/*.deb "$server_deb" 2>&1)"; then
	pass "lintian: no errors or warnings"
else
	fail "lintian: $(printf '%s' "$lintian_out" | grep -E '^[EW]:' | tr '\n' ';')"
fi

# Permissions that matter for security
listing="$(for d in "$debs"/*.deb "$server_deb"; do dpkg-deb -c "$d"; done)"
# Checks that run in a child shell read the listing from a file: it is longer
# than one command-line argument may be (128 KiB) since the icon packs grew.
listing_file="$(mktemp)"
printf '%s\n' "$listing" > "$listing_file"
check "sudoers drop-in is 0440 root:root" grep -qE '^-r--r----- root/root .* \./etc/sudoers\.d/boswas$' <<<"$listing"
check "CLI entry points are executable" grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas$' <<<"$listing"
check_not "no world-writable files" grep -qE '^-.......w' <<<"$listing"
check_not "no setuid/setgid files" grep -qE '^-..[sS]|^-.....[sS]' <<<"$listing"

# Dependencies wire the components together
os_depends="$(dpkg-deb -f "$debs/boswas-os_${BOSWAS_VERSION_ID}_all.deb" Depends 2>/dev/null)"
check "boswas-os depends on all Boswas device components" bash -c '
	for p in boswas-branding boswas-security boswas-cli "boswas-compat " boswas-device-agent boswas-compat-manager \
		boswas-control-center boswas-sysops boswas-android boswas-apps boswas-desktop boswas-bootsplash; do
		grep -q -- "$p" <<<"$1" || exit 1
	done' _ "$os_depends"
check_not "boswas-os does not pull in the Control Plane" grep -q boswas-control-plane <<<"$os_depends"

# Boswas OS identity (ADR-0005): diverted os-release and console banners, Debian's
# EFI directory kept for Secure Boot, live-session integration.
os_deb="$debs/boswas-os_${BOSWAS_VERSION_ID}_all.deb"
os_x="$(mktemp -d)" os_ctl="$(mktemp -d)"
dpkg-deb -x "$os_deb" "$os_x"
dpkg-deb -e "$os_deb" "$os_ctl"
check "identity: os-release names Boswas OS (ID=boswas, ID_LIKE=debian, VERSION_ID without '~')" \
	bash -c "grep -qx 'NAME=\"Boswas OS\"' '$os_x/usr/lib/os-release' && grep -qx 'ID=boswas' '$os_x/usr/lib/os-release' &&
		grep -qx 'ID_LIKE=debian' '$os_x/usr/lib/os-release' && grep -qE '^VERSION_ID=\"[a-z0-9._-]+\"$' '$os_x/usr/lib/os-release'"
check_not "identity: console banners and message of the day do not name Debian" \
	grep -qi debian "$os_x/usr/share/boswas/issue" "$os_x/usr/share/boswas/issue.net" "$os_x/usr/share/boswas/motd"
check "identity: base-files' os-release is diverted on install and restored on removal" \
	bash -c "grep -q -- '--add --rename --divert /usr/lib/os-release.debian /usr/lib/os-release' '$os_ctl/preinst' &&
		grep -q -- '--remove --rename --divert /usr/lib/os-release.debian /usr/lib/os-release' '$os_ctl/postrm'"
check_not "identity: no conffile is diverted (Debian Policy: dpkg does not handle it well)" \
	bash -c "grep -E 'dpkg-divert' '$os_ctl/preinst' | grep -qE '/etc/'"
check "identity: GRUB keeps Debian's distributor (EFI directory, Secure Boot) and hides its menu" \
	bash -c "grep -qx 'GRUB_DISTRIBUTOR=\"Debian\"' '$os_x/etc/default/grub.d/10-boswas.cfg' &&
		grep -qx 'GRUB_TIMEOUT_STYLE=hidden' '$os_x/etc/default/grub.d/10-boswas.cfg'"
check "live session: live user name, Install Boswas OS entry and Live marker (live-config component)" \
	bash -c "grep -q 'LIVE_USER_FULLNAME=\"Boswas OS Live\"' '$os_x/etc/live/config.conf.d/boswas.conf' &&
		test -x '$os_x/usr/lib/live/config/9000-boswas' &&
		grep -q 'Exec=boswas-control-center --page install' '$os_x/usr/lib/live/config/9000-boswas'"
check_not "live session: the live-config component never starts an installer or a browser" \
	grep -qE '^[^#]*(debian-installer|calamares|ubiquity|firefox|xdg-open|kioclient)' "$os_x/usr/lib/live/config/9000-boswas"
rm -rf "$os_x" "$os_ctl"

# WinCompat package
compat_deb="$debs/boswas-compat_${BOSWAS_VERSION_ID}_all.deb"
compat_depends="$(dpkg-deb -f "$compat_deb" Depends 2>/dev/null)"
check "boswas-compat depends on Wine 10, bubblewrap and AppArmor" \
	bash -c "grep -q 'wine64 (>= 10' <<<'$compat_depends' && grep -q bubblewrap <<<'$compat_depends' && grep -q apparmor <<<'$compat_depends'"
check "boswas-winapp command and in-sandbox runner are executable" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas-winapp$' <\"\$1\" && grep -qE '^-rwxr-xr-x root/root .* \./usr/lib/boswas/compat/winapp-exec$' <\"\$1\"" _ "$listing_file"
check "the compatibility report kit is shipped: boswas-compat-report (0755), its module and manual page" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas-compat-report$' <\"\$1\" &&
		grep -qE ' \./usr/lib/boswas/python/boswas_compat/report\.py$' <\"\$1\" &&
		grep -qE ' \./usr/share/man/man1/boswas-compat-report\.1\.gz$' <\"\$1\"" _ "$listing_file"
check "Wine AppArmor profile and WinCompat policy shipped (0644 conffiles)" \
	bash -c "grep -qE '^-rw-r--r-- root/root .* \./etc/apparmor.d/boswas-winapp$' <\"\$1\" && grep -qE '^-rw-r--r-- root/root .* \./etc/boswas/compat/policy.conf$' <\"\$1\"" _ "$listing_file"
ctl="$(mktemp -d)"
dpkg-deb -e "$compat_deb" "$ctl" 2>/dev/null
check "boswas-compat postinst loads the AppArmor profile (dh_apparmor)" grep -q 'apparmor_parser -r -T -W "$APP_PROFILE"' "$ctl/postinst"
check "AppArmor profile and policy are conffiles" bash -c "grep -qx /etc/apparmor.d/boswas-winapp '$ctl/conffiles' && grep -qx /etc/boswas/compat/policy.conf '$ctl/conffiles'"
rm -rf "$ctl"
if command -v apparmor_parser >/dev/null 2>&1 && [ -e /usr/share/apparmor-features/features ]; then
	pextract="$(mktemp -d)"
	dpkg-deb -x "$compat_deb" "$pextract"
	if out="$(apparmor_parser -Q -K -T --base /etc/apparmor.d --features-file /usr/share/apparmor-features/features \
		"$pextract/etc/apparmor.d/boswas-winapp" 2>&1)"; then
		pass "Wine AppArmor profile compiles (apparmor_parser, Debian 13 feature set)"
	else
		fail "Wine AppArmor profile does not compile: $out"
	fi
	rm -rf "$pextract"
else
	skip "Wine AppArmor profile compile check (apparmor_parser not installed; rebuild the builder image)"
fi

# Device agent package
agent_deb="$debs/boswas-device-agent_${BOSWAS_VERSION_ID}_all.deb"
check "device agent: boswas-device, the agent, the session agent and the update helper are executable" \
	bash -c "for f in usr/bin/boswas-device usr/lib/boswas/agent/boswas-device-agent usr/lib/boswas/agent/boswas-session-agent usr/lib/boswas/agent/agent-update; do grep -qE \"^-rwxr-xr-x root/root .* \\./\$f\$\" <\"\$1\" || exit 1; done" _ "$listing_file"
check "device agent: system unit, update template and user unit shipped" \
	bash -c "grep -q '\./usr/lib/systemd/system/boswas-device-agent.service$' <\"\$1\" && grep -q '\./usr/lib/systemd/system/boswas-agent-update@.service$' <\"\$1\" && grep -q '\./usr/lib/systemd/user/boswas-session-agent.service$' <\"\$1\"" _ "$listing_file"
ctl="$(mktemp -d)"
dpkg-deb -e "$agent_deb" "$ctl" 2>/dev/null
check "device agent: postinst enables the agent and, for every user, the session agent" \
	bash -c "grep -q \"deb-systemd-helper enable 'boswas-device-agent.service'\" '$ctl/postinst' && grep -q \"deb-systemd-helper --user enable 'boswas-session-agent.service'\" '$ctl/postinst'"
check "device agent depends on boswas-compat and openssl" \
	bash -c "dpkg-deb -f '$agent_deb' Depends | grep -q 'boswas-compat (>= ' && dpkg-deb -f '$agent_deb' Depends | grep -q openssl"
rm -rf "$ctl"

# Compatibility Manager package
manager_deb="$debs/boswas-compat-manager_${BOSWAS_VERSION_ID}_all.deb"
check "Compatibility Manager: command, desktop entry and the \"Open with\" entry for Windows installers shipped" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas-compat-manager$' <\"\$1\" && grep -q '\./usr/share/applications/com.boswas.CompatibilityManager.desktop$' <\"\$1\" && grep -q '\./usr/share/applications/com.boswas.CompatibilityManager.Install.desktop$' <\"\$1\" && grep -q '\./usr/share/applications/boswas-mimeapps.list$' <\"\$1\"" _ "$listing_file"
check "Compatibility Manager depends on PySide6 and the device agent (its backend)" \
	bash -c "dpkg-deb -f '$manager_deb' Depends | grep -q python3-pyside6.qtwidgets && dpkg-deb -f '$manager_deb' Depends | grep -q boswas-device-agent"

# Control Plane package (server)
ctl="$(mktemp -d)"
dpkg-deb -e "$server_deb" "$ctl" 2>/dev/null
check "Control Plane: configuration is a conffile" grep -qx /etc/boswas-control-plane/control-plane.conf "$ctl/conffiles"
# --no-enable --no-start: a new installation neither enables nor starts it; the
# re-enable runs only for an administrator who enabled it (debian-installed).
check "Control Plane: the service is not enabled or started at installation (needs boswas-cp init first)" \
	bash -c "grep -q \"debian-installed 'boswas-control-plane.service'\" '$ctl/postinst' &&
		! grep -q 'was-enabled defaults to true' '$ctl/postinst' &&
		! grep -qE \"deb-systemd-invoke (start|restart) 'boswas-control-plane\" '$ctl/postinst'"
check "Control Plane: creates its unprivileged service user (sysusers)" grep -q systemd-sysusers "$ctl/postinst"
check "Control Plane: dashboard and protocol modules shipped in its own module directory" \
	bash -c "grep -q '\./usr/share/boswas-control-plane/dashboard/app.js$' <\"\$1\" && grep -q '\./usr/lib/boswas-control-plane/python/boswas_agent/commands.py$' <\"\$1\" && ! grep -q '\./usr/lib/boswas/python/' <<<\"\$(dpkg-deb -c '$server_deb')\"" _ "$listing_file"
rm -rf "$ctl"

# Boswas Control Center (settings hub; Security, Software and Update Centers)
cc_deb="$debs/boswas-control-center_${BOSWAS_VERSION_ID}_all.deb"
check "Control Center and Boswas Store: commands and the four desktop entries shipped (no Install entry: live sessions only)" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas-control-center$' <\"\$1\" &&
		grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas-store$' <\"\$1\" &&
		for e in ControlCenter SecurityCenter SoftwareCenter UpdateCenter; do
			grep -q \"\\./usr/share/applications/com.boswas.\$e.desktop$\" <\"\$1\" || exit 1; done &&
		! grep -q 'InstallBoswasOS' <\"\$1\"" _ "$listing_file"
check "Control Center depends on PySide6, the CLI, the device agent and the branding (presets); no KDE program or library in its Depends and Recommends" \
	bash -c "d=\$(dpkg-deb -f '$cc_deb' Depends); for p in python3-pyside6.qtwidgets boswas-cli boswas-device-agent boswas-branding; do
		grep -q \"\$p\" <<<\"\$d\" || exit 1; done
		! dpkg-deb -f '$cc_deb' Depends Recommends | grep -qiE '(^|[ ,|:(])(libkf[0-9]|kde-cli-tools|systemsettings|plasma|kwin)'"
check "Boswas Store is its own application: the Software Center entry starts boswas-store; its browser is recommended" \
	bash -c "c=\$(mktemp -d) && dpkg-deb -x '$cc_deb' \"\$c\" &&
		grep -qx 'Exec=boswas-store' \"\$c/usr/share/applications/com.boswas.SoftwareCenter.desktop\" &&
		grep -qx 'Name=Boswas Store' \"\$c/usr/share/applications/com.boswas.SoftwareCenter.desktop\" &&
		test -s \"\$c/usr/share/man/man1/boswas-store.1.gz\" &&
		dpkg-deb -f '$cc_deb' Recommends | grep -q python3-pyside6.qtwebenginewidgets;
		r=\$?; rm -rf \"\$c\"; exit \$r"
check "Control Center recommends what its printers, scanners, security keys and web apps pages run (cups-pk-helper for printer administration; never cups-browsed)" \
	bash -c "r=\$(dpkg-deb -f '$cc_deb' Recommends); for p in cups-client cups-bsd cups-pk-helper sane-utils opensc p11-kit chromium; do
		grep -qE \"(^|[ ,])\$p([ ,(]|\$)\" <<<\"\$r\" || { echo \"\$p\"; exit 1; }; done
		! dpkg-deb -f '$cc_deb' Depends Recommends | grep -q cups-browsed"
# Settings > Proxy: the person's proxy reaches the session through /etc/profile (read, never run); gsettings
# (libglib2.0-bin) writes the desktop's proxy keys.
check "Control Center: /etc/profile.d/boswas-proxy.sh (0644, a conffile, valid sh, starts no program); gsettings is a dependency" \
	bash -c "c=\$(mktemp -d) && dpkg-deb -R '$cc_deb' \"\$c\" &&
		grep -qE '^-rw-r--r-- root/root .* \./etc/profile\.d/boswas-proxy\.sh$' <\"\$1\" &&
		grep -qx /etc/profile.d/boswas-proxy.sh \"\$c/DEBIAN/conffiles\" &&
		sh -n \"\$c/etc/profile.d/boswas-proxy.sh\" &&
		! grep -qE 'eval|\\\$\\([^(]|\`' \"\$c/etc/profile.d/boswas-proxy.sh\" &&
		dpkg-deb -f '$cc_deb' Depends | grep -q libglib2.0-bin; r=\$?; rm -rf \"\$c\"; exit \$r" _ "$listing_file"

# boswas-os: the installer's last step, the sources it writes, the required firmware list
check "boswas-os ships the installer's finish step, the signed Debian sources template and the required firmware list" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/lib/boswas/installer/finish-install$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/share/boswas/apt/debian.sources$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/share/boswas/firmware/required.list$' <\"\$1\"" _ "$listing_file"

# Privileged helper: started only by pkexec, one polkit action per operation
sysops_deb="$debs/boswas-sysops_${BOSWAS_VERSION_ID}_all.deb"
check "boswas-sysops: helper in /usr/libexec (0755), polkit actions (0644), nothing on the PATH" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/libexec/boswas/sysops$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/share/polkit-1/actions/com.boswas.sysops.policy$' <\"\$1\" &&
		! grep -qE '\./usr/(s?bin|local/bin)/[^ ]*sysops' <\"\$1\"" _ "$listing_file"
ctl="$(mktemp -d)"
dpkg-deb -e "$sysops_deb" "$ctl" 2>/dev/null
check "boswas-sysops: /etc/boswas/apps.conf is a conffile; depends on apt, pkexec and polkitd" \
	bash -c "grep -qx /etc/boswas/apps.conf '$ctl/conffiles' && d=\$(dpkg-deb -f '$sysops_deb' Depends) &&
		grep -q apt <<<\"\$d\" && grep -q pkexec <<<\"\$d\" && grep -q polkitd <<<\"\$d\""
rm -rf "$ctl"
sx="$(mktemp -d)"
dpkg-deb -x "$sysops_deb" "$sx"
check "boswas-sysops: every operation is a polkit action; state changes need administrator authentication" python3 - \
	"$sx/usr/share/polkit-1/actions/com.boswas.sysops.policy" <<'PYEOF'
import sys
import xml.etree.ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
read_only = {"firmware-report", "android-service", "realm-discover", "realm-status", "tpm-status", "switch-user"}
# Showing the disk's recovery key asks for an administrator every time (no kept authorization), and so do
# writing a system file and putting one back (ADR-0090, ADR-0091): the stricter of the two, as the policy and
# packages/boswas-sysops/tests/test_policy_safety.py have held since then.
fresh = {"recovery-key-show", "install-file", "restore-file"}
seen = set()
for action in root.findall("action"):
    ann = {a.get("key"): a.text for a in action.findall("annotate")}
    op = ann["org.freedesktop.policykit.exec.argv1"]
    assert ann["org.freedesktop.policykit.exec.path"] == "/usr/libexec/boswas/sysops", op
    assert action.get("id") == f"com.boswas.sysops.{op}", op
    d = action.find("defaults")
    assert d.findtext("allow_any") == "no" and d.findtext("allow_inactive") == "no", op
    assert d.findtext("allow_active") == ("yes" if op in read_only else "auth_admin" if op in fresh
                                          else "auth_admin_keep"), op
    seen.add(op)
assert {"apt-install", "apt-remove", "apt-upgrade", "android-runtime-install", "android-init"} <= seen, seen
assert {"tpm-status", "tpm-enroll", "tpm-reseal", "recovery-key-rotate", "recovery-key-show"} <= seen, seen
PYEOF
rm -rf "$sx"

# Work and school accounts (boswas-identity): realmd, SSSD and adcli; home folders 0700; no PackageKit
identity_deb="$debs/boswas-identity_${BOSWAS_VERSION_ID}_all.deb"
check "boswas-identity_${BOSWAS_VERSION_ID} .deb produced" test -s "$identity_deb"
check "boswas-identity: PAM profile, realmd settings and the password-change service (0644)" \
	bash -c "grep -qE '^-rw-r--r-- root/root .* \./usr/share/pam-configs/boswas-mkhomedir$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./etc/realmd.conf$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./etc/pam.d/boswas-password$' <\"\$1\"" _ "$listing_file"
ictl="$(mktemp -d)" ix="$(mktemp -d)"
dpkg-deb -e "$identity_deb" "$ictl" 2>/dev/null
dpkg-deb -x "$identity_deb" "$ix" 2>/dev/null
check "boswas-identity: conffiles; pam-auth-update adds the profile and removes it; depends on realmd, sssd, adcli" \
	bash -c "grep -qx /etc/realmd.conf '$ictl/conffiles' && grep -qx /etc/pam.d/boswas-password '$ictl/conffiles' &&
		grep -q 'pam-auth-update --package' '$ictl/postinst' &&
		grep -q 'pam-auth-update --package --remove boswas-mkhomedir' '$ictl/prerm' &&
		d=\$(dpkg-deb -f '$identity_deb' Depends) && for p in realmd sssd adcli libpam-sss libnss-sss krb5-user boswas-sysops; do
			grep -qE \"(^|[ ,])\$p([ ,(]|\\\$)\" <<<\"\$d\" || exit 1; done"
check "boswas-identity: home folders 0700 (umask=0077), only under /home; realmd installs nothing; the password service only reaches SSSD" \
	bash -c "grep -qE '^[[:space:]]+optional[[:space:]]+pam_mkhomedir.so umask=0077$' '$ix/usr/share/pam-configs/boswas-mkhomedir' &&
		grep -qF 'pam_succeed_if.so quiet home !~ /home/*' '$ix/usr/share/pam-configs/boswas-mkhomedir' &&
		grep -qF 'pam_succeed_if.so quiet home =~ */..*' '$ix/usr/share/pam-configs/boswas-mkhomedir' &&
		grep -qx 'OFFLINE_SIGN_IN_DAYS=\"30\"' '$ix/etc/boswas/identity.conf' && grep -qx /etc/boswas/identity.conf '$ictl/conffiles' &&
		grep -qx 'automatic-install = no' '$ix/etc/realmd.conf' &&
		test \"\$(grep -v '^#' '$ix/etc/pam.d/boswas-password' | grep -c .)\" = 2 &&
		grep -qE '^password[[:space:]]+sufficient[[:space:]]+pam_sss.so$' '$ix/etc/pam.d/boswas-password'"
check_not "boswas-identity: neither PackageKit nor winbind" \
	bash -c "dpkg-deb -f '$identity_deb' Depends Recommends | grep -qE 'packagekit|winbind'"
rm -rf "$ictl" "$ix"

# Android runtime manager: no runtime, no autostart, the pinned repository key
android_deb="$debs/boswas-android_${BOSWAS_VERSION_ID}_all.deb"
check "boswas-android: command (0755), runtime.conf and the Waydroid repository keyring (0644)" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/bin/boswas-android$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/share/boswas/android/runtime.conf$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/share/boswas/keyrings/waydroid.gpg$' <\"\$1\"" _ "$listing_file"
check_not "boswas-android: does not depend on or recommend the Android runtime (opt-in after installation)" \
	bash -c "dpkg-deb -f '$android_deb' Depends Recommends | grep -qiE 'waydroid|lxc|gbinder'"
check_not "boswas-android: ships no desktop entry, autostart or service (nothing starts Android by itself)" \
	bash -c "dpkg-deb -c '$android_deb' | grep -qE '\.(desktop|service|timer)$|/autostart/'"
ax="$(mktemp -d)"
dpkg-deb -x "$android_deb" "$ax"
check "boswas-android: Android images are VANILLA only (never GAPPS)" \
	bash -c "grep -qx 'IMAGE_TYPE=\"VANILLA\"' '$ax/usr/share/boswas/android/runtime.conf' &&
		! grep -v '^[[:space:]]*#' '$ax/usr/share/boswas/android/runtime.conf' | grep -qi 'gapps'"
rm -rf "$ax"

# Package contents never carry key material
extract="$(mktemp -d)"
for d in "$debs"/*.deb "$server_deb"; do dpkg-deb -x "$d" "$extract"; done
check_not "no private keys in packages" grep -rqE -- '-----BEGIN ([A-Z]+ )?PRIVATE KEY-----' "$extract"
check "KDE icon is self-contained (no external <image> references)" \
	bash -c "! grep -q '<image' '$extract/usr/share/icons/hicolor/scalable/apps/boswas-logo.svg'"
# The mark of Platinum Lilac (ADR-0106): two arches and nothing else, the back one first, each with one flat
# fill. The outlines are those of the source, from which the boot screen is built too.
check "branding: the Boswas OS mark (the twin arcs: the back arch in Platinum Lilac, the front arch in Pastel Indigo, flat fills, no part of the mark before) is the launcher icon and About logo" \
	python3 -B - "$BOSWAS_REPO_ROOT/desktop/branding/boswas-os-mark.svg" "$extract/usr/share/icons/hicolor/scalable/apps/boswas-logo.svg" \
	"$extract/usr/share/boswas/branding/boswas-os-mark.svg" "$extract/usr/share/boswas/branding/boswas-about-logo.svg" <<'PYEOF'
import sys
import xml.etree.ElementTree as ET
SVG = "{http://www.w3.org/2000/svg}"
GRADIENTS = {SVG + "linearGradient", SVG + "radialGradient", SVG + "pattern"}


def read(path):
    root = ET.parse(path).getroot()
    paths = [(e.get("fill"), " ".join(e.get("d").split()), e.get("stroke")) for e in root.iter(SVG + "path")]
    return root, paths, open(path, encoding="utf-8").read()


source, logo, mark, about = sys.argv[1:5]
_, arches, _ = read(source)
assert [fill for fill, _, _ in arches] == ["#E8DAFE", "#C6A1FF"], arches
assert all(d.startswith("M ") and d.endswith(" Z") and stroke is None for _, d, stroke in arches), arches
for path in (logo, mark, about):
    root, paths, text = read(path)
    assert paths == arches, path
    assert "boswas-mark-" not in text and "<image" not in text and "<text" not in text, path
    tags = {e.tag for e in root.iter()}
    if path == about:
        assert SVG + "rect" in tags, "the About logo sets the mark on its tile"
    else:
        assert not tags & GRADIENTS and "url(" not in text and SVG + "rect" not in tags, path
PYEOF
# Orbitron stays installed (ADR-0106): the brand's lettering is Inter now, and the font is kept for what names it.
check "branding: Orbitron, the display typeface of the earlier brand, is still shipped (6 static weights, 0644) with its SIL OFL 1.1 licence" \
	bash -c "test \$(grep -cE '^-rw-r--r-- root/root .* \./usr/share/fonts/truetype/orbitron/Orbitron-(Regular|Medium|SemiBold|Bold|ExtraBold|Black)\.ttf$' <\"\$1\") -eq 6 &&
		grep -q 'SIL OPEN FONT LICENSE Version 1.1' '$extract/usr/share/doc/boswas-branding/copyright' &&
		grep -q 'Reserved Font Name: \"Orbitron\"' '$extract/usr/share/doc/boswas-branding/copyright'" _ "$listing_file"
# The boot screen (boswas-bootsplash): the daemon and its client, the
# initramfs integration, and no file named plymouth on the root file system.
splash_deb="$debs/boswas-bootsplash_${BOSWAS_VERSION_ID}_amd64.deb"
splash_listing="$(dpkg-deb -c "$splash_deb")"
check "boot screen: daemon, client, initramfs hook and scripts are shipped executable" \
	bash -c "for f in usr/libexec/boswas/boswas-bootsplashd usr/bin/boswas-bootsplash \
			usr/share/initramfs-tools/hooks/boswas-bootsplash \
			usr/share/initramfs-tools/scripts/init-premount/boswas-bootsplash \
			usr/share/initramfs-tools/scripts/init-bottom/boswas-bootsplash; do
			grep -qE \"^-rwxr-xr-x root/root .* \\./\$f\$\" <<<\"\$1\" || exit 1; done" _ "$splash_listing"
check "boot screen: conflicts with plymouth and installs nothing under that name" \
	bash -c "dpkg-deb -f '$splash_deb' Conflicts | grep -qw plymouth && ! grep -qE '/plymouth[^/]*\$' <<<\"\$1\"" _ "$splash_listing"
check "boot screen: hand-over to the login screen, and shutdown, restart and halt screens (systemd units)" \
	bash -c "for u in quit poweroff reboot halt; do
			grep -q \"\\./usr/lib/systemd/system/boswas-bootsplash-\$u.service\$\" <<<\"\$1\" || exit 1; done" _ "$splash_listing"
check "boot screen: emergency and rescue mode end it before their shell starts; the hand-over does not depend on a pid file" \
	bash -c "x=\$(mktemp -d) && dpkg-deb -x '$splash_deb' \"\$x\" && rc=0;
		for u in emergency rescue; do
			grep -qx 'ExecStartPre=-/usr/bin/boswas-bootsplash quit' \"\$x/usr/lib/systemd/system/\$u.service.d/50-boswas-bootsplash.conf\" || rc=1; done;
		grep -q '^ConditionPathExists=' \"\$x/usr/lib/systemd/system/boswas-bootsplash-quit.service\" && rc=1;
		rm -rf \"\$x\"; exit \$rc"
check "boot screen: the initramfs hook brings the graphics drivers itself (Debian's initramfs-tools has no FRAMEBUFFER option)" \
	bash -c "x=\$(mktemp -d) && dpkg-deb -x '$splash_deb' \"\$x\" && h=\"\$x/usr/share/initramfs-tools/hooks/boswas-bootsplash\" &&
		grep -q 'copy_modules_dir kernel/drivers/gpu/drm' \"\$h\" && grep -q 'manual_add_modules simpledrm' \"\$h\"; rc=\$?; rm -rf \"\$x\"; exit \$rc"
# An installed system's initramfs takes only its own display controllers' drivers (the installer writes
# GRAPHICS_DRIVERS=present); the login screen speaks in the system's language.
check "boot screen: the installed hook reads GRAPHICS_DRIVERS from /etc/boswas/bootsplash.conf; the greeter reads /etc/default/locale" \
	bash -c "x=\$(mktemp -d) && dpkg-deb -x '$splash_deb' \"\$x\" &&
		dpkg-deb -x '$debs/boswas-desktop_${BOSWAS_VERSION_ID}_amd64.deb' \"\$x\" &&
		h=\"\$x/usr/share/initramfs-tools/hooks/boswas-bootsplash\" && sh -n \"\$h\" &&
		grep -qx 'CONFIG=/etc/boswas/bootsplash.conf' \"\$h\" && grep -q 'present_graphics_modules /sys' \"\$h\" &&
		grep -qx 'system_locale /etc/default/locale' \"\$x/usr/libexec/boswas/boswas-greeter\"; rc=\$?; rm -rf \"\$x\"; exit \$rc"
check "boot screen: the daemon reports its version and checks its own sandbox" \
	bash -c "x=\$(mktemp -d) && dpkg-deb -x '$splash_deb' \"\$x\" &&
		\"\$x/usr/bin/boswas-bootsplash\" --version | grep -q '^boswas-bootsplash ${BOSWAS_VERSION_ID}\$'; rc=\$?; rm -rf \"\$x\"; exit \$rc"
check_not "branding no longer depends on Plymouth or ships a Plymouth theme" \
	bash -c "dpkg-deb -f '$debs/boswas-branding_${BOSWAS_VERSION_ID}_all.deb' Depends | grep -q plymouth ||
		test -e '$extract/usr/share/plymouth/themes/boswas'"
# boswas-preset writes the user's files itself (ADR-0042): no KDE configuration tool is a dependency,
# and the installed tool names no KDE program and imports nothing that starts one.
check_not "branding: no KDE program or library in its Depends and Recommends (the Breeze icon theme it recommends is data)" \
	bash -c "dpkg-deb -f '$debs/boswas-branding_${BOSWAS_VERSION_ID}_all.deb' Depends Recommends |
		grep -qiE '(^|[ ,|:(])(libkf[0-9]|kde-cli-tools|systemsettings|plasma|kwin|konsole|dolphin)'"
preset_py="$extract/usr/lib/boswas/python"
check_not "branding: boswas-preset names no KDE program and imports nothing that starts one" \
	grep -rqiE 'kwriteconfig|kreadconfig|plasma|konsole|kscreenlocker|qdbus|lookandfeel|subprocess|os\.system|os\.popen|Popen' \
	"$preset_py/boswas_preset" "$extract/usr/bin/boswas-preset"
preset_count="$(BOSWAS_PRESETS_FILE="$extract/usr/share/boswas/presets/presets.json" PYTHONPATH="$preset_py" \
	python3 -B -m boswas_preset.cli --json list 2>/dev/null |
	python3 -c 'import json, sys; print(len(json.load(sys.stdin)["presets"]))' 2>/dev/null)"
check "branding: the shipped boswas-preset runs and lists the eleven presets ($preset_count)" test "$preset_count" = 11

# The native desktop (boswas-desktop): compositor, shell, session, login.
desktop_deb="$debs/boswas-desktop_${BOSWAS_VERSION_ID}_amd64.deb"
desktop_listing="$(dpkg-deb -c "$desktop_deb")"
check "desktop: compositor, shell, session and login screen programs are shipped executable" \
	bash -c "for f in usr/bin/boswas-compositor usr/bin/boswas-session usr/libexec/boswas/boswas-shell \
			usr/libexec/boswas/boswas-greeter usr/libexec/boswas/boswas-session-ready; do
			grep -qE \"^-rwxr-xr-x root/root .* \\./\$f\$\" <<<\"\$1\" || exit 1; done" _ "$desktop_listing"
check "desktop: the programs run and report the release version" \
	bash -c "'$extract/usr/bin/boswas-compositor' --version | grep -q '^boswas-compositor ' &&
		'$extract/usr/libexec/boswas/boswas-shell' --version | grep -q '^boswas-shell ' &&
		grep -qx '${BOSWAS_VERSION_ID}' '$extract/usr/share/boswas/compositor/version'"
check "desktop: depends on xdg-utils (xdg-open, for programs that open files and addresses)" \
	bash -c "dpkg-deb -f '$desktop_deb' Depends | grep -qE '(^|, )xdg-utils(,|\$| )'"
check "desktop: depends on gsettings, the dconf backend and the GNOME schemas (dark mode and the accent reach GTK applications and Firefox)" \
	bash -c "d=\$(dpkg-deb -f '$desktop_deb' Depends);
		for p in libglib2.0-bin dconf-gsettings-backend gsettings-desktop-schemas; do grep -qE \"(^|[ ,])\$p([ ,(]|\$)\" <<<\"\$d\" || exit 1; done"
schemas_t="$(mktemp -d)"
check "desktop: the schema override gives programs' own title bars minimize, maximize and close" \
	bash -c "o='$extract/usr/share/glib-2.0/schemas/90_boswas-desktop.gschema.override';
		grep -qx '\\[org.gnome.desktop.wm.preferences\\]' \"\$o\" && grep -qx \"button-layout=':minimize,maximize,close'\" \"\$o\" &&
		if [ -r /usr/share/glib-2.0/schemas/org.gnome.desktop.wm.preferences.gschema.xml ]; then
			cp /usr/share/glib-2.0/schemas/*.xml \"\$o\" '$schemas_t'/ && glib-compile-schemas --strict '$schemas_t' &&
			test \"\$(GSETTINGS_SCHEMA_DIR='$schemas_t' GSETTINGS_BACKEND=memory gsettings get org.gnome.desktop.wm.preferences button-layout)\" = \"':minimize,maximize,close'\"; fi"
rm -rf "$schemas_t"
check "desktop: session entry, session target, lock-screen PAM service and compositor defaults" \
	bash -c "grep -qx 'Exec=/usr/bin/boswas-session' '$extract/usr/share/wayland-sessions/boswas.desktop' &&
		grep -qx 'BindsTo=graphical-session.target' '$extract/usr/lib/systemd/user/boswas-session.target' &&
		grep -qx '@include common-auth' '$extract/etc/pam.d/boswas-lock' &&
		test -x '$extract/usr/lib/systemd/system-sleep/boswas-lock' &&
		test -s '$extract/usr/share/boswas/compositor/compositor.toml' && test -s '$extract/usr/share/boswas/compositor/greeter.toml'"
# The look a new account starts with (ADR-0106): Onyx, the dark scheme, with the lilac accent.
check "desktop: the compositor's defaults are the Onyx scheme (dark) with the lilac accent" \
	python3 -IB -c 'import sys, tomllib
c = tomllib.load(open(sys.argv[1], "rb"))["appearance"]
assert (c["scheme"], c["accent"]) == ("dark", "lilac"), c' "$extract/usr/share/boswas/compositor/compositor.toml"
check "desktop: greetd is configured by a drop-in and /etc/boswas/greetd.toml (a conffile); greetd's own file is not shipped" \
	bash -c "grep -qx 'ExecStart=/usr/sbin/greetd --config /etc/boswas/greetd.toml' '$extract/usr/lib/systemd/system/greetd.service.d/10-boswas.conf' &&
		grep -q '\\./etc/boswas/greetd.toml\$' <<<\"\$1\" && ! grep -q '\\./etc/greetd/' <<<\"\$1\" &&
		! grep -q initial_session '$extract/etc/boswas/greetd.toml'" _ "$desktop_listing"
check "desktop: the Settings bridge is shipped, the shell is the polkit agent, and screen sharing goes to the wlroots portal with the shell as its chooser" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \\./usr/libexec/boswas/boswas-services-bridge\$' <<<\"\$1\" &&
		'$extract/usr/libexec/boswas/boswas-services-bridge' --version | grep -q '^boswas-services-bridge ' &&
		! grep -q polkit '$extract/usr/lib/systemd/user/boswas-session.target' &&
		grep -qx 'org.freedesktop.impl.portal.ScreenCast=wlr' '$extract/usr/share/xdg-desktop-portal/boswas-portals.conf' &&
		grep -qx 'chooser_type=dmenu' '$extract/etc/xdg/xdg-desktop-portal-wlr/Boswas' &&
		'$extract/usr/libexec/boswas/boswas-shell' --help | grep -q -- '--choose-output' &&
		grep -qx 'chooser_cmd=/usr/libexec/boswas/boswas-shell --choose-output' '$extract/etc/xdg/xdg-desktop-portal-wlr/Boswas'" _ "$desktop_listing"
check "desktop: what the login screen cannot start without is a dependency, not a recommendation (polkit for the seat, a font and the font configuration, the logind PAM module)" \
	bash -c "d=\$(dpkg-deb -f '$desktop_deb' Depends);
		for p in polkitd fontconfig-config fonts-inter libpam-systemd greetd; do grep -qE \"(^|[ ,])\$p([ ,(]|\$)\" <<<\"\$d\" || exit 1; done"
check "desktop: the compositor documents its exit statuses, and the login screen's compositor starts no X server" \
	bash -c "'$extract/usr/bin/boswas-compositor' --help | grep -q 'Exit status: 0' &&
		grep -A3 '^\[xwayland\]' '$extract/usr/share/boswas/compositor/greeter.toml' | grep -qx 'enabled = false'"
check "desktop: the compositor's messages go to the journal, from the login screen and from a session" \
	bash -c "grep -q 'systemd-cat --identifier=boswas-greeter' '$extract/usr/libexec/boswas/boswas-greeter' &&
		grep -q 'systemd-cat --identifier=boswas-session' '$extract/usr/bin/boswas-session' &&
		grep -q 'journalctl -b -t boswas-session' '$extract/usr/libexec/boswas/boswas-text-session'"
check "desktop: a boot never ends without a login: text login if the login screen cannot start, and if greetd fails for good" \
	bash -c "g='$extract/usr/libexec/boswas/boswas-greeter'; t='$extract/usr/libexec/boswas/boswas-text-session';
		test -x \$g && test -x \$t && sh -n \$g && sh -n \$t &&
		grep -q 'exec /usr/sbin/agreety --cmd /usr/libexec/boswas/boswas-text-session' \$g &&
		grep -qx 'OnFailure=boswas-login-fallback.service' '$extract/usr/lib/systemd/system/greetd.service.d/10-boswas.conf' &&
		grep -qx 'ExecStart=/usr/libexec/boswas/boswas-login-fallback' '$extract/usr/lib/systemd/system/boswas-login-fallback.service' &&
		test -x '$extract/usr/libexec/boswas/boswas-login-fallback' &&
		grep -qx 'Conflicts=getty@tty1.service' '$extract/usr/lib/systemd/system/greetd.service.d/10-boswas.conf'"
# Switch user: a second greetd on the next free virtual terminal, started only by boswas-sysops switch-user
# in front of a locked session; it runs the same sign-in screen, which ends after handing over.
check "desktop: Switch user's sign-in screen is a second greetd on the next free virtual terminal, never started at boot" \
	bash -c "u='$extract/usr/lib/systemd/system/boswas-switch-greeter@.service'; c='$extract/usr/share/boswas/greetd-switch.toml';
		grep -qx 'ExecStart=/usr/sbin/greetd --config /usr/share/boswas/greetd-switch.toml' \$u &&
		grep -qx 'SuccessExitStatus=1' \$u && ! grep -q '^\[Install\]' \$u &&
		grep -qx 'vt = \"next\"' \$c && grep -qx 'switch = true' \$c &&
		grep -qx 'command = \"/usr/libexec/boswas/boswas-greeter --switch\"' \$c &&
		! grep -q 'initial_session' \$c &&
		grep -q 'BOSWAS_GREETER_SWITCH=1' '$extract/usr/libexec/boswas/boswas-greeter'"
# NVIDIA's own driver needs kernel mode setting for the compositor to see its monitors.
check "desktop: NVIDIA's driver gets kernel mode setting (modprobe options, harmless without the driver)" \
	bash -c "grep -qx 'options nvidia-drm modeset=1 fbdev=1' '$extract/usr/lib/modprobe.d/boswas-nvidia-drm.conf'"
check "desktop: depends on greetd, a session bus and the Mesa drivers; no Plasma, KWin or SDDM anywhere in its relations" \
	bash -c "d=\$(dpkg-deb -f '$desktop_deb' Depends Recommends Suggests);
		for p in greetd dbus-user-session libegl1 libgl1-mesa-dri libseat1 libinput10; do grep -q \"\$p\" <<<\"\$d\" || exit 1; done;
		! grep -qE 'plasma-workspace|plasma-desktop|kwin|sddm' <<<\"\$d\""
# The screen reader (Orca): started by the compositor (Super+Ctrl+Enter, sign-in), which alone names it;
# the session exports what Qt and GTK need for AT-SPI; the login screen has a bus for it; the image has it.
check "screen reader: the compositor starts Orca by its shortcut, the login screen can too, and the session and the login screen expose AT-SPI" \
	bash -c "c='$extract/usr/share/boswas/compositor/compositor.toml'; g='$extract/usr/share/boswas/compositor/greeter.toml';
		for f in \$c \$g; do grep -A10 '^\\[screen_reader\\]' \$f | grep -qx 'command = \\[\"/usr/bin/orca\"\\]' &&
			grep -A10 '^\\[screen_reader\\]' \$f | grep -qx 'shortcut = true' || exit 1; done;
		grep -qx 'contrast_theme = \"none\"' \$c &&
		s='$extract/usr/bin/boswas-session'; grep -qx 'export QT_ACCESSIBILITY=1' \$s &&
		grep -qx 'export QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1' \$s && grep -qx 'unset NO_AT_BRIDGE' \$s &&
		grep -q 'QT_ACCESSIBILITY QT_LINUX_ACCESSIBILITY_ALWAYS_ON' '$extract/usr/libexec/boswas/boswas-session-ready' &&
		grep -q 'dbus-run-session --' '$extract/usr/libexec/boswas/boswas-greeter' &&
		'$extract/usr/bin/boswas-compositor' --help >/dev/null"
check "screen reader: Orca, speech-dispatcher with eSpeak NG and the AT-SPI bus are on the image; brltty is not (a root service probing USB devices at every boot)" \
	bash -c "l=$BOSWAS_REPO_ROOT/config/live-build/config/package-lists/boswas-a11y.list.chroot; test -s \$l &&
		for p in orca speech-dispatcher speech-dispatcher-espeak-ng espeak-ng espeak-ng-data at-spi2-core libatk-adaptor; do
			sed 's/#.*//' \$l | grep -qx \"\$p\" || exit 1; done;
		! sed 's/#.*//' $BOSWAS_REPO_ROOT/config/live-build/config/package-lists/*.list.chroot | grep -qx brltty"
check "desktop: KDE application defaults select the Prism colours and the Boswas Prism icons, and are the only file of that directory" \
	bash -c "d='$extract/usr/share/boswas/kde-settings'; grep -qx 'Theme=Boswas-Prism' \$d/kdeglobals &&
		grep -qx 'ColorScheme=BoswasPrism' \$d/kdeglobals && ! grep -q LookAndFeelPackage \$d/kdeglobals &&
		[ \"\$(ls \$d)\" = kdeglobals ] &&
		test -s '$extract/usr/share/color-schemes/BoswasPrism.colors' && test -s '$extract/usr/share/boswas/ui/tokens.json'"
# The Prism schemes are Platinum Lilac's (ADR-0106). A section of a scheme: from its heading to the next one.
check "desktop: the Prism colours are Platinum Lilac (Onyx: Obsidian views, Pearl White text; Light: Frost White windows, Carbon Black text; in both the selection is Pastel Indigo with Carbon Black on it), in the defaults and in both schemes" \
	bash -c "section() { sed -n \"/^\\[Colors:\$2\\]\$/,/^\\[/p\" \"\$1\"; }
		for f in '$extract/usr/share/boswas/kde-settings/kdeglobals' '$extract/usr/share/color-schemes/BoswasPrism.colors'; do
			section \$f View | grep -qx 'BackgroundNormal=12,12,14' && section \$f View | grep -qx 'ForegroundNormal=250,250,250' &&
			section \$f Selection | grep -qx 'BackgroundNormal=198,161,255' &&
			section \$f Selection | grep -qx 'ForegroundNormal=24,24,27' || exit 1; done
		f='$extract/usr/share/color-schemes/BoswasPrismLight.colors'
		section \$f Window | grep -qx 'BackgroundNormal=250,249,252' && section \$f Window | grep -qx 'ForegroundNormal=24,24,27' &&
		section \$f Selection | grep -qx 'BackgroundNormal=198,161,255' && section \$f Selection | grep -qx 'ForegroundNormal=24,24,27'"
check "presets: eleven colour schemes and eleven wallpapers (light and dark artwork) are shipped" \
	bash -c "[ \$(ls '$extract'/usr/share/color-schemes/Boswas*.colors | grep -vc BoswasPrism) -eq 11 ] &&
		[ \$(ls -d '$extract'/usr/share/wallpapers/Boswas-* | wc -l) -eq 11 ] &&
		for w in '$extract'/usr/share/wallpapers/Boswas-*; do
			test -s \$w/metadata.json && test -s \$w/contents/images/3840x2160.png && test -s \$w/contents/images_dark/3840x2160.png || exit 1
		done"
# Lilac is the default look (ADR-0106): the wallpaper package "Boswas" and the login background are copies
# of its pictures, which are computed (3840x2160 PNG). Prompt, the default before, is not shipped any more.
check "presets: Lilac is the first and the default preset; the wallpaper \"Boswas\" and the login background are its pictures; the preset Prompt is gone" \
	bash -c "s='$extract/usr/share'; python3 -c 'import json, sys; d = json.load(open(sys.argv[1], encoding=\"utf-8\"))
ids = [p[\"id\"] for p in d[\"presets\"]]
assert d[\"default\"] == \"lilac\" == ids[0] and \"prompt\" not in ids and len(ids) == len(set(ids)) == 11, ids
assert d[\"presets\"][0][\"name\"] == \"Boswas Lilac\" and d[\"presets\"][0][\"variant\"] == \"dark\"' \$s/boswas/presets/presets.json &&
		test -s \$s/color-schemes/BoswasLilac.colors &&
		for i in contents/images/3840x2160.png contents/images_dark/3840x2160.png contents/screenshot.png; do
			cmp -s \$s/wallpapers/Boswas-Lilac/\$i \$s/wallpapers/Boswas/\$i || exit 1; done &&
		! cmp -s \$s/wallpapers/Boswas/contents/images/3840x2160.png \$s/wallpapers/Boswas/contents/images_dark/3840x2160.png &&
		cmp -s \$s/boswas/presets/lock/lilac.png \$s/boswas/branding/login-background.png &&
		for i in wallpapers/Boswas-Lilac/contents/images/3840x2160.png wallpapers/Boswas-Lilac/contents/images_dark/3840x2160.png \
				boswas/presets/lock/lilac.png; do
			python3 -c 'import struct, sys; h = open(sys.argv[1], \"rb\").read(24)
assert h[:8] == b\"\\x89PNG\\r\\n\\x1a\\n\" and struct.unpack(\">II\", h[16:24]) == (3840, 2160)' \$s/\$i || exit 1; done &&
		! ls \$s/color-schemes \$s/wallpapers \$s/boswas/presets/lock \$s/boswas/presets/previews | grep -qi prompt"
check "icons: Boswas Prism and Boswas Prism Light are installed with the launcher, lock and panel status icons" \
	bash -c "for t in Boswas-Prism Boswas-Prism-Light; do
			for f in index.theme scalable/apps/boswas-logo.svg scalable/apps/boswas-control-center.svg scalable/places/folder.svg \
				scalable/status/network-wired-symbolic.svg scalable/status/battery-full-symbolic.svg \
				scalable/actions/system-search-symbolic.svg scalable/actions/system-shutdown-symbolic.svg; do
				test -s '$extract/usr/share/icons/'\$t/\$f || exit 1; done; done"
# Other vendors' applications keep the icons their own packages install (ADR-0106): no Boswas package installs
# an icon, or a link to one, that is named after such an application (the words of a name are what stands
# between its hyphens, dots and underscores; a file type is named by its MIME type and is not an application).
check_not "icons: no Boswas package installs an icon named after another vendor's application (Firefox, Chromium, Thunderbird, LibreOffice, GIMP, VLC, Steam, KDE's and GNOME's programs)" \
	bash -c "find '$extract/usr/share/icons' '$extract/usr/share/pixmaps' -path '*/Boswas-Cursors' -prune -o \\( -type f -o -type l \\) ! -path '*/mimetypes/*' -printf '%f\\n' 2>/dev/null |
		grep -iE '(^|[-._])(firefox|mozilla|chromium|chrome|google|thunderbird|libreoffice|openoffice|soffice|gimp|inkscape|krita|vlc|videolan|mpv|steam|valvesoftware|konsole|dolphin|kate|kwrite|okular|gwenview|ark|spectacle|kcalc|konqueror|systemsettings|nautilus|gedit|evince|wine)([-._]|\$)'"
check "pointer: Boswas-Cursors is shipped (XCursor files and the names toolkits ask for) and is the theme of the compositor, the login screen and the session" \
	bash -c "t='$extract/usr/share/icons/Boswas-Cursors'; test -s \$t/index.theme &&
		for n in default pointer text wait progress grab not-allowed ns-resize nwse-resize left_ptr xterm hand2 watch; do
			test -s \$t/cursors/\$n && [ \"\$(head -c 4 \$t/cursors/\$n)\" = Xcur ] || exit 1; done;
		grep -qx 'cursor_theme = \"Boswas-Cursors\"' '$extract/usr/share/boswas/compositor/compositor.toml' &&
		grep -qx 'cursor_theme = \"Boswas-Cursors\"' '$extract/usr/share/boswas/compositor/greeter.toml' &&
		grep -q 'XCURSOR_THEME:-Boswas-Cursors' '$extract/usr/bin/boswas-session' &&
		grep -q 'XCURSOR_THEME:-Boswas-Cursors' '$extract/usr/libexec/boswas/boswas-greeter'"
check "pointer: boswas-branding registers the theme as the default cursor theme (x-cursor-theme alternative) and removes it again" \
	bash -c "grep -qx 'Inherits=Boswas-Cursors' '$extract/usr/share/icons/Boswas-Cursors/cursor.theme' &&
		test -d '$extract/usr/share/icons/default' && ! test -e '$extract/usr/share/icons/default/index.theme' &&
		c=\$(mktemp -d) && dpkg-deb -e '$debs/boswas-branding_${BOSWAS_VERSION_ID}_all.deb' \"\$c\" &&
		grep -q 'update-alternatives --install /usr/share/icons/default/index.theme x-cursor-theme' \"\$c/postinst\" &&
		grep -q '/usr/share/icons/Boswas-Cursors/cursor.theme 150' \"\$c/postinst\" &&
		grep -q 'update-alternatives --remove x-cursor-theme /usr/share/icons/Boswas-Cursors/cursor.theme' \"\$c/prerm\" && rm -rf \"\$c\""
check_not "pointer: no Boswas package names KDE's Breeze cursor theme (files or relations)" \
	bash -c "if grep -rqs breeze_cursors '$extract/usr/share/boswas' '$extract/usr/bin/boswas-session' '$extract/usr/libexec/boswas/boswas-greeter'; then exit 0; fi;
		for d in '$debs'/boswas-*.deb; do dpkg-deb -f \"\$d\" Depends Recommends Suggests | grep -q breeze-cursor-theme && exit 0; done; exit 1"
check_not "desktop: no Plasma shell, KSplash, SDDM or Plasma session file is shipped by a Boswas package" \
	bash -c "test -e '$extract/usr/share/plasma/plasmoids' || test -e '$extract/usr/share/plasma/look-and-feel/com.boswas.splash' ||
		test -e '$extract/etc/sddm.conf.d' || test -e '$extract/usr/share/sddm' || test -e '$extract/etc/xdg/plasma-workspace'"
# Nothing is shipped for programs that are not: Plasma (Global Themes, panel layouts), Konsole
# (profiles, colour schemes, its default profile), System Settings (the About module's file)
# and Dolphin (service menus). ADR-0042.
check_not "no Boswas package ships anything under /usr/share/plasma, /usr/share/konsole or /usr/share/kio" \
	grep -qE ' \./usr/share/(plasma|konsole|kio)(/|$)' "$listing_file"
check_not "no Boswas package ships a Konsole profile or colour scheme, a konsolerc, a System Settings module file or a service menu anywhere" \
	grep -qiE '\.(profile|colorscheme)$|/konsolerc$|/kcm-about-distrorc$|/servicemenus/|/look-and-feel/' "$listing_file"
# In the place of the service menu: "Install with Boswas Compatibility Manager" is an entry file
# managers offer under "Open with" (hidden from the menu, the installer types, --install %f). It
# must not take the place of "Run with Boswas" (boswas-compat) as what opens a Windows program:
#   * without a list of defaults, xdg-mime and GLib take the first entry of mimeinfo.cache, which
#     update-desktop-database writes in the byte order of the file names;
#   * Boswas Files would go by the name of the application, so the Compatibility Manager ships the
#     Boswas desktop's defaults for these types.
apps_dir="$extract/usr/share/applications"
install_entry="$apps_dir/com.boswas.CompatibilityManager.Install.desktop"
installer_types="application/x-msdownload application/x-ms-dos-executable application/vnd.microsoft.portable-executable application/x-msi"
check "Compatibility Manager: \"Install with Boswas Compatibility Manager\" is a hidden entry that runs --install %f" \
	bash -c "grep -qx 'Type=Application' '$install_entry' && grep -qx 'NoDisplay=true' '$install_entry' &&
		grep -qx 'Name=Install with Boswas Compatibility Manager' '$install_entry' &&
		grep -qx 'Exec=boswas-compat-manager --install %f' '$install_entry'"
for t in $installer_types; do
	first="$(grep -lE "^MimeType=(.*;)?$t;" "$apps_dir"/*.desktop 2>/dev/null | sed 's|.*/||' | LC_ALL=C sort | tr '\n' ' ')"
	check "Windows installers ($t): offered by \"Run with Boswas\" first, then the Compatibility Manager; the default is \"Run with Boswas\"" \
		bash -c "[ '$first' = 'boswas-winapp-install.desktop com.boswas.CompatibilityManager.Install.desktop ' ] &&
			grep -qx '$t=boswas-winapp-install.desktop' '$apps_dir/boswas-mimeapps.list'"
done
check "Compatibility Manager: its list of defaults names nothing but \"Run with Boswas\" for those four types" \
	bash -c "[ \"\$(grep -c = '$apps_dir/boswas-mimeapps.list')\" = 4 ] && [ \"\$(grep -vc '^#' '$apps_dir/boswas-mimeapps.list')\" = 5 ] &&
		grep -qx '\[Default Applications\]' '$apps_dir/boswas-mimeapps.list'"
if command -v desktop-file-validate >/dev/null 2>&1; then
	check "Compatibility Manager: both desktop entries are valid (desktop-file-validate)" \
		desktop-file-validate "$apps_dir/com.boswas.CompatibilityManager.desktop" "$install_entry"
else
	skip "Compatibility Manager: desktop entries validated (desktop-file-validate is not installed)"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
	cache_dir="$extract/boswas-mime-cache-check"
	mkdir -p "$cache_dir" && cp "$apps_dir"/*.desktop "$cache_dir/" && update-desktop-database "$cache_dir" >/dev/null 2>&1
	check "mimeinfo.cache of the Boswas entries lists \"Run with Boswas\" first for Windows programs" \
		grep -qE '^application/x-msdownload=boswas-winapp-install\.desktop;' "$cache_dir/mimeinfo.cache"
else
	skip "mimeinfo.cache order of the Windows installer entries (update-desktop-database is not installed)"
fi
# The system applications (boswas-apps) and the toolkit they are built on.
apps_deb="$debs/boswas-apps_${BOSWAS_VERSION_ID}_all.deb"
apps_listing="$(dpkg-deb -c "$apps_deb")"
check "apps: every application has its launcher (0755), desktop entry, manual page and module" \
	bash -c "for a in files:Files:files terminal:Terminal:terminal text-editor:TextEditor:text_editor \
			calculator:Calculator:calculator task-manager:TaskManager:task_manager photos:Photos:photos \
			media-player:MediaPlayer:media_player camera:Camera:camera document-viewer:DocumentViewer:document_viewer \
			archive-manager:ArchiveManager:archive_manager clock:Clock:clock calendar:Calendar:calendar \
			snipping-tool:SnippingTool:snipping_tool weather:Weather:weather scanner:Scanner:scanner docs:Docs:docs \
			assistant:Assistant:assistant; do
			IFS=: read -r bin id mod <<<\"\$a\"
			grep -qE \"^-rwxr-xr-x root/root .* \\./usr/bin/boswas-\$bin\$\" <<<\"\$1\" || { echo \"launcher \$bin\"; exit 1; }
			grep -qE \"^Exec=boswas-\$bin( |\$)\" '$extract/usr/share/applications/com.boswas.'\$id.desktop || { echo \"entry \$id\"; exit 1; }
			test -s '$extract/usr/share/man/man1/boswas-'\$bin.1.gz || { echo \"man \$bin\"; exit 1; }
			test -s '$extract/usr/lib/boswas/python/boswas_apps/'\$mod/__init__.py || { echo \"module \$mod\"; exit 1; }
		done" _ "$apps_listing"
check "apps: the reminders service is shipped and starts with the Boswas session only (XDG autostart)" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \\./usr/bin/boswas-reminders\$' <<<\"\$1\" &&
		f='$extract/etc/xdg/autostart/com.boswas.Reminders.desktop' &&
		grep -qx 'Exec=boswas-reminders' \"\$f\" && grep -qx 'OnlyShowIn=Boswas;' \"\$f\" && grep -qx 'NoDisplay=true' \"\$f\" &&
		! test -e '$extract/usr/share/applications/com.boswas.Reminders.desktop'" _ "$apps_listing"
check "apps: default applications for the Boswas desktop (pictures open in Photos, folders in Files, web addresses in Firefox ESR)" \
	bash -c "grep -qE ' \\./usr/share/applications/mimeapps\\.list\$' <<<\"\$1\" &&
		f='$extract/usr/share/applications/mimeapps.list' &&
		grep -qx '\\[Default Applications\\]' \"\$f\" &&
		grep -qx 'image/png=com.boswas.Photos.desktop' \"\$f\" &&
		grep -qx 'inode/directory=com.boswas.Files.desktop' \"\$f\" &&
		grep -qx 'x-scheme-handler/https=firefox-esr.desktop' \"\$f\" &&
		grep -qx 'application/vnd.openxmlformats-officedocument.wordprocessingml.document=libreoffice-writer.desktop' \"\$f\" &&
		grep -qx 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet=libreoffice-calc.desktop' \"\$f\" &&
		grep -qx 'application/vnd.openxmlformats-officedocument.presentationml.presentation=libreoffice-impress.desktop' \"\$f\" &&
		grep -qx 'x-scheme-handler/mailto=thunderbird.desktop' \"\$f\" &&
		for id in \$(sed -n 's/^[^#=]*=//p' \"\$f\" | tr ';' '\\n' | sort -u |
				grep -vE '^(firefox-esr|libreoffice-(writer|calc|impress|draw)|thunderbird)\\.desktop\$'); do
			test -s '$extract/usr/share/applications/'\"\$id\" || { echo \"no entry \$id\"; exit 1; }; done" _ "$apps_listing"
check "apps: the weather update for the lock screen is a hardened user service, its timer enabled for every user with the Boswas session" \
	bash -c "grep -qE ' \\./usr/lib/systemd/user/boswas-weather-update\\.service\$' <<<\"\$1\" &&
		grep -qE ' \\./usr/lib/systemd/user/boswas-weather-update\\.timer\$' <<<\"\$1\" &&
		u='$extract/usr/lib/systemd/user/boswas-weather-update' &&
		grep -q '^ExecStart=.*boswas-weather --update-lock-screen' \"\$u.service\" &&
		grep -qx 'NoNewPrivileges=yes' \"\$u.service\" && grep -qx 'ProtectSystem=strict' \"\$u.service\" &&
		grep -q '^RestrictAddressFamilies=' \"\$u.service\" &&
		grep -qx 'WantedBy=boswas-session.target' \"\$u.timer\" &&
		c=\$(mktemp -d) && dpkg-deb -e '$apps_deb' \"\$c\" &&
		grep -q \"deb-systemd-helper --user enable 'boswas-weather-update.timer'\" \"\$c/postinst\"; r=\$?; rm -rf \"\$c\"; exit \$r" _ "$apps_listing"
check "apps: every desktop entry of a Boswas application names an icon, one of its own (boswas-*), which the Boswas Prism pack draws in both of its themes" \
	bash -c "n=0; for f in '$extract'/usr/share/applications/com.boswas.*.desktop; do
			icon=\$(sed -n 's/^Icon=//p' \"\$f\" | head -1); n=\$((n + 1))
			case \"\$icon\" in boswas-*) ;; *) echo \"\$f: \$icon\"; exit 1 ;; esac
			for t in Boswas-Prism Boswas-Prism-Light; do
				test -s '$extract/usr/share/icons/'\$t/scalable/apps/\$icon.svg || { echo \"\$f: \$icon\"; exit 1; }; done
		done; [ \$n -ge 17 ]"
check "apps: Scanner runs scanimage and Document Viewer hands office documents to LibreOffice, each by a fixed absolute path" \
	bash -c "grep -qx 'SCANIMAGE = \"/usr/bin/scanimage\"' '$extract/usr/lib/boswas/python/boswas_apps/scanner/sane.py' &&
		grep -qx 'LIBREOFFICE = \"/usr/bin/libreoffice\"' '$extract/usr/lib/boswas/python/boswas_apps/document_viewer/handoff.py' &&
		dpkg-deb -f '$apps_deb' Recommends | grep -q sane-utils"
check "apps: Document Viewer writes highlights and notes with pypdf, which is recommended and not required (ADR-0103)" \
	bash -c "dpkg-deb -f '$apps_deb' Recommends | grep -qE '(^|[ ,])python3-pypdf([ ,]|\$)' &&
		! dpkg-deb -f '$apps_deb' Depends | grep -q python3-pypdf &&
		test -s '$extract/usr/lib/boswas/python/boswas_apps/document_viewer/annotations.py'"
check "branding: Firefox ESR loads p11-kit's proxy (smart cards, signing tokens); Chromium and LibreOffice defaults are installed" \
	bash -c "b=\$(mktemp -d) && dpkg-deb -x '$debs/boswas-branding_${BOSWAS_VERSION_ID}_all.deb' \"\$b\" &&
		python3 -c 'import json, sys; p = json.load(open(sys.argv[1]))[\"policies\"];
assert \"/usr/lib/x86_64-linux-gnu/p11-kit-proxy.so\" in p[\"SecurityDevices\"][\"Add\"].values()' \"\$b/usr/lib/firefox-esr/distribution/policies.json\" &&
		python3 -c 'import json, sys; p = json.load(open(sys.argv[1])); assert p[\"BackgroundModeEnabled\"] is False and p[\"BrowserSignin\"] == 0' \"\$b/etc/chromium/policies/managed/boswas.json\" &&
		grep -q '<value>MS Word 2007 XML</value>' \"\$b/usr/lib/libreoffice/share/registry/boswas-defaults.xcd\" &&
		grep -q '<value>Calc MS Excel 2007 XML</value>' \"\$b/usr/lib/libreoffice/share/registry/boswas-defaults.xcd\" &&
		grep -q '<value>Impress MS PowerPoint 2007 XML</value>' \"\$b/usr/lib/libreoffice/share/registry/boswas-defaults.xcd\";
		r=\$?; rm -rf \"\$b\"; exit \$r"
check "branding: DuckDuckGo is the default search engine of Firefox ESR and, recommended (each person may change it), of Chromium" \
	bash -c "b=\$(mktemp -d) && dpkg-deb -x '$debs/boswas-branding_${BOSWAS_VERSION_ID}_all.deb' \"\$b\" &&
		python3 -c 'import json, sys; p = json.load(open(sys.argv[1]))[\"policies\"]; assert p[\"SearchEngines\"][\"Default\"] == \"DuckDuckGo\"' \"\$b/usr/lib/firefox-esr/distribution/policies.json\" &&
		python3 -c 'import json, sys; p = json.load(open(sys.argv[1])); assert p[\"DefaultSearchProviderEnabled\"] is True and p[\"DefaultSearchProviderSearchURL\"] == \"https://duckduckgo.com/?q={searchTerms}\"' \"\$b/etc/chromium/policies/recommended/boswas-search.json\" &&
		test ! -e \"\$b/etc/chromium/policies/managed/boswas-search.json\";
		r=\$?; rm -rf \"\$b\"; exit \$r"
check "branding: Chromium runs as a Wayland application in the Wayland session (drag and drop, clipboard)" \
	bash -c "b=\$(mktemp -d) && dpkg-deb -x '$debs/boswas-branding_${BOSWAS_VERSION_ID}_all.deb' \"\$b\" &&
		f=\"\$b/etc/chromium.d/boswas-wayland\" && sh -n \"\$f\" &&
		test \"\$(CHROMIUM_FLAGS=--start-maximized sh -c '. \"\$1\"; printf %s \"\$CHROMIUM_FLAGS\"' sh \"\$f\")\" = '--start-maximized --ozone-platform-hint=auto';
		r=\$?; rm -rf \"\$b\"; exit \$r"
check "apps: the toolkit is installed by boswas-branding next to the applications' modules" \
	bash -c "test -s '$extract/usr/lib/boswas/python/boswas_fluent/__init__.py' &&
		test -s '$extract/usr/lib/boswas/python/boswas_fluent/widgets/navigation.py' &&
		dpkg-deb -f '$apps_deb' Depends | grep -q 'boswas-branding'"
check "apps: Boswas Terminal is an x-terminal-emulator alternative; no KDE application in the relations" \
	bash -c "dpkg-deb -f '$apps_deb' Provides | grep -qx 'x-terminal-emulator' &&
		c=\$(mktemp -d) && dpkg-deb -e '$apps_deb' \"\$c\" && grep -q 'update-alternatives --install /usr/bin/x-terminal-emulator' \"\$c/postinst\" &&
		grep -q 'update-alternatives --remove x-terminal-emulator' \"\$c/prerm\" && rm -rf \"\$c\" &&
		! dpkg-deb -f '$apps_deb' Depends Recommends Suggests | grep -qE 'konsole|dolphin|kwrite|okular|gwenview|kcalc|(^|[ ,])ark([ ,]|\$)'"
check_not "apps: no world-writable or setuid file" grep -qE '^-.......w|^-..[sS]|^-.....[sS]' <<<"$apps_listing"
check "terminal: Boswas prompt and welcome (sources the user's ~/.bashrc first)" \
	bash -c "grep -q '\\. \"\$HOME/.bashrc\"' '$extract/usr/share/boswas/terminal/bashrc' && test -x '$extract/usr/bin/boswas-welcome'"
check "terminal: ~/.local/bin is on PATH once, even if it did not exist at login (per-user installers, AI agents)" \
	bash -c "p=\$(env -i HOME=/nonexistent-home PATH=/usr/bin:/bin bash --rcfile '$extract/usr/share/boswas/terminal/bashrc' -i -c 'echo \$PATH' 2>/dev/null | tail -n 1) &&
		case \"\$p\" in /nonexistent-home/.local/bin:*/usr/bin:/bin) ;; *) exit 1 ;; esac &&
		case \":\${p#*:}:\" in *:/nonexistent-home/.local/bin:*) exit 1 ;; esac"
check_not "branding: the retired teal accent and Boswas Group gear logo are gone" \
	bash -c "grep -rqiE '#17C6C0|#2ED3CD|23,198,192' '$extract/usr/share/boswas' '$extract/usr/share/color-schemes' '$extract/usr/share/icons' ||
		test -e '$extract/usr/share/boswas/branding/boswas-group-logo.svg'"
rm -rf "$extract"

# The office list of the image (boswas-office.list.chroot): printing with discovery and printer
# administration, scanning, smart cards and tokens, the office suite, mail and Chromium; cups-browsed
# stays out (CUPS makes the queues of driverless printers itself).
office_list="$BOSWAS_REPO_ROOT/config/live-build/config/package-lists/boswas-office.list.chroot"
check "image: the office list names printing, scanning, tokens, LibreOffice (GTK 3), Thunderbird and Chromium" \
	bash -c "for p in cups cups-client cups-bsd cups-pk-helper ipp-usb avahi-daemon libnss-mdns sane-utils sane-airscan \
			pcscd libccid opensc p11-kit-modules libreoffice-writer libreoffice-calc libreoffice-impress libreoffice-gtk3 \
			fonts-crosextra-carlito thunderbird hunspell-hi chromium; do
			grep -qx \"\$p\" '$office_list' || { echo \"\$p\"; exit 1; }; done"
check_not "image: the office list names no excluded or KDE package (cups-browsed, libreoffice-kf6, libreoffice-qt6)" \
	grep -qxE 'cups-browsed|libreoffice-kf6|libreoffice-qt6|libreoffice-kf5' "$office_list"
# Release round: the signed Boswas APT source (boswas-os), direct Wine denied
# (boswas-compat), the EDR requirement (boswas-cli), and the release and SBOM
# tools (build/scripts, tested with a throwaway key and apt itself).
rx="$(mktemp -d)" rc="$(mktemp -d)"
for p in boswas-os boswas-compat boswas-cli; do dpkg-deb -x "$debs/${p}_${BOSWAS_VERSION_ID}_all.deb" "$rx"; done
dpkg-deb -e "$debs/boswas-os_${BOSWAS_VERSION_ID}_all.deb" "$rc/os"
dpkg-deb -e "$debs/boswas-compat_${BOSWAS_VERSION_ID}_all.deb" "$rc/compat"
dpkg-deb -e "$debs/boswas-cli_${BOSWAS_VERSION_ID}_all.deb" "$rc/cli"
check "release: boswas-os writes the Boswas APT source (0755 tool, confined oneshot unit enabled at installation)" \
	bash -c "test -x '$rx/usr/lib/boswas/apt/boswas-apt-sources' &&
		grep -qx 'ReadWritePaths=/etc/apt/sources.list.d /etc/apt/preferences.d' '$rx/usr/lib/systemd/system/boswas-apt-sources.service' &&
		grep -q \"deb-systemd-helper enable 'boswas-apt-sources.service'\" '$rc/os/postinst'"
if [ -f "$BOSWAS_REPO_ROOT/config/apt/boswas-archive-keyring.pgp" ]; then
	check "release: the Boswas archive keyring is shipped (public key, 0644)" \
		bash -c "cmp -s '$BOSWAS_REPO_ROOT/config/apt/boswas-archive-keyring.pgp' '$rx/usr/share/keyrings/boswas-archive-keyring.pgp'"
else
	check_not "release: no Boswas archive keyring before the key ceremony (no Boswas source on devices)" \
		test -e "$rx/usr/share/keyrings/boswas-archive-keyring.pgp"
fi
check "direct Wine: profile outside /etc/apparmor.d, root helper (0755) and unit; prerm unloads the profile" \
	bash -c "test -s '$rx/usr/share/boswas/compat/apparmor/boswas-wine-direct' && ! test -e '$rx/etc/apparmor.d/boswas-wine-direct' &&
		test -x '$rx/usr/lib/boswas/compat/boswas-wine-policy' &&
		grep -qx 'CapabilityBoundingSet=CAP_MAC_ADMIN' '$rx/usr/lib/systemd/system/boswas-wine-policy.service' &&
		grep -q 'apparmor_parser --remove' '$rc/compat/prerm'"
# Security review, round 8: logins, cron and at wait for the policy unit; the sandbox profile attaches only at
# the runner's in-sandbox path (nothing is installed there).
check "direct Wine: logins, cron and at want the policy unit and start after it (drop-ins); runner not at its sandbox path" \
	bash -c "for u in systemd-user-sessions cron atd; do
			grep -qx 'Wants=boswas-wine-policy.service' '$rx/usr/lib/systemd/system/'\$u'.service.d/boswas-wine-policy.conf' &&
			grep -qx 'After=boswas-wine-policy.service' '$rx/usr/lib/systemd/system/'\$u'.service.d/boswas-wine-policy.conf' || exit 1
		done
		! test -e '$rx/run/boswas-winapp' &&
		grep -q '^profile boswas-winapp /run/boswas-winapp/winapp-exec ' '$rx/etc/apparmor.d/boswas-winapp'"
if command -v apparmor_parser >/dev/null 2>&1 && [ -e /usr/share/apparmor-features/features ]; then
	if out="$(apparmor_parser -Q -K -T --base /etc/apparmor.d --features-file /usr/share/apparmor-features/features \
		"$rx/usr/share/boswas/compat/apparmor/boswas-wine-direct" 2>&1)"; then
		pass "direct Wine: the AppArmor profile compiles (apparmor_parser, Debian 13 feature set)"
	else
		fail "direct Wine: the AppArmor profile does not compile: $out"
	fi
else
	skip "direct Wine: profile compile check (apparmor_parser not installed; rebuild the builder image)"
fi
check "EDR: /etc/boswas/edr.conf is a conffile and requires nothing by default" \
	bash -c "grep -qx /etc/boswas/edr.conf '$rc/cli/conffiles' && grep -qx 'REQUIRED_EDR=\"\"' '$rx/etc/boswas/edr.conf'"
rm -rf "$rx" "$rc"
# Device encryption (TPM unlock of the system disk, recovery keys and their escrow): the root-only helper
# entry and its units (boswas-sysops), the installer's step, the initramfs script (boswas-security), the
# Control Center page and notices, the clevis stack in the image.
check "device encryption: sysops' root entry (0755) and units, the policy file, the installer step" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/libexec/boswas/disk-encryption$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/lib/systemd/system/boswas-disk-encryption\.service$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/lib/systemd/system/boswas-recovery-key-rotate\.service$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./etc/boswas/disk-encryption\.conf$' <\"\$1\" &&
		grep -qE '^-rwxr-xr-x root/root .* \./usr/lib/boswas/installer/disk-protect$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/share/boswas/installer/disk-encryption\.templates$' <\"\$1\"" \
	_ "$listing_file"
check "device encryption: the initramfs unlocks with the TPM before cryptroot (boswas-security, 0755)" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/share/initramfs-tools/scripts/local-top/boswas-tpm-unlock$' <\"\$1\"" \
	_ "$listing_file"
check "device encryption: Control Center's page entry and the sign-in notices (autostart)" \
	bash -c "grep -qE '^-rw-r--r-- root/root .* \./usr/share/applications/com\.boswas\.DeviceEncryption\.desktop$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./etc/xdg/autostart/com\.boswas\.SecurityNotices\.desktop$' <\"\$1\"" \
	_ "$listing_file"
dex="$(mktemp -d)" dctl="$(mktemp -d)"
dpkg-deb -x "$sysops_deb" "$dex" 2>/dev/null
dpkg-deb -e "$sysops_deb" "$dctl" 2>/dev/null
check "device encryption: the policy is a conffile; the first-boot unit is enabled, nothing is started on install" \
	bash -c "grep -qx /etc/boswas/disk-encryption.conf '$dctl/conffiles' &&
		grep -q 'boswas-disk-encryption.service' '$dctl/postinst' &&
		! grep -qE \"deb-systemd-invoke (start|restart) .*boswas-(disk-encryption|recovery-key-rotate)\" '$dctl/postinst'"
check "device encryption: PCR 7, the TPM protector on and the installer passphrase removed by default" \
	bash -c "grep -qx 'TPM_PCRS=\"7\"' '$dex/etc/boswas/disk-encryption.conf' &&
		grep -qx 'TPM_PROTECTOR=\"auto\"' '$dex/etc/boswas/disk-encryption.conf' &&
		grep -qx 'INSTALLER_PASSPHRASE=\"remove\"' '$dex/etc/boswas/disk-encryption.conf'"
check "device encryption: sysops recommends clevis-luks, clevis-tpm2 and cryptsetup-bin" \
	bash -c "r=\$(dpkg-deb -f '$sysops_deb' Recommends); for p in clevis-luks clevis-tpm2 cryptsetup-bin; do
		grep -qE \"(^|[ ,])\$p([ ,(]|\$)\" <<<\"\$r\" || exit 1; done"
check "device encryption: boswas-security recommends clevis-initramfs; its initramfs is rebuilt on install" \
	bash -c "c=\$(mktemp -d) && dpkg-deb -e '$debs/boswas-security_${BOSWAS_VERSION_ID}_all.deb' \"\$c\" &&
		dpkg-deb -f '$debs/boswas-security_${BOSWAS_VERSION_ID}_all.deb' Recommends | grep -q clevis-initramfs &&
		grep -q update-initramfs \"\$c/triggers\"; rc=\$?; rm -rf \"\$c\"; exit \$rc"
check_not "device encryption: no unit or script ever names a recovery key or passes a key on a command line" \
	grep -rqE -- '--key-file=[^-]|recovery_key=|RECOVERY_KEY=' "$dex/usr/lib/systemd/system" "$dex/usr/libexec/boswas/disk-encryption"
check "device encryption: the image installs the clevis stack (boswas-disk.list.chroot)" \
	bash -c "for p in clevis clevis-luks clevis-tpm2 clevis-initramfs tpm2-tools cryptsetup-initramfs; do
		grep -qx \"\$p\" '$BOSWAS_REPO_ROOT/config/live-build/config/package-lists/boswas-disk.list.chroot' || exit 1; done"
# Boswas Update's pause ends by itself: boswas-sysops' entry for the unit, the service and the timer.
check "update pause: sysops' root entry (0755), the service and the timer that end a pause on its day" \
	bash -c "grep -qE '^-rwxr-xr-x root/root .* \./usr/libexec/boswas/update-resume$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/lib/systemd/system/boswas-update-resume\.service$' <\"\$1\" &&
		grep -qE '^-rw-r--r-- root/root .* \./usr/lib/systemd/system/boswas-update-resume\.timer$' <\"\$1\"" \
	_ "$listing_file"
check "update pause: the timer is enabled and started on install (daily, persistent); no service is started; the service runs before APT's" \
	bash -c "grep -q 'boswas-update-resume.timer' '$dctl/postinst' &&
		grep -q 'boswas-update-resume.service' '$dctl/postinst' &&
		grep -qE \"deb-systemd-invoke .*boswas-update-resume\\.timer\" '$dctl/postinst' &&
		! grep -qE \"deb-systemd-invoke .*boswas-(disk-encryption|recovery-key-rotate|update-resume)\\.service\" '$dctl/postinst' &&
		grep -qx 'OnCalendar=daily' '$dex/usr/lib/systemd/system/boswas-update-resume.timer' &&
		grep -qx 'Persistent=true' '$dex/usr/lib/systemd/system/boswas-update-resume.timer' &&
		grep -qx 'WantedBy=multi-user.target' '$dex/usr/lib/systemd/system/boswas-update-resume.service' &&
		grep -qx 'Before=apt-daily.service apt-daily-upgrade.service' '$dex/usr/lib/systemd/system/boswas-update-resume.service' &&
		grep -qx 'ExecStart=/usr/libexec/boswas/update-resume' '$dex/usr/lib/systemd/system/boswas-update-resume.service'"
check "update pause: both operations are polkit actions for an administrator; an AI agent has one for resuming only" \
	bash -c "grep -q 'com.boswas.sysops.update-pause' '$dex/usr/share/polkit-1/actions/com.boswas.sysops.policy' &&
		grep -q 'com.boswas.sysops.update-resume' '$dex/usr/share/polkit-1/actions/com.boswas.sysops.policy' &&
		grep -q 'com.boswas.agent.sysops.update-resume' '$dex/usr/share/polkit-1/actions/com.boswas.agent.policy' &&
		! grep -q 'com.boswas.agent.sysops.update-pause' '$dex/usr/share/polkit-1/actions/com.boswas.agent.policy'"
rm -rf "$dex" "$dctl"
rm -f "$listing_file"

for suite in build/scripts packages/boswas-os; do
	out="$(cd "$BOSWAS_REPO_ROOT/$suite" && python3 -B -m unittest discover -s tests 2>&1)"
	count="$(grep -oE '^Ran [0-9]+' <<<"$out" | grep -oE '[0-9]+')"
	skipped="$(grep -oE 'skipped=[0-9]+' <<<"$out" | grep -oE '[0-9]+' || true)"
	if grep -qE '^OK' <<<"$out"; then
		pass "$suite unit tests (${count:-?} tests${skipped:+, $skipped skipped}; release signing with $(command -v sqv >/dev/null && echo sqv || echo gpgv))"
	else
		fail "$suite unit tests: $(grep -E '^(FAIL|ERROR):' <<<"$out" | head -5 | tr '\n' ';')"
	fi
done

# CLI unit tests (also run during the package build; repeated for a direct report)
if out="$(cd "$BOSWAS_REPO_ROOT/packages/boswas-cli" && python3 -B -m unittest discover -s tests 2>&1)"; then
	pass "boswas CLI unit tests ($(grep -oE '^Ran [0-9]+' <<<"$out" | grep -oE '[0-9]+') tests)"
else
	fail "boswas CLI unit tests"
fi

finish
