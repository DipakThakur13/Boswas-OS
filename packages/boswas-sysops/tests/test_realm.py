"""Work and school accounts: realm-discover, realm-status, realm-join, realm-leave and realm-permit.

realm, systemctl, sssctl and dpkg-query are stand-ins (FakeRunner); the
output they give is realm 0.17's format. What is checked: validation of
every argument, the exact argument lists, that the administrator's password
reaches only `realm join` and only through its standard input (never an
argument, a message, a result or the audit log), the files Boswas adds for
a joined domain and removes when it leaves (and only its own), who may sign
in, and the status report.
"""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sysops_fixtures import Harness  # noqa: E402

from boswas_sysops import cli, realm, runner  # noqa: E402
from boswas_sysops.context import stdin_secret  # noqa: E402
from boswas_sysops.protocol import SysopsError  # noqa: E402
from boswas_sysops.runner import Completed  # noqa: E402

REALM = runner.EXECUTABLES["realm"]
PASSWORD = b"Tr0ub4dor&3 secret"

DISCOVER_AD = """boswas.test
  type: kerberos
  realm-name: BOSWAS.TEST
  domain-name: boswas.test
  configured: no
  server-software: active-directory
  client-software: sssd
  required-package: sssd-tools
  required-package: sssd
  required-package: libnss-sss
  required-package: libpam-sss
  required-package: adcli
  required-package: samba-common-bin
"""
DISCOVER_IPA = """ipa.example.org
  type: kerberos
  realm-name: IPA.EXAMPLE.ORG
  domain-name: ipa.example.org
  configured: no
  server-software: ipa
  client-software: sssd
  required-package: freeipa-client
  required-package: sssd
"""
LIST_JOINED = """boswas.test
  type: kerberos
  realm-name: BOSWAS.TEST
  domain-name: boswas.test
  configured: kerberos-member
  server-software: active-directory
  client-software: sssd
  required-package: sssd-tools
  required-package: sssd
  login-formats: %U@boswas.test
  login-policy: allow-realm-logins
"""
LIST_PERMITTED = LIST_JOINED.replace("login-policy: allow-realm-logins",
                                     "login-policy: allow-permitted-logins\n"
                                     "  permitted-logins: alice@boswas.test, bob@boswas.test\n"
                                     "  permitted-groups: old team@boswas.test")
INSTALLED = "".join(f"{p}\tinstalled\n" for p in ("sssd-tools", "sssd", "libnss-sss", "libpam-sss", "adcli",
                                                    "samba-common-bin"))


def is_realm(*words):
    return lambda command: command[0] == REALM and command[1:1 + len(words)] == list(words)


class RealmCase(unittest.TestCase):
    def setUp(self):
        self.h = Harness(cancellable=False)
        self.addCleanup(self.h.close)
        self.h.write(REALM, "#!/bin/sh\n", 0o755)
        self.h.write(runner.EXECUTABLES["sssctl"], "#!/bin/sh\n", 0o755)
        os.makedirs(self.h.path("/etc/firefox-esr"))
        os.makedirs(self.h.path("/etc/sssd/conf.d"))
        self.joined = False
        self.list_text = LIST_JOINED
        self.h.runner.on(is_realm("list"), lambda _c: Completed(0, self.list_text if self.joined else "", ""))
        self.h.ctx.secret = lambda: PASSWORD + b"\n"

    def on_discover(self, text=DISCOVER_AD, code=0):
        self.h.runner.on(is_realm("discover"), Completed(code, text, "" if code == 0 else "realm: No such realm found"))

    def on_installed(self, text=INSTALLED):
        self.h.runner.on(("/usr/bin/dpkg-query", "-W"), Completed(0, text, ""))

    def realm_calls(self, word):
        return [c for c in self.h.runner.commands("run") if c[0] == REALM and c[1] == word]

    def everything_emitted(self) -> str:
        return self.h.buffer.getvalue()


class ValidationTest(unittest.TestCase):
    def test_domains(self):
        self.assertEqual(realm.domain_name(" Corp.Example.COM "), "corp.example.com")
        for bad in ("", "localhost", "corp", "-corp.example.com", "corp..example.com", "corp.example.com.",
                    "corp_example.com", "corp example.com", "a" * 64 + ".com", "x" * 250 + ".example.com",
                    "--option.com", "corp.example.com;reboot", None, 42):
            with self.assertRaises(SysopsError, msg=repr(bad)) as raised:
                realm.domain_name(bad)
            self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")

    def test_join_arguments(self):
        self.assertEqual(realm.join_arguments(["corp.example.com", "admin"]), ("corp.example.com", "admin", None, None))
        self.assertEqual(realm.join_arguments(["corp.example.com", "admin@corp.example.com",
                                               "--computer-ou=OU=Laptops,OU=Boswas,DC=corp,DC=example,DC=com",
                                               "--computer-name=lap-0042"]),
                         ("corp.example.com", "admin@corp.example.com", "OU=Laptops,OU=Boswas,DC=corp,DC=example,DC=com",
                          "LAP-0042"))
        for bad in (["corp.example.com"], ["corp.example.com", "-U"], ["corp.example.com", "ad min"],
                    ["corp.example.com", "admin", "--computer-name=much-too-long-name"],
                    ["corp.example.com", "admin", "--computer-name=12345"],
                    ["corp.example.com", "admin", "--computer-ou=Laptops"],
                    ["corp.example.com", "admin", "--computer-ou=OU=a\\,b,DC=x"],
                    ["corp.example.com", "admin", "--computer-ou=OU=x,DC=y", "--computer-ou=OU=z,DC=y"],
                    ["corp.example.com", "admin", "--password=x"], ["corp.example.com", "admin", "extra"]):
            with self.assertRaises(SysopsError, msg=repr(bad)) as raised:
                realm.join_arguments(bad)
            self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")

    def test_permit_arguments(self):
        self.assertEqual(realm.permit_arguments(["boswas.test", "all"]), ("boswas.test", "all", [], []))
        self.assertEqual(realm.permit_arguments(["boswas.test", "listed", "user:alice", "group:Domain Users",
                                                 "user:ALICE@boswas.test"]),
                         ("boswas.test", "listed", ["alice"], ["Domain Users"]), "a name listed twice counts once")
        for bad in (["boswas.test"], ["boswas.test", "some"], ["boswas.test", "all", "user:x"],
                    ["boswas.test", "listed"], ["boswas.test", "listed", "alice"],
                    ["boswas.test", "listed", "user:al ice"], ["boswas.test", "listed", "group: lead"],
                    ["boswas.test", "listed", "group:a,b"], ["boswas.test", "listed", *["user:u"] * 1, "user:-x"],
                    ["boswas.test", "listed", *[f"user:u{i}" for i in range(51)]]):
            with self.assertRaises(SysopsError, msg=repr(bad)):
                realm.permit_arguments(bad)

    def test_realm_output(self):
        realms = realm.parse_realms(LIST_PERMITTED + "\nother.test\n  type: kerberos\n  configured: no\n")
        self.assertEqual(len(realms), 2)
        facts = realm.realm_facts(realms[0])
        self.assertEqual(facts["domain"], "boswas.test")
        self.assertEqual(facts["realm"], "BOSWAS.TEST")
        self.assertTrue(facts["configured"])
        self.assertEqual(facts["login_policy"], "listed")
        self.assertEqual(facts["permitted_logins"], ["alice@boswas.test", "bob@boswas.test"])
        self.assertEqual(facts["permitted_groups"], ["old team@boswas.test"])
        self.assertEqual(facts["required_packages"], ["sssd-tools", "sssd"])
        self.assertFalse(realm.realm_facts(realms[1])["configured"])
        self.assertEqual(realm.parse_realms(""), [])
        self.assertEqual(realm.parse_realms("  stray: line\n"), [])

    def test_failures_are_explained(self):
        cases = {
            "realm: Couldn't join realm: Preauthentication failed": "credentials",
            "kinit: Clock skew too great while getting initial credentials": "clock",
            "! Insufficient permissions to join the domain": "permission",
            "realm: No such realm found": "unreachable",
            "adcli: couldn't connect to boswas.test domain: Couldn't resolve host": "unreachable",
            "something nobody expected": "other",
        }
        for output, reason in cases.items():
            self.assertEqual(realm._reason(output)[1], reason, output)
        self.assertEqual(realm._detail("a\nPassword: x secret y", secret=b"secret"), "a\nPassword: x ******** y")


class DiscoverTest(RealmCase):
    def test_a_domain_is_described_with_what_is_missing(self):
        self.on_discover()
        self.on_installed("sssd\tinstalled\nadcli\tinstalled\nsssd-tools\tinstalled\nlibnss-sss\tnot-installed\n"
                          "libpam-sss\tinstalled\n")
        message, data = realm.discover(self.h.ctx, ["BOSWAS.test"])
        self.assertEqual(self.realm_calls("discover"), [[REALM, "discover", "--verbose", "boswas.test"]])
        self.assertEqual(data["server_software"], "active-directory")
        self.assertEqual(data["realm"], "BOSWAS.TEST")
        self.assertTrue(data["reachable"] and data["supported"])
        # realmd lists samba-common-bin, which an adcli join never uses (checked against Samba AD): not asked for.
        self.assertEqual(data["missing_packages"], ["libnss-sss"])
        self.assertIn("libnss-sss", message)

    def test_unknown_domains_and_other_kinds(self):
        self.on_discover("", 1)
        with self.assertRaises(SysopsError) as raised:
            realm.discover(self.h.ctx, ["nowhere.test"])
        self.assertEqual(raised.exception.code, "NETWORK")
        h = RealmCase("run")
        h.setUp()
        h.on_discover("plain.test\n  type: kerberos\n  realm-name: PLAIN.TEST\n  domain-name: plain.test\n"
                      "  configured: no\n")
        message, data = realm.discover(h.h.ctx, ["plain.test"])
        self.assertFalse(data["supported"])
        self.assertIn("not an Active Directory or FreeIPA domain", message)
        h.doCleanups()

    def test_without_realmd(self):
        os.unlink(self.h.path(REALM))
        with self.assertRaises(SysopsError) as raised:
            realm.discover(self.h.ctx, ["boswas.test"])
        self.assertEqual(raised.exception.code, "UNSUPPORTED")


class JoinTest(RealmCase):
    def setUp(self):
        super().setUp()
        self.on_discover()
        self.on_installed()

        def join(command):
            self.joined = True
            return Completed(0, "", " * Resolving: _ldap._tcp.boswas.test\n * Successfully enrolled machine in realm\n")
        self.h.runner.on(is_realm("join"), join)

    def test_join_passes_the_password_only_on_standard_input(self):
        message, data = realm.join(self.h.ctx, ["boswas.test", "Administrator",
                                                "--computer-ou=OU=Laptops,DC=boswas,DC=test", "--computer-name=lap1"])
        self.assertEqual(self.realm_calls("join"), [[REALM, "join", "--verbose", "--client-software=sssd",
                                                     "--user=Administrator", "--membership-software=adcli",
                                                     "--computer-name=LAP1",
                                                     "--computer-ou=OU=Laptops,DC=boswas,DC=test", "boswas.test"]])
        self.assertEqual(self.h.runner.secrets, [(self.realm_calls("join")[0], PASSWORD)])
        for command in self.h.runner.commands():
            self.assertFalse(any(PASSWORD.decode() in arg or "Tr0ub4dor" in arg for arg in command), command)
        self.assertNotIn("Tr0ub4dor", self.everything_emitted() + json.dumps(data) + message)
        self.assertIn("joined boswas.test", message)
        self.assertEqual(data["warnings"], [])
        self.assertIn([runner.EXECUTABLES["systemctl"], "restart", "sssd.service"], self.h.runner.commands())

    def test_join_adds_what_boswas_sets_for_a_domain(self):
        realm.join(self.h.ctx, ["boswas.test", "admin"])
        dropin = self.h.path("/etc/sssd/conf.d/50-boswas-boswas.test.conf")
        self.assertEqual(stat.S_IMODE(os.stat(dropin).st_mode), 0o600, "sssd refuses a snippet others can read")
        text = Path(dropin).read_text()
        self.assertIn("[domain/boswas.test]\ncache_credentials = True\n", text)
        self.assertIn("offline_failed_login_attempts = 5\n", text)
        # Security review, round 8 (identity findings 6 and 7): the home folder is never the directory's choice,
        # and cached credentials end 30 days after the last sign-in with the domain answering.
        self.assertIn("\noverride_homedir = /home/%u@%d\n", text)
        self.assertLess(text.index("override_homedir"), text.index("[pam]"), "in the domain's section")
        self.assertIn("\noffline_credentials_expiration = 30\n", text)
        # Without this SSSD's Group Policy check refuses the login and lock screens (found with a real Samba AD).
        self.assertIn("ad_gpo_map_interactive = +greetd, +boswas-lock\n", text)
        self.assertIn("[sssd]\nservices = nss, pam, ifp\n", text)
        ipa = realm.sssd_dropin("ipa.example.org", "ipa")
        self.assertNotIn("ad_gpo", ipa)
        self.assertNotIn("[sssd]", ipa, "FreeIPA's own sssd.conf keeps its services")
        prefs = Path(self.h.path(realm.FIREFOX_PREFS)).read_text()
        # Security review, round 8 (identity finding 5): https sites of the domain only, never plain http.
        self.assertIn('pref("network.negotiate-auth.trusted-uris", "https://boswas.test");', prefs)
        self.assertNotIn('".boswas.test"', prefs)
        self.assertNotIn("delegation-uris", prefs)
        facts = Path(self.h.path(realm.DOMAIN_FILE)).read_text()
        self.assertIn('DOMAIN="boswas.test"\nREALM="BOSWAS.TEST"\nSERVER_SOFTWARE="active-directory"\n', facts)
        self.assertEqual(stat.S_IMODE(os.stat(self.h.path(realm.DOMAIN_FILE)).st_mode), 0o644)

    def test_ipa_domains_use_freeipas_client(self):
        h = RealmCase("run")
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.on_discover(DISCOVER_IPA)
        h.on_installed("freeipa-client\tinstalled\nsssd\tinstalled\n")
        h.h.runner.on(is_realm("join"), lambda _c: (setattr(h, "joined", True), Completed(0, "", ""))[1])
        h.list_text = LIST_JOINED.replace("boswas.test", "ipa.example.org").replace("BOSWAS.TEST", "IPA.EXAMPLE.ORG") \
            .replace("active-directory", "ipa")
        realm.join(h.h.ctx, ["ipa.example.org", "admin"])
        self.assertEqual(h.realm_calls("join")[0], [REALM, "join", "--verbose", "--client-software=sssd",
                                                    "--user=admin", "--server-software=ipa", "ipa.example.org"])
        with self.assertRaises(SysopsError):
            h.joined = False
            realm.join(h.h.ctx, ["ipa.example.org", "admin", "--computer-name=lap1"])

    def test_refusals_before_anything_changes(self):
        self.h.ctx.secret = lambda: None
        with self.assertRaises(SysopsError) as raised:
            realm.join(self.h.ctx, ["boswas.test", "admin"])
        self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")
        self.h.ctx.secret = lambda: b"\n"
        with self.assertRaises(SysopsError):
            realm.join(self.h.ctx, ["boswas.test", "admin"])
        self.h.ctx.secret = lambda: PASSWORD
        self.joined = True
        with self.assertRaises(SysopsError) as raised:
            realm.join(self.h.ctx, ["boswas.test", "admin"])
        self.assertEqual(raised.exception.code, "NOT_ALLOWED")
        self.assertEqual(self.realm_calls("join"), [])

    def test_missing_software_is_named(self):
        h = RealmCase("run")
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.on_discover()
        h.on_installed("sssd\tinstalled\n")
        with self.assertRaises(SysopsError) as raised:
            realm.join(h.h.ctx, ["boswas.test", "admin"])
        self.assertEqual(raised.exception.code, "UNSUPPORTED")
        self.assertEqual(raised.exception.data["missing_packages"],
                         ["sssd-tools", "libnss-sss", "libpam-sss", "adcli"])
        self.assertEqual(h.realm_calls("join"), [])

    def test_a_wrong_password_is_said_in_plain_words_and_never_echoed(self):
        h = RealmCase("run")
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.on_discover()
        h.on_installed()
        h.h.runner.on(is_realm("join"), Completed(1, "", f"Password for admin: {PASSWORD.decode()}\n"
                                                         "realm: Couldn't authenticate as admin: Preauthentication "
                                                         "failed\n"))
        with self.assertRaises(SysopsError) as raised:
            realm.join(h.h.ctx, ["boswas.test", "admin"])
        self.assertEqual(raised.exception.data["reason"], "credentials")
        self.assertEqual(raised.exception.message, "The user name or the password is not correct.")
        self.assertNotIn("Tr0ub4dor", json.dumps(raised.exception.data))
        self.assertFalse(os.path.exists(h.h.path(realm.DOMAIN_FILE)), "nothing is written after a failed join")

    def test_through_the_command_line_nothing_secret_is_logged(self):
        code = cli.main(["realm-join", "boswas.test", "admin"], ctx=self.h.ctx, euid=0,
                        environ={"PKEXEC_UID": "1000"}, stdin=False)
        self.assertEqual(code, 0)
        log = Path(self.h.path("/var/log/boswas/sysops.log")).read_text()
        self.assertIn('op=realm-join args=["boswas.test", "admin"] code=OK', log)
        self.assertNotIn("Tr0ub4dor", log + self.everything_emitted())


class DiscoveredNameTest(RealmCase):
    """Security review, round 8 (identity finding 4): the name a domain controller gives, or realmd lists, is
    validated, and the domain joined is the one that was typed. The reviewer's two proofs, turned around."""

    def setUp(self):
        super().setUp()
        self.on_installed()

    def refused_join(self, answer: str) -> SysopsError:
        self.h.runner.on(is_realm("join"), Completed(1, "", "realm: failed"))
        self.on_discover(DISCOVER_AD.replace("domain-name: boswas.test", f"domain-name: {answer}"))
        with self.assertRaises(SysopsError) as raised:
            realm.join(self.h.ctx, ["boswas.test", "admin"])
        self.assertEqual(self.realm_calls("join"), [], "realm join never runs")
        for path in (realm.sssd_dropin_path("boswas.test"), realm.FIREFOX_PREFS, realm.DOMAIN_FILE):
            self.assertFalse(os.path.exists(self.h.path(path)), path)
        return raised.exception

    def test_a_discovered_name_never_reaches_realm_joins_arguments(self):
        refused = self.refused_join("--install=/tmp/x")
        self.assertEqual(refused.code, "NOT_ALLOWED")
        self.assertEqual((refused.data["reason"], refused.data["answered_as"]), ("other-name", ""))
        self.assertNotIn("--install", refused.message + json.dumps(refused.data))

    def test_the_discovered_domain_must_be_the_typed_one(self):
        refused = self.refused_join("attacker.example")
        self.assertEqual(refused.data["answered_as"], "attacker.example")
        self.assertIn("Nothing was changed", refused.message)
        self.on_discover(DISCOVER_AD.replace("domain-name: boswas.test", "domain-name: attacker.example"))
        message, data = realm.discover(self.h.ctx, ["boswas.test"])
        self.assertFalse(data["supported"])
        self.assertEqual(data["answered_as"], "attacker.example")
        self.assertIn("answered as the domain attacker.example", message)
        self.assertNotIn("realm", data, "nothing else of the answer is passed on")

    def test_the_join_uses_the_typed_and_validated_name(self):
        self.on_discover(DISCOVER_AD.replace("domain-name: boswas.test", "domain-name: BOSWAS.Test"))

        def join(command):
            self.joined = True
            return Completed(0, "", "")
        self.h.runner.on(is_realm("join"), join)
        realm.join(self.h.ctx, [" Boswas.TEST ", "admin"])
        self.assertEqual(self.realm_calls("join")[0][-1], "boswas.test")

    def test_names_realm_reports_are_validated(self):
        facts = realm.realm_facts(realm.parse_realms(
            '--x\n  domain-name: ../../etc\n  realm-name: EVIL" X=1\n  server-software: active directory;\n'
            '  configured: kerberos-member\n')[0])
        self.assertEqual((facts["domain"], facts["realm"], facts["server_software"]), ("", "", ""))
        # realm list: a configured realm without a valid name is not this device's domain.
        self.joined = True
        self.list_text = LIST_JOINED.replace("domain-name: boswas.test", "domain-name: -x.test")
        self.assertFalse(realm.status(self.h.ctx, [])[1]["joined"], "an invalid domain name is no domain")
        self.list_text = "--evil\n  domain-name: --evil\n  configured: kerberos-member\n"
        self.assertFalse(realm.status(self.h.ctx, [])[1]["joined"])

    def test_status_counts_an_answer_for_another_domain_as_no_answer(self):
        self.joined = True
        self.on_discover(DISCOVER_AD.replace("domain-name: boswas.test", "domain-name: attacker.example"))
        self.h.runner.on(("is-active", "sssd.service"), Completed(0, "active\n", ""))
        self.assertFalse(realm.status(self.h.ctx, [])[1]["reachable"])

    def test_listed_names_that_could_be_options_are_never_passed_on(self):
        self.joined = True
        self.list_text = LIST_JOINED.replace("login-policy: allow-realm-logins",
                                             "login-policy: allow-permitted-logins\n"
                                             "  permitted-logins: --all, bob@boswas.test")
        with self.assertRaises(SysopsError) as raised:
            realm.permit(self.h.ctx, ["boswas.test", "listed", "user:alice"])
        self.assertEqual(raised.exception.code, "FAILED")
        self.assertEqual(raised.exception.data["names"], ["--all"])
        self.assertEqual(self.realm_calls("permit"), [])


class OfflineSignInTest(RealmCase):
    """Security review, round 8 (identity finding 7): cached credentials no longer work offline forever."""

    def setUp(self):
        super().setUp()
        self.on_discover()
        self.on_installed()

        def join(command):
            self.joined = True
            return Completed(0, "", "")
        self.h.runner.on(is_realm("join"), join)

    def joined_with(self, conf: str | None) -> str:
        if conf is not None:
            self.h.write(realm.IDENTITY_CONF, conf)
        realm.join(self.h.ctx, ["boswas.test", "admin"])
        return Path(self.h.path(realm.sssd_dropin_path("boswas.test"))).read_text()

    def test_thirty_days_by_default(self):
        self.assertIn("\noffline_credentials_expiration = 30\n", self.joined_with(None))

    def test_the_administrator_chooses(self):
        text = self.joined_with('# a comment\nOFFLINE_SIGN_IN_DAYS="14"\n')
        self.assertIn("\noffline_credentials_expiration = 14\n", text)
        self.assertIn("for 14 days after they last signed in", text)

    def test_no_limit_like_windows_only_when_asked(self):
        self.assertIn("\noffline_credentials_expiration = 0\n", self.joined_with("OFFLINE_SIGN_IN_DAYS=0\n"))

    def test_an_invalid_value_is_the_default(self):
        for bad in ("OFFLINE_SIGN_IN_DAYS=-1\n", 'OFFLINE_SIGN_IN_DAYS="forever"\n', "OFFLINE_SIGN_IN_DAYS=99999\n"):
            with self.subTest(bad=bad):
                self.joined = False
                self.assertIn("\noffline_credentials_expiration = 30\n", self.joined_with(bad))
                self.assertIn("OFFLINE_SIGN_IN_DAYS must be", self.everything_emitted())
                os.unlink(self.h.path(realm.sssd_dropin_path("boswas.test")))
        with self.assertRaises(ValueError):
            realm.sssd_dropin("boswas.test", realm.AD, -1)


class LeaveTest(RealmCase):
    def test_leave_removes_only_what_boswas_wrote(self):
        self.joined = True
        realm._write_extras(self.h.ctx, realm.realm_facts(realm.parse_realms(LIST_JOINED)[0]))
        self.h.write("/etc/sssd/conf.d/60-site.conf", "[domain/boswas.test]\nad_server = dc1\n", 0o600)
        self.h.runner.on(is_realm("leave"), lambda _c: (setattr(self, "joined", False), Completed(0, "", ""))[1])
        message, data = realm.leave(self.h.ctx, ["boswas.test"])
        self.assertEqual(self.realm_calls("leave"), [[REALM, "leave", "--verbose", "boswas.test"]])
        self.assertEqual(sorted(data["removed"]), sorted([realm.sssd_dropin_path("boswas.test"), realm.FIREFOX_PREFS,
                                                          realm.DOMAIN_FILE]))
        self.assertTrue(os.path.exists(self.h.path("/etc/sssd/conf.d/60-site.conf")))
        self.assertIn("computer account stays", message)

    def test_a_firefox_file_someone_else_wrote_stays(self):
        self.joined = True
        self.h.write(realm.FIREFOX_PREFS, 'pref("network.negotiate-auth.trusted-uris", "https://corp");\n')
        self.h.runner.on(is_realm("leave"), Completed(0, "", ""))
        realm.leave(self.h.ctx, ["boswas.test"])
        self.assertTrue(os.path.exists(self.h.path(realm.FIREFOX_PREFS)))

    def test_leaving_a_domain_the_device_is_not_in(self):
        with self.assertRaises(SysopsError) as raised:
            realm.leave(self.h.ctx, ["boswas.test"])
        self.assertEqual(raised.exception.code, "NOT_FOUND")
        self.assertEqual(self.realm_calls("leave"), [])


class PermitTest(RealmCase):
    def setUp(self):
        super().setUp()
        self.joined = True

    def test_everyone_or_nobody(self):
        realm.permit(self.h.ctx, ["boswas.test", "all"])
        realm.permit(self.h.ctx, ["boswas.test", "none"])
        self.assertEqual(self.realm_calls("permit"), [[REALM, "permit", "--all", "--realm=boswas.test"]])
        self.assertEqual(self.realm_calls("deny"), [[REALM, "deny", "--all", "--realm=boswas.test"]])

    def test_a_list_replaces_the_previous_one(self):
        self.list_text = LIST_PERMITTED
        message, data = realm.permit(self.h.ctx, ["boswas.test", "listed", "user:alice", "user:carol",
                                                  "group:Boswas Users"])
        self.assertEqual(self.realm_calls("permit"), [
            [REALM, "permit", "--withdraw", "--realm=boswas.test", "bob@boswas.test"],
            [REALM, "permit", "--withdraw", "--groups", "--realm=boswas.test", "old team@boswas.test"],
            [REALM, "permit", "--realm=boswas.test", "alice@boswas.test", "carol@boswas.test"],
            [REALM, "permit", "--groups", "--realm=boswas.test", "Boswas Users"],
        ])
        self.assertIn("Only the listed", message)
        self.assertEqual(data["login_policy"], "listed")

    def test_a_failure_stops_and_says_so(self):
        self.h.runner.on(is_realm("permit"), Completed(1, "", "realm: Couldn't change permitted logins"))
        with self.assertRaises(SysopsError) as raised:
            realm.permit(self.h.ctx, ["boswas.test", "all"])
        self.assertIn("Couldn't change", raised.exception.data["detail"])


class StatusTest(RealmCase):
    def test_not_installed_and_not_joined(self):
        self.assertFalse(realm.status(self.h.ctx, [])[1]["joined"])
        os.unlink(self.h.path(REALM))
        message, data = realm.status(self.h.ctx, [])
        self.assertEqual(data, {"joined": False, "available": False})

    def test_joined_online(self):
        self.joined = True
        self.on_discover()
        self.h.runner.on(("is-active", "sssd.service"), Completed(0, "active\n", ""))
        self.h.runner.on(("domain-status", "--online"), Completed(0, "Online status: Online\n\n", ""))
        self.h.write("/var/lib/sss/db/cache_boswas.test.ldb", b"ldb")
        os.utime(self.h.path("/var/lib/sss/db/cache_boswas.test.ldb"), (1_790_000_000, 1_790_000_000))
        message, data = realm.status(self.h.ctx, [])
        self.assertTrue(data["joined"] and data["reachable"] and data["sssd_active"] and data["online"])
        self.assertEqual(data["cache_updated"], "2026-09-21T14:13:20Z")
        self.assertEqual(data["login_policy"], "all")
        self.assertIn("the domain answers", message)

    def test_joined_offline(self):
        self.joined = True
        self.on_discover("", 1)
        self.h.runner.on(("is-active", "sssd.service"), Completed(0, "active\n", ""))
        self.h.runner.on(("domain-status", "--online"), Completed(0, "Online status: Offline\n", ""))
        message, data = realm.status(self.h.ctx, [])
        self.assertFalse(data["reachable"])
        self.assertIs(data["online"], False)
        self.assertIn("can still sign in", message)


class SecretTest(unittest.TestCase):
    def test_only_realm_join_gets_a_secret(self):
        self.assertEqual(runner._stdin([REALM, "list"], None), {"stdin": runner.subprocess.DEVNULL})
        self.assertEqual(runner._stdin([REALM, "join", "x.test"], b"pw"), {"input": b"pw\n"})
        for command, secret in (([REALM, "list"], b"pw"), (["/usr/bin/apt-get", "join"], b"pw"),
                                ([REALM, "join"], b"two\nlines"), ([REALM, "join"], b""), ([REALM, "join"], "text")):
            with self.assertRaises(ValueError, msg=repr((command, secret))):
                runner._stdin(command, secret)

    def test_the_secret_is_read_from_standard_input(self):
        def secret_from(data: bytes, close: bool = True, timeout: float = 5.0):
            read_fd, write_fd = os.pipe()
            os.write(write_fd, data)
            if close:
                os.close(write_fd)
            with os.fdopen(read_fd, "rb", buffering=0) as stream:
                try:
                    return stdin_secret(stream, timeout=timeout)()
                finally:
                    if not close:
                        os.close(write_fd)

        self.assertEqual(secret_from(b"hunter2\nignored"), b"hunter2")
        self.assertEqual(secret_from(b"no line break"), b"no line break")
        self.assertIsNone(secret_from(b""))
        self.assertIsNone(secret_from(b"x" * 9000), "an endless line is refused")
        self.assertIsNone(secret_from(b"waiting", close=False, timeout=0.2), "nothing arrives: no secret")
        self.assertIsNone(stdin_secret(io.StringIO("not a descriptor"))())


if __name__ == "__main__":
    unittest.main()
