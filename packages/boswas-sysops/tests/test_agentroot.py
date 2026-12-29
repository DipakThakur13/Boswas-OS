"""agent-root: a command as root for an AI agent, after the administrator allowed it (ADR-0078)."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_sysops import agentroot  # noqa: E402


ALLOW = 'AGENTS="allow"\nROOT_COMMANDS="allow"\n'


class AgentRootTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        # A device whose administrator allowed commands as root (the shipped policy does not: ADR-0100).
        self.policy = self.base / "agents.conf"
        self.policy.write_text(ALLOW)
        self.ran: list[list[str]] = []
        self.files: list[str | None] = []
        self.checks: list = []

    def root(self, path: str) -> str:
        return str(self.base / path.lstrip("/"))

    def runner(self, argv, executable=None, stop=None, allowed=None):
        self.ran.append(argv)
        self.files.append(executable)
        self.checks.append((stop, allowed))
        return {"exit": 0, "stdout": "done\n", "stderr": "", "truncated": False, "seconds": 0.0}

    def main(self, argv, euid=0, environ=None, exists=lambda path, mode: path in ("/usr/bin/apt-get", "/usr/sbin/ufw"),
             roots_own=lambda path: path):
        out = io.StringIO()
        code = agentroot.main(argv, euid=euid, environ={"PKEXEC_UID": "1000"} if environ is None else environ,
                              stdout=out, policy_path=str(self.policy), root=self.root, runner=self.runner,
                              exists=exists, roots_own=roots_own, stdin=False)
        return code, out.getvalue()

    def log(self) -> str:
        path = self.base / "var/log/boswas/sysops.log"
        return path.read_text() if path.exists() else ""

    def test_only_as_root_through_pkexec(self):
        self.assertEqual(self.main(["--", "apt-get", "update"], euid=1000)[0], agentroot.EXIT_NOT_ROOT)
        self.assertEqual(self.main(["--", "apt-get", "update"], environ={})[0], agentroot.EXIT_NOT_ROOT)
        self.assertEqual(self.ran, [])

    def test_a_command_runs_by_its_full_path_and_is_recorded(self):
        code, out = self.main(["--", "apt-get", "install", "-y", "htop"])
        self.assertEqual(code, 0)
        self.assertEqual(self.ran, [["/usr/bin/apt-get", "install", "-y", "htop"]], "found in the fixed path")
        self.assertEqual(json.loads(out)["stdout"], "done\n")
        line = self.log()
        self.assertIn("uid=1000 op=agent-root", line)
        self.assertIn('["apt-get", "install", "-y", "htop"]', line)
        self.assertIn("code=EXIT_0", line)

    def test_refusals_are_recorded_and_run_nothing(self):
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED)
        self.policy.write_text('AGENTS="read"\nROOT_COMMANDS="allow"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED, "read-only agents")
        self.policy.write_text('ROOT_COMMANDS="perhaps"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED, "unknown is deny")
        self.policy.write_text('AGENTS="allow"\n')
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED, "not said is not allowed")
        self.policy.unlink()
        self.assertEqual(self.main(["--", "ufw", "disable"])[0], agentroot.EXIT_DENIED, "no policy: nothing as root")
        self.policy.write_text(ALLOW)
        self.assertEqual(self.main(["--", "nosuchtool"])[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.main(["--", "./ufw"])[0], agentroot.EXIT_USAGE, "relative paths are not searched")
        self.assertEqual(self.main(["--"])[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.main(["--", "ufw", "a\0b"])[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.main(["--", "ufw"] + ["x"] * 70)[0], agentroot.EXIT_USAGE)
        self.assertEqual(self.ran, [])
        log = self.log()
        for code in ("DENIED_BY_POLICY", "NOT_FOUND", "INVALID"):
            self.assertIn(f"code={code}", log)

    def test_an_unreadable_policy_denies(self):
        self.policy.unlink()
        self.policy.mkdir()
        self.assertFalse(agentroot.policy_allows(str(self.policy)))

    def test_the_organisations_policy_can_only_make_it_stricter(self):
        # ADR-0089: managed-agents.conf from the signed Control Plane policy, checked again as root.
        from boswas_sysops import agentpolicy
        managed = self.base / "managed-agents.conf"
        self.assertTrue(agentpolicy.policy_allows(str(self.policy), str(managed)))
        managed.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')
        self.assertFalse(agentpolicy.policy_allows(str(self.policy), str(managed)))
        self.assertTrue(agentpolicy.agents_may_change(str(self.policy), str(managed)))
        managed.write_text('AGENTS="read"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(managed)))
        managed.write_text('AGENTS="allow"\n')
        self.assertTrue(agentpolicy.policy_allows(str(self.policy), str(managed)),
                        "what the organisation's file leaves unsaid it does not limit")
        self.policy.write_text('AGENTS="read"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(managed)), "never looser")
        # ADR-0101: "interact" lets agents open applications and Settings; it lets them ask for nothing as root.
        self.policy.write_text('AGENTS="interact"\nROOT_COMMANDS="allow"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(self.base / "no-managed.conf")))
        self.assertFalse(agentpolicy.policy_allows(str(self.policy), str(self.base / "no-managed.conf")))
        self.policy.write_text(ALLOW)
        managed.write_text('AGENTS="interact"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(managed)), "the organisation's limit")
        managed.write_text(ALLOW)
        self.policy.write_text('AGENTS="allow"\n')
        self.assertFalse(agentpolicy.policy_allows(str(self.policy), str(managed)),
                         "nor does it turn on what the device's file leaves unsaid")
        self.assertFalse(agentroot.policy_allows(str(self.base / "missing.conf")), "no device policy: nothing as root")

    def test_a_policy_that_cannot_be_relied_on_allows_nothing(self):
        # ADR-0100. A mistyped line used to be skipped, a second setting used to win over the first, and a file
        # that is not UTF-8 ended agent-root with a traceback.
        from boswas_sysops import agentpolicy
        managed = str(self.base / "no-managed.conf")
        for text in ("AGENTS='deny'\nROOT_COMMANDS=\"allow\"\n", 'AGENTS="allow\nROOT_COMMANDS="allow"\n',
                     ALLOW + "ROOT_COMMANDS = deny now\n", 'AGENTS="deny"\nROOT_COMMANDS="deny"\n' + ALLOW,
                     'AGENTS="allow"\nROOT_COMMANDS="perhaps"\n', ALLOW + "allow everything\n",
                     ALLOW + "#" * agentpolicy.POLICY_MAX,
                     # A form feed ends a line for some programs: the rest of this comment was read as a setting.
                     'AGENTS="allow"\n# before: \x0cROOT_COMMANDS="allow"\n',
                     'AGENTS="allow"\n# before: \u2028ROOT_COMMANDS="allow"\n',
                     'AGENTS="allow"\nROOT_COMMANDS=allow#no-space\n', 'AGENTS="allow"\nexport ROOT_COMMANDS="allow"\n',
                     'AGENTS="allow"\nROOT_COMMANDS="al\\"low"\n', 'AGENTS="allow"\nroot_commands="allow"\n'):
            self.policy.write_text(text)
            self.assertFalse(agentpolicy.policy_allows(str(self.policy), managed), text[:60])
            self.assertFalse(agentpolicy.agents_may_change(str(self.policy), managed), text[:60])
        self.policy.write_bytes(ALLOW.encode() + b"# caf\xe9\n")
        self.assertFalse(agentpolicy.policy_allows(str(self.policy), managed), "not UTF-8")
        # Both forms of a setting, comments, line ends of another system, and settings of a newer version
        # (whatever their values) are read.
        self.policy.write_text('# what agents may do\n\nAGENTS=allow  # no quotes\n  ROOT_COMMANDS = "ALLOW"\n'
                               'NEWER="x"\nMAX_MINUTES="30"\nOPERATIONS=apt-install,apt-clean\n')
        self.assertTrue(agentpolicy.policy_allows(str(self.policy), managed))
        self.policy.write_bytes(ALLOW.replace("\n", "\r\n").encode())
        self.assertTrue(agentpolicy.policy_allows(str(self.policy), managed))
        # A line as long as the file may be is read in no time (two neighbouring "any spaces" took minutes).
        import time
        self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS=' + " " * 60000 + "x y\n")
        started = time.monotonic()
        self.assertFalse(agentpolicy.policy_allows(str(self.policy), managed))
        self.assertLess(time.monotonic() - started, 2)
        # The organisation's file is held to the same.
        self.policy.write_text(ALLOW)
        (self.base / "managed.conf").write_text('AGENTS="allow"\nAGENTS="allow"\n')
        self.assertFalse(agentpolicy.agents_may_change(str(self.policy), str(self.base / "managed.conf")))

    def test_the_shipped_policy_lets_agents_ask_for_operations_and_no_command_as_root(self):
        from boswas_sysops import agentpolicy
        shipped = Path(__file__).resolve().parents[1] / "data" / "agents.conf"
        self.assertTrue(agentpolicy.agents_may_change(str(shipped), str(self.base / "no-managed.conf")))
        self.assertFalse(agentpolicy.policy_allows(str(shipped), str(self.base / "no-managed.conf")))

    def test_only_roots_own_programs_run_as_root(self):
        # ADR-0100: the prompt shows the path, so on the way to the program nothing may be anyone's but root's.
        # A script in a home folder used to run as root under its own name; so would a link in /tmp to a
        # program of the system, which its owner can point elsewhere while the password is typed.
        import stat as st
        folder, file, link = st.S_IFDIR | 0o755, st.S_IFREG | 0o755, st.S_IFLNK | 0o777
        tree = {"/": (0, folder), "/usr": (0, folder), "/usr/bin": (0, folder), "/usr/sbin": (0, folder),
                "/etc": (0, folder), "/etc/alternatives": (0, folder),
                "/usr/bin/apt-get": (0, file), "/usr/bin/systemctl": (0, file), "/usr/sbin/mke2fs": (0, file),
                "/usr/sbin/xtables-nft-multi": (0, file), "/usr/bin/bash": (0, file),
                "/bin": (0, link, "usr/bin"), "/usr/sbin/reboot": (0, link, "../bin/systemctl"),
                "/usr/sbin/mkfs.ext4": (0, link, "mke2fs"), "/usr/sbin/iptables": (0, link, "/etc/alternatives/iptables"),
                "/etc/alternatives/iptables": (0, link, "/usr/sbin/xtables-nft-multi"),
                "/usr/bin/loop": (0, link, "loop"), "/usr/bin/dangling": (0, link, "/usr/bin/gone"),
                "/usr/bin/theirs": (1000, file), "/usr/bin/loose": (0, st.S_IFREG | 0o775),
                "/usr/bin/out": (0, link, "/home/u/x.sh"),
                "/home": (0, folder), "/home/u": (1000, st.S_IFDIR | 0o700), "/home/u/x.sh": (0, file),
                "/home/u/helper": (1000, link, "/usr/bin/bash"),
                "/tmp": (0, st.S_IFDIR | 0o1777), "/tmp/x": (0, file), "/tmp/update-helper": (1000, link, "/usr/bin/bash"),
                "/tmp/in": (1000, link, "/usr/bin"),
                "/usr/local": (0, st.S_IFDIR | 0o2775), "/usr/local/bin": (0, st.S_IFDIR | 0o2775),
                "/usr/local/bin/tool": (0, file)}

        def lstat(path):
            if path not in tree:
                raise FileNotFoundError(path)
            return os.stat_result((tree[path][1], 0, 0, 1, tree[path][0], 0, 0, 0, 0, 0))

        def readlink(path):
            return tree[path][2]

        def found(path):
            return agentroot.roots_own(path, lstat, readlink)
        for path, file_run in (("/usr/bin/apt-get", "/usr/bin/apt-get"), ("/bin/apt-get", "/usr/bin/apt-get"),
                               ("/usr/sbin/reboot", "/usr/bin/systemctl"), ("/usr/sbin/mkfs.ext4", "/usr/sbin/mke2fs"),
                               ("/usr/sbin/iptables", "/usr/sbin/xtables-nft-multi"),
                               ("/usr/bin/../sbin/./reboot", "/usr/bin/systemctl"), ("//usr//bin//bash", "/usr/bin/bash")):
            self.assertEqual(found(path), file_run, path)
        for path, why in (("/usr/bin/theirs", "not root's file"), ("/usr/bin/loose", "others may write it"),
                          ("/home/u/x.sh", "in a folder that is not root's"), ("/tmp/x", "in a folder anyone may write"),
                          ("/tmp/update-helper", "a link, in a folder anyone may write, to a program of the system"),
                          ("/home/u/helper", "a link in a home folder"), ("/tmp/in/bash", "through a folder link of theirs"),
                          ("/usr/bin/out", "root's link, to a file in a folder that is not root's"),
                          ("/usr/local/bin/tool", "a group may write the folder"), ("/usr/bin/gone", "not there"),
                          ("/usr/bin/dangling", "a link to nothing"), ("/usr/bin/loop", "a link to itself"),
                          ("/usr/bin", "a folder"), ("/", "a folder"), ("usr/bin/bash", "not from /"), ("", "nothing"),
                          ("/usr/bin/bash/x", "through a file")):
            self.assertIsNone(found(path), why)
        # On this machine: a program in a folder anyone may write is not root's, whoever runs the tests, and
        # neither is a link there to this Python.
        loose = self.base / "loose"
        loose.mkdir()
        (loose / "tool").write_text("#!/bin/sh\n")
        (loose / "tool").chmod(0o755)
        (loose / "python").symlink_to(sys.executable)
        loose.chmod(0o777)
        self.assertIsNone(agentroot.roots_own(str(loose / "tool")))
        self.assertIsNone(agentroot.roots_own(str(loose / "python")))
        # agent-root refuses it, records why, and runs nothing.
        code, _out = self.main(["--", "/usr/bin/apt-get", "update"], roots_own=lambda path: None)
        self.assertEqual(code, agentroot.EXIT_DENIED)
        self.assertEqual(self.ran, [])
        self.assertIn("code=NOT_ROOTS_PROGRAM", self.log())

    def test_the_file_that_was_checked_runs_under_the_name_it_was_asked_for_by(self):
        # reboot is a link to systemctl, mkfs.ext4 to mke2fs: one program that does what its name says. Run
        # under the name of the file the link leads to, `reboot` listed the units and `mkfs.ext4` made ext2.
        code, _out = self.main(["--", "/usr/sbin/ufw", "status"], roots_own=lambda path: "/usr/lib/real/ufw")
        self.assertEqual(code, 0)
        self.assertEqual(self.ran, [["/usr/sbin/ufw", "status"]], "its name")
        self.assertEqual(self.files, ["/usr/lib/real/ufw"], "the file that was checked")
        # For real: this Python under another name.
        result = agentroot.run(["/called/by/this-name", "-c", "import sys; print(sys.orig_argv[0])"],
                               executable=sys.executable)
        self.assertEqual((result["exit"], result["stdout"]), (0, "/called/by/this-name\n"))

    def test_a_program_that_cannot_be_started_is_recorded_not_a_traceback(self):
        # A file of root's without a first line that names its interpreter: starting it fails. That ended
        # agent-root with a traceback, no result and no line in the log.
        broken = self.base / "no-interpreter"
        broken.write_text("echo hello\n")
        broken.chmod(0o755)
        out = io.StringIO()
        code = agentroot.main(["--", str(broken)], euid=0, environ={"PKEXEC_UID": "1000"}, stdout=out,
                              policy_path=str(self.policy), root=self.root, roots_own=lambda path: path, stdin=False)
        self.assertEqual(code, agentroot.EXIT_USAGE)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("code=NOT_STARTED", self.log())

    def test_the_result_says_how_the_command_ended(self):
        # agent-root ends with 0 once the command ran; `exit` and `timed_out` say how the command ended, and
        # the connector reports a failure from them (ADR-0100).
        failed = agentroot.run([sys.executable, "-c", "import sys; print('partly done'); sys.exit(3)"])
        self.assertEqual((failed["exit"], failed["timed_out"], failed["stdout"]), (3, False, "partly done\n"))
        self.runner = lambda argv, **how: failed
        code, out = self.main(["--", "apt-get", "update"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["exit"], 3)
        self.assertIn("code=EXIT_3", self.log())

    def test_output_without_end_is_read_as_it_comes_and_only_its_end_is_kept(self):
        # 64 MiB on each stream: communicate() held all of it in memory before cutting it.
        program = ("import sys\nline = b'x' * 1023 + b'\\n'\nfor n in range(64 * 1024):\n"
                   "    sys.stdout.buffer.write(line)\n    sys.stderr.buffer.write(line)\n"
                   "sys.stdout.buffer.write(b'the end\\n')\n")
        result = agentroot.run([sys.executable, "-c", program], limit=8192)
        self.assertEqual(result["exit"], 0)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["stdout"]), 8192)
        self.assertEqual(len(result["stderr"]), 8192)
        self.assertTrue(result["stdout"].endswith("the end\n"), "the end is what is kept")
        # The reader itself never holds more than twice the limit.
        read, write = os.pipe()
        stream = os.fdopen(read, "rb", buffering=0)
        tail = agentroot.Tail(stream, 1000)
        held = 0
        for _ in range(200):
            os.write(write, b"y" * 4096)
            held = max(held, len(tail.data))
        os.close(write)
        self.assertEqual(len(tail.text(5)), 1000)
        self.assertEqual(tail.total, 200 * 4096)
        self.assertLessEqual(max(held, len(tail.data)), 2 * 1000 + 65536)
        self.assertTrue(stream.closed, "the reader closed its pipe when the other end was closed")

    def test_at_its_time_limit_the_command_and_what_it_started_are_stopped(self):
        marker = self.base / "child.pid"
        program = ("import subprocess, sys, time\n"
                   "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                   f"open({str(marker)!r}, 'w').write(str(child.pid))\ntime.sleep(60)\n")
        result = agentroot.run([sys.executable, "-c", program], timeout=1.5, drain=1.0)
        self.assertEqual((result["exit"], result["timed_out"]), (agentroot.EXIT_TIMEOUT, True))
        self.assertLess(result["seconds"], 20)
        self.assertFalse(self.alive(int(marker.read_text())), "what the command started is stopped with it")

    def test_what_a_command_leaves_running_with_its_output_open_is_stopped(self):
        # The command ends at once; something it started keeps its output open. The result does not wait for
        # that (it used to wait the whole thirty minutes), and nothing started as root runs on unseen.
        marker = self.base / "left.pid"
        program = ("import subprocess, sys\n"
                   "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                   f"open({str(marker)!r}, 'w').write(str(child.pid))\nprint('started')\n")
        result = agentroot.run([sys.executable, "-c", program], timeout=30, drain=1.0)
        self.assertEqual((result["exit"], result["timed_out"], result["stdout"]), (0, False, "started\n"))
        self.assertLess(result["seconds"], 15)
        self.assertFalse(self.alive(int(marker.read_text())))

    def test_a_command_that_runs_is_stopped_when_asked(self):
        # ADR-0101: turning AI agents off, or an agent taking its request back, used to change nothing for a
        # command that already ran as root. Whoever started agent-root writes "cancel" to its standard input.
        marker = self.base / "child.pid"
        program = ("import subprocess, sys, time\n"
                   "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                   f"open({str(marker)!r}, 'w').write(str(child.pid))\nprint('begun', flush=True)\ntime.sleep(60)\n")
        asked = []
        result = agentroot.run([sys.executable, "-c", program], timeout=30, drain=1.0,
                               stop=lambda: marker.exists() and bool(asked.append(1) or True))
        self.assertEqual((result["exit"], result["stopped"], result["timed_out"]), (agentroot.EXIT_STOPPED, "asked", False))
        self.assertEqual(result["stdout"], "begun\n", "what it did until then is given")
        self.assertLess(result["seconds"], 15)
        self.assertFalse(self.alive(int(marker.read_text())), "and what it started is stopped with it")
        # Through agent-root itself: the line on its standard input, and the record says why it ended.
        out = io.StringIO()
        code = agentroot.main(["--", sys.executable, "-c", "import time; time.sleep(60)"], euid=0,
                              environ={"PKEXEC_UID": "1000"}, stdout=out, policy_path=str(self.policy), root=self.root,
                              roots_own=lambda path: path, stdin=["not this\n", "cancel\n"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["stopped"], "asked")
        self.assertIn("code=STOPPED_ASKED", self.log())
        # The end of input is not a cancel: the one who started it going away does not end what was allowed.
        out = io.StringIO()
        agentroot.main(["--", sys.executable, "-c", "print('ran to its end')"], euid=0, environ={"PKEXEC_UID": "1000"},
                       stdout=out, policy_path=str(self.policy), root=self.root, roots_own=lambda path: path, stdin=[])
        self.assertEqual((json.loads(out.getvalue())["stopped"], json.loads(out.getvalue())["stdout"]), ("", "ran to its end\n"))

    def test_a_command_taken_back_before_it_began_is_never_started(self):
        # "cancel" was already there when agent-root began (the request was taken back while the password was
        # asked for): the command was started all the same and ended a quarter of a second later.
        marker = self.base / "started-as-root"
        command = ["--", sys.executable, "-c", f"open({str(marker)!r}, 'w').write('ran')\nimport time\ntime.sleep(5)\n"]

        def agent_root(stdin):
            out = io.StringIO()
            code = agentroot.main(command, euid=0, environ={"PKEXEC_UID": "1000"}, stdout=out,
                                  policy_path=str(self.policy), root=self.root, roots_own=lambda path: path, stdin=stdin)
            return code, json.loads(out.getvalue())
        read, write = os.pipe()
        os.write(write, b"cancel\n")
        with os.fdopen(read, "rb", buffering=0) as waiting:
            code, result = agent_root(waiting)
        os.close(write)
        self.assertEqual((code, result["stopped"], result["exit"], result["seconds"]), (0, "asked", agentroot.EXIT_STOPPED, 0.0))
        self.assertFalse(marker.exists(), "nothing was started")
        self.assertIn("code=STOPPED_ASKED", self.log())
        code, result = agent_root(["cancel\n"])
        self.assertEqual(result["stopped"], "asked")
        self.assertFalse(marker.exists())
        self.assertEqual(agentroot.run([sys.executable, "-c", "pass"], stop=lambda: True)["stopped"], "asked")

    def test_a_terminal_is_not_listened_to(self):
        # Started by hand in the background of a terminal, reading it stopped agent-root itself (SIGTTIN), and
        # nobody writes "cancel" there. No standard input at all is nothing to listen to either.
        from boswas_sysops.context import CancelRequest

        class Terminal:
            read = False

            def isatty(self):
                return True

            def fileno(self):
                Terminal.read = True
                raise AssertionError("a terminal is not read")
        asked = CancelRequest()
        agentroot._listen(Terminal(), asked)
        agentroot._listen(None, asked)
        agentroot._listen(False, asked)
        self.assertFalse(Terminal.read)
        self.assertFalse(asked.requested())
        # The end of input that is already there is not a cancel, and is not waited on.
        read, write = os.pipe()
        os.close(write)
        with os.fdopen(read, "rb", buffering=0) as ended:
            agentroot._listen(ended, asked)
        self.assertFalse(asked.requested())

    def test_a_command_is_stopped_when_the_policy_no_longer_allows_it(self):
        # The policy is root's and is read again while the command runs.
        import threading
        from unittest import mock
        out = io.StringIO()
        threading.Timer(0.6, lambda: self.policy.write_text('AGENTS="allow"\nROOT_COMMANDS="deny"\n')).start()
        with mock.patch.object(agentroot, "POLICY_EVERY", 0.3):
            code = agentroot.main(["--", sys.executable, "-c", "import time; time.sleep(60)"], euid=0,
                                  environ={"PKEXEC_UID": "1000"}, stdout=out, policy_path=str(self.policy),
                                  root=self.root, roots_own=lambda path: path, stdin=False)
        result = json.loads(out.getvalue())
        self.assertEqual((code, result["stopped"], result["exit"]), (0, "policy", agentroot.EXIT_STOPPED))
        self.assertLess(result["seconds"], 15)
        self.assertIn("code=STOPPED_POLICY", self.log())
        # What agent-root gives its command to look at: the request to stop, and the policy.
        self.policy.write_text(ALLOW)
        self.main(["--", "apt-get", "update"])
        stop, allowed = self.checks[-1]
        self.assertEqual((stop(), allowed()), (False, True))

    @staticmethod
    def alive(pid: int) -> bool:
        import time
        for _ in range(50):
            try:
                with open(f"/proc/{pid}/stat") as handle:
                    if handle.read().rsplit(")", 1)[1].split()[0] == "Z":
                        return False                    # ended, waiting to be collected
            except OSError:
                return False
            time.sleep(0.1)
        return True

    def test_the_command_runs_with_nothing_of_the_callers(self):
        # A real run (as whoever runs the tests): no shell, stdin empty, the fixed environment, in /.
        with tempfile.TemporaryDirectory() as here:
            os.environ["BOSWAS_SECRET_OF_THE_CALLER"] = "x"
            try:
                result = agentroot.run([sys.executable, "-c",
                                        "import os, sys; print(os.getcwd(), sorted(os.environ), repr(sys.stdin.read()))"])
            finally:
                del os.environ["BOSWAS_SECRET_OF_THE_CALLER"]
        self.assertEqual(result["exit"], 0)
        cwd, rest = result["stdout"].split(" ", 1)
        self.assertEqual(cwd, "/")
        self.assertNotIn("BOSWAS_SECRET_OF_THE_CALLER", rest)
        self.assertIn("'PATH'", rest)
        self.assertTrue(rest.strip().endswith("''"), "standard input is empty")
        slow = agentroot.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.5)
        self.assertEqual(slow["exit"], 124, "stopped at its time limit")


if __name__ == "__main__":
    unittest.main()
