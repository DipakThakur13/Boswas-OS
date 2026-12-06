"""Tests of build/scripts/release-repo.py with a throwaway key made in the test.

Run: python3 -B -m unittest discover -s build/scripts/tests

The key is an offline-primary key as the custody model prescribes: a
certification-only primary key and a signing subkey; only the secret subkey
is given to the tool. Packages are made with dpkg-deb, the repository is
signed, and apt itself (apt-get update and download against a file: source
with Signed-By, in a private apt configuration) accepts it and refuses
every tampered variant. Signatures are verified with sqv when it is
installed (Debian 13's apt verifier), otherwise with gpgv.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
SCRIPT = HERE.parents[1] / "release-repo.py"
spec = importlib.util.spec_from_file_location("release_repo", SCRIPT)
rr = importlib.util.module_from_spec(spec)
sys.modules["release_repo"] = rr
spec.loader.exec_module(rr)

HAVE_TOOLS = all(shutil.which(t) for t in ("gpg", "gpgconf", "dpkg-deb")) and \
    (shutil.which("sqv") or shutil.which("gpgv"))
HAVE_APT = shutil.which("apt-get") is not None
NOW = int(time.time())


def gpg(home: Path, *args: str, input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["gpg", "--homedir", str(home), "--batch", "--no-tty", "--yes", "--pinentry-mode", "loopback",
                           "--passphrase", "", *args], input=input_bytes, capture_output=True, check=True,
                          env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GNUPGHOME": str(home)})


def fingerprints(home: Path, secret: bool = False) -> list[tuple[str, str]]:
    out = gpg(home, "--with-colons", "--with-subkey-fingerprints",
              "--list-secret-keys" if secret else "--list-keys").stdout.decode()
    result, kind = [], None
    for line in out.splitlines():
        parts = line.split(":")
        if parts[0] in ("pub", "sub", "sec", "ssb"):
            kind = parts[0]
        elif parts[0] == "fpr" and kind:
            result.append((kind, parts[9]))
            kind = None
    return result


class Keys:
    """An offline-primary signing key: primary (certify only) + signing subkey."""

    def __init__(self, base: Path, name: str = "Boswas Test Archive"):
        self.home = Path(tempfile.mkdtemp(prefix="bwt-", dir=rr.short_tmp()))
        os.chmod(self.home, 0o700)
        gpg(self.home, "--quick-gen-key", f"{name} <archive@boswas.invalid>", "ed25519", "cert", "2y")
        self.primary = [f for k, f in fingerprints(self.home) if k == "pub"][0]
        gpg(self.home, "--quick-add-key", self.primary, "ed25519", "sign", "1y")
        self.subkey = [f for k, f in fingerprints(self.home) if k == "sub"][0]
        self.keyring = base / f"{name.split()[-1].lower()}-keyring.pgp"
        self.keyring.write_bytes(gpg(self.home, "--export", self.primary).stdout)
        self.subkey_file = base / f"{name.split()[-1].lower()}-signing-subkey.asc"
        self.subkey_file.write_bytes(gpg(self.home, "--armor", "--export-secret-subkeys", f"{self.subkey}!").stdout)
        self.primary_only_file = base / "primary-only.asc"
        # A file with the primary key alone (a stub for the subkey): it cannot sign packages.
        self.primary_only_file.write_bytes(gpg(self.home, "--armor", "--export-secret-keys",
                                               f"{self.primary}!").stdout)

    def close(self):
        subprocess.run(["gpgconf", "--homedir", str(self.home), "--kill", "all"], capture_output=True, check=False)
        shutil.rmtree(self.home, ignore_errors=True)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    paths: list[str] = []

    def log_message(self, *args):
        QuietHandler.paths.append(self.path)


def make_deb(directory: Path, package: str, version: str, arch: str = "all", extra: str = "") -> Path:
    root = directory / f"{package}-{version}-{extra or 'x'}"
    (root / "DEBIAN").mkdir(parents=True)
    (root / "usr/share/doc" / package).mkdir(parents=True)
    (root / "usr/share/doc" / package / "README").write_text(f"{package} {version} {extra}\n")
    (root / "DEBIAN/control").write_text(
        f"Package: {package}\nVersion: {version}\nArchitecture: {arch}\nMaintainer: Test <t@boswas.invalid>\n"
        f"Section: admin\nPriority: optional\nDescription: test package {package}\n a test package\n .\n"
        f" for the release tool\n")
    out = directory / f"{package}_{version}_{arch}{'-' + extra if extra else ''}.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(out)], capture_output=True,
                   check=True)
    shutil.rmtree(root)
    return out


@unittest.skipUnless(HAVE_TOOLS, "gpg, gpgconf, dpkg-deb and sqv or gpgv are needed")
class ReleaseRepoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="bwrel-", dir=rr.short_tmp())
        cls.base = Path(cls._tmp.name)
        cls.keys = Keys(cls.base)
        (cls.base / "other").mkdir()
        cls.other = Keys(cls.base / "other", "Boswas Other")
        cls.debs = cls.base / "debs"
        cls.debs.mkdir()
        make_deb(cls.debs, "boswas-test-tool", "3.0~alpha1")
        make_deb(cls.debs, "boswas-test-lib", "1:2.0-1", "amd64")
        make_deb(cls.debs, "libboswas-test1", "1.0")

    @classmethod
    def tearDownClass(cls):
        cls.keys.close()
        cls.other.close()
        cls._tmp.cleanup()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t-", dir=self.base))
        self.repo = self.tmp / "repo"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tool(self, *argv, key=True, now=NOW, expect=0):
        args = list(argv)
        if key:
            args += ["--key-file", str(self.keys.subkey_file)]
        if now is not None and argv[0] in ("publish", "promote", "resign"):
            args += ["--now", str(now)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rr.main(args)
        self.assertEqual(code, expect, f"{argv}: {err.getvalue()}{out.getvalue()}")
        return out.getvalue() + err.getvalue()

    def publish(self, channel="dev", *debs, now=NOW):
        return self.tool("publish", "--repo", str(self.repo), "--codename", "trixie", "--channel", channel,
                         *(debs or [str(self.debs)]), now=now)

    def verify(self, keyring=None, expect=0):
        return self.tool("verify", "--repo", str(self.repo), "--codename", "trixie", "--keyring",
                         str(keyring or self.keys.keyring), key=False, expect=expect)

    # --- layout and signatures ------------------------------------------------------------------
    def test_publish_writes_a_signed_repository_with_pool_indexes_and_by_hash(self):
        out = self.publish()
        self.assertIn(self.keys.subkey, out, "signed by the subkey")
        suite = self.repo / "dists/trixie-dev"
        for name in ("Release", "InRelease", "Release.gpg", "main/binary-amd64/Packages",
                     "main/binary-amd64/Packages.gz", "main/binary-amd64/Packages.xz"):
            self.assertTrue((suite / name).is_file(), name)
        release = (suite / "Release").read_text()
        for line in ("Origin: Boswas", "Label: Boswas OS", "Suite: trixie-dev", "Codename: trixie-dev",
                     "Architectures: amd64", "Components: main", "Acquire-By-Hash: yes", "SHA256:", "SHA512:"):
            self.assertIn(line + ("\n" if line.endswith(":") else ""), release)
        self.assertNotIn("MD5Sum", release)
        self.assertIn("Hash: SHA512", (suite / "InRelease").read_text())
        packages = (suite / "main/binary-amd64/Packages").read_text()
        self.assertIn("Filename: pool/main/b/boswas-test-tool/boswas-test-tool_3.0~alpha1_all.deb", packages)
        self.assertIn("Filename: pool/main/b/boswas-test-lib/boswas-test-lib_2.0-1_amd64.deb", packages)
        self.assertIn("Filename: pool/main/libb/libboswas-test1/libboswas-test1_1.0_all.deb", packages)
        self.assertIn(" for the release tool\n", packages)
        for stanza in rr.parse_stanzas(packages):
            fields = rr.field_map(stanza)
            self.assertEqual(stanza[0][0], "Package")
            self.assertTrue((self.repo / fields["filename"]).is_file())
        for algorithm in ("SHA256", "SHA512"):
            self.assertEqual(len(list((suite / "main/binary-amd64/by-hash" / algorithm).iterdir())), 3)
        self.assertIn("OK:", self.verify())
        valid_until = rr.parse_rfc2822(rr.field_map(rr.parse_stanzas(release)[0])["valid-until"])
        self.assertEqual((valid_until - datetime.fromtimestamp(NOW, timezone.utc)).days, rr.DEFAULT_VALID_DAYS)

    def test_inrelease_splits_like_apt_and_verifies_detached(self):
        self.publish()
        suite = self.repo / "dists/trixie-dev"
        signed, signature = rr.split_clearsigned((suite / "InRelease").read_text())
        self.assertEqual(signed + "\n", (suite / "Release").read_text())
        self.assertTrue(signature.startswith("-----BEGIN PGP SIGNATURE-----"))
        ok, why = rr.verify_inrelease(self.keys.keyring, suite / "InRelease", suite / "Release")
        self.assertTrue(ok, why)
        ok, _ = rr.verify_inrelease(self.other.keyring, suite / "InRelease")
        self.assertFalse(ok, "another key does not verify")

    def test_dash_escaped_cleartext_is_unescaped(self):
        text = ("-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA512\n\nOrigin: x\n- -----BEGIN not armour\n"
                "- - dash\n-----BEGIN PGP SIGNATURE-----\n\nabc\n-----END PGP SIGNATURE-----\n")
        signed, _ = rr.split_clearsigned(text)
        self.assertEqual(signed, "Origin: x\n-----BEGIN not armour\n- dash")
        for bad in (text.replace("Hash: SHA512", "Comment: x"), text + "trailing\n", text.replace("- -----", "-----x"),
                    "Origin: x\n"):
            with self.assertRaises(rr.ReleaseError):
                rr.split_clearsigned(bad)

    def test_tampering_and_the_wrong_key_are_detected(self):
        self.publish()
        self.verify()
        self.assertIn("FAIL", self.verify(self.other.keyring, expect=1))
        suite = self.repo / "dists/trixie-dev"
        packages = suite / "main/binary-amd64/Packages"
        original = packages.read_bytes()
        packages.write_bytes(original.replace(b"Section: admin", b"Section: adminX", 1))
        self.assertIn("does not match its hash", self.verify(expect=1))
        packages.write_bytes(original)
        deb = next((self.repo / "pool").rglob("boswas-test-tool_*.deb"))
        data = deb.read_bytes()
        deb.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.assertIn("does not match its hashes in Packages", self.verify(expect=1))
        deb.write_bytes(data)
        inrelease = suite / "InRelease"
        text = inrelease.read_text()
        inrelease.write_text(text.replace("Suite: trixie-dev", "Suite: trixie-dew"))
        self.assertIn("InRelease", self.verify(expect=1))
        inrelease.write_text(text)
        self.verify()

    def test_a_published_version_is_never_replaced(self):
        self.publish()
        changed = self.tmp / "changed"
        changed.mkdir()
        make_deb(changed, "boswas-test-tool", "3.0~alpha1", extra="rebuilt")
        out = self.tool("publish", "--repo", str(self.repo), "--codename", "trixie", "--channel", "dev",
                        str(changed), expect=1)
        self.assertIn("already published with different content", out)

    def test_two_files_for_one_package_version_are_refused(self):
        twin = self.tmp / "twin"
        twin.mkdir()
        a = make_deb(twin, "boswas-twin", "1.0", extra="a")
        b = make_deb(twin, "boswas-twin", "1.0", extra="b")
        out = self.tool("publish", "--repo", str(self.repo), "--codename", "trixie", "--channel", "dev", str(a),
                        str(b), expect=1)
        self.assertIn("two different files", out)

    def test_promotion_moves_the_same_files_and_resign_renews_the_dates(self):
        self.publish("dev")
        self.tool("promote", "--repo", str(self.repo), "--codename", "trixie", "--from", "dev", "--to", "qa")
        dev = (self.repo / "dists/trixie-dev/main/binary-amd64/Packages").read_bytes()
        qa = (self.repo / "dists/trixie-qa/main/binary-amd64/Packages").read_bytes()
        self.assertEqual(dev, qa)
        self.assertIn("Suite: trixie-qa", (self.repo / "dists/trixie-qa/Release").read_text())
        self.verify()
        before = (self.repo / "dists/trixie-qa/Release").read_text()
        self.tool("resign", "--repo", str(self.repo), "--codename", "trixie", now=NOW + 86400)
        after = (self.repo / "dists/trixie-qa/Release").read_text()
        self.assertNotEqual(before, after)
        self.assertIn(rr.rfc2822(datetime.fromtimestamp(NOW + 86400, timezone.utc)), after)
        self.verify()
        self.tool("promote", "--repo", str(self.repo), "--codename", "trixie", "--from", "stable", "--to", "qa",
                  expect=1)

    def test_an_expired_repository_fails_verification(self):
        self.publish(now=NOW - 30 * 86400)
        self.assertIn("expired", self.verify(expect=1))

    def test_channels_and_inputs_are_validated(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                rr.main(["publish", "--repo", str(self.repo), "--channel", "beta", str(self.debs)])
        self.assertIn("no .deb files", self.tool("publish", "--repo", str(self.repo), "--channel", "dev",
                                                  str(self.tmp), expect=1))
        bad = self.tmp / "bad.deb"
        bad.write_bytes(b"not a package")
        self.assertIn("not a Debian package", self.tool("publish", "--repo", str(self.repo), "--channel", "dev",
                                                         str(bad), expect=1))
        out = self.tool("publish", "--repo", str(self.repo), "--channel", "dev", str(self.debs), key=False, expect=1)
        self.assertIn("--key-file or --key-id", out)

    def test_a_key_file_without_a_signing_subkey_cannot_sign(self):
        args = ["publish", "--repo", str(self.repo), "--codename", "trixie", "--channel", "dev", str(self.debs),
                "--key-file", str(self.keys.primary_only_file)]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rr.main(args), 1)
        self.assertIn("no usable secret signing", err.getvalue())
        self.assertFalse((self.repo / "dists/trixie-dev/Release").exists())

    def test_a_passphrase_protected_key_signs_with_a_passphrase_file(self):
        home = Path(tempfile.mkdtemp(prefix="bwp-", dir=rr.short_tmp()))
        try:
            os.chmod(home, 0o700)
            env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GNUPGHOME": str(home)}
            base = ["gpg", "--homedir", str(home), "--batch", "--no-tty", "--yes", "--pinentry-mode", "loopback",
                    "--passphrase", "correct horse"]
            subprocess.run(base + ["--quick-gen-key", "Pass <p@boswas.invalid>", "ed25519", "sign", "1y"],
                           capture_output=True, check=True, env=env)
            keyfile = self.tmp / "protected.asc"
            keyfile.write_bytes(subprocess.run(base + ["--armor", "--export-secret-keys"], capture_output=True,
                                               check=True, env=env).stdout)
            keyring = self.tmp / "protected.pgp"
            keyring.write_bytes(subprocess.run(base + ["--export"], capture_output=True, check=True, env=env).stdout)
        finally:
            subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "all"], capture_output=True, check=False)
            shutil.rmtree(home, ignore_errors=True)
        passfile = self.tmp / "pass"
        passfile.write_text("correct horse\n")
        os.chmod(passfile, 0o600)
        args = ["publish", "--repo", str(self.repo), "--codename", "trixie", "--channel", "stable", str(self.debs),
                "--key-file", str(keyfile)]
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rr.main(args + ["--passphrase-file", str(passfile)]), 0)
        self.verify(keyring)

    def test_export_key_writes_only_the_public_key(self):
        out = self.tmp / "boswas-archive-keyring.pgp"
        self.tool("export-key", "--output", str(out))
        data = out.read_bytes()
        rr.check_public_keyring(data)
        self.assertNotIn(b"PRIVATE", data)
        listing = subprocess.run(["gpg", "--batch", "--with-colons", "--show-keys", str(out)], capture_output=True,
                                 check=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C",
                                                  "GNUPGHOME": str(self.tmp)}).stdout.decode()
        self.assertIn(self.keys.primary, listing)
        self.assertNotIn("\nsec:", "\n" + listing)
        with self.assertRaises(rr.ReleaseError):
            rr.check_public_keyring(self.keys.subkey_file.read_bytes())
        with self.assertRaises(rr.ReleaseError):
            rr.check_public_keyring(b"\x95\x01\x02")             # a secret key packet

    def test_release_files_get_checksums_and_detached_signatures(self):
        out = self.tmp / "output"
        out.mkdir()
        iso = out / "Boswas-OS-v3-alpha-amd64.iso"
        iso.write_bytes(os.urandom(4096))
        sbom = out / "Boswas-OS-v3-alpha-amd64.sbom.cdx.json"
        sbom.write_text("{}\n")
        self.tool("sign-artifacts", str(iso), str(sbom))
        for name in ("SHA256SUMS", "SHA256SUMS.sign", "SHA512SUMS", "SHA512SUMS.sign", f"{iso.name}.sig",
                     f"{sbom.name}.sig"):
            self.assertTrue((out / name).is_file(), name)
        self.assertIn(f"  {iso.name}\n", (out / "SHA256SUMS").read_text())
        verify = ["verify-artifacts", "--dir", str(out), "--keyring"]
        self.assertIn("OK", self.tool(*verify, str(self.keys.keyring), key=False))
        self.assertIn("FAIL", self.tool(*verify, str(self.other.keyring), key=False, expect=1))
        data = iso.read_bytes()
        iso.write_bytes(b"\0" + data[1:])
        out_text = self.tool(*verify, str(self.keys.keyring), key=False, expect=1)
        self.assertIn("does not match SHA256SUMS", out_text)
        self.assertIn(f"{iso.name}.sig: does not verify", out_text)

    # --- apt itself -----------------------------------------------------------------------------
    def apt(self, keyring: Path, suite: str = "trixie-dev", *command: str, uri: str | None = None
            ) -> subprocess.CompletedProcess:
        root = self.tmp / "apt"
        for sub in ("etc/sources.list.d", "etc/trusted.gpg.d", "etc/preferences.d", "etc/apt.conf.d",
                    "state/lists/partial", "cache/archives/partial", "download"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        (root / "status").touch()
        (root / "etc/sources.list").write_text("")
        (root / "etc/sources.list.d/boswas.sources").write_text(
            f"Types: deb\nURIs: {uri or 'file:' + str(self.repo)}\nSuites: {suite}\nComponents: main\n"
            f"Signed-By: {keyring}\n")
        conf = root / "apt.conf"
        conf.write_text("\n".join([
            f'Dir "{root}/";', f'Dir::State "{root}/state/";', f'Dir::State::status "{root}/status";',
            f'Dir::Cache "{root}/cache/";', f'Dir::Etc "{root}/etc/";', 'Dir::Etc::SourceList "sources.list";',
            'Dir::Etc::SourceParts "sources.list.d";', 'Dir::Etc::Trusted "trusted.gpg";',
            'Dir::Etc::TrustedParts "trusted.gpg.d";', 'Dir::Etc::Parts "apt.conf.d";',
            'Dir::Etc::PreferencesParts "preferences.d";', 'APT::Architecture "amd64";',
            'APT::Architectures { "amd64"; };', 'Acquire::Languages "none";', 'Debug::NoLocking "true";',
            'APT::Sandbox::User "root";', 'Acquire::http::Proxy "DIRECT";', ""]))
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "APT_CONFIG": str(conf)}
        return subprocess.run(["apt-get", "-q", *command], capture_output=True, text=True, env=env,
                              cwd=root / "download", check=False)

    @unittest.skipUnless(HAVE_APT, "apt-get is not installed")
    def test_apt_accepts_the_signed_repository_and_downloads_verified_packages(self):
        self.publish()
        update = self.apt(self.keys.keyring, "trixie-dev", "update")
        self.assertEqual(update.returncode, 0, update.stdout + update.stderr)
        self.assertNotRegex(update.stdout + update.stderr, r"(?i)\b(W|E):")
        download = self.apt(self.keys.keyring, "trixie-dev", "download", "boswas-test-tool")
        self.assertEqual(download.returncode, 0, download.stdout + download.stderr)
        self.assertTrue(list((self.tmp / "apt/download").glob("boswas-test-tool_*.deb")))

    @unittest.skipUnless(HAVE_APT, "apt-get is not installed")
    def test_apt_fetches_indexes_by_hash_over_http(self):
        """Devices use HTTP(S): the indexes come from by-hash/ (apt's file: method cannot decompress them)."""
        self.publish()
        handler = functools.partial(QuietHandler, directory=str(self.repo))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            uri = f"http://127.0.0.1:{server.server_address[1]}/"
            update = self.apt(self.keys.keyring, "trixie-dev", "update", uri=uri)
            download = self.apt(self.keys.keyring, "trixie-dev", "download", "boswas-test-lib", uri=uri)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(update.returncode, 0, update.stdout + update.stderr)
        self.assertNotRegex(update.stdout + update.stderr, r"(?m)^(Ign|Err|W:|E:)")
        self.assertTrue(any("/by-hash/SHA512/" in p for p in QuietHandler.paths), QuietHandler.paths)
        self.assertEqual(download.returncode, 0, download.stdout + download.stderr)

    @unittest.skipUnless(HAVE_APT, "apt-get is not installed")
    def test_apt_refuses_a_tampered_release_a_foreign_key_and_a_tampered_package(self):
        self.publish()
        suite = self.repo / "dists/trixie-dev"
        # Signed by another key.
        update = self.apt(self.other.keyring, "trixie-dev", "update")
        self.assertNotEqual(update.returncode, 0, update.stdout)
        self.assertRegex(update.stdout + update.stderr, r"NO_PUBKEY|not signed|signature|Missing key")
        # Tampered metadata (one byte of the signed text).
        text = (suite / "InRelease").read_text()
        (suite / "InRelease").write_text(text.replace("Label: Boswas OS", "Label: Boswas 0S"))
        (suite / "Release").write_text((suite / "Release").read_text().replace("Label: Boswas OS", "Label: Boswas 0S"))
        shutil.rmtree(self.tmp / "apt", ignore_errors=True)
        update = self.apt(self.keys.keyring, "trixie-dev", "update")
        self.assertNotEqual(update.returncode, 0, update.stdout)
        self.assertRegex(update.stdout + update.stderr, r"BADSIG|signature|not signed|invalid")
        (suite / "InRelease").write_text(text)
        # A tampered package in the pool: apt refuses the download.
        shutil.rmtree(self.tmp / "apt", ignore_errors=True)
        self.assertEqual(self.apt(self.keys.keyring, "trixie-dev", "update").returncode, 0)
        deb = next((self.repo / "pool").rglob("boswas-test-tool_*.deb"))
        data = deb.read_bytes()
        deb.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        download = self.apt(self.keys.keyring, "trixie-dev", "download", "boswas-test-tool")
        self.assertNotEqual(download.returncode, 0)
        self.assertRegex(download.stdout + download.stderr, r"(?i)hash sum mismatch|size mismatch|hashes")

    @unittest.skipUnless(HAVE_APT, "apt-get is not installed")
    def test_a_mirror_cannot_serve_another_channel_in_place_of_this_one(self):
        """Security review, round 8 (office-release finding 5). All channels are signed with one key, and apt only
        warns ("Conflicting distribution") when the trixie-stable address serves trixie-dev's signed files. The pin
        that boswas-apt-sources writes next to the source keeps those packages from ever being installed."""
        self.publish("dev")
        shutil.copytree(self.repo / "dists/trixie-dev", self.repo / "dists/trixie-stable")   # the mirror's swap
        update = self.apt(self.keys.keyring, "trixie-stable", "update")
        self.assertEqual(update.returncode, 0, "apt itself only warns")
        self.assertIn("Conflicting distribution", update.stdout + update.stderr)
        self.assertEqual(self.apt(self.keys.keyring, "trixie-stable", "download", "boswas-test-tool").returncode, 0,
                         "without the pin the dev package is taken")
        (self.tmp / "apt/etc/preferences.d/boswas-channel.pref").write_text(self.channel_pin("stable"))
        download = self.apt(self.keys.keyring, "trixie-stable", "download", "boswas-test-lib")
        self.assertNotEqual(download.returncode, 0)
        self.assertIn("no candidate", download.stdout + download.stderr)
        # The right release at the right address is used as before.
        shutil.rmtree(self.repo / "dists/trixie-stable")
        shutil.rmtree(self.tmp / "apt")
        self.publish("stable")
        self.assertEqual(self.apt(self.keys.keyring, "trixie-stable", "update").returncode, 0)
        (self.tmp / "apt/etc/preferences.d/boswas-channel.pref").write_text(self.channel_pin("stable"))
        download = self.apt(self.keys.keyring, "trixie-stable", "download", "boswas-test-lib")
        self.assertEqual(download.returncode, 0, download.stdout + download.stderr)

    def channel_pin(self, channel: str) -> str:
        """The pin config/apt/boswas-apt-sources writes for ``channel`` (run against a temporary root)."""
        root = self.tmp / f"device-{channel}"
        for rel, text in (("usr/lib/os-release", "VERSION_CODENAME=trixie\n"),
                          ("usr/share/keyrings/boswas-archive-keyring.pgp", "key"),
                          ("etc/boswas/update.conf", f'CHANNEL="{channel}"\nREPOSITORY="https://repo.boswas.invalid/"\n')):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        script = HERE.parents[3] / "config/apt/boswas-apt-sources"
        subprocess.run(["sh", str(script)], check=True, capture_output=True,
                       env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "BOSWAS_ROOT": str(root)})
        return (root / "etc/apt/preferences.d/boswas-channel.pref").read_text()

    @unittest.skipUnless(HAVE_APT, "apt-get is not installed")
    def test_apt_refuses_expired_metadata(self):
        self.publish(now=NOW - 30 * 86400)
        update = self.apt(self.keys.keyring, "trixie-dev", "update")
        self.assertNotEqual(update.returncode, 0)
        self.assertIn("expired", update.stdout + update.stderr)


if __name__ == "__main__":
    unittest.main()
