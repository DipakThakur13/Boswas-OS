"""Which language a file is in, and what the lexers find in a text (no Qt).

``paint`` gives the kind of every character of a text, so a test names a
piece of the text and the kind it must have (None: no colour).
"""

from __future__ import annotations

import random
import re
import time
import unittest

from boswas_apps.text_editor import syntax
from boswas_apps.text_editor.syntax import (CHANGED, COMMENT, DELETED, EMPHASIS, FUNCTION, HEADING, INSERTED,
                                            KEYWORD, LINK, META, NUMBER, PROPERTY, STRING, STRONG, TAG, TYPE,
                                            VARIABLE)

LONG_LINE = 200_000


def paint(key: str, text: str) -> list:
    """The kind of each character of ``text`` (None for none, and for the line ends)."""
    lexer = syntax.by_key(key).lexer
    marks: list = []
    stack = None
    for line in text.split("\n"):
        row: list = [None] * len(line)
        spans, stack = lexer.lex(line, stack)
        for start, length, kind in spans:
            row[start:start + length] = [kind] * length
        marks.extend(row)
        marks.append(None)
    return marks


class LexerTestCase(unittest.TestCase):
    def check(self, key: str, text: str, *expected: tuple) -> None:
        """``expected`` are (piece, kind) in the order of the text: every character of each piece, looked for
        after the piece before it, is of that kind (None: of none)."""
        marks = paint(key, text)
        position = 0
        for piece, kind in expected:
            start = text.index(piece, position)
            self.assertEqual(set(marks[start:start + len(piece)]), {kind}, f"{key}: {piece!r} at {start}")
            position = start + len(piece)

    def stack_after(self, key: str, text: str) -> tuple:
        lexer = syntax.by_key(key).lexer
        stack = None
        for line in text.split("\n"):
            _spans, stack = lexer.lex(line, stack)
        return stack[1:]


class DetectTest(unittest.TestCase):
    def key(self, name: str, first_line: str = "") -> str | None:
        language = syntax.detect(name, first_line)
        return language.key if language is not None else None

    def test_extensions(self):
        for name, key in {
                "a.py": "python", "run.sh": "shell", "data.json": "json", "Cargo.toml": "toml", "x.ini": "ini",
                "org.app.desktop": "ini", "backup.service": "ini", "nightly.timer": "ini", "ci.yml": "yaml",
                "compose.yaml": "yaml", "README.md": "markdown", "index.html": "html", "page.htm": "html",
                "icon.svg": "xml", "com.boswas.policy": "xml", "site.css": "css", "app.js": "javascript",
                "mod.mjs": "javascript", "app.ts": "typescript", "view.tsx": "typescript", "main.c": "c",
                "api.h": "c", "main.cpp": "cpp", "main.cc": "cpp", "api.hpp": "cpp", "lib.rs": "rust",
                "main.go": "go", "Main.java": "java", "schema.sql": "sql", "fix.patch": "diff", "a.diff": "diff",
                "rules.mk": "makefile"}.items():
            self.assertEqual(self.key(name), key, name)
        self.assertEqual(self.key("/home/user/Projects/tool/SETUP.PY"), "python")     # a path, any case
        self.assertEqual(self.key("archive.tar.JSON"), "json")

    def test_whole_names(self):
        for name, key in {"Makefile": "makefile", "GNUmakefile": "makefile", ".bashrc": "shell",
                          ".profile": "shell", "PKGBUILD": "shell", ".gitconfig": "ini", ".editorconfig": "ini",
                          "os-release": "ini", "Cargo.lock": "toml", ".clang-format": "yaml",
                          "flake.lock": "json"}.items():
            self.assertEqual(self.key(name), key, name)
        self.assertEqual(self.key("/etc/skel/.bashrc"), "shell")

    def test_copies_are_the_language_of_the_file_they_copy(self):
        for name, key in {"sshd.conf.bak": "ini", "main.c~": "c", "notes.md.orig": "markdown",
                          "boswas.service.in": "ini", "grub.cfg.dpkg-dist": "ini", "Makefile.in": "makefile",
                          "settings.json.old.bak": "json"}.items():
            self.assertEqual(self.key(name), key, name)

    def test_plain_text(self):
        for name in ("notes.txt", "README", "LICENSE", "big.log", "data.csv", "", ".", "~", ".bak", "noext.",
                     "photo.png", ".hidden"):
            self.assertIsNone(syntax.detect(name), name)

    def test_the_first_line_tells_when_the_name_does_not(self):
        for line, key in {"#!/bin/sh": "shell", "#!/bin/bash -e": "shell", "#! /usr/bin/env bash": "shell",
                          "#!/usr/bin/python3": "python", "#!/usr/bin/env python3.11": "python",
                          "#!/usr/bin/env -S python3 -u": "python", "#!/usr/bin/env PYTHONPATH=. python": "python",
                          "#!/usr/bin/node": "javascript", "#!/usr/bin/make -f": "makefile",
                          "#!/usr/bin/zsh": "shell"}.items():
            self.assertEqual(self.key("tool", line), key, line)
        for line in ("#!/usr/bin/perl", "#!", "#! ", "# !/bin/sh", " #!/bin/sh", "plain words", "",
                     "#!/usr/bin/env", "#!/usr/bin/env -S"):
            self.assertIsNone(syntax.detect("tool", line), line)
        self.assertEqual(self.key("deploy.py", "#!/bin/sh"), "python")          # the name comes first
        self.assertIsNone(syntax.detect("tool", "#!" + " " * 5000 + "/bin/sh"))   # only the start is read

    def test_the_table_of_languages(self):
        languages = syntax.languages()
        self.assertEqual([language.name for language in languages],
                         ["C", "C++", "CSS", "Diff", "Go", "HTML", "INI", "Java", "JavaScript", "JSON", "Makefile",
                          "Markdown", "Python", "Rust", "Shell", "SQL", "TOML", "TypeScript", "XML", "YAML"])
        keys = [language.key for language in languages]
        self.assertEqual(len(set(keys)), len(keys))
        seen: dict[str, str] = {}
        for language in languages:
            self.assertIs(syntax.by_key(language.key), language)
            self.assertRegex(language.key, r"^[a-z]+$")
            self.assertTrue(language.extensions or language.names, language.key)
            for extension in language.extensions:
                self.assertEqual(extension, extension.lower())
                self.assertEqual(seen.setdefault("." + extension, language.key), language.key, extension)
            for name in language.names:
                self.assertEqual(seen.setdefault(name, language.key), language.key, name)
            self.assertIs(language.lexer, language.lexer)                 # compiled once
        self.assertIsNone(syntax.by_key(syntax.PLAIN))
        self.assertIsNone(syntax.by_key(""))
        self.assertIsNone(syntax.by_key(None))
        self.assertIsNone(syntax.by_key(["python"]))

    def test_what_can_be_chosen(self):
        for value in ("", syntax.PLAIN, "python", "cpp"):
            self.assertTrue(syntax.is_choice(value), value)
        for value in ("Python", "c++", "perl", None, 3, ["python"], "python\n"):
            self.assertFalse(syntax.is_choice(value), value)


class ProgramsTest(LexerTestCase):
    def test_python(self):
        text = ('import os  # a "comment" with def in it\n'
                '@app.route("/x")\n'
                'class Shape(Base):\n'
                '    """Doc of the class\n'
                '    with "quotes" and \\""" inside """\n'
                '    LIMIT = 0x1F + 1_000 + 2.5e-3j\n'
                '    def area(self, side: int = 2) -> float:\n'
                '        text = rb\'raw\\n\' + f"{side!r}" + "open\n'
                '        return self.other.match(len(text)) if side is None else .5\n'
                '_PRIVATE = ok\n')
        self.check("python", text,
                   ("import", KEYWORD), (" os  ", None), ('# a "comment" with def in it', COMMENT),
                   ("@app.route", META), ("(", None), ('"/x"', STRING), ("class", KEYWORD), ("Shape", TYPE),
                   ("Base", TYPE), ('"""Doc of the class', STRING), ('    with "quotes" and \\""" inside """', STRING),
                   ("LIMIT", NUMBER), (" = ", None), ("0x1F", NUMBER), ("1_000", NUMBER), ("2.5e-3j", NUMBER),
                   ("def", KEYWORD), ("area", FUNCTION), ("self", VARIABLE), ("side", None), ("int", TYPE),
                   ("2", NUMBER), ("float", TYPE), ("text", None), ("rb'raw\\n'", STRING), ('f"{side!r}"', STRING),
                   ('"open', STRING), ("return", KEYWORD), ("self", VARIABLE), ("other", None), ("match", FUNCTION),
                   ("len", FUNCTION), ("if", KEYWORD), ("is", KEYWORD), ("None", NUMBER), ("else", KEYWORD),
                   (".5", NUMBER), ("_PRIVATE", NUMBER), ("ok", None))
        self.assertEqual(self.stack_after("python", "x = '''a"), ("triple-single",))
        self.assertEqual(self.stack_after("python", 'x = """a\nb"""'), ())
        self.assertEqual(self.stack_after("python", 'x = "not closed'), ())          # ends with its line
        self.check("python", "re.match(x).class_name + np.float", ("match", FUNCTION), ("class_name", None),
                   ("float", None))

    def test_shell(self):
        text = ('#!/bin/sh\n'
                'NAME="${1:-world}"; export PATH=$PATH:/opt # trailing\n'
                'if [ -f "$f" ]; then echo "hi $USER, $(date +%s) `id -u`"; fi\n'
                'greet() { local who=$1; printf \'%s it\'"\'"\'s\\n\' "$who"; }\n'
                'for f in *.txt; do ls -time /usr/bin/if x#y done-soon; done\n'
                'n=$(( (1 << 4) + count )); (( n++ ))\n'
                'echo \'two\n'
                'lines $HOME\' after\n')
        self.check("shell", text,
                   ("#!/bin/sh", COMMENT), ("NAME", VARIABLE), ("=", None), ('"', STRING), ("${1:-world}", VARIABLE),
                   ('"', STRING), ("; ", None), ("export", FUNCTION), ("PATH", VARIABLE), ("$PATH", VARIABLE),
                   (":/opt ", None), ("# trailing", COMMENT), ("if", KEYWORD), (" [ -f ", None), ('"', STRING),
                   ("$f", VARIABLE), ('"', STRING), ("then", KEYWORD), ("echo", FUNCTION), ('"hi ', STRING),
                   ("$USER", VARIABLE), (", ", STRING), ("$(", VARIABLE), ("date +%s", None), (")", VARIABLE),
                   ("`", VARIABLE), ("id -u", None), ("`", VARIABLE), ('"', STRING), ("fi", KEYWORD),
                   ("greet", FUNCTION), ("local", FUNCTION), ("who", VARIABLE), ("$1", VARIABLE),
                   ("printf", FUNCTION), ("'%s it'", STRING), ('"\'"', STRING), ("'s\\n'", STRING),
                   ("for", KEYWORD), (" f ", None), ("in", KEYWORD), ("do", KEYWORD),
                   (" ls -time /usr/bin/if x#y done-soon; ", None), ("done", KEYWORD), ("n", VARIABLE),
                   ("$((", VARIABLE), ("1", NUMBER), (" << ", None), ("4", NUMBER), (") + count ))", None),
                   ("n++", None), ("echo", FUNCTION), ("'two", STRING), ("lines $HOME'", STRING), (" after", None))
        self.assertEqual(self.stack_after("shell", 'x="$(cat "$(dirname "$0")/f"'), ("double", "substitution"))
        self.assertEqual(self.stack_after("shell", 'x="$(cat "$(dirname "$0")/f")"'), ())
        self.assertEqual(self.stack_after("shell", "(( a + (b"), ())                 # arithmetic ends with its line

    def test_here_documents(self):
        text = ("cat <<EOF | grep x   # the command goes on\n"
                "it's \"text\" $var # not a comment\n"
                " EOF\n"
                "EOF\n"
                "cat <<-'END' <<\"TWO WORDS\"\n"
                "\tfirst\n"
                "\tEND\n"
                "second\n"
                "TWO WORDS\n"
                "echo text <<< here-string; x=$((1 << y))\n")
        self.check("shell", text,
                   ("cat <<", None), ("EOF", STRING), (" | grep x   ", None), ("# the command goes on", COMMENT),
                   ("it's \"text\" $var # not a comment", STRING), (" EOF", STRING), ("EOF", STRING),
                   ("cat <<-", None), ("'END'", STRING), (" <<", None), ("\"TWO WORDS\"", STRING),
                   ("\tfirst", STRING), ("\tEND", STRING), ("second", STRING), ("TWO WORDS", STRING),
                   ("echo", FUNCTION), (" text <<< here-string; ", None), ("x", VARIABLE), ("$((", VARIABLE),
                   ("1", NUMBER), (" << y))", None))
        self.assertEqual(self.stack_after("shell", "cat <<EOF\nbody"), (("here-document", ("EOF", False)),))
        self.assertEqual(self.stack_after("shell", "cat <<-EOF\nbody\n\t\tEOF"), ())
        self.assertEqual(self.stack_after("shell", "cat <<EOF\nbody\n\tEOF"), (("here-document", ("EOF", False)),))
        self.assertEqual(self.stack_after("shell", "x=$(cat <<A\nb"),
                         ("substitution", ("here-document", ("A", False))))
        self.assertEqual(self.stack_after("shell", "cat <<A <<B\n1\nA\n2"), (("here-document", ("B", False)),))

    def test_c_and_cpp(self):
        text = ('#include <stdio.h>\n'
                '#  define SQUARE(x) ((x) * (x)) // not a /* block\n'
                '/* a block\n'
                '   "still" comment */ static const char *s = "a \\" b" L"wide";\n'
                'int main(void) { unsigned long n = 0xFFUL + 1.5e-3f + \'a\' + \'\\n\';\n'
                '    size_t z = sizeof(struct node);\n'
                '    MyType *t = NULL; return printf("%d", SQUARE(2)) != EXIT_SUCCESS; }\n'
                '#error don\'t do this\n')
        expected = (("#include", META), ("<stdio.h>", STRING), ("#  define", META), ("SQUARE", FUNCTION),
                    ("// not a /* block", COMMENT), ("/* a block", COMMENT), ('   "still" comment */', COMMENT),
                    ("static", KEYWORD), ("const", KEYWORD), ("char", TYPE), (" *s = ", None),
                    ('"a \\" b"', STRING), ('L"wide"', STRING), ("int", TYPE), ("main", FUNCTION), ("void", TYPE),
                    ("unsigned", TYPE), ("long", TYPE), (" n = ", None), ("0xFFUL", NUMBER), ("1.5e-3f", NUMBER),
                    ("'a'", STRING), ("'\\n'", STRING), ("size_t", TYPE), ("sizeof", KEYWORD), ("struct", KEYWORD),
                    (" node", None), ("MyType", TYPE), ("NULL", NUMBER), ("return", KEYWORD), ("printf", FUNCTION),
                    ('"%d"', STRING), ("SQUARE", FUNCTION), ("2", NUMBER), ("EXIT_SUCCESS", NUMBER),
                    ("#error don't do this", META))
        self.check("c", text, *expected)
        self.check("cpp", text, *expected)
        text = ("namespace ns { template <typename T> class Box : public Base { explicit Box(T v) noexcept; }; }\n"
                "auto p = std::make_unique<Box<int>>(1'000'000); if (p == nullptr) throw std::bad_alloc();\n")
        self.check("cpp", text,
                   ("namespace", KEYWORD), (" ns ", None), ("template", KEYWORD), ("typename", KEYWORD), ("T", TYPE),
                   ("class", KEYWORD), ("Box", TYPE), ("public", KEYWORD), ("Base", TYPE), ("explicit", KEYWORD),
                   ("noexcept", KEYWORD), ("auto", KEYWORD), (" p = std::make_unique<", None), ("Box", TYPE),
                   ("int", TYPE), ("1'000'000", NUMBER), ("if", KEYWORD), ("nullptr", NUMBER), ("throw", KEYWORD),
                   ("bad_alloc", FUNCTION))
        self.check("c", "int class = new + this;", ("int", TYPE), (" class = new + this;", None))
        self.assertEqual(self.stack_after("c", "x = 1; /* open"), ("comment",))
        self.check("c", "it's // fine", ("it's ", None), ("// fine", COMMENT))       # no character constant

    def test_rust(self):
        text = ('//! crate doc\n'
                '/* outer /* inner */ still a comment */ #[derive(Debug, Clone)]\n'
                'pub fn largest<\'a, T: PartialOrd>(items: &\'a [T]) -> Option<&\'a T> {\n'
                '    let text = "a \\" string\n'
                '      over lines"; let raw = r#"with "quotes" in it"#; let byte = b\'x\'; let c = \'\\u{1F600}\';\n'
                '    println!("{:?}", text); let n = 1_000u64 + 0xFF + 2.5f32; for i in 0..10 { x != y; }\n'
                '    \'outer: loop { break \'outer; } value.await?; let v: Vec<u8> = vec![];\n')
        self.check("rust", text,
                   ("//! crate doc", COMMENT), ("/* outer /* inner */ still a comment */", COMMENT),
                   ("#[derive(Debug, Clone)]", META), ("pub", KEYWORD), ("fn", KEYWORD), ("largest", FUNCTION),
                   ("'a", META), ("T", TYPE), ("PartialOrd", TYPE), ("items", None), ("'a", META), ("T", TYPE),
                   ("Option", TYPE), ("let", KEYWORD), ('"a \\" string', STRING), ('      over lines"', STRING),
                   ('r#"with "quotes" in it"#', STRING), ("b'x'", STRING), ("'\\u{1F600}'", STRING),
                   ("println!", FUNCTION), ('"{:?}"', STRING), ("1_000u64", NUMBER), ("0xFF", NUMBER),
                   ("2.5f32", NUMBER), ("for", KEYWORD), ("in", KEYWORD), ("0", NUMBER), ("..", None),
                   ("10", NUMBER), (" { x != y; }", None), ("'outer", META), ("loop", KEYWORD), ("break", KEYWORD),
                   ("'outer", META), (" value.", None), ("await", KEYWORD), ("Vec", TYPE), ("u8", TYPE),
                   ("vec!", FUNCTION))
        self.assertEqual(self.stack_after("rust", "/* a /* b */"), ("comment",))
        self.assertEqual(self.stack_after("rust", 'let s = r"C:\\'), ("raw",))
        self.assertEqual(self.stack_after("rust", 'let s = "C:\\'), ("string",))

    def test_go_and_java(self):
        text = ('package main // comment\n'
                'type Server struct { Addr string `json:"addr"`; n int }\n'
                'func (s *Server) Run(ctx context.Context) error { defer s.Close(); return nil }\n'
                'func main() { r := \'a\'; raw := `over\n'
                'lines "x"`; fmt.Println(len(raw), true, 0x1F, make(map[string]int)); go work() }\n')
        self.check("go", text,
                   ("package", KEYWORD), (" main ", None), ("// comment", COMMENT), ("type", KEYWORD),
                   (" Server ", None), ("struct", KEYWORD), ("string", TYPE), ('`json:"addr"`', STRING),
                   ("int", TYPE), ("func", KEYWORD), ("Run", FUNCTION), ("error", TYPE), ("defer", KEYWORD),
                   ("Close", FUNCTION), ("return", KEYWORD), ("nil", NUMBER), ("func", KEYWORD), ("main", FUNCTION),
                   ("'a'", STRING), ("`over", STRING), ('lines "x"`', STRING), ("Println", FUNCTION),
                   ("len", FUNCTION), ("true", NUMBER), ("0x1F", NUMBER), ("make", FUNCTION), ("map", KEYWORD),
                   ("string", TYPE), ("int", TYPE), ("go", KEYWORD), ("work", FUNCTION))
        text = ('/** Javadoc {@code x} */\n'
                '@Override @SuppressWarnings("unchecked")\n'
                'public final class Box<T extends Comparable<T>> implements Shape {\n'
                '    private static final int MAX_SIZE = 100; char c = \'a\'; long l = 100L; double d = 1e-3;\n'
                '    String text = """\n'
                '        a "block" of text\n'
                '        """;\n'
                '    void run() throws Exception { var list = new ArrayList<String>();\n'
                '        System.out.println(list.size()); }\n')
        self.check("java", text,
                   ("/** Javadoc {@code x} */", COMMENT), ("@Override", META), ("@SuppressWarnings", META),
                   ('"unchecked"', STRING), ("public", KEYWORD), ("final", KEYWORD), ("class", KEYWORD),
                   ("Box", TYPE), ("extends", KEYWORD), ("Comparable", TYPE), ("implements", KEYWORD),
                   ("Shape", TYPE), ("int", TYPE), ("MAX_SIZE", NUMBER), ("100", NUMBER), ("char", TYPE),
                   ("'a'", STRING), ("100L", NUMBER), ("1e-3", NUMBER), ("String", TYPE), ('"""', STRING),
                   ('        a "block" of text', STRING), ('        """', STRING), ("void", TYPE),
                   ("run", FUNCTION), ("throws", KEYWORD), ("Exception", TYPE), ("var", KEYWORD), ("new", KEYWORD),
                   ("ArrayList", TYPE), ("System", TYPE), ("println", FUNCTION), ("size", FUNCTION))
        self.assertEqual(self.stack_after("java", 'String s = """'), ("text-block",))

    def test_javascript_and_typescript(self):
        text = ('#!/usr/bin/env node\n'
                'import fs, { readFile as rf } from "node:fs"; // comment\n'
                'const re = /ab+c[/\\]]\\//gi, half = a / 2 / b, n = 0x1F + 1_000n + .5e3, s = \'it\\\'s\';\n'
                'class Queue extends Base { static #size = 1; get length() { return this.#size; } }\n'
                'function* gen(first = 1) { yield obj.default.delete(first); }\n'
                'const text = `line ${items.map(x => `<${x}>`).join(", ")}\n'
                'second ${ {a: 1}.a } \\` end`; for (const x of xs) if (x instanceof Queue) new Map();\n'
                '@decorator\n'
                'export default MAX_SIZE;\n')
        self.check("javascript", text,
                   ("#!/usr/bin/env node", COMMENT), ("import", KEYWORD), (" fs, { readFile ", None),
                   ("as", KEYWORD), ("from", KEYWORD), ('"node:fs"', STRING), ("// comment", COMMENT),
                   ("const", KEYWORD), ("/ab+c[/\\]]\\//gi", STRING), (", half = a / ", None), ("2", NUMBER),
                   (" / b, n = ", None), ("0x1F", NUMBER), ("1_000n", NUMBER), (".5e3", NUMBER),
                   ("'it\\'s'", STRING), ("class", KEYWORD), ("Queue", TYPE), ("extends", KEYWORD), ("Base", TYPE),
                   ("static", KEYWORD), ("1", NUMBER), ("get", KEYWORD), ("length", FUNCTION), ("return", KEYWORD),
                   ("this", KEYWORD), ("function", KEYWORD), ("gen", FUNCTION), ("yield", KEYWORD),
                   (" obj.default.", None), ("delete", FUNCTION), ("const", KEYWORD), ("`line ", STRING),
                   ("${", VARIABLE), ("items.", None), ("map", FUNCTION), ("`<", STRING), ("${", VARIABLE),
                   ("x", None), ("}", VARIABLE), (">`", STRING), ("join", FUNCTION), ('", "', STRING),
                   ("}", VARIABLE), ("second ", STRING), ("${", VARIABLE), (" {a: ", None), ("1", NUMBER),
                   ("}.a ", None), ("}", VARIABLE), (" \\` end`", STRING), ("for", KEYWORD), ("const", KEYWORD),
                   ("of", KEYWORD), ("if", KEYWORD), ("instanceof", KEYWORD), ("Queue", TYPE), ("new", KEYWORD),
                   ("Map", TYPE), ("@decorator", META), ("export", KEYWORD), ("default", KEYWORD),
                   ("MAX_SIZE", NUMBER))
        self.assertEqual(self.stack_after("javascript", "x = `a ${ `b ${ {"),
                         ("template", "interpolation", "template", "interpolation", "braces"))
        self.assertEqual(self.stack_after("javascript", "x = /a[b/"), ())           # ends with its line
        text = ('interface Shape<T> extends Base { readonly side: number; name?: string | null }\n'
                'type Alias = { [key: string]: Shape<number> }; const type = 3;\n'
                'export abstract class A implements I { private x = type as unknown; }\n')
        self.check("typescript", text,
                   ("interface", KEYWORD), ("Shape", TYPE), ("readonly", KEYWORD), ("number", TYPE),
                   ("string", TYPE), ("null", TYPE), ("type", KEYWORD), ("Alias", TYPE), ("string", TYPE),
                   ("number", TYPE), ("const", KEYWORD), (" type = ", None), ("abstract", KEYWORD),
                   ("implements", KEYWORD), ("private", KEYWORD), (" x = type ", None), ("as", KEYWORD))
        self.check("javascript", "interface x; let y: number", ("interface x; ", None), ("let", KEYWORD),
                   (" y: number", None))

    def test_sql(self):
        text = ("-- a comment\n"
                "CREATE TABLE IF NOT EXISTS \"select table\" (id SERIAL PRIMARY KEY,\n"
                "  name VARCHAR(255) DEFAULT 'it''s');\n"
                "select count(*), u.name from `from` u where u.age >= 18.5 and note like '%x\\'y%' /* c */ limit 10;\n"
                "INSERT INTO t VALUES (1, 'over\n"
                "lines', NULL, @session, :name, $1, x::text);\n")
        self.check("sql", text,
                   ("-- a comment", COMMENT), ("CREATE", KEYWORD), ("TABLE", KEYWORD), ("IF", KEYWORD),
                   ("\"select table\"", None), ("SERIAL", TYPE), ("PRIMARY", KEYWORD), ("VARCHAR", TYPE),
                   ("255", NUMBER), ("DEFAULT", KEYWORD), ("'it''s'", STRING), ("select", KEYWORD),
                   ("count", FUNCTION), (", u.name ", None), ("from", KEYWORD), (" `from` u ", None),
                   ("where", KEYWORD), ("18.5", NUMBER), ("and", KEYWORD), ("like", KEYWORD), ("'%x\\'y%'", STRING),
                   ("/* c */", COMMENT), ("limit", KEYWORD), ("10", NUMBER), ("INSERT", KEYWORD),
                   ("'over", STRING), ("lines'", STRING), ("NULL", NUMBER), ("@session", VARIABLE),
                   (":name", VARIABLE), ("$1", VARIABLE), (", x::", None), ("text", TYPE))


class DataTest(LexerTestCase):
    def test_json(self):
        text = ('{ "name": "a \\" b", "n": -1.5e3, "list": [true, false, null, "x"],\n'
                '  // a comment, as settings files have\n'
                '  "nested": {"a:b" : 1}, "open": "no end\n'
                '}')
        self.check("json", text,
                   ("{ ", None), ('"name"', PROPERTY), (": ", None), ('"a \\" b"', STRING), ('"n"', PROPERTY),
                   ("-1.5e3", NUMBER), ('"list"', PROPERTY), ("true", NUMBER), ("false", NUMBER), ("null", NUMBER),
                   ('"x"', STRING), ("// a comment, as settings files have", COMMENT), ('"nested"', PROPERTY),
                   ('"a:b"', PROPERTY), ("1", NUMBER), ('"open"', PROPERTY), ('"no end', STRING), ("}", None))

    def test_toml(self):
        text = ('# comment\n'
                '[package]\n'
                'name = "x"   # trailing\n'
                '"a key".sub = \'literal\'\n'
                'released = 1979-05-27T07:32:00Z\n'
                'matrix = [1, 2.5,\n'
                '  ["a", "b"],\n'
                ']\n'
                'inline = { first = 1, second = true }\n'
                '[[bin]]\n'
                'text = """\n'
                'over "lines" \\"""\n'
                '""" # after\n'
                "path = '''C:\\\n"
                "x''' # later\n")
        self.check("toml", text,
                   ("# comment", COMMENT), ("[package]", HEADING), ("name", PROPERTY), (" = ", None),
                   ('"x"', STRING), ("# trailing", COMMENT), ('"a key".sub', PROPERTY), ("'literal'", STRING),
                   ("released", PROPERTY), ("1979-05-27T07:32:00Z", NUMBER), ("matrix", PROPERTY), ("1", NUMBER),
                   ("2.5", NUMBER), ("  [", None), ('"a"', STRING), ('"b"', STRING), ("],\n]", None),
                   ("inline", PROPERTY), ("first", PROPERTY), ("1", NUMBER), ("second", PROPERTY),
                   ("true", NUMBER), ("[[bin]]", HEADING), ("text", PROPERTY), ('"""', STRING),
                   ('over "lines" \\"""', STRING), ('"""', STRING), ("# after", COMMENT), ("path", PROPERTY),
                   ("'''C:\\", STRING), ("x'''", STRING), ("# later", COMMENT))

    def test_ini_desktop_entries_and_units(self):
        text = ('; a comment\n'
                '# another\n'
                '[Desktop Entry]\n'
                'Name=Text Editor\n'
                'Name[de]=Texteditor\n'
                'Exec=boswas-text-editor %F  # not a comment\n'
                'Terminal=false\n'
                'X-Count = 12\n'
                'Comment=Don\'t "quote" me; really\n'
                '[Service]\n'
                'ExecStart=/usr/bin/tool --level=3\n'
                'Restart=on-failure\n'
                'key: yes\n'
                'no value here\n')
        self.check("ini", text,
                   ("; a comment", COMMENT), ("# another", COMMENT), ("[Desktop Entry]", HEADING),
                   ("Name", PROPERTY), ("=Text Editor", None), ("Name[de]", PROPERTY), ("Exec", PROPERTY),
                   ("=boswas-text-editor %F  # not a comment", None), ("Terminal", PROPERTY), ("false", NUMBER),
                   ("X-Count", PROPERTY), ("12", NUMBER), ("Comment", PROPERTY), ("=Don't ", None),
                   ('"quote"', STRING), (" me; really", None), ("[Service]", HEADING), ("ExecStart", PROPERTY),
                   ("=/usr/bin/tool --level=3", None), ("Restart", PROPERTY), ("=on-failure", None),
                   ("key", PROPERTY), ("yes", NUMBER), ("no value here", None))

    def test_yaml(self):
        text = ('# comment\n'
                '---\n'
                'key: value  # trailing\n'
                '"quoted key": \'single \'\'quoted\'\' value\'\n'
                'jobs:\n'
                '  - name: build it\n'
                '    count: 12\n'
                '    enabled: true\n'
                '    url: http://example.com/a#b\n'
                '    run: |\n'
                '      echo "hi"   # not a comment\n'
                '      key: not a key\n'
                '\n'
                '      still: text\n'
                '    after: &anchor [1, yes, "s"]\n'
                'ref: *anchor\n'
                'kind: !!str 12\n'
                'title: Don\'t panic\n'
                'at: 12:30:00\n')
        self.check("yaml", text,
                   ("# comment", COMMENT), ("---", META), ("key", PROPERTY), (": value  ", None),
                   ("# trailing", COMMENT), ('"quoted key"', PROPERTY), ("'single ''quoted'' value'", STRING),
                   ("jobs", PROPERTY), ("  - ", None), ("name", PROPERTY), (": build it", None),
                   ("count", PROPERTY), ("12", NUMBER), ("enabled", PROPERTY), ("true", NUMBER), ("url", PROPERTY),
                   (": http://example.com/a#b", None), ("run", PROPERTY), ("|", KEYWORD),
                   ('      echo "hi"   # not a comment', STRING), ("      key: not a key", STRING),
                   ("      still: text", STRING), ("after", PROPERTY), ("&anchor", VARIABLE), ("1", NUMBER),
                   ("yes", NUMBER), ('"s"', STRING), ("ref", PROPERTY), ("*anchor", VARIABLE), ("kind", PROPERTY),
                   ("!!str", TYPE), ("title", PROPERTY), (": Don't panic", None), ("at", PROPERTY),
                   ("12:30:00", NUMBER))
        self.assertEqual(self.stack_after("yaml", "- text: >-\n    folded\n\n    more"), (("block", 2),))
        self.assertEqual(self.stack_after("yaml", "- text: >-\n    folded\n  next: 1"), ())
        self.check("yaml", "a: |\n  text\nb: 1", ("a", PROPERTY), ("  text", STRING), ("b", PROPERTY), ("1", NUMBER))


class MarkupTest(LexerTestCase):
    def test_markdown(self):
        text = ('# A heading with *stars*\n'
                'Some **bold** and *italic* and ***both*** and __bold too__ and _it_ and snake_case_word.\n'
                'Inline `code` and ``co`de`` and a [link](http://x.y/z "title") and [ref][id] and 2 * 3 * 4.\n'
                '<https://auto.link> or https://bare.link/x?y=1, and \\*not em\\* and 2**3.\n'
                '- item\n'
                '1. first\n'
                '> quote with **weight**\n'
                '***\n'
                'Title\n'
                '=====\n'
                '```python\n'
                'def x(): "not read" # **no**\n'
                '```\n'
                '~~~\n'
                'tilde ``` inside\n'
                '~~~~\n'
                '[id]: http://example.com  "Title"\n'
                '<!-- a comment\n'
                'still --> after it\n')
        self.check("markdown", text,
                   ("# A heading with *stars*", HEADING), ("Some ", None), ("**bold**", STRONG), (" and ", None),
                   ("*italic*", EMPHASIS), ("***both***", STRONG), ("__bold too__", STRONG), ("_it_", EMPHASIS),
                   (" and snake_case_word.", None), ("`code`", STRING), ("``co`de``", STRING), ("[", None),
                   ("link", LINK), ("](", None), ("http://x.y/z", STRING), (' "title") and [', None),
                   ("ref", LINK), ("][", None), ("id", STRING), ("] and 2 * 3 * 4.", None),
                   ("<https://auto.link>", LINK), (" or ", None), ("https://bare.link/x?y=1", LINK),
                   (", and \\*not em\\* and 2**3.", None), ("-", META), (" item", None), ("1.", META),
                   (" first", None), (">", META), ("quote with ", None), ("**weight**", STRONG), ("***", META),
                   ("Title", None), ("=====", HEADING), ("```python", STRING),
                   ('def x(): "not read" # **no**', STRING), ("```", STRING), ("~~~", STRING),
                   ("tilde ``` inside", STRING), ("~~~~", STRING), ("[id]:", LINK), ("http://example.com", STRING),
                   ("<!-- a comment", COMMENT), ("still -->", COMMENT), (" after it", None))
        self.assertEqual(self.stack_after("markdown", "```\ncode\n``"), (("fence", ("`", 3)),))
        self.assertEqual(self.stack_after("markdown", "````\n```\n`````"), ())

    def test_html(self):
        text = ('<!DOCTYPE html>\n'
                '<!-- a comment\n'
                '  goes on --> <p class="a b" hidden data-x=\'1\' id=main>Text &amp; &#x41; &bogus <br/></p>\n'
                '<a href="over\n'
                'lines">x</a>\n'
                '<style>\n'
                '  p.note > a:hover { color: #fff; margin: 0 auto 1.5em; } /* c */\n'
                '</style>\n'
                '<script type="module">\n'
                '  // a comment with </b> in it\n'
                '  const s = `tpl ${a}`; if (a < b && c > d) x = "</div>"; /* open\n'
                '</script><p>after</p>\n'
                '<SCRIPT src="x.js"></SCRIPT><em>done</em>\n')
        self.check("html", text,
                   ("<!DOCTYPE html>", META), ("<!-- a comment", COMMENT), ("  goes on -->", COMMENT), ("<p", TAG),
                   ("class", PROPERTY), ('"a b"', STRING), ("hidden", PROPERTY), ("data-x", PROPERTY),
                   ("'1'", STRING), ("id", PROPERTY), ("main", STRING), (">", TAG), ("Text ", None),
                   ("&amp;", NUMBER), ("&#x41;", NUMBER), (" &bogus ", None), ("<br", TAG), ("/>", TAG),
                   ("</p", TAG), ("<a", TAG), ("href", PROPERTY), ('"over', STRING), ('lines"', STRING),
                   (">", TAG), ("x", None), ("</a>", TAG), ("<style>", TAG), ("p", TAG), (".note", TYPE),
                   ("a", TAG), (":hover", KEYWORD), ("color", PROPERTY), ("#fff", NUMBER), ("margin", PROPERTY),
                   ("0", NUMBER), (" auto ", None), ("1.5em", NUMBER), ("/* c */", COMMENT), ("</style>", TAG),
                   ("<script", TAG), ("type", PROPERTY), ('"module"', STRING),
                   ("// a comment with </b> in it", COMMENT), ("const", KEYWORD), ("`tpl ", STRING),
                   ("if", KEYWORD), (" (a < b && c > d) x = ", None), ('"</div>"', STRING), ("/* open", COMMENT),
                   ("</script>", TAG), ("<p>", TAG), ("after", None), ("<SCRIPT", TAG), ("src", PROPERTY),
                   ('"x.js"', STRING), ("></SCRIPT><em>", TAG), ("done", None))
        self.assertEqual(self.stack_after("html", "<script>\nlet s = `a ${"),
                         ("js.root", "js.template", "js.interpolation"))
        self.assertEqual(self.stack_after("html", "<script>\nlet s = `a ${\n</script>"), ())
        self.assertEqual(self.stack_after("html", "<style>\na { b: c;\n</style> <p"), ("tag",))

    def test_xml(self):
        text = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE policyconfig PUBLIC "-//x//DTD" "http://x/y.dtd">\n'
                '<ns:root xmlns:ns="urn:x" a=\'1\'>\n'
                '  <![CDATA[ <not> a tag ]]> &lt;\n'
                '  <script>let x = 1;</script><empty/>\n'
                '</ns:root>\n')
        self.check("xml", text,
                   ("<?xml version=", META), ('"1.0"', STRING), ("?>", META), ("<!DOCTYPE policyconfig PUBLIC ", META),
                   ('"-//x//DTD"', STRING), ("<ns:root", TAG), ("xmlns:ns", PROPERTY), ('"urn:x"', STRING),
                   ("a", PROPERTY), ("'1'", STRING), ("<![CDATA[", META), (" <not> a tag ", STRING), ("]]>", META),
                   ("&lt;", NUMBER), ("<script>", TAG), ("let x = 1;", None), ("</script><empty/>", TAG),
                   ("</ns:root>", TAG))

    def test_css(self):
        text = ('@charset "utf-8";\n'
                '@import url("x.css") screen;\n'
                ':root { --main: #06c; }\n'
                '/* a comment\n'
                '   on two lines */\n'
                'a.link, #top > li:nth-child(2n+1)::before, input[type="text"] {\n'
                '  color: var(--main);\n'
                '  font: 12px/1.5 "Helvetica Neue", sans-serif;\n'
                '  background: url(img/x.png) no-repeat -10px 50% !important;\n'
                '}\n'
                '@media screen and (min-width: 40em) {\n'
                '  .col { width: calc(100% - 2rem); }\n'
                '}\n'
                '@font-face { font-family: Inter; src: url(x.woff2); }\n')
        self.check("css", text,
                   ("@charset", KEYWORD), ('"utf-8"', STRING), ("@import", KEYWORD), ("url", FUNCTION),
                   ('"x.css"', STRING), (") screen;", None), (":root", KEYWORD), ("--main", PROPERTY),
                   ("#06c", NUMBER), ("/* a comment", COMMENT), ("   on two lines */", COMMENT), ("a", TAG),
                   (".link", TYPE), ("#top", TYPE), ("li", TAG), (":nth-child", KEYWORD), ("::before", KEYWORD),
                   ("input", TAG), ("type", PROPERTY), ('"text"', STRING), ("color", PROPERTY), ("var", FUNCTION),
                   ("(--main);", None), ("font", PROPERTY), ("12px", NUMBER), ("1.5", NUMBER),
                   ('"Helvetica Neue"', STRING), (", sans-serif;", None), ("background", PROPERTY),
                   ("url", FUNCTION), ("(img/x.png) no-repeat ", None), ("-10px", NUMBER), ("50%", NUMBER),
                   ("!important", KEYWORD), ("@media", KEYWORD), (" screen and (min-width: ", None),
                   ("40em", NUMBER), (".col", TYPE), ("width", PROPERTY), ("calc", FUNCTION), ("100%", NUMBER),
                   ("2rem", NUMBER), ("@font-face", KEYWORD), ("font-family", PROPERTY), (": Inter; ", None),
                   ("src", PROPERTY), ("url", FUNCTION))
        self.assertEqual(self.stack_after("css", "@media print { a { b: c"), ("nested", "declarations"))
        self.assertEqual(self.stack_after("css", "@media print { a { b: c } }"), ())

    def test_diff(self):
        text = ('diff --git a/x b/x\n'
                'index 123..456 100644\n'
                '--- a/x\n'
                '+++ b/x\n'
                '@@ -1,5 +1,6 @@ def f():\n'
                ' context + and - in it\n'
                '-removed\n'
                '+added\n'
                '\\ No newline at end of file\n'
                '3c3\n'
                '< old\n'
                '> new\n'
                '! changed\n')
        self.check("diff", text,
                   ("diff --git a/x b/x", META), ("index 123..456 100644", META), ("--- a/x", HEADING),
                   ("+++ b/x", HEADING), ("@@ -1,5 +1,6 @@", CHANGED), (" def f():", None),
                   (" context + and - in it", None), ("-removed", DELETED), ("+added", INSERTED),
                   ("\\ No newline at end of file", COMMENT), ("3c3", CHANGED), ("< old", DELETED),
                   ("> new", INSERTED), ("! changed", CHANGED))

    def test_makefile(self):
        text = ('# comment\n'
                'CC ?= gcc\n'
                'CFLAGS := -O2 $(shell pkg-config --cflags x) # trailing\n'
                'export PATH := $(PATH):/x\n'
                'OBJS = $(patsubst %.c,%.o,$(wildcard *.c)) ${EXTRA}\n'
                '.PHONY: all clean\n'
                'all: $(OBJS) prog\n'
                '\t@echo "Building $@ from $<" && echo it\'s done \\# not a comment\n'
                'ifeq ($(DEBUG),1)\n'
                '  CFLAGS += -g\n'
                'endif\n'
                '-include local.mk\n')
        self.check("makefile", text,
                   ("# comment", COMMENT), ("CC", VARIABLE), (" ?= gcc", None), ("CFLAGS", VARIABLE),
                   (" := -O2 ", None), ("$(", VARIABLE), ("shell", FUNCTION), (" pkg-config --cflags x)", VARIABLE),
                   ("# trailing", COMMENT), ("export", KEYWORD), ("PATH", VARIABLE), ("$(PATH)", VARIABLE),
                   (":/x", None), ("OBJS", VARIABLE), ("patsubst", FUNCTION), ("wildcard", FUNCTION),
                   ("${EXTRA}", VARIABLE), (".PHONY", FUNCTION), (": all clean", None), ("all", FUNCTION),
                   (": ", None), ("$(OBJS)", VARIABLE), (" prog", None), ('"Building $@ from $<"', STRING),
                   (" && echo it's done \\# not a comment", None), ("ifeq", KEYWORD), ("$(DEBUG)", VARIABLE),
                   ("CFLAGS", VARIABLE), (" += -g", None), ("endif", KEYWORD), ("-include", KEYWORD),
                   (" local.mk", None))
        self.assertEqual(self.stack_after("makefile", "X = $(open"), ())             # ends with its line

class EngineTest(LexerTestCase):
    def test_a_line_is_read_from_the_states_of_the_one_before(self):
        lexer = syntax.by_key("c").lexer
        spans, stack = lexer.lex("int x; /* starts")
        self.assertEqual(stack, ("root", "comment"))
        self.assertEqual(spans, [(0, 3, TYPE), (7, 2, COMMENT), (9, 7, COMMENT)])
        self.assertEqual(lexer.lex("int y;", stack), ([(0, 6, COMMENT)], stack))
        self.assertEqual(lexer.lex("", stack), ([], stack))
        self.assertEqual(lexer.lex("ends */ int z;", stack), ([(0, 5, COMMENT), (5, 2, COMMENT), (8, 3, TYPE)],
                                                               ("root",)))
        self.assertEqual(lexer.lex("int y;", None), lexer.lex("int y;", lexer.root))
        hash(stack)                                                # a state can be looked up

    def test_nesting_has_an_end(self):
        for key, opening in (("shell", '"$('), ("javascript", "`${"), ("rust", "/*"), ("css", "a {"),
                             ("shell", "$(("), ("makefile", "$(")):
            lexer = syntax.by_key(key).lexer
            _spans, stack = lexer.lex(opening * 500)
            self.assertLessEqual(len(stack), syntax.MAX_DEPTH, key)
            _spans, stack = lexer.lex(opening * 500, stack)
            self.assertLessEqual(len(stack), syntax.MAX_DEPTH, key)
        lexer = syntax.by_key("shell").lexer
        _spans, stack = lexer.lex(" ".join(f"<<E{number}" for number in range(500)))
        self.assertLessEqual(len(stack), syntax.MAX_DEPTH)
        self.assertEqual(stack[-1], ("here-document", ("E0", False)))         # the first is read first

    def test_any_text_gives_spans_in_order_and_a_known_state(self):
        pieces = ['"', "'", "\\", "/*", "*/", "//", "#", "<!--", "-->", "<", ">", "</", "{", "}", "${", "$(",
                  "((", "))", "(", ")", "[", "]", "`", "```", "~~~", "*", "**", "_", "=", ":", ": ", "- ", "|",
                  ">-", "<<EOF", "<<-'A B'", "EOF", "@", "!", "&", ";", ",", ".", "%", "+", "-", "$x", "1", "0x1F",
                  "1.5e3", "word", "Word", "WORD", "if", "def ", "class ", "fn ", "func ", "<script>",
                  "</script>", "<style>", "</style>", "<a href=", "r#\"", "\"#", '"""', "'''", "é", "\u00a0",
                  "\U0001f600", "\t", " ", "  ", "/", "/x/", "?>", "<?", "]]>", "<![CDATA[", "@media ", "--",
                  "+++ ", "@@ ", "a:", "k = ", "[t]", "~"]
        chooser = random.Random(20261229)
        for language in syntax.languages():
            lexer = language.lexer
            known = set(language.states)
            stack = None
            for _ in range(400):
                line = "".join(chooser.choice(pieces) for _ in range(chooser.randrange(0, 24)))
                before = stack
                spans, stack = lexer.lex(line, before)
                self.assertEqual(lexer.lex(line, before), (spans, stack))      # the same again: nothing is kept
                position = 0
                for start, length, kind in spans:
                    self.assertGreaterEqual(start, position, (language.key, line))
                    self.assertGreater(length, 0, (language.key, line))
                    self.assertIn(kind, syntax.KINDS, (language.key, line))
                    position = start + length
                self.assertLessEqual(position, len(line), (language.key, line))
                self.assertIsInstance(stack, tuple)
                self.assertEqual(stack[0], language.root)
                self.assertLessEqual(len(stack), syntax.MAX_DEPTH)
                for frame in stack:
                    self.assertIn(frame if isinstance(frame, str) else frame[0], known, (language.key, line))
                hash(stack)

    def test_a_table_that_names_a_missing_state_is_refused(self):
        with self.assertRaises(ValueError):
            syntax.Language("x", "X", {"root": syntax.State([(r"a", None, "nowhere")])}).lexer
        with self.assertRaises(ValueError):
            syntax.Language("x", "X", {"root": syntax.State([(r"(a)(b)", (KEYWORD,))])}).lexer

    def test_a_rule_that_matches_nothing_does_not_hold_the_lexer_up(self):
        # Two states that hand a place to each other without reading it: after a few turns it is skipped.
        states = {"root": syntax.State([(r"(?=x)", None, "other"), (r"b++", KEYWORD)]),
                  "other": syntax.State([(r"(?=x)", None, syntax.POP)], default=STRING)}
        lexer = syntax.Language("x", "X", states).lexer
        spans, stack = lexer.lex("bbxbbxb")
        self.assertEqual(spans, [(0, 2, KEYWORD), (2, 1, STRING), (3, 2, STRING), (6, 1, KEYWORD)])
        self.assertEqual(stack, ("root",))
        self.assertLess(len(lexer.lex("x" * 1000)[0]), 1001)


class LinearTimeTest(unittest.TestCase):
    """No line, however long and whatever it holds, takes the lexers more than time in proportion."""

    def rules(self):
        for language in syntax.languages():
            for name, state in language.states.items():
                if isinstance(state, syntax.State):
                    for rule in state.rules:
                        yield language.key, name, rule

    def test_no_rule_can_go_back_into_a_repetition(self):
        try:
            import re._constants as constants
            import re._parser as parser
        except ImportError:                                 # the parser of this Python is somewhere else
            self.skipTest("re._parser is not there")

        def problems(tree, inside: bool = False) -> list[str]:
            found = []
            for operation, argument in tree:
                if operation in (constants.MAX_REPEAT, constants.MIN_REPEAT):
                    _low, high, body = argument
                    if operation is constants.MIN_REPEAT:
                        found.append("a lazy repetition")
                    if high == constants.MAXREPEAT:
                        found.append("a repetition without a bound that is not possessive")
                    elif high > 1 and inside:
                        found.append("a bounded repetition inside another")
                    found += problems(body, inside or high > 1)
                elif operation is constants.POSSESSIVE_REPEAT:
                    found += problems(argument[2], inside)
                elif operation is constants.ATOMIC_GROUP:
                    found += problems(argument, inside)
                elif operation is constants.SUBPATTERN:
                    found += problems(argument[3], inside)
                elif operation is constants.BRANCH:
                    for branch in argument[1]:
                        found += problems(branch, inside)
                elif operation in (constants.ASSERT, constants.ASSERT_NOT):
                    found += problems(argument[1], inside)
                elif operation is constants.GROUPREF_EXISTS:
                    found.append("a conditional")
                elif operation is constants.GROUPREF:
                    found.append("a reference to a group (the groups are renumbered)")
            return found

        # The check finds what it is for.
        self.assertTrue(problems(parser.parse(r"(a+)+b")))
        self.assertTrue(problems(parser.parse(r"a.*?b")))
        self.assertTrue(problems(parser.parse(r"(?:a{1,9}){1,9}")))
        self.assertTrue(problems(parser.parse(r"(a)\1")))
        self.assertEqual(problems(parser.parse(r'"[^"\\]*+(?:\\.[^"\\]*+)*+"?+(?:a|b{1,3})')), [])
        count = 0
        for key, name, rule in self.rules():
            count += 1
            self.assertEqual(problems(parser.parse(rule[0])), [], f"{key}, state {name}: {rule[0]}")
        self.assertGreater(count, 400)

    def test_a_rule_reads_something_or_changes_the_state(self):
        for key, name, rule in self.rules():
            if len(rule) < 3 or rule[2] is None:
                self.assertIsNone(re.compile(rule[0]).fullmatch(""), f"{key}, state {name}: {rule[0]}")

    @staticmethod
    def seconds(key: str, line: str) -> float:
        lexer = syntax.by_key(key).lexer
        started = time.perf_counter()
        lexer.lex(line)
        return time.perf_counter() - started

    def test_lines_of_200000_characters_of_the_worst_kind(self):
        worst = {
            # what every lexer meets: a string that never ends, and one word
            "": ['"' + '\\"' * (LONG_LINE // 2), "a" * LONG_LINE],
            "python": ["'''" * (LONG_LINE // 3), "f'" * (LONG_LINE // 2)],
            "shell": ['"$(' * (LONG_LINE // 3), "<<A " * (LONG_LINE // 4), "a=" * (LONG_LINE // 2)],
            "json": ['"a' * (LONG_LINE // 2), '"a":' * (LONG_LINE // 4)],
            "toml": ["a_" * (LONG_LINE // 2), "'" * LONG_LINE],
            "ini": ["a " * (LONG_LINE // 2), "a=" + '"' * LONG_LINE],
            "yaml": ["a_" * (LONG_LINE // 2), "k: " + "'a " * (LONG_LINE // 3), "- " * (LONG_LINE // 2)],
            "markdown": ["*a" * (LONG_LINE // 2), "[a](" * (LONG_LINE // 4), "_a" * (LONG_LINE // 2),
                         "`` ` " * (LONG_LINE // 5), "<a:" * (LONG_LINE // 3)],
            "html": ["<a " * (LONG_LINE // 3), "<script>" + "=/[" * (LONG_LINE // 3), "&#" * (LONG_LINE // 2)],
            "xml": ["<a b=" * (LONG_LINE // 5), "<!" * (LONG_LINE // 2)],
            "css": ["a-" * (LONG_LINE // 2), "a{b:" * (LONG_LINE // 4), "url(" * (LONG_LINE // 4)],
            "javascript": ["=/[" * (LONG_LINE // 3), "`${" * (LONG_LINE // 3), "(/a" * (LONG_LINE // 3)],
            "typescript": ["type a" * (LONG_LINE // 6), ": string" * (LONG_LINE // 8)],
            "c": ["/*" * (LONG_LINE // 2), "'a" * (LONG_LINE // 2), "1'" * (LONG_LINE // 2)],
            "cpp": ["'a" * (LONG_LINE // 2), 'R"(' * (LONG_LINE // 3)],
            "rust": ['r#"' * (LONG_LINE // 3), "#[[" * (LONG_LINE // 3), "'a" * (LONG_LINE // 2)],
            "go": ["`" * LONG_LINE, "'\\" * (LONG_LINE // 2)],
            "java": ['"""' * (LONG_LINE // 3), "@a." * (LONG_LINE // 3)],
            "sql": ["'" * LONG_LINE, "a::" * (LONG_LINE // 3)],
            "diff": ["@@ " + "@" * LONG_LINE, "+" * LONG_LINE],
            "makefile": ["$(" * (LONG_LINE // 2), "a " * (LONG_LINE // 2) + ":", "'" * LONG_LINE],
        }
        for language in syntax.languages():
            for line in worst[""] + worst[language.key]:
                self.assertGreaterEqual(len(line), LONG_LINE - 8)
                taken = self.seconds(language.key, line)
                if taken > 3.0:                             # a busy machine gets a second chance
                    taken = min(taken, self.seconds(language.key, line))
                self.assertLess(taken, 3.0, f"{language.key}: the line that begins {line[:16]!r}")

    def test_four_times_the_line_takes_four_times_as_long(self):
        # A rule that reads far and then gives up, from every place of a line again, takes sixteen times as
        # long for four times the line. Measured against itself, so on a machine of any speed; what stays
        # under the floor for the long line is not timed finely enough to compare, and fast enough anyway.
        short, long, floor = 3_000, 12_000, 0.03
        pieces = ['"', "'", '\\"', "/", "<", "{", "$", "(", "a ", "1", "1e", "0x", " ", "\t", "#", "`", "]", "](",
                  "_", "*", "&", "=", ":", "a:", "a.", ".", "@", "!", "-", "A", "a-", "_a", "a(", "é", "a[", "a="]
        for language in syntax.languages():
            for piece in pieces:
                taken = self.seconds(language.key, piece * (long // len(piece)))
                if taken <= floor:
                    continue
                base = min(self.seconds(language.key, piece * (short // len(piece))) for _ in range(3))
                taken = min(taken, self.seconds(language.key, piece * (long // len(piece))))
                self.assertLess(taken, max(floor, 8 * base),
                                f"{language.key}: {long:,} characters of {piece!r} took {taken:.3f} s, "
                                f"{short:,} took {base:.4f} s")


if __name__ == "__main__":
    unittest.main()
