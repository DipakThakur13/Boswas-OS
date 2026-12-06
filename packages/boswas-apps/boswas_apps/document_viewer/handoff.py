"""Office documents that Document Viewer hands to LibreOffice (standard library only).

Document Viewer shows PDF documents. Asked to open a Word, Excel,
PowerPoint or OpenDocument file (by "Open with", a file dropped on it, its
own Open dialog or a command line), it starts LibreOffice with the file in
read-only view mode, ``libreoffice --view /absolute/path``, where the
document can be read at once and edited after "Edit Document". The file is
not converted in the background: a converted copy would lose what makes it
an office document (editing, comments, tracked changes, macro warnings), and
LibreOffice would import the untrusted file just the same, without the user
seeing it. A file is an office document by its extension, unless its
content says it is a PDF (which Document Viewer then opens itself).

LibreOffice is started like any other program here: an argument list with an
absolute path, no shell, in its own session, with no input.
"""

from __future__ import annotations

import os
import subprocess

LIBREOFFICE = "/usr/bin/libreoffice"
KINDS = {
    "Word document": (".doc", ".docx", ".docm", ".dot", ".dotx", ".dotm", ".rtf", ".odt", ".ott", ".fodt", ".wpd"),
    "Excel workbook": (".xls", ".xlsx", ".xlsm", ".xlsb", ".xlt", ".xltx", ".ods", ".ots", ".fods"),
    "PowerPoint presentation": (".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".pot", ".potx", ".odp", ".otp",
                                ".fodp"),
    "drawing": (".odg", ".otg", ".vsd", ".vsdx", ".pub"),
}
EXTENSIONS = {ext: kind for kind, extensions in KINDS.items() for ext in extensions}
PDF_SNIFF = 1024


def is_pdf(path: str) -> bool:
    """Whether the file starts like a PDF (the header may follow up to 1 KiB of other bytes)."""
    try:
        with open(path, "rb") as handle:
            return b"%PDF-" in handle.read(PDF_SNIFF)
    except OSError:
        return False


def office_kind(path: str) -> str:
    """"Word document", "Excel workbook", ... for an office file; "" for anything else (and for a PDF)."""
    kind = EXTENSIONS.get(os.path.splitext(path)[1].casefold(), "")
    return "" if not kind or is_pdf(path) else kind


def available() -> bool:
    return os.access(LIBREOFFICE, os.X_OK)


def argv(path: str) -> list[str]:
    """libreoffice --view PATH, for an existing regular file named by its absolute path."""
    if (not isinstance(path, str) or not os.path.isabs(path) or "\0" in path or "\n" in path
            or not os.path.isfile(path)):
        raise ValueError("not a file that can be opened")
    return [LIBREOFFICE, "--view", os.path.normpath(path)]


def hand_off(path: str) -> None:
    """Start LibreOffice with the document; OSError when it cannot be started."""
    subprocess.Popen(argv(path), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, start_new_session=True)
