"""Boswas Docs: the guide to Boswas OS, on the device. See boswas-docs(1).

How to use each part of the system: the desktop, the applications, Settings, security, and what Boswas OS does not
do yet. The guide is part of the package and needs no network; nothing a person reads or searches leaves the
device. A link in it can open the page of Settings or the application it speaks of.

Modules without Qt
  guide    the chapters (the files in ``guide/``), their strict subset of Markdown, the search, plain text
  links    what a link in the guide may open: a place in the guide, a page of Settings, an application
  render   a chapter as the HTML that Qt's rich text shows, in colours handed in by the window
Modules with widgets
  window   the window: chapters in the navigation pane, an article with its sections, search results
"""

APP_ID = "com.boswas.Docs"
DISPLAY_NAME = "Boswas Docs"
PROGRAM = "boswas-docs"
VERSION = "1.0"
