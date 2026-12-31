id: terminal
title: Terminal
group: Applications
icon: utilities-terminal
summary: The command line, with tabs, panes, profiles and search in what scrolled by.
keywords: command line, shell, bash, console, tabs, split, panes, profile, scrollback, copy paste, sudo, prompt
apps: com.boswas.Terminal
---
Terminal is the command line. Open it with `Ctrl+Alt+T` or from Start. It starts bash with your own settings and
shows a short summary of the system: version, kernel, whether this is a live session, and the state of AppArmor
and the device agent. `touch ~/.config/boswas/no-welcome` turns the summary off.

## Tabs and profiles

- `Ctrl+Shift+T` opens a tab in the directory of the current one; `Ctrl+Shift+W` closes it (with several
  panes: the pane you are in).
- `Ctrl+Tab` and `Ctrl+Shift+Tab` go to the next and previous tab; `Alt+1` to `Alt+8` go to a tab by its place.
- A **profile** holds a colour scheme, a font and what is started. `Ctrl+Shift+Space` opens the menu of
  profiles; `Ctrl+Shift+1` to `9` open a tab with that profile. The colour scheme "Boswas" follows the desktop:
  it is Boswas Onyx in the dark mode and Boswas Light in the light one. The prompt shows your name and the
  computer's in lilac.

## Panes

A tab can hold several terminals side by side.

- `Alt+Shift+Plus` puts a new pane to the right of the one you are in; `Alt+Shift+Minus` puts one below it. Each
  pane has its own shell, with the profile, the folder and the text size of the pane it came from.
- The pane the keyboard goes to has a frame around it. Click another pane, or press `Alt` with an arrow key, to
  go there.
- Drag the line between two panes, or press `Alt+Shift` with an arrow key, to resize them.
- `Ctrl+Shift+W` closes the pane you are in, and the tab with its last pane. A pane also closes when its shell
  exits.

## Copying, pasting and searching

- Select text with the mouse. `Ctrl+Shift+C` copies and `Ctrl+Shift+V` pastes. With text selected, `Ctrl+C`
  copies it too; without a selection `Ctrl+C` reaches the program, as usual.
- Before Terminal pastes several lines, or a lot of text at once, it asks first, because a shell runs every
  pasted line as a command. Both questions can be turned off in Terminal's settings.
- `Ctrl+Shift+F` searches in what has scrolled by.
- `Shift+PageUp` and `Shift+PageDown` scroll a page.
- Hold `Ctrl` and click a link to open it.
- `Ctrl+=`, `Ctrl+-` and `Ctrl+0` make the text larger, smaller and normal.

## Administrator commands

Commands that change the system need `sudo` and your password. Settings and the Boswas Store ask for the
password in a dialog instead; you rarely need the terminal for everyday work.

## Useful commands

| Command | What it shows or does |
|---|---|
| `boswas status` | The security state of the device: firewall, encryption, updates |
| `boswas diagnostics` | A report for whoever helps you with a problem, shown before it is saved |
| `boswas-docs --print files` | A chapter of this guide as text; `boswas-docs --list` lists the chapters |
| `man boswas-files` | The manual page of a Boswas application |
| `boswas agents` | What AI agents may do on this device. See [AI agents](topic:ai-agents) |

## Keys

| Keys | What they do |
|---|---|
| `Ctrl+Shift+N` | New window |
| `Ctrl+Shift+D` | Duplicate the tab |
| `Ctrl+Shift+A` | Select all |
| `Shift+Insert`, middle mouse button | Paste; paste the selection |
| `Ctrl+Shift+Home`, `Ctrl+Shift+End` | Scroll to the top, to the bottom |
| `F11` | Full screen |
| `Ctrl+,` | Settings of Terminal |
