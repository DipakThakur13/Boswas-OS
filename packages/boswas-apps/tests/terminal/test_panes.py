"""Panes: a tab split into several terminals, the keys that go from one to the other and resize them, closing."""

import os
import unittest

from term_fixtures import ALT, CTRL, SHIFT, WindowCase, cell_point, mouse, testing

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QSplitter

import boswas_fluent as fluent
from boswas_fluent.tokens import CONTRAST_THEMES

from boswas_apps.terminal import app as app_module
from boswas_apps.terminal import cli, schemes, session
from boswas_apps.terminal import settings as settings_module
from boswas_apps.terminal.pane import FRAME, RING, TerminalPane, start_session
from boswas_apps.terminal.settings_page import SettingsPage
from boswas_apps.terminal.tab import DOWN, RIGHT, SPLIT_COLS

try:
    from PySide6.QtTest import QTest
except ImportError:                  # a package of its own on Debian, and not one the builder has
    QTest = None

ARROWS = ("Left", "Right", "Up", "Down")


def box(tab, pane):
    """Where a pane is in its tab."""
    return QRect(pane.mapTo(tab, QPoint(0, 0)), pane.size())


def pixel(widget, x, y):
    """The colour a widget draws at a point, as #rrggbb."""
    return widget.grab().toImage().pixelColor(x, y).name()


def terminal_descriptors():
    """The open descriptors of this process that belong to terminals: pseudo-terminals and process watches."""
    found = []
    for name in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{name}")
        except OSError:
            continue
        if target.startswith(("/dev/ptmx", "/dev/pts/")) or "pidfd" in target:
            # In a container /dev/ptmx is a link to the multiplexer of the container's own /dev/pts.
            found.append("/dev/ptmx" if target == "/dev/pts/ptmx" else target)
    return sorted(found)


class PaneCase(WindowCase):
    def split(self, window, orientation=RIGHT):
        pane = window.split(orientation)
        testing.process(20)
        return pane

    def three(self, request=None):
        """A window whose tab has a pane on the left and two on the right, one above the other; the lower one
        is the current one."""
        window = self.window(request)
        first = window.current_pane()
        second = self.split(window, RIGHT)
        third = self.split(window, DOWN)
        return window, window.current_tab(), first, second, third

    def written(self, *panes):
        return [bytes(pane.session.written) for pane in panes]


class Splitting(PaneCase):
    def test_split_right_puts_a_terminal_of_its_own_beside_the_pane(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        self.assertTrue(window.trigger("Alt+Shift++"))
        testing.process(20)
        second = window.current_pane()
        self.assertIsNot(second, first)
        self.assertEqual(tab.panes(), [first, second])
        self.assertEqual((len(window.tabs), window.strip.count(), len(self.sessions.made)), (1, 1, 2))
        self.assertEqual(second.state, "running")
        self.assertIs(second.session, self.sessions.made[1])
        left, right = box(tab, first), box(tab, second)
        self.assertEqual((left.top(), left.height()), (right.top(), right.height()))
        self.assertGreater(right.left(), left.right())
        self.assertLessEqual(abs(left.width() - right.width()), 1)
        self.assertEqual(left.width() + right.width() + 1, tab.width())          # the line between them
        # Each program knows the size of its own terminal.
        self.assertEqual(self.sessions.sizes[1][:2], second.view.grid_size())
        self.assertEqual(first.session.sizes[-1][:2], first.view.grid_size())
        self.assertLess(first.view.grid_size()[0], self.sessions.sizes[0][0])
        # The new pane has the keyboard, and only it gets what is typed.
        self.assertTrue(second.view.hasFocus())
        testing.type_text(second.view, "ls")
        self.assertEqual(self.written(first, second), [b"", b"ls"])

    def test_the_other_key_for_plus_and_split_down(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        self.assertTrue(window.trigger("Alt+Shift+="))                           # plus is Shift with "=" there
        testing.process(20)
        self.assertEqual(len(tab.panes()), 2)
        window.trigger("Alt+Left")
        self.assertTrue(window.trigger("Alt+Shift+-"))
        testing.process(20)
        below = window.current_pane()
        self.assertEqual(tab.panes().index(below), 1)                            # reading order: under the first
        upper, lower = box(tab, first), box(tab, below)
        self.assertEqual((upper.left(), upper.width()), (lower.left(), lower.width()))
        self.assertGreater(lower.top(), upper.bottom())
        for keys in ("Alt+Shift++", "Alt+Shift+=", "Alt+Shift+-"):
            self.assertFalse(window.shortcuts[keys].autoRepeat(), "a held key must not open shell after shell")

    def test_splitting_again_makes_a_tree_of_splitters(self):
        window, tab, first, second, third = self.three()
        self.assertEqual(tab.panes(), [first, second, third])
        root = tab.root
        self.assertEqual((root.orientation(), root.count()), (RIGHT, 2))
        inner = root.widget(1)
        self.assertIsInstance(inner, QSplitter)
        self.assertEqual((inner.orientation(), inner.widget(0), inner.widget(1)), (DOWN, second, third))
        self.assertIs(root.widget(0), first)
        upper, lower = box(tab, second), box(tab, third)
        self.assertEqual((upper.left(), upper.width()), (lower.left(), lower.width()))
        self.assertLessEqual(abs(upper.height() - lower.height()), 1)
        self.assertLessEqual(abs(box(tab, first).width() - upper.width()), 1)    # the first kept its half
        self.assertEqual(box(tab, first).height(), tab.height())
        self.assertIs(window.current_pane(), third)
        fourth = self.split(window, RIGHT)                                       # a split inside a split inside one
        self.assertEqual(tab.panes(), [first, second, third, fourth])
        self.assertEqual(inner.widget(0), second)
        self.assertIsInstance(inner.widget(1), QSplitter)
        self.assertLessEqual(abs(box(tab, third).width() - box(tab, fourth).width()), 1)
        self.assertEqual(box(tab, second).width(), upper.width())
        self.assertEqual(len(self.sessions.made), 4)
        self.assertTrue(all(pane.view.isVisible() for pane in tab.panes()))

    def test_a_new_pane_has_the_profile_the_directory_and_the_text_size_of_the_pane_it_comes_from(self):
        self.store.settings.profiles.append(settings_module.Profile("dev", "Dev", command="/bin/cat -n",
                                                                    font_size=14))
        window = self.window(cli.Request(profile="dev", title="Logs", command=["/bin/sh", "-c", "tail -f x"],
                                         launch_directory="/usr"))
        first = window.current_pane()
        first.session.directory = str(self.tmp)
        first.view.set_zoom(2)
        second = self.split(window)
        launch = self.sessions.launches[1]
        self.assertEqual(second.profile_id, "dev")
        self.assertEqual((launch.argv, launch.directory), (("/bin/cat", "-n"), str(self.tmp)))   # not the -e command
        self.assertEqual((second.view.font_points(), second.view.zoom()), (16, 2))
        self.assertEqual(window.strip.title(0), "Logs")
        # What the program reported (OSC 7) comes first, as for a new tab.
        self.play(window, f"\x1b]7;file://{second.view.term.hostname}/var\x07")
        third = self.split(window, DOWN)
        self.assertEqual(self.sessions.launches[2].directory, "/var")
        # Where the terminal cannot know the directory: where the pane was started, else where a tab would be.
        tab = window.current_tab()
        self.assertEqual((third.session.directory, third.view.term.cwd), (None, ""))
        tab.split(RIGHT, third)
        first.session.directory = None
        tab.split(DOWN, first)
        testing.process(20)
        self.assertEqual([launch.directory for launch in self.sessions.launches[3:]], ["/var", "/usr"])

    def test_a_pane_that_is_too_small_is_not_split(self):
        window = self.window(width=420, height=260)
        tab = window.current_tab()
        for _ in range(12):
            if window.split(RIGHT) is None:
                break
            testing.process(20)
        else:
            self.fail("panes were split without end")
        panes = tab.panes()
        self.assertGreaterEqual(len(panes), 2)
        self.assertEqual(len(self.sessions.made), len(panes))
        current = window.current_pane()
        self.assertGreaterEqual(min(pane.view.grid_size()[0] for pane in panes), SPLIT_COLS)
        self.assertTrue(current.info.isVisible())
        self.assertIn("too small", current.info.message())
        self.assertTrue(current.view.hasFocus())
        window.resize(1400, 700)                                                 # with more room it is split
        testing.process(20)
        self.assertIsNotNone(self.split(window))
        self.assertFalse(current.info.isVisible())
        self.assertEqual(len(tab.panes()), len(panes) + 1)

    def test_entries_in_the_menus(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()

        def entries(menu):
            return {action.text(): action for action in menu.actions() if not action.isSeparator()}

        menu = entries(window.build_menu())
        self.assertEqual((menu["Split right"].shortcut().toString(), menu["Split down"].shortcut().toString()),
                         ("Alt+Shift++", "Alt+Shift+-"))
        self.assertFalse(menu["Panes"].isEnabled())                              # nothing to go to with one pane
        menu["Split right"].trigger()
        testing.process(20)
        second = window.current_pane()
        self.assertEqual(tab.panes(), [first, second])
        menu = entries(window.build_menu())
        self.assertTrue(menu["Panes"].isEnabled())
        panes = entries(menu["Panes"].menu())
        self.assertEqual({text: action.shortcut().toString() for text, action in panes.items()}, {
            "Close pane": "Ctrl+Shift+W",
            "Go to the pane on the left": "Alt+Left", "Go to the pane on the right": "Alt+Right",
            "Go to the pane above": "Alt+Up", "Go to the pane below": "Alt+Down",
            "Move the dividing line left": "Alt+Shift+Left", "Move the dividing line right": "Alt+Shift+Right",
            "Move the dividing line up": "Alt+Shift+Up", "Move the dividing line down": "Alt+Shift+Down"})
        self.assertEqual([text for text, action in panes.items() if not action.isEnabled()],
                         ["Go to the pane on the right", "Go to the pane above", "Go to the pane below",
                          "Move the dividing line up", "Move the dividing line down"])
        panes["Go to the pane on the left"].trigger()
        self.assertIs(window.current_pane(), first)
        width = first.width()
        panes["Move the dividing line left"].trigger()
        self.assertLess(first.width(), width)
        # The menu of a terminal: its own pane is the one that is split or closed.
        second._menu(QPoint(10, 10), "")
        context = entries(second.context_menu)
        self.assertEqual([context[text].shortcut().toString() for text in ("Split right", "Split down", "Close pane")],
                         ["Alt+Shift++", "Alt+Shift+-", "Ctrl+Shift+W"])
        context["Split down"].trigger()
        testing.process(20)
        third = window.current_pane()
        self.assertEqual(tab.panes(), [first, second, third])
        self.assertEqual(box(tab, third).left(), box(tab, second).left())
        context["Close pane"].trigger()
        testing.process(20)
        self.assertEqual(tab.panes(), [first, third])
        second.context_menu.close()
        # Ctrl+Shift+W closes a tab only with its last pane: the tab does not promise more.
        tab_menu = entries(window.build_tab_menu(0))
        self.assertEqual((tab_menu["Close tab"].shortcut().toString(), window.strip._tabs[0].panes), ("", 2))
        window.trigger("Ctrl+Shift+W")
        self.assertEqual(entries(window.build_tab_menu(0))["Close tab"].shortcut().toString(), "Ctrl+Shift+W")
        self.assertEqual(window.strip._tabs[0].panes, 1)
        panes = entries(window.build_menu())["Panes"]
        self.assertFalse(panes.isEnabled())
        window.trigger("Ctrl+,")
        testing.process(20)
        menu = entries(window.build_menu())
        self.assertFalse(menu["Split right"].isEnabled() or menu["Split down"].isEnabled())
        self.assertIsNone(window.split(RIGHT))                                   # the settings are not a terminal


class Keys(PaneCase):
    def enabled(self, window):
        """Whether the window takes Alt with the arrow keys: all eight of them, or none."""
        keys = [f"Alt+{arrow}" for arrow in ARROWS] + [f"Alt+Shift+{arrow}" for arrow in ARROWS]
        states = {window.shortcuts[each].isEnabled() for each in keys}
        self.assertEqual(len(states), 1, "some are taken and some are not")
        taken = states.pop()
        if not taken:
            self.assertFalse(any(window.trigger(each) for each in keys))
        return taken

    def test_alt_with_the_arrow_keys_reaches_the_program_while_the_tab_has_one_pane(self):
        window = self.window()
        pane = window.current_pane()
        self.assertFalse(self.enabled(window))
        for key, modifiers in ((Qt.Key.Key_Left, ALT), (Qt.Key.Key_Right, ALT), (Qt.Key.Key_Up, ALT),
                               (Qt.Key.Key_Down, ALT), (Qt.Key.Key_Left, ALT | SHIFT), (Qt.Key.Key_Up, ALT | SHIFT)):
            testing.key(pane.view, key, modifiers)
        self.assertEqual(bytes(pane.session.written),
                         b"\x1b[1;3D\x1b[1;3C\x1b[1;3A\x1b[1;3B\x1b[1;4D\x1b[1;4A")     # as xterm sends them
        self.assertIs(window.current_pane(), pane)

    def test_f1_reaches_the_program_and_not_the_guide(self):
        # F1 opens Boswas Docs in the Boswas applications (the toolkit's window, ADR-0102). In a terminal the
        # key belongs to the program inside: the terminal takes it, so it never gets to the window.
        from boswas_fluent import desktop
        asked = []
        self.addCleanup(setattr, desktop, "open_help", desktop.open_help)
        desktop.open_help = lambda topic="": asked.append(topic) or True
        window = self.window()
        pane = window.current_pane()
        testing.key(pane.view, Qt.Key.Key_F1)
        self.assertEqual(bytes(pane.session.written), b"\x1bOP")                 # as xterm sends F1
        self.assertEqual(asked, [])
        testing.key(window, Qt.Key.Key_F1)                                       # outside a terminal: the guide
        self.assertEqual(asked, ["com.boswas.Terminal"])

    def test_the_keys_are_taken_only_while_there_is_a_pane_to_go_to(self):
        window = self.window()
        self.split(window)
        self.assertTrue(self.enabled(window))
        window.new_tab()
        testing.process(20)
        self.assertFalse(self.enabled(window))                                   # another tab, with one pane
        window.select_tab(0)
        self.assertTrue(self.enabled(window))
        window.trigger("Ctrl+,")
        testing.process(20)
        self.assertIsInstance(window.current_widget(), SettingsPage)
        self.assertFalse(self.enabled(window))
        window.trigger("Ctrl+Shift+W")                                           # the settings: a tab, as before
        self.assertIsNone(window.settings_page)
        self.assertEqual((len(window.tabs), len(self.sessions.made)), (2, 3))
        self.assertFalse(any(made.closed for made in self.sessions.made))
        window.select_tab(0)
        window.trigger("Ctrl+Shift+W")                                           # back to one pane
        self.assertEqual(len(window.current_tab().panes()), 1)
        self.assertFalse(self.enabled(window))
        self.split(window, DOWN)
        self.assertTrue(self.enabled(window))
        self.sessions.made[-1].end(0)                                            # its shell exits
        testing.process(20)
        self.assertFalse(self.enabled(window))

    def test_alt_with_an_arrow_goes_to_the_pane_in_that_direction(self):
        window, tab, first, second, third = self.three()
        self.assertTrue(window.trigger("Alt+Up"))
        self.assertIs(tab.current_pane(), second)
        self.assertTrue(second.view.hasFocus())
        window.trigger("Alt+Up")                                                 # nothing above: it stays
        self.assertIs(tab.current_pane(), second)
        window.trigger("Alt+Left")
        self.assertIs(tab.current_pane(), first)
        window.trigger("Alt+Right")                                              # two lie there: back where it was
        self.assertIs(tab.current_pane(), second)
        window.trigger("Alt+Down")
        window.trigger("Alt+Left")
        window.trigger("Alt+Right")
        self.assertIs(tab.current_pane(), third)
        window.trigger("Alt+Right")
        window.trigger("Alt+Down")
        self.assertIs(tab.current_pane(), third)
        self.assertTrue(third.view.hasFocus())
        self.assertEqual([tab.neighbour(direction) for direction in ("left", "right", "up", "down")],
                         [first, None, second, None])
        self.assertEqual(self.written(first, second, third), [b"", b"", b""])     # none of it reached a program
        testing.type_text(third.view, "x")
        self.assertEqual(self.written(first, second, third), [b"", b"", b"x"])

    def test_a_click_makes_a_pane_the_current_one(self):
        window, tab, first, second, third = self.three()
        first.session.play("\x1b]0;one\x07")
        third.session.play("\x1b]0;three\x07")
        testing.process()
        self.assertEqual((window.strip.title(0), window.windowTitle()), ("three", "three – Terminal"))
        mouse(first.view, "press", cell_point(first.view, 2, 1))
        mouse(first.view, "release", cell_point(first.view, 2, 1))
        self.assertIs(window.current_pane(), first)
        self.assertTrue(first.view.hasFocus())
        self.assertEqual((window.strip.title(0), window.windowTitle()), ("one", "one – Terminal"))
        second.session.play("\x1b]0;two\x07")                                    # not the current pane
        testing.process()
        self.assertEqual(window.strip.title(0), "one")

    def test_the_commands_of_the_window_act_on_the_current_pane(self):
        window, tab, first, second, third = self.three()
        first.session.play("left text")
        third.session.play("lower text")
        testing.process()
        for pane in (first, third):
            pane.view.flush()
        clipboard = self.app.clipboard()
        window.trigger("Ctrl+Shift+A")
        window.trigger("Ctrl+Shift+C")
        self.assertEqual((clipboard.text(), first.view.has_selection()), ("lower text", False))
        window.trigger("Ctrl+Shift+V")
        self.assertEqual(self.written(first, second, third), [b"", b"", b"lower text"])
        window.trigger("Ctrl+=")
        self.assertEqual([pane.view.zoom() for pane in (first, second, third)], [0, 0, 1])
        window.trigger("Alt+Left")
        window.trigger("Ctrl+Shift+F")
        self.assertTrue(first.find_bar.isVisible())
        self.assertFalse(third.find_bar.isVisible())
        self.assertTrue(first.rect().contains(first.find_bar.geometry()))
        self.assertIs(window.current_pane(), first)                              # the search box is in its pane
        testing.key(first.find_bar.box, Qt.Key.Key_Escape)
        testing.key(first.find_bar.box, Qt.Key.Key_Escape)
        self.assertTrue(first.view.hasFocus())
        window.trigger("Ctrl+Shift+A")
        window.trigger("Ctrl+Shift+C")
        self.assertEqual(clipboard.text(), "left text")
        # A new tab and a new window start where the current pane is.
        first.session.directory = "/usr"
        third.session.directory = "/var"
        window.trigger("Ctrl+Shift+T")
        testing.process(20)
        self.assertEqual(self.sessions.launches[-1].directory, "/usr")

    def test_a_profile_and_its_colour_scheme_reach_every_pane_that_uses_it(self):
        self.store.settings.profiles.append(settings_module.Profile("light", "Light", scheme="prism-light"))
        window = self.window()
        first = window.current_pane()
        second = self.split(window)
        other = window.new_tab_with_profile("light")
        testing.process(20)
        window.select_tab(0)
        self.assertEqual(window.strip._tabs[0].background, second.view.background())
        profile = self.store.settings.default()
        profile.scheme, profile.font_size = "solarized-light", 15
        self.store.update()
        self.assertEqual([pane.view.scheme().key for pane in (first, second, other)],
                         ["solarized-light", "solarized-light", "prism-light"])
        self.assertEqual([pane.view.font_points() for pane in (first, second, other)], [15, 15, 11])
        self.assertEqual(window.strip._tabs[0].background, second.view.background())
        # A pane takes the profile of the pane it is split from, not the default one.
        window.select_tab(1)
        self.assertEqual(self.split(window, DOWN).profile_id, "light")

    def test_resizing_with_the_keys(self):
        window, tab, first, second, third = self.three()
        before = [box(tab, pane) for pane in (first, second, third)]
        self.assertTrue(window.trigger("Alt+Shift+Up"))                          # the line above the current pane
        after = [box(tab, pane) for pane in (first, second, third)]
        step = before[1].height() - after[1].height()
        self.assertGreaterEqual(step, tab.height() // 25)
        self.assertEqual(after[2].height(), before[2].height() + step)
        self.assertEqual(after[0], before[0])
        self.assertEqual(third.session.sizes[-1][:2], third.view.grid_size())    # its program was told
        self.assertEqual(second.session.sizes[-1][:2], second.view.grid_size())
        self.assertLess(second.view.grid_size()[1], third.view.grid_size()[1])
        window.trigger("Alt+Shift+Down")
        self.assertEqual([box(tab, pane) for pane in (first, second, third)], before)
        window.trigger("Alt+Shift+Left")                                         # the line of the split around it
        after = [box(tab, pane) for pane in (first, second, third)]
        self.assertLess(after[0].width(), before[0].width())
        self.assertEqual(after[1].width(), after[2].width())
        self.assertEqual(after[0].width() + after[2].width(), before[0].width() + before[2].width())
        self.assertTrue(third.view.hasFocus())
        for _ in range(60):                                                      # as far as it goes, no further
            window.trigger("Alt+Shift+Left")
        self.assertFalse(tab.move_border("left"))
        self.assertGreaterEqual(first.width(), first.minimumSizeHint().width())
        self.assertGreaterEqual(first.view.grid_size()[0], 4)
        for _ in range(60):
            window.trigger("Alt+Shift+Right")
        self.assertFalse(tab.move_border("right"))
        self.assertGreaterEqual(third.view.grid_size()[0], 4)
        self.assertEqual(first.session.sizes[-1][:2], first.view.grid_size())

    def test_a_line_that_is_not_there_does_not_move(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        second = self.split(window)
        before = (box(tab, first), box(tab, second))
        self.assertTrue(window.trigger("Alt+Shift+Up"))                          # taken, with nothing to do
        self.assertFalse(tab.move_border("up") or tab.move_border("down"))
        self.assertEqual((box(tab, first), box(tab, second)), before)
        self.assertEqual(self.written(first, second), [b"", b""])

    def test_dragging_the_line_between_two_panes(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        second = self.split(window)
        width = first.width()
        handle = tab.root.handle(1)
        start = handle.rect().center()
        mouse(handle, "press", start)
        mouse(handle, "move", QPoint(start.x() + 60, start.y()), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        mouse(handle, "release", QPoint(start.x() + 60, start.y()))
        self.assertGreater(first.width(), width + 40)
        self.assertEqual(first.width() + second.width() + 1, tab.width())
        self.assertEqual(second.session.sizes[-1][:2], second.view.grid_size())
        self.assertIs(window.current_pane(), second)                             # the line is not a pane


class Marking(PaneCase):
    def test_one_pane_fills_the_tab_without_a_frame(self):
        window = self.window()
        pane = window.current_pane()
        self.assertEqual(pane.geometry(), window.current_tab().rect())
        self.assertEqual(pane.view.geometry(), pane.rect())
        self.assertFalse(pane.marked)
        self.assertEqual(pane.view.accessibleName(), "Terminal")
        self.assertEqual(pixel(pane, 0, pane.height() // 2), pane.view.background().name())

    def test_the_current_pane_of_several_is_framed(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        second = self.split(window)
        for scheme in ("dark", "light"):
            testing.set_scheme(scheme)
            testing.process(20)
            ring, inner = fluent.qcolor("text").name(), fluent.qcolor("background").name()
            self.assertNotEqual(ring, inner)
            for current, other in ((second, first), (first, second)):
                window.trigger("Alt+Left" if current is first else "Alt+Right")
                testing.process(20)
                self.assertEqual((current.marked, other.marked), (True, False))
                middle = current.height() // 2
                for edge in (0, RING - 1, current.width() - 1, current.width() - RING):
                    self.assertEqual(pixel(current, edge, middle), ring, (scheme, edge))
                self.assertEqual(pixel(current, current.width() // 2, 0), ring)
                self.assertEqual(pixel(current, current.width() // 2, current.height() - 1), ring)
                self.assertEqual(pixel(current, RING, middle), inner)            # the line inside the ring
                self.assertEqual(pixel(current, current.width() - FRAME, middle), inner)
                # The others keep the room of the frame, in their own background: the terminals do not move
                # when the keyboard goes from one to the other.
                for edge in range(FRAME):
                    self.assertEqual(pixel(other, edge, middle), other.view.background().name())
                self.assertEqual(current.view.geometry(), current.rect().adjusted(FRAME, FRAME, -FRAME, -FRAME))
                self.assertEqual(other.view.geometry(), other.rect().adjusted(FRAME, FRAME, -FRAME, -FRAME))
                # Not by colour alone: the frame is there or not, and the cursor is solid or an outline.
                self.assertTrue(current.view._cursor_state()[3])
                self.assertFalse(other.view._cursor_state()[3])
                # The line between the panes.
                line = tab.line_colour().name()
                self.assertEqual(pixel(tab, first.width(), middle), line)
                self.assertNotIn(line, (first.view.background().name(), second.view.background().name()))
        window.trigger("Ctrl+Shift+W")                                           # one pane again: no frame
        self.assertEqual(len(tab.panes()), 1)
        last = window.current_pane()
        self.assertFalse(last.marked)
        self.assertEqual(last.view.geometry(), last.rect())

    def test_the_frame_shows_on_every_colour_scheme_under_every_theme(self):
        themes = [fluent.Theme("dark"), fluent.Theme("light")]
        themes += [fluent.Theme("dark", contrast=name) for name in CONTRAST_THEMES]
        self.assertEqual(len(themes), 6)
        for theme in themes:
            ring, inner = theme.color("text"), theme.color("background")
            for key, _name in schemes.names():
                scheme = schemes.get(key, theme.scheme, theme)
                where = (theme.scheme, theme.contrast, key)
                # One of the two lines of the frame always stands out from the terminal.
                self.assertGreaterEqual(max(fluent.contrast(ring, scheme.background),
                                            fluent.contrast(inner, scheme.background)), 7, where)
                # The line between panes, on its own terminal and on any other one.
                line = fluent.blend(scheme.background, scheme.foreground, 0.5)
                self.assertGreaterEqual(fluent.contrast(line, scheme.background), 3 if key.startswith("prism") else 1.8,
                                        where)
                for other, _name in schemes.names():
                    self.assertGreaterEqual(fluent.contrast(line, schemes.get(other, theme.scheme, theme).background),
                                            1.8, (*where, other))

    def test_accessible_names_say_which_pane_of_how_many(self):
        window, tab, first, second, third = self.three(cli.Request(command=["/bin/cat"]))
        profile = self.store.settings.default().name
        self.assertEqual([pane.view.accessibleName() for pane in (first, second, third)],
                         ["Pane 1 of 3, cat", f"Pane 2 of 3, {profile}", f"Pane 3 of 3, {profile}"])
        self.assertEqual(first.view.accessibleDescription(), "The screen of the terminal")
        self.play(window, "\x1b]0;a title that changes with every prompt\x07")
        self.assertEqual(third.view.accessibleName(), f"Pane 3 of 3, {profile}")  # the name stays put
        self.store.settings.default().name = "Work"
        self.store.update()
        self.assertEqual(third.view.accessibleName(), "Pane 3 of 3, Work")
        tab.close_pane(second)
        self.assertEqual([pane.view.accessibleName() for pane in (first, third)],
                         ["Pane 1 of 2, cat", "Pane 2 of 2, Work"])
        tab.close_pane(first)
        self.assertEqual(third.view.accessibleName(), "Terminal")

    def test_marks_of_a_tab_in_the_background(self):
        window, tab, first, second, third = self.three()
        window.new_tab()
        testing.process(20)
        second.session.play("output\r\n")                                        # not even the current pane
        testing.process()
        second.view.flush()
        self.assertEqual(window.strip.indicator(0), "activity")
        first.session.play("\x07")
        testing.process()
        self.assertEqual(window.strip.indicator(0), "bell")
        window.select_tab(0)
        self.assertEqual((window.strip.indicator(0), tab.indicator), ("", ""))
        self.assertTrue(third.view.hasFocus())                                   # the pane that was the current one
        second.session.play("seen\r\n")                                          # on screen: nothing to mark
        testing.process()
        second.view.flush()
        self.assertEqual(window.strip.indicator(0), "")

    def test_a_title_given_to_the_tab_is_the_title_whichever_pane_is_current(self):
        window, tab, first, second, third = self.three()
        third.session.play("\x1b]0;its own\x07")
        testing.process()
        strip = window.strip
        strip.start_rename(0)
        strip.rename_editor().selectAll()
        testing.type_text(strip.rename_editor(), "build")
        testing.key(strip.rename_editor(), Qt.Key.Key_Return)
        self.assertEqual(strip.title(0), "build")
        self.assertTrue(third.view.hasFocus())
        window.trigger("Alt+Left")
        self.assertEqual(strip.title(0), "build")
        self.split(window, DOWN)
        self.assertEqual((strip.title(0), window.windowTitle()), ("build", "build – Terminal"))
        strip.start_rename(0)
        strip.rename_editor().clear()
        strip.commit_rename()
        self.assertEqual(strip.title(0), self.store.settings.default().name)     # each pane has its own again
        window.trigger("Alt+Right")
        window.trigger("Alt+Down")
        self.assertEqual(strip.title(0), "its own")


class Closing(PaneCase):
    def test_ctrl_shift_w_closes_the_pane_and_its_neighbour_takes_the_room_and_the_keyboard(self):
        window, tab, first, second, third = self.three()
        left = box(tab, first)
        self.assertTrue(window.trigger("Ctrl+Shift+W"))
        testing.process(20)
        self.assertEqual(tab.panes(), [first, second])
        self.assertEqual([made.closed for made in self.sessions.made], [False, False, True])
        self.assertEqual(third.state, "ended")
        self.assertIs(window.current_pane(), second)
        self.assertTrue(second.view.hasFocus())
        self.assertEqual(box(tab, first), left)
        self.assertEqual((box(tab, second).top(), box(tab, second).height()), (0, tab.height()))
        self.assertEqual(second.session.sizes[-1][:2], second.view.grid_size())
        self.assertEqual([tab.root.widget(0), tab.root.widget(1)], [first, second])   # the inner split is gone
        self.assertEqual(len(tab.findChildren(QSplitter)), 1)
        self.assertNotIn(third, tab.findChildren(TerminalPane))
        window.trigger("Ctrl+Shift+W")
        testing.process(20)
        self.assertEqual(tab.panes(), [first])
        self.assertEqual(first.geometry(), tab.rect())
        self.assertTrue(first.view.hasFocus())
        self.assertEqual((len(window.tabs), window.isVisible()), (1, True))
        window.trigger("Ctrl+Shift+W")                                           # the last pane: the tab, as before
        testing.process(20)
        self.assertClosed(window)
        self.assertTrue(all(made.closed for made in self.sessions.made))

    def test_closing_one_side_of_the_first_split_leaves_the_other_as_the_tab(self):
        window, tab, first, second, third = self.three()
        window.trigger("Alt+Up")
        window.trigger("Alt+Left")
        self.assertIs(window.current_pane(), first)
        window.trigger("Ctrl+Shift+W")
        testing.process(20)
        self.assertEqual(tab.panes(), [second, third])
        self.assertEqual((tab.root.orientation(), tab.root.count()), (DOWN, 2))
        self.assertEqual(tab.root.geometry(), tab.rect())
        self.assertEqual((box(tab, second).width(), box(tab, third).width()), (tab.width(), tab.width()))
        self.assertIs(window.current_pane(), second)                             # of the two, the current one last
        self.assertTrue(second.view.hasFocus())
        self.assertTrue(second.view.isVisible() and third.view.isVisible())
        self.assertEqual(len(tab.findChildren(QSplitter)), 1)
        fourth = self.split(window, RIGHT)                                       # and the tree goes on from there
        self.assertEqual(tab.panes(), [second, fourth, third])

    def test_a_pane_that_is_not_the_current_one_closes_without_taking_the_keyboard(self):
        window, tab, first, second, third = self.three()
        testing.type_text(third.view, "ab")
        self.assertTrue(tab.close_pane(first))
        testing.process(20)
        self.assertEqual(tab.panes(), [second, third])
        self.assertIs(window.current_pane(), third)
        self.assertTrue(third.view.hasFocus())
        testing.type_text(third.view, "c")
        self.assertEqual(bytes(third.session.written), b"abc")
        self.assertFalse(tab.close_pane(first))                                  # gone already
        tab.close_pane(second)
        self.assertFalse(tab.close_pane(third))                                  # the last one goes with its tab
        self.assertEqual(tab.panes(), [third])

    def test_a_program_that_is_running_is_asked_about(self):
        window, tab, first, second, third = self.three()
        third.session.foreground = "vim"
        asked = []
        window.ask = lambda title, text, *rest, **more: (asked.append((title, text, *rest)), False)[1]
        self.assertFalse(window.close_pane(third))
        self.assertEqual(asked, [("Close this pane?", "“vim” is still running in it and will be ended.",
                                  "Close pane", "Cancel")])
        self.assertEqual(len(tab.panes()), 3)
        self.assertTrue(third.view.hasFocus())
        self.assertTrue(window.close_pane(second))                               # only its shell: no question
        self.assertEqual(len(asked), 1)
        window.ask = lambda *args, **more: True
        window.trigger("Ctrl+Shift+W")
        self.assertEqual(tab.panes(), [first])
        first.session.foreground = "top"
        window.ask = lambda title, *rest, **more: (asked.append((title, *rest)), False)[1]
        window.trigger("Ctrl+Shift+W")                                           # the last pane: the tab's question
        self.assertEqual(asked[-1][:2], ("Close this tab?", "“top” is still running in it and will be ended."))
        self.store.settings.confirm_close = False
        self.split(window)
        window.current_pane().session.foreground = "make"
        window.ask = lambda *args, **more: self.fail("asked")
        self.assertTrue(window.close_pane(window.current_pane()))

    def test_closing_a_tab_or_the_window_asks_once_for_all_its_panes(self):
        window, tab, first, second, third = self.three()
        window.new_tab()
        testing.process(20)
        asked = []
        window.ask = lambda title, text, *rest, **more: (asked.append((title, text)), False)[1]
        second.session.foreground = "make"
        self.assertFalse(window.close_tab(0))
        self.assertEqual(asked, [("Close this tab?", "“make” is still running in one of its panes and will "
                                  "be ended.")])
        first.session.foreground = "vim"
        self.assertFalse(window.close_tab(0))
        self.assertEqual(asked[1][1], "Programs are still running in 2 of its panes and will be ended: make, vim.")
        window.close()
        testing.process()
        self.assertTrue(window.isVisible())
        self.assertEqual(asked[2:], [("Close this window?", "Programs are still running in 1 tab and will be "
                                      "ended: make, vim.")])
        window.ask = lambda title, text, *rest, **more: (asked.append((title, text)), True)[1]
        window.close()
        testing.process(20)
        self.assertEqual(len(asked), 4)                                          # once, not for every pane
        self.assertClosed(window)
        self.assertTrue(all(made.closed for made in self.sessions.made))
        self.assertEqual(len(self.sessions.made), 4)

    def test_when_the_program_of_a_pane_ends_the_pane_closes_as_a_tab_does(self):
        window, tab, first, second, third = self.three()
        self.sessions.made[1].end(0)                                             # not the current one
        testing.process(20)
        self.assertEqual(tab.panes(), [first, third])
        self.assertTrue(third.view.hasFocus())
        self.sessions.made[2].end(0)
        testing.process(20)
        self.assertEqual(tab.panes(), [first])
        self.assertTrue(first.view.hasFocus())
        self.assertEqual(first.geometry(), tab.rect())
        self.sessions.made[0].end(0)                                             # the last one: the tab, the window
        testing.process(20)
        self.assertClosed(window)

    def test_a_program_that_failed_keeps_its_pane_until_ctrl_d(self):
        window, tab, first, second, third = self.three()
        third.session.end(3)
        testing.process(20)
        third.view.flush()
        self.assertEqual(len(tab.panes()), 3)
        text = third.view.term.screen_text()
        self.assertEqual(text[0], "[The program ended with exit code 3.]")
        self.assertEqual("".join(text[1:3]), "Press Enter to start it again, or Ctrl+D to close this pane.")
        testing.key(third.view, Qt.Key.Key_Return, text="\r")
        self.assertEqual((third.state, len(self.sessions.made)), ("running", 4))
        third.session.end(1)
        testing.process(20)
        testing.key(third.view, Qt.Key.Key_D, CTRL, "\x04")
        testing.process(20)
        self.assertEqual(tab.panes(), [first, second])
        self.assertTrue(second.view.hasFocus())
        self.store.settings.default().close_on_exit = "always"
        first.session.end(9)
        testing.process(20)
        self.assertEqual(tab.panes(), [second])

    def test_a_pane_does_not_go_away_under_its_own_question(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        second = self.split(window)
        seen = []

        def program_ends():
            second.session.end(0)                                                # while the question is open
            QTimer.singleShot(60, answer)

        def answer():
            dialog = window.findChild(fluent.ContentDialog)
            seen.append((dialog.title_label.text(), tab.panes()))
            dialog.primary_button.click()

        QTimer.singleShot(50, program_ends)
        second.view.paste_text("make\nmake install\n")
        self.assertEqual(seen, [("Paste text with several lines?", [first, second])])
        testing.process(20)
        self.assertEqual(tab.panes(), [first])                                   # answered: now it closes
        self.assertTrue(first.view.hasFocus())
        self.assertEqual(self.written(first), [b""])                             # and nothing went anywhere

    def test_the_question_about_a_tab_is_about_that_tab_whatever_ends_meanwhile(self):
        window = self.window()
        window.new_tab()
        last = window.new_tab()
        testing.process(20)
        middle = window.tabs[1]
        last.session.foreground = "vim"

        def ask(*args, **more):
            self.sessions.made[0].end(0)                                         # the first tab closes itself
            testing.process(20)
            return True

        window.ask = ask
        self.assertTrue(window.close_tab(2))
        self.assertEqual(window.tabs, [middle])
        self.assertEqual([made.closed for made in self.sessions.made], [True, False, True])

    def test_a_tab_in_the_background_loses_a_pane_without_taking_the_keyboard(self):
        window, tab, first, second, third = self.three()
        other = window.new_tab()
        testing.process(20)
        third.session.end(0)
        testing.process(20)
        self.assertEqual(tab.panes(), [first, second])
        self.assertTrue(other.view.hasFocus())
        self.assertIs(tab.current_pane(), second)
        window.select_tab(0)
        self.assertTrue(second.view.hasFocus())
        self.assertEqual(second.view.accessibleName(), f"Pane 2 of 2, {self.store.settings.default().name}")


@unittest.skipIf(QTest is None, "PySide6.QtTest is not installed")
class DeliveredKeys(PaneCase):
    """Key presses the way Qt delivers them: to the shortcuts of the window first, then to the terminal.
    (The other tests call the shortcuts and send key events to the terminal directly.)"""

    def test_the_keys_go_to_the_program_or_to_the_window_as_the_manual_says(self):
        window = self.window()
        tab, first = window.current_tab(), window.current_pane()
        self.assertTrue(window.isActiveWindow())
        for key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            QTest.keyClick(first.view, key, ALT)
            QTest.keyClick(first.view, key, ALT | SHIFT)
        self.assertEqual(bytes(first.session.written),                            # one pane: all to the program
                         b"\x1b[1;3D\x1b[1;4D\x1b[1;3C\x1b[1;4C\x1b[1;3A\x1b[1;4A\x1b[1;3B\x1b[1;4B")
        first.session.written.clear()
        QTest.keyClick(first.view, Qt.Key.Key_Plus, ALT | SHIFT)
        testing.process(20)
        second = window.current_pane()
        self.assertEqual(tab.panes(), [first, second])
        QTest.keyClick(second.view, Qt.Key.Key_Minus, ALT | SHIFT)
        testing.process(20)
        third = window.current_pane()
        self.assertEqual(tab.panes(), [first, second, third])
        QTest.keyClick(third.view, Qt.Key.Key_Left, ALT)
        self.assertIs(window.current_pane(), first)
        self.assertTrue(first.view.hasFocus())
        width = first.width()
        QTest.keyClick(first.view, Qt.Key.Key_Right, ALT | SHIFT)
        self.assertGreater(first.width(), width)
        self.assertEqual(self.written(first, second, third), [b"", b"", b""])     # none of these reached a program
        QTest.keyClick(first.view, Qt.Key.Key_X)
        QTest.keyClick(first.view, Qt.Key.Key_Left)                              # without Alt: the program's
        self.assertEqual(self.written(first, second, third), [b"x\x1b[D", b"", b""])
        QTest.keyClick(first.view, Qt.Key.Key_W, CTRL | SHIFT)
        testing.process(20)
        self.assertEqual(tab.panes(), [second, third])
        QTest.keyClick(window.current_pane().view, Qt.Key.Key_W, CTRL | SHIFT)
        testing.process(20)
        self.assertEqual(len(tab.panes()), 1)
        last = window.current_pane()
        QTest.keyClick(last.view, Qt.Key.Key_Up, ALT)                            # one pane again: the program's
        self.assertEqual(bytes(last.session.written), b"\x1b[1;3A")


class RealPanes(testing.FluentTestCase):
    """Panes with real shells on real pseudo-terminals: what closing one does to its process."""

    def test_closing_a_pane_ends_its_shell_and_leaks_no_descriptor(self):
        store = app_module.SettingsStore()
        store.settings.default().command = "/bin/sh"
        application = app_module.TerminalApp(session_factory=start_session, store=store)
        window = application.open(cli.Request(directory=str(self.tmp)))
        self.keep(window)
        window.resize(900, 560)
        window.show()
        tab, first = window.current_tab(), window.current_pane()
        self.assertTrue(testing.wait_until(lambda: first.state == "running", 10))
        testing.process(50)
        descriptors = terminal_descriptors()
        self.assertIn("/dev/ptmx", descriptors)                                  # the terminal of the first pane
        testing.type_text(first.view, "cd /usr")
        testing.key(first.view, Qt.Key.Key_Return, text="\r")
        self.assertTrue(testing.wait_until(lambda: first.session.working_directory() == "/usr", 10))
        second = window.split(RIGHT)
        third = window.split(DOWN)
        self.assertTrue(testing.wait_until(lambda: second.state == third.state == "running", 10))
        pids = [pane.session.pid for pane in (first, second, third)]
        self.assertEqual(len(set(pids)), 3)                                      # a shell each, on a terminal each
        self.assertEqual([pane.session.working_directory() for pane in (second, third)], ["/usr", "/usr"])
        self.assertEqual(terminal_descriptors().count("/dev/ptmx"), descriptors.count("/dev/ptmx") + 2)
        # The shell of one pane exits: the pane goes, the one beside it has the room and the keyboard.
        testing.type_text(third.view, "exit")
        testing.key(third.view, Qt.Key.Key_Return, text="\r")
        self.assertTrue(testing.wait_until(lambda: tab.panes() == [first, second], 10))
        self.assertTrue(testing.wait_until(second.view.hasFocus, 10))
        # A pane is closed while its shell runs: the shell is hung up on, as with a tab.
        self.assertTrue(window.trigger("Ctrl+Shift+W"))
        self.assertEqual(tab.panes(), [first])
        self.assertTrue(testing.wait_until(lambda: session.children_waiting() == 0, 10))
        self.assertEqual([os.path.exists(f"/proc/{pid}") for pid in pids], [True, False, False])
        self.assertTrue(testing.wait_until(lambda: terminal_descriptors() == descriptors, 10))
        # The window closes with several panes: every shell ends.
        fourth = window.split(DOWN)
        self.assertTrue(testing.wait_until(lambda: fourth.state == "running", 10))
        pids.append(fourth.session.pid)
        window.close()
        testing.process(20)
        self.assertTrue(testing.wait_until(lambda: session.children_waiting() == 0, 10))
        self.assertEqual([os.path.exists(f"/proc/{pid}") for pid in pids], [False] * 4)
        self.assertEqual(application.windows, [])
        self.assertTrue(testing.wait_until(lambda: len(terminal_descriptors()) == len(descriptors) - 2, 10))


if __name__ == "__main__":
    unittest.main()
