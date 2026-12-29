"""Which language a text is written in, and the lexer that finds what to colour (standard library only, no Qt).

A language is a table (``languages.py``): states, and in each state rules
made of a regular expression, the kind of text it matches and what happens
to the stack of states. ``Lexer.lex(line, stack)`` goes through one line and
returns what it found as ``(start, length, kind)`` in the order of the
text, with the stack the next line starts from: a block comment, a
triple-quoted string or a here-document is a state that stays on the stack
over the end of the line. Positions are indices of the Python string; the
highlighter turns them into those of a Qt document.

The time for a line grows with its length and no faster, whatever the line
holds. Four rules of writing make it so, and the tests hold the tables to
them (they parse every expression, time lines of 200 000 characters of the
worst kind for every language, and compare the time for a line with that
for one four times as long):

- a repetition without an upper bound is possessive (``*+``, ``++``): the
  engine never goes back into it, and a lazy one is not used at all;
- a rule that needs its closing mark on the same line does not read past
  another opening mark of its own kind (``\\[[^\\[\\]]*+\\]``), so that what
  one failed attempt read is not read again by the next;
- a rule that reads a word and then wants something after it starts only
  where a word starts (``(?<![\\w-])``), unless a rule after it takes the
  whole word anyway: else it would be tried from every letter of the word;
- where a construct may go unclosed, the rule takes it to the end of the
  line (a string) or it is a state (a comment), instead of failing after
  having read far.

``detect`` chooses the language from the name of a file and, failing that,
from a ``#!`` line.
"""

from __future__ import annotations

import os
import re
from typing import Callable, Iterable, NamedTuple

# The kinds of text a lexer tells apart; the highlighter has a colour for each.
COMMENT = "comment"
KEYWORD = "keyword"
STRING = "string"
NUMBER = "number"            # numbers, and constants such as true and null
TYPE = "type"
FUNCTION = "function"
VARIABLE = "variable"
PROPERTY = "property"        # the key of a setting, an attribute, a CSS property
TAG = "tag"
META = "meta"                # what addresses the tools: preprocessor lines, decorators, list marks
HEADING = "heading"          # a Markdown heading, the section of a configuration file
EMPHASIS = "emphasis"
STRONG = "strong"
LINK = "link"
INSERTED = "inserted"
DELETED = "deleted"
CHANGED = "changed"
KINDS = (COMMENT, KEYWORD, STRING, NUMBER, TYPE, FUNCTION, VARIABLE, PROPERTY, TAG, META, HEADING, EMPHASIS,
         STRONG, LINK, INSERTED, DELETED, CHANGED)

PLAIN = "plain"              # the choice "Plain text": no language
POP = "#pop"                 # the action of a rule that ends its state
MAX_DEPTH = 24               # states on the stack; a text nested deeper is not followed further down
MAX_FIRST_LINE = 256         # characters of the first line looked at for ``#!``
_STALLS = 4                  # rules in a row that may match nothing at one place before a character is skipped


def to(state: str) -> tuple:
    """The action of a rule that puts ``state`` in the place of the current one."""
    return ("#to", state)


def after(make: Callable) -> tuple:
    """The action of a rule that starts a state at the end of the line: ``make(match, group, line)`` gives the
    frame ``(state, datum)``, or None for no state. A here-document begins this way."""
    return ("#after", make)


def leave(prefix: str, state: str) -> tuple:
    """The action of a rule that ends every state on top whose name starts with ``prefix``, then starts
    ``state``: how ``</script>`` ends the script from whatever state the script is in."""
    return ("#leave", prefix, state)


class Words:
    """The kind of a word: by ``table``; else by its capitals where ``capitals`` is set (``Name`` is a type,
    ``NAME`` a constant, of the kind of a number); else ``call`` when ``(`` follows it; else ``default``. A
    ``NAME`` that is called is a call."""

    __slots__ = ("table", "default", "call", "capitals", "fold")

    def __init__(self, table: dict[str, str], *, default: str | None = None, call: str | None = None,
                 capitals: bool = False, fold: bool = False) -> None:
        self.table = table
        self.default = default
        self.call = call
        self.capitals = capitals
        self.fold = fold                 # the table is in lower case and the text may be in either

    def kind(self, text: str, start: int, stop: int) -> str | None:
        word = text[start:stop]
        found = self.table.get(word.lower() if self.fold else word)
        if found is not None:
            return found
        called = self.call is not None and text.startswith("(", stop)
        if self.capitals and "A" <= word.lstrip("_")[:1] <= "Z":
            if not word.isupper() or len(word) == 1:
                return TYPE
            return self.call if called else NUMBER
        return self.call if called else self.default


def table(**kinds: str) -> dict[str, str]:
    """A table for ``Words``: ``table(keyword="if else", number="true false")``."""
    return {word: kind for kind, words in kinds.items() for word in words.split()}


class State(NamedTuple):
    """A state of a lexer: ``rules`` are ``(expression, kind)`` or ``(expression, kind, action)``.

    The kind is None (no colour), a kind, a tuple with a kind or None for each group of the expression, or a
    ``Words``. The action is None, ``POP``, the name of a state to start, or what ``to``, ``after`` and
    ``leave`` return. Text no rule matches has the kind ``default``. A state with ``line`` ends with the line.

    Of the rules, the one that matches soonest after what has been read is taken, and of several that match
    at the same place the first of the list. A rule whose expression begins with ``^`` is tried only where a
    line begins, and there before the others. An expression refers to none of its groups by number: they are
    numbered anew when the rules of a state become one expression.
    """
    rules: list
    default: str | None = None
    line: bool = False


class Lines(NamedTuple):
    """A state that takes whole lines, each of the kind ``kind``, until ``ends(line, datum)`` says that a line
    is its last. That line has the kind ``end`` and belongs to the state, or with ``consume`` False it is read
    again by the state below. The datum is the second part of the frame that started the state."""
    kind: str | None
    ends: Callable[[str, object], bool]
    end: str | None = None
    consume: bool = True


class Language:
    """A language: its key (kept in the session), the name shown, its states and how its files are known."""

    def __init__(self, key: str, name: str, states: dict[str, State | Lines], *, extensions: Iterable[str] = (),
                 names: Iterable[str] = (), interpreters: Iterable[str] = (), root: str = "root") -> None:
        self.key = key
        self.name = name
        self.states = states
        self.root = root
        self.extensions = tuple(extensions)          # lower case, without the dot
        self.names = tuple(names)                    # whole file names
        self.interpreters = tuple(interpreters)      # programs of a #! line, without version numbers
        self._lexer: Lexer | None = None

    def __repr__(self) -> str:
        return f"Language({self.key!r})"

    @property
    def lexer(self) -> "Lexer":
        """The lexer, compiled when first asked for."""
        if self._lexer is None:
            self._lexer = Lexer(self)
        return self._lexer


def _joined(rules: list) -> tuple[re.Pattern | None, list]:
    """Rules as one expression with a group for each, and what each group stands for: (kind, action, group)."""
    parts = []
    table: list = [None]
    for rule in rules:
        expression, kind = rule[0], rule[1]
        inner = re.compile(expression).groups
        if isinstance(kind, tuple) and len(kind) != inner:
            raise ValueError(f"{expression!r} has {inner} groups for {len(kind)} kinds")
        parts.append(f"({expression})")
        table.append((kind, rule[2] if len(rule) > 2 else None, len(table)))
        table.extend([None] * inner)
    return (re.compile("|".join(parts)) if parts else None), table


class _Compiled:
    """A state ready for use. The rules that begin with ``^`` are tried first and only where a line begins,
    the others from wherever the line has been read to."""

    __slots__ = ("first", "first_rules", "search", "rules", "default", "line", "lines")

    def __init__(self, state: State | Lines) -> None:
        self.lines = state if isinstance(state, Lines) else None
        self.first = self.search = None
        self.first_rules: list = []
        self.rules: list = []
        self.default = None
        self.line = False
        if self.lines is not None:
            return
        self.default, self.line = state.default, state.line
        first, self.first_rules = _joined([rule for rule in state.rules if rule[0].startswith("^")])
        search, self.rules = _joined([rule for rule in state.rules if not rule[0].startswith("^")])
        self.first = first.match if first is not None else None
        self.search = search.search if search is not None else None


class Lexer:
    """The compiled states of a language. ``root`` is the stack a text starts with."""

    def __init__(self, language: Language) -> None:
        self.language = language
        self.states = {name: _Compiled(state) for name, state in language.states.items()}
        self.root: tuple = (language.root,)
        for name, state in language.states.items():
            if isinstance(state, State):
                for rule in state.rules:
                    self._check(name, rule[2] if len(rule) > 2 else None)

    def _check(self, name: str, action: object) -> None:
        target = None
        if isinstance(action, str) and action != POP:
            target = action
        elif isinstance(action, tuple) and action[0] in ("#to", "#leave"):
            target = action[-1]
        if target is not None and target not in self.states:
            raise ValueError(f"{self.language.key}: the state {name!r} names an unknown state {target!r}")

    def lex(self, text: str, stack: tuple | None = None) -> tuple[list[tuple[int, int, str]], tuple]:
        """What to colour in one line (no line end in ``text``) that starts in the states ``stack``.

        Returns the list of (start, length, kind) and the stack for the next line.
        """
        states = self.states
        frames = list(stack) if stack else list(self.root)
        spans: list[tuple[int, int, str]] = []
        add = spans.append
        end = len(text)
        while True:                                  # states that take whole lines come first
            frame = frames[-1]
            state = states[frame if type(frame) is str else frame[0]]
            lines = state.lines
            if lines is None:
                break
            ended = lines.ends(text, frame[1] if type(frame) is tuple else None)
            if ended and len(frames) > 1:
                frames.pop()
                if not lines.consume:
                    continue                         # the state below reads this line
            kind = lines.end if ended else lines.kind
            if kind is not None and end:
                add((0, end, kind))
            return spans, tuple(frames)
        position = 0
        stalls = 0
        pending = None
        while position < end:
            if state.lines is not None:              # reached in the middle of a line: it has the rest
                if state.lines.kind is not None:
                    add((position, end - position, state.lines.kind))
                break
            match = state.first(text) if position == 0 and state.first is not None else None
            if match is not None:
                rules = state.first_rules
            else:
                match = state.search(text, position) if state.search is not None else None
                if match is None:
                    if state.default is not None:
                        add((position, end - position, state.default))
                    break
                rules = state.rules
            start, stop = match.span()
            if start > position and state.default is not None:
                add((position, start - position, state.default))
            kind, action, group = rules[match.lastindex]
            if kind is not None and stop > start:
                if type(kind) is str:
                    add((start, stop - start, kind))
                elif type(kind) is tuple:
                    for index, part in enumerate(kind, group + 1):
                        if part is not None:
                            first, last = match.span(index)
                            if last > first:
                                add((first, last - first, part))
                else:
                    found = kind.kind(text, start, stop)
                    if found is not None:
                        add((start, stop - start, found))
            if action is not None:
                if action == POP:
                    if len(frames) > 1:
                        frames.pop()
                elif type(action) is str:
                    if len(frames) < MAX_DEPTH:
                        frames.append(action)
                elif action[0] == "#to":
                    frames[-1] = action[1]
                elif action[0] == "#after":
                    frame = action[1](match, group, text)
                    if frame is not None and frame[0] in states:
                        if pending is None:
                            pending = [frame]
                        elif len(pending) < MAX_DEPTH:
                            pending.append(frame)
                else:                                # leave
                    prefix = action[1]
                    while len(frames) > 1 and (frames[-1] if type(frames[-1]) is str
                                               else frames[-1][0]).startswith(prefix):
                        frames.pop()
                    if len(frames) < MAX_DEPTH:
                        frames.append(action[2])
                frame = frames[-1]
                state = states[frame if type(frame) is str else frame[0]]
            if stop > start:
                stalls = 0
            else:                                    # a rule that matched nothing: only a change of state
                stalls += 1
                if action is None or stalls > _STALLS:
                    if state.default is not None and stop < end:
                        add((stop, 1, state.default))
                    stop += 1
                    stalls = 0
            position = stop
        while len(frames) > 1:                       # states that do not outlive their line
            frame = frames[-1]
            if not states[frame if type(frame) is str else frame[0]].line:
                break
            frames.pop()
        if pending is not None:                      # the first here-document of a line is read first
            frames.extend(reversed(pending[:MAX_DEPTH - len(frames)]))
        return spans, tuple(frames)


# --- which language ---------------------------------------------------------------------------------------

# What a copy of a file is called: the name without it tells the language.
_COPY_SUFFIXES = ("~", ".bak", ".orig", ".old", ".new", ".in", ".dist", ".sample", ".example", ".dpkg-dist",
                  ".dpkg-old", ".dpkg-new")
_VERSION = re.compile(r"[\d.]*+$")
_registry: dict[str, Language] | None = None
_by_name: dict[str, Language] = {}
_by_extension: dict[str, Language] = {}
_by_interpreter: dict[str, Language] = {}


def _load() -> dict[str, Language]:
    global _registry
    if _registry is None:
        from . import languages as tables
        registry = {language.key: language for language in tables.LANGUAGES}
        for language in registry.values():
            for name in language.names:
                _by_name.setdefault(name, language)
            for extension in language.extensions:
                _by_extension.setdefault(extension, language)
            for program in language.interpreters:
                _by_interpreter.setdefault(program, language)
        _registry = registry
    return _registry


def languages() -> list[Language]:
    """Every language, in the order of their names."""
    return sorted(_load().values(), key=lambda language: language.name.lower())


def by_key(key: object) -> Language | None:
    """The language with this key; None for ``PLAIN``, "" and anything unknown."""
    return _load().get(key) if isinstance(key, str) else None


def is_choice(value: object) -> bool:
    """Whether ``value`` is something a person can choose: "" (by the name of the file), ``PLAIN`` or a key."""
    return value == "" or value == PLAIN or by_key(value) is not None


def _by_file_name(name: str) -> Language | None:
    found = _by_name.get(name)
    if found is not None:
        return found
    stem, dot, extension = name.rpartition(".")
    if dot and stem:
        return _by_extension.get(extension.lower())
    return None


def _by_first_line(line: str) -> Language | None:
    if not line.startswith("#!"):
        return None
    words = line[2:MAX_FIRST_LINE].split()
    if not words:
        return None
    program = os.path.basename(words[0])
    if program == "env":                             # #!/usr/bin/env -S python3 -u
        program = next((os.path.basename(word) for word in words[1:]
                        if not word.startswith("-") and "=" not in word), "")
    return _by_interpreter.get(_VERSION.sub("", program))


def detect(name: str, first_line: str = "") -> Language | None:
    """The language of a file by its name (a path is accepted), else by a ``#!`` first line; None: plain text."""
    _load()
    name = os.path.basename(name)
    found = _by_file_name(name)
    while found is None:
        for suffix in _COPY_SUFFIXES:
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[:-len(suffix)]
                found = _by_file_name(name)
                break
        else:
            break
    return found if found is not None else _by_first_line(first_line)
