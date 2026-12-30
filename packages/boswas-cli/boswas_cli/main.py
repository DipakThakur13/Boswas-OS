"""`boswas` command-line entry point.

Exit codes (stable, documented in docs/administration/cli.md):
  0   success; for status commands: no check FAILed
  1   one or more posture checks FAILed
  2   usage error
  69  command not available (planned for a later milestone, or its package
      is not installed)
  70  internal error
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

from . import (JSON_SCHEMA, __version__, agentdesk, agents, ai, assistant, checks, dev, diagnostics, hwreport, identity,
               sandbox, system)

EXIT_OK, EXIT_CHECK_FAILED, EXIT_USAGE, EXIT_UNAVAILABLE, EXIT_SOFTWARE = 0, 1, 2, 69, 70


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _emit(args, command: str, payload: dict, text: str) -> None:
    if args.json:
        doc = {"schema": JSON_SCHEMA, "command": command, "generated_at": _now(), **payload}
        json.dump(doc, sys.stdout, indent=2, sort_keys=False)
        sys.stdout.write("\n")
    else:
        sys.stdout.write(text.rstrip("\n") + "\n")


def _rows(pairs: list[tuple[str, object]]) -> str:
    width = max(len(k) for k, _ in pairs) + 2
    return "\n".join(f"{(k + ':').ljust(width)}{v}" for k, v in pairs)


def _compliance_line(summary: dict) -> str:
    return (f"{summary['state']} ({summary['pass']} pass, {summary['warn']} warn, "
            f"{summary['fail']} fail, {summary['unknown']} unknown)")


def _checks_table(results: list[checks.Check]) -> str:
    width = max(len(c.title) for c in results) + 2
    lines = [f"  {'CHECK'.ljust(width)}{'STATUS':<9}DETAIL"]
    lines += [f"  {c.title.ljust(width)}{c.status:<9}{c.detail}" for c in results]
    return "\n".join(lines)


# --- commands -----------------------------------------------------------------

def cmd_version(args) -> int:
    _emit(args, "version", {"version": __version__}, f"boswas {__version__}")
    return EXIT_OK


def cmd_info(args) -> int:
    ident = identity.os_identity()
    device = identity.device_config()
    results = checks.run_checks()
    summary = checks.compliance(results)
    build = ident["build"]
    secure_boot = next(c for c in results if c.id == "secure-boot")
    boot = ident["boot_mode"] + (f" (Secure Boot: {secure_boot.detail})" if ident["boot_mode"] == "UEFI" else "")
    text = ident["name"] + "\n" + _rows([
        ("Version", f"{ident['version']} ({ident['version_id']})"),
        ("Build", build["id"] or "unknown"),
        ("Channel", ident["channel"]),
        ("Package base", f"{ident['base']['name']} {ident['base']['version']} ({ident['base']['codename']})"),
        ("Architecture", ident["architecture"]),
        ("Kernel", ident["kernel"]),
        ("Desktop", ident["desktop"]),
        ("Hostname", ident["hostname"]),
        ("Boot", boot),
        ("Session", "live (not installed)" if ident["live_session"] else "installed"),
        ("Device ID", device["device_id"] or "not assigned"),
        ("Enrollment", device["enrollment_state"] or "unenrolled"),
        ("Compliance", _compliance_line(summary)),
    ])
    payload = {"os": ident, "device": device, "compliance": summary}
    _emit(args, "info", payload, text)
    return EXIT_OK


def _status(args, command: str, selected) -> int:
    results = checks.run_checks(selected)
    summary = checks.compliance(results)
    header = (f"Boswas OS {command.replace('-', ' ')} - {identity.os_identity()['hostname']} - {_now()}\n"
              f"Compliance: {_compliance_line(summary)}\n"
              f"Basis: {summary['basis']}\n")
    payload = {"compliance": summary, "checks": [c.to_dict() for c in results]}
    _emit(args, command, payload, header + "\n" + _checks_table(results))
    return EXIT_CHECK_FAILED if summary["fail"] else EXIT_OK


def cmd_status(args) -> int:
    return _status(args, "status", checks.ALL_CHECKS)


def cmd_diagnostics(args) -> int:
    """A report for whoever helps with a problem. Printed, it is the preview; saved only with --save."""
    try:
        report = diagnostics.collect(args.lines)
        saved = None
        if args.save is not None:
            saved = diagnostics.save(report["text"], args.save or diagnostics.default_path())
    except diagnostics.DiagnosticsError as exc:
        sys.stderr.write(f"boswas diagnostics: {exc}\n")
        return 2
    payload = {"parts": report["parts"], "removed": report["removed"], "saved": saved}
    if saved is None:
        payload["text"] = report["text"]
        text = report["text"] + "\nNothing was saved. `boswas diagnostics --save` writes this text to a file of yours."
    else:
        text = (f"Saved to {saved} (readable only by you). It is the text `boswas diagnostics` prints: read it "
                "before you give it to anyone. Nothing was sent anywhere.")
    _emit(args, "diagnostics", payload, text)
    return 0


def cmd_security_status(args) -> int:
    return _status(args, "security-status", checks.SECURITY_CHECKS)


def cmd_device_status(args) -> int:
    device = identity.device_config()
    hardware = identity.hardware_summary()
    agent = identity.agent_status()
    agent_rows = [("Device state", agent["state"] or "unknown"),
                  ("Connection", agent["connection"] or "unknown"),
                  ("Agent", f"{agent['agent_version'] or 'unknown'} (status of {agent['updated_at'] or 'unknown'})")] \
        if agent else [("Agent", "not running yet")]
    text = "Boswas device\n" + _rows([
        ("Device ID", device["device_id"] or "not assigned"),
        *agent_rows,
        ("Tenant ID", device["tenant_id"] or "not assigned"),
        ("Enrollment", device["enrollment_state"] or "unenrolled"),
        ("Control plane", device["control_plane_url"] or "not configured"),
        ("Policy version", device["policy_version"] or "none"),
        ("Profile", device["device_profile"] or "none"),
        ("Certificate", device["device_certificate"] or "none"),
        ("Vendor", hardware["vendor"] or "unknown"),
        ("Model", hardware["product"] or "unknown"),
        ("Firmware", hardware["firmware_version"] or "unknown"),
        ("CPU", hardware["cpu"] or "unknown"),
        ("Memory", f"{hardware['memory_gib']} GiB" if hardware["memory_gib"] else "unknown"),
        ("Boot mode", hardware["boot_mode"]),
        ("TPM", f"{hardware['tpm_version']}.x" if hardware["tpm_version"] else "not detected"),
    ])
    _emit(args, "device-status", {"device": device, "hardware": hardware, "agent": agent}, text)
    return EXIT_OK


def cmd_policy_status(args) -> int:
    device = identity.device_config()
    state = "managed" if device["policy_version"] else "unmanaged"
    agent = system.package_version("boswas-device-agent")
    payload = {
        "policy": {
            "state": state,
            "policy_version": device["policy_version"],
            "engine": "boswas-device-agent" if agent else None,
            "note": ("Signed Control Plane policies are verified and applied by the device agent (boswas-device "
                     "policy); without enrollment the local WinCompat policy and the boswas-security baseline apply."),
        }
    }
    text = "Boswas policy\n" + _rows([
        ("State", state),
        ("Policy version", device["policy_version"] or "none (local policy)"),
        ("Engine", f"boswas-device-agent {agent}" if agent else "boswas-device-agent not installed"),
        ("Local baseline", "boswas-security " + (system.package_version("boswas-security") or "not installed")),
    ])
    _emit(args, "policy-status", payload, text)
    return EXIT_OK


def cmd_update_status(args) -> int:
    ident = identity.os_identity()
    update_conf = system.load_env(identity.UPDATE_CONF)
    check = checks.updates()
    age = checks.package_lists_age_days()
    paused, until = checks.update_pause()
    payload = {
        "update": {
            "channel": ident["channel"],
            "repository": update_conf.get("REPOSITORY") or None,
            "automatic_security_updates": checks.unattended_upgrades_enabled(),
            "paused": paused,
            "paused_until": until,
            "package_lists_age_days": None if age is None else round(age, 1),
            "status": check.status,
            "detail": check.detail,
        }
    }
    text = "Boswas updates\n" + _rows([
        ("Channel", ident["channel"]),
        ("Repository", update_conf.get("REPOSITORY") or "upstream package archive (Boswas repository not yet provisioned)"),
        ("Status", f"{check.status} - {check.detail}"),
    ])
    _emit(args, "update-status", payload, text)
    return EXIT_OK


def _ask(prompt: str) -> str:
    """A question on standard error, so standard output stays the report."""
    sys.stderr.write(prompt)
    sys.stderr.flush()
    return sys.stdin.readline()


def cmd_hwreport(args) -> int:
    """The hardware certification report (docs/deployment/certification.md)."""
    manual = None
    if args.checklist:
        if not sys.stdin.isatty():
            sys.stderr.write("boswas hwreport: --checklist asks questions and needs a terminal.\n")
            return EXIT_USAGE
        manual = hwreport.ask_checklist(_ask, lambda text: sys.stderr.write(text + "\n"))
    report = hwreport.collect(include_serials=args.include_serials, manual=manual)
    if args.output:
        try:
            paths = hwreport.write_files(report, args.output)
        except OSError as exc:
            sys.stderr.write(f"boswas hwreport: cannot write the report: {exc.strerror or exc}\n")
            return EXIT_SOFTWARE
        blockers = sum(1 for f in report["findings"] if f["level"] == "blocker")
        _emit(args, "hwreport", {"files": [str(p) for p in paths], "findings": report["findings"]},
              "Hardware report written:\n" + "\n".join(f"  {p}" for p in paths)
              + f"\n{len(report['findings'])} finding(s), {blockers} blocker(s).")
        return EXIT_OK
    _emit(args, "hwreport", {"report": report}, hwreport.to_markdown(report))
    return EXIT_OK


WINAPP = "/usr/bin/boswas-winapp"


def cmd_winapp(args) -> int:
    """`boswas winapp ...` runs boswas-winapp (package boswas-compat) when installed."""
    tool = system.sysroot_path(WINAPP)
    if not os.access(tool, os.X_OK):
        return _unavailable("Windows application management (boswas winapp)",
                            "install the boswas-compat package")(args)
    argv = [str(tool), *(["--json"] if args.json else []), *args.winapp_args]
    sys.stdout.flush()
    return subprocess.run(argv, check=False).returncode


def _unavailable(feature: str, phase: str):
    def handler(args) -> int:
        message = f"{feature} is not available ({phase})."
        if args.json:
            _emit(args, "unavailable", {"error": "unavailable", "message": message}, message)
        else:
            sys.stderr.write(message + "\n")
        return EXIT_UNAVAILABLE
    return handler


def cmd_mcp(args) -> int:
    """The Boswas Agent Connector: an MCP server on standard input and output (ADR-0078)."""
    from . import mcp
    return mcp.serve()


_LEVEL_WORDS = {
    "off": "Off: AI agents get nothing from this device.",
    "read": "Read: AI agents may look at this device's state (status, hardware, applications); nothing is started "
            "or changed.",
    "interact": "Interact: AI agents may look at this device's state, start applications and open Settings; "
                "nothing changes the system.",
    "admin": "Admin: AI agents may also ask to change the system; each change asks for the administrator's "
             "password and shows what will run.",
}


def cmd_agents(args) -> int:
    """`boswas agents [status|off|read|interact|admin] [--for TIME]`, `boswas agents logs [on|off|preview]`: what
    AI agents may do here (ADR-0078, ADR-0101)."""
    if args.level == "logs":
        return _agents_logs(args)
    seconds = None
    if args.logs != "status" or (args.lease is not None and args.level in ("status", "off")):
        sys.stderr.write("boswas agents: off, read, interact or admin, with --for TIME if it is to end by itself; "
                         "or logs on, off or preview\n")
        return EXIT_USAGE
    if args.lease is not None:
        try:
            seconds = agents.duration(args.lease)
        except ValueError as exc:
            sys.stderr.write(f"boswas agents: --for takes {exc}\n")
            return EXIT_USAGE
    if args.level != "status":
        agents.choose(os.environ, args.level, seconds)
    if args.level in ("off", "read", "interact"):         # a plan is for admin access: it goes with it
        agents.cancel_plan()
    access = agents.access(os.environ)
    lines = [_LEVEL_WORDS[access.level]]
    if access.ended:
        lines.append(f"Your choice ended at {_when(access.until)}: choose again to turn AI agents on.")
    elif access.until and access.level != "off":
        lines.append(f"Until {_when(access.until)}; then off.")
    if access.level != access.chosen:
        lines.append(f"You chose {access.chosen}; this device's policy allows at most {access.allowed}.")
    if access.problem:
        lines.append(f"The device's policy is not followed as written: {access.problem}.")
    if access.level == "admin":
        lines.append("Commands as root: " + ("allowed, each with the administrator's password." if access.root_commands
                                             else "not allowed by this device's policy."))
    if access.level != "off":
        lines.append("Your log: " + ("given to AI agents, credentials left out (boswas agents logs off ends that)."
                                     if access.logs else
                                     "not given to AI agents (boswas agents logs preview shows what would be given; "
                                     "boswas agents logs on allows it)."))
        lines.append("Connect an agent: claude mcp add boswas -- boswas mcp (Claude Code); "
                     "\"mcpServers\": {\"boswas\": {\"command\": \"boswas\", \"args\": [\"mcp\"]}} (Gemini CLI); "
                     "[mcp_servers.boswas] command = \"boswas\", args = [\"mcp\"] (Codex).")
    _emit(args, "agents", {"access": access.to_dict()}, "\n".join(lines))
    return EXIT_OK


def _when(until: str) -> str:
    """An end time of agents.json in the person's own time."""
    try:
        return datetime.fromisoformat(until).astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError):
        return until


def _agents_logs(args) -> int:
    """`boswas agents logs [on|off|preview]`: whether the log is given to AI agents (ADR-0101). What programs
    wrote there goes to the agent's vendor, so it is allowed apart from the level, after a look at it."""
    if args.lease is not None:
        sys.stderr.write("boswas agents logs: on, off or preview\n")
        return EXIT_USAGE
    if args.logs == "preview":
        from . import mcp
        try:
            text = mcp.Connector(os.environ).log({"lines": max(1, min(500, args.lines))})
        except mcp.ToolError as exc:
            sys.stderr.write(f"boswas agents: {exc}\n")
            return EXIT_UNAVAILABLE
        sys.stderr.write(f"What an AI agent would be given: the last lines of your log (at most {args.lines} here, "
                         "500 for an agent), with what looks like a credential or an address left out. Names, host "
                         "names and file names stay.\n")
        _emit(args, "agents", {"log": text}, text.rstrip("\n"))
        return EXIT_OK
    if args.logs in ("on", "off"):
        agents.allow_logs(os.environ, args.logs == "on")
    access = agents.access(os.environ)
    stored = agents.read_settings(os.environ)["logs"]
    if stored and access.level == "off":
        text = "Your log would be given to AI agents, but AI agents are off."
    elif stored:
        text = ("Your log is given to AI agents that ask for it, with what looks like a credential or an address "
                "left out. It goes to the agent's vendor.")
    else:
        text = ("Your log is not given to AI agents. boswas agents logs preview shows what would be given; "
                "boswas agents logs on allows it.")
    _emit(args, "agents", {"logs": stored, "access": access.to_dict()}, text)
    return EXIT_OK


def cmd_sandbox(args) -> int:
    """`boswas sandbox run|list|undo`: a program shut in with one project, which can be put back (ADR-0091)."""
    try:
        project = sandbox.check_project(os.environ, args.project)
        if args.action == "list":
            found = sandbox.snapshots(os.environ, project)
            text = "\n".join(f"{m['id']}  {m.get('created', '')}  {m.get('reason', '')}" for m in found)
            _emit(args, "sandbox", {"project": project, "snapshots": found},
                  text or f"No snapshots of {project} yet.")
            return EXIT_OK
        if args.action == "undo":
            restored, before = sandbox.undo(os.environ, project, args.snapshot)
            _emit(args, "sandbox", {"project": project, "restored": restored, "previous_state": before},
                  f"{project} is back as it was in snapshot {restored}.\n"
                  f"What it held until now is snapshot {before}: boswas sandbox undo {before} puts it back.")
            return EXIT_OK
        command = list(args.program)
        if command[:1] == ["--"]:
            command = command[1:]
        code, ident = sandbox.run(os.environ, project, command, network=not args.no_network,
                                  keep=tuple(args.keep or ()), snapshot=not args.no_snapshot)
        if ident:
            sys.stderr.write(f"boswas sandbox: snapshot {ident} was taken before; boswas sandbox undo puts the "
                             "project back.\n")
        return code
    except sandbox.SandboxError as exc:
        sys.stderr.write(f"boswas sandbox: {exc}\n")
        return EXIT_USAGE


_DEV_MARKS = {"ok": "ok     ", "warn": "check  ", "missing": "missing"}


def cmd_dev_doctor(args) -> int:
    """`boswas dev doctor`: what is ready for development, and the fix for what is not (ADR-0092)."""
    found = dev.doctor(os.environ)
    lines = []
    for check in found:
        lines.append(f"{_DEV_MARKS[check['state']]}  {check['id']:<14} {check['detail']}")
        if check["fix"]:
            lines.append(f"{'':9}  {'':<14} fix: {check['fix']}")
    missing = sum(c["state"] != "ok" for c in found)
    lines.append(f"{len(found) - missing} of {len(found)} ready." if missing else "Everything is ready.")
    _emit(args, "dev doctor", {"checks": found}, "\n".join(lines))
    return EXIT_OK


def cmd_dev_setup(args) -> int:
    """`boswas dev setup [PRESET...]`: a language's tools, only the missing packages, with the password."""
    if not args.presets:
        rows = [f"{name:<11} {text}  ({' '.join(packages)})" for name, (text, packages) in dev.PRESETS.items()]
        _emit(args, "dev setup", {"presets": {n: {"description": t, "packages": list(p)}
                                              for n, (t, p) in dev.PRESETS.items()}},
              "Presets (boswas dev setup NAME...):\n" + "\n".join(rows))
        return EXIT_OK
    try:
        missing = dev.missing_packages(args.presets)
    except ValueError as exc:
        sys.stderr.write(f"boswas dev setup: {exc}\n")
        return EXIT_USAGE
    if not missing:
        _emit(args, "dev setup", {"installed": [], "presets": args.presets}, "Already installed.")
        return EXIT_OK
    if args.dry_run:
        _emit(args, "dev setup", {"would_install": missing, "command": dev.setup_argv(missing)},
              "Would install: " + " ".join(missing))
        return EXIT_OK
    if not args.json:
        sys.stdout.write(f"Installing {' '.join(missing)}; the administrator's password is asked.\n")
        sys.stdout.flush()
    proc = subprocess.run(dev.setup_argv(missing), capture_output=args.json, text=True)
    if args.json:
        _emit(args, "dev setup", {"installed": missing if proc.returncode == 0 else [], "exit_code": proc.returncode,
                                  "output_tail": dev.tail(proc.stdout + proc.stderr)}, "")
    return EXIT_OK if proc.returncode == 0 else EXIT_CHECK_FAILED


def cmd_dev_test(args) -> int:
    """`boswas dev test`: find how the project is tested, run it, and say how it went."""
    project = os.path.realpath(args.project)
    found = dev.detect_tests(project) if os.path.isdir(project) else None
    if found is None:
        message = (f"Nothing in {project} says how it is tested (a Makefile with a test target, test.sh, "
                   "Cargo.toml, package.json with a test script, go.mod, Gradle, Maven, pytest or tests/test*.py).")
        if args.json:
            _emit(args, "dev test", {"project": project, "runner": None, "passed": False, "message": message}, "")
        else:
            sys.stderr.write(f"boswas dev test: {message}\n")
        return EXIT_USAGE
    runner, command = found
    if args.sandbox:
        try:
            sandbox.check_project(os.environ, project)
        except sandbox.SandboxError as exc:
            sys.stderr.write(f"boswas dev test: {exc}\n")
            return EXIT_USAGE
    if args.dry_run:
        _emit(args, "dev test", {"project": project, "runner": runner, "command": command, "sandbox": args.sandbox},
              " ".join(command) + ("   (in boswas sandbox)" if args.sandbox else ""))
        return EXIT_OK
    if not args.json:
        sys.stdout.write(f"boswas dev test: {' '.join(command)} ({runner}{', in the sandbox' if args.sandbox else ''})"
                         "\n")
        sys.stdout.flush()
    result = dev.run_tests(os.environ, project, command, in_sandbox=args.sandbox, network=not args.no_network,
                           capture=args.json)
    result["runner"] = runner
    if args.json:
        _emit(args, "dev test", result, "")
    else:
        if result["output_tail"]:
            sys.stdout.write(result["output_tail"] + "\n")
        sys.stdout.write(f"boswas dev test: {'passed' if result['passed'] else 'FAILED'} "
                         f"(exit {result['exit_code']}, {result['seconds']} s)\n")
    return EXIT_OK if result["passed"] else EXIT_CHECK_FAILED


def cmd_ai(args) -> int:
    """`boswas ai doctor|setup|models|pull|serve`: language models on this computer (ADR-0094);
    `boswas ai chat|ask`: Boswas AI, the assistant (ADR-0099)."""
    try:
        if args.action in ("chat", "ask"):
            found = assistant.run(args, os.environ)
            if args.action == "ask":
                _emit(args, "ai ask", found, found["answer"])
            return EXIT_OK
        if args.action == "doctor":
            found = ai.doctor(os.environ)
            lines = [f"GPU {g['slot']}: {g['vendor']} ({g['driver'] or 'no driver'}): {g['use']}" for g in found["gpus"]]
            lines.append(f"Memory: {found['memory_bytes'] // 1024 ** 3} GB")
            build = found["llama_cpp"]
            lines.append(f"llama.cpp: {build['tag']} ({build['backend']})" if build else "llama.cpp: not built")
            lines.append("Models: " + (", ".join(found["models"]) or "none"))
            lines += ["Next: " + step for step in found["next"]]
            _emit(args, "ai doctor", found, "\n".join(lines))
        elif args.action == "setup":
            info = ai.setup(os.environ, vulkan=False if args.cpu else None)
            _emit(args, "ai setup", {"llama_cpp": info},
                  f"llama.cpp {info['tag']} is built ({info['backend']}). Next: boswas ai pull NAME (boswas ai models)")
        elif args.action == "models":
            here = {m.name for m in ai.MODELS.values() if os.path.exists(ai.model_path(os.environ, m))}
            rows = [f"{'*' if m.name in here else ' '} {m.name:<20} {m.size / 1024 ** 3:4.1f} GB  {m.note}"
                    for m in ai.MODELS.values()]
            _emit(args, "ai models", {"models": [{**m.to_dict(), "downloaded": m.name in here}
                                                 for m in ai.MODELS.values()]},
                  "\n".join(rows) + "\n(* downloaded)  boswas ai pull NAME")
        elif args.action == "pull":
            path = ai.pull(os.environ, args.name, source=args.source)
            _emit(args, "ai pull", {"model": args.name, "path": path},
                  f"{args.name} is ready: boswas ai chat {args.name}, or boswas ai serve {args.name} for other programs")
        else:
            argv = ai.serve_argv(os.environ, args.name, port=args.port, context=args.context)
            sys.stderr.write(f"boswas ai: serving on http://127.0.0.1:{args.port}/v1 (OpenAI-compatible; only this "
                             "computer can reach it). Ctrl+C stops it.\n")
            sys.stderr.flush()
            os.execv(argv[0], argv)
        return EXIT_OK
    except ai.AIError as exc:
        sys.stderr.write(f"boswas ai: {exc}\n")
        return EXIT_CHECK_FAILED


def cmd_desktop(args) -> int:
    """`boswas desktop ...`: a private, invisible desktop an AI agent can see and use (ADR-0095)."""
    env, a = os.environ, args.action
    try:
        if a == "start":
            state = agentdesk.start(env, args.size)
            _emit(args, "desktop start", {"display": state["display"], "width": state["width"],
                                          "height": state["height"], "already_running": bool(state.get("already"))},
                  f"The agent desktop {'already runs' if state.get('already') else 'runs'}: "
                  f"{state['width']}x{state['height']}, WAYLAND_DISPLAY={state['display']}. "
                  "Next: boswas desktop run -- PROGRAM")
        elif a == "run":
            command = list(args.program)
            if command[:1] == ["--"]:
                command = command[1:]
            pid = agentdesk.run(env, command)
            _emit(args, "desktop run", {"pid": pid, "command": command},
                  f"Started {command[0]} (process {pid}). boswas desktop windows / tree / screenshot")
        elif a == "screenshot":
            shot = agentdesk.screenshot(env, args.file)
            _emit(args, "desktop screenshot", {"screenshot": shot}, shot["path"])
        elif a == "windows":
            found = agentdesk.windows(env)
            _emit(args, "desktop windows", {"windows": found},
                  "\n".join(f"{w['id']:>3}  {w['x']},{w['y']} {w['width']}x{w['height']}  {w['app_id']}  {w['title']}"
                            for w in found) or "No windows.")
        elif a == "tree":
            nodes = agentdesk.tree(env, args.window)
            lines = []
            for n in nodes:
                where = f" @{n['x']},{n['y']}" if "x" in n else ""
                extra = (f" = {n['text']!r}" if "text" in n else "") + \
                        (f" [{', '.join(n['states'])}]" if "states" in n else "")
                lines.append(f"{n['path']:<16} {n['role']} {n['name']!r}{extra}{where}")
            _emit(args, "desktop tree", {"elements": nodes},
                  "\n".join(lines) or "No application started in the agent desktop shows anything.")
        elif a == "press":
            done = agentdesk.press(env, args.path)
            _emit(args, "desktop press", {"done": done}, done)
        elif a == "click":
            agentdesk.click(env, args.x, args.y, "right" if args.right else "left", args.double)
            _emit(args, "desktop click", {"x": args.x, "y": args.y}, f"Clicked at {args.x:g},{args.y:g}.")
        elif a == "type":
            agentdesk.send_keys(env, agentdesk.text_events(args.text))
            _emit(args, "desktop type", {"characters": len(args.text)}, f"Typed {len(args.text)} characters.")
        elif a == "key":
            agentdesk.send_keys(env, agentdesk.key_events(args.combo))
            _emit(args, "desktop key", {"key": args.combo}, f"Pressed {args.combo}.")
        else:
            stopped = agentdesk.stop(env)
            _emit(args, "desktop stop", {"stopped": stopped},
                  "The agent desktop is stopped." if stopped else "No agent desktop was running.")
        return EXIT_OK
    except agentdesk.DesktopError as exc:
        sys.stderr.write(f"boswas desktop: {exc}\n")
        return EXIT_CHECK_FAILED


# --- argument parsing -----------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="machine-readable JSON output")

    parser = argparse.ArgumentParser(
        prog="boswas", parents=[common],
        description="Boswas OS administration and status tool (read-only in v3 alpha).")
    parser.add_argument("--version", action="version", version=f"boswas {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    def add(name, handler, help_text, parent=sub):
        p = parent.add_parser(name, parents=[common], help=help_text, description=help_text)
        p.set_defaults(handler=handler)
        return p

    add("info", cmd_info, "show OS identity, build and device summary")
    add("status", cmd_status, "run all local posture checks")
    add("version", cmd_version, "show the boswas CLI version")
    dg = add("diagnostics", cmd_diagnostics, "a report for whoever helps with a problem: shown first (credentials, "
                                             "your name and the device's name left out), saved only with --save")
    dg.add_argument("--save", nargs="?", const="", metavar="FILE",
                    help="write the report to a new file (default: ~/boswas-diagnostics-DATE-TIME.txt)")
    dg.add_argument("--lines", type=int, default=diagnostics.DEFAULT_LINES,
                    help=f"how many lines of warnings from the log (default {diagnostics.DEFAULT_LINES}, at most "
                         f"{diagnostics.MAX_LINES})")
    ag = add("agents", cmd_agents, "what AI agents may do on this device: off, read, interact or admin; and "
                                   "whether they are given the log")
    ag.add_argument("level", nargs="?", default="status",
                    choices=("status", "off", "read", "interact", "admin", "logs"))
    ag.add_argument("logs", nargs="?", default="status", choices=("status", "on", "off", "preview"),
                    metavar="on|off|preview", help="with logs: allow or end giving the log to agents, or show what "
                                                   "would be given")
    ag.add_argument("--for", dest="lease", metavar="TIME",
                    help="the choice ends by itself after TIME (30m, 2h, 1d; at most 30d), then agents are off")
    ag.add_argument("--lines", type=int, default=50, help="with logs preview: how many lines (default 50)")
    add("mcp", cmd_mcp, "the Boswas Agent Connector: an MCP server for AI agents (stdin/stdout)")
    ap = sub.add_parser("ai", parents=[common], help="language models on this computer (llama.cpp)",
                        description="Local language models: build llama.cpp, download a verified model, serve "
                        "it on 127.0.0.1 with an OpenAI-compatible API, and talk to Boswas AI, the assistant.")
    aps = ap.add_subparsers(dest="action", metavar="<action>", required=True)
    add("doctor", cmd_ai, "graphics, Vulkan, memory, and what to do next", parent=aps)
    asu = add("setup", cmd_ai, "build llama.cpp (pinned release) as you, with Vulkan when possible", parent=aps)
    asu.add_argument("--cpu", action="store_true", help="build without the GPU")
    add("models", cmd_ai, "the models Boswas OS knows, pinned by SHA-256", parent=aps)
    apl = add("pull", cmd_ai, "download a model and verify it", parent=aps)
    apl.add_argument("name", choices=list(ai.MODELS), metavar="NAME")
    apl.add_argument("--from", dest="source", metavar="FILE",
                     help="take the model from this file instead of downloading it; it is verified the same way")
    asv = add("serve", cmd_ai, "serve a model on http://127.0.0.1:PORT/v1", parent=aps)
    asv.add_argument("name", nargs="?", metavar="NAME")
    asv.add_argument("--port", type=int, default=ai.DEFAULT_PORT)
    asv.add_argument("--context", type=int, default=8192, help="context size in tokens (default 8192)")
    ach = add("chat", cmd_ai, "talk to Boswas AI, the assistant that runs on this computer", parent=aps)
    ach.add_argument("name", nargs="?", metavar="NAME", help="the model to use (default: Boswas AI's own, "
                     "else the catalogue's chat model that is downloaded)")
    ach.add_argument("--port", type=int, default=ai.DEFAULT_PORT)
    aak = add("ask", cmd_ai, "one answer from Boswas AI: it may read this computer, never change it", parent=aps)
    aak.add_argument("question", nargs="+", metavar="QUESTION")
    aak.add_argument("--port", type=int, default=ai.DEFAULT_PORT)
    dk = sub.add_parser("desktop", parents=[common], help="a private, invisible desktop an AI agent can see and "
                        "use", description="A headless Boswas desktop of its own, apart from yours: start programs "
                        "in it, take screenshots, read their accessibility tree, click and type.")
    dks = dk.add_subparsers(dest="action", metavar="<action>", required=True)
    dst = add("start", cmd_desktop, "start the agent desktop", parent=dks)
    dst.add_argument("--size", default="1280x800", metavar="WxH")
    drn = add("run", cmd_desktop, "start a program in it: boswas desktop run -- PROGRAM [ARGS]", parent=dks)
    drn.add_argument("program", nargs=argparse.REMAINDER, metavar="-- PROGRAM [ARGS]")
    dsh = add("screenshot", cmd_desktop, "save a PNG of it (the path is printed)", parent=dks)
    dsh.add_argument("file", nargs="?", metavar="FILE")
    add("windows", cmd_desktop, "its windows", parent=dks)
    dtr = add("tree", cmd_desktop, "the accessibility tree of its programs, with screen places", parent=dks)
    dtr.add_argument("--window", type=int, metavar="ID")
    dpr = add("press", cmd_desktop, "do an element's action, by its path in the tree", parent=dks)
    dpr.add_argument("path")
    dcl = add("click", cmd_desktop, "click at X Y", parent=dks)
    dcl.add_argument("x", type=float)
    dcl.add_argument("y", type=float)
    dcl.add_argument("--right", action="store_true")
    dcl.add_argument("--double", action="store_true")
    dty = add("type", cmd_desktop, "type text (US layout)", parent=dks)
    dty.add_argument("text")
    dke = add("key", cmd_desktop, "press a key combination: ctrl+s, Return, alt+F4", parent=dks)
    dke.add_argument("combo")
    add("stop", cmd_desktop, "stop it and its programs", parent=dks)
    dv = sub.add_parser("dev", parents=[common], help="development: what is ready, language presets, tests",
                        description="Development on Boswas OS: doctor, setup and test (--json for AI agents).")
    dvs = dv.add_subparsers(dest="action", metavar="<action>", required=True)
    add("doctor", cmd_dev_doctor, "what is ready for development here, and how to fix what is not", parent=dvs)
    ds = add("setup", cmd_dev_setup, "install a language's tools: " + ", ".join(dev.PRESETS), parent=dvs)
    ds.add_argument("presets", nargs="*", metavar="PRESET")
    ds.add_argument("--dry-run", action="store_true", help="only say what would be installed")
    dt = add("test", cmd_dev_test, "find how the project is tested, run it, and say how it went", parent=dvs)
    dt.add_argument("--project", default=".", metavar="DIR", help="the project folder (default: this one)")
    dt.add_argument("--sandbox", action="store_true", help="run the tests in boswas sandbox (no snapshot)")
    dt.add_argument("--no-network", action="store_true", help="with --sandbox: no network")
    dt.add_argument("--dry-run", action="store_true", help="only say which command would run")
    sb = sub.add_parser("sandbox", parents=[common], help="run an AI agent shut in with one project, and undo its "
                        "changes", description="Run a program (an AI agent) with the system read-only, only the "
                        "project writable, no root and no desktop session; the project is copied first, so "
                        "`boswas sandbox undo` can put it back.")
    sbs = sb.add_subparsers(dest="action", metavar="<action>", required=True)
    sr = add("run", cmd_sandbox, "run PROGRAM in the sandbox: boswas sandbox run [options] -- PROGRAM [ARGS]",
             parent=sbs)
    sr.add_argument("--no-network", action="store_true", help="no network inside")
    sr.add_argument("--keep", action="append", metavar="PATH", help="also writable inside (repeatable)")
    sr.add_argument("--no-snapshot", action="store_true", help="do not copy the project first (undo not possible)")
    sr.add_argument("program", nargs=argparse.REMAINDER, metavar="-- PROGRAM [ARGS]")
    add("list", cmd_sandbox, "the project's snapshots, newest first", parent=sbs)
    su = add("undo", cmd_sandbox, "put the project back as a snapshot (the newest by default)", parent=sbs)
    su.add_argument("snapshot", nargs="?", help="the snapshot's id (see list)")
    for p in sbs.choices.values():
        p.add_argument("--project", default=".", metavar="DIR", help="the project folder (default: this one)")
    hw = add("hwreport", cmd_hwreport, "hardware certification report (JSON, Markdown, HTML)")
    hw.add_argument("-o", "--output", metavar="DIR",
                    help="write the report as JSON, Markdown and HTML files into DIR")
    hw.add_argument("--include-serials", action="store_true",
                    help="include serial numbers, MAC addresses and UUIDs (left out by default)")
    hw.add_argument("--checklist", action="store_true",
                    help="ask the manual checks (keyboard backlight, function keys, lid, sound, camera)")

    for group, help_text, actions in (
        ("device", "device identity and hardware", {"status": cmd_device_status}),
        ("policy", "device policy state", {"status": cmd_policy_status}),
        ("update", "update channel and state", {"status": cmd_update_status}),
        ("security", "security baseline checks", {"status": cmd_security_status}),
        ("app", "managed applications (Boswas Store)",
         {"list": _unavailable("Application management (boswas app)", "planned: Boswas Store, Milestone 6")}),
    ):
        gp = sub.add_parser(group, parents=[common], help=help_text, description=help_text)
        gsub = gp.add_subparsers(dest="action", metavar="<action>", required=True)
        for action, handler in actions.items():
            add(action, handler, f"{group} {action}", parent=gsub)

    wp = sub.add_parser("winapp", parents=[common], help="Windows applications (runs boswas-winapp)",
                        description="Windows applications: passes its arguments to boswas-winapp.")
    wp.add_argument("winapp_args", nargs=argparse.REMAINDER, metavar="...")
    wp.set_defaults(handler=cmd_winapp)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "json"):
        args.json = False
    if not getattr(args, "handler", None):
        parser.print_help()
        return EXIT_USAGE
    try:
        return args.handler(args)
    except BrokenPipeError:
        return EXIT_OK
    except Exception as exc:  # report, never dump a traceback with local state
        sys.stderr.write(f"boswas: internal error: {exc}\n")
        return EXIT_SOFTWARE


if __name__ == "__main__":
    sys.exit(main())
