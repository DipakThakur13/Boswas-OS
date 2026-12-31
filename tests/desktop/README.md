# Pictures of the desktop without a display

`screens.py` starts the real desktop of this checkout on the compositor's
headless back end and takes pictures of it: `boswas-compositor --backend
headless` (drawing with pixman, as in a virtual machine), `boswas-shell`
started by it, a session bus of its own, and the Boswas applications from
the source tree, driven by keys injected through the compositor's control
socket (ADR-0102).

```sh
cargo build --locked -p boswas-compositor -p boswas-shell    # in packages/boswas-desktop
tests/desktop/screens.py OUT                                 # as an ordinary user, not as root
tests/desktop/screens.py OUT --scheme light --scenes start,docs-home
tests/desktop/screens.py OUT --config more.toml --scenes desktop   # more settings for the compositor
tests/desktop/screens.py --list
```

`--config FILE` adds the tables of a TOML file to the compositor's
configuration of every scene, for example `[taskbar]` with `auto_hide =
true` or `[start]` with `layout = "more_pins"` (not the tables `screens.py`
writes itself: the shell and lock commands, the policy, the keyboard and
the colour scheme). A scene that needs settings of its own has them in
`SCENE_CONFIG` and runs on a desktop of its own, as the scene with the
simulated services does.

| Scene | What it shows |
|-------|---------------|
| `desktop` | The desktop of a new account: the background, the Trash, the taskbar with its pins |
| `start` | Start, opened with the Super key: the pins of a new account, Boswas Docs among them |
| `start-search` | Start's search finding Boswas Docs by a word of its keywords |
| `start-recent-files` | Start with recently opened files under Recommended: the scene writes six files and a list of recently used files (`~/.local/share/recently-used.xbel`, as GTK writes it) into its temporary home, and removes them after the picture |
| `docs-home`, `docs-article`, `docs-search` | Boswas Docs: the first page, a chapter with its sections, a search over the guide |
| `terminal-panes` | Terminal: one tab split into three panes, each with its own shell |
| `text-editor` | Text Editor with syntax highlighting on a Python file |
| `files` | Files in the home folder |
| `settings-home` | Settings: the Home page |
| `settings-installed-app` | Settings opened as Start's Uninstall opens it: one application's row marked, nothing removed |
| `settings-proxy` | Settings > Network & internet > Proxy: the person's own proxy, off as it starts |
| `settings-updates` | Settings > Boswas Update with the card that pauses updates; nothing answers for the package system in the scene, and the page says so |
| `settings-input-methods` | Settings > Bluetooth & devices > Keyboard at "Input methods", with the input method named as the image names it: the switch, off as shipped, the person's list and the key that switches. Where fcitx5 is not installed the page says that the device has no input method |
| `settings-colours`, `settings-taskbar` | Settings > Personalization > Colours (Onyx or Light, the accent colour, transparency) and > Taskbar (what it shows, where it is, whether it hides) |
| `settings-ai-agents` | Settings > Privacy & security > AI agents. Settings asks the installed `/usr/bin/boswas` what agents may do; a checkout has none there, and the page says that the connector is not installed |
| `store` | Boswas Store: Discover. Its card of the AI agents asks the installed `boswas` too, and says that the connector is not available |
| `terminal-agents` | Terminal: `boswas agents read` (the person's own choice, kept in the scene's temporary home), then the tools the Agent Connector lists at that level, asked for as an agent asks (`boswas mcp`, the names picked out with `jq`). A machine without the device's policy (`/etc/boswas/agents.conf`) is told so in the answer. Skipped where `jq` is not installed |
| `terminal-build` | Terminal in the checkout: the first sixteen lines of `./build.sh --help` |
| `window-frames` | Window frames: Text Editor behind and not active, Terminal in front and active, both made small and moved with Super and the pointer's buttons, the pointer on Terminal's close button. The two are within 900 by 420 pixels from 200, 120 |
| `lock` | The lock screen as it comes up: the clock and the date over the background. A desktop of its own, left locked; nothing is typed |
| `sign-in` | The login screen: a desktop of its own whose shell runs as `boswas-shell --greeter`, as greetd starts the two on a device, woken by a click to the sign-in view. It lists the people of the machine it runs on (`/etc/passwd`); no greetd answers, so nobody can sign in, and nothing is typed |
| `lock-keyboard` | The lock screen with its on-screen keyboard (ADR-0104): the session locked with the tree's lock screen, woken by a click, the keyboard shown by its button, four keys of a password typed with the pointer. The scene has a desktop of its own, which it leaves locked; nothing is unlocked |
| `assistant` | Boswas AI's window where no model is installed (the scene's home folder is empty): the steps to set it up, each with Run, the access off, and nothing started |
| `notifications` | The notification centre holding three notifications, and the calendar |
| `on-screen-keyboard`, `on-screen-keyboard-top` | A desktop of its own with the on-screen keyboard turned on as Settings does it (`[accessibility] on_screen_keyboard = true`), and a maximised Text Editor. With the taskbar at the bottom, "Hello from the screen" is typed on the keyboard with the pointer (Shift clicked once for the capital), then Shift is clicked again and waits for the next key: the window ends above the taskbar, which stands on the keyboard. With the taskbar at the top, the keyboard is at the bottom edge and `Fn`, clicked twice, shows the function keys |
| `input-method`, `input-method-candidates` | A desktop of its own with the input method as the image starts it (`[input_method] command` of the shipped configuration), turned on the way Settings does it: the person's list in `~/.config/fcitx5/profile`, then `[input_method] enabled = true` in their own settings file and a reload. "namaste duniya" typed into Text Editor arrives as Hindi (m17n's table `itrans`) with m17n's icon for the method on the taskbar; "nam" with m17n's Vietnamese Han table shows the candidate window under the text cursor. Skipped (the output says so) where fcitx5 with m17n's tables is not installed |
| `taskbar-top`, `taskbar-top-start`, `taskbar-top-window`, `taskbar-top-task-view`, `taskbar-top-notifications`, `taskbar-top-menu` | A desktop of its own with the taskbar at the top edge (`[taskbar] position = "top"`): the icons under it, Start opened under it, a maximised window (Files) in the room below it, Task View with its windows under the taskbar and the desktops at the bottom, the notification centre hanging under the clock, and Start's quick-link menu (Super+X) opening downwards |
| `quick-settings` | Quick settings, on a second desktop that runs the shell's **simulated** system services (`BOSWAS_SHELL_FAKE_SERVICES`): the file's name says so, and it is not a device's state |

## What a picture taken here is evidence of

That the compositor, the shell and the applications of the tree start
together, draw, take the keys the scene sends and lay themselves out as
the picture shows, at the size and in the colour scheme asked for.

It is **not** evidence of a device: no graphics chip draws (so no live
blur and no frame timing), no system service answers (NetworkManager,
BlueZ, PipeWire, UPower, logind, polkit, greetd), the applications and the
`boswas` command run from the source tree through small wrappers and not
from their installed paths (so F1 and the guide's links, which start
programs by their installed paths, open nothing here, and Settings and
Boswas Store, which ask `/usr/bin/boswas` about AI agents, say that it is
not there), the device's files in `/etc/boswas` are not there unless the
machine has them, and no pointer, touch screen or real keyboard is
involved. The person in a picture is the account that ran `screens.py`,
and the login screen lists the accounts of that machine. The pictures are not compared with reference pictures: fonts and
the wallpaper's grain differ from machine to machine, and the layout is
what `boswas_fluent.layoutcheck` checks in the unit tests.

A scene's home folder is new and empty but for `.hushlogin`, which keeps
Ubuntu's bash from printing its hint about `sudo` into every new terminal.

`screens.py` writes only to a temporary folder (in `/dev/shm` where that
is a tmpfs) and to the folder it is given, and ends every process it
started.
