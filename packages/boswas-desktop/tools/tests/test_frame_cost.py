"""tools/frame_cost.py: how it reads the statistics the compositor and the shell log, and what its `--check`
holds an action to. No desktop is started here (standard library only).

Run from packages/boswas-desktop: python3 -B -m unittest discover -s tools/tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import frame_cost  # noqa: E402

BUDGET = 1000 / 120


def frame(busy_us: int, interval_us: int, drawn: float) -> str:
    return (f"2026-12-31T12:00:00.000000Z TRACE boswas_compositor::stats: frame HEADLESS-1 busy_us={busy_us} "
            f"interval_us={interval_us} drawn={drawn:.4f}")


def draw(role: str, size: str, total_us: int, damage: str) -> str:
    return (f"2026-12-31T12:00:00.000000Z DEBUG boswas_shell::stats: draw {role} {size} paint_us={total_us - 10} "
            f"total_us={total_us} damage={damage}")


class Parsing(unittest.TestCase):
    def test_frames_and_drawings_are_read_from_the_log(self):
        log = "\n".join([
            frame(900, 5_000_000, 1.0), frame(400, 8_333, 0.02), frame(450, 8_340, 0.02), frame(9_000, 8_300, 0.5),
            "2026-12-31T12:00:01Z DEBUG boswas_compositor::stats: HEADLESS-1: 4 frames, 2.7 ms each on average",
            draw("Taskbar", "1920x48", 700, "40x40+900+4"), draw("Menu(0)", "200x300", 1200, "200x300+0+0"),
            draw("Taskbar", "1920x48", 300, "none"), "a line of something else",
        ])
        result = frame_cost.parse(log, 120, BUDGET)
        self.assertEqual(result["compositor"]["count"], 4)
        self.assertAlmostEqual(result["compositor"]["worst"], 9.0)
        self.assertEqual(result["compositor"]["over"], 1, "one frame over 8.33 ms")
        self.assertAlmostEqual(result["compositor"]["median"], 0.675)
        self.assertEqual(result["shell"]["count"], 3)
        self.assertEqual(sorted(result["drawings"]), ["Menu", "Taskbar"])
        taskbar = result["drawings"]["Taskbar"]
        self.assertAlmostEqual(taskbar[0][1], 40 * 40 / (1920 * 48))
        self.assertEqual(taskbar[1][1], 0.0, "a drawing that changed nothing sent nothing")
        self.assertAlmostEqual(result["drawn"], (1.0 + 0.02 + 0.02 + 0.5) / 4)

    def test_a_frame_is_late_only_between_frames_that_follow_each_other(self):
        period = 8_333
        # A pause before the first frame is not lateness; a frame two refreshes after its predecessor is.
        log = "\n".join([frame(300, 3_000_000, 0.1), frame(300, period, 0.1), frame(300, 2 * period, 0.1),
                         frame(300, period, 0.1), frame(300, 1_000_000, 0.1)])
        self.assertEqual(frame_cost.parse(log, 120, BUDGET)["late"], 1)
        # At 60 Hz the same frames are on time.
        self.assertEqual(frame_cost.parse(log, 60, 1000 / 60)["late"], 0)

    def test_percentiles(self):
        values = [float(v) for v in range(1, 101)]
        self.assertEqual(frame_cost.percentile(values, 0.95), 95.0)
        self.assertEqual(frame_cost.percentile(values, 0.99), 99.0)
        self.assertEqual(frame_cost.percentile([], 0.5), 0.0)
        self.assertEqual(frame_cost.summary([], BUDGET)["count"], 0)


class Checking(unittest.TestCase):
    def result(self, lines: list[str]) -> dict:
        return frame_cost.parse("\n".join(lines), 120, BUDGET)

    def test_a_hover_that_draws_the_whole_screen_is_found(self):
        name = "hover on the taskbar"
        part = self.result([frame(200, 8_333, 0.002)] * 20 + [draw("Taskbar", "1920x48", 300, "40x40+900+4")] * 20)
        self.assertEqual(frame_cost.check(name, part, BUDGET), [])
        whole = self.result([frame(200, 8_333, 1.0)] * 20 + [draw("Taskbar", "1920x48", 300, "40x40+900+4")] * 20)
        self.assertTrue(any("of the screen" in problem for problem in frame_cost.check(name, whole, BUDGET)))
        all_of_it = self.result([frame(200, 8_333, 0.002)] * 20 + [draw("Taskbar", "1920x48", 300, "1920x48+0+0")] * 20)
        self.assertTrue(any("Taskbar" in problem for problem in frame_cost.check(name, all_of_it, BUDGET)))

    def test_one_whole_frame_among_many_parts_is_not_a_fault(self):
        # A flyout that opens is drawn whole once; the frames of its transition draw where it stands.
        lines = [frame(2_000, 8_333, 1.0)] + [frame(900, 8_333, 0.4)] * 30
        self.assertEqual(frame_cost.check("Start opened and closed", self.result(lines), BUDGET), [])

    def test_a_median_over_the_budget_is_found_for_either_program(self):
        slow = self.result([frame(12_000, 12_500, 0.01)] * 12)
        self.assertTrue(any("compositor's median" in problem for problem in frame_cost.check("a toast", slow, BUDGET)))
        shell = self.result([frame(300, 8_333, 0.01)] * 12 + [draw("Wallpaper", "3840x2160", 12_600, "99x200+10+10")] * 12)
        problems = frame_cost.check("a selection band dragged on the desktop", shell, BUDGET)
        self.assertTrue(any("shell's median" in problem for problem in problems), problems)
        # The same drawings at 60 Hz are within a refresh.
        self.assertEqual(frame_cost.check("a selection band dragged on the desktop", shell, 1000 / 60), [])

    def test_every_rule_names_an_action_the_tool_runs(self):
        names = {name for name, _, _ in frame_cost.ACTIONS} | {"typing on the on-screen keyboard"}
        self.assertLessEqual(set(frame_cost.CHECKS), names)


if __name__ == "__main__":
    unittest.main()
