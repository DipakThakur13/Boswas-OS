"""The languages Text Editor colours, as tables for ``syntax.py`` (standard library only, no Qt).

Each language is a ``Language`` with its states; ``syntax.py`` says what a
state and a rule are and which rules of writing keep a lexer from taking
long over any line. What the tables leave out on purpose: the text inside
an f-string or a template string between its braces is coloured as code
only in JavaScript; a C++ raw string and a PostgreSQL dollar-quoted string
are read as ordinary text; Markdown emphasis does not nest; a Makefile
recipe is not read as shell.
"""

from __future__ import annotations

from .syntax import (CHANGED, COMMENT, DELETED, EMPHASIS, FUNCTION, HEADING, INSERTED, KEYWORD, LINK, META, NUMBER,
                     POP, PROPERTY, STRING, STRONG, TAG, TYPE, VARIABLE, Language, Lines, State, Words, after,
                     leave, table, to)

# --- pieces many languages share ---------------------------------------------------------------------------

NAME = r"[^\W\d]\w*+"
DOUBLE = r'"[^"\\]*+(?:\\.[^"\\]*+)*+"?+'           # to the closing quote, or to the end of the line
SINGLE = r"'[^'\\]*+(?:\\.[^'\\]*+)*+'?+"
CHARACTER = r"'(?:[^'\\]|\\.){1,12}'"                 # a character constant: closed, and short
NUMBERS = (r"(?:0[xX][\da-fA-F_]++|0[bB][01_]++|0[oO][0-7_]++"
           r"|\d[\d_]*+(?:\.(?![.\w])|\.\d[\d_]*+)?+(?:[eE][+-]?+\d[\d_]*+)?+)\w*+")
FRACTION = r"(?<![\w.)\]])\.\d[\d_]*+(?:[eE][+-]?+\d[\d_]*+)?+\w*+"     # .5
SLASHES = (r"//.*+", COMMENT)
BLOCK = (r"/\*", COMMENT, "comment")
COMMENT_STATE = State([(r"\*/", COMMENT, POP)], default=COMMENT)
MEMBER = (rf"(?<=\.){NAME}", Words({}, call=FUNCTION, capitals=True))     # after a dot no word is a keyword


def _string_state(close: str, *, escapes: bool = True) -> State:
    """The inside of a string that may run over lines, up to ``close`` (an expression)."""
    rules = [(r"\\.", STRING)] if escapes else []
    return State([*rules, (close, STRING, POP)], default=STRING)


# --- Python ------------------------------------------------------------------------------------------------

_PYTHON_WORDS = table(
    keyword="and as assert async await break class continue def del elif else except finally for from global if "
            "import in is lambda nonlocal not or pass raise return try while with yield",
    number="True False None NotImplemented Ellipsis __debug__",
    type="bool bytearray bytes complex dict float frozenset int list object set str tuple type",
    variable="self cls")
_PREFIX = r"[bBfFrRuU]{0,2}+"
PYTHON = Language("python", "Python", {
    "root": State([
        (r"#.*+", COMMENT),
        (_PREFIX + r'"""', STRING, "triple-double"),
        (_PREFIX + r"'''", STRING, "triple-single"),
        (_PREFIX + DOUBLE, STRING),
        (_PREFIX + SINGLE, STRING),
        (rf"^([ \t]*+)(@{NAME}(?:\.{NAME})*+)", (None, META)),
        (rf"\b(def)([ \t]++)({NAME})", (KEYWORD, None, FUNCTION)),
        (rf"\b(class)([ \t]++)({NAME})", (KEYWORD, None, TYPE)),
        MEMBER,
        (NAME, Words(_PYTHON_WORDS, call=FUNCTION, capitals=True)),
        (NUMBERS, NUMBER),
        (FRACTION, NUMBER),
    ]),
    "triple-double": _string_state('"""'),
    "triple-single": _string_state("'''"),
}, extensions=("py", "pyw", "pyi"), names=("SConstruct", "SConscript"),
    interpreters=("python", "pypy"))


# --- shell -------------------------------------------------------------------------------------------------

_SHELL_WORDS = table(keyword="if then else elif fi for while until do done case esac in function select")
_SHELL_BUILTINS = ("alias|break|cd|command|continue|declare|echo|eval|exec|exit|export|false|getopts|let|local"
                   "|printf|pwd|read|readonly|return|set|shift|source|test|trap|true|type|typeset|ulimit|umask"
                   "|unalias|unset|wait")


def _here_document(match, group: int, _line: str):
    """The frame of a here-document: the word that ends it, and whether tabs may come before the word."""
    word = match.group(group + 3) or match.group(group + 4) or match.group(group + 5)
    return "here-document", (word, bool(match.group(group + 1)))


def _here_document_ends(line: str, datum) -> bool:
    word, tabs = datum
    return (line.lstrip("\t") if tabs else line) == word


_SHELL_EXPANSIONS = [
    (r"\$\{", VARIABLE, "parameter"),
    (r"\$\(\(", VARIABLE, "arithmetic"),
    (r"\$\(", VARIABLE, "substitution"),
    (r"`", VARIABLE, "backticks"),
    (r"\$(?:[^\W\d]\w*+|[\d@*#?$!-])", VARIABLE),
]
_SHELL_CODE = [
    (r"(?<![^\s;&|()])#.*+", COMMENT),
    (r"\\.", None),
    (r"\$'[^'\\]*+(?:\\.[^'\\]*+)*+'?+", STRING),
    (r"'", STRING, "single"),
    (r'\$?+"', STRING, "double"),
    *_SHELL_EXPANSIONS,
    (r"""(?<![<\w])<<(?!<)(-?+)[ \t]*+('([^'\n]{1,80})'|"([^"\n]{1,80})"|\\?+([^\W\d][\w.-]{0,79}))""",
     (None, STRING, None, None, None), after(_here_document)),
    (r"(?<![\w$)])\(\(", None, "arithmetic"),
    (r"(?<![\w./+$-])[^\W\d][\w-]*+(?=[ \t]*+\(\))", FUNCTION),
    (r"(?<![\w./+-])[^\W\d]\w*+(?=\+?+=(?!=))", VARIABLE),
    (rf"(^[ \t]*+|(?<=[;|&({{])|(?<=[;|&({{] )|(?<=\bthen )|(?<=\bdo )|(?<=\belse ))({_SHELL_BUILTINS})"
     r"(?![\w./+=-])", (None, FUNCTION)),
    (r"(?<![\w./+$-])[^\W\d][\w./+-]*+", Words(_SHELL_WORDS)),
]
SHELL = Language("shell", "Shell", {
    "root": State(_SHELL_CODE),
    "single": State([(r"'", STRING, POP)], default=STRING),
    "double": State([(r"\\.", STRING), (r'"', STRING, POP), *_SHELL_EXPANSIONS], default=STRING),
    "parameter": State([(r"\}", VARIABLE, POP), (r"\\.", VARIABLE), (r'"', STRING, "double"),
                        (r"\$\{", VARIABLE, "parameter"), (r"\$\(", VARIABLE, "substitution")], default=VARIABLE),
    "substitution": State([(r"\)", VARIABLE, POP), (r"\(", None, "parentheses"), *_SHELL_CODE]),
    "parentheses": State([(r"\)", None, POP), (r"\(", None, "parentheses"), *_SHELL_CODE]),
    "backticks": State([(r"`", VARIABLE, POP), *_SHELL_CODE]),
    "arithmetic": State([(r"\)\)", None, POP), (r"\(", None, "arithmetic-parentheses"), *_SHELL_EXPANSIONS,
                         (NUMBERS, NUMBER)], line=True),
    "arithmetic-parentheses": State([(r"\)", None, POP), (r"\(", None, "arithmetic-parentheses"),
                                     *_SHELL_EXPANSIONS, (NUMBERS, NUMBER)], line=True),
    "here-document": Lines(STRING, _here_document_ends, STRING),
}, extensions=("sh", "bash", "zsh", "ksh", "ash", "dash", "ebuild", "eclass", "bats"),
    names=(".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".bash_aliases", ".profile", ".zshrc",
           ".zprofile", ".zshenv", ".zlogin", ".zlogout", ".kshrc", ".xprofile", ".xinitrc", ".xsession",
           "bash.bashrc", "profile", "PKGBUILD", "APKBUILD"),
    interpreters=("sh", "bash", "dash", "zsh", "ksh", "mksh", "ash"))


# --- JSON, TOML, INI, YAML ---------------------------------------------------------------------------------

JSON = Language("json", "JSON", {
    "root": State([
        (r'"[^"\\]*+(?:\\.[^"\\]*+)*+"(?=[ \t]*+:)', PROPERTY),
        (DOUBLE, STRING),
        (r"-?+\d[\d.]*+(?:[eE][+-]?+\d++)?+", NUMBER),
        (r"[A-Za-z]++", Words(table(number="true false null"))),
        SLASHES, BLOCK,                                    # JSON with comments, as editors' settings files are
    ]),
    "comment": COMMENT_STATE,
}, extensions=("json", "jsonc", "jsonl", "ndjson", "geojson", "webmanifest", "ipynb", "har", "map"),
    names=(".babelrc", ".eslintrc", ".prettierrc", ".stylelintrc", "composer.lock", "Pipfile.lock", "flake.lock"))

_TOML_KEY = r"""(?:[\w-]++|"[^"\n]*+"|'[^'\n]*+')"""
TOML = Language("toml", "TOML", {
    "root": State([
        (r"#.*+", COMMENT),
        (r"^[ \t]*+\[\[?+[^\[\]\n#,]*+\]{1,2}(?=[ \t]*+(?:#|$))", HEADING),
        (rf"^([ \t]*+)({_TOML_KEY}(?:[ \t]*+\.[ \t]*+{_TOML_KEY})*+)(?=[ \t]*+=)", (None, PROPERTY)),
        (r"(?<![\w-])[^\W\d][\w-]*+(?=[ \t]*+=)", PROPERTY),          # the keys of an inline table
        (r'"""', STRING, "basic"),
        (r"'''", STRING, "literal"),
        (DOUBLE, STRING),
        (r"'[^'\n]*+'?+", STRING),
        (r"(?<![\w.-])[+-]?+(?:\d[\w.:+-]*+|inf\b|nan\b)", NUMBER),          # numbers, dates and times
        (r"[A-Za-z]++", Words(table(number="true false"))),
    ]),
    "basic": _string_state('"""'),
    "literal": _string_state("'''", escapes=False),
}, extensions=("toml",), names=("Cargo.lock", "poetry.lock", "uv.lock", "Pipfile", "pdm.lock"))

INI = Language("ini", "INI", {
    "root": State([
        (r"^[ \t]*+[#;].*+", COMMENT),
        (r"^[ \t]*+\[[^\]\n]*+\]?+", HEADING),
        # the key, and a value that is nothing but a number or a word for yes or no
        (r"^([ \t]*+)([^\s=:\[#;][^=:\n]*+)([=:][ \t]*+)((?:(?i:true|false|yes|no|on|off)|[+-]?+\d[\d.]*+)"
         r"(?=[ \t]*+$))?+", (None, PROPERTY, None, NUMBER)),
        (r'"[^"\n]*+"', STRING),
    ]),
}, extensions=("ini", "cfg", "conf", "cnf", "desktop", "directory", "service", "socket", "timer", "mount",
               "automount", "swap", "target", "path", "slice", "network", "netdev", "link", "nspawn", "container",
               "preset", "repo", "reg", "properties", "prefs", "flatpakref", "flatpakrepo", "theme", "colors"),
    names=(".editorconfig", ".gitconfig", ".gitmodules", ".npmrc", ".pylintrc", ".flake8", ".coveragerc",
           "mimeapps.list", "defaults.list", "kdeglobals", "os-release", "lsb-release"))


def _indentation(line: str) -> int:
    """How far in a YAML line starts: its spaces, and the dashes of the list items it opens."""
    position = 0
    while position < len(line) and line[position] == " ":
        position += 1
    while line.startswith("- ", position):
        position += 2
        while position < len(line) and line[position] == " ":
            position += 1
    return position


def _block_scalar(_match, _group: int, line: str):
    return "block", _indentation(line)


def _block_scalar_ends(line: str, datum) -> bool:
    stripped = line.lstrip(" ")
    return bool(stripped) and len(line) - len(stripped) <= datum


_YAML_VALUE = r"(?:(?<=[:,-] )|(?<=\[))"            # where a value starts: after "key: ", "- ", ", " and "["
_YAML_END = r"(?=[ \t]*+(?:#|$|[,\]}]))"
YAML = Language("yaml", "YAML", {
    "root": State([
        (r"(?<![^\s])#.*+", COMMENT),
        (r"^(?:---|\.\.\.)(?=[ \t]|$)", META),
        (r"^%[A-Za-z].*+", META),
        (r"""^([ \t]*+(?:-[ \t]++)*+)([^\s:#'"\[\]{},&*!|>%@`-][^:#\n]*+)(?=:(?:[ \t]|$))""", (None, PROPERTY)),
        (r"""(?<![^\s\[{,])("[^"\\\n]*+(?:\\.[^"\\\n]*+)*+"|'[^'\n]*+(?:''[^'\n]*+)*+')(?=[ \t]*+:(?:[ \t]|$))""",
         PROPERTY),
        (r"(?<![\w.-])[^\W\d][\w.-]*+(?=:(?:[ \t]|$))", PROPERTY),
        (r"""(?<![^\s\[{,:-])"[^"\\\n]*+(?:\\.[^"\\\n]*+)*+"?+""", STRING),
        (r"(?<![^\s\[{,:-])'[^'\n]*+(?:''[^'\n]*+)*+'?+", STRING),
        (r"(?<=[:-] )[|>][+-]?+\d?+[+-]?+(?=[ \t]*+(?:#|$))", KEYWORD, after(_block_scalar)),
        (r"(?<![^\s\[{,:-])[&*][^\s\[\]{},]++", VARIABLE),
        (r"(?<![^\s\[{,:-])!{1,2}[^\s\[\]{},!]*+", TYPE),
        (_YAML_VALUE + r"(?:true|false|null|yes|no|on|off|True|False|Null|Yes|No|On|Off|TRUE|FALSE|NULL|~)"
         + _YAML_END, NUMBER),
        (_YAML_VALUE + r"[+-]?+(?:\d[\w.:+-]*+|\.(?:inf|nan|Inf|NaN|INF|NAN))" + _YAML_END, NUMBER),
    ]),
    "block": Lines(STRING, _block_scalar_ends, consume=False),
}, extensions=("yaml", "yml", "cff"), names=(".clang-format", ".clang-tidy", ".yamllint", "CITATION.cff"))


# --- Markdown ----------------------------------------------------------------------------------------------

def _fence(match, group: int, _line: str):
    marks = match.group(group + 1)
    return "fence", (marks[0], len(marks))


def _fence_ends(line: str, datum) -> bool:
    mark, count = datum
    stripped = line.strip()
    return len(stripped) >= count and stripped == mark * len(stripped)


_STARRED = r"(?:[^*\\]|\\.)"                        # what emphasis between asterisks holds
_UNDERLINED = r"(?:[^_\\]|\\.)"
_URL = r"""[^\s<>\[\]()"'`*.,;:!?]"""                 # a link in the text ends before the comma after it
MARKDOWN = Language("markdown", "Markdown", {
    "root": State([
        (r"^[ \t]*+(`{3,}+)[^`\n]*+$", STRING, after(_fence)),
        (r"^[ \t]*+(~{3,}+).*+", STRING, after(_fence)),
        (r"^ {0,3}#{1,6}(?:[ \t].*+|$)", HEADING),
        (r"^ {0,3}=++[ \t]*+$", HEADING),
        (r"^ {0,3}(?:(?:\*[ \t]*+){3,}+|(?:-[ \t]*+){3,}+|(?:_[ \t]*+){3,}+)$", META),
        (r"^ {0,3}(\[[^\[\]\n]++\]:)([ \t]*+)(\S++)", (LINK, None, STRING)),
        (r"^[ \t]*+(?:>[ \t]?+)++", META),
        (r"(?:^[ \t]*+|(?<=> ))(?:[-*+]|\d{1,9}[.)])(?=[ \t])", META),
        (r"<!--", COMMENT, "comment"),
        (r"\\[^\w\s]", None),
        (r"``[^`\n]*+(?:`(?!`)[^`\n]*+)*+``|`[^`\n]++`", STRING),
        (r"(!?+\[)([^\[\]\n]*+)(\]\()([^()\s]*+)((?:[ \t]++\"[^\"\n]*+\")?+\))", (None, LINK, None, STRING, None)),
        (r"(\[)([^\[\]\n]++)(\]\[)([^\[\]\n]*+)(\])", (None, LINK, None, STRING, None)),
        (r"<[A-Za-z][A-Za-z\d+.-]{1,31}:[^\s<>]*+>", LINK),
        (rf"(?<![\w/])(?:https?|ftp)://(?:{_URL}++|[.,;:!?]++(?={_URL}))++", LINK),
        (rf"\*\*\*(?=[^\s*]){_STARRED}++(?<!\s)\*\*\*", STRONG),
        (rf"\*\*(?=[^\s*]){_STARRED}++(?<!\s)\*\*(?!\*)", STRONG),
        (rf"(?<![\w_])__(?=[^\s_]){_UNDERLINED}++(?<!\s)__(?!\w)", STRONG),
        (rf"\*(?=[^\s*]){_STARRED}++(?<!\s)\*(?!\*)", EMPHASIS),
        (rf"(?<![\w_])_(?=[^\s_]){_UNDERLINED}++(?<!\s)_(?!\w)", EMPHASIS),
    ]),
    "comment": State([(r"-->", COMMENT, POP)], default=COMMENT),
    "fence": Lines(STRING, _fence_ends, STRING),
}, extensions=("md", "markdown", "mdown", "mkd", "mkdn", "mdwn"))


# --- CSS ---------------------------------------------------------------------------------------------------

_CSS_NUMBER = r"(?<![\w-])[+-]?+(?:\d++(?:\.\d++)?+|\.\d++)(?:[eE][+-]?+\d++)?+(?:%|[A-Za-z]++)?+"
_CSS_VALUES = [
    BLOCK,
    (DOUBLE, STRING),
    (SINGLE, STRING),
    (r"#[\da-fA-F]{3,8}(?![\w-])", NUMBER),
    (_CSS_NUMBER, NUMBER),
    (r"![ \t]*+important\b", KEYWORD),
    (r"(?<![\w-])(?:--)?+[^\W\d-][\w-]*+(?=\()", FUNCTION),
]
_CSS_SELECTORS = [
    BLOCK,
    (r"@(?:font-face|page|counter-style|property|font-palette-values|position-try|view-transition)(?![\w-])",
     KEYWORD, "declarations-ahead"),
    (r"@[\w-]++", KEYWORD, "prelude"),
    (DOUBLE, STRING),
    (SINGLE, STRING),
    (r"[.#](?:--)?+[^\W\d-][\w-]*+", TYPE),
    (r"::?+[^\W\d-][\w-]*+", KEYWORD),
    (r"(?<![\w-])[^\W\d-][\w-]*+(?==)", PROPERTY),          # the attribute of [type="text"]
    (r"(?<![\w-])[^\W\d-][\w-]*+", TAG),
    (_CSS_NUMBER, NUMBER),                                 # the steps of @keyframes
    (r"\{", None, "declarations"),
]
_CSS_STATES = {
    "root": State(_CSS_SELECTORS),
    "nested": State([(r"\}", None, POP), *_CSS_SELECTORS]),
    "prelude": State([(r"\{", None, to("nested")), (r";", None, POP), *_CSS_VALUES]),
    "declarations-ahead": State([(r"\{", None, to("declarations")), (r";", None, POP), *_CSS_VALUES]),
    "declarations": State([
        (r"\}", None, POP),
        (r"\{", None, "declarations"),
        (r"(?<![\w-])(?:--)?+[^\W\d-][\w-]*+(?=[ \t]*+:)", PROPERTY),
        (r"@[\w-]++", KEYWORD),
        *_CSS_VALUES,
    ]),
    "comment": COMMENT_STATE,
}
CSS = Language("css", "CSS", _CSS_STATES, extensions=("css",))


# --- JavaScript and TypeScript -----------------------------------------------------------------------------

_JS_NAME = r"(?:[^\W\d]|\$)[\w$]*+"
_JS_WORDS = table(
    keyword="async await break case catch class const continue debugger default delete do else export extends "
            "finally for function if import in instanceof let new return static super switch this throw try typeof "
            "var void while with yield",
    number="true false null undefined NaN Infinity")
_TS_WORDS = {**_JS_WORDS, **table(keyword="abstract declare enum implements interface keyof infer namespace "
                                          "override private protected public readonly satisfies")}
_TS_TYPES = "any|bigint|boolean|never|number|object|string|symbol|unknown|void|undefined|null"


def _javascript(typescript: bool) -> dict[str, State]:
    words = Words(_TS_WORDS if typescript else _JS_WORDS, call=FUNCTION, capitals=True)
    extra = [
        (rf"\btype(?=[ \t]++{_JS_NAME}[ \t]*+[=<])", KEYWORD),
        (rf"(?:(?<=[:<|&,(] )|(?<=[:<|&(]))(?:{_TS_TYPES})(?![\w$])", TYPE),
    ] if typescript else []
    code = [
        SLASHES, BLOCK,
        (r"^#!.*+", COMMENT),
        (DOUBLE, STRING),
        (SINGLE, STRING),
        (r"`", STRING, "template"),
        (r"(?<![\w$)\]}'\"`<])/(?![\s/*=])(?=[^/\n]*+/)", STRING, "regex"),
        (rf"^([ \t]*+)(@{_JS_NAME}(?:\.{_JS_NAME})*+)", (None, META)),
        (rf"\b(function)(\*?+[ \t]*+)({_JS_NAME})", (KEYWORD, None, FUNCTION)),
        (rf"(?<=\.){_JS_NAME}", Words({}, call=FUNCTION, capitals=True)),
        (r"\b(?:get|set)(?=[ \t]++[\w$\[#'\"])", KEYWORD),
        (r"\bfrom(?=[ \t]*+['\"])", KEYWORD),
        (r"(?<=\s)(?:of|as)(?=\s)", KEYWORD),
        *extra,
        (_JS_NAME, words),
        (NUMBERS, NUMBER),
        (FRACTION, NUMBER),
    ]
    return {
        "root": State(code),
        "comment": COMMENT_STATE,
        "template": State([(r"\\.", STRING), (r"\$\{", VARIABLE, "interpolation"), (r"`", STRING, POP)],
                          default=STRING),
        "interpolation": State([(r"\}", VARIABLE, POP), (r"\{", None, "braces"), *code]),
        "braces": State([(r"\}", None, POP), (r"\{", None, "braces"), *code]),
        "regex": State([(r"\\.", STRING), (r"\[", STRING, "regex-class"), (r"/[A-Za-z]*+", STRING, POP)],
                       default=STRING, line=True),
        "regex-class": State([(r"\\.", STRING), (r"\]", STRING, POP)], default=STRING, line=True),
    }


JAVASCRIPT = Language("javascript", "JavaScript", _javascript(False), extensions=("js", "mjs", "cjs", "jsx"),
                      interpreters=("node", "nodejs", "deno", "bun", "gjs"))
TYPESCRIPT = Language("typescript", "TypeScript", _javascript(True), extensions=("ts", "mts", "cts", "tsx"),
                      interpreters=("ts-node", "tsx"))


# --- HTML and XML ------------------------------------------------------------------------------------------

def _embedded(states: dict[str, State], prefix: str, way_out: tuple) -> dict[str, State]:
    """The states of a language as it stands inside another: under ``prefix``, each with ``way_out`` first."""
    def renamed(action):
        if isinstance(action, str) and action != POP:
            return prefix + action
        if isinstance(action, tuple) and action[0] == "#to":
            return to(prefix + action[1])
        return action
    return {prefix + name: State([way_out, *((rule[0], rule[1], renamed(rule[2])) if len(rule) > 2 else rule
                                             for rule in state.rules)], state.default, state.line)
            for name, state in states.items()}


def _markup(html: bool) -> dict[str, State]:
    attributes = [
        (r'"', STRING, "double"),
        (r"'", STRING, "single"),
        (r"(?<==)[^\s\"'<>=`]++", STRING),
        (r"[^\s=<>\"'/]++", PROPERTY),
        (r"(?=<)", None, POP),
    ]
    states = {
        "root": State([
            (r"<!--", COMMENT, "comment"),
            (r"<!\[CDATA\[", META, "cdata"),
            (r"<![A-Za-z]++", META, "declaration"),
            (r"<\?[\w:.-]*+", META, "instruction"),
            *([(r"<(?i:script)(?![\w:.-])", TAG, "script-tag"),
               (r"<(?i:style)(?![\w:.-])", TAG, "style-tag")] if html else []),
            (r"</?+[^\W\d][\w:.-]*+", TAG, "tag"),
            (r"&(?:#\d{1,8}|#[xX][\da-fA-F]{1,8}|[A-Za-z][A-Za-z\d]{1,31});", NUMBER),
        ]),
        "comment": State([(r"-->", COMMENT, POP)], default=COMMENT),
        "cdata": State([(r"\]\]>", META, POP)], default=STRING),
        "declaration": State([(r">", META, POP), (r'"[^"\n]*+"?+', STRING), (r"'[^'\n]*+'?+", STRING)],
                             default=META),
        "instruction": State([(r"\?>", META, POP), (r'"[^"\n]*+"?+', STRING), (r"'[^'\n]*+'?+", STRING)],
                             default=META),
        "tag": State([(r"/?+>", TAG, POP), *attributes]),
        "double": State([(r'"', STRING, POP)], default=STRING),
        "single": State([(r"'", STRING, POP)], default=STRING),
    }
    if html:
        states["script-tag"] = State([(r"/>", TAG, POP), (r">", TAG, to("js.root")), *attributes])
        states["style-tag"] = State([(r"/>", TAG, POP), (r">", TAG, to("css.root")), *attributes])
        states.update(_embedded(_javascript(False), "js.",
                                (r"</(?i:script)(?![\w:.-])", TAG, leave("js.", "tag"))))
        states.update(_embedded(_CSS_STATES, "css.", (r"</(?i:style)(?![\w:.-])", TAG, leave("css.", "tag"))))
    return states


HTML = Language("html", "HTML", _markup(True), extensions=("html", "htm", "xhtml", "shtml"))
XML = Language("xml", "XML", _markup(False),
               extensions=("xml", "svg", "xsl", "xslt", "xsd", "rng", "rss", "atom", "opml", "plist", "ui", "qrc",
                           "kml", "gpx", "xaml", "csproj", "vcxproj", "props", "targets", "wsdl", "glade", "policy",
                           "doap", "rdf", "xmp", "fodt", "fods", "xspf", "resx", "nuspec", "xliff", "xlf", "menu",
                           "drawio"))


# --- C, C++, Rust, Go, Java --------------------------------------------------------------------------------

_C_KEYWORDS = ("alignas alignof auto break case const constexpr continue default do else enum extern for goto if "
               "inline register restrict return sizeof static static_assert struct switch thread_local typedef "
               "typeof union volatile while _Alignas _Alignof _Atomic _Generic _Noreturn _Static_assert "
               "_Thread_local")
_C_TYPES = ("bool char double float int long short signed unsigned void wchar_t char8_t char16_t char32_t size_t "
            "ssize_t ptrdiff_t intptr_t uintptr_t intmax_t uintmax_t int8_t int16_t int32_t int64_t uint8_t "
            "uint16_t uint32_t uint64_t off_t pid_t uid_t gid_t time_t va_list FILE _Bool _Complex")
_CPP_KEYWORDS = ("and and_eq asm bitand bitor catch class compl concept consteval constinit const_cast co_await "
                 "co_return co_yield decltype delete dynamic_cast explicit export final friend import module "
                 "mutable namespace new noexcept not not_eq operator or or_eq override private protected public "
                 "reinterpret_cast requires static_cast template this throw try typeid typename using virtual xor "
                 "xor_eq")


_C_DIGITS = r"(?:\d|'(?=\d))*+"                      # 1'000'000
_C_NUMBERS = (r"(?:0[xX](?:[\da-fA-F]|'(?=[\da-fA-F]))++|0[bB](?:[01]|'(?=[01]))++"
              rf"|\d{_C_DIGITS}(?:\.(?![.\w])|\.\d{_C_DIGITS})?+(?:[eE][+-]?+\d++)?+)\w*+")


def _c(plus: bool) -> dict[str, State]:
    words = table(keyword=_C_KEYWORDS + (" " + _CPP_KEYWORDS if plus else ""), type=_C_TYPES,
                  number="true false nullptr NULL")
    return {
        "root": State([
            SLASHES, BLOCK,
            (r"^([ \t]*+#[ \t]*+include(?:_next)?+)([ \t]*+)(<[^<>\n]*+>?+)", (META, None, STRING)),
            (r"^[ \t]*+#[ \t]*+(?:error|warning|pragma)\b.*+", META),
            (r"^[ \t]*+#[ \t]*+[A-Za-z_]\w*+", META),
            (r"(?:u8|[uUL])?+R?+" + DOUBLE, STRING),
            (r"(?:u8|[uUL])?+" + CHARACTER, STRING),
            (NAME, Words(words, call=FUNCTION, capitals=True)),
            (_C_NUMBERS, NUMBER),
            (FRACTION, NUMBER),
        ]),
        "comment": COMMENT_STATE,
    }


C = Language("c", "C", _c(False), extensions=("c", "h"))
CPP = Language("cpp", "C++", _c(True),
               extensions=("cpp", "cc", "cxx", "c++", "hpp", "hh", "hxx", "h++", "ipp", "tpp", "inl", "ino"))

_RUST_WORDS = table(
    keyword="as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod "
            "move mut pub ref return self static struct super trait type union unsafe use where while",
    type="bool char f32 f64 i8 i16 i32 i64 i128 isize str u8 u16 u32 u64 u128 usize",
    number="true false")
RUST = Language("rust", "Rust", {
    "root": State([
        SLASHES, BLOCK,
        (r"b?+r#++\"", STRING, "raw-hashed"),
        (r"b?+r\"", STRING, "raw"),
        (r"b?+\"", STRING, "string"),
        (r"b?+'(?:[^'\\]|\\u\{[\da-fA-F_]{1,8}\}|\\.)'", STRING),
        (rf"'{NAME}", META),                                # a lifetime or the label of a loop
        (r"#!?+\[[^\[\]\n]*+(?:\[[^\[\]\n]*+\][^\[\]\n]*+)*+\]?+", META),
        (rf"\b(fn)([ \t]++)({NAME})", (KEYWORD, None, FUNCTION)),
        (rf"{NAME}!(?!=)", FUNCTION),                       # a macro
        (NAME, Words(_RUST_WORDS, call=FUNCTION, capitals=True)),
        (NUMBERS, NUMBER),
    ]),
    "comment": State([(r"/\*", COMMENT, "comment"), (r"\*/", COMMENT, POP)], default=COMMENT),     # they nest
    "string": _string_state('"'),
    "raw": _string_state('"', escapes=False),
    "raw-hashed": _string_state('"#++', escapes=False),
}, extensions=("rs",))

_GO_WORDS = table(
    keyword="break case chan const continue default defer else fallthrough for func go goto if import interface "
            "map package range return select struct switch type var",
    type="any bool byte comparable complex64 complex128 error float32 float64 int int8 int16 int32 int64 rune "
         "string uint uint8 uint16 uint32 uint64 uintptr",
    number="true false nil iota")
GO = Language("go", "Go", {
    "root": State([
        SLASHES, BLOCK,
        (DOUBLE, STRING),
        (r"`", STRING, "raw"),
        (CHARACTER, STRING),
        (rf"\b(func)([ \t]++)({NAME})", (KEYWORD, None, FUNCTION)),
        (NAME, Words(_GO_WORDS, call=FUNCTION)),
        (NUMBERS, NUMBER),
        (FRACTION, NUMBER),
    ]),
    "comment": COMMENT_STATE,
    "raw": _string_state("`", escapes=False),
}, extensions=("go",))

_JAVA_WORDS = table(
    keyword="abstract assert break case catch class const continue default do else enum extends final finally for "
            "goto if implements import instanceof interface native new package private protected public record "
            "return sealed static strictfp super switch synchronized this throw throws transient try var volatile "
            "while yield",
    type="boolean byte char double float int long short void",
    number="true false null")
JAVA = Language("java", "Java", {
    "root": State([
        SLASHES, BLOCK,
        (r'"""', STRING, "text-block"),
        (DOUBLE, STRING),
        (CHARACTER, STRING),
        (rf"@{NAME}(?:\.{NAME})*+", META),
        (NAME, Words(_JAVA_WORDS, call=FUNCTION, capitals=True)),
        (NUMBERS, NUMBER),
        (FRACTION, NUMBER),
    ]),
    "comment": COMMENT_STATE,
    "text-block": _string_state('"""'),
}, extensions=("java",))


# --- SQL ---------------------------------------------------------------------------------------------------

_SQL_WORDS = table(
    keyword="add all alter analyze and any as asc auto_increment autoincrement begin between by cascade case check "
            "collate column commit constraint create cross current_date current_time current_timestamp database "
            "declare default delete desc describe distinct do drop each else end engine except execute exists "
            "explain fetch for foreign from full function grant group having if in index inner insert intersect "
            "into is join key language left like limit lock materialized natural not offset on or order outer "
            "over partition primary procedure recursive references rename replace restrict return returning "
            "returns revoke right rollback row rows schema select sequence set show table tables temp temporary "
            "then to transaction trigger truncate union unique unlock update use using vacuum values view when "
            "where window with",
    type="bigint bigserial binary bit blob bool boolean bytea char character clob date datetime decimal double "
         "float int integer interval json jsonb longtext mediumint mediumtext money nchar numeric nvarchar real "
         "serial smallint text time timestamp timestamptz tinyint uuid varbinary varchar xml",
    number="true false null unknown")
SQL = Language("sql", "SQL", {
    "root": State([
        (r"--.*+", COMMENT),
        BLOCK,
        (r"'", STRING, "string"),
        (r'"[^"\n]*+"?+', None),                           # a quoted name: no keyword inside it is one
        (r"`[^`\n]*+`?+", None),
        (r"@{1,2}[\w$]++|\$\d++|(?<![:\w]):[^\W\d]\w*+", VARIABLE),
        (NAME, Words(_SQL_WORDS, call=FUNCTION, fold=True)),
        (NUMBERS, NUMBER),
        (FRACTION, NUMBER),
    ]),
    "comment": COMMENT_STATE,
    "string": State([(r"''|\\.", STRING), (r"'", STRING, POP)], default=STRING),
}, extensions=("sql", "psql", "ddl", "dml"))


# --- diff and Makefile -------------------------------------------------------------------------------------

DIFF = Language("diff", "Diff", {
    "root": State([
        (r"^(?:\+\+\+|---|\*\*\*)(?:[ \t].*+|$)", HEADING),
        (r"^@@[^@\n]*+(?:@@)?+", CHANGED),
        (r"^\+.*+", INSERTED),
        (r"^-.*+", DELETED),
        (r"^>.*+", INSERTED),
        (r"^<.*+", DELETED),
        (r"^!.*+", CHANGED),
        (r"^\d++(?:,\d++)?+[acd]\d++(?:,\d++)?+$", CHANGED),
        (r"^\*{4,}+.*+", CHANGED),
        (r"^(?:diff|index|Index:|new file mode|deleted file mode|old mode|new mode|similarity index"
         r"|dissimilarity index|rename from|rename to|copy from|copy to|Binary files|GIT binary patch"
         r"|Only in)(?:[ \t].*+|$)", META),
        (r"^\\ .*+", COMMENT),
    ]),
}, extensions=("diff", "patch", "rej"))

_MAKE_FUNCTIONS = ("abspath|addprefix|addsuffix|and|basename|call|dir|error|eval|file|filter|filter-out"
                   "|findstring|firstword|flavor|foreach|if|info|intcmp|join|lastword|let|notdir|or|origin"
                   "|patsubst|realpath|shell|sort|strip|subst|suffix|value|warning|wildcard|word|wordlist|words")
MAKEFILE = Language("makefile", "Makefile", {
    "root": State([
        (r"(?<!\\)#.*+", COMMENT),
        (r"^([ \t]*+)((?:(?:export|override|private|unexport)[ \t]++)*+)([^\W\d][\w.-]*+)"
         r"(?=[ \t]*+(?:::|[+?!:])?+=)", (None, KEYWORD, VARIABLE)),
        (r"^[ \t]*+(?:-?+include|sinclude|ifeq|ifneq|ifdef|ifndef|else|endif|define|endef|export|unexport"
         r"|override|undefine|vpath)(?![\w.-])", KEYWORD),
        (r"^[^\s:=#][^:=#\n]*+(?=::?+(?!=))", FUNCTION),      # the targets of a rule
        (r"\$[({]", VARIABLE, "reference"),
        (r"\$[^\s({]", VARIABLE),
        (r'"[^"\n]*+"', STRING),
        (r"'[^'\n]*+'", STRING),
    ]),
    "reference": State([
        (rf"(?<=\$[({{])(?:{_MAKE_FUNCTIONS})(?![\w-])", FUNCTION),
        (r"\$[({]", VARIABLE, "reference"),
        (r"[)}]", VARIABLE, POP),
    ], default=VARIABLE, line=True),
}, extensions=("mk", "mak", "make", "am"),
    names=("Makefile", "makefile", "GNUmakefile", "Kbuild", "Makefile.am", "Makefile.in"),
    interpreters=("make", "gmake"))


LANGUAGES = (PYTHON, SHELL, JSON, TOML, INI, YAML, MARKDOWN, HTML, XML, CSS, JAVASCRIPT, TYPESCRIPT, C, CPP, RUST,
             GO, JAVA, SQL, DIFF, MAKEFILE)
