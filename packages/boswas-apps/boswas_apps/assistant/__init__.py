"""Boswas AI: a window for the assistant that runs on this computer. See boswas-assistant(1).

The assistant itself is boswas-cli's (``boswas_cli.assistant``, the one ``boswas ai chat`` runs in a terminal),
working through the Boswas Agent Connector (``boswas_cli.mcp``) with the access the person chose for AI agents.
This package is its window and nothing more: what the terminal assistant refuses, the window refuses, and the
person's access is shown here and changed in Settings.

A language model served on this computer by llama.cpp answers; nothing typed here and nothing the assistant
reads leaves the computer. A conversation is kept in memory and is gone when the window closes.

Modules without Qt
  engine   the engine found (or said to be missing), the line to the model's server on 127.0.0.1, the server
           found or started and stopped again, one conversation, and the words the window shows
Modules with widgets
  window   the window: the model's status, what the assistant may do, the conversation with a receipt for
           every tool call, and what the assistant was told
"""

APP_ID = "com.boswas.Assistant"
DISPLAY_NAME = "Boswas AI"
PROGRAM = "boswas-assistant"
VERSION = "1.0"
