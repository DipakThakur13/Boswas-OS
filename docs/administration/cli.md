# Boswas command-line tools

`boswas`, `boswas-info` and `boswas-status` are installed by `boswas-cli`;
`boswas-winapp` by `boswas-compat`; `boswas-device` by `boswas-device-agent`
(see below). The Control Plane's `boswas-cp` runs on the server
([control-plane.md](../device-management/control-plane.md)). The `boswas` commands are
**read-only**,
work offline, and never print credentials, tokens or key material.

```
boswas [--json] <command> [<action>]
boswas-info   [--json]     # = boswas info
boswas-status [--json]     # = boswas status
```

`--json` may be placed before or after the command.

## Commands

| Command | Shows |
|---------|-------|
| `boswas info` | OS name, version, build ID, channel, Debian base and codename, architecture, kernel, desktop (`Boswas Desktop <version>`, the version of the package `boswas-desktop`; `KDE Plasma <version>` on an image built on Plasma), hostname, boot mode and Secure Boot state, live or installed, device ID, enrollment, compliance summary |
| `boswas status` | All posture checks with PASS/WARN/FAIL/INFO/UNKNOWN |
| `boswas diagnostics [--save [FILE]] [--lines N]` | A report for whoever helps with a problem (ADR-0102): the version and kind of the system, the posture checks, the versions of the Boswas packages, the kind of hardware, and the warnings and errors of this start from the log (200 lines, at most 500). Printed, it is the preview and nothing is written; `--save` writes exactly that text to a new file of the person's (mode 0600, default `~/boswas-diagnostics-DATE-TIME.txt`; an existing file or a link is never written to). Nothing is sent anywhere. Taken out first, and counted: what looks like a credential or an e-mail address (the Agent Connector's patterns), the person's name (`USER`), their home folder (`~`), the device's name (`HOST`) and hardware addresses (`MAC`); serial numbers and the device ID are never collected; network addresses stay, and the report's first lines say so |
| `boswas security status` | Security checks only |
| `boswas device status` | Device ID, enrollment, Control Plane and policy version (from the device agent; `/etc/boswas/device.conf` as fallback), profile and certificate reference, the agent's device state and connection, and a non-sensitive hardware summary (no serial numbers) |
| `boswas policy status` | Policy state: the version of the signed Control Plane policy applied by the device agent, or unmanaged |
| `boswas update status` | Update channel, repository, automatic security updates (or that they are paused, and until when), package list age |
| `boswas version` | CLI version |
| `boswas hwreport [-o DIR] [--include-serials] [--checklist]` | The hardware certification report of this computer (ADR-0072): see [below](#boswas-hwreport-hardware-report) |
| `boswas agents [status\|off\|read\|interact\|admin] [--for TIME]`, `boswas agents logs [on\|off\|preview]` | What AI agents may do on this device (ADR-0078, ADR-0101): see [below](#ai-agents-boswas-agents-and-boswas-mcp) |
| `boswas mcp` | The Boswas Agent Connector: an MCP server on standard input and output, which an AI agent starts (ADR-0078) |
| `boswas ai doctor\|setup\|models\|pull NAME [--from FILE]\|serve [NAME]` | Language models on this computer: what the hardware can run, the pinned llama.cpp build, the verified downloads (or a model file that is here already, verified the same way), and a server on 127.0.0.1 (ADR-0094) |
| `boswas ai chat [NAME]`, `boswas ai ask QUESTION...` | Boswas AI, the assistant that runs on this computer (ADR-0099): see [below](#boswas-ai-boswas-ai-chat-and-boswas-ai-ask) |
| `boswas app list` | Reserved for the Boswas Store (Milestone 6). Exits 69 |
| `boswas winapp ...` | Runs `boswas-winapp ...` (passes `--json`). Exits 69 if `boswas-compat` is not installed |

### Example

Captured by the automated boot test, in the live session of build
`BOS-1.0~alpha1-20261004T004726Z` (a QEMU VM booted via BIOS, without a TPM):

```
$ boswas-info
Boswas OS
Version:      v3 Alpha (3.0~alpha1)
Build:        BOS-1.0~alpha1-20261004T004726Z
Channel:      dev
Base:         Debian 13.7
Codename:     trixie
Architecture: amd64
Kernel:       6.12.111+deb13-amd64
Desktop:      Boswas Desktop 1.0~alpha3
Hostname:     boswas-device
Boot:         BIOS
Session:      live (not installed)
Device ID:    not assigned
Enrollment:   unenrolled
Compliance:   COMPLIANT_WITH_WARNINGS (5 pass, 3 warn, 0 fail, 0 unknown)

$ boswas-status
  CHECK               STATUS   DETAIL
  Secure Boot         WARN     legacy BIOS boot; Boswas OS is UEFI-first
  TPM                 WARN     no TPM detected
  Disk encryption     INFO     live session: read-only image with RAM overlay, nothing is persisted
  Firewall            PASS     nftables.service active (Boswas baseline ruleset)
  AppArmor            WARN     enabled in kernel; profiles not loaded in the live session (Debian skips them on live media)
  Audit logging       PASS     auditd.service active (Boswas audit rules)
  SSH server          PASS     not installed (no inbound remote access)
  Root account        UNKNOWN  run as root to check
  Repository trust    INFO     live session: only the boot medium's package pool is unsigned (removed at install)
  Screen lock         PASS     automatic lock after 10 min idle, enforced
  USB storage policy  INFO     mode=allow (framework only; enforcement not implemented in v3 alpha)
  Security updates    PASS     automatic security updates enabled; package lists 0 day(s) old
  Boswas agent        INFO     not installed in v1 alpha (device agent arrives in Phase 4)
  Enrollment          INFO     unenrolled
```

On an installed device booted with UEFI and Secure Boot on TPM 2.0
hardware, whose disk the TPM unlocks (ADR-0070), Secure Boot, TPM,
AppArmor, disk encryption and repository trust are all expected to report
PASS.

Some checks need root. For example, `root-account` reads `/etc/shadow`:
run `sudo boswas status` for the complete picture. Without root, those
checks report UNKNOWN and are not scored.

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success. For status commands, no check failed |
| 1 | At least one posture check FAILed (`NON_COMPLIANT`) |
| 2 | Usage error |
| 69 | Command not available: planned for a later milestone, or its package is not installed |
| 70 | Internal error |

## JSON

Every document carries `"schema": "boswas-cli/1"`, `"command"` and
`"generated_at"` (UTC). Example (`boswas --json status`, shortened):

```json
{
  "schema": "boswas-cli/1",
  "command": "status",
  "generated_at": "2026-10-04T08:00:00Z",
  "compliance": {"state": "COMPLIANT_WITH_WARNINGS", "pass": 8, "warn": 1, "fail": 0, "unknown": 0,
                 "basis": "local self-assessment against the Boswas OS v3 alpha baseline (not attested)"},
  "checks": [
    {"id": "firewall", "category": "security", "title": "Firewall", "status": "PASS",
     "detail": "nftables.service active (Boswas baseline ruleset)", "scored": true}
  ]
}
```

Check IDs are stable:

| Category | Check IDs |
|----------|-----------|
| Security | `secure-boot`, `tpm`, `disk-encryption`, `firewall`, `apparmor`, `audit`, `ssh-server`, `root-account`, `apt-trust`, `screen-lock`, `usb-policy`, `winapp-confinement`; since ADR-0069 `kernel-hardening`, `password-policy`, `ssh-hardening`, `core-dumps`, `time-sync`, `wine-direct`, `edr` |
| Updates | `updates` |
| Management | `agent`, `enrollment` |

`updates` passes while automatic security updates are on and the package
lists are at most seven days old. It is a warning when they are off, when
the lists are older, and for as long as automatic updates are paused in
Settings > Boswas Update: `automatic security updates paused until
2027-01-12; resume them in Settings > Boswas Update`. The pause ends by
itself on that day (boswas-sysops(8)).

### `screen-lock`

`screen-lock` reports the lock policy of the native Boswas desktop. It reads
the compositor's system configuration the way `boswas-compositor` merges it
(`/usr/share/boswas/compositor/compositor.toml`, then
`/etc/boswas/compositor.toml`): `[lock] idle_seconds` and `[policy]
lock_idle_max_seconds`. A user's own file is not read, because it can only
shorten the timeout.

| Result | Meaning |
|--------|---------|
| PASS, "automatic lock after 10 min idle, enforced" | A timeout is set and the policy caps it: users cannot lengthen or disable it |
| WARN, "... but users may turn it off" | A timeout is set, but `lock_idle_max_seconds = 0` removes the cap |
| WARN, "automatic screen lock is turned off" | `idle_seconds = 0` and no cap |
| WARN, "Boswas screen lock policy not installed" | Neither the compositor's configuration nor (on a Plasma image) the KDE lock policy was found |

The check describes the configured policy, not the running session. The
compositor also locks before suspend and hibernate, and keeps the session
locked if the lock screen crashes; `boswas-compositor --send lock` locks a
running session from a script.

### `secure-boot`, `tpm`, `disk-encryption` (ADR-0070)

They read world-readable files root writes, each used only when root owns
it and nobody else may write it: `/var/lib/boswas/disk/state.json`
(`boswas-sysops`), `/var/lib/boswas/agent/recovery-key-escrow.json` (the
device agent) and `/var/lib/boswas/agent/managed-security.conf` (the
signed policy).

| Check | Result |
|-------|--------|
| `secure-boot` | PASS when enabled. WARN when off, in legacy BIOS mode, or (UNKNOWN) when the variable cannot be read; **FAIL** for all three on an installed system whose signed policy sets `REQUIRE_SECURE_BOOT="yes"` (the device is `NON_COMPLIANT`). Unmanaged devices and the live session stay at WARN |
| `tpm` | PASS when a TPM 2.0 unlocks the system disk (detail: the PCRs and bank). WARN without a TPM 2.0, with a TPM that is not used for the disk ("set up to unlock the disk at the next start" right after the installation), and when the last start needed the recovery key ("seal the protector again"). INFO in the live session |
| `disk-encryption` | PASS on LUKS2; the detail names the protectors ("TPM (PCR 7), recovery key 1A2B3C4D (escrowed 2026-12-06), 1 passphrase"). WARN on LUKS1, without a recovery key, and on an enrolled device whose key is not escrowed yet. FAIL when `/` is not encrypted. INFO in the live session |

Only the status of each check reaches the Control Plane, not its detail.

### `winapp-confinement`

`winapp-confinement` reports whether the `boswas-winapp` AppArmor profile is
loaded in enforce mode. It reads `/sys/kernel/security/apparmor/profiles`,
which only root can read:

| Situation | Result |
|-----------|--------|
| `boswas-compat` not installed | INFO, unscored |
| Run without root | UNKNOWN, unscored |
| Profile loaded in enforce mode | PASS |
| Profile in complain mode, or not loaded on an installed system | WARN. Windows applications refuse to start in that case |
| Live session | INFO: Debian does not load AppArmor profiles on live media |

### The benchmark's checks (ADR-0069)

What `docs/security/benchmark.md` maps to the CIS sections. Each reads
configuration and kernel state only.

| Check | PASS | Otherwise |
|-------|------|-----------|
| `kernel-hardening` | Every kernel parameter of `/usr/lib/sysctl.d/60-boswas-hardening.conf` is in effect | WARN lists those that differ |
| `password-policy` | pwquality: at least 12 characters and 2 classes, `enforce_for_root`, `pam_pwquality` in `common-password` | WARN names what is weaker |
| `ssh-hardening` | No SSH server, or one with no root login, no passwords, no keyboard-interactive login, no X11 forwarding and at most 4 tries (the first value of each keyword counts, as for sshd) | FAIL for root, password or empty-password logins; WARN for the rest |
| `core-dumps` | `fs.suid_dumpable = 0` | WARN |
| `time-sync` | systemd-timesyncd, chrony, ntpsec, ntp or openntpd is active | WARN |
| `wine-direct` | The `boswas-wine-direct` AppArmor profile is enforcing (as root). Its text says what that guards: Wine's loaders started directly (wine, a script, the runner outside its sandbox) stop at once; this stops casual use, not a determined user, since Wine started through the dynamic loader, in a user namespace or from a copy is not blocked | WARN when `DIRECT_WINE="allow"`, the profile is not loaded or not enforcing, or `/run/boswas-winapp` exists outside the sandbox; INFO without Wine or in the live session; UNKNOWN without root |

### `edr`

Whether the endpoint detection and response agent the organisation
requires is installed and running (`docs/security/edr.md`). The
requirement is `REQUIRED_EDR` of the signed Control Plane policy
(`/var/lib/boswas/agent/managed-security.conf`, which must be a root-owned
file no one else may write) or, on an unmanaged device, of
`/etc/boswas/edr.conf` (shipped empty): `mdatp`, `wazuh-agent`,
`falcon-sensor` or any systemd service name.

| Situation | Result |
|-----------|--------|
| Nothing required | INFO, unscored (a known agent that runs is named) |
| The required agent's unit is installed and active | PASS |
| Required, but not installed, not active, an invalid name, or an untrusted managed file | FAIL: the device is `NON_COMPLIANT` |
| systemd is not running | UNKNOWN |

## AI agents: `boswas agents` and `boswas mcp`

AI agents (Claude Code, Gemini CLI, Codex and any other MCP client) work with
Boswas OS through the **Boswas Agent Connector**, `boswas mcp`, a Model
Context Protocol server the agent starts as the person who runs it
(ADR-0078). It is **off until the person turns it on**:

| Command | Effect |
|---------|--------|
| `boswas agents` | What agents may do now, and how to connect one |
| `boswas agents off` | Nothing: every tool is refused |
| `boswas agents read` | Look: the device's state (status, hardware, applications). Nothing is started or changed |
| `boswas agents interact` | Also act on the desktop as you could: start applications and open Settings pages (`open_application`, `open_settings`); nothing changes the system (ADR-0101) |
| `boswas agents admin` | Also ask to change the system: `admin_operation` (boswas-sysops' operations) and, only where the device's policy says `ROOT_COMMANDS="allow"`, `run_root_command` (a command as root). Each asks for the administrator's password in the desktop's prompt, which shows what will run; a root command asks every time |

Three more things are yours to decide (ADR-0101):

| Command | Effect |
|---------|--------|
| `boswas agents LEVEL --for TIME` | The choice ends by itself after TIME (`30m`, `2h`, `1d`; a minute to 30 days). After it agents are off, and `boswas agents` says when it ended |
| `boswas agents logs preview` | Shows what an agent would be given of your log: its last lines (`--lines N`, default 50) with what looks like a credential or an address left out. Names, host names and file names stay |
| `boswas agents logs on` / `off` | Whether agents are given your log at all. Off until you turn it on, whatever the level: what programs wrote there goes to the agent's vendor. `read_log` is refused until then and tells the agent how you can allow it |
| `boswas agents off` | Also stops what an agent has running at that moment (below) |

The choice is kept in `~/.config/boswas/agents.json` (`access`, `until`,
`logs`). The device policy
`/etc/boswas/agents.conf` (`AGENTS="allow|interact|read|deny"`,
`ROOT_COMMANDS="allow|deny"`) is the most anyone may choose there; an
organisation sets it (also from the Control Plane, which can only limit).

The policy says what is allowed, and what it does not say is not
(ADR-0100):

| The device's file | Agents may |
|-------------------|------------|
| As shipped: `AGENTS="allow"`, `ROOT_COMMANDS="deny"` | Read, and with admin access ask for boswas-sysops' operations; no command as root |
| `ROOT_COMMANDS="allow"` written by the device's administrator | Also ask for commands as root |
| Missing, or without `AGENTS` | Read, nothing more |
| Not reliable: a line that is neither a comment nor `KEY="value"`, a value a setting does not have, a setting made twice, not UTF-8, unreadable | Nothing. `boswas agents` says which line is wrong |

Commands as root are off as shipped because the password prompt is the
person's consent to a command, not a limit on what the command does.

Connecting an agent (each needs its own account with its vendor, and sends
what the tools return to that vendor):

    claude mcp add boswas -- boswas mcp                 # Claude Code
    # Gemini CLI, ~/.gemini/settings.json:
    "mcpServers": {"boswas": {"command": "boswas", "args": ["mcp"]}}
    # Codex, ~/.codex/config.toml:
    [mcp_servers.boswas]
    command = "boswas"
    args = ["mcp"]

The tools, by level: with read access `system_info`, `system_status`,
`hardware_report` (no serial numbers), `list_applications` and, where you
allowed your log, `read_log` (at most 500 lines, a unit, a priority); with
interact access also `open_application` and `open_settings`; with admin
access also `admin_operation` and, where the policy allows it,
`run_root_command`. No tool hands an agent a secret:
`recovery-key-show` and `realm-join` and the `--key-on-stdin` form are
refused (the person does those in Settings). Nor does an agent hold
security updates back: `update-pause` is refused (the person pauses
updates in Settings > Boswas Update), `update-resume` is not. Every call (tool, arguments,
outcome; never its output) is kept for the person in
`~/.local/state/boswas/agent-calls.jsonl`; every admin operation and root
command is also a line of `/var/log/boswas/sysops.log`.

What the connector is sent is not trusted, and what it hands on is bounded
and filtered (ADR-0100):

- A message is one line of at most 1 MiB, a batch at most 50 messages. What
  is not a JSON-RPC request gets an error, a tool's arguments are checked
  against its schema before anything runs, and a fault inside one request
  is that request's error: nothing a client sends ends the connector.
- A result with `isError` says that the call was refused or that what it
  started failed. A command as root that ended with another code than 0, or
  was stopped at its time limit, is a failure, with its output; so is one
  whose result cannot be read (it may have run).
- A program's output is read as it comes and only its last 256 KiB are
  kept. What looks like a credential in a log or a command's output (a
  password or token setting, an `Authorization` header, a URL's user and
  password, a key, a password hash, a recovery key) and e-mail addresses
  are left out, with a line (or `left_out` in a root command's result)
  saying how many. Output that is JSON is read first and its texts are
  filtered as they are. This catches the usual shapes; it is not a
  guarantee that no secret passes.
- The record's outcome is `ok`, `refused: ...` (nothing was started) or
  `failed: ...` (something was started and failed). Its fields are cut to
  size before they are written, so every line is one JSON object, and
  credentials in the arguments are left out. At 4 MiB the file is put aside
  as `agent-calls.jsonl.1`. A record that cannot be written is said on the
  connector's standard error and in `boswas://agents/access`.
- `open_settings` and `open_application` start the program in a session of
  its own and do not wait for it to be closed.

Stopping what runs (ADR-0101). While a call runs, the connector reads your
choice again every second. When it no longer covers the tool (`boswas agents
off`, the taskbar's agent mark, a lower level, a choice that ended), or the
agent takes its request back (`notifications/cancelled`), what the call
started is stopped: a program of yours directly, and so the password
dialog (nothing runs when the request is taken back before you answered);
root's helper by a line `cancel` on its input, which `agent-root` obeys at
once (the command and everything in its session end) and `boswas-sysops`
at the next point where its operation can stop safely (a package
installation is never cut in the middle). A request that was taken back is
not answered. What is said is what happened:

| The record's outcome | What happened |
|----------------------|---------------|
| `stopped: ...` | It was ended, or ended itself when asked. The result begins `Stopped:` |
| `ok (asked to stop: ...; it ran to its end)` | The change was made all the same |
| `asked to stop (...); it still runs` | Root's helper could not stop at that point and runs on; what it does is not undone |

A plan asked for through the connector lasts no longer than a choice made
with `--for`, and choosing a level below admin cancels it.

Who asked (ADR-0101). Each record carries `client`: the name the agent's
program gave for itself when it connected and the program that started the
connector (`claude-code 2.1 via claude`). It is what the client says, for
you to read, and not a proof.

Not covered: every program that runs as the person can use the connector at
the person's level and can read and change the person's own record and
choice (the protected record is `/var/log/boswas/sysops.log`), so the
levels are not a boundary between programs of one person. Run an agent you
do not trust in `boswas sandbox`. A helper that is asked to stop and cannot
at that point runs on; the result says so.

## Boswas AI: `boswas ai chat` and `boswas ai ask`

Boswas AI is the assistant of Boswas OS (ADR-0099): a language model that
runs on this computer answers in the terminal. Nothing leaves the
computer: the model is asked on 127.0.0.1 and nowhere else, and there is
no account and no network use. The same assistant has a window, Boswas AI
in Start (`boswas-assistant`, in `boswas-apps`): chats with a
receipt for every tool call, Stop, small terminals for the commands the
person chooses to run, the model's status, and what the assistant may do
and was told
([Boswas applications](../experience/README.md#boswas-applications),
`man boswas-assistant`). The window is this assistant with another face:
what is said below of the access, of changes and of the notices on
commands holds there too, with a question in the window in place of the
terminal's `[y/N]`. It needs the build and one model first
(ADR-0094):

    boswas ai setup                  # build llama.cpp, once
    boswas ai pull qwen3-4b          # a chat model, verified after the download
    boswas ai chat                   # talk to it
    boswas ai ask "is my firewall on?"

| Command | Effect |
|---------|--------|
| `boswas ai chat [NAME] [--port N]` | A conversation. It uses the model server on the port when one runs (`boswas ai serve`), else starts one for the conversation and stops it at the end. In it: `/new` starts a new conversation, `/access` shows what it may do, `/quit` or Ctrl+D leaves |
| `boswas ai ask QUESTION... [--port N]` | One answer on standard output, for a script or a quick question. With `--json`: the answer, the model and the tools it called. It may read the system and is never offered a tool that changes it |

**What it may do is what AI agents may do** on this device, chosen with
`boswas agents` (above): it works through the same Boswas Agent Connector
as every other agent, with the same checks and the same record.

| `boswas agents` | Boswas AI |
|---------|--------|
| `off` (the default) | Answers from what it knows and from the list of `boswas` commands; it cannot look at this computer, and says so |
| `read` | Also reads the device's state (status, hardware, applications, your log: the assistant runs on this device, so your log goes nowhere and needs no `logs on`) |
| `interact` | Also starts applications and opens Settings pages |
| `admin` | Also asks for changes. Each is shown in the terminal first (`Boswas AI wants to: ...  Allow it? [y/N]`); after `y`, the desktop asks for the administrator's password as for every agent. The steps of a plan you approved are not asked again in the terminal; anything else is |

The assistant is told which of the three holds, in words, with every
message, so a change made with `boswas agents` while a conversation goes
on counts from the next message. `boswas ai ask` cannot change the system
at any level, and there `admin` is told to it as `read`.

It never asks for a password or a recovery key, and no tool gives it one.
What a tool, a log or a file returns is data to it; should such text
talk it into asking for a change, the change is still shown to you, twice,
before it runs.

**A command it only writes down has no such check.** A model of this size
can be wrong about a command, and has offered one that erases a disk or
empties the firewall as if it were harmless. So when an answer holds a
command that destroys data or switches a protection off (formatting or
overwriting a disk, `rm -r` on `/` or the home folder, emptying or
stopping the firewall, stopping AppArmor or the audit log, `chmod 777`, a
script piped from the internet into a shell, switching off Secure Boot's
check, a `NOPASSWD` rule), the assistant adds what that command does:

    [Boswas OS] Read this before you run it:
    - `nft flush ruleset` empties the firewall: nothing is filtered until its rules are loaded again.

The same line is in the terminal's question when it asks to run such a
command as root, and `boswas ai ask --json` lists the notices as
`cautions`. It is a notice on a short list of commands, not a judgement
of the answer: every other command is yours to read.

**The model.** Without `NAME` it uses Boswas AI's own model when that is
downloaded, else the catalogue's Qwen3 4B or 8B, else any downloaded
model.

Boswas AI's own model is `boswas-ai-4b` in the catalogue: **a preview**, a
fine-tune of Qwen3.5 4B on examples of this assistant's work that nobody
has yet checked on a device. It calls the system's tools more reliably
than the model it was made from and answers in this assistant's form, but
on terminal questions it is no more accurate, and like every model of its
size it can invent a command or an option. Read a command before you run
it; its page (`BoswasGroup/Boswas-AI-4B-GGUF` on Hugging Face) lists what
its evaluation found. To get it (2.7 GB):

    boswas ai pull boswas-ai-4b

**A model from a file.** On a device without a network, a model of the
catalogue that was fetched elsewhere is installed from its file:

    boswas ai pull boswas-ai-4b --from /media/usb/Boswas-AI-4B-Q4_K_M.gguf

The file is copied and verified against the catalogue (size and SHA-256)
as a download is; another file is refused, and yours stays where it was.

A server the assistant starts
is bound to 127.0.0.1, answers one conversation at a time, and takes
requests only with a key made for that run, so a page in a browser cannot
use it; its own messages are in
`~/.local/share/boswas/ai/assistant-server.log`. On a computer without a
usable GPU the first answer takes a minute or more (the model is loaded,
and the prompt read, on the CPU).

**Trying it on a device.** From a checkout of this repository, as
yourself:

    bash tests/ai/on_device.sh prepare    # once: builds llama.cpp, downloads the model (2.7 GB)
    bash tests/ai/on_device.sh

Both use the `boswas` of the checkout, so the installed one may be older.
The second asks the assistant a few questions that read the system
(`boswas ai ask`, which cannot change it) and checks what comes back:
that the model is Boswas AI's own, that it looked at the system when the
question needed it, that it has no tools while access is off, and how
many seconds an answer takes. Your setting of `boswas agents` is put back as it was, and
the report is kept in `~/boswas-ai-on-device.txt`. A change, with the
password dialog, needs you: the report's last lines say how to try one.

## `boswas hwreport` (hardware report)

```
boswas [--json] hwreport [-o DIR] [--include-serials] [--checklist]
```

The hardware certification report of this computer (ADR-0072), the input
to the test plan for a laptop model
([certification.md](../deployment/certification.md)). It reads `/sys`,
`/proc`, the kernel messages and a few read-only tools (`journalctl`,
`dmesg`, `ethtool -i`, `boswas-compositor --send outputs`), needs no
network, changes nothing, and works on the Live USB and on an installed
system.

| Option | Effect |
|--------|--------|
| (none) | The report as Markdown on standard output |
| `--json` | The report as JSON: the `boswas-cli/1` document with the report (schema `boswas-hwreport/1`) in `report` |
| `-o DIR`, `--output DIR` | Writes three new files into `DIR` (made 0700 if missing; a symbolic link is refused): `boswas-hwreport-<vendor>-<model>-<time>.json`, `.md` and `.html`, mode 0600, created with `O_EXCL\|O_NOFOLLOW`, never overwriting. Run through `sudo`, the files and the directories it makes belong to the person who ran `sudo` (`SUDO_UID`, `SUDO_GID`), not to root; a directory that was already there keeps its owner. Standard output lists the files and the number of findings and blockers (with `--json`: `files` and `findings`) |
| `--include-serials` | Adds serial numbers (system, board, chassis, disks, monitors, batteries), MAC addresses and the system UUID; left out by default |
| `--checklist` | Asks, on standard error, twelve checks software cannot make: keyboard backlight; brightness, volume, microphone-mute, airplane-mode and the other function keys; touchpad; lid; speakers and headphones; microphone; camera; external displays. Answers `y`, `n` (with an optional one-line note) or `s`. Needs a terminal (exit 2 otherwise); without it these checks are listed as "not checked" |

**What it reports:** the model, board, chassis type and firmware; CPU,
cores and threads, virtualization and whether it runs in a virtual
machine; memory and swap; UEFI or BIOS, Secure Boot, setup mode, the TPM's
version and driver and whether `/dev/tpmrm0` exists; each GPU with its
driver and whether it is the boot display, and whether the desktop draws
with OpenGL ES or pixman (inside a session as the running compositor's
`version` answer says, else from its "drawing with" message in this
boot's journal); the displays with
the EDID's maker, name, size, preferred mode and refresh range, and in a
session the mode, refresh rate, scale and adaptive sync the compositor
uses; NVMe, SATA, USB, eMMC and virtio storage with model, size and
firmware; Wi-Fi, Ethernet and Bluetooth adapters with their PCI or USB
IDs, names (from `pci.ids`), drivers and firmware versions, and the radio
switches; firmware files a driver asked for in this boot and could not
load, with the Debian package that ships each (from the image's firmware
index); sound cards and whether they use SOF or HDA; cameras (UVC, and
MIPI cameras on an Intel IPU); fingerprint readers; batteries with their
health and cycle count, mains power; sleep states (s2idle or deep),
hibernation, the lid switch, the keyboard backlight, touchpad and touch
screen; USB devices; the posture checks of `boswas status`; the manual
checks; and **findings**:

| Level | Examples |
|-------|----------|
| `blocker` | Legacy BIOS mode; no graphics device, no driver bound to one, or the firmware frame buffer only; a network adapter without a driver; no working Wi-Fi on a portable computer; a firmware file that could not be loaded and is still missing; no suspend state |
| `warning` | Secure Boot off; no TPM, or not TPM 2.0; the desktop drawing with pixman; no sound card; a MIPI camera on an Intel IPU (needs libcamera, not certified); a battery below 70 % of its design capacity; a posture check that fails |
| `info` | The kernel messages could not be read (run as root); a fingerprint reader (fingerprint sign-in is not supported); only s2idle sleep (measure the drain) |

**Privacy:** the report never holds the host name, user names, network
names or IP addresses, and holds serial numbers, MAC addresses and UUIDs
only with `--include-serials`. Text from devices and firmware is reduced
to printable ASCII and cut at 200 characters.

**As root or not:** as root (`sudo boswas hwreport`) it reads the kernel
messages, so missing firmware is reported, and the posture checks that
need root. `sudo` drops the session's environment, so only a run as the
signed-in person shows the compositor's view of the displays (the mode
in use). Run both for a certification.

`boswas-cli` recommends `ethtool` (adapter firmware versions) and
`pci.ids` (device names). Without them the firmware version reads
"unknown" and devices are shown by their PCI IDs, as are devices that
`pci.ids` does not name (QEMU's standard VGA, `1234:1111`, below). The
exit status is 0 whatever the findings say; 2 for `--checklist` without a
terminal, 70 when the files cannot be written.

Example, shortened: the reference virtual machine of round 8 (QEMU,
OVMF with Secure Boot, swtpm), the live session of build
`BOS-3.0~alpha1-20261206T172153Z`, run without `sudo`:

```
$ boswas hwreport
# Hardware report: QEMU Standard PC (Q35 + ICH9, 2009)

Generated 2026-12-06T17:53:57Z by boswas 3.0~alpha1 (boswas-hwreport/1). No serial numbers or addresses.

## Findings

- **warning** (graphics): The desktop draws in software (pixman), not with OpenGL ES: check the GPU driver.
- **info** (firmware files): The kernel messages could not be read: run as root (sudo boswas hwreport) to check for missing firmware.
- **warning** (audio): No sound card was found.
...
## Firmware, Secure Boot and TPM

| | |
|---|---|
| Boot mode | UEFI (64-bit) |
| Secure Boot | yes |
| Setup mode | no |
| TPM | 2.0 via tpm_crb |

## Graphics and displays

| | |
|---|---|
| GPU card0 | 1234:1111 [1234:1111], driver bochs-drm (boot display) |
| Desktop draws with | pixman (software) |
| Display Virtual-1 | RHT QEMU Monitor, 1280x800 at 74.99 Hz, range 50-125 Hz; in use 1280x800 at 74.99 Hz, scale 1.0 |
...
```

## boswas-winapp (WinCompat)

Installed by `boswas-compat`. Windows applications in isolated, confined Wine
sandboxes; the design is in
[docs/compatibility/README.md](../compatibility/README.md).

```
boswas-winapp [--json] inspect INSTALLER [--id ID] [--name NAME] [--portable]
boswas-winapp [--json] install INSTALLER [--id ID] [--name NAME] [--portable] [--interactive]
                                         [--timeout S] [--verbose] [-- INSTALLER-ARGS]
boswas-winapp [--json] upgrade APPLICATION INSTALLER [--interactive] [--timeout S] [--verbose] [-- ARGS]
boswas-winapp [--json] remove APPLICATION
boswas-winapp [--json] list [--all-users]
boswas-winapp [--json] launch APPLICATION [--exe PROGRAM] [--timeout S] [--quiet] [-- ARGS]
boswas-winapp [--json] stop APPLICATION
boswas-winapp [--json] status APPLICATION
boswas-winapp [--json] repair APPLICATION [--timeout S]
boswas-winapp [--json] logs APPLICATION [--install | --repair | --launch | --clear] [--lines N]
boswas-winapp [--json] catalog
boswas-winapp [--json] runtime
boswas-winapp [--json] manifest validate FILE...
```

| Command | Does |
|---------|------|
| `inspect` | What `install` would decide (type, architecture, catalog match, sandbox, policy) without creating or running anything. Exit 0: accepted, 4: refused |
| `install` | Verifies the installer, matches the catalog (SHA-256 or `--id`), applies policy, creates the prefix, runs the installer in the sandbox, creates a desktop launcher |
| `upgrade` | Runs a newer installer in the existing prefix (catalogued applications: only the pinned installer) |
| `remove` | Deletes the application, its prefix and its launcher (refused while it runs) |
| `list` | The user's applications with their effective status and normalised state (`app_state`). `--all-users` (root only) is the device inventory: IDs, versions, statuses, architectures and running applications |
| `launch` | Starts the application in its sandbox; output is shown and logged |
| `stop` | Ends a running application's sandbox and all its Windows processes (a launch ended this way exits 0 and reports `"stopped": true`) |
| `runtime` | Wine, architectures (x86_64 only), bubblewrap, AppArmor profile mode, policy in effect; exit 1 if unhealthy |
| `status` | State, catalog status, policy decision, sandbox grants, last launch, AppArmor confinement |
| `repair` | Recreates missing state, updates the prefix, re-applies Boswas defaults and the launcher, checks the program still exists |
| `logs` | The latest launch, install or repair log; `--clear` deletes the application's logs |
| `catalog` | Effective manifests per layer, ignored manifests, effective policy |
| `manifest validate` | Validates manifest files (administrators, CI) |

**Root.** `install`, `upgrade`, `launch`, `stop`, `repair` and `remove`
refuse to run as root (exit 4). Windows software always runs as the user who
uses it.

**32-bit.** 32-bit installers are refused (exit 4, reason `architecture`)
with "This application requires 32-bit Windows compatibility, which is not
supported by Boswas OS." Boswas OS v1 runs 64-bit Windows applications only.

**JSON.** Every document carries `"schema": "boswas-winapp/1"`, `"command"`
and `"generated_at"`. Errors in JSON mode carry
`{"error": {"reason": ..., "message": ...}}`. Reasons include `root`,
`blocked`, `unlisted-denied`, `status-not-allowed`, `installer-mismatch`,
`architecture`, `dependencies`, `winetricks`, `already-installed`,
`policy-blocked`, `policy-not-allowed`, `up-to-date`, `stop-unverified`,
`confinement`, `sandbox` and `not-found`.

**Exit codes.**

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | The operation ran and failed (installer error, prefix creation failed, repair found a missing program) |
| 2 | Usage error (including an installer pinned by several manifests without `--id`) |
| 3 | Application, installer or manifest not found |
| 4 | Refused by policy or a safety rule: root, blocked, unlisted denied, status not allowed, installer mismatch, 32-bit program |
| 5 | Runtime unavailable: Wine or bubblewrap missing, or no enforcing AppArmor confinement |
| 6 | Busy: the application is running or another operation holds it |
| 70 | Internal error |

For `launch`, once the program has started the exit code is the Windows
program's own (values above 255 become 1).

### Example

Captured in the live VM during development: the Windows test application,
installed under a local catalog manifest that grants network access.

```
$ boswas-winapp install /mnt/fixtures/boswas-testapp.exe --id com.boswas.testapp-net
boswas-winapp: verifying boswas-testapp.exe
boswas-winapp: creating the Wine prefix (first run takes a while)
boswas-winapp: running the installer in its sandbox (/S)
boswas-winapp: installed com.boswas.testapp-net; start it with: boswas-winapp launch com.boswas.testapp-net
Application: Boswas Test App (network) (com.boswas.testapp-net)
Version:     1.0
Status:      experimental (local)
Program:     C:\Program Files\Boswas Test App\boswas-testapp.exe
Sandbox:     network
Log:         /home/boswas/.local/share/boswas/wine/com.boswas.testapp-net/logs/install-20261004T035143Z.log

$ boswas-winapp launch com.boswas.testapp-net -- connect 127.0.0.1 47011
BOSWAS-TESTAPP OK (variant 1)
PROBE connect 127.0.0.1:47011 ALLOWED
```

(The progress lines go to stderr.)

## boswas-compat-report (WinCompat)

Installed by `boswas-compat` (ADR-0067).

```
boswas-compat-report [--out FOLDER] [--wait SECONDS] [--interactive] [--keep] [--name NAME] INSTALLER...
boswas-compat-report --list FILE [options]
```

Tests Windows installers on this computer, one by one, and writes
`report.json` and `report.html` to the output folder (rows of earlier runs
there are kept): for each, `boswas-winapp inspect`, an installation into a
fresh sandbox of its own, a search of the prefix for kernel drivers
(`.sys`, which Wine cannot load), a launch on a private headless
compositor started for the test, a screenshot of the first window, then
removal. Run it as the desktop user. Nothing is sent anywhere. Reference:
`boswas-compat-report(1)`.

## boswas-device (device agent)

Installed by `boswas-device-agent`. Details:
[docs/device-management/README.md](../device-management/README.md).

```
boswas-device [--json] status
boswas-device [--json] identity [reset --yes]
boswas-device [--json] config validate [--file FILE] | config show
boswas-device [--json] inventory [--refresh]
boswas-device [--json] policy | commands [--limit N] | events [--limit N]
boswas-device [--json] enroll [--token-file FILE]      # token from the file or standard input, never argv
boswas-device [--json] unenroll --yes | sync | maintenance on|off
```

| Command | Shows or does |
|---------|---------------|
| `status` | Device state, agent version, Control Plane connection, last contact and error, applied policy, pending messages, and since ADR-0069 the device certificate's validity and when it is renewed (`certificate`: `valid`, `renewal-due` or `expired`). Works without the service (last published status) |
| `identity` | Device ID, creation, source (generated or provisioned), ephemeral or persistent, certificate fingerprint |
| `config validate` | Checks `/etc/boswas/device.conf` (or `--file`); exit 1 on errors |
| `inventory` | Exactly what would be reported; `--refresh` collects now (root) |
| `policy` | Applied signed policy and the effective WinCompat policy |
| `commands`, `events` | Remote commands and their outcomes; the device event log |
| `enroll`, `unenroll`, `sync`, `maintenance`, `identity reset` | Root only |

Exit codes: 0 success; 1 failed or invalid configuration; 2 usage; 4 refused
(root required or not permitted); 5 the agent service is not running; 70
internal error. JSON documents carry `"schema": "boswas-device/1"`.

## Logging

The `boswas` CLI does not write logs. `boswas-winapp` keeps per-application
logs in `~/.local/share/boswas/wine/<id>/logs/`, with the last 10 of each
kind kept and each capped at 8 MiB. The device agent logs to the journal
(`journalctl -u boswas-device-agent`), and its event log is
`/var/lib/boswas/agent/events.jsonl`. The session agent logs to the user's
journal (`journalctl --user -u boswas-session-agent`). The journal
identifiers `boswas-security` and `boswas-update` are reserved for later
services.
