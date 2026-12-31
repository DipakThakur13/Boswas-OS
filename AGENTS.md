# AGENTS.md: working on the Boswas OS repository

For AI coding agents (Claude Code, Gemini CLI, Codex and others) and the people who run them. People start with
`README.md` and `CONTRIBUTING.md`; this file adds what an agent needs to change the code without breaking it.
On a running Boswas OS, the device has its own guide for agents: the connector's resource `boswas://guide`
(ADR-0093).

## What this is

A Debian 13 (trixie) company desktop, built as a live-build ISO. Debian is upstream: Boswas changes live in
Boswas packages, drop-ins and configuration, never in edited Debian files (CONTRIBUTING.md, rule 1).

| Path | What |
|---|---|
| `packages/boswas-*` | The Debian packages, each with its `debian` folder, its code and its tests |
| `packages/boswas-desktop`, `packages/boswas-bootsplash` | Rust workspaces: compositor, shell, design system; boot screen |
| `packages/boswas-control-center` | Settings and Boswas Store (Python, PySide6) |
| `packages/boswas-sysops` | The only privileged helper: every change as root goes through it, under polkit |
| `packages/boswas-cli` | `boswas`: status, `agents`, `mcp` (the Agent Connector), `sandbox`, `dev` |
| `packages/boswas-apps` | The system applications (Files, Terminal, Text Editor...) |
| `desktop/` | The design system: tokens, Qt toolkit (`desktop/ui/qt/boswas_fluent`), icons, fonts, branding |
| `control-plane/` | The company server: device policy, enrollment, dashboard |
| `config/live-build`, `build/` | The image: package lists, hooks, boot menu, build scripts |
| `docs/architecture/decisions.md` | The ADRs: why things are as they are. Read the one for what you change |
| `docs/architecture/platform-contracts.md` | Interfaces between components, sysops' operations among them |
| `tests/` | Static checks, package, ISO, security and boot tests |

## Testing

The full suites run in the builder container (root, C locale, umask 0022, not a live system):

```sh
./test.sh --packages-only      # static checks, package builds, lintian, every unit test
./build.sh && ./test.sh        # the image, then everything including the QEMU boot test
```

While working, run the suite of what you changed:

```sh
cd packages/boswas-sysops && python3 -B -m unittest discover -s tests       # any Python package
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests         # Qt suites (Control Center, desktop/ui/qt)
cd packages/boswas-desktop && cargo test --locked --workspace               # Rust: 1.85, Debian 13's
bash tests/static/test_sources.sh                                           # static checks of the whole tree
tests/desktop/screens.py OUT                                                # pictures of the real desktop, headless (not as root)
boswas dev test --project packages/boswas-cli --json                        # on Boswas OS: finds and runs it
```

`tests/unit/test_units.sh` has the exact invocation of every suite (boswas-apps runs one suite per application).

Run outside the container, a few tests depend on the environment: a non-C locale, a umask of 0002, running as
a normal user, or running on a live system. If a test fails before your change too, say so; do not "fix" the
test to match your machine.

## Rules that are easy to break

- **Privileges.** Nothing runs as root except through `boswas-sysops` (pkexec, one polkit action per operation)
  or `agent-root`. No shell, no `os.system`, only allowlisted programs by absolute path
  (`packages/boswas-sysops/boswas_sysops/runner.py`). A new operation needs, in `packages/boswas-sysops`:
  - its entry in `OPERATIONS` (`packages/boswas-sysops/boswas_sysops/cli.py`);
  - an action in **both** `packages/boswas-sysops/data/com.boswas.sysops.policy` and
    `packages/boswas-sysops/data/com.boswas.agent.policy`;
  - `CONTRACT_OPERATIONS` in `packages/boswas-sysops/tests/test_policy_safety.py`;
  - a row in `docs/architecture/platform-contracts.md`;
  - an entry in `packages/boswas-sysops/man/boswas-sysops.8`.

  The tests check that these agree.
- **No passwordless root.** Never add `NOPASSWD`, a polkit rule that returns YES, or a setuid program (ADR-0087).
- **AI agents never get secrets.** No recovery keys and no passwords. `recovery-key-show` and `realm-join` are
  refused to agents (ADR-0088). Nor may an agent hold security updates back: `update-pause` is refused to agents
  (it has no action in the agents' polkit policy), `update-resume` is not (ADR-0103).
- **The agents' policy fails closed (ADR-0100).** The device's policy for AI agents (`agents.conf`, installed in
  /etc/boswas from `packages/boswas-sysops/data/agents.conf`) is read by two parsers with the same rules,
  `packages/boswas-cli/boswas_cli/agents.py` (the person's side, which says what is wrong) and
  `packages/boswas-sysops/boswas_sysops/agentpolicy.py` (root's side, which decides): change them together. What
  the file does not say is not allowed; a file that cannot be relied on allows nothing. Commands as root ship off.
- **The connector trusts nothing it is sent.** In `packages/boswas-cli/boswas_cli/mcp.py`, a new tool gets a
  schema with `additionalProperties: false` and a `maxLength` on every text (the tests check it), and a failure of
  what it started is raised as `ToolError(..., ran=True)`, never returned as text.
- **A new tool gets the lowest level that is true of it (ADR-0101).** `read` only looks; what starts or opens
  something for the person is `interact`; what changes the system is `admin`. A tool that runs a program runs it
  through `Connector._program`, so that it stops when the person turns the access off. What hands on text that
  other programs wrote (a log, a file) goes through `_filtered` and needs a consent of its own, as `read_log` has.
- **Qt with PySide6 6.8.** Do not install an application-wide Python event filter: it crashes on Qt Quick items.
  Per-widget work goes through `boswas_fluent.polish.PolishingStyle` (`desktop/ui/qt/boswas_fluent/polish.py`).
  An icon engine written in Python becomes an icon only through `boswas_fluent.icons.engine_icon`, and its
  `clone()` returns `keep_for_qt(...)`: PySide6 otherwise deletes an engine that Qt still shares, and the program
  crashes when it ends (ADR-0103).
- **Text from outside is text (ADR-0103).** The toolkit shows every tool tip as plain text, as its labels do: a
  file's name or a command line cannot make itself markup. Write no markup into a tool tip and escape nothing
  for one.
- **Text grows (ADR-0102).** A window has to hold at 1024 by 720 and at 200 % text: no fixed pixel height or width
  around text (take them from the toolkit's `grown` and `scaled`), and a layout test with the application's suite
  (`desktop/ui/qt/boswas_fluent/layoutcheck.py`; a finding that is left is written into the test with its reason).
  The text size can change under an open window: a widget that keeps a size or a font it took from the theme takes
  it again in `fluent_text_size_changed()`, and the layout test has `layoutcheck.FollowTests` too (ADR-0103).
- **The guide follows the system (ADR-0102).** Boswas Docs explains every feature to the person who uses it. A new
  application gets a chapter, and a renamed page of Settings or a changed shortcut is changed there too
  (`packages/boswas-apps/boswas_apps/docs/guide`); the guide's tests check every link against the tree and fail
  for an application without a chapter. What the system does not do is said in its chapter "What is not there yet".
- **Keys are the session's (ADR-0103).** The input-method and virtual-keyboard protocols are offered only to
  programs the compositor starts itself. Only the system's files name the input method; it is never started on the
  login screen, gets no key while the session is locked and is not turned on for a password field
  (`packages/boswas-desktop/crates/boswas-compositor/src/inputmethod.rs`). A key of the shell's on-screen keyboard
  takes the way of a real key. Keep all of this when you touch the key path; its tests are
  `packages/boswas-desktop/crates/boswas-compositor/tests/input_method.rs`. The lock screen and the login screen
  draw their own on-screen keyboard and type inside their own process, never through a virtual keyboard: what one
  sends while the session is locked stays dropped, and a key of a password does not show that it is down
  (ADR-0104, `packages/boswas-desktop/crates/boswas-shell/tests/signin.rs`).
- **What the person opened (ADR-0103).** An application adds a file it opened for the person to the shared list of
  recent files through `boswas_fluent.recent` on its worker, never by writing the list itself: the module keeps to
  the person's switch and leaves hidden and temporary files out.
- **Only a person presses Run (ADR-0105).** In Boswas AI's window a command of an answer runs in a small terminal
  after the person's press on that command, never by the model, a timer or a setting. What is shown is what runs
  (`packages/boswas-apps/boswas_apps/assistant/jobs.py` refuses characters that cannot be seen), and the output
  reaches the model only in a message the person sends. The connector gets no tool for it.
- **The look is one palette (ADR-0106).** Colours come from `desktop/ui/tokens.json` (Platinum Lilac: the ramps
  `lilac`, `frost` and `onyx`), never from a literal. The accent has two roles: `accent` is a light **fill** with
  `on-accent` (Carbon Black) on it, and `accent-text` is the accent as **ink** (a link, a focus ring, a mark, a
  slider's filled part). Do not write text or draw a thin mark in `accent`, and do not put the text colour on an
  accent fill. A pressed accent stays a light fill (hover mixed with `on-accent` by 14 %), by one rule in the Qt
  toolkit and in `packages/boswas-desktop/crates/boswas-ui/src/tokens.rs`: change them together.
- **The mark is one drawing (ADR-0106).** `desktop/branding/boswas-os-mark.svg` is written by
  `desktop/branding/tools/build_mark.py`: a view box of 256, exactly two paths, the back arch then the front one,
  flat fills. The boot screen's `build.rs`, the shell and the icon generator read it and stop on anything else.
- **Other vendors keep their own icons (ADR-0106).** No icon pack of Boswas names, aliases or stands in for an
  application of another vendor, and a Boswas application asks for its icon under its own name (`boswas-clock`),
  not a generic one. The icons are generated: change `desktop/icons/tools/build_prism.py`, run it, then
  `desktop/icons/tools/build_icons.py` (the earlier packs are written from the same drawings), and paste
  `--table` into the README; the tests fail for a file that was edited by hand.
- **Frames are the display's (ADR-0106).** No code assumes 60 Hz. An animation is a function of the time since it
  began, drawn once per frame callback; the shell keeps no timer for frames, and a transition's only deadline is
  its end. Durations come from the `motion` tokens (120, 180, 240 ms), and reduced motion turns every one off.
  `packages/boswas-desktop/tools/frame_cost.py` measures what a change costs against the 8.33 ms of 120 Hz.
- **Rust 1.85.** `rust-version = "1.85"`; code and dependencies must build with Debian 13's toolchain.
- **New packages in the image** go into `docs/architecture/package-manifest.md`, with the reason.
- **Version bumps** touch `config/boswas/release.conf`, every package's Debian changelog and
  `packages/boswas-cli/boswas_cli/__init__.py`; `test.sh` checks them.
- **Files** are UTF-8 and LF-only; the static checks refuse CRLF (boswas-sysops' tests also refuse invisible
  characters).

## Decisions and documentation

- A significant change gets an ADR at the end of `docs/architecture/decisions.md`, numbered after the last one.
  It covers the problem, the decision, and what was tested and what was not, on which hardware.
- Update the man page (`packages/*/man/`) and the docs a change touches in the same commit.
- Commit messages: an imperative summary with the area first (`sysops: ...`, `agents: ...`), then what changed
  and why (CONTRIBUTING.md).

## On a Boswas OS device

- `boswas agents` shows what agents may do here (off, read, interact, admin; the log apart), and the person
  changes it. `boswas mcp` is the Agent Connector (tools and `boswas://` resources).
- Run yourself in `boswas sandbox run -- <agent>`: the system is read-only and only the project is writable.
  `boswas sandbox undo` puts the project back.
- To try a desktop program, use your own invisible desktop: `boswas desktop start`, `boswas desktop run --
  PROGRAM`, then `tree --json` (elements with their actions and places), `press PATH`, `click X Y`,
  `type TEXT`, `key COMBO`, `screenshot`, and `stop`. It never shows or touches the person's screen.
- Several admin changes for one task: ask once with the connector's approve_plan (every step listed, with a
  reason), then call admin_operation for each step exactly as listed.
- `boswas dev doctor --json` says what is installed; `boswas dev setup PRESET` installs a language's tools.
- In a live session, everything outside a pushed git commit is lost at reboot.
