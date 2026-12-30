"""The window of Boswas AI on the smallest screen and at large text: nothing cut off, nothing out of reach.

Every state the window has: no model installed, the model starting, running with an empty conversation, a
conversation with receipts (done with a long result, failed, refused, stopped, one that waits for the person, a
plan), an answer that is being written, a model that went offline with its error, the engine missing, and the two
other pages; at 1024 by 720 and at the size the window starts with, at 100, 150 and 200 % text, dark and light
(boswas_fluent.layoutcheck). The states are put into the window as the engine would tell them.

And the open window follows a change of the text size (layoutcheck.FollowTests): in six of these states it is
after the change what a window opened at the new size is, and what was typed into the message box stays."""

import support
from support import PYSIDE

from boswas_apps.assistant import engine

# What the check finds and is left for now: {finding: (text sizes, why)}.
KNOWN: dict = {}

LONG = ("/home/someone/.local/share/boswas/ai/models/a-model-with-a-very-long-name-and-no-space-anywhere-in-it-"
        "Q4_K_M.gguf")
LOG = "\n".join(f"2026-12-29T09:{minute:02d}:00+0000 host backup.sh[2231]: copied /srv/data/part-{minute} and "
                "verified its checksum 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
                for minute in range(30))

if PYSIDE:
    from boswas_fluent import layoutcheck, testing
    from support import window

    def opened(case):
        """The window for the states below: admin access that ends, a model's server that runs."""
        if not case.servers:                                 # (a second window of a test: until the same minute)
            case.device.choose("admin", seconds=7200)
        made = case.open(case.server().port)
        made.watch.stop()                                    # the states are the test's, not the device's
        testing.process()
        return made

    def states(made) -> dict:
        """Every state of the window by name, each with what puts the window into it."""
        def call(number: int, tool: str, arguments: dict, shown: str, level: str, kind: str, text: str = "",
                 **more) -> None:
            made._call(made.number, {"number": number, "tool": tool, "arguments": arguments, "shown": shown,
                                     "outcome": "", "level": level, "kind": "running"})
            if kind != "running":
                made._call(made.number, {"number": number, "outcome": "x", "kind": kind, "text": text, **more})

        def fresh(status: engine.Status) -> None:
            made.navigation.set_current(window.TALK)
            made.missing = ""
            made.busy = made.stopping = False
            made.new_conversation()
            made.allowance = None
            made._show_allowance(engine.allowance(made.loaded, made.connector))
            made._model_changed(status)
            testing.process()

        ready = engine.Status(engine.READY, model="boswas-ai-4b", own=True)

        def no_model() -> None:
            fresh(engine.Status(engine.NOTHING, detail="llama.cpp is not built yet: boswas ai setup", steps=(
                "boswas dev setup ai   (the tools to build llama.cpp)", "boswas ai setup",
                "boswas ai pull qwen2.5-coder-1.5b")))

        def starting() -> None:
            fresh(engine.Status(engine.STARTING, model="boswas-ai-4b", own=True))

        def conversation() -> None:
            fresh(ready)
            made._drop_intro()
            made.thread.add(window.Question("What did my log say last, and can you install htop and git for me? "
                                            + LONG))
            made.busy = True
            made._working = made.thread.add(window.Working())
            made._text(made.number, "I'll look at the log first. " + LONG)
            call(0, "read_log", {"lines": 30}, "read_log lines=30", "read", "ok", LOG)
            call(1, "read_log", {"unit": "cups.service"}, "read_log unit=cups.service", "read", "failed",
                 "journalctl failed (code 1): No journal files were found in " + LONG)
            call(2, "admin_operation", {"operation": "apt-install", "arguments": ["htop"]},
                 "admin_operation apt-install htop", "admin", "refused",
                 "The operation did not run: the person did not give the administrator's password.", approval="asked")
            call(3, "admin_operation", {"operation": "apt-upgrade"}, "admin_operation apt-upgrade", "admin", "runs",
                 "Asked to stop (the request was cancelled), but it runs on: it cannot be stopped at this point. "
                 "What it does is not undone.", approval="plan")
            plan = {"steps": [{"operation": "apt-refresh"}, {"operation": "apt-install", "arguments": ["git"]},
                              {"operation": "install-file", "arguments": [LONG, "/etc/boswas-example.conf"]}],
                    "reason": "the tools for development, and the configuration you asked for", "minutes": 30}
            shown = f"approve a plan: apt-refresh; apt-install git; install-file {LONG} /etc/boswas-example.conf"
            call(4, "approve_plan", plan, shown, "admin", "running")
            made._approval(made.number, {"shown": shown})
            made._sync()

        def long_result() -> None:
            conversation()
            made._receipts[0]._toggle()                      # "Show all"

        def answered() -> None:
            fresh(ready)
            made._drop_intro()
            made.thread.add(window.Question("How do I reload the firewall?"))
            reply = made.thread.add(window.Reply())
            reply.prose.set_text("Reload the firewall with:\n```\nsudo nft flush ruleset && sudo nft -f "
                                 "/etc/nftables.conf\n```\n" + "It reads the rules again. " * 12)
            made.thread.add(window.Notice("warning", "[Boswas OS] Read this before you run it:",
                                          "- `nft flush ruleset` empties the firewall: nothing is filtered until its "
                                          "rules are loaded again."))
            made.thread.add(window.Notice("neutral", "Stopped", "Boswas AI will not remember this question. What the "
                                                                "receipts above say has happened."))
            made.say("info", "Boswas AI cannot answer yet: The model is stopped.")

        def offline() -> None:
            fresh(engine.Status(engine.OFFLINE, model="boswas-ai-4b", own=True, detail=(
                "The model's server ended (exit -9); its own messages are in /home/someone/.local/share/boswas/ai/"
                "assistant-server.log")))
            made._drop_intro()
            made.thread.add(window.Question("Is my firewall on?"))
            made.thread.add(window.Notice(
                "danger", "The model did not answer", "The model's server at http://127.0.0.1:8080/v1 did not "
                "answer: the reply ended before it was complete\nBoswas AI will not remember this question."))

        def failed() -> None:
            fresh(engine.Status(engine.FAILED, model="boswas-ai-4b", own=True, detail=(
                "The model's server stopped as it started (exit 1); see /home/someone/.local/share/boswas/ai/"
                "assistant-server.log")))

        def missing() -> None:
            fresh(ready)
            made._boot_failed(engine.Missing(engine.NOT_INSTALLED))

        def may() -> None:
            fresh(ready)
            made.navigation.set_current(window.MAY)

        def told() -> None:
            fresh(ready)
            made.told.show_text(engine.context_text(made.conversation.context()))
            made.navigation.set_current(window.TOLD)

        def long_name() -> None:
            fresh(engine.Status(engine.READY, model="/srv/models/" + LONG.rsplit("/", 1)[-1]))

        return {"no model": no_model, "starting": starting, "running": lambda: fresh(ready), "a long name": long_name,
                "conversation with receipts": conversation, "a long result": long_result,
                "answered with a notice": answered, "offline with an error": offline, "failed": failed,
                "what it may do": may, "what it was told": told, "the engine missing": missing}

    class FitTest(layoutcheck.FitTests, layoutcheck.FollowTests, support.Case):
        fit_sizes = (layoutcheck.SMALLEST, (1100, 760))
        fit_known = KNOWN

        def fit_window(self):
            return opened(self)

        def fit_states(self, made):
            return states(made)

        def fit_settle(self, made) -> None:
            testing.process()

        # For the change of the text size, the states that differ in what they lay out. The others show the
        # same rows, cards and notices with other words: the model starting, a long name, a long result,
        # offline, failed, the engine missing.
        FOLLOW = ("no model", "running", "conversation with receipts", "answered with a notice", "what it may do",
                  "what it was told")

        def follow_states(self, made):
            shows = states(made)
            return {name: shows[name] for name in self.FOLLOW}

        def follow_person(self, made):
            """What a person has done when the text size changes: half a message typed, with a word selected."""
            made.composer.setPlainText("Is my firewall on, and since")
            cursor = made.composer.textCursor()
            cursor.setPosition(6)
            cursor.setPosition(14, cursor.MoveMode.KeepAnchor)
            made.composer.setTextCursor(cursor)
            composer, thread = made.composer, made.thread
            return lambda: (made.composer is composer, made.thread is thread, composer.toPlainText(),
                            composer.textCursor().selectedText(), made.navigation.current())

    class StatesTest(support.Case):
        """The states of the layout test are states the window has: each shows what it is named after."""

        def test_the_states_show_what_they_are_named_after(self):
            made = opened(self)
            shows = states(made)
            seen = {}
            for name, show in shows.items():
                show()
                testing.process()
                seen[name] = (made.strip.model.title.text(), [type(block).__name__ for block in made.thread.blocks()],
                              made.navigation.current())
                self.shot(made, "state-" + name.replace(" ", "-"))
            self.assertEqual(seen["no model"][:2], ("Boswas AI is not set up on this computer yet", ["Setup"]))
            self.assertEqual(seen["running"][:2], ("boswas-ai-4b is running", ["EmptyState"]))
            self.assertEqual(seen["starting"][0], "Starting boswas-ai-4b\u2026")
            self.assertEqual(seen["offline with an error"][:2], ("The model is offline", ["Question", "Notice"]))
            self.assertEqual(seen["failed"][0], "The model could not be started")
            self.assertEqual(seen["the engine missing"][:2], ("Boswas AI cannot run here", ["Setup"]))
            self.assertEqual((seen["what it may do"][2], seen["what it was told"][2]), (window.MAY, window.TOLD))
            shows["conversation with receipts"]()
            testing.process()
            self.assertEqual([receipt.word.text() for receipt in self.receipts(made)],
                             ["Done", "Failed", "Refused", "Still runs", "Waiting for you"])
            self.assertTrue(made.stop_button.isVisible())
            self.assertTrue(self.receipts(made)[0].more.isVisible())
            self.assertTrue(self.receipts(made)[4].allow.isVisible())
            self.assertRegex(made.strip.access.detail.text(), r"^Until .*; then off\.$")
            made.busy = False                                # nothing of the test's own making is left to end
