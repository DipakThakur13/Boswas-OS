"""boswas-assistant: Boswas AI, the assistant that runs on this computer, in a window. See boswas-assistant(1)."""

from __future__ import annotations

import sys

from . import APP_ID, DISPLAY_NAME, PROGRAM, VERSION, engine

USAGE = """Usage: boswas-assistant [--model NAME] [--port N]

Boswas AI: the assistant that runs on this computer, in a window.

  --model NAME     use this model (a name of `boswas ai models`) instead of
                   the one Boswas AI chooses
  --port N         the port of the model's server on 127.0.0.1 (default 8080)
  --new-window     accepted: Boswas AI has one window, which comes forward
  --version        print the version and exit
  -h, --help       print this text and exit
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    words = [word for word in argv[1:] if word != "--new-window"]
    if "-h" in words or "--help" in words:
        sys.stdout.write(USAGE)
        return 0
    if "--version" in words:
        sys.stdout.write(f"{PROGRAM} {VERSION}\n")
        return 0
    try:
        engine.options(words)
    except ValueError as exc:
        sys.stderr.write(f"{PROGRAM}: {exc}\n{USAGE}")
        return 2
    import boswas_fluent as fluent

    from .window import AssistantWindow
    return fluent.run(APP_ID, AssistantWindow, argv=argv[:1] + words, display_name=DISPLAY_NAME, version=VERSION,
                      icon="boswas-assistant")


if __name__ == "__main__":
    sys.exit(main())
