id: start
title: Start and search
group: Get started
icon: boswas-launcher
summary: Open applications and recent files, find settings, search the web and run commands from Start.
keywords: start menu, search, launcher, pin, recommended, recent files, recently opened, all apps, run, find application, super key
---
Start opens with a tap on the `Super` key or a click on the Boswas mark. It is one page that scrolls under the
search box.

## Searching

Type as soon as Start is open (or press `Super+S`). Search finds applications, pages of Settings, files you
opened recently (by their names, under "Recent files") and commands, and offers to search the web.

- Applications you start often come first.
- Search is local: nothing you type leaves the computer unless you choose "Search DuckDuckGo for …", which
  opens your browser on DuckDuckGo's results.
- `Enter` opens the first result; the arrow keys choose another; `Escape` clears the search, then closes Start.

## The page

- **Pinned:** your pins. "Show all" shows the rest.
- **Recommended:** applications installed in the last two weeks, the ones you use most, and the
  [files you opened last](#recent-files).
- **All:** every application, by category, as a grid, or as a list under letters. A click on a letter opens an
  index of all letters. Start remembers the view you choose.

Right-click any application for Open, Pin to Start, Pin to taskbar, Open file location, Uninstall and the
application's own actions.

## Recent files

Under Recommended, Start shows the files you opened most recently: each with the icon of its type, its name, the
folder it is in and when you opened it. They share the rows of Recommended with the applications; "More files"
shows all of them, twenty at most.

- **Open:** click a file, or move to it with `Tab` or the arrow keys and press `Enter`. It opens with its default
  application.
- **Menu:** right-click it, or press the Menu key or `Shift+F10`, for Open, Open file location (Files, with the
  file selected) and Remove from list.
- **Remove from list:** takes the file out of the list; `Delete` does the same. The file itself stays.

The files come from the list of recently used files that applications share. Start does not show what an
application marked as private, hidden files, anything in the Trash, or files that are no longer there.

- To clear the whole list, use [Privacy & security > Activity history](settings:recent-files); Start is empty at
  once.
- To keep Start from showing files at all, turn off "Show recently opened files" in
  [Personalization > Start](settings:start). Start then does not read the list, and the Boswas applications stop
  adding to it.

> Note: A file appears when the application that opened it adds it to the shared list. Files, Text Editor,
> Document Viewer, Photos, Media Player and Archive Manager do, and so do LibreOffice and Firefox; a file opened
> only inside a program that does not (see [What is not there yet](topic:not-yet)) is not listed.

## Your account and power

At the bottom of Start are your account picture and the power button. The account menu has Lock, Switch user,
Sign out and Account settings. The power menu has Sleep, Restart and Shut down. Next to the power button are the
folders you chose in Settings (Settings and Files by default).

Signing out, restarting and shutting down ask first when windows are open.

## Run

`Super+R` starts a program by its name with its arguments, for example `boswas-files /tmp`. There is no shell
behind it: nothing is expanded and no pipe or redirection works.

## Changing Start

[Personalization > Start](settings:start) holds the layout (more pins, the default, or more recommendations),
whether recently added applications, most used applications and recently opened files are recommended, and the
folders next to the power button.
