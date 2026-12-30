"""Settings > Network & internet > Proxy: the person's own proxy.

What is typed and what is refused (proxyconfig), the environment file as it is written and read back, the
desktop's settings and the running session as commands of fixed forms (a recording runner stands in for
gsettings, systemctl and dbus-update-activation-environment: none of them runs here), the reader for the
session (/etc/profile.d/boswas-proxy.sh, run by the real sh on files in a temporary home), and the page.

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures  # noqa: E402,F401  (import paths)
import test_pages_ui as pages  # noqa: E402

from boswas_control_center import catalog, commands, netinfo, proxyconfig as pc, userfiles  # noqa: E402
from boswas_control_center.errors import CommandFailed  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPT = PACKAGE / "profile.d" / "boswas-proxy.sh"
G, S, D = (commands.EXECUTABLES[name] for name in ("gsettings", "systemctl", "dbus-update-activation-environment"))
SCHEMA = "org.gnome.system.proxy"
OFFICE = pc.manual("proxy.example.org", "3128", bypass="localhost, 127.0.0.0/8, ::1, *.corp.example")
PAC = pc.Proxy(pc.AUTO, pac_url="https://wpad.example.org/proxy.pac")
HTTP = "http://proxy.example.org:3128"
NO_PROXY = "localhost,127.0.0.0/8,::1,.corp.example"


class Runner:
    """Records what would be started; the programs exist, fail or answer as a test says."""

    def __init__(self, installed=("gsettings", "systemctl", "dbus-update-activation-environment"), failing=(),
                 refusing=()):
        self.installed = {commands.EXECUTABLES[name] for name in installed}
        self.failing = {commands.EXECUTABLES[name] for name in failing}
        self.refusing = {commands.EXECUTABLES[name] for name in refusing}
        self.ran: list[list[str]] = []

    def available(self, path: str) -> bool:
        return path in self.installed

    def run(self, command, timeout):
        commands._check(command)                       # the real runner's rules, before anything "starts"
        assert timeout and timeout > 0
        self.ran.append(list(command))
        if command[0] in self.failing:
            raise CommandFailed(command[0], "it did not start")
        if command[0] in self.refusing:
            return commands.Completed(1, "", "No such schema “org.gnome.system.proxy”\n")
        return commands.Completed(0, "", "")

    def of(self, program: str) -> list[list[str]]:
        return [command[1:] for command in self.ran if command[0] == program]


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home" / "alice"
        self.home.mkdir(parents=True)
        self.env = {"HOME": str(self.home)}
        self.file = self.home / ".config" / "environment.d" / "90-boswas-proxy.conf"

    def saved(self) -> pc.Saved:
        return pc.read(userfiles.config_dir(self.env))


class TypingTest(unittest.TestCase):
    def test_hosts(self):
        for typed, kept in (("proxy.example.org", "proxy.example.org"), (" Proxy.Example.ORG. ", "proxy.example.org"),
                            ("proxy", "proxy"), ("10.20.30.40", "10.20.30.40"), ("fe80::1", "fe80::1"),
                            ("[2001:db8::1]", "2001:db8::1"), ("a-b.c-d.example", "a-b.c-d.example"),
                            ("xn--bcher-kva.example", "xn--bcher-kva.example")):
            self.assertEqual(pc.normal_host(typed), kept, typed)
            self.assertEqual(pc.host_problem(typed), "", typed)
        for typed in ("http://proxy.example.org", "proxy.example.org:3128", "proxy.example.org/path", "pro xy",
                      "proxy_1", "-proxy", "proxy-", "10.0.0", "300.1.1.1.1", "a..b", "[10.0.0.1]", "bücher.example",
                      "x" * 64 + ".example", "a." * 130 + "b", "proxy;reboot", "$(id)", "`id`", "'x'", "a\nb", None, 7):
            self.assertEqual(pc.normal_host(typed), "", repr(typed))
        self.assertIn("without http://", pc.host_problem("http://proxy.example.org"))
        self.assertIn("the port goes into the box next to it", pc.host_problem("proxy.example.org:3128"))
        self.assertIn("The HTTPS proxy's address is not a host name",
                      pc.host_problem("pro xy", "The HTTPS proxy's address"))
        self.assertEqual(pc.host_problem(""), "", "an empty box is not a typing mistake")

    def test_ports(self):
        for typed, kept in (("1", 1), ("3128", 3128), (" 8080 ", 8080), ("65535", 65535), (1080, 1080)):
            self.assertEqual(pc.normal_port(typed), kept, typed)
        for typed in ("0", "65536", "-1", "80a", "8 0", "٣١٢٨", "3128.0", "999999", "", None, True, 3.5):
            self.assertEqual(pc.normal_port(typed), 0, repr(typed))
        self.assertEqual(pc.port_problem("70000"), "A port is a number from 1 to 65535.")
        self.assertEqual((pc.port_problem(""), pc.port_problem("443")), ("", ""))

    def test_no_user_name_and_no_password_anywhere(self):
        """A password in a file every program can read is a leak: refused, with the reason."""
        for problem in (pc.host_problem("alice:s3cret@proxy.example.org"), pc.host_problem("alice@proxy"),
                        pc.pac_problem("https://alice:s3cret@wpad.example.org/proxy.pac"),
                        pc.pac_problem("https://wpad.example.org/proxy.pac?user=a@b"),
                        pc.bypass_problem("localhost, alice@example.org")):
            self.assertEqual(problem, pc.CREDENTIALS)
        self.assertIn("every program you run can read it", pc.CREDENTIALS)
        self.assertIn("asks in the browser", pc.CREDENTIALS)
        self.assertEqual(pc.normal_host("alice:s3cret@proxy.example.org"), "")
        self.assertEqual(pc.normal_pac("https://alice:s3cret@wpad.example.org/proxy.pac"), "")
        self.assertFalse(pc.valid_assignment("http_proxy", "http://alice:s3cret@proxy.example.org:3128"))
        self.assertFalse(pc.valid_assignment("auto_proxy", "https://a:b@wpad.example.org/proxy.pac"))
        for name in commands.PROXY_KEYS:
            self.assertNotIn("authentication", name)
        self.assertFalse(any("authentication" in key for _schema, key, _kind in commands.PROXY_KEYS.values()))

    def test_hosts_that_are_reached_directly(self):
        typed = "localhost, 127.0.0.0/8 ::1;*.Corp.Example\n.intra.example, 10.1.2.3, 192.168.7.9/24, fe80::/10, wiki"
        self.assertEqual(pc.normal_bypass(typed), ("localhost", "127.0.0.0/8", "::1", "*.corp.example",
                                                   "*.intra.example", "10.1.2.3", "192.168.7.0/24", "fe80::/10",
                                                   "wiki"))
        self.assertEqual(pc.bypass_problem(typed), "")
        self.assertEqual(pc.normal_bypass("a.example, a.example, A.EXAMPLE"), ("a.example",), "each once")
        self.assertEqual((pc.normal_bypass(""), pc.bypass_problem("")), ((), ""))
        for bad in ("http://intranet", "*", "*.", "host:8080", "10.0.0.0/33", "a b/8", "*.10.0.0.1", "intra_net",
                    "$HOME", "<local>"):
            self.assertIn("is not a host name, a domain", pc.bypass_problem(f"localhost, {bad}") or
                          pc.bypass_problem(bad), bad)
        self.assertIn("At most 100", pc.bypass_problem(",".join(f"h{n}.example" for n in range(101))))

    def test_configuration_addresses(self):
        for typed, kept in (("https://wpad.example.org/proxy.pac", "https://wpad.example.org/proxy.pac"),
                            (" http://10.0.0.1:8080/wpad.dat ", "http://10.0.0.1:8080/wpad.dat"),
                            ("https://WPAD.Example.org", "https://wpad.example.org/"),
                            ("https://[2001:db8::1]:8443/p.pac", "https://[2001:db8::1]:8443/p.pac"),
                            ("https://h.example/p.pac?site=3&floor=2", "https://h.example/p.pac?site=3&floor=2")):
            self.assertEqual(pc.normal_pac(typed), kept, typed)
            self.assertEqual(pc.pac_problem(typed), "", typed)
        for typed in ("wpad.example.org/proxy.pac", "ftp://h/p.pac", "file:///etc/proxy.pac", "https://", "https:///x",
                      "https://h/p ac", "https://h/$(id)", "https://h/`id`", "https://h/p.pac#x", "https://h/'x'",
                      'https://h/"x"', "https://h/a\\b", "https://h:99999/p", "https://h:0/p", "https://h/a\nb",
                      "https://h/" + "a" * 2100, "javascript:alert(1)", "data:text/plain,x"):
            self.assertEqual(pc.normal_pac(typed), "", typed)
            self.assertTrue(pc.pac_problem(typed), typed)
        self.assertIn("begins with https:// or http://", pc.pac_problem("wpad.example.org/proxy.pac"))
        self.assertIn("changed by anyone on the network", pc.pac_warning("http://wpad.example.org/proxy.pac"))
        self.assertEqual(pc.pac_warning("https://wpad.example.org/proxy.pac"), "")

    def test_a_whole_setting(self):
        self.assertEqual(pc.problem(pc.Proxy()), "")
        self.assertEqual(pc.problem(OFFICE), "")
        self.assertTrue(OFFICE.same_for_https)
        self.assertEqual((OFFICE.https_host, OFFICE.https_port), ("proxy.example.org", 3128))
        own = pc.manual("proxy.example.org", "3128", same=False, https_host="secure.example.org", https_port="3129")
        self.assertEqual((own.https_host, own.https_port, own.same_for_https), ("secure.example.org", 3129, False))
        self.assertEqual(pc.problem(pc.manual(socks_host="socks.example.org", socks_port="1080")), "",
                         "a SOCKS proxy alone is a setting")
        self.assertEqual(pc.problem(pc.manual()), "Type the address and the port of at least one proxy.")
        self.assertEqual(pc.problem(pc.manual("proxy.example.org", "")), "The HTTP proxy needs an address and a port.")
        self.assertEqual(pc.problem(pc.manual("", "3128")), "The HTTP proxy needs an address and a port.")
        self.assertEqual(pc.problem(pc.manual("p.example", "3128", same=False, https_host="s.example")),
                         "The HTTPS proxy needs an address and a port.")
        self.assertEqual(pc.problem(pc.manual("p.example", "3128", socks_port="1080")),
                         "The SOCKS proxy needs an address and a port.")
        self.assertIn("beginning with https:// or http://", pc.problem(pc.Proxy(pc.AUTO)))
        self.assertEqual(pc.problem(PAC), "")
        # Built by hand, past the typing checks: checked again all the same.
        for forged in (pc.Proxy("manual", "u:p@h", 3128), pc.Proxy("manual", "h.example", 70000),
                       pc.Proxy("manual", "h.example", True), pc.Proxy("manual", "h.example", 80, bypass=("a b",)),
                       pc.Proxy("auto", pac_url="https://u:p@h/x"), pc.Proxy("auto", pac_url="https://h/$(id)"),
                       pc.Proxy("socks"), "manual", None):
            self.assertTrue(pc.problem(forged), forged)
            with self.assertRaises(ValueError):
                pc.environment(forged)


class EnvironmentTest(HomeCase):
    def test_the_variables_of_a_setting(self):
        self.assertEqual(pc.environment(pc.Proxy()), {})
        self.assertEqual(pc.environment(OFFICE), {
            "http_proxy": HTTP, "https_proxy": HTTP, "no_proxy": NO_PROXY,
            "HTTP_PROXY": HTTP, "HTTPS_PROXY": HTTP, "NO_PROXY": NO_PROXY})
        socks = pc.manual("proxy.example.org", "3128", same=False, socks_host="2001:db8::5", socks_port="1080")
        self.assertEqual(pc.environment(socks), {
            "http_proxy": HTTP, "all_proxy": "socks5://[2001:db8::5]:1080",
            "HTTP_PROXY": HTTP, "ALL_PROXY": "socks5://[2001:db8::5]:1080"})
        self.assertEqual(pc.environment(PAC), {"auto_proxy": "https://wpad.example.org/proxy.pac"},
                         "an automatic configuration has no proxy variables: only programs that fetch it follow")
        for name, value in {**pc.environment(OFFICE), **pc.environment(socks), **pc.environment(PAC)}.items():
            self.assertTrue(pc.valid_assignment(name, value), (name, value))
            self.assertRegex(value, r"\A[A-Za-z0-9._~:/?&=%+,\[\]-]+\Z", "nothing a shell or systemd would expand")
        self.assertEqual(set(pc.VARIABLES), {"http_proxy", "https_proxy", "all_proxy", "no_proxy", "HTTP_PROXY",
                                              "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "auto_proxy"})

    def test_values_this_page_would_not_write_are_no_assignments(self):
        for name, value in (("http_proxy", "socks5://h.example:1"), ("all_proxy", "http://h.example:1"),
                            ("http_proxy", "http://h.example"), ("http_proxy", "http://h.example:0"),
                            ("http_proxy", "http://h.example:3128/"), ("http_proxy", "h.example:3128"),
                            ("http_proxy", "http://h.example:3128 x"), ("http_proxy", ""),
                            ("http_proxy", "http://$HOST:3128"), ("no_proxy", "a,,b"), ("no_proxy", "a b"),
                            ("no_proxy", "*"), ("auto_proxy", "wpad"), ("auto_proxy", "https://h/x#y"),
                            ("ftp_proxy", HTTP), ("LD_PRELOAD", "/tmp/x.so"), ("PATH", "/tmp"), ("http_proxy", None),
                            (None, HTTP)):
            self.assertFalse(pc.valid_assignment(name, value), (name, value))

    def test_the_file_as_it_is_written_and_read_back(self):
        text = pc.render_environment(OFFICE).decode("utf-8")
        self.assertEqual(text, pc.HEADER + f"http_proxy={HTTP}\nhttps_proxy={HTTP}\nno_proxy={NO_PROXY}\n"
                         f"HTTP_PROXY={HTTP}\nHTTPS_PROXY={HTTP}\nNO_PROXY={NO_PROXY}\n")
        self.assertIn("Never put a password here", pc.HEADER)
        for line in text.splitlines():
            self.assertTrue(line.startswith("#") or "=" in line)
            self.assertNotRegex(line.partition("=")[2] if not line.startswith("#") else "", r"[\s\"'$\\`]")
        with self.assertRaises(ValueError):
            pc.render_environment(pc.Proxy())                            # "off" is no file
        settings = (OFFICE, PAC, pc.manual(socks_host="socks.example.org", socks_port="1080"),
                    pc.manual("10.0.0.1", "8080", same=False, https_host="[2001:db8::1]", https_port="8443",
                              socks_host="socks.example.org", socks_port="1080", bypass="*.a.example, 10.0.0.0/8"),
                    pc.manual("proxy.example.org", "3128", bypass=""))
        for proxy in settings:
            self.assertEqual(pc.parse_environment(pc.render_environment(proxy).decode("utf-8")), proxy, proxy)

    def test_a_file_this_page_did_not_write_is_not_its_setting(self):
        good = pc.render_environment(OFFICE).decode("utf-8")
        self.assertEqual(pc.parse_environment(good.replace(pc.HEADER, "# my own comment\n")), OFFICE,
                         "comments are not the setting")
        for text in ("", "# only a comment\n", good + "ftp_proxy=http://f.example:21\n", good + "PATH=/tmp\n",
                     good.replace(f"HTTP_PROXY={HTTP}\n", ""), good.replace(f"HTTP_PROXY={HTTP}", "HTTP_PROXY=http://x:1"),
                     good + f"http_proxy={HTTP}\n", good.replace("http_proxy=", "export http_proxy="),
                     good.replace(HTTP, f'"{HTTP}"'), good.replace(HTTP, "http://alice:pw@proxy.example.org:3128"),
                     good.replace("no_proxy=", "no_proxy=$HOME,"), good + "auto_proxy=https://h.example/p.pac\n",
                     "\n".join(reversed(good.splitlines())) + "\n", good.replace("=", " = "), "x" * 70000, None, b"x"):
            self.assertIsNone(pc.parse_environment(text), repr(text)[:70])
        self.file.parent.mkdir(parents=True)
        self.file.write_text("http_proxy=http://me:secret@old.example:8080\n", encoding="utf-8")
        self.assertEqual(self.saved(), pc.Saved(pc.Proxy(), exists=True, foreign=True))
        self.file.write_bytes(b"\xff\xfe")
        self.assertTrue(self.saved().foreign)
        self.file.unlink()
        self.assertEqual(self.saved(), pc.Saved())

    def test_what_is_in_effect_and_where_it_comes_from(self):
        nothing, mine = pc.Saved(), pc.Saved(OFFICE, exists=True)
        self.assertEqual(pc.in_effect(nothing, {}), "none")
        admin = {"HTTP_PROXY": "http://admin.example:8080", "no_proxy": "localhost"}
        self.assertEqual(pc.session_values(admin), {"http_proxy": "http://admin.example:8080", "no_proxy": "localhost"})
        self.assertEqual(pc.in_effect(nothing, admin), "elsewhere")
        self.assertEqual(pc.in_effect(mine, {}), "pending", "saved, the session started without it")
        self.assertEqual(pc.in_effect(mine, admin), "pending")
        self.assertEqual(pc.in_effect(mine, {"PATH": "/usr/bin", **pc.environment(OFFICE)}), "yours")
        self.assertEqual(pc.in_effect(pc.Saved(PAC, exists=True), pc.environment(PAC)), "yours")
        self.assertEqual(pc.in_effect(pc.Saved(exists=True, foreign=True), admin), "elsewhere")
        # The session's own variables are shown as before, a password in them hidden.
        rows = dict(netinfo.proxy_settings({"http_proxy": "http://alice:s3cret@admin.example:8080",
                                            "auto_proxy": "https://wpad.example.org/p.pac"}))
        self.assertEqual(rows, {"HTTP proxy": "http://alice:***@admin.example:8080",
                                "Automatic configuration": "https://wpad.example.org/p.pac"})


class CommandsTest(unittest.TestCase):
    """The fixed forms commands.py gives gsettings, systemctl --user and dbus-update-activation-environment."""

    def test_the_desktops_settings_are_written_whole_with_the_mode_last(self):
        self.assertEqual(pc.gsettings_values(OFFICE), [
            ("http.host", "proxy.example.org"), ("http.port", 3128), ("https.host", "proxy.example.org"),
            ("https.port", 3128), ("socks.host", None), ("socks.port", None),
            ("ignore-hosts", ("localhost", "127.0.0.0/8", "::1", "*.corp.example")), ("autoconfig-url", None),
            ("mode", "manual")])
        self.assertEqual([value for _name, value in pc.gsettings_values(pc.Proxy())], [None] * 9,
                         "off resets every key this page owns")
        auto = dict(pc.gsettings_values(PAC))
        self.assertEqual((auto["autoconfig-url"], auto["mode"], auto["http.host"]),
                         ("https://wpad.example.org/proxy.pac", "auto", None))
        self.assertEqual(dict(pc.gsettings_values(pc.manual("2001:db8::1", "3128")))["http.host"], "[2001:db8::1]")
        self.assertEqual(dict(pc.gsettings_values(pc.manual("p.example", "1", bypass="")))["ignore-hosts"], (),
                         "an emptied list is written empty, not put back to the desktop's own")
        self.assertEqual({name for name, _value in pc.gsettings_values(OFFICE)}, set(commands.PROXY_KEYS))

    def test_gsettings_only_in_its_fixed_forms(self):
        build = commands.gsettings_proxy_argv
        self.assertEqual(build("set", "mode", "manual"), [G, "set", SCHEMA, "mode", "'manual'"])
        self.assertEqual(build("set", "http.host", "proxy.example.org"),
                         [G, "set", SCHEMA + ".http", "host", "'proxy.example.org'"])
        self.assertEqual(build("set", "socks.port", 1080), [G, "set", SCHEMA + ".socks", "port", "1080"])
        self.assertEqual(build("set", "ignore-hosts", ("localhost", "*.corp.example", "10.0.0.0/8")),
                         [G, "set", SCHEMA, "ignore-hosts", "['localhost', '*.corp.example', '10.0.0.0/8']"])
        self.assertEqual(build("set", "ignore-hosts", ())[-1], "@as []")
        self.assertEqual(build("set", "autoconfig-url", "https://h.example/p.pac?a=1&b=2")[-1],
                         "'https://h.example/p.pac?a=1&b=2'")
        self.assertEqual(build("reset", "https.host"), [G, "reset", SCHEMA + ".https", "host"])
        self.assertEqual(G, "/usr/bin/gsettings")
        for action, name, value in (
                ("set", "mode", "none"), ("set", "mode", "direct"), ("set", "mode", None), ("get", "mode", None),
                ("reset", "mode", "manual"), ("set", "http.host", "u:p@h.example"), ("set", "http.host", "h.example:80"),
                ("set", "http.host", "it's"), ("set", "http.host", ""), ("set", "http.host", "2001:db8::1"),
                ("set", "http.host", "[h.example]"), ("set", "http.port", 0), ("set", "http.port", 65536),
                ("set", "http.port", "3128"), ("set", "http.port", True), ("set", "ignore-hosts", ("a b",)),
                ("set", "ignore-hosts", ("a", "a")), ("set", "ignore-hosts", "localhost"),
                ("set", "ignore-hosts", ("'], 'x",)), ("set", "autoconfig-url", "https://u:p@h/x"),
                ("set", "autoconfig-url", "file:///etc/passwd"), ("set", "autoconfig-url", ""),
                ("set", "http.authentication-password", "x"), ("set", "http.use-authentication", True),
                ("set", "ftp.host", "h.example"), ("set", "use-same-proxy", True), ("reset", "nothing", None),
                ("reset-recursively", "mode", None), ("set", None, "x")):
            with self.assertRaises(ValueError, msg=(action, name, value)):
                build(action, name, value)
        with self.assertRaises(ValueError):
            commands.argv("gsettings", "set", SCHEMA, "mode", "'manual'")      # never without its builder
        # The runner checks every one of them again before anything starts.
        for name, value in pc.gsettings_values(OFFICE) + pc.gsettings_values(PAC):
            commands._check(build("reset", name) if value is None else build("set", name, value))
        for command in ([G, "set", SCHEMA, "mode", "'none'"], [G, "set", SCHEMA, "mode", "manual"],
                        [G, "get", SCHEMA, "mode"], [G, "list-recursively"], [G, "reset-recursively", SCHEMA],
                        [G, "set", SCHEMA + ".http", "authentication-password", "'x'"],
                        [G, "set", SCHEMA + ".http", "host", "'u:p@h.example'"],
                        [G, "set", SCHEMA + ".http", "host", "'a', 'b'"], [G, "set", SCHEMA + ".http", "port", "0"],
                        [G, "set", "org.gnome.desktop.interface", "color-scheme", "'prefer-dark'"],
                        [G, "set", "org.gnome.desktop.lockdown", "disable-lock-screen", "true"],
                        [G, "set", SCHEMA, "ignore-hosts", "['a', 'b b']"], [G, "set", SCHEMA, "ignore-hosts", "[]"],
                        [G, "set", SCHEMA, "mode", "'manual'", "extra"], [G, "reset", SCHEMA, "mode", "extra"],
                        [G, "--schemadir", "/tmp", "set", SCHEMA, "mode", "'manual'"], [G]):
            with self.assertRaises(ValueError, msg=command):
                commands._check(command)

    def test_the_running_session_gets_the_proxy_and_nothing_else(self):
        build = commands.proxy_environment_argv
        env = pc.environment(OFFICE)
        self.assertEqual(build("systemctl", "set", env),
                         [S, "--user", "set-environment", f"http_proxy={HTTP}", f"https_proxy={HTTP}",
                          f"no_proxy={NO_PROXY}", f"HTTP_PROXY={HTTP}", f"HTTPS_PROXY={HTTP}", f"NO_PROXY={NO_PROXY}"])
        self.assertEqual(build("systemctl", "unset", ["ALL_PROXY", "all_proxy", "auto_proxy"]),
                         [S, "--user", "unset-environment", "all_proxy", "ALL_PROXY", "auto_proxy"])
        self.assertEqual(build("dbus-update-activation-environment", "set", {"http_proxy": HTTP, "all_proxy": ""}),
                         [D, f"http_proxy={HTTP}", "all_proxy="])
        self.assertEqual(build("systemctl", "set", pc.environment(PAC))[3:],
                         ["auto_proxy=https://wpad.example.org/proxy.pac"])
        for program, action, values in (
                ("systemctl", "set", {}), ("systemctl", "set", {"http_proxy": ""}),
                ("systemctl", "set", {"http_proxy": "http://u:p@h.example:1"}),
                ("systemctl", "set", {"LD_PRELOAD": "/tmp/x.so"}), ("systemctl", "set", {"PATH": "/tmp"}),
                ("systemctl", "set", {"http_proxy": HTTP, "XCURSOR_SIZE": "48"}),
                ("systemctl", "set", ["http_proxy"]), ("systemctl", "unset", {"http_proxy": HTTP}),
                ("systemctl", "unset", []), ("systemctl", "unset", ["PATH"]), ("systemctl", "unset", ["http_proxy"] * 2),
                ("systemctl", "import", ["http_proxy"]), ("busctl", "set", env),
                ("dbus-update-activation-environment", "unset", ["http_proxy"]),
                ("dbus-update-activation-environment", "set", {"auto_proxy": "https://h.example/p.pac"}),
                ("dbus-update-activation-environment", "set", {"auto_proxy": ""}),
                ("dbus-update-activation-environment", "set", {"http_proxy": "x"})):
            with self.assertRaises(ValueError, msg=(program, action, values)):
                build(program, action, values)
        for command in (build("systemctl", "set", env), build("systemctl", "unset", list(pc.VARIABLES)),
                        build("dbus-update-activation-environment", "set", {**{n: "" for n in pc.LOWER}}),
                        commands.cursor_environment_argv("systemctl", 48),
                        commands.cursor_environment_argv("dbus-update-activation-environment", 48)):
            commands._check(command)
        for command in ([S, "--user", "set-environment", "http_proxy=http://u:p@h.example:1"],
                        [S, "--user", "set-environment", f"http_proxy={HTTP}", "LD_PRELOAD=/tmp/x.so"],
                        [S, "--user", "set-environment", f"http_proxy={HTTP}", f"http_proxy={HTTP}"],
                        [S, "--user", "set-environment", f"https_proxy={HTTP}", f"http_proxy={HTTP}"],     # the order
                        [S, "--user", "set-environment", "http_proxy="], [S, "--user", "set-environment"],
                        [S, "--user", "unset-environment"], [S, "--user", "unset-environment", "PATH"],
                        [S, "--user", "unset-environment", "DISPLAY", "http_proxy"],
                        [S, "--user", "unset-environment", "XCURSOR_SIZE"], [S, "--user", "import-environment"],
                        [S, "set-environment", f"http_proxy={HTTP}"], [S, "--system", "set-environment", "a=b"],
                        [D, "auto_proxy="], [D, "--systemd", f"http_proxy={HTTP}"], [D, "--all"], [D],
                        [D, f"http_proxy={HTTP}", "XCURSOR_SIZE=48"]):
            with self.assertRaises(ValueError, msg=command):
                commands._check(command)


class ApplyTest(HomeCase):
    def test_a_manual_proxy(self):
        runner = Runner()
        applied = pc.apply(OFFICE, self.saved(), self.env, runner)
        self.assertEqual(applied.path, str(self.file))
        self.assertEqual(self.file.read_bytes(), pc.render_environment(OFFICE))
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(self.saved(), pc.Saved(OFFICE, exists=True))
        self.assertEqual(runner.of(G), [
            ["set", SCHEMA + ".http", "host", "'proxy.example.org'"], ["set", SCHEMA + ".http", "port", "3128"],
            ["set", SCHEMA + ".https", "host", "'proxy.example.org'"], ["set", SCHEMA + ".https", "port", "3128"],
            ["reset", SCHEMA + ".socks", "host"], ["reset", SCHEMA + ".socks", "port"],
            ["set", SCHEMA, "ignore-hosts", "['localhost', '127.0.0.0/8', '::1', '*.corp.example']"],
            ["reset", SCHEMA, "autoconfig-url"], ["set", SCHEMA, "mode", "'manual'"]])
        assignments = [f"http_proxy={HTTP}", f"https_proxy={HTTP}", f"no_proxy={NO_PROXY}", f"HTTP_PROXY={HTTP}",
                       f"HTTPS_PROXY={HTTP}", f"NO_PROXY={NO_PROXY}"]
        self.assertEqual(runner.of(S), [["--user", "unset-environment", "all_proxy", "ALL_PROXY", "auto_proxy"],
                                        ["--user", "set-environment", *assignments]])
        self.assertEqual(runner.of(D), [assignments])
        self.assertEqual(runner.ran[-1][0], D)
        self.assertEqual((applied.problems, len(applied.commands)), ((), 12))
        self.assertEqual({command[0] for command in runner.ran}, {G, S, D}, "no other program, and none as root")

    def test_off_takes_away_exactly_what_this_page_wrote(self):
        pc.apply(OFFICE, self.saved(), self.env, Runner())
        runner = Runner()
        applied = pc.apply(pc.Proxy(), self.saved(), self.env, runner)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.saved(), pc.Saved())
        self.assertEqual(runner.of(G), [["reset", schema, key] for schema, key in (
            (SCHEMA + ".http", "host"), (SCHEMA + ".http", "port"), (SCHEMA + ".https", "host"),
            (SCHEMA + ".https", "port"), (SCHEMA + ".socks", "host"), (SCHEMA + ".socks", "port"),
            (SCHEMA, "ignore-hosts"), (SCHEMA, "autoconfig-url"), (SCHEMA, "mode"))])
        names = ["http_proxy", "https_proxy", "no_proxy", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"]
        self.assertEqual(runner.of(S), [["--user", "unset-environment", *names]],
                         "only the names its own setting had; a variable from elsewhere is not touched")
        self.assertEqual(runner.of(D), [[f"{name}=" for name in names]])
        self.assertEqual(applied.problems, ())
        # Off again, with nothing of this page there: the keys are reset, nothing else is asked for.
        again = Runner()
        pc.apply(pc.Proxy(), self.saved(), self.env, again)
        self.assertEqual((len(again.of(G)), again.of(S), again.of(D)), (9, [], []))
        self.assertFalse(self.file.parent.exists() and any(self.file.parent.iterdir()))

    def test_an_automatic_configuration_and_a_change_from_manual(self):
        pc.apply(OFFICE, self.saved(), self.env, Runner())
        runner = Runner()
        pc.apply(PAC, self.saved(), self.env, runner)
        self.assertEqual(self.file.read_text(encoding="utf-8"),
                         pc.HEADER + "auto_proxy=https://wpad.example.org/proxy.pac\n")
        self.assertEqual(runner.of(G)[-2:], [["set", SCHEMA, "autoconfig-url", "'https://wpad.example.org/proxy.pac'"],
                                             ["set", SCHEMA, "mode", "'auto'"]])
        self.assertIn(["reset", SCHEMA + ".http", "host"], runner.of(G))
        self.assertEqual(runner.of(S), [
            ["--user", "unset-environment", *pc.LOWER, *(name.upper() for name in pc.LOWER)],
            ["--user", "set-environment", "auto_proxy=https://wpad.example.org/proxy.pac"]])
        self.assertEqual(runner.of(D), [[f"{name}=" for name in ("http_proxy", "https_proxy", "no_proxy", "HTTP_PROXY",
                                                                  "HTTPS_PROXY", "NO_PROXY")]],
                         "what the manual setting had is emptied for D-Bus activation; auto_proxy never goes there")

    def test_what_cannot_be_reached_is_said_and_the_setting_is_still_saved(self):
        for runner, words in ((Runner(installed=("systemctl", "dbus-update-activation-environment")),
                               "could not be written, so Firefox and Thunderbird follow only after you sign in again "
                               "(gsettings: it is not installed)"),
                              (Runner(refusing=("gsettings",)), "gsettings: No such schema"),
                              (Runner(failing=("systemctl",)), "The running session could not be told"),
                              (Runner(installed=("gsettings",)), "The running session could not be told")):
            if self.file.exists():
                self.file.unlink()
            applied = pc.apply(OFFICE, self.saved(), self.env, runner)
            self.assertEqual(self.saved().proxy, OFFICE)
            self.assertEqual(len(applied.problems), 1)
            self.assertIn(words, applied.problems[0])
        refused = Runner(refusing=("gsettings",))
        pc.apply(OFFICE, pc.Saved(), self.env, refused)
        self.assertEqual(len(refused.of(G)), 1, "after its first failure a program is not asked again")

    def test_nothing_is_started_when_the_file_cannot_be_written_or_the_setting_is_none(self):
        runner = Runner()
        (self.home / ".config").mkdir()
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        os.symlink(elsewhere, self.home / ".config" / "environment.d")
        with self.assertRaises(userfiles.UserFileError) as raised:
            pc.apply(OFFICE, pc.Saved(), self.env, runner)
        self.assertIn("symbolic link", str(raised.exception))
        self.assertEqual(list(elsewhere.iterdir()), [], "nothing was written through the link")
        for forged in (pc.Proxy("manual", "u:p@h", 3128), pc.Proxy("auto", pac_url="https://h/$(id)"), None):
            with self.assertRaises(ValueError):
                pc.apply(forged, pc.Saved(), self.env, runner)
        self.assertEqual(runner.ran, [])
        self.assertEqual(pc.ENV_FILE, "environment.d/90-boswas-proxy.conf")
        self.assertIn(pc.ENV_FILE, userfiles.CONFIG_FILES)


class SessionScriptTest(HomeCase):
    """/etc/profile.d/boswas-proxy.sh, run by the real sh on the file Settings wrote."""

    def exported(self, shell: tuple[str, ...] = ("/bin/sh",), env: dict | None = None, flags: str = "") -> dict:
        done = subprocess.run([*shell, "-c", f'{flags}. "$1"; env', "sh", str(SCRIPT)],
                              env={"PATH": "/usr/bin:/bin", **(self.env if env is None else env)},
                              capture_output=True, text=True, timeout=30, cwd=self.tmp.name)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        names = set(pc.VARIABLES) | {"LD_PRELOAD", "PATH", "ftp_proxy", "boswas_proxy_file", "boswas_proxy_line",
                                     "boswas_proxy_value", "boswas_proxy_lines"}
        return {line.partition("=")[0]: line.partition("=")[2] for line in done.stdout.splitlines()
                if line.partition("=")[0] in names}

    def test_the_session_gets_what_settings_wrote(self):
        for proxy in (OFFICE, PAC, pc.manual("10.0.0.1", "8080", socks_host="2001:db8::5", socks_port="1080",
                                               bypass="*.a.example, fe80::/10")):
            pc.apply(proxy, self.saved(), self.env, Runner())
            found = self.exported()
            self.assertEqual({name: value for name, value in found.items() if name != "PATH"}, pc.environment(proxy))
            self.assertEqual(found["PATH"], "/usr/bin:/bin")
        self.assertEqual(self.exported(env={"HOME": "/nonexistent", "XDG_CONFIG_HOME": str(self.home / ".config")}),
                         {"PATH": "/usr/bin:/bin", **pc.environment(proxy)}, "as Settings: an absolute XDG_CONFIG_HOME")
        self.assertEqual(self.exported(flags="set -eu; "), {"PATH": "/usr/bin:/bin", **pc.environment(proxy)})
        if os.access("/bin/bash", os.X_OK):
            self.assertEqual({k: v for k, v in self.exported(("/bin/bash", "--posix", "--norc", "--noprofile")).items()
                              if k != "PATH"}, pc.environment(proxy))

    def test_without_the_file_nothing_is_set_and_nothing_is_taken_away(self):
        admin = {"http_proxy": "http://admin.example:8080", "no_proxy": "localhost"}
        self.assertEqual(self.exported(env={**self.env, **admin}), {"PATH": "/usr/bin:/bin", **admin},
                         "a proxy the administrator set for the device stays")
        pc.apply(OFFICE, self.saved(), self.env, Runner())
        self.assertEqual(self.exported(env={**self.env, **admin})["http_proxy"], HTTP, "the person's own takes its place")
        pc.apply(pc.Proxy(), self.saved(), self.env, Runner())
        self.assertEqual(self.exported(env={**self.env, **admin}), {"PATH": "/usr/bin:/bin", **admin})
        self.assertEqual(self.exported(env={}), {"PATH": "/usr/bin:/bin"}, "no home folder: nothing, and no error")

    def test_the_file_is_read_never_run(self):
        marker = Path(self.tmp.name) / "ran"
        self.file.parent.mkdir(parents=True)
        self.file.write_text(
            f"http_proxy={HTTP}\n"
            f"https_proxy=$(touch {marker})\nHTTPS_PROXY=`touch {marker}`\nno_proxy=a;touch {marker}\n"
            f"all_proxy=x && touch {marker}\nALL_PROXY=$HOME\nauto_proxy='https://h/x'\nNO_PROXY=\"a\"\n"
            "LD_PRELOAD=/tmp/x.so\nPATH=/tmp\nftp_proxy=http://f.example:21\nexport HTTP_PROXY=http://x.example:1\n"
            "http_proxy =http://y.example:1\nHTTP_PROXY=\nHTTP_PROXY=a b\nHTTP_PROXY=a\\nb\n" + "#" * 5000 + "\n",
            encoding="utf-8")
        self.assertEqual(self.exported(), {"PATH": "/usr/bin:/bin", "http_proxy": HTTP})
        self.assertFalse(marker.exists())
        # A link in place of the file, a folder, a file too long: skipped.
        self.file.unlink()
        target = self.home / "target"
        target.write_text(f"http_proxy={HTTP}\n", encoding="utf-8")
        os.symlink(target, self.file)
        self.assertEqual(self.exported(), {"PATH": "/usr/bin:/bin"})
        self.file.unlink()
        self.file.mkdir()
        self.assertEqual(self.exported(), {"PATH": "/usr/bin:/bin"})
        self.file.rmdir()
        self.file.write_text("# x\n" * 64 + f"http_proxy={HTTP}\n", encoding="utf-8")
        self.assertEqual(self.exported(), {"PATH": "/usr/bin:/bin"}, "only the first 64 lines are read")

    def test_the_script_as_shipped(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for shell in ("/bin/sh", "/bin/bash"):
            if os.access(shell, os.X_OK):
                self.assertEqual(subprocess.run([shell, "-n", str(SCRIPT)], capture_output=True, timeout=30).returncode,
                                 0, shell)
        for word in ("eval", "source ", "`", "sed ", "awk ", "cat ", "grep "):
            self.assertNotIn(word, text, f"the script starts no program and evaluates nothing ({word})")
        self.assertNotRegex(text, r"\$\((?!\()", "no command substitution (the one $(( )) counts the lines)")
        self.assertIn("environment.d/90-boswas-proxy.conf", text)
        self.assertEqual(text.count("export "), 1)
        self.assertFalse(os.access(SCRIPT, os.X_OK) and stat.S_IMODE(SCRIPT.stat().st_mode) & 0o022)
        rules = (PACKAGE / "debian" / "rules").read_text(encoding="utf-8")
        self.assertIn("install -D -m 0644 profile.d/boswas-proxy.sh $(PKG)/etc/profile.d/boswas-proxy.sh", rules)
        for name in pc.VARIABLES:
            self.assertIn(f"{name}=?*", text)


GSETTINGS, COMPILER = "/usr/bin/gsettings", "/usr/bin/glib-compile-schemas"
GENERATOR = "/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator"
# The keys of gsettings-desktop-schemas' org.gnome.system.proxy that this page writes, with their types and
# defaults (a copy for the test: the package is not installed where the suites run).
PROXY_SCHEMA_XML = """<schemalist>
  <enum id="org.gnome.desktop.GDesktopProxyMode">
    <value nick="none" value="0"/><value nick="manual" value="1"/><value nick="auto" value="2"/>
  </enum>
  <schema id="org.gnome.system.proxy" path="/system/proxy/">
    <child name="http" schema="org.gnome.system.proxy.http"/>
    <child name="https" schema="org.gnome.system.proxy.https"/>
    <child name="socks" schema="org.gnome.system.proxy.socks"/>
    <key name="mode" enum="org.gnome.desktop.GDesktopProxyMode"><default>'none'</default></key>
    <key name="autoconfig-url" type="s"><default>''</default></key>
    <key name="ignore-hosts" type="as"><default>[ 'localhost', '127.0.0.0/8', '::1' ]</default></key>
  </schema>
  <schema id="org.gnome.system.proxy.http" path="/system/proxy/http/">
    <key name="host" type="s"><default>''</default></key>
    <key name="port" type="i"><range min="0" max="65535"/><default>8080</default></key>
  </schema>
  <schema id="org.gnome.system.proxy.https" path="/system/proxy/https/">
    <key name="host" type="s"><default>''</default></key>
    <key name="port" type="i"><range min="0" max="65535"/><default>0</default></key>
  </schema>
  <schema id="org.gnome.system.proxy.socks" path="/system/proxy/socks/">
    <key name="host" type="s"><default>''</default></key>
    <key name="port" type="i"><range min="0" max="65535"/><default>0</default></key>
  </schema>
</schemalist>
"""


class RealProgramsTest(HomeCase):
    """Where the programs are installed: the real gsettings and systemd's own reader of environment.d take what
    this page writes. (GLib's keyfile backend stands in for dconf, and nothing of the person who runs the tests
    is read or written: every folder is the test's own.)"""

    @unittest.skipUnless(os.access(GSETTINGS, os.X_OK) and os.access(COMPILER, os.X_OK), "no gsettings here")
    def test_gsettings_takes_every_command_and_keeps_the_values(self):
        schemas = Path(self.tmp.name) / "schemas"
        schemas.mkdir()
        (schemas / "org.gnome.system.proxy.gschema.xml").write_text(PROXY_SCHEMA_XML, encoding="utf-8")
        subprocess.run([COMPILER, "--strict", str(schemas)], check=True, capture_output=True, timeout=60)
        env = {"PATH": "/usr/bin:/bin", "GSETTINGS_SCHEMA_DIR": str(schemas), "GSETTINGS_BACKEND": "keyfile",
               "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"), "LC_ALL": "C.UTF-8"}

        class RealGSettings(Runner):
            def run(self, command, timeout):
                commands._check(command)
                if command[0] != G:
                    return commands.Completed(0, "", "")
                done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
                self.ran.append(list(command))
                return commands.Completed(done.returncode, done.stdout, done.stderr)

        def stored() -> dict:
            out = subprocess.run([GSETTINGS, "list-recursively", SCHEMA], env=env, capture_output=True, text=True,
                                 timeout=60, check=True).stdout
            return {" ".join(line.split(" ", 2)[:2]): line.split(" ", 2)[2] for line in out.splitlines()}

        defaults = stored()
        self.assertEqual(defaults[f"{SCHEMA} mode"], "'none'")
        both = pc.manual("proxy.example.org", "3128", socks_host="2001:db8::5", socks_port="1080",
                         bypass="localhost, 127.0.0.0/8, ::1, *.corp.example")
        applied = pc.apply(both, self.saved(), self.env, RealGSettings())
        self.assertEqual(applied.problems, ())
        self.assertEqual(stored(), {
            f"{SCHEMA} mode": "'manual'", f"{SCHEMA} autoconfig-url": "''",
            f"{SCHEMA} ignore-hosts": "['localhost', '127.0.0.0/8', '::1', '*.corp.example']",
            f"{SCHEMA}.http host": "'proxy.example.org'", f"{SCHEMA}.http port": "3128",
            f"{SCHEMA}.https host": "'proxy.example.org'", f"{SCHEMA}.https port": "3128",
            f"{SCHEMA}.socks host": "'[2001:db8::5]'", f"{SCHEMA}.socks port": "1080"})
        pc.apply(pc.manual("10.0.0.1", "8080", same=False, bypass=""), self.saved(), self.env, RealGSettings())
        self.assertEqual((stored()[f"{SCHEMA} ignore-hosts"], stored()[f"{SCHEMA}.https host"],
                          stored()[f"{SCHEMA}.socks port"]), ("@as []", "''", "0"))
        pac = pc.Proxy(pc.AUTO, pac_url="https://wpad.example.org/proxy.pac?site=3&floor=2")
        pc.apply(pac, self.saved(), self.env, RealGSettings())
        self.assertEqual((stored()[f"{SCHEMA} mode"], stored()[f"{SCHEMA} autoconfig-url"],
                          stored()[f"{SCHEMA}.http host"]),
                         ("'auto'", "'https://wpad.example.org/proxy.pac?site=3&floor=2'", "''"))
        off = RealGSettings()
        self.assertEqual(pc.apply(pc.Proxy(), self.saved(), self.env, off).problems, ())
        self.assertEqual(stored(), defaults, "off leaves nothing of this page in the desktop's settings")
        self.assertEqual(len(off.ran), 9)

    @unittest.skipUnless(os.access(GENERATOR, os.X_OK), "systemd's environment.d generator is not installed here")
    def test_systemds_reader_of_environment_d_gets_the_values(self):
        import shlex
        for proxy in (pc.manual("proxy.example.org", "3128", socks_host="2001:db8::5", socks_port="1080",
                                bypass="localhost, 127.0.0.0/8, ::1, *.corp.example, fe80::/10"),
                      pc.Proxy(pc.AUTO, pac_url="https://wpad.example.org/proxy.pac?site=3&floor=2%20x")):
            pc.apply(proxy, self.saved(), self.env, Runner())
            done = subprocess.run([GENERATOR], env={"PATH": "/usr/bin:/bin", "HOME": str(self.home),
                                                    "XDG_CONFIG_HOME": str(self.home / ".config")},
                                  capture_output=True, text=True, timeout=60, check=True)
            read = {}
            for line in done.stdout.splitlines():               # the generator quotes what a shell would expand
                name, _equals, value = line.partition("=")
                if name in pc.VARIABLES:
                    read[name] = shlex.split(value)[0]
            self.assertEqual(read, pc.environment(proxy))


if pages.PYSIDE:
    from boswas_fluent import layoutcheck, testing
    from PySide6.QtWidgets import QLineEdit

    from boswas_control_center.ui.settings import connectivity


@unittest.skipUnless(pages.PYSIDE, "PySide6 is not installed")
class PageTest(pages.PageCase):
    """The Proxy page in the whole window: the rig's home folder, a recording runner in place of the programs."""

    def setUp(self):
        super().setUp()
        self.runner = Runner()
        from boswas_control_center.ui.settings import context
        saved = context.runner
        context.runner = lambda: self.runner
        self.addCleanup(lambda: setattr(context, "runner", saved))
        self.asked: list[tuple[str, str]] = []
        self.reply = True
        patcher = mock.patch("boswas_fluent.ask", side_effect=self._asked)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env = self.rig.environ
        self.file = Path(proxy_path(self.env))

    def _asked(self, _parent, title, text, *_buttons, **_options) -> bool:
        self.asked.append((title, text))
        return self.reply

    def open(self):
        self.w = self.window()
        return self.section(self.w, "proxy", "proxy")

    def choose(self, section, mode: str) -> None:
        section.mode.setCurrentIndex(section.mode.findData(mode))

    def save(self, section) -> None:
        self.assertTrue(section.save_button.isEnabled())
        section.save_button.click()
        self.assertTrue(testing.wait_until(lambda: not section.busy, 10))
        self.settle(self.w)

    def test_off_and_nothing_set(self):
        section = self.open()
        self.assertEqual(section.mode.currentText(), "Off")
        self.assertEqual([section.mode.itemText(i) for i in range(3)], ["Off", "Manual", "Automatic configuration"])
        self.assertEqual(section.master.description(), "Off: this page sets no proxy")
        self.assertFalse(section.form.isVisibleTo(self.w), "nothing to type and nothing to save")
        self.assertEqual(section.card.header.description(), "No proxy: programs connect directly.")
        self.assertEqual(section.values(), [])
        self.assertEqual((self.runner.ran, self.asked), ([], []), "showing the page starts nothing")
        self.assertFalse(self.file.exists())
        follows = {card.title(): card.description() for card in section.follows.cards()}
        self.assertEqual(list(follows), ["At once", "After you sign in again", "Not from this page", "Passwords"])
        self.assertIn("Firefox and Thunderbird", follows["At once"])
        self.assertIn("Chromium and web apps", follows["After you sign in again"])
        self.assertIn("/etc/apt/apt.conf.d", follows["Not from this page"])
        self.assertIn("/etc/environment", follows["Not from this page"])
        self.assertIn("asks in the browser", follows["Passwords"])

    def test_typing_is_checked_as_it_is_typed_and_only_a_whole_setting_can_be_saved(self):
        section = self.open()
        self.choose(section, pc.MANUAL)
        self.assertTrue(section.form.isVisibleTo(self.w))
        self.assertEqual(section.bypass.text(), "localhost, 127.0.0.0/8, ::1", "a new manual setting starts with these")
        self.assertTrue(section.same.isChecked())
        self.assertFalse(section.https_box.isVisibleTo(self.w))
        self.assertFalse(section.save_button.isEnabled())
        self.assertEqual(section.hint.text(), "Type the address and the port of at least one proxy.")
        self.assertFalse(section.problem.isVisibleTo(self.w))
        section.http_host.setText("http://proxy.example.org")
        self.assertIn("without http://", section.problem.text())
        self.assertTrue(section.problem.isVisibleTo(self.w))
        self.assertFalse(section.save_button.isEnabled())
        section.http_host.setText("alice:s3cret@proxy.example.org")
        self.assertEqual(section.problem.text(), pc.CREDENTIALS)
        self.assertFalse(section.save_button.isEnabled())
        section.http_host.setText("proxy.example.org")
        self.assertEqual(section.hint.text(), "The HTTP proxy needs an address and a port.")
        section.http_port.setText("99999")
        self.assertEqual(section.problem.text(), "A port is a number from 1 to 65535.")
        section.http_port.setText("3128")
        self.assertEqual((section.problem.text(), section.hint.text()), ("", ""))
        self.assertTrue(section.save_button.isEnabled())
        section.bypass.setText("localhost, intra_net")
        self.assertIn("“intra_net” is not a host name, a domain", section.problem.text())
        self.assertFalse(section.save_button.isEnabled())
        section.bypass.setText("localhost, *.corp.example")
        section.same.setChecked(False)
        self.assertTrue(section.https_box.isVisibleTo(self.w))
        section.https_host.setText("secure.example.org")
        self.assertEqual(section.hint.text(), "The HTTPS proxy needs an address and a port.")
        self.assertFalse(section.save_button.isEnabled())
        section.https_port.setText("3129")
        self.assertTrue(section.save_button.isEnabled())
        self.assertEqual(section.candidate(), pc.manual("proxy.example.org", "3128", same=False,
                                                        https_host="secure.example.org", https_port="3129",
                                                        bypass="localhost, *.corp.example"))
        self.choose(section, pc.AUTO)
        self.assertFalse(section.manual_box.isVisibleTo(self.w))
        self.assertFalse(section.save_button.isEnabled())
        section.pac.setText("wpad.example.org/proxy.pac")
        self.assertIn("begins with https:// or http://", section.problem.text())
        section.pac.setText("http://wpad.example.org/proxy.pac")
        self.assertIn("changed by anyone on the network", section.hint.text())
        self.assertTrue(section.save_button.isEnabled())
        self.assertEqual((self.runner.ran, self.file.exists()), ([], False), "typing writes nothing")
        section.discard_button.click()
        self.assertEqual(section.mode.currentText(), "Off")
        self.assertFalse(section.form.isVisibleTo(self.w))

    def test_saving_a_manual_proxy_writes_the_file_the_desktops_settings_and_the_session(self):
        section = self.open()
        self.choose(section, pc.MANUAL)
        section.http_host.setText("Proxy.Example.org")
        section.http_port.setText("3128")
        section.bypass.setText("localhost, 127.0.0.0/8, ::1, .corp.example")
        self.save(section)
        self.assertEqual(self.file.read_bytes(), pc.render_environment(OFFICE))
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(self.runner.of(G)[-1], ["set", SCHEMA, "mode", "'manual'"])
        self.assertEqual(len(self.runner.of(G)), 9)
        self.assertEqual(self.runner.of(S)[-1][:3], ["--user", "set-environment", f"http_proxy={HTTP}"])
        self.assertEqual(len(self.runner.of(D)), 1)
        self.assertEqual(self.cmd.privileged(), [], "no administrator, no helper")
        self.assertEqual(self.asked, [], "nothing was replaced, so nothing was asked")
        self.assertEqual(section.notice.message(), "Saved. Firefox and Thunderbird use it now; other programs when "
                                                   "they start after you sign in again.")
        self.assertEqual(section.master.description(), "On: a proxy you typed in")
        self.assertEqual(section.http_host.text(), "proxy.example.org", "shown as it was kept")
        self.assertEqual(section.bypass.text(), "localhost, 127.0.0.0/8, ::1, *.corp.example")
        self.assertFalse(section.save_button.isEnabled(), "nothing left to save")
        self.assertIn("after you sign in again; this session started without a proxy",
                      section.card.header.description())
        # The page opened again shows the setting from its file.
        again = self.window()
        other = self.section(again, "proxy", "proxy")
        self.assertEqual((other.mode.currentText(), other.http_host.text(), other.http_port.text()),
                         ("Manual", "proxy.example.org", "3128"))
        self.assertTrue(other.same.isChecked())

    def test_turning_it_off_removes_what_the_page_wrote(self):
        pc.apply(OFFICE, pc.Saved(), self.env, Runner())
        self.env.update(pc.environment(OFFICE))                  # the session started with the person's setting
        section = self.open()
        self.assertEqual(section.mode.currentText(), "Manual")
        self.assertEqual(section.card.header.description(), "Your setting is in effect in this session.")
        self.assertEqual(dict(section.values())["HTTP proxy"], HTTP)
        self.choose(section, pc.OFF)
        self.assertEqual(section.save_button.text(), "Turn Off")
        self.assertTrue(section.form.isVisibleTo(self.w))
        self.assertTrue(self.file.exists(), "not before the click")
        self.save(section)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.runner.of(G)[-1], ["reset", SCHEMA, "mode"])
        self.assertEqual(self.runner.of(S), [["--user", "unset-environment", "http_proxy", "https_proxy", "no_proxy",
                                              "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"]])
        self.assertIn("The proxy of this page is off.", section.notice.message())
        self.assertIn("A proxy is set for this session, not by a setting of this page that is on",
                      section.card.header.description())
        self.assertFalse(section.form.isVisibleTo(self.w))

    def test_a_proxy_from_elsewhere_is_shown_and_not_replaced_without_a_question(self):
        self.env.update({"http_proxy": "http://alice:s3cret@admin.example:8080", "NO_PROXY": "localhost,.example.org"})
        section = self.open()
        self.assertEqual(section.mode.currentText(), "Off")
        self.assertEqual(section.values(), [("HTTP proxy", "http://alice:***@admin.example:8080"),
                                            ("No proxy for", "localhost,.example.org")])
        self.assertTrue(section.card.is_expanded())
        self.assertIn("by your administrator (in /etc/environment, for example)", section.card.header.description())
        self.assertIn("does not change it", section.card.header.description())
        self.choose(section, pc.AUTO)
        section.pac.setText("https://wpad.example.org/proxy.pac")
        self.reply = False
        section.save_button.click()
        testing.process(50)
        self.assertEqual(self.asked[-1][0], "Use your own proxy instead?")
        self.assertIn("takes its place for your account", self.asked[-1][1])
        self.assertEqual((self.runner.ran, self.file.exists()), ([], False), "declined: nothing was written")
        self.reply = True
        self.save(section)
        self.assertEqual(self.saved_proxy(), PAC)
        self.assertEqual(self.runner.of(S), [["--user", "unset-environment", *pc.LOWER,
                                              *(name.upper() for name in pc.LOWER)],
                                             ["--user", "set-environment",
                                              "auto_proxy=https://wpad.example.org/proxy.pac"]])
        self.assertEqual(self.runner.of(D), [], "nothing of this page was there to empty")
        self.assertIn("Your setting is saved.", section.card.header.description())

    def saved_proxy(self) -> pc.Proxy:
        return pc.read(userfiles.config_dir(self.env)).proxy

    def test_a_file_settings_did_not_write_is_said_and_can_be_replaced_or_removed(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("http_proxy=http://me:secret@old.example:8080\n", encoding="utf-8")
        section = self.open()
        self.assertIn("holds something Settings did not write", section.notice.message())
        self.assertIn(str(self.file), section.notice.message())
        self.assertNotIn("secret", section.notice.message())
        self.assertEqual(section.mode.currentText(), "Off")
        self.assertEqual(section.save_button.text(), "Turn Off")
        self.assertTrue(section.save_button.isEnabled())
        self.save(section)
        self.assertFalse(self.file.exists())

    def test_a_failure_is_said_and_nothing_is_claimed(self):
        section = self.open()
        self.choose(section, pc.MANUAL)
        section.http_host.setText("proxy.example.org")
        section.http_port.setText("3128")
        (Path(self.env["HOME"]) / ".config").mkdir(parents=True, exist_ok=True)
        os.symlink("/nonexistent", self.file.parent)
        section.save_button.click()
        self.assertTrue(testing.wait_until(lambda: not section.busy, 10))
        self.assertIn("The proxy was not saved:", section.error.message())
        self.assertIn("symbolic link", section.error.message())
        self.assertEqual(self.runner.ran, [])
        self.assertEqual(section.master.description(), "Off: this page sets no proxy")
        self.assertTrue(section.save_button.isEnabled(), "what was typed is still there to save")
        os.unlink(self.file.parent)
        self.runner.refusing.add(G)
        self.save(section)
        self.assertEqual(self.saved_proxy(), pc.manual("proxy.example.org", "3128", bypass="localhost, 127.0.0.0/8, ::1"))
        self.assertIn("Saved. The desktop's own proxy settings could not be written", section.notice.message())

    def test_search_and_the_deep_link_find_the_page_by_its_settings(self):
        w = self.window("proxy")
        self.assertEqual(w.current_page(), "proxy")
        self.assertEqual(catalog.BY_KEY["proxy"].parent, "network")
        titles = {s.title: (s.page, s.section) for s in catalog.SETTINGS}
        self.assertEqual(titles["Set up a proxy"], ("proxy", "proxy"))
        self.assertEqual(titles["Automatic proxy configuration"], ("proxy", "proxy"))
        from boswas_control_center.ui import settings
        self.assertEqual(settings.section_id(connectivity.ProxySection), "proxy")
        entries = catalog.entries(settings.search_entries())
        for query in ("proxy", "manual proxy", "socks", "pac", "proxy script", "no proxy", "http_proxy",
                      "automatic proxy configuration", "bypass proxy"):
            found = [e for e in entries if e.page == "proxy" and
                     all(word in " ".join((e.title, *e.keywords)).casefold() for word in query.split())]
            self.assertTrue(found, query)
        # The internet troubleshooter's hint still leads here, and there is something to do here now.
        from boswas_control_center import troubleshoot
        source = Path(troubleshoot.__file__).read_text(encoding="utf-8")
        self.assertIn('or a proxy, or "\n                          "a firewall blocks the connection.", "proxy"))', source)

    def test_the_page_holds_at_every_text_size_with_everything_shown(self):
        """The form with every box, a problem and a note shown: the smallest window, up to 200 % text."""
        self.addCleanup(testing.set_text_scale, 100)
        for scale in (100, 150, 200):
            testing.set_text_scale(scale)
            self.env.update({"http_proxy": "http://alice:s3cret@admin-proxy.example.org:8080",
                             "no_proxy": "localhost,127.0.0.0/8,::1,.corp.example,.intra.example"})
            window = self.window()
            window.show()
            section = self.section(window, "proxy", "proxy")

            def manual() -> None:
                window.show_page("proxy")
                self.choose(section, pc.MANUAL)
                section.same.setChecked(False)
                section.http_host.setText("proxy.example.org")
                section.http_port.setText("3128")
                section.https_host.setText("alice:s3cret@secure.example.org")
                section.socks_host.setText("socks.example.org")
                section.card.set_expanded(True, animate=False)
                section.follows.set_expanded(True, animate=False)

            def automatic() -> None:
                self.choose(section, pc.AUTO)
                section.pac.setText("http://wpad.example.org/proxy.pac")

            lines = layoutcheck.survey(window, scale, sizes=(layoutcheck.SMALLEST, (1100, 720)), schemes=("dark",),
                                       states={"manual": manual, "automatic": automatic},
                                       settle=lambda: self.settle(window))
            self.assertEqual(lines, [], f"the Proxy page does not hold at {scale} % text")
            self.assertTrue(section.findChildren(QLineEdit))
            self.windows.remove(window)
            window.jobs.current = None
            window.close()
            window.deleteLater()
            pages.QCoreApplication.sendPostedEvents(None, pages.QEvent.Type.DeferredDelete)


def proxy_path(environ) -> str:
    return pc.environment_path(userfiles.config_dir(environ))


if __name__ == "__main__":
    unittest.main()
