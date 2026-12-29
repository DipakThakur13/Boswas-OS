id: about
title: About this guide
group: Help
icon: help-browser
summary: How to use Boswas Docs: searching, opening it from an application, and reading it in Terminal.
keywords: help, docs, documentation, manual, guide, f1, how to, search the guide, print
apps: com.boswas.Docs
---
Boswas Docs is the guide to Boswas OS. It is part of the system: it needs no internet connection, and nothing
you read or search for leaves the device.

## Finding something

- **Browse:** the pane on the left lists every chapter. Beside an article, "On this page" lists its sections.
- **Search:** click the search box or press `Ctrl+F` and type. The results show the chapter, the section and a
  line of text. `Enter` opens the first; clear the box to go back.
- **Back:** the back button above the chapters, or `Alt+Left`.

## Links that do things

A link in an article can show another place in the guide, open a page of Settings, or start an application. A
link that opens something outside the guide says so when you rest the pointer on it. `Tab` goes from link to
link and `Enter` opens one.

## From an application

Press `F1` in a Boswas application to open the chapter about it. In Terminal, `F1` belongs to the program that
runs there, so open the guide from Start instead.

## Text size

`Ctrl+Plus` and `Ctrl+Minus` make the text of the guide larger and smaller, and `Ctrl+0` puts it back. The size
you chose in [Accessibility > Text size](settings:text-size) applies here too.

## In Terminal

| Command | What it does |
|---|---|
| `boswas-docs --list` | Lists the chapters |
| `boswas-docs --print files` | Prints a chapter as text |
| `boswas-docs --search wifi password` | Lists the places that hold every word |
| `boswas-docs files` | Opens the guide at a chapter |

Each Boswas application also has a manual page, for example `man boswas-files`.

## If the guide is wrong

The guide describes Boswas OS as its makers documented it. If something on your screen differs from what you
read here, the screen is right; please tell your IT department or the people you got Boswas OS from.
