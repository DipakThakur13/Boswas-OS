"""boswas-control-center: entry point of Boswas Control Center.

  boswas-control-center                    open the window
  boswas-control-center --page PAGE        open the window at PAGE, a category
                                           (system, network, ...) or a page
                                           (display, wifi, storage, ...);
                                           the keys of earlier versions lead to
                                           where their settings are now
  boswas-control-center --page PAGE --section SECTION
                                           and scroll to that settings section
                                           of the page (wi-fi, night-light, ...)
  boswas-control-center --page installed-apps --app ID
                                           open Apps > Installed apps at the
                                           application with the desktop file
                                           id ID (firefox-esr, org.kde.kate):
                                           its row is brought into view and
                                           marked; nothing is uninstalled until
                                           its Uninstall is pressed and
                                           confirmed. Start's "Uninstall" runs
                                           this.
  boswas-control-center --version

Only one Control Center runs per session (boswas_fluent.run): a second start
hands its arguments to the window that is already open, which comes to the
front and shows the page asked for, and then exits with 0.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import textwrap

from . import __version__
from .catalog import PAGE_KEYS
from .viewmodel import valid_desktop_id

DESKTOP_ID = "com.boswas.ControlCenter"
DISPLAY_NAME = "Boswas Control Center"
EXIT_ROOT = 4
SECTION_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
# The page --app belongs to: Apps > Installed apps.
APP_PAGE = "installed-apps"


def section_name(value: str) -> str:
    """A --section value: a section's title in lower case with dashes (argparse type)."""
    name = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    if not SECTION_RE.fullmatch(name):
        raise argparse.ArgumentTypeError("a section is named by its title, for example wi-fi or night-light")
    return name


def application_id(value: str) -> str:
    """An --app value: an application's desktop file id, with or without ".desktop" (argparse type).

    The value comes from another program (the shell, a command line): it is only ever compared with the ids of
    the applications Installed apps lists, never used as a path and never passed to a program.
    """
    name = value[:-len(".desktop")] if value.endswith(".desktop") else value
    if not valid_desktop_id(name):
        raise argparse.ArgumentTypeError("an application is named by its desktop file id, for example firefox-esr "
                                         "or org.kde.kate")
    return name


class _Help(argparse.HelpFormatter):
    """Help text that never breaks a page name at its hyphen."""

    def _split_lines(self, text, width):
        return textwrap.wrap(text, width, break_on_hyphens=False, break_long_words=False)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="boswas-control-center", formatter_class=_Help,
                                     description="Boswas Control Center: the settings hub of Boswas OS.")
    parser.add_argument("--page", choices=PAGE_KEYS, metavar="PAGE",
                        help="open this category or page: " + ", ".join(PAGE_KEYS))
    parser.add_argument("--section", type=section_name, metavar="SECTION",
                        help="with --page: scroll to this settings section of the page, named by its title in "
                             "lower case with dashes (wi-fi, night-light, date-time)")
    parser.add_argument("--app", type=application_id, metavar="ID",
                        help=f"with --page {APP_PAGE} (or without --page): show the application with this desktop "
                             "file id (firefox-esr, org.kde.kate) in Installed apps, ready to be uninstalled; "
                             "nothing is uninstalled before its Uninstall is pressed and confirmed")
    parser.add_argument("--security-notices", action="store_true",
                        help="show the desktop's device encryption and Secure Boot notices, then end (sign-in)")
    parser.add_argument("--version", action="version", version=f"boswas-control-center {__version__}")
    return parser


def requested_page(arguments: list[str]) -> tuple[str | None, str | None]:
    """(page, section) named by command-line arguments; never raises and never exits.

    Used for the arguments another start of the program handed over: what
    is not a known page or a well-formed section name is ignored.
    """
    page = section = None
    values = [a for a in arguments if isinstance(a, str)]
    for index, argument in enumerate(values):
        for option in ("--page", "--section"):
            if argument == option:
                value = values[index + 1] if index + 1 < len(values) else ""
            elif argument.startswith(option + "="):
                value = argument[len(option) + 1:]
            else:
                continue
            if option == "--page" and value in PAGE_KEYS:
                page = value
            elif option == "--section":
                try:
                    section = section_name(value)
                except argparse.ArgumentTypeError:
                    section = None
    return page, (section if page is not None else None)


def requested_app(arguments: list[str]) -> str | None:
    """The application --app names in command-line arguments, for Installed apps; never raises and never exits.

    Like requested_page(), for the arguments another start handed over: None unless the value is a well-formed
    desktop file id and the arguments name no other page than Installed apps (the last --page and --app count).
    """
    app = None
    other_page = False
    values = [a for a in arguments if isinstance(a, str)]
    for index, argument in enumerate(values):
        for option in ("--page", "--app"):
            if argument == option:
                value = values[index + 1] if index + 1 < len(values) else ""
            elif argument.startswith(option + "="):
                value = argument[len(option) + 1:]
            else:
                continue
            if option == "--page":
                other_page = value != APP_PAGE
            else:
                try:
                    app = application_id(value)
                except argparse.ArgumentTypeError:
                    app = None
    return None if other_page else app


def running_as_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    # --help and --version must work without a display, and a wrong page must be reported by the start
    # that named it, so parse before Qt starts; Qt's own options (-platform, -style, ...) are left to Qt.
    parser = _parser()
    options, _rest = parser.parse_known_args(argv[1:])
    if options.app is not None and options.page not in (None, APP_PAGE):
        parser.error(f"--app goes with --page {APP_PAGE}")
    if running_as_root():
        sys.stderr.write("boswas-control-center: runs as the desktop user, never as root\n")
        return EXIT_ROOT
    if options.security_notices:
        from .ui import securitynotices
        return securitynotices.main()

    import boswas_fluent as fluent

    from .backend import Backend
    from .ui.main_window import MainWindow

    windows: list = []

    def open_window(arguments: list[str]):
        page, section = requested_page(arguments)
        window = MainWindow(Backend(), initial_page=page, initial_section=section,
                            initial_app=requested_app(arguments))
        windows.append(window)
        return window

    try:
        code = fluent.run(DESKTOP_ID, open_window, argv=argv, display_name=DISPLAY_NAME, version=__version__,
                          icon="boswas-control-center")
    finally:
        for window in windows:
            window.shutdown()
    if any(window.runner.running() for window in windows):
        # A read (the security checks, the session service) is still running
        # and QThreadPool would wait for it at exit; it has no side effects.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    return code
