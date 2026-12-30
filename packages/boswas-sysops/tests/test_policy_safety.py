"""The polkit policy matches the operation table; static guarantees of the code and data.

Least privilege: only runner.py starts processes (subprocess) or signals
them (os.killpg), always from an allowlisted absolute path, never through a
shell; nothing evaluates code; the polkit defaults follow the contract
(read-only: active session; everything else: administrator; never remote or
inactive sessions). Sources are LF-only and contain no invisible characters.
"""

from __future__ import annotations

import ast
import sys
import unicodedata
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sysops_fixtures  # noqa: E402,F401  (import path)

from boswas_sysops import HELPER_PATH, POLKIT_PREFIX, conffile, policy, runner  # noqa: E402
from boswas_sysops.cli import OPERATIONS  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1]
CODE = sorted((PACKAGE / "boswas_sysops").glob("*.py"))
SCRIPT = PACKAGE / "bin" / "sysops"
SCRIPTS = [SCRIPT, PACKAGE / "bin" / "disk-encryption", PACKAGE / "bin" / "agent-root", PACKAGE / "bin" / "agent-sysops",
           PACKAGE / "bin" / "update-resume"]
ALL = CODE + SCRIPTS
TESTS = sorted((PACKAGE / "tests").glob("*.py"))
DATA = [PACKAGE / "data" / "com.boswas.sysops.policy", PACKAGE / "data" / "apps.conf",
        PACKAGE / "data" / "disk-encryption.conf", PACKAGE / "man" / "boswas-sysops.8",
        *sorted((PACKAGE / "systemd").glob("*.service")), *sorted((PACKAGE / "systemd").glob("*.timer"))]
EXCLUDE_PREF = PACKAGE.parents[1] / "config" / "live-build" / "config" / "archives" / "boswas-exclude.pref.chroot"
CONTRACT = PACKAGE.parents[1] / "docs" / "architecture" / "platform-contracts.md"

CONTRACT_OPERATIONS = {
    "apt-refresh": "auth_admin_keep", "apt-upgrade": "auth_admin_keep", "apt-install": "auth_admin_keep",
    "apt-remove": "auth_admin_keep", "apt-install-local": "auth_admin_keep", "apt-clean": "auth_admin_keep",
    "update-pause": "auth_admin_keep", "update-resume": "auth_admin_keep",
    "journal-vacuum": "auth_admin_keep", "journal-read": "auth_admin_keep", "install-file": "auth_admin",
    "restore-file": "auth_admin",
    "firmware-report": "yes", "flatpak-remote-enable": "auth_admin_keep",
    "flatpak-remote-disable": "auth_admin_keep", "android-runtime-install": "auth_admin_keep",
    "android-runtime-remove": "auth_admin_keep", "android-init": "auth_admin_keep",
    "android-update": "auth_admin_keep", "android-repair": "auth_admin_keep", "android-service": "yes",
    "realm-discover": "yes", "realm-status": "yes", "realm-join": "auth_admin_keep", "realm-leave": "auth_admin_keep",
    "realm-permit": "auth_admin_keep", "switch-user": "yes",
    # Device encryption. Showing the recovery key asks for a fresh authentication every time.
    "tpm-status": "yes", "tpm-enroll": "auth_admin_keep", "tpm-reseal": "auth_admin_keep",
    "recovery-key-rotate": "auth_admin_keep", "recovery-key-show": "auth_admin",
}
FORBIDDEN_MODULES = {"multiprocessing", "pty", "pexpect", "ctypes", "pickle", "shelve", "marshal", "importlib",
                     "runpy", "code", "codeop", "asyncio", "socket", "urllib", "http", "ftplib", "webbrowser"}
FORBIDDEN_OS = {"system", "popen", "fork", "forkpty", "execv", "execve", "execl", "execle", "execlp", "execlpe",
                "execvp", "execvpe", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp",
                "spawnvpe", "posix_spawn", "posix_spawnp", "kill", "killpg", "setuid", "seteuid", "setgid", "putenv",
                "chdir", "chroot"}
FORBIDDEN_BUILTINS = {"eval", "exec", "compile", "__import__", "breakpoint"}
FORBIDDEN_TEXT = ("shell=True", "os.system", "os.popen", "--allow-unauthenticated", "--allow-insecure",
                  "--allow-downgrades", "--allow-remove-essential", "--allow-change-held-packages", "--force-yes",
                  "AllowUnauthenticated=true", "trusted=yes", "-s GAPPS", '"GAPPS"', "dist-upgrade", "full-upgrade",
                  "--force-all", "--force-depends", "--force-overwrite")


def tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def rel(path: Path) -> str:
    return str(path.relative_to(PACKAGE)).replace("\\", "/")


class PolkitPolicyTest(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(PACKAGE / "data" / "com.boswas.sysops.policy").getroot()
        self.actions = self.root.findall("action")

    def test_operations_match_the_contract(self):
        self.assertEqual(set(OPERATIONS), set(CONTRACT_OPERATIONS))
        if CONTRACT.exists():
            text = CONTRACT.read_text(encoding="utf-8")
            for name in OPERATIONS:
                self.assertIn(f"`{name}`", text)

    def test_one_action_per_operation(self):
        ids = [a.get("id") for a in self.actions]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sorted(ids), sorted(POLKIT_PREFIX + name for name in OPERATIONS))
        self.assertEqual(self.root.findtext("vendor"), "Boswas Group")

    def test_annotations_and_defaults(self):
        argv1 = []
        for action in self.actions:
            name = action.get("id")[len(POLKIT_PREFIX):]
            annotations = {a.get("key"): a.text for a in action.findall("annotate")}
            self.assertEqual(annotations, {"org.freedesktop.policykit.exec.path": HELPER_PATH,
                                           "org.freedesktop.policykit.exec.argv1": name})
            argv1.append(name)
            defaults = action.find("defaults")
            self.assertEqual(defaults.findtext("allow_any"), "no", name)
            self.assertEqual(defaults.findtext("allow_inactive"), "no", name)
            self.assertEqual(defaults.findtext("allow_active"), CONTRACT_OPERATIONS[name], name)
            self.assertEqual(defaults.findtext("allow_active") == "yes", OPERATIONS[name].read_only, name)
            self.assertEqual(action.findtext("description"), OPERATIONS[name].description)
            self.assertEqual(action.findtext("message"), OPERATIONS[name].message)
        self.assertEqual(len(argv1), len(set(argv1)))


class PolicyDataTest(unittest.TestCase):
    def test_apps_conf_defaults(self):
        values = conffile.parse((PACKAGE / "data" / "apps.conf").read_text(encoding="utf-8"))
        self.assertEqual(values, {"LOCAL_DEB": "allow", "FLATPAK_REMOTES": "flathub", "ANDROID_RUNTIME": "allow"})
        self.assertEqual(values, policy.DEFAULTS)
        for remote in values["FLATPAK_REMOTES"].split():
            self.assertTrue((PACKAGE / "data" / "flatpak-remotes" / f"{remote}.flatpakrepo").is_file(), remote)

    def test_excluded_packages_match_the_image_build(self):
        if not EXCLUDE_PREF.exists():
            self.skipTest("the image configuration is not part of this source tree")
        names = set()
        for line in EXCLUDE_PREF.read_text(encoding="utf-8").splitlines():
            if line.startswith("Package:"):
                for entry in line.split(":", 1)[1].split():
                    # A pin without ":any" covers only amd64: the i386 package
                    # of a Multi-Arch: foreign program would still come in.
                    self.assertTrue(entry.endswith(":any"), entry)
                    names.add(entry.removesuffix(":any"))
        self.assertEqual(names, set(policy.EXCLUDED))

    def test_protected(self):
        for name in ("boswas-os", "boswas-sysops", "linux-image-6.12.111+deb13-amd64", "grub-efi-amd64-signed",
                     "shim-signed", "cryptsetup", "cryptsetup-initramfs", "systemd", "dpkg", "apt", "sudo:amd64"):
            self.assertTrue(policy.protected_by_name(name), name)
        for name in ("vim", "firefox-esr", "linux-headers-amd64", "libcryptsetup12", "aptitude"):
            self.assertFalse(policy.protected_by_name(name), name)


class SafetyTest(unittest.TestCase):
    def test_code_was_found(self):
        self.assertGreaterEqual(len(CODE), 15)

    def test_only_runner_imports_subprocess(self):
        users = []
        for path in ALL:
            for node in ast.walk(tree(path)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
                if any(name.split(".")[0] == "subprocess" for name in names):
                    users.append(rel(path))
        # agent-root (ADR-0078) is the one other: it runs the command an AI agent asked for, after the
        # administrator allowed it in polkit's prompt; test_agent_root_is_kept_apart keeps it narrow.
        self.assertEqual(users, ["boswas_sysops/agentroot.py", "boswas_sysops/runner.py"])

    def test_no_shell_no_evaluation_no_forbidden_calls(self):
        for path in ALL:
            in_runner = path.name in ("runner.py", "agentroot.py")
            for node in ast.walk(tree(path)):
                if isinstance(node, ast.keyword) and node.arg == "shell":
                    self.fail(f"{rel(path)}:{node.value.lineno} passes shell=")
                if isinstance(node, ast.Name):
                    self.assertNotIn(node.id, FORBIDDEN_BUILTINS, f"{rel(path)}:{node.lineno}")
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                    allowed = {"killpg"} if in_runner else set()
                    self.assertNotIn(node.attr, FORBIDDEN_OS - allowed, f"{rel(path)}:{node.lineno} os.{node.attr}")
                if isinstance(node, ast.Import) or (isinstance(node, ast.ImportFrom) and node.level == 0):
                    modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for module in modules:
                        self.assertNotIn(module.split(".")[0], FORBIDDEN_MODULES, f"{rel(path)} imports {module}")

    def test_agent_root_is_kept_apart(self):
        # The operations of boswas-sysops never reach agent-root's arbitrary command: nothing imports it but
        # its own program, /usr/libexec/boswas/agent-root, which pkexec starts under its own polkit action.
        for path in ALL:
            if path.name in ("agentroot.py", "agent-root"):
                continue
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("agentroot", source, rel(path))
        source = (PACKAGE / "boswas_sysops" / "agentroot.py").read_text(encoding="utf-8")
        parsed = ast.parse(source)
        calls = [n for n in ast.walk(parsed) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"]
        self.assertEqual([c.func.attr for c in calls], ["Popen"], "one place starts the command")
        keywords = {k.arg: ast.unparse(k.value) for k in calls[0].keywords}
        self.assertEqual(ast.unparse(calls[0].args[0]), "argv", "a list, never a shell line")
        self.assertEqual(keywords["stdin"], "subprocess.DEVNULL")
        self.assertEqual(keywords["env"], "dict(ENVIRONMENT)")
        self.assertEqual(keywords["cwd"], "'/'")
        self.assertNotIn("shell", keywords)
        program = (PACKAGE / "bin" / "agent-root").read_text(encoding="utf-8")
        self.assertTrue(program.startswith("#!/usr/bin/python3 -IB\n"))
        # Its polkit action: the administrator every time, nothing for remote or inactive sessions.
        import xml.etree.ElementTree as ET
        policy = ET.parse(PACKAGE / "data" / "com.boswas.agent.policy").getroot()
        actions = [a for a in policy.findall("action") if a.get("id") == "com.boswas.agent.root-command"]
        self.assertEqual(len(actions), 1)
        defaults = actions[0].find("defaults")
        self.assertEqual((defaults.findtext("allow_any"), defaults.findtext("allow_inactive"),
                          defaults.findtext("allow_active")), ("no", "no", "auth_admin"))
        annotations = {a.get("key"): a.text for a in actions[0].findall("annotate")}
        self.assertEqual(annotations, {"org.freedesktop.policykit.exec.path": "/usr/libexec/boswas/agent-root"})
        self.assertIn("$(command_line)", actions[0].findtext("message"), "the prompt shows the command")

    def test_agent_actions_match_the_operations(self):
        # ADR-0088: each operation an AI agent may ask for has an action of its own for agent-sysops, with the
        # defaults of Control Center's, a prompt that says an AI agent asks and shows the command line; none for
        # the operations that show or take a secret.
        from boswas_sysops import AGENT_HELPER_PATH, AGENT_POLKIT_PREFIX
        from boswas_sysops.cli import AGENT_REFUSED
        agent = {a.get("id"): a for a in ET.parse(PACKAGE / "data" / "com.boswas.agent.policy").getroot()
                 .findall("action") if a.get("id").startswith(AGENT_POLKIT_PREFIX)}
        from boswas_sysops.cli import AGENT_OPERATIONS
        self.assertEqual(set(agent), {AGENT_POLKIT_PREFIX + n for n in OPERATIONS if n not in AGENT_REFUSED}
                         | {AGENT_POLKIT_PREFIX + n for n in AGENT_OPERATIONS})
        # ... nor for the one that holds security updates back for weeks. Turning them on again has an action.
        from boswas_sysops.cli import AGENT_SECRETS, AGENT_WEAKENING
        self.assertEqual(AGENT_SECRETS, {"recovery-key-show", "realm-join"})
        self.assertEqual(AGENT_WEAKENING, {"update-pause"})
        self.assertEqual(AGENT_REFUSED, {"recovery-key-show", "realm-join", "update-pause"})
        self.assertNotIn(AGENT_POLKIT_PREFIX + "update-pause", agent)
        self.assertIn(AGENT_POLKIT_PREFIX + "update-resume", agent)
        # Plans (ADR-0097): approving asks every time and shows the plan; showing and cancelling need nothing.
        plan_defaults = {"plan-approve": "auth_admin", "plan-status": "yes", "plan-cancel": "yes"}
        self.assertEqual(set(AGENT_OPERATIONS), set(plan_defaults))
        self.assertFalse(set(AGENT_OPERATIONS) & set(OPERATIONS), "agent-sysops only")
        for name, default in plan_defaults.items():
            action = agent[AGENT_POLKIT_PREFIX + name]
            defaults = action.find("defaults")
            self.assertEqual((defaults.findtext("allow_any"), defaults.findtext("allow_inactive"),
                              defaults.findtext("allow_active")), ("no", "no", default), name)
            self.assertEqual(AGENT_OPERATIONS[name].read_only, default == "yes", name)
            self.assertIn("$(command_line)", action.findtext("message"))
        for name in set(OPERATIONS) - AGENT_REFUSED:
            action = agent[AGENT_POLKIT_PREFIX + name]
            defaults = action.find("defaults")
            self.assertEqual((defaults.findtext("allow_any"), defaults.findtext("allow_inactive"),
                              defaults.findtext("allow_active")), ("no", "no", CONTRACT_OPERATIONS[name]), name)
            annotations = {a.get("key"): a.text for a in action.findall("annotate")}
            self.assertEqual(annotations, {"org.freedesktop.policykit.exec.path": AGENT_HELPER_PATH,
                                           "org.freedesktop.policykit.exec.argv1": name})
            message = action.findtext("message")
            self.assertTrue(message.startswith("An AI agent asks to "), name)
            self.assertIn("$(command_line)", message)
        program = (PACKAGE / "bin" / "agent-sysops").read_text(encoding="utf-8")
        self.assertTrue(program.startswith("#!/usr/bin/python3 -IB\n"))
        self.assertIn("main(agent=True)", program)
        rules = (PACKAGE / "debian" / "rules").read_text(encoding="utf-8")
        self.assertIn(f"bin/agent-sysops $(PKG){AGENT_HELPER_PATH}", rules)

    def test_runner_checks_every_command(self):
        source = (PACKAGE / "boswas_sysops" / "runner.py").read_text(encoding="utf-8")
        parsed = ast.parse(source)
        calls = [n for n in ast.walk(parsed) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"]
        self.assertEqual(sorted(c.func.attr for c in calls), ["Popen", "run"])
        for call in calls:
            self.assertEqual(ast.unparse(call.args[0]), "command")
            keywords = {k.arg: ast.unparse(k.value) for k in call.keywords}
            self.assertNotIn("shell", keywords)
            if call.func.attr == "run":
                # /dev/null, or a secret for `realm join` and the disk commands of KEYED only: _stdin() decides
                # and refuses everything else; key pipes come only from _key_pipes() (cryptsetup luksAddKey).
                self.assertEqual(keywords.get(None), "stdin")
                self.assertNotIn("stdin", keywords)
                self.assertNotIn("input", keywords)
                self.assertEqual(keywords.get("pass_fds"), "tuple(pass_fds)")
            else:
                self.assertEqual(keywords.get("stdin"), "subprocess.DEVNULL")
            self.assertEqual(keywords.get("env"), "dict(SAFE_ENV)")
        functions = {n.name: ast.get_source_segment(source, n) for n in ast.walk(parsed) if isinstance(n, ast.FunctionDef)}
        for name in ("run", "stream"):
            self.assertIn("_check(command)", functions[name])
        self.assertIn("stdin = _stdin(command, secret)", functions["run"])
        self.assertIn("command, pass_fds, opened = _key_pipes(command, tuple(keys))", functions["run"])
        self.assertIn('command[:2] != [EXECUTABLES["cryptsetup"], "luksAddKey"]', functions["_key_pipes"])
        self.assertIn("if _keyed(command):", functions["_stdin"])
        self.assertIn('command[:2] != [EXECUTABLES["realm"], "join"]', functions["_stdin"])
        self.assertIn("command[0] not in ALLOWED_PATHS", functions["_check"])

    def test_programs_are_named_literally(self):
        for path in CODE:
            for node in ast.walk(tree(path)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "argv":
                    first = node.args[0]
                    self.assertIsInstance(first, ast.Constant, f"{rel(path)}:{node.lineno}")
                    self.assertIn(first.value, runner.EXECUTABLES, f"{rel(path)}:{node.lineno}")

    def test_forbidden_text(self):
        for path in ALL + DATA:
            text = path.read_text(encoding="utf-8")
            for token in FORBIDDEN_TEXT:
                self.assertNotIn(token, text, f"{rel(path)} contains {token!r}")

    def test_entry_script_ignores_the_environment(self):
        for script in SCRIPTS:
            first = script.read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(first, "#!/usr/bin/python3 -IB", script.name)

    def test_no_invisible_characters_and_lf_only(self):
        for path in ALL + TESTS + DATA + [PACKAGE / "debian" / "control", PACKAGE / "debian" / "rules",
                                          PACKAGE / "debian" / "changelog"]:
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw, f"{rel(path)} has CR line endings")
            self.assertTrue(raw.endswith(b"\n"), f"{rel(path)} does not end with a newline")
            for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
                for char in line:
                    if char == "\t" and path.name == "rules":      # make recipes
                        continue
                    category = unicodedata.category(char)
                    self.assertFalse(category in ("Cc", "Cf", "Co", "Cs"), f"{rel(path)}:{number} has {char!r}")


if __name__ == "__main__":
    unittest.main()
