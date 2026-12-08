#!/usr/bin/env python3
"""Checks live-build's list of binary packages without their source (ADR-0080).

live-build's source stage writes source/missing-source.txt: a header, then one `dpkg -l` line per binary package
of the image whose source package it could not fetch. The Boswas packages (boswas-*) are not in Debian: their
source is the repository, shipped as the source-boswas tar. Any other package there means the image cannot be
given to anyone, so this prints those lines and exits 1; with none, it prints nothing and exits 0.

A line in package state n (not installed, version <none>) is no package of the image. live-build writes
one when it asks for a boot loader by its binary name (`un grub-pc <none>`): grub-pc is not a source
package. The boot loaders' sources are added by extra-sources.py, from what the binary stage installed.

    check-sources.py MISSING-SOURCE.TXT
"""

from __future__ import annotations

import re
import sys

# dpkg -l: the wanted state (u i r p h), the package state (n c H U F W t i), an optional error flag.
LINE = re.compile(r"^[uirph]([ncHUFWti])[R ]?\s+(\S+)\s+(\S+)")


def not_ours(text: str) -> list[str]:
    """The dpkg -l lines of packages other than Boswas's own."""
    found = []
    for line in text.splitlines():
        match = LINE.match(line)
        if not match:
            continue                      # the header and blank lines
        if match.group(1) == "n":
            continue                      # not installed: nothing of it is in the image
        name = match.group(2).split(":")[0]
        if not name.startswith("boswas-"):
            found.append(line.strip())
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write(__doc__.split("\n\n")[-1].strip() + "\n")
        return 2
    try:
        with open(argv[1], encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except FileNotFoundError:
        return 0
    missing = not_ours(text)
    for line in missing:
        print(line)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
