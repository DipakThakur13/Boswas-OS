"""The files of boswas-identity: the PAM profile, realmd's settings, the password-change service, the packaging.

What matters for security is checked here: home folders are created for
their owner only (0700), realmd never installs software by itself, the
password-change service can only change a password at the domain (no
authentication, account or session lines, no local fallback), and every
file is installed with an explicit mode and the profile is added and
removed by its maintainer scripts.

Run: python3 -B -m unittest discover -s tests -v
"""

from __future__ import annotations

import configparser
import re
import unicodedata
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
DATA = PACKAGE / "data"
DEBIAN = PACKAGE / "debian"


def profile(path: Path) -> dict[str, str]:
    """A pam-auth-update profile: "Field: value" lines; indented lines continue the field before them."""
    fields: dict[str, str] = {}
    key = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line[:1] in (" ", "\t") and key:
            fields[key] = (fields[key] + "\n" + line.strip()).strip()
        elif ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            fields[key] = value.strip()
    return fields


class PamProfileTest(unittest.TestCase):
    def setUp(self):
        self.fields = profile(DATA / "boswas-mkhomedir")

    def test_home_folders_are_for_their_owner_only(self):
        self.assertEqual(self.fields["Default"], "yes")
        self.assertEqual(self.fields["Session-Type"], "Additional")
        self.assertEqual(self.fields["Session-Interactive-Only"], "yes")
        modules = [line.split() for line in self.fields["Session"].splitlines()]
        # Never a folder outside /home (nobody's /nonexistent, a service's home): the check skips mkhomedir.
        self.assertEqual(modules, [["[success=1", "default=ignore]", "pam_succeed_if.so", "quiet", "home", "!~",
                                    "/home/*"],
                                   ["optional", "pam_mkhomedir.so", "umask=0077"]])
        umask = int(modules[1][2].split("=")[1], 8)
        self.assertEqual(0o777 & ~umask, 0o700, "a new home folder is 0700")

    def test_nothing_but_the_session_is_touched(self):
        for field in self.fields:
            self.assertFalse(field.startswith(("Auth", "Account", "Password")), field)
        self.assertTrue(self.fields["Name"])

    def test_maintainer_scripts_add_and_remove_the_profile(self):
        postinst = (DEBIAN / "postinst").read_text(encoding="utf-8")
        prerm = (DEBIAN / "prerm").read_text(encoding="utf-8")
        self.assertRegex(postinst, r'if \[ "\$1" = "configure" \]; then\n(\t#.*\n)*\tpam-auth-update --package\n')
        self.assertIn('if [ "$1" = "remove" ]; then\n\tpam-auth-update --package --remove boswas-mkhomedir\n', prerm)
        for script in (postinst, prerm):
            self.assertTrue(script.startswith("#!/bin/sh\nset -e\n"))
            self.assertIn("#DEBHELPER#", script)


class RealmdSettingsTest(unittest.TestCase):
    def test_realmd_installs_nothing_and_uses_sssd(self):
        config = configparser.ConfigParser(interpolation=None)
        config.read(DATA / "realmd.conf", encoding="utf-8")
        self.assertEqual(config["service"]["automatic-install"], "no")
        self.assertEqual(config["active-directory"]["default-client"], "sssd")
        self.assertEqual(config["active-directory"]["os-name"], "Boswas OS")
        # /home/user@domain: never the folder of a local account; the login screen lists these folders.
        self.assertEqual(config["users"]["default-home"], "/home/%U@%D")
        self.assertEqual(set(config.sections()), {"service", "active-directory", "users"})


class PasswordServiceTest(unittest.TestCase):
    def test_only_a_domain_password_can_be_changed(self):
        lines = [line.split() for line in (DATA / "boswas-password.pam").read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertEqual(lines, [["password", "sufficient", "pam_sss.so"], ["password", "required", "pam_deny.so"]])
        text = (DATA / "boswas-password.pam").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#%PAM-1.0\n"))
        self.assertNotIn("@include", text, "no other stack (pam_unix needs root to change a local password)")


class PackagingTest(unittest.TestCase):
    def test_every_file_is_installed_with_its_mode(self):
        rules = (DEBIAN / "rules").read_text(encoding="utf-8")
        installs = re.findall(r"install -D -m (0\d{3}) (\S+) \$\(PKG\)(\S+)", rules)
        self.assertEqual(sorted(installs), sorted([
            ("0644", "data/boswas-mkhomedir", "/usr/share/pam-configs/boswas-mkhomedir"),
            ("0644", "data/realmd.conf", "/etc/realmd.conf"),
            ("0644", "data/boswas-password.pam", "/etc/pam.d/boswas-password"),
        ]))
        self.assertEqual({p.name for p in DATA.iterdir()}, {Path(i[1]).name for i in installs})

    def test_dependencies(self):
        control = (DEBIAN / "control").read_text(encoding="utf-8")
        depends = re.search(r"^Depends: (.*?)\n(?=\S)", control, re.MULTILINE | re.DOTALL).group(1)
        names = {re.split(r"[ (]", d.strip())[0] for d in depends.split(",") if d.strip()}
        for name in ("realmd", "sssd", "sssd-tools", "libnss-sss", "libpam-sss", "adcli", "krb5-user",
                     "libpam-modules", "libpam-runtime", "boswas-sysops"):
            self.assertIn(name, names)
        self.assertNotIn("packagekit", control, "PackageKit is excluded from the image")
        self.assertNotIn("winbind", names, "SSSD is the only client")

    def test_text_files(self):
        for path in [*DATA.iterdir(), *DEBIAN.glob("*"), Path(__file__)]:
            if path.is_dir():
                continue
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw, path.name)
            self.assertTrue(raw.endswith(b"\n"), path.name)
            for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
                for char in line:
                    if char == "\t":
                        continue
                    self.assertNotIn(unicodedata.category(char), ("Cc", "Cf", "Co", "Cs"), f"{path.name}:{number}")


if __name__ == "__main__":
    unittest.main()
