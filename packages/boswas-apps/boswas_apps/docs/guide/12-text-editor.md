id: text-editor
title: Text Editor
group: Applications
icon: accessories-text-editor
summary: Plain text with tabs, find and replace, and a session that comes back as you left it.
keywords: notepad, text file, edit, find, replace, encoding, line endings, tabs, word wrap, print, code, syntax highlighting
apps: com.boswas.TextEditor
---
Text Editor edits plain text: notes, configuration files, scripts and code.

## Working with files

- `Ctrl+N` opens a new tab, `Ctrl+O` opens a file, `Ctrl+S` saves, `Ctrl+Shift+S` saves under another name and
  `Ctrl+Alt+S` saves every tab.
- The editor keeps a file's **encoding** and **line endings** as they are. The status bar shows both; click
  them to choose others.
- When you close the editor it remembers the session. The next time, your tabs are back, unsaved text included.

## Finding and replacing

- `Ctrl+F` finds; `F3` and `Shift+F3` go to the next and previous match.
- `Ctrl+H` replaces. Both can use regular expressions.
- `Ctrl+G` goes to a line.

## Colours for code

Text Editor colours programs and configuration files by their language: Python, shell scripts, JSON, YAML, TOML,
INI files, desktop entries, Markdown, HTML, XML, CSS, JavaScript, TypeScript, C, C++, Rust, Go, Java, SQL, patches
and Makefiles.

- It knows the language from the file's name, or from a first line that starts with `#!`. A new tab is plain
  text until you save it or choose a language.
- The status bar shows the language. Click it to choose another one, or Plain text.
- The colours follow Onyx and Light and the contrast themes. They are only a way of showing the text: nothing of
  them is saved, copied or printed.
- A very long text (more than two million characters) is shown without colours; the status bar says so.
- "Syntax highlighting" in the View menu turns the colours off altogether.

## Viewing

- Word wrap is in the View menu and in the editor's settings.
- `Ctrl+Plus`, `Ctrl+Minus` and `Ctrl+0` zoom; so does `Ctrl` with the mouse wheel.
- `Ctrl+P` prints.

## Keys

| Keys | What they do |
|---|---|
| `Ctrl+Shift+N` | New window |
| `Ctrl+W`, `Ctrl+Shift+W` | Close the tab, close the window |
| `Ctrl+Tab`, `Ctrl+Shift+Tab` | Next tab, previous tab |
| `Ctrl+Z`, `Ctrl+Y` | Undo, redo |
| `F5` | Insert the time and date |
