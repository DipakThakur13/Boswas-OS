# boswas_fluent

The PySide6 (Qt 6 Widgets) toolkit of Boswas OS applications. It makes a
Qt application look and behave like the rest of the Boswas desktop: Fluent
layout, geometry and motion, with the colours, radii, type and durations of
[`../tokens.json`](../tokens.json) (Platinum Lilac, ADR-0106), the Boswas icons and Inter, and
Boswas glass: windows show the desktop background, blurred and tinted, under
translucent panes, cards, menus and dialogs ([Glass](#glass-glass)).

```python
import boswas_fluent as fluent
```

| Path | What it is |
|------|------------|
| `boswas_fluent/` | The library. Installed by `boswas-branding` as `/usr/lib/boswas/python/boswas_fluent`, the module directory every Boswas program puts on `sys.path` |
| `tests/` | Its tests: `cd desktop/ui/qt && python3 -B -m unittest discover -s tests` |
| `python3 -m boswas_fluent.gallery` | Every widget and state; `--grab DIR` renders all pages in both schemes to PNG without a display |

From a checkout, put `desktop/ui/qt` on `PYTHONPATH` (or `sys.path`); the
library then reads `desktop/ui/tokens.json` and `desktop/icons` of the same
tree. Installed, it reads `/usr/share/boswas/ui/tokens.json`. The
environment variable `BOSWAS_UI_TOKENS` names another token file (tests).

Everything public is an attribute of the package and is imported when first
used. Names and signatures listed here are stable; additions are additive.

## A complete application

```python
"""boswas-notes: a small example."""
import sys

from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout, QWidget

import boswas_fluent as fluent

APP_ID = "com.boswas.Notes"          # the desktop file is com.boswas.Notes.desktop


class NotesWindow(fluent.FluentWindow):
    def __init__(self, arguments: list[str]) -> None:
        super().__init__(APP_ID, "Notes", navigation={"search": True})
        self.worker = fluent.Worker(self)
        nav = self.navigation
        nav.add_page("notes", "Notes", self.notes_page(), icon="accessories-text-editor")
        nav.add_page("settings", "Settings", icon="preferences-system", factory=self.settings_page, footer=True)
        self.status = nav.add_banner(fluent.InfoBar("info"))
        self.status.hide()
        self.add_shortcut("find", nav.focus_search)
        self.add_shortcut("quit", self.close)

    def notes_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 0, 32, 32)
        self.commands = fluent.CommandBar()
        self.save_action = self.commands.add_command("Save", "document-open", self.save, shortcut="Ctrl+S")
        self.editor = QPlainTextEdit()
        layout.addWidget(self.commands)
        layout.addWidget(self.editor, 1)
        return page

    def settings_page(self) -> QWidget:                 # built the first time it is shown
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 0, 32, 32)
        self.wrap = fluent.ToggleSwitch(checked=True)
        layout.addWidget(fluent.SettingsCard("Wrap lines", "Break long lines at the window edge",
                                             "preferences-desktop-font", self.wrap))
        layout.addStretch(1)
        return page

    def save(self) -> None:
        path = fluent.data_dir(APP_ID) / "notes.txt"
        self.worker.submit(path.write_text, self.editor.toPlainText(),
                           on_done=lambda _count: self.status.show_message("success", "Saved."),
                           on_error=lambda exc: self.status.show_message("error", f"Not saved: {exc}"))

    def closeEvent(self, event) -> None:
        self.worker.shutdown()
        super().closeEvent(event)


if __name__ == "__main__":
    sys.exit(fluent.run(APP_ID, NotesWindow, display_name="Notes"))
```

`fluent.run` creates the QApplication with the desktop file name, lets only
one instance run, applies the theme, handles Ctrl+C and returns the exit
code. A later start of the program raises the window that was active last
and calls its `handle_arguments(list[str])`, if it has that method. Connect
long-lived signals such as `fluent.manager().changed` to methods of your
widgets, not to lambdas: Qt drops a connection to a method when the widget
is destroyed.

**New window.** `--new-window` (`fluent.NEW_WINDOW`) on the command line asks
for another window; it is what the desktop entry's `[Desktop Action
NewWindow]` runs (`Exec=boswas-notes --new-window`) and what the shell runs
for "New window". An application that can show several windows passes
`multiple_windows=True` to `run`: a later start with `--new-window` then
builds one more window with `window_factory(arguments)` in the running
instance (the window is deleted when it is closed, so keep shared state such
as a recent-files list outside the window). Without it the option is taken
out of the arguments and the window comes forward: an application with one
window (Clock, Task Manager, Media Player) needs no code for it, and gets no
`NewWindow` action. `window_factory` and `handle_arguments` never see the
option; `fluent.split_new_window(arguments)` takes it out for programs that
manage their windows themselves (Files, Text Editor, Terminal).

## Rules for application authors

1. **No colour, radius, font size or duration of your own.** Take them from
   the theme: `fluent.theme().color("accent")`, `fluent.qcolor("fill-control")`,
   `fluent.font("subtitle")`, `fluent.duration("fast")`. The accent is a
   **fill**: what is drawn on it is `on-accent`. A line, a mark or a text in
   the accent's hue is `accent-text`; a selected row lies on `accent-soft`
   ([The accent](#the-accent)). No `setStyleSheet`
   on widgets: standard widgets are styled by the application style sheet,
   and a widget that needs another look paints itself with `fluent.paint`.
   The tests of the library fail if one of its modules contains a colour
   value; do the same check in your application.
2. **Standard widgets first.** `QPushButton`, `QLineEdit`, `QComboBox`,
   `QCheckBox`, `QListView`, `QTabWidget`, `QMenu`, ... already look right.
   Variants are dynamic properties: `fluent.Button(text, accent=True)` (one
   primary action per page or dialog), `subtle=True`; a `QProgressBar` takes
   the property `status` = `paused` or `error`; a framed item view
   (the Qt default) is drawn as a card, `setFrameShape(QFrame.NoFrame)` makes
   it transparent.
3. **Text from outside is plain text.** `fluent.Label`, `InfoBar`,
   `ContentDialog` and every row widget use `Qt.PlainText`. Keep it so.
   **Every tool tip is plain text too**, whoever set it (`setToolTip`, an
   item's `ToolTipRole`, `QToolTip.showText`): a file's name, a command
   line or a title a program chose cannot make itself a heading or name a
   picture to load. So write no markup into a tool tip and escape nothing
   for it: it would be shown as written. Lines are separated by `\n`.
4. **Nothing blocks the GUI thread.** Disk, network, D-Bus, subprocesses:
   `Worker.submit` / `fluent.run_in_thread`, results arrive in callbacks on
   the GUI thread.
5. **Every control has a name and works from the keyboard.** Icon-only
   buttons take a tool tip (it is the accessible name); a control inside a
   `SettingsCard` is named after the card's title unless you name it. The
   toolkit draws the focus ring; do not draw your own.
6. **Programs never run as root** (`fluent.run` refuses), start other
   programs only with argument lists, and open files and addresses with
   `fluent.open_path` / `fluent.open_url`.
7. **Honour reduced motion**: animate with `fluent.Animation` (see
   [Motion](#motion-animation)), never with `QVariantAnimation` or
   `QPropertyAnimation`: its steps follow the screen's refresh rate, and it
   goes straight to the end when the desktop asks for reduced motion. Take
   its length from `fluent.duration(...)` (0 with reduced motion) and its
   curve from `fluent.easing(...)`.
8. **Text grows, the rest does not.** Accessibility > Text size makes the
   type ramp up to 225 % larger: take sizes from `fluent.font(...)` and lay
   rows out with layouts, not fixed pixel heights, so that larger text has
   room. Where a height or a width has to be fixed and holds text, take it
   from `fluent.grown(px)` (a height: grows by what a line of text grows)
   or `fluent.scaled(px)` (a width: in proportion to the text size); both
   are `px` at 100 %. One line that may not fit is `fluent.Label(text,
   elide=True)`: it is cut with an ellipsis and says the whole text in its
   tool tip. Check the window with `layoutcheck` ([Testing](#testing)).
   The text size can change while your window is open. The toolkit's
   widgets, the application's font and the style sheet follow by
   themselves; a size or a font that **you** took from the theme and kept
   is for the text size it was taken at, so take it again when it changes
   ([A change of the text size under open windows](#a-change-of-the-text-size-under-open-windows)).
9. **F1 is help.** `FluentWindow` opens Boswas Docs, the guide to the
   system, at the chapter about the application (`help_topic()`, by
   default the application's ID; a chapter's `apps:` line in
   `packages/boswas-apps/boswas_apps/docs/guide/` names the applications
   it is the help of). A widget that needs F1 itself accepts the key and
   keeps it. A new application gets a chapter; the guide's tests fail
   without one.

### Adding a page

```python
nav.add_page("storage", "Storage", icon="drive-harddisk", factory=StoragePage,   # or a widget
             keywords=("disk", "space"), tooltip="Disks and free space")
```

A page is any `QWidget`. The NavigationView shows the page title above it;
give the page side margins of 32 px and put long content into a
`QScrollArea`. Rows of a settings page are `SettingsCard`s 4 px apart;
messages go to `nav.add_banner(fluent.InfoBar(...))`.

### Testing

```python
from boswas_fluent import testing

class WindowTest(testing.FluentTestCase):          # unittest; offscreen; private XDG directories; no session bus
    def test_save(self):
        window = self.show(NotesWindow([]), 1000, 700)
        testing.type_text(window.editor, "hello")
        testing.click(window.commands.button(window.save_action))
        self.assertTrue(window.worker.wait(5))
        self.assertEqual(window.status.severity(), "success")
        testing.grab(window, self.tmp / "window.png")       # look at it
```

`testing.app()`, `show`, `grab`, `click`, `hover` (moves the pointer onto
a widget through its window, so Qt itself sends Enter and hover events and
sets an item view's hover row), `tool_tip()` (the tool tip shown now, or
None: its `text()` is what a person reads), `key`, `type_text`,
`press_tab`, `process`,
`wait_until`, `set_scheme`, `set_glass(True/False/None)`. Tests draw without
glass, so that colours compare exactly, unless they call `set_glass(True)`
or run with `BOSWAS_FLUENT_TEST_GLASS=1`. Import `boswas_fluent.testing`
before anything creates a QApplication (it selects Qt's offscreen platform).
`ContentDialog.exec()` blocks: in a test answer it with
`QTimer.singleShot(20, dialog.primary_button.click)`, or route questions
through an attribute of your window that tests replace.

**Does the layout hold?** (ADR-0102) `boswas_fluent.layoutcheck` looks at a
shown window and returns what is wrong with it: text that does not fit its
widget (labels, buttons, tabs, headers, and text a widget paints itself),
siblings that overlap, controls outside the visible part of the window and
not in a scroll area, and a window whose minimum size is larger than 1024
by 720, the smallest screen the desktop promises. Mix `FitTests` into a
test case to get three tests, at 100, 150 and 200 % text, each in the
sizes, schemes and states you name:

```python
from boswas_fluent import layoutcheck

class FitTest(layoutcheck.FitTests, testing.FluentTestCase):
    fit_sizes = (layoutcheck.SMALLEST, (1100, 720))     # the smallest screen; the size the window starts at
    fit_known = {}                                      # {finding: (text sizes, why it is left)}

    def fit_window(self):
        return self.show(NotesWindow([]), 1100, 720)

    def fit_states(self, window):                       # optional
        return {key: lambda key=key: window.navigation.set_current(key) for key in ("notes", "settings")}
```

A finding that is not in `fit_known` fails the test, and so does an entry
of `fit_known` that is no longer found. Text that is cut on purpose is
accepted only where the whole text is offered: in a tool tip, or by a
widget with the dynamic property `fluentElides` (a list whose rows are
said whole beside it); a widget that lies over its siblings on purpose has
`fluentFloats`. `testing.set_text_scale(percent)` sets the text size
before a window is built, or changes it under an open one, as the desktop
does. Every Boswas application has such a test
(`tests/<app>/test_fit.py`). It runs on Qt's offscreen platform with the
fonts of the machine: it shows that the layout holds, not how a device
draws it.

**Does an open window follow the text size?** A window that holds at every
text size it is built at may still keep what it took from another one: a
person changes Accessibility > Text size while the window is open. List
`FollowTests` beside `FitTests` to get four more tests: from 100 to 150 %,
from 100 to 200 %, from 200 to 100 %, and one size after another (100, 150,
125, 175 %).

```python
class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, testing.FluentTestCase):
    ...                                                 # fit_window, fit_states, fit_settle as above

    def follow_person(self, window):                    # optional: what a person did in the window
        testing.type_text(window.editor, "half a sentence")
        return lambda: (window.editor.toPlainText(), window.navigation.current())

    follow_data = {'NotesWindow > QLabel "??:??:??"': "the time of day"}     # optional, see below
```

Each test builds the window with `fit_window` at the first text size, shows
every state once, changes the size the way the desktop does
(`layoutcheck.desktop_text_scale`: the desktop's configuration file is
written and the theme manager reads it; in a test case without directories
of its own, override `follow_change` with `testing.set_text_scale`), and
then compares the window, state by state, with a second one that
`fit_window` builds at the new size (the first stays open: `fit_window`
must not close it). The test fails with what differs, by widget:

```
[100 to 200 % 1024x720 settings] follow: NotesWindow > Toolbar #1: it is 998 x 40 px, built at 200 %: 998 x 57 px
[100 to 200 % 1024x720 settings] follow: NotesWindow > QLabel "Title": its font is 20 px, built at 200 %: 40 px
```

* **What is compared** (`layoutcheck.snapshot`): of every widget that is
  shown its place in its parent, its size and its font; of an item view the
  rectangles of its first rows and columns, with the font and the size hint
  its model gives them; of a scroll area how far it scrolls; of a header
  the sizes of its sections; of a widget that paints text itself, every
  text with the height of its font and where it was drawn; and what
  `layoutcheck.check` finds. A widget that only moved because one above it
  is the wrong size is said after that one.
* **What is not**: windows of their own and what none of the states shows
  (as for `FitTests`), colours and pictures, and the keyboard focus ring
  (there is one, in the window that has the keyboard).
* **Data.** What two windows do not show alike for another reason than the
  text size (the time of day, the free room of a disk, a width that depends
  on what the person did before) is named in `follow_data`, `{path: why}`
  with `*` and `?` for any text, and left out with everything inside it. A
  path that matches nothing any more fails the test. `follow_known` is for
  a difference that is left for now, as `fit_known`: `{"follow: path":
  (text sizes after the change, why)}`. Two windows of one test share what
  the application stores (recent files, saved column widths, a file both
  have open): give them the same, or the test finds that instead.
* **The person's state.** `follow_person(window)` is called for both
  windows before the change and returns a function; what it returns for
  the open window has to be the same after the change. A window that is
  built again to follow loses it, which is why no window does that.
* **Once more.** In the two tests between 100 and 200 % the application is
  then styled again, as at the next change of the scheme, and the windows
  are compared again: a font given to a shown widget with `setFont` in
  `fluent_text_size_changed()` is lost then (`fluent.set_font` keeps it).
  This comes after the first comparison because styling makes Qt measure
  every widget again, which puts right some of what the change left wrong.
* `follow_states` (default: `fit_states`) and `follow_sizes` (default: the
  first of `fit_sizes`) choose less or more; the four tests of an
  application should take a quarter of a minute at most. With
  `BOSWAS_LAYOUT_REPORT=file` every difference is appended to the file.
  `layoutcheck.follow(build, scales, ...)` is the function behind the
  tests, for a suite with windows of its own kind (Control Center's
  `tests/test_fit.py` goes through every page with it).

Every Boswas application has these tests too. `tests/test_follow.py` is
the check's own suite: each way a widget can keep an old size is found and
named there, and the gallery passes.

## Reference

### Theme: `tokens`, `appearance`, `theming`

| Name | What it does |
|------|--------------|
| `Theme(scheme="dark", tokens=None, *, accent=None, text_scale=100, contrast=None)` | The tokens through one scheme (with `contrast`, a theme of `CONTRAST_THEMES`: its system colours replace the roles, `system_colour(key)` gives them, and it brings its own scheme), with the desktop's accent colour (a hue of `ACCENTS`: `lilac`, the default, `green`, `iris`, `azure`, `sky`, `mint`, `sun`, `coral`, `orchid`, `slate`) and text size (100 to 225 percent of the type ramp). `color(name)` → `#RRGGBB` for a role (`accent`, `text-secondary`, ...), a derived colour (`layer`, `card`, `flyout`, `warning-tint`, `success-text`, `accent-fill-hover`, ...) or a palette reference (`green.500`); `rgba(name)` → (colour, opacity) for the layers `fill-control[-hover/-pressed]`, `fill-subtle-hover/-pressed`, `fill-disabled`, `stroke-control/-surface/-divider/-window`, `stroke-strong`, `text-disabled`, `accent-disabled`, `smoke` and the glass layers `glass-backdrop`, `glass-pane`, `glass-card`, `glass-flyout`, `glass-highlight[-hover]`, `glass-glow`, `glass-shadow`; `over(layer, base)`, `css(name)`, `radius(name)`, `spacing(steps)`, `type(name)` → `TypeStyle(size, line_height, weight)`, `families`, `duration(name)`, `curve(name)`, `elevation(name)`, `is_dark`; `has_glass`, `glass(key)` (a value of `material.glass` for the scheme), `glass_floor()` |
| `fluent.theme()` | The current `Theme` |
| `fluent.apply(app=None, *, scheme=None, watch=True)` | Style the application: Fusion as base, palette, generated style sheet, Inter at the body size, icon theme `Boswas-Prism` / `Boswas-Prism-Light` (fallback Breeze), focus ring, round popups; then follow the desktop. Returns the manager. `FluentWindow` and `run` call it for you |
| `fluent.manager()` | The `ThemeManager`: `scheme`, `theme`, `reduced_motion`, `always_show_scrollbars`, `glass`, `wallpaper`, `high_contrast`, `follows_desktop`, `applied`, `font_family()`, `set_scheme("dark"/"light"/None)`, `set_reduced_motion(bool/None)`, `set_glass(bool/None)`, `reload()`, signal `changed(Theme)` |
| `fluent.font(style="body")` | QFont of a ramp step: `caption` 12, `body` 14, `body-strong`, `body-large` 16, `subtitle` 20, `title` 28, `title-large` 40 |
| `fluent.grown(pixels, style="body")`, `fluent.scaled(pixels)` | A fixed height that holds a line of text, and a fixed width that holds text, at the desktop's text size: `pixels` at 100 % (ADR-0102). For the text size of now: a widget that keeps the value takes it again in `fluent_text_size_changed()` |
| `fluent.set_font(widget, font)` | `widget.setFont(font)` that lasts, for a widget that was shown before: under the style sheet Qt puts the font of the first show back whenever the application is styled again, so a font set later with `setFont` alone is gone at the next change of the scheme or the text size. `Label.set_style` uses it |
| `fluent.qcolor(name)` | QColor of a colour or layer (with its opacity) |
| `fluent.duration(name)`, `fluent.easing(name)` | `fast`, `normal` and `slow` in milliseconds, as the token file's `motion` gives them (0 with reduced motion); `decelerate`, `accelerate`, `standard` as QEasingCurve |
| `fluent.repolish(widget)` | After changing a dynamic property that the style sheet looks at |
| `read_appearance()`, `Appearance` | The desktop's look: `scheme`, `reduced_motion`, `accent`, `wallpaper` and `transparency` of `[appearance]`; `text_scale`, `always_show_scrollbars` and `contrast_theme` (as `contrast`, "" for none) of `[accessibility]`; `high_contrast`, true while the preset recorded in `~/.config/boswasrc` is a high-contrast one (`HIGH_CONTRAST_PRESETS`: Carbon) or a contrast theme is chosen |

The scheme comes from the `[appearance]` table the compositor reads:
`/usr/share/boswas/compositor/compositor.toml`, `/etc/boswas/compositor.toml`,
`~/.config/boswas/compositor.toml`, then `~/.config/boswas/appearance.toml`
(written by `boswas-preset`). The two user files are watched; a change
re-styles every open window. Dark (Onyx) is the default.

The same files give the rest of what Settings changes for every
application (`boswas-compositor(1)`):

* **Accent colour** (`[appearance] accent`, Personalization > Colours).
  The roles `accent`, `accent-hover`, `accent-text` and `focus` take the
  same shades of the chosen hue as the token file gives them of lilac (300
  and 400 for the fill; 700 on Light and 300 on Onyx for the ink and the
  ring). The pressed fill is computed, the same for every hue, lilac too:
  the hover fill moved 14 % towards `on-accent` (a family's shade 500 can
  be a deep colour, as green's is, and the accent stays a light fill). A
  colour that would leave text under 4.5:1 is moved just far enough (the
  hover and pressed fills of slate, the ink of sun on Light), and
  every colour derived from them (`accent-fill-*`, `accent-soft`, ...) is
  derived as before. `tests/test_contrast.py` checks every rule for every
  accent in both schemes.
* **Text size** (`[accessibility] text_scale`, Accessibility > Text size):
  every step of the type ramp, and with it `fluent.font(...)`, the
  application font and the style sheet's font sizes, is that much larger.
  Radii, spacing and icons stay. Open windows follow (below).
* **Always show scroll bars** (`[accessibility] always_show_scrollbars`,
  Accessibility > Visual effects): scroll bars are drawn at the width they
  take under the pointer instead of as thin lines.
* **Transparency effects** (`[appearance] transparency`, Personalization >
  Colours) and the **wallpaper** (`[appearance] wallpaper`): Boswas glass is
  on while transparency is on and no high-contrast preset is applied, and
  shows the wallpaper (the default background without one). See
  [Glass](#glass-glass).

Custom-painted widgets read `fluent.theme()` in `paintEvent`; they need no
code for a scheme change.

#### A change of the text size under open windows

The application's font and the style sheet change with the text size, so
every standard widget and every widget that asks `self.font()` follows.
What a widget took from the theme **once**, when it was built, it has to
take again: a font of the ramp given with `setFont(fluent.font(...))`, a
height from `fluent.grown(...)`, a width from `fluent.scaled(...)`, a size
measured from text (`resizeColumnsToContents()`, `sizeHint()` put into
`setFixedSize`). A widget says how by defining one method:

```python
class Toolbar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.fluent_text_size_changed()

    def fluent_text_size_changed(self) -> None:      # the theme manager calls this
        self.setFixedHeight(fluent.grown(40))
```

* The manager calls `fluent_text_size_changed()` of every widget that has
  it (`polish.follow_text_size`), once for each change of the text size
  and for no other change, **children before their parents**: a widget
  that measures its children finds them at the new size. The theme, the
  application's font and the style sheet are the new ones already;
  `manager().changed` is emitted afterwards.
* Nothing is connected for it: a widget that was destroyed is not there to
  be called, and a widget without the method costs one look into a table
  of classes (0.3 µs; in Control Center with every page built, 6,155
  widgets of which 1,960 follow, the calls take about 80 ms of a restyle
  that takes 6 to 7 s for its style sheet).
* The toolkit's widgets have it: `Label`, `Badge` and `InfoBadge` take the
  font of their step (unless the application gave them another font with
  `setFont`: that one is the application's to change); `ListItem`,
  `CommandBar`, `Pivot`, `SegmentedControl`, `BreadcrumbBar` and
  `NavigationView` take their heights, widths and fonts; an open
  `ContentDialog` and an open `Flyout` take their size. Tables are
  polished again: their rows and the columns nobody gave a width follow,
  up and down (a column or a row height that the program or the person
  set stays). A `QPlainTextEdit` counts the lines it shows again (Qt
  leaves its scroll bar as it was until the box is resized), and a
  `CommandBar` takes back from its "More" menu what fits again when the
  text gets smaller.
* What is yours is yours: a size you computed with `fluent.grown`,
  `fluent.scaled` or font metrics and kept, a column width, a font you
  built. Define the method on the widget that keeps it (a subclass of a
  toolkit widget calls `super().fluent_text_size_changed()` first), or
  connect `manager().changed` to a method of your window when one handler
  for the whole window is simpler; that signal comes for every change of
  the look. After the change your window should be what it is when it is
  started at that size: `tests/test_text_size.py` holds the gallery to
  that, widget by widget, and `layoutcheck.FollowTests` holds your window
  to it ([Testing](#testing)).
* A font you give a widget that was already shown: `fluent.set_font`
  (above), or the next restyle takes it away again. It also gives the font
  to the viewport of a text box, a list or a scroll area, which `setFont`
  does not reach once the box was shown.
* **No widget has been laid out again when its method is called**, shown or
  not: Qt does that when it gets to it, one widget after the other. A
  method that measures a layout (`layout().sizeHint()`, a child's
  `sizeHint()` that comes from a layout, the window's `minimumSizeHint()`)
  says `layout().activate()` first, for the widget it asks; a window that
  takes its least size from its content activates the layouts of its
  widgets, the inner ones first (Calculator's window does).
* **Widgets that are not shown** (the pages of a stack that are not the
  current one) are laid out by the toolkit when every widget was told,
  and a `QScrollArea` among them gives what it scrolls the height of the
  new size: Qt does neither for what is not shown, and a page that was
  opened again had the room of the old size. A widget that is not shown
  and places its children itself, without a layout, does that in its
  method.
* A height from `fluent.grown` on a **button under the style sheet**: the
  style sheet gives a button its least height again whenever the
  application is styled, so in the method set what the style sheet does
  not, `setMaximumHeight(fluent.grown(32))`, and keep `setFixedHeight`
  for the constructor (the command bar buttons of Files and Document
  Viewer do).
* A `QLabel` counts its least width into the size it asks for and keeps
  that until its text or its font changes: set a label's least width
  before anything measures it (in the method of the widget it is in, which
  is called before any layout is), not after.
* A `QComboBox` is measured by the choices it has when it is first shown,
  and again when its font changes: a box that a page fills later is the
  width of the empty one in a new window and the width of its longest
  choice after a change. Control Center's `ChoiceBox` keeps such a box to
  what it was first measured with.
* A column width or a splitter position is the person's once they moved it:
  keep it then, and give the others what a new window gives them.

### Glass: `glass`

Boswas glass is the material of the applications (`material.glass` in the
token file). A `FluentWindow` (and a `QDialog` that is a window of its own)
shows the desktop background as its **backdrop**, as Windows 11 shows Mica:
the wallpaper, or without one the default background the shell draws,
reduced, its colours saturated, blurred, covered with the scheme's tint and a
fine grain. Panes, cards, rows, menus, combo box lists, tool tips, flyouts
and dialogs lie on it as **translucent glass**: their tint at the token's
opacity, an inner glow below the top edge and a hairline whose top is a
white highlight and whose bottom a soft shadow. Hover and press are the grey
state layers of the scheme on the glass (lighter in the dark scheme), never
black. Popups and dialogs show their window's backdrop under a nearly opaque
tint (acrylic), so they stay readable over any content.

* **Legible on any picture.** The tint opacity of the token file is a
  minimum: it is raised until body text keeps 4.5:1 on the darkest and the
  brightest parts of the backdrop and on the glass and state layers there,
  and muted and coloured text on the glass, as on the opaque surfaces. The
  coloured text colours (`*-text`) are derived to keep 4.5:1 down to
  `glass_floor()` as well, so a calm picture keeps the token's tint.
* **Off** with `[appearance] transparency = false`, with a high-contrast
  preset, with a token file without `material.glass`, or with
  `manager().set_glass(False)`: every surface is its opaque tint, as before
  glass.
* **Cheap.** Nothing is blurred per frame. The wallpaper is decoded once on
  a worker thread (a window is opaque until it is ready); the blurred, tinted
  picture is made once per picture, scheme and accent (about 30 ms); a
  window's backdrop once, a little larger than the window, so that resizing
  does not make one per frame; while a window resized by hand outgrows it,
  the new one is made only once the size has stood still for
  `RESIZE_PAUSE` (0.15 s), and until then the kept one shows, centred, with
  its mean colour beyond it (ADR-0064); glass surfaces (and with glass off
  the opaque surfaces) are drawn once per size and state into a pixmap and
  copied. Each such pixmap keeps `paint.GLASS_PAD_BYTES` (32) bytes of
  transparent rows above and below and is drawn from the rows between, so
  that Qt's AVX2 blend, which reads a few pixels beyond each row, stays
  inside its buffer: QEMU's emulation without KVM faults there where a
  processor does not (ADR-0073).
* **Where a window is.** A Wayland client does not know its position, so a
  window shows the part of the picture that a window of its size centred on
  the screen covers. It does not move with the window or zoom when it is
  resized; windows behind it are not part of the picture.

| Name | What it does |
|------|--------------|
| `glass.enabled()` | Whether windows are drawn with glass now (`manager().glass`) |
| `paint.glass(painter, rect, kind="card", *, state="rest", radius=None, outline=True, fill=True)` | A glass surface: `card` (cards, rows), `pane` (navigation panes, side bars), `flyout` (draw the backdrop first for acrylic); `state` `hover` or `pressed`. With glass off the opaque surface it replaces (`card`: the card colour; `pane`: nothing) |
| `glass.paint_backdrop(painter, widget, rect=None)` | The part of the window's backdrop under `rect` of `widget` (a popup: of the window it belongs to); False while glass is off or the picture loads |
| `glass.window_backdrop(window)` | (pixmap, the window's top left corner in it), or None |
| `glass.tint_opacity(widget=None)` | The tint opacity the backdrop uses now (the token's or more) |
| `glass.backdrop()` | The cache of the process: `window(theme, wallpaper, size, dpr, screen, owner=0)` (`owner` tells windows apart for the pause in a resize), `soft(...)`, `wait(timeout)`, `clear()`, `renders`, `softs`, `deferred` (backdrops put off during a resize) |
| `FluentWindow(..., backdrop=True)` | `backdrop=False`: the window keeps the opaque Mica tint (content that covers it anyway) |

### Motion: `animation`

Qt's own animations (`QVariantAnimation`, `QPropertyAnimation`) step on
one application timer of 16 ms: 60 times a second, also on a monitor that
shows 144 or 240. PySide6 exposes nothing to change that, so the toolkit
and the Boswas applications animate with `fluent.Animation`, which steps
once per refresh of the screen its widget is on.

```python
animation = fluent.Animation(self)                  # parent: the widget that moves
animation.setStartValue(0.0)
animation.setEndValue(1.0)
animation.setDuration(fluent.duration("fast"))      # 0 with reduced motion
animation.setEasingCurve(fluent.easing("decelerate"))
animation.valueChanged.connect(self._set_position)
animation.finished.connect(self._arrived)
animation.start()
```

| Name | What it does |
|------|--------------|
| `fluent.Animation(parent=None, *, clock=None)` | The part of `QVariantAnimation` Boswas programs use, under its names: `setStartValue`, `setEndValue`, `setKeyValueAt(step, value)`, `setDuration(ms)`, `setEasingCurve`, `setLoopCount` (-1: until stopped), `setDirection`, `start()`, `stop()` (no `finished`), `state()` (`Animation.State.Running` or `Stopped`), `currentValue()`, `refresh_rate()`; signals `valueChanged(value)` and `finished()`. Values: `int`, `float`, `QPointF`, `QRectF`. The parent is the widget that moves, or an object under it: its screen sets the pace. `clock` (monotonic seconds) is for tests |
| `fluent.refresh_rate(widget)` | How many steps a second animations of `widget` take: the refresh rate of its screen (`QScreen.refreshRate()`), 60 when the screen reports no usable rate, 500 at most |

* **Paced to the screen:** a step per refresh, at a fixed pace on a
  precise timer. The rate is read again at every step, so an animation of
  a window moved to another monitor, or of a monitor whose mode changed,
  follows it.
* **Driven by the clock:** each value comes from the time since `start()`
  on a monotonic clock. A step that comes late (the application was busy)
  never slows the animation down; steps missed are skipped; the last value
  is the end value exactly.
* **Reduced motion:** `start()` goes straight to the end value and emits
  `finished` before it returns.
* Do not use Qt's animation classes, or a `QTimer` at a fixed 16 or 33 ms,
  for motion: `tests/test_animation.py` fails if a module of the toolkit
  does.

**Icons that grow, as in a dock** (`magnify`): in a list of applications
the row under the pointer shows its icon at 1.4 times its size and its
neighbours at 1.15, eased with `fluent.Animation` at the screen's refresh
rate; the row with the keyboard focus grows the same way when the pointer is
elsewhere; with reduced motion the icon takes its size at once. Rows reserve
the room (no text moves), only the rows whose size changes animate, and
icons are drawn from pixmaps kept per size.

| Name | What it does |
|------|--------------|
| `fluent.IconMagnifier(parent, *, grow=1.4, near=1.15)` | For rows of widgets (`SettingsCard`, `ListItem`, `SettingsExpander`): `set_rows(rows)` in their visual order (again when they change), `rows()` |
| `fluent.ViewMagnifier(view, *, grow=1.4, near=1.15, accept=None)` | For an item view: its delegate draws the icon of a row at `scale(index.row())`; `accept(index)` names the rows that have an icon |
| `fluent.Magnifier` | Their base: `scale(key)`, `target(key)`, `animating(key=None)`, `hovered()`, `focused()`, `set_hovered(key)`, `set_focused(key)`, `set_keys(keys)`, `reset()`; signal `scale_changed(key, scale, settled)` |

### Icons: `icons`

| Name | What it does |
|------|--------------|
| `fluent.icon(name, *fallbacks, color=None, symbolic=None)` | A freedesktop icon name from the Boswas pack, then the icon a program installed for itself in `hicolor` (so another program shows its own icon, not Breeze's drawing of it and not a glyph of the pack that has its name: ADR-0106; Qt's own loader would search `hicolor` last), then the pack's symbolic glyph of that name, then Qt's icon theme. `*-symbolic` icons are painted in the text colour of the current scheme (disabled: the disabled colour; `color="accent"`: a token colour) and follow a scheme change. `"go-next"` finds `go-next-symbolic` when neither the pack nor a program has a coloured icon of that name; `symbolic=True` prefers the symbolic one |
| `fluent.glyph_icon(glyph, color="text-secondary")` | The toolkit's own glyphs: `chevron-down/up/left/right`, `check`, `dash`, `close`, `more`, `restore`, `grip` |
| `fluent.pixmap(icon_or_name, size, *, color=None, enabled=True, ratio=1.0)` | A rendered pixmap (does not follow a scheme change: prefer `IconWidget`) |
| `fluent.icons.cached_pixmap(qicon, size, ratio=1.0, enabled=True)` | The same, kept (the last 256 renderings; emptied when the theme is applied again): for icons drawn at many sizes |
| `fluent.has_icon(name)`, `fluent.icon_path(name)`, `fluent.missing_icons()` | Whether and where; the names asked for and not found |
| `fluent.icons.engine_icon(engine)`, `fluent.icons.keep_for_qt(engine)` | For a `QIconEngine` written in Python (the toolkit's `SvgIconEngine`, an application's own): the QIcon it draws, instead of `QIcon(engine)`; and what its `clone()` returns, `return keep_for_qt(MyEngine(...))` |

**An icon engine written in Python belongs to Qt alone.** `QIcon(engine)`
makes the engine's Python object a child of that one QIcon object (PySide6
6.8), while Qt shares the engine among all copies of the icon. When the
garbage collector cleared a closed window that kept such an icon and came
to the engine first, the engine was deleted under the icon, and the
interpreter crashed in the collector, at the latest when it ended. An icon
kept in a table of the module for good (as the toolkit's cache keeps its
icons until the theme changes) hides this, and nothing else does:
`engine_icon(engine)` hands the engine over for good. A clone that
`QIconEngine.clone` returns still belongs to Python, which deletes it on
its way to Qt, before Qt has used it: `keep_for_qt`.

### Widgets

Constructor arguments after `*` are keyword-only. Every widget takes
`parent` where shown.

| Widget | Use |
|--------|-----|
| `FluentWindow(app_id="", title="", parent=None, *, navigation=False, icon=None, size=(1100, 720), minimum_size=(480, 360), remember_geometry=True, backdrop=True)` | Main window, with the glass backdrop while glass is on. `navigation=True` or a dict of NavigationView options → `window.navigation`; else `set_content(widget)`. `add_shortcut(keys, slot)`, `ask(title, text, confirm, cancel, *, default="cancel") -> bool`, `tell(title, text)`. Remembers its size in `$XDG_STATE_HOME/<app_id>/window.ini` |
| `NavigationView(parent=None, *, search=False, back_button=False, pane_toggle=False, header=True, pane_width=280, compact_below=720, content_layer=False)` | `add_page(key, title, widget=None, *, icon, factory, footer, tooltip, heading, keywords)`, `add_action(key, title, *, icon, footer=True)`, `add_section(title)`, `add_separator()`, `set_current(key)`, `current()`, `page(key)`, `keys()`, `item(key)`, `set_item_visible/enabled/text/icon/badge`, `remove_item(key)` (not the current page's), `set_title(text or None)`, `add_header_widget(w)`, `add_banner(w)`, `set_pane_header(w)`, `focus_search()`, `set_search_filters_items(bool)`, `set_compact(bool or None)`, `go_back()`. Attributes `list`, `footer_list`, `stack`, `search_box`, `back_button`, `title_label`. Signals `current_changed(key)`, `item_invoked(key)`, `back_requested()`, `search_changed(text)`, `search_submitted(text)` |
| `SettingsCard(title, description="", icon=None, control=None, parent=None, *, clickable=False)` | A settings row, glass while glass is on. `set_title/description/control`, `set_icon(icon, size=None)` (None: the size it has, 20 at first), `add_control(w)`, `set_clickable(bool)`, `click()`, signal `clicked`; `button` is the row's button when clickable. `set_hover_highlight(bool)`: the grey hover and pressed layers for a row that is no button (the rows of a list of applications); `row_state()` → `rest`, `hover`, `pressed`; `set_icon_magnification(m)`: room for the icon to grow to `m` times its size, the text stays (`IconMagnifier`) |
| `SettingsExpander(title, description="", icon=None, control=None, parent=None, *, expanded=False)` | A row that opens: `add_row(title, description, control, icon, *, clickable) -> SettingsCard`, `add_card(card)`, `cards()`, `set_expanded(bool)`, `is_expanded()`, `toggle()`, signal `expanded_changed(bool)`; `header` is its SettingsCard |
| `Expander(title, parent=None, *, description, icon, control, expanded)` | Same head, any content: `add_widget(w)`, `set_content(w)`, `content_layout`; `set_icon_magnification(m)` for the head's icon |
| `Card(parent=None, *, title="", padding=16, spacing=12)` | A surface: `add(widget)`, `add_layout(layout)`, `body` |
| `InfoBar(severity="info", title="", message="", parent=None, *, closable=True, action_text=None)` | `info`, `success`, `warning`, `error`. `show_message(severity, message, title="")`, `set_severity/title/message`, `set_action(text)`, `add_widget(w)`, `dismiss()`; signals `closed`, `action_triggered` |
| `ContentDialog(parent, title="", text="", *, primary="OK", secondary=None, close="Cancel", default="primary")` | Modal inside the window. `exec() -> ContentDialog.Result` (`PRIMARY`, `SECONDARY`, `NONE`), `open()` + signal `finished(result)`, `set_content(widget)`, `content_layout`, `set_default(name)`, `primary_button`, `secondary_button`, `close_button`. Shortcuts: `fluent.ask(parent, title, text, confirm, cancel, *, default="cancel") -> bool`, `fluent.message(parent, title, text)` |
| `Flyout(parent=None, *, padding=16)` | Popup beside a widget: `add_widget(w)`, `body`, `show_at(anchor, placement="bottom")`; signal `closed` |
| `TeachingTip(title, text, parent=None, *, action_text=None, closable=True)` | A Flyout with title, text, action; signal `action_triggered` |
| `MenuFlyout(parent)` | QMenu with `add_item(text, triggered=None, *, icon, shortcut, checkable, checked, enabled) -> QAction`, `add_submenu(text, icon)`, `show_at(anchor)`, `exec_at(anchor)` |
| `CommandBar(parent=None, *, labels=True)` | `add_command(text, icon=None, triggered=None, *, shortcut, tooltip, primary=True, checkable=False) -> QAction`, `add_action(action, *, primary=True)`, `add_separator()`, `add_widget(w)`, `button(action)`, `commands()`, `overflowed()`. What does not fit moves into the "More" menu |
| `BreadcrumbBar(parent=None, *, items=(), style="body")` | `set_items(list)`, `push(text)`, `items()`; signal `item_clicked(index)` |
| `Pivot(parent=None)`, `SegmentedControl(parent=None)` | `add_item(key, text, icon=None)`, `set_current(key)`, `current()`, `keys()`, `item(key)`, `set_item_text`; signal `current_changed(key)` |
| `SearchBox(parent=None, *, placeholder="Search")` | QLineEdit; signals `query_submitted(text)`, `cleared`; `query()` |
| `PasswordBox(parent=None, *, placeholder="", reveal_button=True)` | QLineEdit; `password()`, `set_revealed(bool)`, `is_revealed()` |
| `NumberBox(parent=None, *, value=0, minimum=0, maximum=100, step=1, decimals=0, suffix="")` | QDoubleSpinBox; `int_value()`; signal `valueChanged(float)` |
| `ToggleSwitch(name="", parent=None, *, checked=False, on_text="On", off_text="Off", show_state=True)` | QAbstractButton: `isChecked()`, `setChecked()`, signal `toggled(bool)` |
| `Button(text="", parent=None, *, icon=None, accent=False, subtle=False)` | QPushButton, a pill; `set_accent(bool)`, `set_subtle(bool)`. An icon given by its name is drawn in the accent's ink (`on-accent`) while the button is filled with the accent (an accent button, a checked one), in the text colour otherwise; an icon given as a QIcon stays as it is |
| `IconButton(icon=None, tooltip="", parent=None, *, size=32, icon_size=16, checkable=False)` | QToolButton with an icon only. A `size` under 32 is the size it has (the dynamic property `fluentSize` tells the style sheet, whose least size for a tool button is 32) |
| `HyperlinkButton(text="", url=None, parent=None)` | Opens `url` with `open_url` when clicked |
| `ProgressRing(parent=None, *, size=32, stroke=None, indeterminate=True)` | `set_value(0..100)`, `set_indeterminate(bool)`; spins only while visible |
| `Label(text="", style="body", parent=None, *, tone=None, wrap=False, selectable=False, elide=False)` | Plain-text QLabel in a ramp step; tones `secondary`, `muted`, `accent`, `success`, `warning`, `danger`, `info`, `on-accent`; `set_style`, `set_tone`; `elide=True`: one line, cut with an ellipsis where it has no room, the whole text then in its tool tip (`elides()`, `is_cut()`). It follows a change of the text size while it is open, unless it was given a font with `setFont` |
| `IconWidget(icon=None, size=20, parent=None)` | Shows an icon; follows scheme and enabled state; `set_icon`, `set_icon_size`, `icon_size()`; `set_magnification(m)` makes the widget `m` times larger (`cell()`), `set_scale(s, settled=True)` draws the icon at `s` times its size in it |
| `StatusIcon(kind="info", size=16, parent=None)` | `info`, `success`, `warning`, `danger`, `attention`, `neutral`, `busy`: a shape per state |
| `Badge(text="", parent=None, *, kind="neutral", icon=None)`, `InfoBadge(value=None, parent=None, *, kind="attention")` | A word in a pill; a dot or a count |
| `TagChip(text="", parent=None, *, icon=None, closable=False, checkable=False)` | Signals `toggled(bool)`, `removed` |
| `Avatar(name="", parent=None, *, size=32, picture=None)` | Picture, else initials on a tone of the palette (the lilac, silver and carbon of the icon pack: `AVATAR_TONES`), else a figure |
| `ListItem(title="", subtitle="", icon=None, trailing=None, parent=None, *, clickable=True)` | A row for widget lists: `set_leading(w)`, `set_trailing(w)`, `set_selected(bool)`, `set_icon(icon, size=None)`, `set_icon_magnification(m)`; signal `clicked` |
| `EmptyState(title="", text="", icon=None, action_text=None, parent=None)` | Signal `action_triggered`; `action_button` |
| `Skeleton(parent=None, *, width=None, height=16, radius=None)`, `Separator(orientation=Qt.Horizontal, parent=None)` | A loading placeholder; a divider |

`fluent.paint`: `rounded_rect`, `card` (glass while glass is on; `state=`
`hover`/`pressed`), `glass` (see [Glass](#glass-glass)), `shadow`, `glyph`,
`status_badge`, `elided` for widgets that draw themselves, all with token
colour names; `clear_glass_cache()`.

### Helpers

| Name | What it does |
|------|--------------|
| `fluent.run(app_id, window_factory, *, argv=None, display_name=None, version=None, icon=None, single_instance=True, allow_root=False, multiple_windows=False) -> int` | See above. `window_factory(arguments) -> QWidget`. `multiple_windows`: `--new-window` builds another window in the running instance. Returns 4 when run as root, 0 when another instance took over |
| `fluent.NEW_WINDOW`, `fluent.split_new_window(arguments) -> (bool, list)` | `"--new-window"`; whether the arguments ask for a new window (before a `--`), and the arguments without the option |
| `fluent.SingleInstance(app_id)` | `start(arguments) -> bool` (False: another instance was told), signal `message_received(list)`, `close()`. Socket: `$XDG_RUNTIME_DIR/boswas-fluent/<app_id>.sock` |
| `fluent.Worker(parent=None, max_threads=4)` | `submit(fn, *args, on_done=None, on_error=None, key=None, **kwargs)`, `busy(key)`, `pending()`, `wait(timeout)`, `discard(task_id)`, `shutdown()` |
| `fluent.run_in_thread(fn, on_done=None, on_error=None)` | One call on a shared Worker |
| `fluent.notify(summary, body="", *, app_name=None, icon="", timeout_ms=-1, replaces_id=0, desktop_entry=None) -> int` | org.freedesktop.Notifications through `notifications` (below); returns the ID, 0 (and does nothing) without a service or when the call cannot be made with the right types. The body is sent as plain text (markup escaped); waits at most 3 s |
| `fluent.notifications` | `Notify` and `CloseNotification` with exactly the specification's types (`susssasa{sv}i`), which a zbus or GLib service such as the shell's requires and plain QtDBus calls do not give. `proxy(bus=None, parent=None)`: the service's interface on a connection of its own (`CONNECTION`, or `bus`), typed by declaring the interface locally first; raises `NotificationError` when it cannot be typed. `notify(interface, *, app_name, summary, body="", icon="", replaces_id=0, actions=(), hints=None, timeout_ms=-1) -> int` (actions: key, label pairs, at most 16; hints: `str`, `bool`, `int` or `urgency_byte(level)`, the urgency as a D-Bus byte, `None` where this PySide cannot build one; raises `NotificationError` when nothing was shown); `close(interface, id)`. Every call waits at most `TIMEOUT_MS` (3 s); subscribe to `ActionInvoked` on `interface.connection()`. Tests: `tests/notification_service.py` is a strict stand-in service |
| `fluent.open_url(url)`, `fluent.open_path(path)` | Through the desktop portal, else `xdg-open` with one argument. `open_url` takes `http`, `https`, `mailto` only. Return whether the request was handed over |
| `fluent.open_help(topic="")` | Start Boswas Docs (`/usr/bin/boswas-docs`) at a chapter (`files`), a section (`files#keys`) or the chapter about an application (`com.boswas.Files`); anything else is refused. False where it is not installed. `FluentWindow` calls it for F1 (`help_topic()`, `show_help()`) |
| `boswas_fluent.recent` (no Qt) | The list of recently opened files that applications share (`$XDG_DATA_HOME/recently-used.xbel`, in GLib's form), which Start shows under Recommended. `note(path, *, app_name, program, mime="") -> bool` adds or renews one file; `note_many(paths, *, app_name, program, limit=10) -> int` several (call it on the application's worker: it reads and writes a file). `enabled()` is the person's switch, `[start] recent_files` in the compositor's three files: off, nothing is added. Never raises. Not added: hidden files and files in hidden folders, the Trash, temporary and runtime folders, what is not a regular file. The list is only changed when it is the person's own regular file in GLib's form (at most 16 MiB; never through a link); its other entries are kept as they are, the oldest go when there are more than 300, and the file is replaced atomically with mode 0600 only if nobody changed it meanwhile. Clearing it stays with Settings > Privacy & security > Activity history |
| `fluent.config_dir(app_id)`, `state_dir`, `cache_dir`, `data_dir`, `runtime_dir()` | The XDG directories of an application (created, mode 0700) |
| `fluent.add_shortcut(widget, keys, slot)`, `fluent.add_shortcuts(widget, find=..., refresh=..., quit=...)` | Standard names: `new`, `open`, `save`, `save_as`, `print`, `close`, `quit`, `undo`, `redo`, `cut`, `copy`, `paste`, `select_all`, `delete`, `find`, `find_next`, `find_previous`, `replace`, `refresh`, `zoom_in`, `zoom_out`, `zoom_reset`, `back`, `forward`, `help`, `fullscreen`, `preferences`, `rename`, `properties`, `new_tab`, `next_tab`, `previous_tab` |

### What `apply` does to standard widgets

Besides the style sheet, the application's style (`polish.PolishingStyle`,
a proxy style that sees every widget once as Qt polishes it; there is no
event filter on the application, which PySide6 6.8 does not survive on Qt
Quick items, only filters on the widgets that need one)
gives menus, combo box popups and tool tips translucent windows (so their
corners are round), lays item views out again once they are styled, gives
tables 36 px rows (more at larger text, and less again when the text size
goes back) and a header that does not turn bold, gives trees a
delegate that draws one selection pill per row, insets the text of spin
boxes, and shows the **focus ring**: 2 px in the `focus` colour with an
inner line in the page colour, around the widget (row, tab) that has the
keyboard focus. As in WinUI the ring follows keyboard navigation only; text
boxes show focus with their accent underline. A widget can place its ring
with `fluent_focus_rect() -> (host, QRect)` or turn it off with the dynamic
property `fluentFocusRing = False`. While glass is on, a widget's filter also
paints menus, combo box lists and tool tips as acrylic glass under the
style sheet (which makes their own background transparent then and draws
their outline with a white top edge), and the backdrop under a `QDialog`
that is a window of its own.

### The accent

Platinum Lilac (ADR-0106) uses its signature hue in two ways, and the
toolkit keeps them apart by name:

| Name | What it is | Light | Onyx |
|------|------------|-------|------|
| `accent`, `accent-fill-hover`, `accent-fill-pressed` | A **fill** that carries text or a glyph: an accent button, a checked box or radio button, a switch that is on, a checked chip, a badge, the selection of text | Pastel Indigo `#C6A1FF`, then `lilac.400` `#B088F8`, then that moved 14 % towards the ink, `#9B78D9` | the same |
| `on-accent` | What is drawn on that fill | Carbon Black `#18181B` | the same |
| `accent-text` | The accent as **ink**: a link, the selection pill, a progress bar and ring, the filled part of a slider and the dot of its thumb, the underline of a focused text box, the cursor of a list in icon mode | `lilac.700` `#6540B8` | Pastel Indigo |
| `focus` | The focus ring | `lilac.700` | Pastel Indigo |
| `accent-soft` | A soft selection behind the text colours: a selected row of a list, a tree, a table, the navigation pane, a `ListItem` | Platinum Lilac `#E8DAFE` (for another hue, the accent at 40 % over the surface) | the accent at 22 % over the surface |
| `accent-selected` | The chosen segment of a `SegmentedControl`, behind `on-accent` | Platinum Lilac | Pastel Indigo |
| `accent-subtle` (a layer) | A selected range that keeps the text colour | the accent at 40 % | at 26 % |

The three signature lilacs are too light to be a line on white (Pastel
Indigo has 2.1:1 on Pure White): never draw a line, a mark or text with
`accent`, and never white text on it. The status fills (`info-fill`,
`success-fill`, ...) carry `on-accent` too and are the light tone of the
status in both schemes; the glyph inside a status icon is `on-status`.

### Contrast

`tests/test_contrast.py` holds text to 4.5:1 on every surface and state
layer of both schemes, and control boundaries, marks (the accent as ink)
and the focus ring to 3:1; what is drawn on the accent's fill has 4.5:1 as
text and tells the state of a control that is filled with it (the check,
the dot, the thumb of a switch). Exempt, as in WCAG: disabled controls;
placeholder text is held to 3:1. The accent's fill itself is not held to
3:1 against the page since ADR-0106: on Light it is a soft fill, and no
state is told by its edge alone. Where a token colour misses 4.5:1 as text
(today: `success` in the light scheme, the pressed fill of some hues), the
derived colours `*-text`, `*-fill` and `accent-fill-hover/-pressed` move it
just far enough; widgets use those. On glass the same holds
on every picture: the backdrop's tint is raised where needed
([Glass](#glass-glass)), and `tests/test_glass.py` checks it for black,
white and saturated pictures in both schemes.

## Not implemented

* **Live blur.** Glass shows the desktop background, not the windows behind
  a window, and a window shows the part of the picture a window of its size
  centred on the screen would cover (a Wayland client does not know where
  it is). The compositor now offers live blur behind a surface
  (`ext-background-effect-v1`, OpenGL ES only, ADR-0063) and the shell uses
  it, but this toolkit does not ask for it yet. Window frames and title bars
  are the compositor's.
* **Shadows of menus, combo box popups and tool tips.** They have the
  one-pixel outline only (`Flyout`, `TeachingTip` and `ContentDialog` draw
  their own shadow). `TeachingTip` has no tail and closes on a click
  elsewhere.
* **Animated state changes of standard widgets** (hover fades, the check
  mark drawing itself): style sheets do not animate. The toolkit's own
  widgets animate (switch, selection pills, expander, pane, dialog smoke),
  at the screen's refresh rate (`fluent.Animation`); Qt's indeterminate
  `QProgressBar` still steps at about 60 Hz, because Fusion animates it on
  Qt's own timer.
* **Cards have no shadow outside their outline** (a widget cannot paint
  beyond its rectangle): their glass ends in a darker lower hairline.
  Flyouts and dialogs draw a real shadow.
* **Tick marks of a styled `QSlider`**, the arrows of scroll bars, and
  whole-row hover in a `QTableView` (a table that selects rows has no hover
  highlight; one that selects cells highlights the cell).
* **The urgency of a notification** and its action buttons through
  `fluent.notify`: it takes neither. `fluent.notifications.notify` sends
  both (the urgency as a byte, from `urgency_byte`).
* **Activating the first window on a second start** is requested with the
  second start's `XDG_ACTIVATION_TOKEN`; whether the window comes to the
  front is the compositor's decision.
* `NumberBox` does not evaluate expressions; `RatingControl`, `InfoBar`
  stacking with animation, `TabView` with tear-off tabs and a tree-shaped
  NavigationView (nested items) do not exist.
* Line heights of the type ramp are not applied to `QLabel` (Qt lays text
  out with the font's own line height).
