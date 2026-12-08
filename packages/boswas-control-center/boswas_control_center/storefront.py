"""Boswas Store: its collections, the AI agents it installs, and where it keeps downloads (no Qt, no I/O but paths).

Boswas Store is an application of its own (`boswas-store`, desktop entry com.boswas.SoftwareCenter, which keeps the
Software Center's id so that pins carry over). It reuses Control Center's software pages (Linux packages, Flatpak,
AppImage, a file; Android) and adds:

* Discover: collections for the people Boswas OS is made for (developers, AI agents, students, security work,
  everyday and creative use). A Debian package is installed from Debian's signed repositories through boswas-sysops
  (apt-install, the administrator's password); every name here is checked against Debian 13 by the tests.
* AI agents: their makers' own installers, run in Boswas Terminal as the user (never as root), so the person sees
  every line; then the agent is connected to Boswas OS with `boswas mcp` (ADR-0078) if the person wants.
* The web: a browser inside the Store (Qt WebEngine) whose downloads go to ~/Downloads/Boswas Store and are installed
  with the tool that matches their content (filetypes.detect: Debian package, Windows program, Android app,
  AppImage), exactly as "Install a file" does: a .deb only after a warning that its origin is not verified.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

DEBIAN, AGENT = "debian", "agent"
DOWNLOADS = ("Downloads", "Boswas Store")            # below the home folder
SEARCH_HOME = "https://duckduckgo.com/"
SEARCH_URL = "https://duckduckgo.com/?q="
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,99}$")


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    description: str
    kind: str                       # DEBIAN or AGENT
    package: str = ""               # DEBIAN: the Debian package
    command: tuple[str, ...] = ()   # AGENT: the installer, as the user, in Boswas Terminal
    connect: tuple[str, ...] = ()   # AGENT: the command that connects it to Boswas OS (boswas mcp), if it has one
    connect_note: str = ""          # AGENT: how to connect it by hand otherwise
    icons: tuple[str, ...] = ()


@dataclass(frozen=True)
class Collection:
    key: str
    title: str
    description: str
    icons: tuple[str, ...]
    items: tuple[Item, ...]


def _deb(package: str, name: str, description: str, *icons: str) -> Item:
    return Item(package, name, description, DEBIAN, package=package, icons=icons or (package,))


def _agent(key: str, name: str, description: str, command: str, *, connect: str = "", note: str = "",
           icons: tuple[str, ...] = ()) -> Item:
    return Item(key, name, description, AGENT, command=("bash", "-lc", command), connect=tuple(connect.split()),
                connect_note=note, icons=icons or ("utilities-terminal",))


# The npm agents are installed into ~/.local (on PATH in Boswas Terminal), never system-wide.
_NPM = "npm install --global --prefix \"$HOME/.local\" {package}"

COLLECTIONS: tuple[Collection, ...] = (
    Collection("ai", "AI agents", "Coding agents that work in Boswas Terminal and, if you allow it, with the device "
               "itself through the Boswas Agent Connector (off until you turn it on in Settings or with `boswas "
               "agents`).", ("boswas-ai", "utilities-terminal"), (
        _agent("claude-code", "Claude Code", "Anthropic's coding agent. Installed with Anthropic's own installer "
               "into your home folder.", "curl -fsSL https://claude.ai/install.sh | bash",
               connect="claude mcp add boswas -- boswas mcp"),
        _agent("gemini-cli", "Gemini CLI", "Google's coding agent (Node.js, from npm, into ~/.local; install "
               "Node.js and npm from For developers first).", _NPM.format(package="@google/gemini-cli"),
               note='In ~/.gemini/settings.json: "mcpServers": {"boswas": {"command": "boswas", "args": ["mcp"]}}'),
        _agent("codex", "Codex CLI", "OpenAI's coding agent (Node.js, from npm, into ~/.local; install Node.js and "
               "npm from For developers first).", _NPM.format(package="@openai/codex"),
               note='In ~/.codex/config.toml: [mcp_servers.boswas] command = "boswas", args = ["mcp"]'),
    )),
    Collection("developer", "For developers", "Everything for serious coding: version control, compilers, "
               "containers and the editor's companions.", ("applications-development", "utilities-terminal"), (
        _deb("git", "Git", "Version control", "git"),
        _deb("build-essential", "Build tools", "GCC, make and the C library headers", "applications-development"),
        _deb("python3-venv", "Python environments", "venv for Python 3 projects", "python3"),
        _deb("pipx", "pipx", "Python applications in their own environments", "python3"),
        _deb("nodejs", "Node.js", "JavaScript runtime", "nodejs"),
        _deb("npm", "npm", "Node.js package manager (needed by some AI agents)", "nodejs"),
        _deb("golang-go", "Go", "The Go compiler and tools", "applications-development"),
        _deb("rustc", "Rust compiler", "rustc, with cargo below", "applications-development"),
        _deb("cargo", "Cargo", "Rust's package manager and build tool", "applications-development"),
        _deb("default-jdk", "Java (OpenJDK)", "The Java development kit", "applications-development"),
        _deb("podman", "Podman", "Containers without a daemon, as you", "applications-system"),
        _deb("neovim", "Neovim", "The extensible text editor", "nvim"),
        _deb("geany", "Geany", "A light integrated development environment", "geany"),
        _deb("meld", "Meld", "Compare files and folders", "meld"),
        _deb("gh", "GitHub CLI", "GitHub from the terminal", "utilities-terminal"),
        _deb("shellcheck", "ShellCheck", "Finds bugs in shell scripts", "utilities-terminal"),
        _deb("jq", "jq", "Query and reshape JSON", "utilities-terminal"),
        _deb("ripgrep", "ripgrep", "Search code fast", "utilities-terminal"),
        _deb("fzf", "fzf", "Fuzzy finder for the terminal", "utilities-terminal"),
        _deb("tmux", "tmux", "Terminal multiplexer", "utilities-terminal"),
        _deb("sqlitebrowser", "DB Browser for SQLite", "Open and edit SQLite databases", "sqlitebrowser"),
    )),
    Collection("security", "Security and forensics", "Tools for security professionals and students. Use them only "
               "on systems you own or are allowed to test.", ("security-high", "network-wired"), (
        _deb("nmap", "Nmap", "Network discovery and port scanning", "nmap"),
        _deb("wireshark", "Wireshark", "Network protocol analyser", "org.wireshark.Wireshark"),
        _deb("tcpdump", "tcpdump", "Capture packets in the terminal", "utilities-terminal"),
        _deb("masscan", "masscan", "Fast port scanner", "utilities-terminal"),
        _deb("john", "John the Ripper", "Password strength auditing", "utilities-terminal"),
        _deb("hashcat", "hashcat", "Password recovery with the GPU", "utilities-terminal"),
        _deb("hydra", "THC Hydra", "Login auditing for network services", "utilities-terminal"),
        _deb("sqlmap", "sqlmap", "Finds SQL injection", "utilities-terminal"),
        _deb("gobuster", "Gobuster", "Discovers web paths and DNS names", "utilities-terminal"),
        _deb("ffuf", "ffuf", "Fast web fuzzer", "utilities-terminal"),
        _deb("whatweb", "WhatWeb", "Identifies web technologies", "utilities-terminal"),
        _deb("testssl.sh", "testssl.sh", "Checks TLS configurations", "utilities-terminal"),
        _deb("aircrack-ng", "Aircrack-ng", "Wi-Fi security auditing", "network-wireless"),
        _deb("binwalk", "Binwalk", "Firmware analysis", "utilities-terminal"),
        _deb("gdb", "GDB", "The GNU debugger", "utilities-terminal"),
        _deb("yara", "YARA", "Pattern matching for malware research", "utilities-terminal"),
        _deb("lynis", "Lynis", "Security audit of this system", "security-high"),
        _deb("rkhunter", "rkhunter", "Rootkit scanner", "security-high"),
        _deb("socat", "socat", "Relay data between sockets", "utilities-terminal"),
    )),
    Collection("students", "For students", "Maths, science, writing and research.", ("applications-education",), (
        _deb("geogebra", "GeoGebra", "Geometry, algebra and graphs", "geogebra"),
        _deb("octave", "GNU Octave", "Numerical computing, MATLAB-compatible", "octave"),
        _deb("maxima", "Maxima", "Computer algebra", "applications-science"),
        _deb("jupyter-notebook", "Jupyter Notebook", "Code, notes and plots in the browser", "jupyter"),
        _deb("r-base", "R", "Statistics", "applications-science"),
        _deb("stellarium", "Stellarium", "A planetarium", "stellarium"),
        _deb("kalzium", "Kalzium", "The periodic table and chemistry tools", "kalzium"),
        _deb("marble", "Marble", "A virtual globe and atlas", "marble"),
        _deb("texstudio", "TeXstudio", "Write LaTeX documents", "texstudio"),
        _deb("kig", "Kig", "Interactive geometry", "kig"),
        _deb("gnucash", "GnuCash", "Personal and small-business accounts", "gnucash"),
    )),
    Collection("everyday", "Everyday and creative", "Media, photos, video, music and passwords.",
               ("applications-multimedia",), (
        _deb("vlc", "VLC", "Plays nearly every video and audio file", "vlc"),
        _deb("gimp", "GIMP", "Photo editing", "gimp"),
        _deb("inkscape", "Inkscape", "Vector drawing", "org.inkscape.Inkscape"),
        _deb("krita", "Krita", "Digital painting", "krita"),
        _deb("audacity", "Audacity", "Record and edit audio", "audacity"),
        _deb("obs-studio", "OBS Studio", "Record and stream your screen", "com.obsproject.Studio"),
        _deb("kdenlive", "Kdenlive", "Video editing", "kdenlive"),
        _deb("darktable", "darktable", "Photo workflow for raw files", "darktable"),
        _deb("blender", "Blender", "3D creation", "blender"),
        _deb("keepassxc", "KeePassXC", "Password manager that keeps your passwords on this device", "keepassxc"),
        _deb("qbittorrent", "qBittorrent", "BitTorrent client", "qbittorrent"),
    )),
)

BY_KEY = {collection.key: collection for collection in COLLECTIONS}
ITEMS = {item.id: item for collection in COLLECTIONS for item in collection.items}


def downloads_dir(environ) -> str:
    """Where the Store's browser saves what it downloads."""
    home = environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, *DOWNLOADS)


def search_url(query: str) -> str:
    """DuckDuckGo's results for ``query`` (the Store's browser starts at DuckDuckGo)."""
    from urllib.parse import quote_plus
    text = " ".join(str(query).split())[:400]
    return SEARCH_URL + quote_plus(text) if text else SEARCH_HOME


def terminal_words(item: Item) -> list[str]:
    """What Boswas Terminal runs for an agent (after the program): its maker's installer as the user, in plain view,
    then a pause so the person can read the result."""
    if item.kind != AGENT or not item.command:
        raise ValueError("not an AI agent")
    return _visible(f"installing {item.name} with its maker's installer", item.command[-1])


def connect_words(item: Item) -> list[str]:
    """What Boswas Terminal runs to connect an agent to Boswas OS (`boswas mcp`), in plain view."""
    if item.kind != AGENT or not item.connect:
        raise ValueError("this agent is connected by hand")
    return _visible(f"connecting {item.name} to Boswas OS", " ".join(item.connect))


def _visible(what: str, script: str) -> list[str]:
    import shlex
    shown = (f"echo {shlex.quote('Boswas Store: ' + what + ':')}; echo {shlex.quote('  ' + script)}; echo; "
             f"{script}; status=$?; echo; "
             "if [ $status -eq 0 ]; then echo 'Done.'; else echo \"It ended with status $status.\"; fi; "
             "read -r -p 'Press Enter to close this window. ' _")
    return ["--", "bash", "-lc", shown]


def safe_download_name(name: str) -> str:
    """A file name for a download: its base name only, without control characters or leading dots."""
    base = os.path.basename(str(name).replace("\\", "/")).strip()
    base = "".join(ch for ch in base if ch.isprintable() and ch not in "/\0")
    base = base.lstrip(".") or "download"
    return base[:200]
