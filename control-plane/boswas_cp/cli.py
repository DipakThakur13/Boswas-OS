"""`boswas-cp`: set up, run and administer the Boswas Control Plane.

  boswas-cp init --public-url URL --server-name NAME... [--admin NAME]
  boswas-cp serve
  boswas-cp operator add NAME --role viewer|operator|admin | list | disable NAME
  boswas-cp token create [--profile P] [--policy NAME] [--ttl-hours N] [--max-uses N] [--allow-ephemeral]
                   [--device DEVICE_ID]
  boswas-cp artifact add FILE [--name FILE_NAME]
  boswas-cp catalog add MANIFEST.json [--installer FILE] | list
  boswas-cp policy publish POLICY.json | list
  boswas-cp device list | retire DEVICE_ID
  boswas-cp events list [--limit N] | verify
  boswas-cp audit verify [--checkpoints FILE] [--public-key FILE] | checkpoint | export [--output FILE]
                  | public-key
  boswas-cp escrow init [--private-key FILE]
                                    the key devices escrow disk recovery keys to (run as root)
  boswas-cp recovery-key list [--device DEVICE_ID] [--key-id ID]
  boswas-cp recovery-key show DEVICE_ID KEY_ID --reason TEXT
                                    retrieve a key (audited; the device replaces it)
  boswas-cp ca-certificate          the CA devices pin (CONTROL_PLANE_CA)
  boswas-cp sweep

Administration commands work directly on the data directory (run them as
the service user or root on the Control Plane host). Secrets (operator and
enrollment tokens) are printed once and stored only as hashes.

Configuration: /etc/boswas-control-plane/control-plane.conf (KEY="value").
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import signal
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .api import DEVICE, OPERATOR, Api
from . import escrow, oidc
from .audit import AuditError, read_checkpoint_file
from .auth import CompositeAuthenticator, LocalTokenAuthenticator, Principal
from .pki import Pki
from .server import serve
from .service import ControlPlane, ServiceError
from .store import Store
from .sweeper import Sweeper

CONFIG = Path("/etc/boswas-control-plane/control-plane.conf")
DEFAULTS = {"LISTEN_ADDRESS": "0.0.0.0", "LISTEN_PORT": "8443", "PUBLIC_URL": "",
            "OPERATOR_LISTEN_ADDRESS": "0.0.0.0", "OPERATOR_LISTEN_PORT": "9443",
            "DATA_DIR": "/var/lib/boswas-control-plane", "DASHBOARD_DIR": "/usr/share/boswas-control-plane/dashboard",
            "DEVICE_CERT_DAYS": "365", "OFFLINE_AFTER_SECONDS": "180", "MAX_UPLOAD_MB": "4096", "LOG_LEVEL": "info",
            # Single sign-on for the dashboard (OpenID Connect); empty OIDC_ISSUER: local operator tokens only.
            "OIDC_ISSUER": "", "OIDC_CLIENT_ID": "", "OIDC_REDIRECT_URL": "", "OIDC_SCOPES": "openid profile email",
            "OIDC_ROLE_CLAIM": "groups", "OIDC_ADMIN_VALUES": "", "OIDC_OPERATOR_VALUES": "", "OIDC_VIEWER_VALUES": "",
            "OIDC_PROVIDER_NAME": "", "OIDC_CA_FILE": "", "OIDC_SESSION_HOURS": "8",
            "OIDC_CLIENT_SECRET_FILE": "/etc/boswas-control-plane/oidc-client-secret",
            "CHECKPOINT_EVERY_EVENTS": "100", "CHECKPOINT_INTERVAL_SECONDS": "3600",
            # The private escrow key of disk recovery keys, when the service has no systemd credential.
            "ESCROW_PRIVATE_KEY_FILE": "/etc/credstore/boswas-cp.recovery-escrow-key"}
LOCAL_ADMIN = Principal("local-admin:boswas-cp", "admin")


@dataclass
class Settings:
    values: dict

    @classmethod
    def load(cls, path: Path) -> "Settings":
        values = dict(DEFAULTS)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = ""
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key.strip() in DEFAULTS:
                values[key.strip()] = " ".join(shlex.split(value, comments=True))
        for env, key in (("BOSWAS_CP_DATA_DIR", "DATA_DIR"), ("BOSWAS_CP_PUBLIC_URL", "PUBLIC_URL")):
            if os.environ.get(env):
                values[key] = os.environ[env]
        return cls(values)

    def __getitem__(self, key: str) -> str:
        return self.values[key]

    def number(self, key: str) -> int:
        value = self.values[key]
        if not value.isdigit():
            raise SystemExit(f"boswas-cp: {key} must be a number")
        return int(value)


def escrow_private_key(settings: Settings) -> Path | None:
    """systemd's credential (ImportCredential=) first, else ESCROW_PRIVATE_KEY_FILE; None when neither is there."""
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")
    candidates = [Path(credentials) / escrow.CREDENTIAL] if credentials else []
    if settings["ESCROW_PRIVATE_KEY_FILE"]:
        candidates.append(Path(settings["ESCROW_PRIVATE_KEY_FILE"]))
    for path in candidates:
        try:
            if path.is_file() and os.access(path, os.R_OK):
                return path
        except OSError:
            continue
    return None


def open_control_plane(settings: Settings) -> ControlPlane:
    data = Path(settings["DATA_DIR"])
    if not (data / "control-plane.db").exists():
        raise SystemExit(f"boswas-cp: no Control Plane in {data}; run 'boswas-cp init' first")
    return ControlPlane(Store(data / "control-plane.db"), Pki(data), public_url=settings["PUBLIC_URL"] or "https://unset",
                        artifacts_dir=data / "artifacts", device_cert_days=settings.number("DEVICE_CERT_DAYS"),
                        offline_floor=settings.number("OFFLINE_AFTER_SECONDS"),
                        max_artifact_bytes=settings.number("MAX_UPLOAD_MB") * 1024 * 1024,
                        checkpoint_every=max(1, settings.number("CHECKPOINT_EVERY_EVENTS")),
                        checkpoint_interval=max(60, settings.number("CHECKPOINT_INTERVAL_SECONDS")),
                        escrow_private_key=escrow_private_key(settings))


def emit(args, payload, text: str) -> None:
    if args.json:
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    else:
        sys.stdout.write(text.rstrip("\n") + "\n")


# --- commands --------------------------------------------------------------------------------

def cmd_init(args, settings: Settings) -> int:
    url = args.public_url or settings["PUBLIC_URL"]
    if not re.fullmatch(r"https://[A-Za-z0-9.:\[\]-]+(:\d+)?(/[A-Za-z0-9._/-]*)?", url or ""):
        raise SystemExit("boswas-cp: --public-url must be the https:// URL devices use")
    data = Path(settings["DATA_DIR"])
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(data, 0o700)
    (data / "artifacts").mkdir(mode=0o750, exist_ok=True)
    pki = Pki(data)
    pki.initialize(args.server_name)
    store = Store(data / "control-plane.db")
    os.chmod(data / "control-plane.db", 0o600)
    cp = ControlPlane(store, pki, public_url=url, artifacts_dir=data / "artifacts")
    cp.ensure_default_policy()
    result = {"data_dir": str(data), "public_url": url, "server_ca": str(pki.server_ca_crt)}
    if not store.one("SELECT 1 FROM operators LIMIT 1"):
        result["admin"] = cp.add_operator(LOCAL_ADMIN.actor, args.admin, "admin")
    text = (f"Control Plane initialised in {data}\n"
            f"Devices pin this CA (CONTROL_PLANE_CA): {pki.server_ca_crt}\n")
    if "admin" in result:
        text += (f"Administrator '{args.admin}' API token (shown once; store it safely):\n"
                 f"  {result['admin']['token']}\n")
    emit(args, result, text)
    return 0


def cmd_serve(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if not settings["PUBLIC_URL"]:
        raise SystemExit("boswas-cp: set PUBLIC_URL in the configuration")
    cp.public_url = settings["PUBLIC_URL"].rstrip("/")
    try:
        sso = oidc.settings_from(settings.values, os.environ.get("CREDENTIALS_DIRECTORY"))
    except ValueError as exc:
        raise SystemExit(f"boswas-cp: single sign-on: {exc}") from None
    sessions = oidc.Sessions()
    api = Api(cp, CompositeAuthenticator(LocalTokenAuthenticator(cp.store), sessions),
              dashboard=Path(settings["DASHBOARD_DIR"]), max_upload=settings.number("MAX_UPLOAD_MB") * 1024 * 1024,
              oidc_login=oidc.OidcLogin(sso, sessions) if sso else None)
    listeners = [(DEVICE, settings["LISTEN_ADDRESS"], settings.number("LISTEN_PORT"), cp.pki.server_context())]
    if settings["OPERATOR_LISTEN_PORT"]:                  # empty: no operator API (administer with boswas-cp)
        listeners.append((OPERATOR, settings["OPERATOR_LISTEN_ADDRESS"], settings.number("OPERATOR_LISTEN_PORT"),
                          cp.pki.operator_context()))
        if listeners[1][2] == listeners[0][2]:
            raise SystemExit("boswas-cp: LISTEN_PORT and OPERATOR_LISTEN_PORT must differ")
    servers = [serve(api, context, host, port, listener) for listener, host, port, context in listeners]
    sweeper = Sweeper(cp)
    sweeper.start()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    log = logging.getLogger("boswas-control-plane")
    for listener, host, port, _ in listeners:
        log.info("%s port listening on %s:%s", listener, host, port)
        sys.stdout.write(f"boswas-cp: {listener} port on https://{host}:{port}\n")
    log.info("devices use %s", cp.public_url)
    if sso:
        log.info("dashboard single sign-on with %s (%s)", sso.issuer, "confidential client" if sso.client_secret
                 else "public client with PKCE")
    sys.stdout.flush()
    stop.wait()
    sweeper.stop()
    for server in servers:
        server.shutdown()
        server.server_close()
    return 0


def cmd_operator(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "add":
        result = cp.add_operator(LOCAL_ADMIN.actor, args.name, args.role)
        emit(args, result, f"operator {args.name} ({args.role}) API token (shown once):\n  {result['token']}")
    elif args.action == "disable":
        emit(args, cp.disable_operator(LOCAL_ADMIN.actor, args.name), f"operator {args.name} disabled")
    else:
        ops = cp.list_operators()
        emit(args, {"operators": ops}, "\n".join(f"{o['name']:20} {o['role']:9} {'disabled' if o['disabled'] else ''}"
                                                 for o in ops) or "no operators")
    return 0


def cmd_token(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    result = cp.create_enrollment_token(LOCAL_ADMIN, profile=args.profile, policy_name=args.policy,
                                        ttl_hours=args.ttl_hours, allow_ephemeral=args.allow_ephemeral,
                                        max_uses=args.max_uses, description=args.description,
                                        device_id=args.device)
    emit(args, result, f"enrollment token (shown once; expires {result['expires_at']}, {result['max_uses']} use(s)):\n"
                       f"  {result['token']}")
    return 0


def cmd_artifact(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    row = cp.import_artifact_file(LOCAL_ADMIN, Path(args.file), args.name)
    emit(args, row, f"stored {row['file_name']} ({row['kind']}, {row['machine'] or 'architecture unknown'}) "
                    f"sha256 {row['sha256']}")
    return 0


def cmd_catalog(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "list":
        apps = cp.list_applications()
        emit(args, {"applications": apps}, "\n".join(f"{a['app_id']:36} {a['version']:12} {a['status']:12} "
                                                     f"{a['support']}" for a in apps) or "the catalog is empty")
        return 0
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if args.installer:
        cp.import_artifact_file(LOCAL_ADMIN, Path(args.installer))
    app = cp.upsert_application(LOCAL_ADMIN, {"manifest": manifest})
    emit(args, app, f"{app['app_id']} {app['version']} in the catalog ({app['support']})")
    return 0


def cmd_policy(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "list":
        pols = cp.list_policies()
        emit(args, {"policies": pols}, "\n".join(f"{p['version']:24} {p['devices']} device(s)" for p in pols))
        return 0
    body = json.loads(Path(args.file).read_text(encoding="utf-8"))
    policy = cp.publish_policy(LOCAL_ADMIN, body)
    emit(args, policy, f"published {policy['version']} (signed)")
    return 0


def cmd_device(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "retire":
        emit(args, cp.retire_device(LOCAL_ADMIN, args.device_id), f"device {args.device_id} retired")
        return 0
    devices = cp.list_devices()
    emit(args, {"devices": devices}, "\n".join(f"{d['device_id']}  {d['status']:8} {d['connection']:8} "
                                               f"{d['name'] or ''}" for d in devices) or "no devices")
    return 0


def cmd_events(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "verify":
        return audit_verify(args, cp)
    events = cp.events(limit=args.limit)
    emit(args, {"events": events}, "\n".join(f"{e['occurred_at']} {e['type']:24} {e['actor']:30} "
                                             f"{e['device_id'] or ''}" for e in events))
    return 0


def audit_verify(args, cp: ControlPlane) -> int:
    external = read_checkpoint_file(Path(args.checkpoints)) if getattr(args, "checkpoints", None) else None
    public = Path(args.public_key).read_text() if getattr(args, "public_key", None) else None
    result = cp.verify_events(public_pem=public, external=external)
    last = result["last_checkpoint"]
    text = (f"audit trail {'intact' if result['valid'] else 'TAMPERED'}: {result['events']} events, "
            f"{result['checkpoints']} signed checkpoint(s)")
    if last:
        text += (f"; the newest (#{last['sequence']}, {last['created_at']}) covers {last['event_count']} events, "
                 f"{result['uncovered_events']} newer event(s) not yet covered")
    text += "".join(f"\n  {p}" for p in result["problems"])
    text += "".join(f"\n  warning: {w}" for w in result["warnings"])
    if external is None:
        text += "\n  (compare with the checkpoints your SIEM keeps: --checkpoints FILE --public-key FILE)"
    emit(args, result, text)
    return 0 if result["valid"] else 1


def cmd_audit(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "verify":
        return audit_verify(args, cp)
    if args.action == "checkpoint":
        made = cp.audit.checkpoint()
        emit(args, made or {"checkpoint": None}, f"checkpoint {made['sequence']} signed ({made['event_count']} events)"
             if made else "no new events since the last checkpoint")
        return 0
    if args.action == "public-key":
        cp.audit.ensure_key()
        sys.stdout.write(cp.audit.public_key())
        return 0
    lines = "".join(json.dumps(e, sort_keys=True, separators=(",", ":")) + "\n" for e in cp.audit.envelopes())
    if args.output:
        Path(args.output).write_text(lines, encoding="ascii")
        emit(args, {"checkpoints": len(cp.audit.envelopes()), "output": args.output},
             f"{len(cp.audit.envelopes())} checkpoint(s) written to {args.output}")
    else:
        sys.stdout.write(lines)
    return 0


def cmd_escrow(args, settings: Settings) -> int:
    """Create the escrow key: the private key root-only outside the data directory, the public key in it."""
    from boswas_agent import escrow as fmt
    cp = open_control_plane(settings)
    private = Path(args.private_key or settings["ESCROW_PRIVATE_KEY_FILE"])
    if cp.pki.escrow_pub.exists():
        emit(args, {"key_id": fmt.key_id(cp.pki.escrow_pub.read_text()), "created": False},
             f"the escrow key exists ({cp.pki.escrow_pub}); it is never replaced, so escrowed keys stay readable")
        return 0
    if private.exists():
        raise SystemExit(f"boswas-cp: {private} exists but {cp.pki.escrow_pub} does not; restore the public key "
                         "(openssl pkey -in KEY -pubout) instead of making a new key")
    private.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    public = fmt.generate_key(private)
    cp.pki.escrow_pub.write_text(public)
    os.chmod(cp.pki.escrow_pub, 0o644)
    data_owner = os.stat(cp.pki.dir)
    if os.geteuid() == 0:
        os.chown(cp.pki.escrow_pub, data_owner.st_uid, data_owner.st_gid)
    emit(args, {"key_id": fmt.key_id(public), "created": True, "private_key": str(private)},
         f"escrow key {fmt.key_id(public)} created.\n"
         f"  private key (root only; back it up offline, devices' keys cannot be read without it): {private}\n"
         f"  public key: {cp.pki.escrow_pub}\n"
         "Restart the Control Plane; devices escrow their recovery keys at their next heartbeat.")
    return 0


def cmd_recovery_key(args, settings: Settings) -> int:
    cp = open_control_plane(settings)
    if args.action == "list":
        keys = cp.recovery.list(device_id=args.device, key_id=args.key_id)
        emit(args, {"recovery_keys": keys}, "\n".join(
            f"{k['short_id']}  {k['device_id']}  {k['state']:10} escrowed {k['escrowed_at']}  "
            f"retrieved {k['retrieved_count']}x" for k in keys) or "no recovery keys")
        return 0
    if not args.device_id or not args.key_id_arg:
        raise SystemExit("boswas-cp: recovery-key show needs DEVICE_ID and KEY_ID (32 hex digits)")
    result = cp.recovery.reveal(Principal(f"local-admin:{os.environ.get('SUDO_USER') or 'root'}", "admin"),
                                args.device_id, args.key_id_arg, {"reason": args.reason or ""})
    emit(args, result, f"recovery key {result['short_id']} of device {result['device_id']}:\n"
                       f"  {result['recovery_key']}\n"
                       "The retrieval is in the audit trail; the device replaces this key at its next heartbeat.")
    return 0


def cmd_ca(args, settings: Settings) -> int:
    pki = Pki(Path(settings["DATA_DIR"]))
    sys.stdout.write(pki.server_ca_crt.read_text())
    return 0


def cmd_sweep(args, settings: Settings) -> int:
    emit(args, open_control_plane(settings).sweep(), "sweep done")
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p = argparse.ArgumentParser(prog="boswas-cp", parents=[common], allow_abbrev=False,
                                description="Boswas Control Plane administration.")
    p.add_argument("--config", default=str(CONFIG))
    p.add_argument("--version", action="version", version=f"boswas-cp {__version__}")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    def add(name, handler, help_text):
        s = sub.add_parser(name, parents=[common], help=help_text, allow_abbrev=False)
        s.set_defaults(handler=handler)
        return s

    s = add("init", cmd_init, "create keys, certificates, the database and the first administrator")
    s.add_argument("--public-url", help="https:// URL devices use")
    s.add_argument("--server-name", action="append", required=True, help="DNS name or IP of the server (repeat)")
    s.add_argument("--admin", default="admin", help="name of the first administrator")
    add("serve", cmd_serve, "run the Control Plane")
    s = add("operator", cmd_operator, "operator accounts")
    s.add_argument("action", choices=("add", "list", "disable"))
    s.add_argument("name", nargs="?")
    s.add_argument("--role", choices=("viewer", "operator", "admin"), default="viewer")
    s = add("token", cmd_token, "enrollment tokens")
    s.add_argument("action", choices=("create",))
    s.add_argument("--profile")
    s.add_argument("--policy")
    s.add_argument("--ttl-hours", type=int, default=24)
    s.add_argument("--max-uses", type=int, default=1)
    s.add_argument("--allow-ephemeral", action="store_true")
    s.add_argument("--description")
    s.add_argument("--device", help="only this device may enroll with it (required to re-enroll an enrolled device)")
    s = add("artifact", cmd_artifact, "store an installer")
    s.add_argument("action", choices=("add",))
    s.add_argument("file")
    s.add_argument("--name")
    s = add("catalog", cmd_catalog, "application catalog")
    s.add_argument("action", choices=("add", "list"))
    s.add_argument("manifest", nargs="?")
    s.add_argument("--installer")
    s = add("policy", cmd_policy, "device policies")
    s.add_argument("action", choices=("publish", "list"))
    s.add_argument("file", nargs="?")
    s = add("device", cmd_device, "devices")
    s.add_argument("action", choices=("list", "retire"))
    s.add_argument("device_id", nargs="?")
    s = add("events", cmd_events, "audit trail")
    s.add_argument("action", choices=("list", "verify"))
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--checkpoints", help="checkpoints kept elsewhere (export file or journal lines)")
    s.add_argument("--public-key", help="the audit public key (as published, not read from this server)")
    s = add("audit", cmd_audit, "signed audit-trail checkpoints")
    s.add_argument("action", choices=("verify", "checkpoint", "export", "public-key"))
    s.add_argument("--checkpoints", help="checkpoints kept elsewhere (export file or journal lines)")
    s.add_argument("--public-key", help="the audit public key (as published, not read from this server)")
    s.add_argument("--output", help="export: write the checkpoints to this file")
    s = add("escrow", cmd_escrow, "the key devices escrow their disk recovery keys to")
    s.add_argument("action", choices=("init",))
    s.add_argument("--private-key", help="where the private key goes (default ESCROW_PRIVATE_KEY_FILE)")
    s = add("recovery-key", cmd_recovery_key, "escrowed disk recovery keys")
    s.add_argument("action", choices=("list", "show"))
    s.add_argument("device_id", nargs="?")
    s.add_argument("key_id_arg", nargs="?", metavar="key_id")
    s.add_argument("--device", help="list: only this device")
    s.add_argument("--key-id", help="list: the 8 digits shown at boot, or the whole ID")
    s.add_argument("--reason", help="show: why the key is needed (10 to 500 characters; audited)")
    add("ca-certificate", cmd_ca, "print the CA certificate devices pin")
    add("sweep", cmd_sweep, "mark silent devices offline, expire commands")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "json"):
        args.json = False
    if not getattr(args, "handler", None):
        parser.print_help()
        return 2
    settings = Settings.load(Path(args.config))
    logging.basicConfig(stream=sys.stderr, format="%(levelname)s: %(message)s",
                        level={"debug": logging.DEBUG, "warning": logging.WARNING, "error": logging.ERROR}.get(
                            settings["LOG_LEVEL"], logging.INFO))
    for needed, action in (("name", ("add", "disable")), ("device_id", ("retire",)), ("manifest", ("add",)),
                           ("file", ("publish",))):
        if getattr(args, "action", None) in action and hasattr(args, needed) and not getattr(args, needed):
            parser.error(f"{args.command} {args.action} needs {needed.replace('_', ' ')}")
    try:
        return args.handler(args, settings)
    except AuditError as exc:
        sys.stderr.write(f"boswas-cp: {exc}\n")
        return 1
    except ServiceError as exc:
        sys.stderr.write(f"boswas-cp: {exc.code}: {exc.message}\n")
        for detail in exc.details[:10]:
            sys.stderr.write(f"  {detail}\n")
        return 1
