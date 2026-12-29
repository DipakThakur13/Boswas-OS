id: files
title: Files
group: Applications
icon: system-file-manager
summary: Browse, copy, move, find and compress your files, and use USB drives.
keywords: file manager, folder, copy, move, rename, delete, trash, recycle bin, usb drive, eject, zip, extract, search files, tabs, hidden files, properties
apps: com.boswas.Files
---
Files is the file manager. Open it with `Super+E` or from Start.

## Finding your way

- The **navigation pane** on the left has Home, your folders (Documents, Downloads, Pictures and so on), folders
  you pinned, the drives of the computer and the Trash.
- The **address bar** shows where you are; click a part of the path to go there. `Ctrl+L` turns it into a box to
  type a path.
- **Tabs** keep several folders open in one window: `Ctrl+T` opens one, `Ctrl+W` closes it.
- `Alt+Left` and `Alt+Right` go back and forward; `Alt+Up` or `Backspace` goes up one folder.
- **Views:** Details, List, Tiles and Icons in several sizes, with thumbnails for pictures. `Ctrl+H` shows or
  hides hidden files.

## Searching

Press `Ctrl+F` and type: Files searches the folder you are in and its subfolders.

## Copying and moving

1. Select the files. `Ctrl+A` selects all; `Ctrl` or `Shift` with a click adds to the selection.
2. Press `Ctrl+C` to copy or `Ctrl+X` to cut.
3. Go to the other folder and press `Ctrl+V`.

You can also drag files: dropped on the same drive they move, dropped on another drive they are copied. Hold
`Ctrl` while dragging to copy, `Shift` to move.

Copying, moving and deleting run in the background with a progress display and a Cancel button. When a name is
already taken, Files asks what to do. `Ctrl+Z` undoes the last operation and `Ctrl+Y` does it again.

## Renaming and deleting

- `F2` renames. `Ctrl+Shift+N` makes a new folder.
- `Delete` moves to the **Trash**, from where a file can be restored. `Shift+Delete` deletes for good, after a
  question.
- Open the Trash in the navigation pane to put files back (Restore) or to empty it (Empty Trash).

## Archives

Select files, right-click and choose "Compress to ZIP". Right-click a ZIP or TAR archive and choose "Extract
all" to unpack it into a new folder beside it. For more, see [Archive Manager](topic:documents#archive-manager).

## USB drives and other disks

A drive you plug in appears in the navigation pane. Click it to open it. Before you unplug it, click the eject
mark beside its name, so that everything is written to it first.

## Opening files

A double-click opens a file with its default application; "Open with" in the right-click menu chooses another.
Change the defaults in [Apps > Default apps](settings:default-apps).

> Important: Files never starts a program or a script just because you opened it: it asks first. A Windows
> program offers "Run with Boswas"; see [Windows and Android apps](topic:windows-apps).

## Keys

| Keys | What they do |
|---|---|
| `Ctrl+T`, `Ctrl+W` | New tab, close tab |
| `Ctrl+Tab`, `Ctrl+Shift+Tab` | Next tab, previous tab |
| `Ctrl+N` | New window |
| `F5` | Refresh |
| `Ctrl+L`, `Alt+D` | Type a path |
| `Ctrl+F`, `F3` | Search the folder and its subfolders |
| `Enter`, `Alt+Enter` | Open, Properties |
| `Ctrl+Shift+C` | Copy the file's path |
| `Ctrl+Shift+1` to `7` | Icons in four sizes, List, Details, Tiles |
| `Alt+Shift+P` | The details pane |
| `Ctrl+,` | Settings of Files |
