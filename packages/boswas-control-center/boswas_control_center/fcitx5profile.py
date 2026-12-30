"""The person's input methods: fcitx5's profile as fcitx5 reads and writes it, and what can be added
(standard library only, no Qt).

The input method of Boswas OS is fcitx5, started by the compositor when the
person turned it on (boswas-compositor(1), INPUT METHOD). Which input
methods the person switches between is fcitx5's "profile":

    <config>/fcitx5/profile

    [Groups/0]
    # Group Name
    Name=Default
    # Layout
    Default Layout=us
    # Default Input Method
    DefaultIM=m17n_hi_itrans

    [Groups/0/Items/0]
    # Name
    Name=keyboard-us
    # Layout
    Layout=

    [Groups/0/Items/1]
    # Name
    Name=m17n_hi_itrans
    # Layout
    Layout=

    [GroupOrder]
    0=Default

Settings changes the list of the group in use (the first of [GroupOrder]):
which input methods are in it and in which order. Everything else is kept
as it was read: other groups, keys and sections this module does not know,
and entries whose input method is not installed.

Who writes the file. fcitx5 keeps the profile in memory while it runs,
does not read the file again, and writes it out when the list changes and
when it ends, so a file changed under a running fcitx5 is lost. Therefore:

  * while fcitx5 runs, the list is handed to it over D-Bus
    (commands.fcitx5_argv: ``SetInputMethodGroupInfo`` on
    org.fcitx.Fcitx5 /controller, never starting fcitx5 by the call), and
    fcitx5 writes the file itself;
  * while it does not run, the file is written here, through
    userfiles.write_config: atomically, with mode 0600, never through a
    symbolic link.

What can be added is read from the files of the packages: m17n's tables
(/usr/share/m17n/*.mim, whose fcitx5 names are ``m17n_LANG_NAME``), with the
rules fcitx5-m17n applies to them (its ``default`` file turns some tables
off; tables that need a program module or a character set other than UTF-8
are left out, as fcitx5 leaves them out), and the engines other packages
install (/usr/share/fcitx5/inputmethod/*.conf: fcitx5-chinese-addons,
fcitx5-mozc, fcitx5-hangul and so on). The keyboard layouts fcitx5 also
lists as input methods are not offered here: the layouts are the
compositor's (the section above this one in Settings), and the first entry
of the list is the keyboard as it is.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping

from . import userfiles

PROFILE_NAME = "fcitx5/profile"                 # relative to the user's config directory (userfiles.CONFIG_FILES)
SETTINGS_NAME = "fcitx5/config"                 # fcitx5's own settings: read here for the key that switches
MAX_BYTES = 256 * 1024
M17N_DIR = "/usr/share/m17n"
M17N_RULES = "/usr/share/fcitx5/m17n/default"
ENGINE_DIR = "/usr/share/fcitx5/inputmethod"
MAX_METHODS = 32                                # in one list; more would not fit fcitx5's menu either
MAX_TABLES = 2000
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,127}$")       # an input method's name, as fcitx5 forms them
LAYOUT_RE = re.compile(r"^[A-Za-z0-9_()+-]{0,64}$")                  # "us", "in-eng", ""
DEFAULT_GROUP = "Default"
DEFAULT_TRIGGER = ("Control+space",)            # fcitx5's own default for "switch to the input method and back"

_SECTION = re.compile(r"^\[(.*)\]\s*$")
_GROUP = re.compile(r"^Groups/(\d{1,4})$")
_ITEM = re.compile(r"^Groups/(\d{1,4})/Items/(\d{1,4})$")
_TABLE_HEAD = re.compile(r"\(\s*input-method\s+([A-Za-z0-9_-]+)\s+([A-Za-z0-9_.+-]+)[\s()]")
_DESCRIPTION = re.compile(r"\(\s*description\s+(?:\(\s*_\s*)?\"((?:[^\"\\]|\\.)*)\"", re.DOTALL)
_CHARSET = re.compile(r"candidates-charset[^)]*?\b(utf-8|[a-z0-9-]+)\s*\)", re.IGNORECASE)


class ProfileError(Exception):
    """The profile cannot be used as it is; the message is written for the person."""


# --- the file ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    """One input method of a group. ``more`` holds keys this module does not know, as they were written."""
    name: str
    layout: str = ""
    more: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Group:
    name: str                                   # as written in the file (fcitx5 may have quoted it)
    layout: str = "us"
    default: str = ""                           # DefaultIM: the input method the switching key goes to
    items: tuple[Item, ...] = ()
    more: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Profile:
    groups: tuple[Group, ...] = ()
    order: tuple[str, ...] = ()                 # [GroupOrder]: group names, the one in use first
    other: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()     # sections not known here, kept

    def current(self) -> Group | None:
        """The group in use: the first of [GroupOrder] that exists, else the first group."""
        by_name = {group.name: group for group in self.groups}
        for name in self.order:
            if name in by_name:
                return by_name[name]
        return self.groups[0] if self.groups else None

    def methods(self) -> list[str]:
        """The names of the input methods of the group in use, in order."""
        group = self.current()
        return [item.name for item in group.items] if group else []


def unquote(value: str) -> str:
    """A value as fcitx5 means it: it writes values with special characters in double quotes, with escapes."""
    if len(value) < 2 or not (value.startswith('"') and value.endswith('"')):
        return value
    out, escaped = [], False
    for ch in value[1:-1]:
        if escaped:
            out.append({"n": "\n", "t": "\t", "r": "\r", "v": "\v", "f": "\f", "b": "\b"}.get(ch, ch))
            escaped = False
        elif ch == "\\":
            escaped = True
        else:
            out.append(ch)
    return "".join(out)


def parse(text: str) -> Profile:
    """Read a profile leniently: what is not understood is kept aside, never an error."""
    sections: list[tuple[str, list[tuple[str, str]]]] = []
    current: list[tuple[str, str]] | None = None
    for line in text.splitlines()[:20000]:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _SECTION.match(line)
        if match:
            current = []
            sections.append((match.group(1).strip(), current))
        elif current is not None and "=" in line:
            key, value = line.split("=", 1)
            current.append((key.strip(), value.strip()))
    groups: dict[int, dict] = {}
    order: list[tuple[int, str]] = []
    other = []
    for name, pairs in sections:
        group, item = _GROUP.match(name), _ITEM.match(name)
        if group:
            entry = groups.setdefault(int(group.group(1)), {"pairs": [], "items": {}})
            entry["pairs"] = pairs
        elif item:
            entry = groups.setdefault(int(item.group(1)), {"pairs": [], "items": {}})
            entry["items"][int(item.group(2))] = pairs
        elif name == "GroupOrder":
            for key, value in pairs:
                if key.isdigit() and value:
                    order.append((int(key), value))
        else:
            other.append((name, tuple(pairs)))
    found = []
    for index in sorted(groups):
        pairs = dict(groups[index]["pairs"])
        if not pairs.get("Name"):
            continue                            # items without their group: nothing fcitx5 would use either
        items = []
        for number in sorted(groups[index]["items"]):
            fields = dict(groups[index]["items"][number])
            if fields.get("Name"):
                more = tuple((k, v) for k, v in groups[index]["items"][number] if k not in ("Name", "Layout"))
                items.append(Item(fields["Name"], fields.get("Layout", ""), more))
        more = tuple((k, v) for k, v in groups[index]["pairs"] if k not in ("Name", "Default Layout", "DefaultIM"))
        found.append(Group(pairs["Name"], pairs.get("Default Layout", "us") or "us", pairs.get("DefaultIM", ""),
                           tuple(items), more))
    return Profile(tuple(found), tuple(name for _index, name in sorted(order)), tuple(other))


def serialize(profile: Profile) -> str:
    """The profile in the form fcitx5 writes (its comments included, so that the file reads the same)."""
    lines: list[str] = []
    for index, group in enumerate(profile.groups):
        lines += [f"[Groups/{index}]", "# Group Name", f"Name={group.name}", "# Layout",
                  f"Default Layout={group.layout}", "# Default Input Method", f"DefaultIM={group.default}"]
        lines += [f"{key}={value}" for key, value in group.more]
        lines.append("")
        for number, item in enumerate(group.items):
            lines += [f"[Groups/{index}/Items/{number}]", "# Name", f"Name={item.name}", "# Layout",
                      f"Layout={item.layout}"]
            lines += [f"{key}={value}" for key, value in item.more]
            lines.append("")
    names = [group.name for group in profile.groups]
    order = [name for name in dict.fromkeys(profile.order) if name in names]
    order += [name for name in names if name not in order]
    if order:
        lines.append("[GroupOrder]")
        lines += [f"{index}={name}" for index, name in enumerate(order)]
        lines.append("")
    for name, pairs in profile.other:
        lines.append(f"[{name}]")
        lines += [f"{key}={value}" for key, value in pairs]
        lines.append("")
    return "\n".join(lines) + ("\n" if lines else "")


def profile_path(environ: Mapping[str, str]) -> str:
    return os.path.join(userfiles.config_dir(environ), PROFILE_NAME)


def _read_text(path: str) -> str | None:
    """The file's text, None when there is no such file; ProfileError for a file that cannot be a profile."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None
    except IsADirectoryError:
        raise ProfileError(f"{path} is a folder, not fcitx5's list of input methods; it was left as it is.") from None
    except OSError as exc:
        raise ProfileError(f"{path} could not be read ({exc.strerror or exc}).") from None
    if len(data) > MAX_BYTES:
        raise ProfileError(f"{path} is larger than {MAX_BYTES // 1024} KiB, which no list of input methods is; "
                           "it was left as it is.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ProfileError(f"{path} is not text; it was left as it is.") from None
    if "\0" in text:
        raise ProfileError(f"{path} is not text; it was left as it is.")
    return text


def read(environ: Mapping[str, str]) -> Profile:
    """The person's profile (an empty one when there is no file yet). Raises ProfileError."""
    text = _read_text(profile_path(environ))
    return parse(text) if text is not None else Profile()


def write(environ: Mapping[str, str], profile: Profile) -> str:
    """Write the profile (atomically, never through a link); returns the path. Raises ProfileError."""
    try:
        return userfiles.write_config(environ, PROFILE_NAME, serialize(profile).encode("utf-8"))
    except userfiles.UserFileError as exc:
        raise ProfileError(str(exc)) from None


# --- changing the list ------------------------------------------------------------------------------------------

def keyboard_name(layout: str, variant: str = "") -> str:
    """fcitx5's name for a keyboard layout as an input method: ``keyboard-us``, ``keyboard-in-eng``."""
    layout = layout if re.fullmatch(r"[A-Za-z0-9_]{1,32}", layout or "") else "us"
    variant = variant if re.fullmatch(r"[A-Za-z0-9_.-]{1,48}", variant or "") else ""
    return f"keyboard-{layout}-{variant}" if variant else f"keyboard-{layout}"


def is_keyboard(name: str) -> bool:
    return name.startswith("keyboard-")


def check_names(names: Iterable[str]) -> list[str]:
    """The names as a list without repeats; ProfileError when one is not an input method's name or there are
    too many."""
    found: list[str] = []
    for name in names:
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise ProfileError("This is not the name of an input method.")
        if name not in found:
            found.append(name)
    if len(found) > MAX_METHODS:
        raise ProfileError(f"A list holds at most {MAX_METHODS} input methods.")
    return found


def with_methods(profile: Profile, names: Iterable[str], keyboard: str = "keyboard-us") -> Profile:
    """The profile with ``names`` as the input methods of the group in use, in this order.

    The keyboard comes first: when ``names`` begins with no keyboard entry,
    ``keyboard`` is put in front (fcitx5 switches between the first entry
    and the others, and the first has to type plain letters). Entries that
    were there keep their layout and unknown keys. The input method the
    switching key goes to stays if it is still in the list; otherwise it is
    the first one that is not a keyboard. A profile without a group gets
    fcitx5's own first group, ``Default``.
    """
    wanted = check_names(names)
    if not wanted or not is_keyboard(wanted[0]):
        wanted = check_names([keyboard, *wanted])
    group = profile.current()
    if group is None:
        layout = keyboard[len("keyboard-"):].split("-")[0] if is_keyboard(keyboard) else "us"
        group = Group(DEFAULT_GROUP, layout if LAYOUT_RE.fullmatch(layout) and layout else "us")
    known = {item.name: item for item in group.items}
    items = tuple(known.get(name, Item(name)) for name in wanted)
    others = [name for name in wanted if not is_keyboard(name)]
    default = group.default if group.default in others else (others[0] if others else wanted[0])
    changed = replace(group, items=items, default=default)
    if profile.current() is None:
        return replace(profile, groups=(*profile.groups, changed), order=(changed.name, *profile.order))
    return replace(profile, groups=tuple(changed if g.name == group.name else g for g in profile.groups))


def group_call(profile: Profile) -> tuple[str, str, list[tuple[str, str]]]:
    """(group name, its layout, [(input method, layout)]) of the group in use, as fcitx5's D-Bus call takes
    them; ProfileError when the profile has no group or a name that cannot be passed on."""
    group = profile.current()
    if group is None:
        raise ProfileError("There is no list of input methods yet.")
    name = unquote(group.name)
    if not name or len(name) > 128 or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ProfileError("The name of this group of input methods cannot be used.")
    if not LAYOUT_RE.fullmatch(group.layout):
        raise ProfileError("The keyboard layout of this group of input methods cannot be used.")
    entries = []
    for item in group.items[:MAX_METHODS]:
        if not NAME_RE.fullmatch(item.name) or not LAYOUT_RE.fullmatch(item.layout):
            raise ProfileError(f"The entry {item.name[:40]!r} of your list cannot be used.")
        entries.append((item.name, item.layout))
    return name, group.layout, entries


# --- what is installed ------------------------------------------------------------------------------------------

# Language code -> (the language's own name, its English name), for the languages m17n's tables and the usual
# fcitx5 engines are for. A code that is not here is shown as it is.
LANGUAGES: dict[str, tuple[str, str]] = {
    "am": ("አማርኛ", "Amharic"), "ar": ("العربية", "Arabic"), "as": ("অসমীয়া", "Assamese"),
    "ath": ("Dene", "Athabaskan languages"), "bla": ("ᓱᖽᐧᖿ", "Blackfoot"), "bn": ("বাংলা", "Bengali"),
    "bo": ("བོད་སྐད་", "Tibetan"), "brx": ("बर'", "Bodo"), "cr": ("ᓀᐦᐃᔭᐍᐏᐣ", "Cree"), "da": ("Dansk", "Danish"),
    "doi": ("डोगरी", "Dogri"), "dra": ("Dravidian", "Dravidian languages"), "dv": ("ދިވެހި", "Dhivehi"),
    "el": ("Ελληνικά", "Greek"), "en": ("English", "English"), "eo": ("Esperanto", "Esperanto"),
    "fa": ("فارسی", "Persian"), "fr": ("Français", "French"), "grc": ("Ἑλληνική", "Ancient Greek"),
    "gu": ("ગુજરાતી", "Gujarati"), "he": ("עברית", "Hebrew"), "hi": ("हिन्दी", "Hindi"),
    "hr": ("Hrvatski", "Croatian"), "hu": ("Magyar", "Hungarian"), "hy": ("Հայերեն", "Armenian"),
    "ii": ("ꆈꌠꉙ", "Sichuan Yi"), "iu": ("ᐃᓄᒃᑎᑐᑦ", "Inuktitut"), "ja": ("日本語", "Japanese"),
    "ka": ("ქართული", "Georgian"), "kk": ("Қазақша", "Kazakh"), "km": ("ខ្មែរ", "Khmer"),
    "kn": ("ಕನ್ನಡ", "Kannada"), "ko": ("한국어", "Korean"), "kok": ("कोंकणी", "Konkani"),
    "ks": ("कॉशुर", "Kashmiri"), "lo": ("ລາວ", "Lao"), "mai": ("मैथिली", "Maithili"),
    "ml": ("മലയാളം", "Malayalam"), "mni": ("মৈতৈলোন্", "Manipuri"), "mr": ("मराठी", "Marathi"),
    "my": ("မြန်မာ", "Burmese"), "ne": ("नेपाली", "Nepali"), "new": ("नेपाल भाषा", "Newari"),
    "nsk": ("ᓇᔅᑲᐱ", "Naskapi"), "oj": ("ᐊᓂᔑᓈᐯᒧᐎᓐ", "Ojibwe"), "or": ("ଓଡ଼ିଆ", "Odia"),
    "pa": ("ਪੰਜਾਬੀ", "Punjabi"), "ps": ("پښتو", "Pashto"), "ru": ("Русский", "Russian"),
    "sa": ("संस्कृतम्", "Sanskrit"), "sat": ("ᱥᱟᱱᱛᱟᱲᱤ", "Santali"), "sd": ("سنڌي", "Sindhi"),
    "si": ("සිංහල", "Sinhala"), "sk": ("Slovenčina", "Slovak"), "sr": ("Српски", "Serbian"),
    "sv": ("Svenska", "Swedish"), "syrc": ("ܣܘܪܝܝܐ", "Syriac"), "ta": ("தமிழ்", "Tamil"),
    "tai": ("Tai", "Tai languages"), "te": ("తెలుగు", "Telugu"), "th": ("ไทย", "Thai"),
    "ug": ("ئۇيغۇرچە", "Uyghur"), "uk": ("Українська", "Ukrainian"), "ur": ("اردو", "Urdu"),
    "uz": ("Oʻzbekcha", "Uzbek"), "vi": ("Tiếng Việt", "Vietnamese"), "yi": ("ייִדיש", "Yiddish"),
    "zh": ("中文", "Chinese"),
}
OTHER_LANGUAGE = "*"                            # tables for no one language (symbols, accents, Unicode by number)
# Names of tables as people know them; another table is shown by its own name.
TABLE_LABELS = {
    "itrans": "ITRANS (by sound)", "inscript": "InScript", "inscript2": "InScript 2", "phonetic": "Phonetic",
    "typewriter": "Typewriter", "remington": "Remington", "optitransv2": "OPTITRANS (by sound)",
    "tamil99": "Tamil 99", "probhat": "Probhat", "unijoy": "Unijoy", "mozhi": "Mozhi (by sound)",
    "swanalekha": "Swanalekha (by sound)", "kgp": "KGP (Nudi)", "wijesekera": "Wijesekera",
    "telex": "Telex", "vni": "VNI", "viqr": "VIQR", "unicode": "Unicode by number",
    "rfc1345": "Symbols by two-letter codes (RFC 1345)", "latn-post": "Accented letters (accent after the letter)",
    "latn-pre": "Accented letters (accent before the letter)", "math-latex": "Mathematical symbols (LaTeX names)",
}


@dataclass(frozen=True)
class Engine:
    """An input method that can be in the list."""
    name: str                                   # fcitx5's name: m17n_hi_itrans, pinyin, keyboard-us
    label: str                                  # how it is shown
    language: str                               # a code of LANGUAGES, OTHER_LANGUAGE, or ""
    description: str = ""
    installed: bool = True
    search: str = field(default="", compare=False)

    def matches(self, words: list[str]) -> bool:
        return all(word in self.search for word in words)


def language_names(code: str) -> tuple[str, str]:
    """(own name, English name) of a language code; for an unknown code both are the code itself."""
    base = re.split(r"[_@.-]", code or "", maxsplit=1)[0]
    if base in ("*", "t", ""):
        return ("Several languages", "Several languages")
    return LANGUAGES.get(base, (base, base))


def language_heading(code: str) -> str:
    own, english = language_names(code)
    return own if own == english else f"{own} · {english}"


def _searchable(*parts: str) -> str:
    return " ".join(part.lower() for part in parts if part)


def _rules(path: str) -> list[tuple[str, str, int]]:
    """fcitx5-m17n's ``default`` file as (language, table, priority), most specific first, as it sorts them."""
    rules = []
    try:
        with open(path, "rb") as handle:
            text = handle.read(MAX_BYTES).decode("utf-8", "replace")
    except OSError:
        return []
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        parts = line.strip().split(":")
        if len(parts) >= 3:
            try:
                rules.append((parts[0], parts[1], int(parts[2])))
            except ValueError:
                continue
    rules.sort(key=lambda rule: (rule[1].startswith("*")) + 2 * (rule[0].startswith("*")))
    return rules


def _turned_off(rules: list[tuple[str, str, int]], language: str, table: str) -> bool:
    for rule_language, rule_table, priority in rules:
        if (rule_language.startswith("*") or rule_language == language) and \
                (rule_table.startswith("*") or rule_table == table):
            return priority < 0
    return False


def _first_sentence(text: str) -> str:
    text = " ".join(text.replace('\\"', '"').split())
    end = text.find(". ")
    text = text[:end + 1] if end > 0 else text
    return "".join(ch for ch in text if ch.isprintable())[:160]


def m17n_engines(directory: str = M17N_DIR, rules_file: str = M17N_RULES) -> list[Engine]:
    """The tables of m17n that fcitx5 offers, read from the tables' own heads."""
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith(".mim"))[:MAX_TABLES]
    except OSError:
        return []
    rules = _rules(rules_file)
    found = []
    for file_name in names:
        try:
            with open(os.path.join(directory, file_name), "rb") as handle:
                text = handle.read(64 * 1024).decode("utf-8", "replace")
        except OSError:
            continue
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(";"))
        head = _TABLE_HEAD.search(code)
        if not head:
            continue
        language, table = head.group(1), head.group(2)
        # What fcitx5 leaves out: tables its rules turn off, tables that need a program module (m17n calls
        # them "not sane" when the module is missing), tables whose candidates are not UTF-8, helper tables.
        if table == "nil" or _turned_off(rules, language, table) or "(module" in code:
            continue
        charset = _CHARSET.search(code)
        if charset and charset.group(1).lower() != "utf-8":
            continue
        name = f"m17n_{language}_{table}"
        if not NAME_RE.fullmatch(name):
            continue
        described = _DESCRIPTION.search(code)
        description = _first_sentence(described.group(1)) if described else ""
        shown = OTHER_LANGUAGE if language == "t" else language
        label = TABLE_LABELS.get(table, table.replace("-", " ").replace("_", " "))
        own, english = language_names(shown)
        found.append(Engine(name, label, shown, description,
                            search=_searchable(name, label, table, own, english, description)))
    return found


def addon_engines(directory: str = ENGINE_DIR) -> list[Engine]:
    """The engines other fcitx5 packages install (Pinyin, Mozc, Hangul ...), from their description files."""
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith(".conf"))[:MAX_TABLES]
    except OSError:
        return []
    found = []
    for file_name in names:
        name = file_name[:-len(".conf")]
        if not NAME_RE.fullmatch(name) or is_keyboard(name):
            continue
        try:
            with open(os.path.join(directory, file_name), "rb") as handle:
                text = handle.read(64 * 1024).decode("utf-8", "replace")
        except OSError:
            continue
        keys: dict[str, str] = {}
        section = ""
        for line in text.splitlines():
            line = line.strip()
            match = _SECTION.match(line)
            if match:
                section = match.group(1)
            elif section == "InputMethod" and "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                keys.setdefault(key.strip(), unquote(value.strip()))
        label = "".join(ch for ch in keys.get("Name", name) if ch.isprintable())[:80] or name
        language = re.split(r"[_@.-]", keys.get("LangCode", ""), maxsplit=1)[0]
        own, english = language_names(language or OTHER_LANGUAGE)
        found.append(Engine(name, label, language or OTHER_LANGUAGE, "",
                            search=_searchable(name, label, own, english)))
    return found


def installed(m17n_dir: str = M17N_DIR, rules_file: str = M17N_RULES, engine_dir: str = ENGINE_DIR) -> list[Engine]:
    """Every input method that can be added, by language (English name), then by label."""
    engines = addon_engines(engine_dir) + m17n_engines(m17n_dir, rules_file)
    unique = {engine.name: engine for engine in reversed(engines)}
    return sorted(unique.values(), key=lambda e: (e.language == OTHER_LANGUAGE, language_names(e.language)[1].lower(),
                                                  e.label.lower(), e.name))


def describe(name: str, engines: Iterable[Engine]) -> Engine:
    """How an entry of the person's list is shown: an installed engine, the keyboard, or one that is not
    installed here (kept in the list, and said to be missing)."""
    for engine in engines:
        if engine.name == name:
            return engine
    if is_keyboard(name):
        return Engine(name, "Keyboard", "", "Plain typing with your keyboard layouts")
    shown = "".join(ch for ch in name if ch.isprintable())[:64]
    return Engine(name, shown, "", "Not installed on this device", installed=False)


# --- the key that switches ---------------------------------------------------------------------------------------

_KEY_WORDS = {"control": "Ctrl", "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "super": "Super", "space": "Space",
              "shift_l": "Left Shift", "shift_r": "Right Shift", "control_l": "Left Ctrl", "control_r": "Right Ctrl",
              "alt_l": "Left Alt", "alt_r": "Right Alt", "zenkaku_hankaku": "Zenkaku/Hankaku", "hangul": "Hangul",
              "grave": "`", "semicolon": ";", "period": ".", "comma": ","}


def key_label(key: str) -> str:
    """fcitx5's name of a key combination in the words Settings uses: ``Control+space`` -> ``Ctrl+Space``."""
    parts = [part for part in key.split("+") if part]
    words = [_KEY_WORDS.get(part.lower(), part if len(part) > 1 else part.upper()) for part in parts]
    return "+".join("".join(ch for ch in word if ch.isprintable())[:24] for word in words)


def trigger_keys(environ: Mapping[str, str]) -> list[str]:
    """The keys that switch between the keyboard and the input method, as labels: the person's own setting in
    fcitx5's file where there is one, else fcitx5's default (Ctrl+Space). Never raises."""
    keys: list[str] = []
    try:
        text = _read_text(os.path.join(userfiles.config_dir(environ), SETTINGS_NAME))
    except (ProfileError, userfiles.UserFileError):
        text = None
    if text:
        section = ""
        for line in text.splitlines()[:5000]:
            line = line.strip()
            match = _SECTION.match(line)
            if match:
                section = match.group(1).strip()
            elif section == "Hotkey/TriggerKeys" and "=" in line and not line.startswith("#"):
                value = unquote(line.split("=", 1)[1].strip())
                if value and len(value) <= 64:
                    keys.append(value)
    labels = [key_label(key) for key in (keys or DEFAULT_TRIGGER)]
    # The keys of Japanese and Korean keyboards are in fcitx5's default too; they are no news on other keyboards.
    main = [label for label in labels if label not in ("Zenkaku/Hankaku", "Hangul")]
    return (main or labels)[:3]
