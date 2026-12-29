"""The guide of Boswas Docs: its chapters, read from the files in ``guide/``, and the search over them. No Qt.

A chapter is one file, ``NN-ID.md``: a head of ``key: value`` lines, a line ``---``, then the text in a small,
strict subset of Markdown. What is not listed here is an error, so that a typing mistake cannot ship as odd text:

    ## Section            a section (``###`` for a part of one); its anchor is the heading in lower case with dashes
    text                  a paragraph: consecutive lines, ended by an empty line
    - item                a list (``1. item`` for steps); a line indented by two spaces continues the item
    | a | b |             a table: the first row is its head, the second ``|---|---|``
    > Note: text          a note (also ``Tip:`` and ``Important:``); a line ``> more`` continues it

In text: ``**strong**``, `` `keys or names as typed` `` and ``[words](target)``. A target is ``topic:ID``,
``topic:ID#anchor`` or ``#anchor`` (a place in the guide), ``settings:PAGE`` or ``settings:PAGE/SECTION`` (a page
of Settings) or ``app:DESKTOP-ID`` (an application); ``links.py`` says what each may be. A backslash before
``*``, `` ` ``, ``[``, ``]``, ``|`` or a backslash takes that character as it is.

The head: ``id`` (the ID of the file name), ``title``, ``group`` (one of ``GROUPS``), ``icon`` (an icon name),
``summary`` (one sentence), ``keywords`` (words the search finds the chapter by, separated by commas) and, where
the chapter is the help of applications, ``apps`` (``DESKTOP-ID`` or ``DESKTOP-ID#anchor``, separated by commas).
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

GUIDE_DIR = Path(__file__).resolve().parent / "guide"
GROUPS = ("Get started", "Applications", "Settings and devices", "Software", "Security and privacy", "Help")
NOTES = ("Note", "Tip", "Important")
MAX_FILE = 256 * 1024               # a chapter is a few pages of text
HEAD_KEYS = ("id", "title", "group", "icon", "summary", "keywords", "apps")
REQUIRED = ("id", "title", "group", "icon", "summary")

_ID = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_FILE = re.compile(r"^(\d{2})-([a-z][a-z0-9-]{0,39})\.md$")
_ICON = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_ANCHOR = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_APP = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,99}$")
_STEP = re.compile(r"^(\d{1,2})\. +(.*)$")
_TABLE_RULE = re.compile(r"^\|(?: *:?-{3,}:? *\|)+$")
_WORD = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")
_ESCAPABLE = "*`[]|\\"
SEPARATOR = " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "      # between a chapter and its section


class GuideError(Exception):
    """A chapter that does not follow the format: which file, which line, what is wrong."""

    def __init__(self, source: str, line: int, message: str) -> None:
        super().__init__(f"{source}:{line}: {message}" if line else f"{source}: {message}")
        self.source, self.line, self.message = source, line, message


@dataclass(frozen=True)
class Span:
    """A run of text: ``text`` as it is, ``strong``, ``code`` (keys, names as typed) or ``link`` (with a target)."""
    kind: str
    text: str
    target: str = ""


Spans = tuple[Span, ...]


@dataclass(frozen=True)
class Block:
    """A heading, a paragraph, a list (``list``) or steps (``steps``), a table or a note."""
    kind: str
    spans: Spans = ()                               # heading, paragraph, note
    level: int = 0                                  # heading: 2 or 3
    anchor: str = ""                                # heading
    label: str = ""                                 # note: one of NOTES
    items: tuple[Spans, ...] = ()                   # list, steps
    rows: tuple[tuple[Spans, ...], ...] = ()        # table: the first row is its head


@dataclass(frozen=True)
class Chapter:
    id: str
    title: str
    group: str
    icon: str
    summary: str
    keywords: tuple[str, ...]
    apps: tuple[tuple[str, str], ...]               # (desktop entry ID, anchor or "")
    blocks: tuple[Block, ...]
    order: int = 0

    def sections(self, deepest: int = 3) -> list[tuple[int, str, str]]:
        """(level, anchor, title) of the headings down to ``deepest``, in reading order."""
        return [(block.level, block.anchor, plain_spans(block.spans)) for block in self.blocks
                if block.kind == "heading" and block.level <= deepest]

    def anchors(self) -> set[str]:
        return {block.anchor for block in self.blocks if block.kind == "heading"}

    def targets(self) -> list[str]:
        """Every link target of the chapter, in reading order."""
        return [span.target for spans in _all_spans(self.blocks) for span in spans if span.kind == "link"]


@dataclass(frozen=True)
class Hit:
    """A place the search found: the chapter, the section (``anchor`` empty: the chapter itself), a line of it."""
    chapter: str
    anchor: str
    title: str                                      # "Files" or "Files › Copying and moving"
    snippet: str
    score: float = field(compare=False, default=0.0)


# --- reading a chapter -----------------------------------------------------------------------------------------

def slug(text: str) -> str:
    """The anchor of a heading: its words in lower case, joined by dashes."""
    return "-".join(re.findall(r"[a-z0-9]+", text.casefold()))


def plain_spans(spans: Spans) -> str:
    return "".join(span.text for span in spans)


def _all_spans(blocks: tuple[Block, ...]):
    for block in blocks:
        if block.spans:
            yield block.spans
        yield from block.items
        for row in block.rows:
            yield from row


def parse_spans(text: str, source: str = "", line: int = 0) -> Spans:
    """The spans of a line of text. Markers have to be closed; a link has words and a target."""
    spans: list[Span] = []
    plain: list[str] = []

    def flush() -> None:
        if plain:
            spans.append(Span("text", "".join(plain)))
            plain.clear()

    def until(start: int, closing: str, what: str) -> int:
        at = start
        while at < len(text):
            if text[at] == "\\" and at + 1 < len(text) and text[at + 1] in _ESCAPABLE:
                at += 2
            elif text.startswith(closing, at):
                return at
            else:
                at += 1
        raise GuideError(source, line, f"{what} is not closed")

    def unescape(piece: str) -> str:
        return re.sub(r"\\([*`\[\]|\\])", r"\1", piece)

    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text) and text[index + 1] in _ESCAPABLE:
            plain.append(text[index + 1])
            index += 2
        elif text.startswith("**", index):
            end = until(index + 2, "**", "** (strong)")
            inner = unescape(text[index + 2:end])
            if not inner.strip() or "`" in inner or "[" in inner:
                raise GuideError(source, line, "strong text is plain words")
            flush()
            spans.append(Span("strong", inner))
            index = end + 2
        elif char == "*":
            raise GuideError(source, line, "a single * (write \\* for the character, ** for strong)")
        elif char == "`":
            end = text.find("`", index + 1)
            if end < 0:
                raise GuideError(source, line, "` (code) is not closed")
            if end == index + 1:
                raise GuideError(source, line, "empty ` `")
            flush()
            spans.append(Span("code", text[index + 1:end]))
            index = end + 1
        elif char == "[":
            end = until(index + 1, "](", "[ (a link)")
            close = text.find(")", end + 2)
            if close < 0:
                raise GuideError(source, line, "a link's target is not closed")
            words, target = unescape(text[index + 1:end]), text[end + 2:close]
            if not words.strip() or not target or any(c.isspace() for c in target):
                raise GuideError(source, line, "a link is [words](target)")
            flush()
            spans.append(Span("link", words, target))
            index = close + 1
        else:
            plain.append(char)
            index += 1
    flush()
    return tuple(spans)


def _cells(row: str, source: str, line: int) -> list[str]:
    """The cells of a table row ``| a | b |`` (``\\|`` is a bar inside a cell)."""
    if not row.endswith("|"):
        raise GuideError(source, line, "a table row ends with |")
    cells, cell, index = [], [], 1
    while index < len(row):
        if row[index] == "\\" and index + 1 < len(row) and row[index + 1] in _ESCAPABLE:
            cell.append(row[index:index + 2])
            index += 2
            continue
        if row[index] == "`":                       # a bar inside code is part of the code
            end = row.find("`", index + 1)
            if end < 0:
                raise GuideError(source, line, "` (code) is not closed")
            cell.append(row[index:end + 1])
            index = end + 1
            continue
        if row[index] == "|":
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(row[index])
        index += 1
    return cells


def parse_body(lines: list[str], source: str = "", first_line: int = 1) -> tuple[Block, ...]:
    blocks: list[Block] = []
    anchors: set[str] = set()
    index = 0

    def spans(text: str, at: int) -> Spans:
        return parse_spans(text, source, first_line + at)

    while index < len(lines):
        line = lines[index]
        number = first_line + index
        if "\t" in line:
            raise GuideError(source, number, "a tab (use spaces)")
        if line != line.rstrip():
            raise GuideError(source, number, "spaces at the end of the line")
        if not line:
            index += 1
            continue
        if line.startswith("#"):
            marks = len(line) - len(line.lstrip("#"))
            title = line[marks:]
            if marks not in (2, 3) or not title.startswith(" ") or not title.strip():
                raise GuideError(source, number, "a heading is '## Title' or '### Title'")
            heading = spans(title.strip(), index)
            if any(span.kind == "link" for span in heading):
                raise GuideError(source, number, "a heading holds no link")
            anchor = slug(plain_spans(heading))
            if not _ANCHOR.match(anchor) or anchor in anchors:
                raise GuideError(source, number, f"the heading's anchor {anchor!r} is empty, longer than 64 "
                                                 "characters or used twice")
            anchors.add(anchor)
            blocks.append(Block("heading", heading, level=marks, anchor=anchor))
            index += 1
        elif line.startswith("- ") or _STEP.match(line):
            ordered = not line.startswith("- ")
            items: list[tuple[int, str]] = []
            while index < len(lines) and lines[index]:
                current = lines[index]
                step = _STEP.match(current)
                if not ordered and current.startswith("- "):
                    items.append((index, current[2:].strip()))
                elif ordered and step:
                    if int(step.group(1)) != len(items) + 1:
                        raise GuideError(source, first_line + index, "steps are numbered 1., 2., 3. in order")
                    items.append((index, step.group(2).strip()))
                elif current.startswith("  ") and current.strip() and items:
                    items[-1] = (items[-1][0], items[-1][1] + " " + current.strip())
                else:
                    raise GuideError(source, first_line + index,
                                     "inside a list: an item, or a line indented by two spaces")
                index += 1
            blocks.append(Block("steps" if ordered else "list", items=tuple(spans(text, at) for at, text in items)))
        elif line.startswith("|"):
            rows: list[tuple[int, list[str]]] = []
            start = index
            while index < len(lines) and lines[index].startswith("|"):
                if index == start + 1:
                    if not _TABLE_RULE.match(lines[index]):
                        raise GuideError(source, first_line + index, "the second row of a table is |---|---|")
                else:
                    rows.append((index, _cells(lines[index], source, first_line + index)))
                index += 1
            if index < len(lines) and lines[index]:
                raise GuideError(source, first_line + index, "an empty line ends a table")
            if len(rows) < 2 or index - start < 3:
                raise GuideError(source, number, "a table has a head, |---|---| and at least one row")
            width = len(rows[0][1])
            if lines[start + 1].count("|") - 1 != width or any(len(cells) != width for _at, cells in rows):
                raise GuideError(source, number, "every row of a table has as many cells as its head")
            blocks.append(Block("table", rows=tuple(tuple(spans(cell, at) for cell in cells) for at, cells in rows)))
        elif line.startswith(">"):
            parts: list[str] = []
            start = index
            while index < len(lines) and lines[index].startswith(">"):
                if not lines[index].startswith("> ") or not lines[index][2:].strip():
                    raise GuideError(source, first_line + index, "a note's line is '> text'")
                parts.append(lines[index][2:].strip())
                index += 1
            label, colon, rest = parts[0].partition(":")
            if not colon or label not in NOTES or not rest.strip():
                raise GuideError(source, number, "a note begins '> Note:', '> Tip:' or '> Important:'")
            parts[0] = rest.strip()
            blocks.append(Block("note", spans(" ".join(parts), start), label=label))
        elif line.startswith(" "):
            raise GuideError(source, number, "a line that begins with a space outside a list")
        else:
            parts = []
            start = index
            while index < len(lines) and lines[index] and not lines[index].startswith(("#", "- ", "|", ">", " ")) \
                    and not _STEP.match(lines[index]):
                if lines[index] != lines[index].rstrip() or "\t" in lines[index]:
                    raise GuideError(source, first_line + index, "a tab, or spaces at the end of the line")
                parts.append(lines[index])
                index += 1
            if index < len(lines) and lines[index]:
                raise GuideError(source, first_line + index, "an empty line separates a paragraph from what follows")
            blocks.append(Block("paragraph", spans(" ".join(parts), start)))
    return tuple(blocks)


def parse_chapter(text: str, source: str = "", order: int = 0, expected_id: str | None = None) -> Chapter:
    if "\r" in text or "\x00" in text:
        raise GuideError(source, 0, "the file has carriage returns or NUL characters")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    head: dict[str, str] = {}
    body_start = None
    for index, line in enumerate(lines):
        if line == "---":
            body_start = index + 1
            break
        key, colon, value = line.partition(":")
        if not colon or key not in HEAD_KEYS or key in head or not value.strip() or value != " " + value.strip():
            raise GuideError(source, index + 1, "the head is 'key: value' lines (" + ", ".join(HEAD_KEYS)
                             + "), each once, then a line ---")
        head[key] = value.strip()
    if body_start is None:
        raise GuideError(source, 0, "no line --- after the head")
    missing = [key for key in REQUIRED if key not in head]
    if missing:
        raise GuideError(source, 0, "the head lacks " + ", ".join(missing))
    if not _ID.match(head["id"]) or (expected_id is not None and head["id"] != expected_id):
        raise GuideError(source, 0, f"id {head['id']!r} is not the file's ID")
    if head["group"] not in GROUPS:
        raise GuideError(source, 0, f"group {head['group']!r} is not one of: " + ", ".join(GROUPS))
    if not _ICON.match(head["icon"]):
        raise GuideError(source, 0, f"icon {head['icon']!r} is not an icon name")
    if len(head["title"]) > 60 or len(head["summary"]) > 160:
        raise GuideError(source, 0, "the title has at most 60 characters, the summary at most 160")
    keywords = tuple(word.strip() for word in head.get("keywords", "").split(",") if word.strip())
    apps: list[tuple[str, str]] = []
    for entry in (part.strip() for part in head.get("apps", "").split(",")):
        if not entry:
            continue
        app, _hash, anchor = entry.partition("#")
        if not _APP.match(app) or (anchor and not _ANCHOR.match(anchor)):
            raise GuideError(source, 0, f"apps: {entry!r} is not DESKTOP-ID or DESKTOP-ID#anchor")
        apps.append((app, anchor))
    blocks = parse_body(lines[body_start:], source, body_start + 1)
    if not blocks:
        raise GuideError(source, 0, "the chapter has no text")
    chapter = Chapter(head["id"], head["title"], head["group"], head["icon"], head["summary"], keywords,
                      tuple(apps), blocks, order)
    for app, anchor in apps:
        if anchor and anchor not in chapter.anchors():
            raise GuideError(source, 0, f"apps: {app}#{anchor} names a section the chapter does not have")
    return chapter


# --- the guide ---------------------------------------------------------------------------------------------------

class Guide:
    """The chapters in reading order: by group (``GROUPS``), then by the number of the file."""

    def __init__(self, chapters: list[Chapter]) -> None:
        ranked = sorted(chapters, key=lambda chapter: (GROUPS.index(chapter.group), chapter.order, chapter.id))
        self.chapters: tuple[Chapter, ...] = tuple(ranked)
        self._by_id = {chapter.id: chapter for chapter in self.chapters}
        if len(self._by_id) != len(self.chapters):
            raise GuideError("guide", 0, "two chapters have the same id")
        self._index: list[tuple] | None = None

    def __len__(self) -> int:
        return len(self.chapters)

    def chapter(self, chapter_id: str) -> Chapter:
        return self._by_id[chapter_id]

    def has(self, chapter_id: str) -> bool:
        return chapter_id in self._by_id

    def groups(self) -> list[tuple[str, list[Chapter]]]:
        """(group, its chapters) for the groups that have a chapter, in reading order."""
        found = [(group, [chapter for chapter in self.chapters if chapter.group == group]) for group in GROUPS]
        return [(group, chapters) for group, chapters in found if chapters]

    def place(self, text: str) -> tuple[str, str] | None:
        """(chapter, anchor) of a place named ``ID``, ``ID#anchor`` or by an application's desktop entry ID
        (``com.boswas.Files``, with or without ``.desktop``); None when the guide has no such place."""
        text = text.strip()
        if text.endswith(".desktop"):
            text = text[:-len(".desktop")]
        chapter_id, _hash, anchor = text.partition("#")
        chapter = self._by_id.get(chapter_id)
        if chapter is not None:
            return (chapter.id, anchor) if not anchor or anchor in chapter.anchors() else None
        for candidate in self.chapters:
            for app, app_anchor in candidate.apps:
                if app == text:
                    return candidate.id, app_anchor
        return None

    def applications(self) -> dict[str, tuple[str, str]]:
        """Desktop entry ID -> (chapter, anchor) for every application a chapter is the help of."""
        return {app: (chapter.id, anchor) for chapter in self.chapters for app, anchor in chapter.apps}

    # --- search ---

    def _entries(self) -> list[tuple]:
        """Per chapter and per section: (chapter, anchor, heading, its own words, the words of its text, the
        text, the chapter's words). A chapter's own words are its title and keywords; a section's, its heading."""
        if self._index is None:
            index: list[tuple] = []
            for chapter in self.chapters:
                shared = _words(" ".join((chapter.title, *chapter.keywords)))
                parts: list[tuple[str, str, list[str]]] = [("", chapter.title, [chapter.summary])]
                for block in chapter.blocks:
                    if block.kind == "heading":
                        parts.append((block.anchor, plain_spans(block.spans), []))
                    else:
                        parts[-1][2].append(block_text(block))
                for anchor, heading, texts in parts:
                    text = " ".join(part for part in texts if part)
                    own = _words(heading) if anchor else shared
                    index.append((chapter, anchor, heading, own, _words(text), text, shared))
            self._index = index
        return self._index

    def search(self, query: str, limit: int = 40) -> list[Hit]:
        """The places that hold every word of ``query`` (a word matches the start of a word), best first.

        A chapter is found by its title and keywords; a section by its heading and text, where the chapter's
        title and keywords may stand in for some of the words but not for all of them.
        """
        tokens = _query(query)
        if not tokens:
            return []
        phrase = " ".join(tokens)
        hits: list[Hit] = []
        for chapter, anchor, heading, own, body, text, shared in self._entries():
            score, in_section = 0.0, False
            for token in tokens:
                if _has(own, token):
                    score += 10 if not anchor else 6
                    in_section = True
                elif _has(body, token):
                    score += 1 + min(_count(body, token), 5) * 0.2
                    in_section = True
                elif anchor and _has(shared, token):
                    score += 0.5
                else:
                    score = -1.0
                    break
            if score < 0 or not in_section:
                continue
            if phrase in " ".join(_query(heading)):             # the words, in this order, are in the heading
                score += 5
            title = chapter.title + SEPARATOR + heading if anchor else chapter.title
            hits.append(Hit(chapter.id, anchor, title, _snippet(text, tokens) or chapter.summary, score))
        order = {chapter.id: position for position, chapter in enumerate(self.chapters)}
        hits.sort(key=lambda hit: (-hit.score, order[hit.chapter]))
        return hits[:limit]


def load(directory: Path | str | None = None) -> Guide:
    """The guide of ``directory`` (default: the one of this package). Raises GuideError for a wrong file."""
    directory = Path(directory) if directory is not None else GUIDE_DIR
    chapters = []
    for path in sorted(directory.iterdir()) if directory.is_dir() else []:
        if path.name.startswith(".") or path.is_dir():
            continue
        match = _FILE.match(path.name)
        if not match:
            raise GuideError(path.name, 0, "a chapter's file is NN-ID.md")
        if path.is_symlink() or path.stat().st_size > MAX_FILE:
            raise GuideError(path.name, 0, "a link, or larger than a chapter may be")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise GuideError(path.name, 0, f"not UTF-8: {exc.reason}") from None
        chapters.append(parse_chapter(text, path.name, int(match.group(1)), match.group(2)))
    if not chapters:
        raise GuideError(str(directory), 0, "no chapters")
    return Guide(chapters)


# --- words -------------------------------------------------------------------------------------------------------

def _words(text: str) -> dict[str, int]:
    """The words of a text and how often each occurs. "Wi-Fi" counts as wi-fi's parts and as "wifi"."""
    found: dict[str, int] = {}
    for word in _WORD.findall(text.casefold()):
        parts = re.split(r"[-']", word)
        for part in (*parts, "".join(parts)) if len(parts) > 1 else parts:
            found[part] = found.get(part, 0) + 1
    return found


def _query(text: str) -> list[str]:
    """The words asked for: "wi-fi" is asked for as "wifi"; at most eight words of at most 40 characters."""
    tokens = ["".join(re.split(r"[-']", word))[:40] for word in _WORD.findall(text.casefold()[:400])]
    return list(dict.fromkeys(tokens))[:8]


def _has(words: dict[str, int], token: str) -> bool:
    if token in words:
        return True
    return len(token) > 1 and any(word.startswith(token) for word in words)


def _count(words: dict[str, int], token: str) -> int:
    return sum(count for word, count in words.items() if word == token or (len(token) > 1 and word.startswith(token)))


def _snippet(text: str, tokens: list[str], width: int = 150) -> str:
    """A line of ``text`` around the first word that matches, cut at words."""
    text = " ".join(text.split())
    first = None
    for match in _WORD.finditer(text.casefold()):
        parts = re.split(r"[-']", match.group())
        if any(part == token or (len(token) > 1 and part.startswith(token))
               for token in tokens for part in (*parts, "".join(parts))):
            first = match.start()
            break
    if first is None:
        return textwrap.shorten(text, width, placeholder="…") if text else ""
    start = max(0, first - width // 3)
    if start:
        start = text.find(" ", start) + 1 or start
    piece = text[start:start + width]
    if start + width < len(text):
        piece = piece[:piece.rfind(" ")] + "…" if " " in piece else piece + "…"
    return ("…" if start else "") + piece


# --- plain text --------------------------------------------------------------------------------------------------

def block_text(block: Block) -> str:
    """A block as one line of words (for the search and for snippets)."""
    if block.kind in ("list", "steps"):
        return " ".join(plain_spans(item) for item in block.items)
    if block.kind == "table":
        return " ".join(plain_spans(cell) for row in block.rows for cell in row)
    return plain_spans(block.spans)


def plain(chapter: Chapter, width: int = 78) -> str:
    """The chapter as plain text of ``width`` columns: what ``boswas-docs --print`` writes."""
    width = max(40, min(width, 200))
    out: list[str] = [chapter.title.upper(), "", *textwrap.wrap(chapter.summary, width), ""]

    def wrap(text: str, first: str = "", rest: str = "") -> list[str]:
        return textwrap.wrap(text, width, initial_indent=first, subsequent_indent=rest,
                             break_long_words=False, break_on_hyphens=False) or [first.rstrip()]

    for block in chapter.blocks:
        if block.kind == "heading":
            title = wrap(plain_spans(block.spans))
            out += [*title, ("=" if block.level == 2 else "-") * max(len(line) for line in title), ""]
        elif block.kind == "paragraph":
            out += [*wrap(plain_spans(block.spans)), ""]
        elif block.kind == "note":
            out += [*wrap(plain_spans(block.spans), f"  {block.label}: ", "  "), ""]
        elif block.kind in ("list", "steps"):
            for number, item in enumerate(block.items, 1):
                mark = f"{number:>2}. " if block.kind == "steps" else "  - "
                out += wrap(plain_spans(item), mark, " " * len(mark))
            out.append("")
        elif block.kind == "table":
            rows = [[plain_spans(cell) for cell in row] for row in block.rows]
            first = min(max(len(row[0]) for row in rows), width // 3)
            for position, row in enumerate(rows):
                rest = "; ".join(cell for cell in row[1:] if cell)
                heads = textwrap.wrap(row[0], first, break_long_words=False, break_on_hyphens=False) or [""]
                lines = textwrap.wrap(rest, max(20, width - first - 2), break_long_words=False,
                                      break_on_hyphens=False) or [""]
                for line in range(max(len(heads), len(lines))):
                    left = heads[line] if line < len(heads) else ""
                    right = lines[line] if line < len(lines) else ""
                    out.append(f"{left:<{first}}  {right}".rstrip())
                if position == 0:
                    out.append("-" * min(width, first + 2 + max((len(line) for line in lines), default=0)))
            out.append("")
    while out and not out[-1]:
        out.pop()
    return "\n".join(out) + "\n"
