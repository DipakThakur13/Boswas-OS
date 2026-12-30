id: documents
title: Documents and archives
group: Applications
icon: boswas-document-viewer
summary: Read PDF files and write highlights and notes into them, scan paper, and open and make archives.
keywords: pdf, document viewer, reader, highlight, highlighter, marker, note, notes, comment, annotation, annotate, scan, scanner, zip, tar, 7z, rar, archive, compress, extract, print, presentation
apps: com.boswas.DocumentViewer#document-viewer, com.boswas.Scanner#scanner, com.boswas.ArchiveManager#archive-manager
---
## Document Viewer

Document Viewer reads PDF files and writes highlights and notes into them. A double-click on a PDF in Files
opens it there.

- **Tabs** keep several documents open. The side pane shows thumbnails of the pages, the document's outline,
  what a search found, or the document's highlights and notes.
- `Ctrl+F` finds text. Select text with the mouse and copy it with `Ctrl+C`.
- Choose a continuous view or page by page; `F5` starts a presentation.
- The viewer remembers the page and zoom at which you left a document.

### Highlights and notes

1. Select the text and choose **Highlight** (`Ctrl+Alt+H`). The arrow beside the button offers four markers:
  yellow, green, blue and pink.
2. **Add note** (`Ctrl+Alt+M`) writes a note for the selected text, or for the highlight you clicked. With
  nothing selected the note stands on its own: where you opened the menu with the right mouse button, or near
  the top of what you see of the page.
3. **Notes** in the side pane lists every highlight and note with its page, its colour in a word, the marked
  text and the note. `Enter` goes to one, `F2` opens its note, `Delete` removes it, and `Ctrl+Z` brings back
  what you removed.
4. **Save** (`Ctrl+S`) writes them into the file. The first time it asks, and says what it will write.
  **Save a copy** (`Ctrl+Shift+S`) writes another file and leaves yours as it is.

- Nothing is written before you save. A dot on the tab and a star in the title show that there is something to
  save, and closing asks first.
- Other programs show these highlights and notes, and Document Viewer shows theirs. A highlight or a note can
  be changed and removed here whoever made it; an underline, a drawing or a text box of another program is
  shown and listed, and stays as it is.
- Your name is not written into a file unless you turn on **Put my name on new highlights and notes** under
  More, Highlights and notes.
- Without a mouse, find the text with `Ctrl+F`: Highlight marks the match that is shown. `Ctrl+A` selects the
  text of the whole page.
- A signed document is saved only as a copy, because writing into it would change the file that was signed. A
  protected document whose author does not allow notes cannot be annotated, and a very large or damaged one
  neither: the viewer says which it is.

> Note: A highlight or note that you saved and removed later is gone from the page, and still inside the file's
> older data, where a specialist can find it. To pass a document on without it, print it to a new PDF file.

| Keys | What they do |
|---|---|
| `Ctrl+O`, `Ctrl+S`, `Ctrl+Shift+S`, `Ctrl+P` | Open, save, save a copy, print |
| `Ctrl+Alt+H`, `Ctrl+Alt+M` | Highlight, add a note |
| `Ctrl+Z`, `Ctrl+Y` | Undo, redo a change to highlights and notes |
| `Ctrl+G` | Go to a page |
| `Ctrl+Plus`, `Ctrl+Minus` | Zoom |
| `Ctrl+0`, `Ctrl+1`, `Ctrl+2` | Fit the page, actual size, fit the width |
| `Ctrl+[`, `Ctrl+]` | Rotate left, right |

Word, Excel, PowerPoint and OpenDocument files open in LibreOffice, read-only until you choose Edit Document.
See [Office, mail and the web](topic:office).

> Note: Highlights and notes are all Document Viewer writes into a PDF: it does not draw on a page, underline
> or strike out, fill in a form, or sign. What somebody filled into a form is not shown.

## Scanner

Scanner scans documents and pictures from a network or USB scanner.

1. Choose the scanner, then flatbed or feeder, the colour mode and the resolution.
2. **Preview** scans the glass quickly so that you can check the page.
3. **Scan** saves a picture at once (PNG or JPEG), or adds the page to a document (PDF): scan more pages, then
  choose Save PDF.

Scanners are listed in [Bluetooth & devices > Printers & scanners](settings:printers).

## Archive Manager

Archive Manager opens an archive like a folder. It extracts files, adds and deletes them, tests the archive and
creates new ones.

- ZIP and TAR archives (also compressed ones) always work.
- 7z and RAR archives work when 7-Zip is installed: see [Apps > Optional features](settings:optional-features).
- An archive never writes outside the folder you extract it into.

For a quick ZIP of a few files you do not need Archive Manager: see [Files](topic:files#archives).
