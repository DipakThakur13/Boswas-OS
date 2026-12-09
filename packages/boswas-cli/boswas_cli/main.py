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

from . import JSON_SCHEMA, __version__, agents, checks, hwreport, identity, sandbox, system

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
    payload = {
        "update": {
            "channel": ident["channel"],
            "repository": update_conf.get("REPOSITORY") or None,
            "automatic_security_updates": checks.unattended_upgrades_enabled(),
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
    "read": "Read: AI agents may read this device's state and open applications and Settings; nothing changes "
            "the system.",
    "admin": "Admin: AI agents may also ask to change the system; each change asks for the administrator's "
             "password and shows what will run.",
}


def cmd_agents(args) -> int:
    """`boswas agents [status|off|read|admin]`: what AI agents may do here (ADR-0078)."""
    if args.level != "status":
        agents.choose(os.environ, args.level)
    access = agents.access(os.environ)
    lines = [_LEVEL_WORDS[access.level]]
    if access.level != access.chosen:
        lines.append(f"You chose {access.chosen}; this device's policy allows at most {access.allowed}.")
    if access.level == "admin":
        lines.append("Commands as root: " + ("allowed, each with the administrator's password." if access.root_commands
                                             else "not allowed by this device's policy."))
    if access.level != "off":
        lines.append("Connect an agent: claude mcp add boswas -- boswas mcp (Claude Code); "
                     "\"mcpServers\": {\"boswas\": {\"command\": \"boswas\", \"args\": [\"mcp\"]}} (Gemini CLI); "
                     "[mcp_servers.boswas] command = \"boswas\", args = [\"mcp\"] (Codex).")
    _emit(args, "agents", {"access": access.to_dict()}, "\n".join(lines))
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
    ag = add("agents", cmd_agents, "what AI agents may do on this device: off, read or admin")
    ag.add_argument("level", nargs="?", default="status", choices=("status", "off", "read", "admin"))
    add("mcp", cmd_mcp, "the Boswas Agent Connector: an MCP server for AI agents (stdin/stdout)")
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
