"""An answer of the model, taken apart for the window: paragraphs, headings, lists, tables, and blocks of code.
No Qt.

    pieces(text)      the answer as ``Text`` and ``Code`` pieces, in order
    lines(text)       a ``Text`` piece as ``Line``s: what kind of line, how deep, its runs
    runs(text)        a line as ``Run``s: plain, strong or code

This is not Markdown. It knows the few marks language models write (``#`` headings, ``-`` and ``1.`` lists,
``**strong**``, `` `code` ``, fenced code, tables with ``|``) and leaves everything else as it stands: an address, a
link, an image or a piece of HTML is shown as the letters it is made of. Nothing here makes a link, loads
anything or drops a character that it does not show some other way, and the window draws what comes out letter by
letter (never as HTML), so that what the model writes cannot turn into anything but text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FENCE = re.compile(r"^(?P<indent>[ \t]*)(?P<mark>`{3,}|~{3,})[ \t]*(?P<language>[^\s`]*)[^`]*$")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(\S.*?)[ \t]*#*$")
_BULLET = re.compile(r"^([ \t]*)[-*+\u2022][ \t]+(\S.*)$")
_NUMBER = re.compile(r"^([ \t]*)(\d{1,3}[.)])[ \t]+(\S.*)$")
_ROW = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_RULE_CELL = re.compile(r"^:?-{1,}:?$")
_RUN = re.compile(r"(?P<ticks>`+)(?P<code>.+?)(?P=ticks)(?!`)|\*\*(?P<strong>\S(?:.*?\S)?)\*\*")
MAX_DEPTH = 4
MAX_COLUMNS = 12


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Code:
    text: str
    language: str = ""                  # as the model wrote it, in lower case
    closed: bool = True                 # False while the block is still being written


@dataclass(frozen=True)
class Run:
    text: str
    kind: str = ""                      # "", "strong" or "code"


@dataclass(frozen=True)
class Line:
    kind: str                           # "text", "heading", "bullet", "number", "table" or "blank"
    runs: tuple[Run, ...] = ()
    level: int = 0                      # of a heading: 1 to 6; of a list: how deep, from 0
    mark: str = ""                      # of a numbered item: "1."
    rows: tuple[tuple[tuple[Run, ...], ...], ...] = ()      # of a table: its rows, each cell as runs


def pieces(text: str) -> list[Text | Code]:
    """The answer in its pieces. A fence that is not closed yet is code up to where the text ends."""
    found: list[Text | Code] = []
    words: list[str] = []
    code: list[str] | None = None
    fence, language, indent = "", "", ""

    def flush() -> None:
        body = "\n".join(words).strip("\n")
        words.clear()
        if body.strip():
            found.append(Text(body))

    for line in text.split("\n"):
        match = _FENCE.match(line)
        if code is None:
            if match:
                flush()
                code, fence, language, indent = [], match["mark"], match["language"].lower(), match["indent"]
            else:
                words.append(line)
        elif match and match["mark"][0] == fence[0] and len(match["mark"]) >= len(fence) and not match["language"]:
            found.append(Code("\n".join(code), language))
            code = None
        else:
            code.append(line[len(indent):] if indent and line.startswith(indent) else line)
    if code is not None:
        found.append(Code("\n".join(code), language, closed=False))
    flush()
    return found


def runs(text: str) -> tuple[Run, ...]:
    """A line's runs. A mark that is not closed is shown as it is written."""
    found, at = [], 0
    for match in _RUN.finditer(text):
        if match.start() > at:
            found.append(Run(text[at:match.start()]))
        if match["code"] is not None:
            found.append(Run(match["code"], "code"))
        else:
            found += [Run(run.text, run.kind or "strong") for run in runs(match["strong"])]
        at = match.end()
    if at < len(text):
        found.append(Run(text[at:]))
    return tuple(found)


def _depth(indent: str) -> int:
    return min(len(indent.replace("\t", "    ")) // 2, MAX_DEPTH)


def _cells(line: str) -> list[str]:
    """The cells of a table's row. A ``|`` inside `` `code` `` or after a backslash belongs to its cell."""
    cells, cell, ticks, at = [], "", False, 0
    body = line.strip()[1:-1]
    while at < len(body):
        char = body[at]
        if char == "\\" and body[at + 1:at + 2] == "|":
            cell, at = cell + "|", at + 2
            continue
        if char == "`":
            ticks = not ticks
        if char == "|" and not ticks:
            cells.append(cell.strip())
            cell = ""
        else:
            cell += char
        at += 1
    return [*cells, cell.strip()]


def _table(rows: list[str]) -> Line | None:
    """Rows between ``|`` as a table: a heading, the line of dashes under it, the rest. None when it is not one."""
    if len(rows) < 2:
        return None
    parsed = [_cells(row) for row in rows]
    if not all(_RULE_CELL.match(cell) for cell in parsed[1]) or not 1 <= len(parsed[0]) <= MAX_COLUMNS:
        return None
    if any(len(row) > len(parsed[0]) for row in parsed):    # a cell would be dropped: shown as it is written
        return None
    width = len(parsed[0])
    body = [row + [""] * (width - len(row)) for row in [parsed[0], *parsed[2:]]]
    return Line("table", rows=tuple(tuple(runs(cell) for cell in row) for row in body))


def lines(text: str) -> list[Line]:
    """A ``Text`` piece line by line."""
    found: list[Line] = []
    waiting = text.split("\n")
    at = 0
    while at < len(waiting):
        line = waiting[at]
        if _ROW.match(line):
            end = at
            while end < len(waiting) and _ROW.match(waiting[end]):
                end += 1
            table = _table(waiting[at:end])
            if table is not None:
                found.append(table)
                at = end
                continue
        at += 1
        if not line.strip():
            found.append(Line("blank"))
        elif match := _HEADING.match(line):
            found.append(Line("heading", runs(match[2]), level=len(match[1])))
        elif match := _BULLET.match(line):
            found.append(Line("bullet", runs(match[2]), level=_depth(match[1])))
        elif match := _NUMBER.match(line):
            found.append(Line("number", runs(match[3]), level=_depth(match[1]), mark=match[2]))
        else:
            found.append(Line("text", runs(line)))
    return found
