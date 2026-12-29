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
tests/desktop/screens.py --list
```

| Scene | What it shows |
|-------|---------------|
| `desktop` | The desktop of a new account: the background, the Trash, the taskbar with its pins |
| `start` | Start, opened with the Super key: the pins of a new account, Boswas Docs among them |
| `start-search` | Start's search finding Boswas Docs by a word of its keywords |
| `docs-home`, `docs-article`, `docs-search` | Boswas Docs: the first page, a chapter with its sections, a search over the guide |
| `terminal-panes` | Terminal: one tab split into three panes, each with its own shell |
| `text-editor` | Text Editor with syntax highlighting on a Python file |
| `files` | Files in the home folder |
| `settings-home` | Settings: the Home page |
| `settings-installed-app` | Settings opened as Start's Uninstall opens it: one application's row marked, nothing removed |
| `notifications` | The notification centre holding three notifications, and the calendar |
| `quick-settings` | Quick settings, on a second desktop that runs the shell's **simulated** system services (`BOSWAS_SHELL_FAKE_SERVICES`): the file's name says so, and it is not a device's state |

## What a picture taken here is evidence of

That the compositor, the shell and the applications of the tree start
together, draw, take the keys the scene sends and lay themselves out as
the picture shows, at the size and in the colour scheme asked for.

It is **not** evidence of a device: no graphics chip draws (so no live
blur and no frame timing), no system service answers (NetworkManager,
BlueZ, PipeWire, UPower, logind, polkit), the applications run from the
source tree through small wrappers and not from their installed paths (so
F1 and the guide's links, which start programs by their installed paths,
open nothing here), and no pointer, touch screen or real keyboard is
involved. The pictures are not compared with reference pictures: fonts and
the wallpaper's grain differ from machine to machine, and the layout is
what `boswas_fluent.layoutcheck` checks in the unit tests.

`screens.py` writes only to a temporary folder (in `/dev/shm` where that
is a tmpfs) and to the folder it is given, and ends every process it
started.
