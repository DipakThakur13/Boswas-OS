"""boswas-docs: the guide to Boswas OS. See boswas-docs(1)."""

from __future__ import annotations

import shutil
import sys

from . import APP_ID, DISPLAY_NAME, PROGRAM, VERSION

USAGE = """Usage: boswas-docs [TOPIC]
       boswas-docs --list | --print TOPIC | --search WORD...

The guide to Boswas OS: how to use the desktop, the applications and Settings.

  TOPIC            open the guide at a chapter (files), at a section of one
                   (files#copying-and-moving) or at the chapter about an
                   application, named by its desktop entry (com.boswas.Files)
  --topic TOPIC    the same
  --list           print the chapters: the ID, a tab, the title
  --print TOPIC    print a chapter as plain text and exit; needs no desktop
  --search WORD... print the places that hold every word: the topic, a tab,
                   where it is; exit status 1 when there is none
  --new-window     accepted: Boswas Docs has one window, which comes forward
  --version        print the version and exit
  -h, --help       print this text and exit
"""


def _fail(message: str) -> int:
    sys.stderr.write(f"{PROGRAM}: {message}\n{USAGE}")
    return 2


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    words = [word for word in argv[1:] if word != "--new-window"]
    if "-h" in words or "--help" in words:
        sys.stdout.write(USAGE)
        return 0
    if "--version" in words:
        sys.stdout.write(f"{PROGRAM} {VERSION}\n")
        return 0
    option = words[0] if words and words[0].startswith("-") else ""
    if option in ("--list", "--print", "--search"):
        from .guide import GuideError, load, plain
        try:
            guide = load()
        except (GuideError, OSError) as exc:
            sys.stderr.write(f"{PROGRAM}: the guide cannot be read: {exc}\n")
            return 1
        rest = words[1:]
        if option == "--list":
            if rest:
                return _fail("--list takes no argument")
            sys.stdout.write("".join(f"{chapter.id}\t{chapter.title}\n" for chapter in guide.chapters))
            return 0
        if option == "--print":
            if len(rest) != 1 or rest[0].startswith("-"):
                return _fail("--print takes one TOPIC")
            place = guide.place(rest[0])
            if place is None:
                sys.stderr.write(f"{PROGRAM}: the guide has no chapter {rest[0][:80]!r} (--list prints them)\n")
                return 1
            width = min(shutil.get_terminal_size((80, 24)).columns - 2, 100) if sys.stdout.isatty() else 78
            sys.stdout.write(plain(guide.chapter(place[0]), width))
            return 0
        if not rest or any(word.startswith("-") for word in rest):
            return _fail("--search takes the words to look for")
        hits = guide.search(" ".join(rest))
        for hit in hits:
            sys.stdout.write(f"{hit.chapter}{'#' + hit.anchor if hit.anchor else ''}\t{hit.title}\n")
        return 0 if hits else 1
    if option == "--topic":
        if len(words) != 2 or words[1].startswith("-"):
            return _fail("--topic takes one TOPIC")
        topic = [words[1]]
    elif option:
        return _fail(f"unknown option {option!r}")
    elif len(words) > 1:
        return _fail("one TOPIC at most")
    else:
        topic = words[:1]
    import boswas_fluent as fluent

    from .window import DocsWindow
    return fluent.run(APP_ID, DocsWindow, argv=argv[:1] + topic, display_name=DISPLAY_NAME, version=VERSION,
                      icon="boswas-docs")


if __name__ == "__main__":
    sys.exit(main())
