"""upload-updates.sh: the signed repository reaches the update server in a safe order (ADR-0081).

A throwaway key, a published repository, an upload to a local directory standing for the server, then apt
itself reading it over HTTP as a device would; and an upload that would replace a published package is refused.
"""

from __future__ import annotations

import http.server
import shutil
import sys
import subprocess
import tempfile
import threading
import unittest
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_release_repo as trr  # noqa: E402
from test_release_repo import Keys, make_deb, rr  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "upload-updates.sh"
HAVE = trr.HAVE_TOOLS and shutil.which("rsync") is not None and shutil.which("apt-get") is not None


class Quiet(http.server.SimpleHTTPRequestHandler):
    """Serves files without logging (its own class: test_release_repo's handler records the paths it checks)."""

    def log_message(self, *args):
        pass


@unittest.skipUnless(HAVE, "gpg, dpkg-deb, rsync and apt are needed")
class UploadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bwup-", dir=rr.short_tmp()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.keys = Keys(self.tmp)
        self.addCleanup(self.keys.close)
        self.debs = self.tmp / "debs"
        self.debs.mkdir()
        make_deb(self.debs, "boswas-test-tool", "3.0~alpha1")
        self.repo = self.tmp / "repo"
        self.publish(self.debs, "stable")
        self.server = self.tmp / "www"

    def publish(self, debs: Path, channel: str):
        subprocess.run([str(rr.HERE), "publish", "--repo", str(self.repo), "--channel", channel,
                        "--key-file", str(self.keys.subkey_file), str(debs)], check=True, capture_output=True)

    def upload(self, *extra) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SCRIPT), "--repo", str(self.repo), "--keyring", str(self.keys.keyring),
                               "--to", str(self.server), *extra], capture_output=True, text=True)

    def apt_sees(self, root: Path) -> str:
        """What apt, trusting only the test key, finds in the uploaded repository over HTTP."""
        handler = partial(Quiet, directory=str(root))
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        state = self.tmp / "apt"
        for d in ("lists/partial", "cache/archives/partial", "etc/sources.list.d", "etc/preferences.d"):
            (state / d).mkdir(parents=True, exist_ok=True)
        (state / "etc/sources.list.d/boswas.sources").write_text(
            f"Types: deb\nURIs: http://127.0.0.1:{httpd.server_address[1]}/boswas\nSuites: trixie-stable\n"
            f"Components: main\nArchitectures: amd64\nSigned-By: {self.keys.keyring}\n")
        (state / "status").write_text("")
        options = ["-o", f"Dir::State={state}", "-o", f"Dir::State::Lists={state}/lists",
                   "-o", f"Dir::State::status={state}/status", "-o", f"Dir::Cache={state}/cache",
                   "-o", f"Dir::Etc::SourceList=/dev/null", "-o", f"Dir::Etc::SourceParts={state}/etc/sources.list.d",
                   "-o", f"Dir::Etc::Preferences=/dev/null", "-o", f"Dir::Etc::PreferencesParts={state}/etc/preferences.d",
                   "-o", "APT::Architecture=amd64", "-o", "Debug::NoLocking=1"]
        update = subprocess.run(["apt-get", *options, "update"], capture_output=True, text=True)
        self.assertEqual(update.returncode, 0, update.stdout + update.stderr)
        return subprocess.run(["apt-cache", *options, "policy", "boswas-test-tool"], capture_output=True,
                              text=True).stdout

    def test_the_repository_reaches_the_server_and_apt_trusts_it(self):
        result = self.upload()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.server / "boswas/dists/trixie-stable/InRelease").is_file())
        self.assertEqual(len(list((self.server / "boswas/pool").rglob("*.deb"))), 1)
        self.assertIn("Candidate: 3.0~alpha1", self.apt_sees(self.server))

    def test_a_published_package_is_never_replaced(self):
        self.assertEqual(self.upload().returncode, 0)
        uploaded = next((self.server / "boswas/pool").rglob("*.deb"))
        original = uploaded.read_bytes()
        # Someone changes the file on the server's copy of the repository: the next upload stops.
        repo_copy = next((self.repo / "pool").rglob("*.deb"))
        repo_copy.write_bytes(repo_copy.read_bytes()[:-1] + b"\0")
        result = self.upload()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(uploaded.read_bytes(), original, "the server's file stays")

    def test_nothing_unverified_is_uploaded(self):
        (self.tmp / "other").mkdir()
        other = Keys(self.tmp / "other", "Boswas Other")
        self.addCleanup(other.close)
        result = subprocess.run(["bash", str(SCRIPT), "--repo", str(self.repo), "--keyring", str(other.keyring),
                                 "--to", str(self.server)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.server.exists(), "nothing reached the server")

    def test_release_files_go_to_images(self):
        out = self.tmp / "output"
        out.mkdir()
        for name in ("Boswas-OS-v3-alpha-amd64.iso", "Boswas-OS-v3-alpha-amd64.sha256",
                     "Boswas-OS-v3-alpha-amd64.source-debian.tar", "notes.txt"):
            (out / name).write_text(name)
        result = self.upload("--images", str(out), "--version", "3.0~alpha1")
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = sorted(p.name for p in (self.server / "images/3.0~alpha1").iterdir())
        self.assertEqual(sent, ["Boswas-OS-v3-alpha-amd64.iso", "Boswas-OS-v3-alpha-amd64.sha256",
                                "Boswas-OS-v3-alpha-amd64.source-debian.tar"])
        self.assertNotEqual(self.upload("--images", str(out)).returncode, 0, "a version is needed")


if __name__ == "__main__":
    unittest.main()
