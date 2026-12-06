"""boswas-scanner: scan documents and pictures. See boswas-scanner(1)."""

from __future__ import annotations

import sys

from . import APP_ID, DISPLAY_NAME, PROGRAM

USAGE = """Usage: boswas-scanner [OPTION]...

Scan documents and pictures to PDF, PNG or JPEG files.

  --new-window   accepted, and the same as a start without it: Scanner has
                 one window, which comes forward
  --version      print the version and exit
  -h, --help     print this text and exit
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    words = [word for word in argv[1:] if word != "--new-window"]
    if "-h" in words or "--help" in words:
        sys.stdout.write(USAGE)
        return 0
    if "--version" in words:
        from .window import VERSION
        sys.stdout.write(f"{PROGRAM} {VERSION}\n")
        return 0
    if words:
        sys.stderr.write(f"{PROGRAM}: unexpected argument {words[0]!r}\n{USAGE}")
        return 2
    import boswas_fluent as fluent

    from .window import VERSION, ScannerWindow
    return fluent.run(APP_ID, ScannerWindow, argv=argv[:1], display_name=DISPLAY_NAME, version=VERSION,
                      icon="boswas-scanner")


if __name__ == "__main__":
    sys.exit(main())
