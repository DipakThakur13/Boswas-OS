"""Entry point: privilege check, operation table, protocol, exit status.

    pkexec /usr/libexec/boswas/sysops <operation> [arguments...]

The operation table is the complete list of what the helper can do. Each
entry names its handler, whether it can be cancelled at all, and whether it
only reads (polkit allow_active=yes) or changes the system
(allow_active=auth_admin_keep); data/com.boswas.sysops.policy has one action
per entry and a test keeps both in step.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from . import (agentpolicy, android, apt, audit, files, disk, firmware, flatpak, maintenance, plans, realm, switchuser,
               updatepause)
from .context import CancelRequest, Context, stdin_secret, watch_stdin
from .protocol import EXIT_CODES, Emitter, SysopsError
from .rootfs import Root
from .runner import SAFE_ENV, Runner


@dataclass(frozen=True)
class Operation:
    handler: object
    cancellable: bool
    read_only: bool
    description: str          # polkit action description
    message: str              # polkit authentication message


OPERATIONS = {
    "apt-refresh": Operation(apt.refresh, True, False, "Refresh the list of available software and updates",
                             "Authentication is required to refresh the list of available software."),
    "apt-upgrade": Operation(apt.upgrade, True, False, "Install software updates",
                             "Authentication is required to install software updates."),
    "apt-install": Operation(apt.install, True, False, "Install software from the configured repositories",
                             "Authentication is required to install software."),
    "apt-remove": Operation(apt.remove, False, False, "Remove installed software",
                            "Authentication is required to remove software."),
    "apt-install-local": Operation(apt.install_local, True, False, "Install a software package from a local file",
                                   "Authentication is required to install a package from a file. Its origin is "
                                   "not verified by a signed repository."),
    "apt-clean": Operation(apt.clean, False, False, "Remove downloaded software package files",
                           "Authentication is required to clean the software package cache."),
    # Boswas Update: hold automatic updates back until a day, and let them come again. The pause ends by itself
    # (boswas-update-resume.timer, updatepause.py).
    "update-pause": Operation(updatepause.pause, False, False, "Pause automatic updates",
                              "Authentication is required to pause automatic updates. Security updates are not "
                              "installed by themselves until the pause ends."),
    "update-resume": Operation(updatepause.resume, False, False, "Resume automatic updates",
                               "Authentication is required to resume automatic updates."),
    "journal-vacuum": Operation(maintenance.journal_vacuum, False, False, "Reduce the size of the system journal",
                                "Authentication is required to clean the system journal."),
    # ADR-0090: what an AI agent otherwise asked a command as root for.
    # Not "read_only" here: that means allowed without a password, and the whole journal holds every user's.
    "journal-read": Operation(files.journal_read, False, False, "Read the system journal",
                              "Authentication is required to read the system journal."),
    "install-file": Operation(files.install_file, False, False, "Install a file into the system",
                              "Authentication is required to install a file into the system."),
    "restore-file": Operation(files.restore_file, False, False, "Undo a file installed into the system",
                              "Authentication is required to undo a file installed into the system."),
    "firmware-report": Operation(firmware.report, False, True, "Report missing hardware firmware",
                                 "Authentication is required to read the kernel messages."),
    "flatpak-remote-enable": Operation(flatpak.enable, False, False, "Enable an approved Flatpak remote",
                                       "Authentication is required to add a Flatpak remote."),
    "flatpak-remote-disable": Operation(flatpak.disable, False, False, "Disable a Flatpak remote",
                                        "Authentication is required to remove a Flatpak remote."),
    "android-runtime-install": Operation(android.runtime_install, True, False, "Install the Android runtime",
                                         "Authentication is required to install the Android runtime."),
    "android-runtime-remove": Operation(android.runtime_remove, False, False, "Remove the Android runtime",
                                        "Authentication is required to remove the Android runtime."),
    "android-init": Operation(android.init, True, False, "Download and set up the Android system",
                              "Authentication is required to set up the Android system."),
    "android-update": Operation(android.update, True, False, "Update the Android system",
                                "Authentication is required to update the Android system."),
    "android-repair": Operation(android.repair, False, False, "Repair the Android runtime",
                                "Authentication is required to repair the Android runtime."),
    "android-service": Operation(android.service, False, True, "Start or stop the Android runtime",
                                 "Authentication is required to start or stop the Android runtime."),
    "realm-discover": Operation(realm.discover, False, True, "Find a work or school domain",
                                "Authentication is required to look for a domain."),
    "realm-status": Operation(realm.status, False, True, "Check this device's work or school domain",
                              "Authentication is required to check the domain of this device."),
    "realm-join": Operation(realm.join, False, False, "Join this device to a work or school domain",
                            "Authentication is required to join this device to a domain. People with an account "
                            "of the domain will be able to sign in to it."),
    "realm-leave": Operation(realm.leave, False, False, "Remove this device from its work or school domain",
                             "Authentication is required to remove this device from its domain."),
    "realm-permit": Operation(realm.permit, False, False, "Choose who of the domain may sign in to this device",
                              "Authentication is required to change who may sign in to this device."),
    "tpm-status": Operation(disk.status, False, True, "Check the encryption of this device's disk",
                            "Authentication is required to check the encryption of this device's disk."),
    "tpm-enroll": Operation(disk.enroll, False, False, "Let the TPM unlock this device's disk",
                            "Authentication is required to let the TPM unlock this device's disk."),
    "tpm-reseal": Operation(disk.reseal, False, False, "Seal the disk's TPM protector to the current start-up",
                            "Authentication is required to seal the disk's TPM protector again."),
    "recovery-key-rotate": Operation(disk.rotate_key, False, False, "Replace the recovery key of this device's disk",
                                     "Authentication is required to replace the recovery key of this device's "
                                     "disk."),
    "recovery-key-show": Operation(disk.show_key, False, False, "Show the recovery key of this device's disk",
                                   "Authentication is required to show the recovery key of this device's disk. "
                                   "Anyone who has it can unlock the disk."),
    # Allowed for the active session like the read-only operations: it changes nothing of the system and
    # shows a sign-in screen, and only in front of the caller's own locked session (switchuser.py).
    "switch-user": Operation(switchuser.switch_user, False, True, "Switch to another person's account",
                             "Authentication is required to show the sign-in screen for another person."),
}
# What an AI agent may not ask for through agent-sysops (ADR-0088), whatever it is allowed. Operations that show
# or take a secret (the disk's recovery key, an account's password): what an agent reads goes to its vendor.
AGENT_SECRETS = frozenset({"recovery-key-show", "realm-join"})
# And the operation whose whole effect is that the device gets no security updates for weeks: a person decides
# that in Settings, where the page says what it means. An agent may ask for the opposite (update-resume).
AGENT_WEAKENING = frozenset({"update-pause"})
AGENT_REFUSED = AGENT_SECRETS | AGENT_WEAKENING
# Plans (ADR-0097): only through agent-sysops. Approving asks for the password every time and shows the plan;
# its steps then pass polkit once each (50-boswas-agent-plan.rules). Showing and cancelling need no password.
AGENT_OPERATIONS = {
    "plan-approve": Operation(lambda ctx, args: plans.approve(ctx, args, set(OPERATIONS) - AGENT_REFUSED,
                                                              inputs={"install-file": files.source_digest,
                                                                      "apt-install-local": apt.local_digest}), False,
                              False, "Approve an AI agent's plan",
                              "Authentication is required to approve an AI agent's plan."),
    "plan-status": Operation(plans.status, False, True, "Show the AI agent's approved plan",
                             "Authentication is required to show the AI agent's approved plan."),
    "plan-cancel": Operation(plans.cancel, False, True, "Cancel the AI agent's approved plan",
                             "Authentication is required to cancel the AI agent's approved plan."),
}
# Operations that handle disk keys: an unexpected error is reported without its text.
KEY_OPERATIONS = frozenset({"tpm-status", "tpm-enroll", "tpm-reseal", "recovery-key-rotate", "recovery-key-show"})


def requesting_uid(environ) -> int | None:
    value = environ.get("PKEXEC_UID", "")
    return int(value) if value.isdigit() else None


def main(argv: list[str] | None = None, *, ctx: Context | None = None, euid: int | None = None,
         environ=None, stdin=None, stdout=None, agent: bool = False, agents_policy: str | None = None) -> int:
    """Run one operation. ``agent``: started as agent-sysops, for an AI agent (ADR-0088): the device policy must
    allow agents to change the system, AGENT_REFUSED is refused, no secret is read, and the record says so."""
    argv = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if environ is None else environ
    emitter = ctx.emit if ctx is not None else Emitter(stdout or sys.stdout)
    uid = requesting_uid(environ)
    euid = os.geteuid() if euid is None else euid
    if euid != 0 or uid is None:
        emitter.result(False, "INVALID_ARGUMENT", "boswas-sysops runs only as root, started through pkexec.")
        return EXIT_CODES["INVALID_ARGUMENT"]
    if ctx is None:
        # Production: nothing of the caller's environment survives (pkexec already
        # cleared most of it); files are created with explicit modes.
        os.environ.clear()
        os.environ.update(SAFE_ENV)
        os.umask(0o022)
        source = stdin if stdin not in (None, False) else sys.stdin.buffer
        ctx = Context(Root("/"), Runner(), emitter, CancelRequest(), uid, os.uname().release,
                      secret=None if agent else stdin_secret(source))
    by = "agent" if agent else ""
    operations = {**OPERATIONS, **AGENT_OPERATIONS} if agent else OPERATIONS
    if agent and not (argv and argv[0] in ("plan-status", "plan-cancel")):
        refusal = ""
        if not agentpolicy.agents_may_change(agents_policy or agentpolicy.POLICY_FILE):
            refusal = "This device's policy does not let AI agents change the system (/etc/boswas/agents.conf)."
        elif argv and argv[0] in AGENT_SECRETS:
            refusal = f"{argv[0]} shows or takes a secret; the person does it in Settings."
        elif argv and argv[0] in AGENT_REFUSED:
            refusal = (f"{argv[0]} holds security updates back; the person does it in Settings > Boswas Update. "
                       "An AI agent may ask for update-resume.")
        if refusal:
            name = argv[0][:60] if argv else "-"
            emitter.result(False, "NOT_ALLOWED", refusal)
            audit.record(ctx.root, uid, name, [], "NOT_ALLOWED", by=by)
            return EXIT_CODES["NOT_ALLOWED"]
    if not argv or argv[0] not in operations:
        name = argv[0] if argv else ""
        emitter.result(False, "INVALID_ARGUMENT", f"Unknown operation {name[:60]!r}.",
                       {"operations": sorted(operations)})
        audit.record(ctx.root, uid, name[:60] or "-", [], "INVALID_ARGUMENT", by=by)
        return EXIT_CODES["INVALID_ARGUMENT"]
    name, args = argv[0], argv[1:]
    operation = operations[name]
    ctx.cancellable = operation.cancellable
    emitter.start(name, operation.cancellable)
    if operation.cancellable and stdin is not False:
        watch_stdin(stdin if stdin is not None else sys.stdin.buffer, ctx.cancel)
    code = "FAILED"
    try:
        message, data = operation.handler(ctx, args)
        code = "OK"
        emitter.result(True, "OK", message, data)
    except SysopsError as exc:
        code = exc.code
        emitter.result(False, exc.code, exc.message, exc.data)
    except Exception as exc:          # never a traceback on the protocol stream
        code = "FAILED"
        emitter.result(False, "FAILED", f"Unexpected error in boswas-sysops ({type(exc).__name__}).",
                       {} if name in KEY_OPERATIONS else {"detail": str(exc)[:500]})
    finally:
        audit.record(ctx.root, uid, name, [a for a in args if isinstance(a, str)], code, by=by)
    return EXIT_CODES[code]
