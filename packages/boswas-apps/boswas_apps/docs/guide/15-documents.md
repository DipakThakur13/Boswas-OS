id: documents
title: Documents and archives
group: Applications
icon: boswas-document-viewer
summary: Read PDF files, scan paper, and open and make archives.
keywords: pdf, document viewer, reader, scan, scanner, zip, tar, 7z, rar, archive, compress, extract, print, presentation
apps: com.boswas.DocumentViewer#document-viewer, com.boswas.Scanner#scanner, com.boswas.ArchiveManager#archive-manager
---
## Document Viewer

Document Viewer reads PDF files. A double-click on a PDF in Files opens it there.

- **Tabs** keep several documents open. The side pane shows thumbnails of the pages or the document's outline.
- `Ctrl+F` finds text. Select text with the mouse and copy it with `Ctrl+C`.
- Choose a continuous view or page by page; `F5` starts a presentation.
- The viewer remembers the page and zoom at which you left a document.

| Keys | What they do |
|---|---|
| `Ctrl+O`, `Ctrl+S`, `Ctrl+P` | Open, save a copy, print |
| `Ctrl+G` | Go to a page |
| `Ctrl+Plus`, `Ctrl+Minus` | Zoom |
| `Ctrl+0`, `Ctrl+1`, `Ctrl+2` | Fit the page, actual size, fit the width |
| `Ctrl+[`, `Ctrl+]` | Rotate left, right |

Word, Excel, PowerPoint and OpenDocument files open in LibreOffice, read-only until you choose Edit Document.
See [Office, mail and the web](topic:office).

> Note: Document Viewer cannot write notes or highlights into a PDF yet.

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
