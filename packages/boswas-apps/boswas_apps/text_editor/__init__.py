"""Boswas Text Editor: a plain text editor with tabs.

``codec``, ``fileio``, ``session`` and ``settings`` use the standard library
only, and so do ``syntax`` and ``languages``, which tell the language of a
file and what to colour in it; ``search`` uses QtCore's regular expressions
and nothing else of Qt; ``ui`` is the window.
"""

APP_ID = "com.boswas.TextEditor"
DISPLAY_NAME = "Text Editor"
