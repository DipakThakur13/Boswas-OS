"""boswas dev (ADR-0092): doctor, setup and test."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import dev, main  # noqa: E402


class DoctorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.environ = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}

    def doctor(self, have=(), git=None, watches="524288"):
        return {c["id"]: c for c in dev.doctor(
            self.environ, version=lambda cmd, env: f"{cmd[0]} 1.0" if cmd[0] in have else None,
            git_config=lambda key, env: (git or {}).get(key, ""), read=lambda path: watches)}

    def test_what_is_missing_says_how_to_get_it(self):
        found = self.doctor(have=("git", "python3"))
        self.assertEqual(found["git"]["state"], "ok")
        self.assertEqual(found["git"]["fix"], "")
        self.assertEqual(found["cargo"]["state"], "missing")
        self.assertEqual(found["cargo"]["fix"], "boswas dev setup rust")
        self.assertEqual(found["podman"]["fix"], "boswas dev setup containers")
        self.assertEqual(found["git-identity"]["state"], "warn")
        self.assertEqual(found["ssh-key"]["state"], "warn")
        self.assertEqual(found["agent-claude"]["state"], "warn")
        self.assertEqual(found["agent-access"]["state"], "warn", "agents are off until the person says so")
        self.assertEqual(found["file-watches"]["state"], "ok")
        for check in found.values():
            self.assertIn(check["state"], ("ok", "warn", "missing"))
            self.assertEqual(bool(check["fix"]), check["state"] != "ok", check["id"])

    def test_identity_keys_and_watches(self):
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "id_ed25519.pub").write_text("ssh-ed25519 AAAA x\n")
        found = self.doctor(git={"user.name": "A", "user.email": "a@example.com"}, watches="8192\n")
        self.assertEqual(found["git-identity"]["state"], "ok")
        self.assertIn("A <a@example.com>", found["git-identity"]["detail"])
        self.assertEqual(found["ssh-key"]["state"], "ok")
        self.assertEqual(found["file-watches"]["state"], "warn")
        self.assertEqual(self.doctor(watches=None)["file-watches"]["state"], "warn")

    def test_every_preset_tool_has_a_preset(self):
        for _ident, _what, _command, preset in dev.TOOLS:
            self.assertTrue(preset is None or preset in dev.PRESETS)


class SetupTest(unittest.TestCase):
    def test_only_the_missing_packages_through_sysops(self):
        have = {"build-essential", "pkgconf"}
        self.assertEqual(dev.missing_packages(["c", "rust"], installed=lambda p: p in have),
                         ["clang", "cmake", "rustc", "cargo"])
        self.assertEqual(dev.missing_packages(["web"], installed=lambda p: True), [])
        with self.assertRaises(ValueError):
            dev.missing_packages(["cobol"], installed=lambda p: False)
        self.assertEqual(dev.setup_argv(["cargo"]), ["/usr/bin/pkexec", "/usr/libexec/boswas/sysops",
                                                     "apt-install", "cargo"])
        for _text, packages in dev.PRESETS.values():
            for package in packages:
                self.assertRegex(package, r"^[a-z0-9][a-z0-9.+-]+$")


class DetectTest(unittest.TestCase):
    def project(self, files: dict[str, str], executable=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            path = Path(tmp.name) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            if name in executable:
                path.chmod(0o755)
        return tmp.name

    def detect(self, files, executable=(), which=lambda name: None):
        found = dev.detect_tests(self.project(files, executable), which=which)
        return found and (found[0], found[1])

    def test_each_kind_of_project(self):
        self.assertEqual(self.detect({"Makefile": "all:\n\ttrue\ntest: all\n\t./t\n", "Cargo.toml": ""}),
                         ("make", ["make", "test"]))
        self.assertEqual(self.detect({"test.sh": "#!/bin/sh\n", "Cargo.toml": ""}, executable=("test.sh",)),
                         ("script", ["./test.sh"]))
        self.assertEqual(self.detect({"test.sh": "#!/bin/sh\n", "go.mod": ""})[0], "go", "not executable: not used")
        self.assertEqual(self.detect({"Cargo.toml": "", "Cargo.lock": ""}), ("cargo", ["cargo", "test", "--locked"]))
        self.assertEqual(self.detect({"package.json": json.dumps({"scripts": {"test": "jest"}})}),
                         ("npm", ["npm", "test"]))
        self.assertIsNone(self.detect({"package.json": json.dumps(
            {"scripts": {"test": "echo \"Error: no test specified\" && exit 1"}})}))
        self.assertIsNone(self.detect({"package.json": "{broken"}))
        self.assertEqual(self.detect({"go.mod": "module x\n"}), ("go", ["go", "test", "./..."]))
        self.assertEqual(self.detect({"pom.xml": ""})[0], "maven")
        self.assertEqual(self.detect({"pyproject.toml": "[tool.pytest.ini_options]\n"})[0], "pytest")
        self.assertEqual(self.detect({"pyproject.toml": "[project]\n"}, which=lambda n: "/usr/bin/pytest")[0], "pytest")
        self.assertEqual(self.detect({"tests/test_a.py": ""}),
                         ("unittest", ["python3", "-m", "unittest", "discover", "-s", "tests"]))
        self.assertIsNone(self.detect({"README.md": "hi"}))
        self.assertIsNone(self.detect({"Makefile": "all:\n\ttrue\n# test: not a target\n"}))

    def test_running_and_the_summary(self):
        project = self.project({"tests/test_ok.py": "import unittest\nclass T(unittest.TestCase):\n"
                                                    "    def test_x(self):\n        pass\n"})
        result = dev.run_tests({}, project, [sys.executable, "-m", "unittest", "discover", "-s", "tests"])
        self.assertTrue(result["passed"])
        self.assertIn("OK", result["output_tail"])
        result = dev.run_tests({}, project, ["no-such-test-runner-x"])
        self.assertEqual((result["exit_code"], result["passed"]), (127, False))
        long = "\n".join(f"line {i}" for i in range(5000))
        self.assertEqual(dev.tail(long).splitlines()[-1], "line 4999")
        self.assertLessEqual(len(dev.tail(long).splitlines()), dev.OUTPUT_TAIL_LINES)


class CommandLineTest(unittest.TestCase):
    def boswas(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_dry_runs_and_json(self):
        code, out, _ = self.boswas("dev", "test", "--json", "--dry-run", "--project", str(Path(__file__).parents[1]))
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertEqual((doc["command"], doc["runner"]), (["python3", "-m", "unittest", "discover", "-s", "tests"],
                                                           "unittest"))
        with tempfile.TemporaryDirectory() as empty:
            code, out, _ = self.boswas("dev", "test", "--json", "--project", empty)
            self.assertEqual(code, main.EXIT_USAGE)
            self.assertIsNone(json.loads(out)["runner"])
        code, out, _ = self.boswas("dev", "setup", "--json")
        self.assertEqual(set(json.loads(out)["presets"]), set(dev.PRESETS))
        with mock.patch.object(dev, "_installed", lambda p: False):
            code, out, _ = self.boswas("dev", "setup", "go", "--dry-run", "--json")
        self.assertEqual(json.loads(out)["would_install"], ["golang-go"])
        code, _out, err = self.boswas("dev", "setup", "cobol")
        self.assertEqual(code, main.EXIT_USAGE)


if __name__ == "__main__":
    unittest.main()
