"""check-sources.py: only Boswas's own packages may lack a Debian source (ADR-0080)."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check-sources.py"
spec = importlib.util.spec_from_file_location("check_sources", SCRIPT)
check_sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_sources)

HEADER = """This file contains the list of binary packages that are installed on the "live"
system (to which this source disc is a companion) for which a corresponding
source package is not included on this disc. This may be because the binary
package does not have a corresponding source package, or because the version of
the source package available was not the same as that of the binary.

"""


class CheckSourcesTest(unittest.TestCase):
    def run_on(self, text: str) -> tuple[int, list[str]]:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
            handle.write(text)
        try:
            return check_sources.main(["check-sources.py", handle.name]), check_sources.not_ours(text)
        finally:
            Path(handle.name).unlink()

    def test_boswas_packages_may_be_missing(self):
        text = HEADER + ("ii  boswas-desktop     3.0~alpha1   amd64        The native Boswas desktop\n"
                         "ii  boswas-cli:all     3.0~alpha1   all          Boswas OS tools\n")
        self.assertEqual(self.run_on(text), (0, []))

    def test_a_debian_package_without_its_source_fails(self):
        line = "ii  libfoo1:amd64       1.2-3+deb13u1 amd64       foo library"
        code, found = self.run_on(HEADER + "ii  boswas-apps  3.0~alpha1 all  apps\n" + line + "\n")
        self.assertEqual((code, found), (1, [line]))

    def test_a_package_that_is_not_installed_is_not_in_the_image(self):
        # live-build asks apt-get --only-source for the boot loader by its binary name; dpkg knows it
        # only as not installed. Its source comes from extra-sources.py.
        text = HEADER + "un  grub-pc        <none>       <none>       (no description available)\n"
        self.assertEqual(self.run_on(text), (0, []))
        removed = "rc  libbar2:amd64  2.0-1  amd64  bar library"
        self.assertEqual(self.run_on(HEADER + removed + "\n"), (1, [removed]), "config files left: still checked")

    def test_an_empty_or_absent_list_passes(self):
        self.assertEqual(self.run_on(""), (0, []))
        self.assertEqual(self.run_on(HEADER), (0, []), "the header alone")
        self.assertEqual(check_sources.main(["check-sources.py", "/nonexistent/missing.txt"]), 0)


if __name__ == "__main__":
    unittest.main()
