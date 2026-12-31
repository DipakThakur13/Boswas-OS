"""Static guarantees of the Compatibility Manager's code.

The GUI is a front end only: it must never start a process (Wine,
bubblewrap, the WinCompat command or anything else) and never read or write
application, policy, catalog or Wine files. Everything goes through the two
local sockets in backend.py. These tests read the source and fail when that
boundary is crossed.

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
REPOSITORY = PACKAGE.parents[1]
CODE = sorted((PACKAGE / "boswas_manager").rglob("*.py"))
SCRIPTS = [PACKAGE / "bin" / "boswas-compat-manager"]
ALL = CODE + SCRIPTS

FORBIDDEN_MODULES = {"subprocess", "multiprocessing", "pty", "pexpect", "webbrowser", "shutil", "glob", "pathlib",
                     "ctypes", "socket", "asyncio", "signal", "tempfile", "sqlite3", "io", "codecs", "fcntl",
                     "pickle", "shelve", "dbm", "importlib", "runpy", "code", "commands", "popen2"}
FORBIDDEN_OS = {"system", "popen", "fork", "forkpty", "execv", "execve", "execl", "execle", "execlp", "execlpe",
                "execvp", "execvpe", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp",
                "spawnvpe", "posix_spawn", "posix_spawnp", "startfile", "kill", "killpg", "listdir", "scandir",
                "walk", "remove", "unlink", "rename", "renames", "replace", "rmdir", "removedirs", "makedirs",
                "mkdir", "chmod", "chown", "lchown", "symlink", "link", "open", "fdopen", "truncate", "getenv",
                "putenv", "chdir", "access", "stat", "lstat", "readlink", "expanduser", "expandvars", "exists",
                "isfile", "isdir", "getsize"}
FORBIDDEN_NAMES = {"QProcess", "QDesktopServices", "QFileSystemWatcher", "QDir", "QFile", "QSaveFile", "QSettings",
                   "QLibrary", "QPluginLoader", "QTemporaryFile", "QTemporaryDir", "QLockFile", "QStandardPaths",
                   "Popen"}
# Builtins that run code; only bare names count (dialog.exec() and re.compile are fine).
FORBIDDEN_BUILTINS = {"eval", "exec", "compile", "__import__", "breakpoint"}
FORBIDDEN_TEXT = ("subprocess", "os.system", "os.popen", "QProcess", "Popen", "startDetached", "bwrap",
                  "boswas-winapp", "/etc/boswas", "/var/lib/boswas", "XDG_DATA_HOME", "expanduser", "Path.home",
                  "/usr/bin/wine", "/usr/lib/wine", "wineserver", "wine64", "wineboot", "winecfg", "msiexec")
WINE_COMMAND = re.compile(r"^(?:/\S*/)?wine(?:64|server|boot|cfg|-preloader)?(?:\s|$)")
USER_DATA = ".local/share/boswas"


def tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def rel(path: Path) -> str:
    return str(path.relative_to(PACKAGE)).replace("\\", "/")


class NoProcessesTest(unittest.TestCase):
    def test_code_was_found(self):
        self.assertGreaterEqual(len(CODE), 10)
        self.assertIn("boswas_manager/backend.py", [rel(p) for p in CODE])

    def test_no_forbidden_imports(self):
        for path in ALL:
            for node in ast.walk(tree(path)):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module]
                    names += [f"{node.module}.{alias.name}" for alias in node.names]
                for name in names:
                    self.assertNotIn(name.split(".")[0], FORBIDDEN_MODULES, f"{rel(path)} imports {name}")
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        self.assertNotIn(alias.name, FORBIDDEN_NAMES, f"{rel(path)} imports {alias.name}")

    def test_no_process_or_file_apis(self):
        for path in ALL:
            for node in ast.walk(tree(path)):
                if isinstance(node, ast.Name):
                    self.assertNotIn(node.id, FORBIDDEN_NAMES | FORBIDDEN_BUILTINS,
                                     f"{rel(path)}:{node.lineno} uses {node.id}")
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, FORBIDDEN_NAMES, f"{rel(path)}:{node.lineno} uses .{node.attr}")
                    base = node.value
                    if isinstance(base, ast.Name) and base.id == "os":
                        self.assertNotIn(node.attr, FORBIDDEN_OS, f"{rel(path)}:{node.lineno} uses os.{node.attr}")
                    if isinstance(base, ast.Attribute) and base.attr == "path" and isinstance(base.value, ast.Name) \
                            and base.value.id == "os":
                        self.assertNotIn(node.attr, FORBIDDEN_OS, f"{rel(path)}:{node.lineno} uses os.path.{node.attr}")

    def test_forbidden_text(self):
        for path in ALL:
            text = path.read_text(encoding="utf-8")
            for token in FORBIDDEN_TEXT:
                self.assertFalse(token in text, f"{rel(path)} contains {token!r}")

    def test_no_wine_command_strings(self):
        for path in ALL:
            for node in ast.walk(tree(path)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    value = node.value.strip()
                    if value != "wine":                   # the runtime status key, not a command
                        self.assertIsNone(WINE_COMMAND.match(value), f"{rel(path)}:{node.lineno} {node.value!r}")

    def test_no_home_lookups(self):
        for path in ALL:
            for node in ast.walk(tree(path)):
                if isinstance(node, ast.Constant) and node.value in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
                    self.fail(f"{rel(path)}:{node.lineno} reads {node.value}")


class NoFilesTest(unittest.TestCase):
    def test_user_data_path_only_as_a_display_label(self):
        """~/.local/share/boswas appears once: the abbreviated location shown on the Overview tab."""
        hits = []
        for path in ALL:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if USER_DATA in line:
                    hits.append((rel(path), line.strip()))
        self.assertEqual(hits, [("boswas_manager/viewmodel.py", 'PREFIX_DISPLAY_ROOT = "~/.local/share/boswas/wine"')])

    def test_open_only_for_a_user_chosen_export(self):
        found = []
        for path in ALL:
            parsed = tree(path)
            owners: dict[int, str] = {}
            for function in ast.walk(parsed):        # breadth first: inner functions overwrite outer ones
                if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for node in ast.walk(function):
                        owners[id(node)] = function.name
            for node in ast.walk(parsed):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                    found.append((rel(path), owners.get(id(node)), node))
        self.assertEqual([(f[0], f[1]) for f in found], [("boswas_manager/ui/common.py", "export_text")])
        mode = found[0][2].args[1]
        self.assertIsInstance(mode, ast.Constant)
        self.assertEqual(mode.value, "w")

    def test_export_is_reached_only_from_a_save_dialog(self):
        users = [rel(p) for p in CODE if "export_text(" in p.read_text(encoding="utf-8")
                 and not p.name == "common.py"]
        self.assertEqual(users, ["boswas_manager/ui/details.py"])
        details = (PACKAGE / "boswas_manager" / "ui" / "details.py").read_text(encoding="utf-8")
        self.assertIn("QFileDialog.getSaveFileName", details)


class BackendBoundaryTest(unittest.TestCase):
    SESSION = {"apps.list", "apps.status", "apps.inspect", "apps.install", "apps.upgrade", "apps.repair",
               "apps.remove", "apps.launch", "apps.stop", "apps.logs", "apps.clear_logs", "catalog.list",
               "system.status", "jobs.get", "jobs.list", "events.list"}
    AGENT = {"agent.status", "policy.status", "commands.list"}

    def calls(self, method: str) -> set[str]:
        found = set()
        for node in ast.walk(tree(PACKAGE / "boswas_manager" / "backend.py")):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == method:
                first = node.args[0]
                self.assertIsInstance(first, ast.Constant, f"{method} must name its operation literally")
                found.add(first.value)
        return found

    def test_session_operations(self):
        self.assertEqual(self.calls("_session_call"), self.SESSION)

    def test_device_agent_is_read_only(self):
        self.assertEqual(self.calls("_agent_call"), self.AGENT)
        source = (PACKAGE / "boswas_manager" / "backend.py").read_text(encoding="utf-8")
        self.assertIn('AGENT_OPERATIONS = frozenset({"agent.status", "policy.status", "commands.list"})', source)

    def test_only_the_backend_talks_to_sockets(self):
        for path in CODE:
            text = path.read_text(encoding="utf-8")
            if path.name != "backend.py":
                self.assertNotIn("ApiClient", text, rel(path))
                self.assertNotIn("localapi", text, rel(path))

    def test_no_permission_editing_api(self):
        source = (PACKAGE / "boswas_manager" / "backend.py").read_text(encoding="utf-8")
        methods = {n.name for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)
                   and not n.name.startswith("_")}
        self.assertEqual(methods, {"session_socket_path", "list_apps", "app_status", "inspect", "install", "upgrade",
                                   "repair", "remove", "job", "jobs", "launch", "stop", "logs", "clear_logs",
                                   "catalog", "system_status", "events", "agent_status", "policy_status",
                                   "remote_commands"})
        for path in CODE:
            text = path.read_text(encoding="utf-8").casefold()
            for word in ("set_permission", "grant_permission", "set_policy", "policy.set", "unlisted_apps=allow"):
                self.assertNotIn(word, text, rel(path))

    def test_viewmodel_and_backend_have_no_qt(self):
        for name in ("viewmodel.py", "backend.py", "__init__.py"):
            for node in ast.walk(tree(PACKAGE / "boswas_manager" / name)):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for module in modules:
                        self.assertFalse(module.startswith("PySide"), f"{name} imports {module}")


class SourceHygieneTest(unittest.TestCase):
    def test_no_invisible_characters(self):
        """No control, format (bidirectional) or odd space characters hide in the shipped sources."""
        shipped = ALL + sorted((PACKAGE / "data").iterdir()) + [PACKAGE / "man" / "boswas-compat-manager.1"]
        for path in shipped:
            for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
                for ch in line:
                    category = unicodedata.category(ch)
                    hidden = category in ("Cc", "Cf") or (category == "Zs" and ch != " ")
                    self.assertFalse(hidden, f"{rel(path)}:{number} contains U+{ord(ch):04X}")


class DataFilesTest(unittest.TestCase):
    @staticmethod
    def entries(path: Path) -> dict[str, dict[str, str]]:
        groups: dict[str, dict[str, str]] = {}
        current = None
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("[") and line.endswith("]"):
                current = groups.setdefault(line[1:-1], {})
            elif "=" in line and current is not None:
                key, _, value = line.partition("=")
                current[key] = value
        return groups

    def test_application_entry(self):
        entry = self.entries(PACKAGE / "data" / "com.boswas.CompatibilityManager.desktop")["Desktop Entry"]
        self.assertEqual(entry["Name"], "Boswas Compatibility Manager")
        self.assertEqual(entry["GenericName"], "Windows Application Manager")
        self.assertEqual(entry["Exec"], "boswas-compat-manager")
        self.assertEqual(entry["Icon"], "boswas-compat-manager")
        self.assertEqual(entry["Terminal"], "false")
        self.assertEqual(entry["Categories"], "System;Settings;")
        self.assertNotIn("MimeType", entry)           # "Run with Boswas" stays the default handler

    INSTALL_ENTRY = "com.boswas.CompatibilityManager.Install.desktop"
    RUN_ENTRY = "boswas-winapp-install.desktop"          # "Run with Boswas" (boswas-compat)
    INSTALLER_TYPES = ["application/x-msdownload", "application/x-ms-dos-executable",
                       "application/vnd.microsoft.portable-executable", "application/x-msi"]

    def test_install_entry(self):
        """What Boswas Files and other file managers offer under "Open with" for .exe and .msi files."""
        groups = self.entries(PACKAGE / "data" / self.INSTALL_ENTRY)
        self.assertEqual(list(groups), ["Desktop Entry"])
        entry = groups["Desktop Entry"]
        self.assertEqual(entry["Type"], "Application")
        self.assertEqual(entry["Name"], "Install with Boswas Compatibility Manager")
        self.assertEqual(entry["Exec"], "boswas-compat-manager --install %f")
        self.assertEqual(entry["NoDisplay"], "true")                 # not a second entry in the application menu
        self.assertEqual(entry["Terminal"], "false")
        self.assertEqual(entry["Icon"], "boswas-compat-manager")
        self.assertEqual(entry["MimeType"], ";".join(self.INSTALLER_TYPES) + ";")
        for key in entry:
            self.assertFalse(key.startswith("X-KDE"), key)

    def test_no_service_menu_is_shipped(self):
        """The Dolphin context menu entry left with Dolphin."""
        self.assertFalse((PACKAGE / "data" / "boswas-compat-manager-install.desktop").exists())
        for path in sorted((PACKAGE / "data").glob("*.desktop")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("Type=Service", text, path.name)
            self.assertNotIn("KonqPopupMenu", text, path.name)
        rules = (PACKAGE / "debian" / "rules").read_text(encoding="utf-8")
        self.assertNotIn("servicemenus", rules)
        self.assertNotIn("/kio/", rules)
        for name in (self.INSTALL_ENTRY, "boswas-mimeapps.list"):
            self.assertIn(f"data/{name}", rules)
            self.assertIn(f"/usr/share/applications/{name}", rules)

    def test_install_entry_is_valid(self):
        validate = shutil.which("desktop-file-validate")
        if validate is None:
            self.skipTest("desktop-file-validate is not installed")
        for name in (self.INSTALL_ENTRY, "com.boswas.CompatibilityManager.desktop"):
            result = subprocess.run([validate, str(PACKAGE / "data" / name)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("error", (result.stdout + result.stderr).lower())

    def test_run_with_boswas_stays_the_default(self):
        """Opening a Windows program keeps meaning "Run with Boswas", however a default is looked up.

        update-desktop-database writes the entries of a type in the order of
        their file names, and xdg-mime and GLib take the first when no list
        names a default: the entry here sorts after "Run with Boswas". Boswas
        Files orders by name instead, so the package also ships the default.
        """
        self.assertGreater(self.INSTALL_ENTRY, self.RUN_ENTRY)
        defaults = self.entries(PACKAGE / "data" / "boswas-mimeapps.list")
        self.assertEqual(list(defaults), ["Default Applications"])
        self.assertEqual(defaults["Default Applications"],
                         {mime: self.RUN_ENTRY for mime in self.INSTALLER_TYPES})
        other = REPOSITORY / "compatibility" / "desktop" / self.RUN_ENTRY
        if not other.is_file():
            self.skipTest("boswas-compat is not in this tree")
        run = self.entries(other)["Desktop Entry"]
        self.assertEqual(run["Name"], "Run with Boswas")
        # Every type "Run with Boswas" opens has its default named, and the new entry declares no other type.
        self.assertEqual(sorted(filter(None, run["MimeType"].split(";"))), sorted(self.INSTALLER_TYPES))

    def test_boswas_files_opens_with_run_and_offers_install(self):
        """The application index of Boswas Files, on the two entries as they are installed."""
        apps = REPOSITORY / "packages" / "boswas-apps"
        other = REPOSITORY / "compatibility" / "desktop" / self.RUN_ENTRY
        if not (apps / "boswas_apps" / "files" / "desktopapps.py").is_file() or not other.is_file():
            self.skipTest("Boswas Files or boswas-compat is not in this tree")
        sys.path.insert(0, str(apps))
        try:
            from boswas_apps.files import desktopapps
        finally:
            sys.path.remove(str(apps))
        with tempfile.TemporaryDirectory() as tmp:
            applications = Path(tmp) / "applications"
            applications.mkdir()
            for source in (other, PACKAGE / "data" / self.INSTALL_ENTRY, PACKAGE / "data" / "boswas-mimeapps.list",
                           PACKAGE / "data" / "com.boswas.CompatibilityManager.desktop"):
                shutil.copy(source, applications / source.name)
            shipped = desktopapps.AppIndex(app_dirs=[str(applications)],
                                           list_files=[str(applications / "boswas-mimeapps.list")]).load()
            for mime in self.INSTALLER_TYPES:
                with self.subTest(mime=mime):
                    self.assertEqual(shipped.default_for([mime]).app_id, self.RUN_ENTRY)
                    self.assertEqual([app.app_id for app in shipped.apps_for([mime])],
                                     [self.RUN_ENTRY, self.INSTALL_ENTRY])
            install = shipped.apps[self.INSTALL_ENTRY]
            self.assertTrue(install.no_display)
            self.assertNotIn(install, shipped.visible_apps())
            self.assertEqual(desktopapps.expand_exec(install, ["/home/me/Downloads/set up.exe"]),
                             [["boswas-compat-manager", "--install", "/home/me/Downloads/set up.exe"]])
            # Without the list of defaults Files would take the first name, which is why it is shipped.
            bare = desktopapps.AppIndex(app_dirs=[str(applications)], list_files=[]).load()
            self.assertEqual(bare.default_for([self.INSTALLER_TYPES[0]]).app_id, self.INSTALL_ENTRY)
            # The user's own choice comes first.
            own = Path(tmp) / "mimeapps.list"
            own.write_text(f"[Default Applications]\napplication/x-msi={self.INSTALL_ENTRY}\n", encoding="utf-8")
            chosen = desktopapps.AppIndex(app_dirs=[str(applications)],
                                          list_files=[str(own), str(applications / "boswas-mimeapps.list")]).load()
            self.assertEqual(chosen.default_for(["application/x-msi"]).app_id, self.INSTALL_ENTRY)
            self.assertEqual(chosen.default_for(["application/x-msdownload"]).app_id, self.RUN_ENTRY)

    def test_icon_is_self_contained(self):
        """The icon the package installs into hicolor, for a desktop with another icon theme: Boswas Prism's
        drawing of the same name (ADR-0106), in the palette and with nothing of the earlier looks."""
        svg = (PACKAGE / "data" / "boswas-compat-manager.svg").read_text(encoding="utf-8")
        self.assertIn("#C6A1FF", svg)                     # Pastel Indigo (desktop/ui/tokens.json)
        self.assertIn("#18181B", svg)                     # Carbon Black, the outline
        for old in ("#EBC786", "#080C16", "#39FF14"):     # the gold, the navy and the green of the earlier looks
            self.assertNotIn(old, svg.upper())
        self.assertNotIn("href", svg)
        self.assertNotIn("<script", svg)
        self.assertNotIn("<image", svg)
        prism = PACKAGE.parents[1] / "desktop/icons/Boswas-Prism/scalable/apps/boswas-compat-manager.svg"
        if prism.is_file():                               # not in a staged package build
            self.assertEqual(svg, prism.read_text(encoding="utf-8"),
                             "copy Boswas Prism's drawing again: desktop/icons/tools/build_prism.py changed it")


if __name__ == "__main__":
    unittest.main()
