# Boswas Control Plane

The management server for Boswas OS devices: device registry, enrollment,
heartbeats and inventory, typed management commands, signed device policies,
the catalog of 64-bit Windows applications, the audit trail with signed
checkpoints, certificate renewal, and a web dashboard with single sign-on.

| | |
|-|-|
| **Source** | `control-plane/` |
| **Package** | `boswas-control-plane`, built by `build/scripts/build-packages.sh` into `server/`; never part of the device image |
| **Stack** | Python 3 standard library, SQLite, `openssl` (ADR-0017) |
| **Not included** | Boswas ID (operators use local API tokens, or sign in to the dashboard through the organisation's OpenID Connect provider, ADR-0065), organisation hierarchy, multi-tenancy, a remote shell of any kind |

## Architecture

```
                         BOSWAS CONTROL PLANE  (boswas-cp serve)
   ┌──────────────────────────────────────────────────────────────────────┐
   │ operator port :9443                     device port :8443              │
   │  dashboard (static, CSP)                 enrollment, device API         │
   │  operator API, Bearer token              mutual TLS (device CA)         │
   │  no client-certificate request           HTTPS API /api/v1 (api.py)     │
   │                                                                        │
   │ service.py: device registry · heartbeat · inventory · typed commands    │
   │             · application catalog · artifacts · policies · events       │
   │ escrow.py:  escrowed disk recovery keys (ciphertext only)               │
   │ pki.py:     server CA · device CA · TLS certificate · Ed25519 keys      │
   │ store.py:   SQLite (WAL), hash-chained events                           │
   │ audit.py:   signed checkpoints of the event chain                       │
   │ oidc.py:    single sign-on for the dashboard (OpenID Connect)           │
   │ sweeper.py: offline detection · command expiry · checkpoints            │
   └──────────────────────────────────┬─────────────────────────────────────┘
                                      │  typed commands, signed policies
                              boswas-device-agent  (device-management/README.md)
                                      │
                              boswas-session-agent ─► boswas-winapp ─► Wine
```

The Control Plane shares the device agent's protocol code: `commands.py`,
`policydoc.py`, `privacy.py` and the message schemas, plus boswas-compat's
manifest validator. A command or policy the Control Plane accepts is exactly
one the device accepts, and every document a device sends is checked
against the same privacy allowlists before anything is stored.

## Installing and running

```sh
apt install ./boswas-control-plane_1.0~alpha3_all.deb      # creates the system user boswas-cp
sudo -u boswas-cp boswas-cp init --public-url https://cp.example:8443 \
     --server-name cp.example --server-name 10.20.0.5      # prints the first administrator's token
sudoedit /etc/boswas-control-plane/control-plane.conf      # PUBLIC_URL, LISTEN_*, OPERATOR_LISTEN_*
sudo systemctl enable --now boswas-control-plane.service
```

- **What `init` creates in `/var/lib/boswas-control-plane` (0700):**
  - two CAs (server and device);
  - the TLS server certificate for the given names;
  - the Ed25519 policy key and, since ADR-0069, the Ed25519 audit key
    (`keys/audit-signing.{key,pub}`; an older installation gets it at the
    first checkpoint);
  - the database and the signed `default` policy.
- **The escrow key of disk recovery keys** (ADR-0070) is made separately,
  as root, once: `sudo boswas-cp escrow init [--private-key FILE]`. The
  private key (RSA-3072) goes to `ESCROW_PRIVATE_KEY_FILE`, by default
  `/etc/credstore/boswas-cp.recovery-escrow-key` (0600, directory 0700,
  outside the data directory), which the service receives through
  systemd's `ImportCredential=boswas-cp.recovery-escrow-key`; the public
  key to `keys/recovery-escrow.pub` in the data directory. Restart the
  service; devices escrow their keys at their next heartbeat. The key is
  never replaced (a second `escrow init` only prints its ID), so that
  every escrowed key stays readable: **back the private key up offline**.
  Without it nobody can read an escrowed key; with it and a copy of the
  database, anybody can. Without the private key on the server devices
  still escrow (they need the public key only), and keys are retrieved
  with `boswas-cp recovery-key show` on a host that has it.
- **Devices pin the server CA:** `boswas-cp ca-certificate` prints it;
  distribute it to devices as `CONTROL_PLANE_CA`.
- **The service** runs as `boswas-cp`, with no capabilities and systemd
  sandboxing. It does nothing until `init` has run (`ConditionPathExists`).
- **Two ports, disjoint APIs:**
  - **device port:** asks for an optional client certificate from the
    device CA; serves enrollment, the device endpoints and installer
    downloads;
  - **operator port:** never asks for a client certificate, so browsers
    show no certificate prompt; serves the dashboard and the operator
    endpoints;
  - both answer `GET /health`; any other endpoint requested on the wrong
    port is refused with `404 WRONG_PORT`;
  - restrict the operator port to the administration network with the
    firewall; with `OPERATOR_LISTEN_PORT=""` there is no remote
    administration at all (only `boswas-cp` on the server).

| Setting | Default | Meaning |
|---------|---------|---------|
| `LISTEN_ADDRESS`, `LISTEN_PORT` | `0.0.0.0`, `8443` | Device port: enrollment and the device API (mutual TLS) |
| `PUBLIC_URL` | (required) | The URL devices use (the device port) |
| `OPERATOR_LISTEN_ADDRESS`, `OPERATOR_LISTEN_PORT` | `0.0.0.0`, `9443` | Operator port: dashboard and operator API; empty port disables it |
| `DATA_DIR` | `/var/lib/boswas-control-plane` | Keys, database, installers |
| `DASHBOARD_DIR` | `/usr/share/boswas-control-plane/dashboard` | Static dashboard |
| `DEVICE_CERT_DAYS` | `365` | Device certificate validity; devices renew after two thirds of it |
| `OFFLINE_AFTER_SECONDS` | `180` | Offline after `max(this, 3 × heartbeat)` |
| `MAX_UPLOAD_MB` | `4096` | Installer upload limit |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_REDIRECT_URL`, `OIDC_SCOPES`, `OIDC_ROLE_CLAIM`, `OIDC_ADMIN_VALUES`, `OIDC_OPERATOR_VALUES`, `OIDC_VIEWER_VALUES`, `OIDC_PROVIDER_NAME`, `OIDC_CA_FILE`, `OIDC_SESSION_HOURS`, `OIDC_CLIENT_SECRET_FILE` | empty issuer: none | Single sign-on for the dashboard; see [Single sign-on](#single-sign-on-for-the-dashboard) |
| `CHECKPOINT_EVERY_EVENTS`, `CHECKPOINT_INTERVAL_SECONDS` | `100`, `3600` | A signed audit checkpoint after this many new events, and at least this often while there are new events |
| `ESCROW_PRIVATE_KEY_FILE` | `/etc/credstore/boswas-cp.recovery-escrow-key` | The escrow private key of disk recovery keys, read only without the systemd credential `boswas-cp.recovery-escrow-key` (ADR-0070) |

### Administration (`boswas-cp`, on the server)

```
boswas-cp operator add NAME --role viewer|operator|admin    # prints the API token once
boswas-cp token create [--profile P] [--policy NAME] [--ttl-hours N] [--max-uses N] [--allow-ephemeral]
                       [--device DEVICE_ID]
boswas-cp artifact add setup.exe
boswas-cp catalog add app.json [--installer setup.exe]
boswas-cp policy publish policy.json
boswas-cp device list | retire DEVICE_ID
boswas-cp events list | verify
boswas-cp audit verify [--checkpoints FILE] [--public-key FILE] | checkpoint | export [--output FILE] | public-key
boswas-cp escrow init [--private-key FILE]                    # as root, once (ADR-0070)
boswas-cp recovery-key list [--device DEVICE_ID] [--key-id ID]   # ID: the 8 digits shown at boot, or all 32
boswas-cp recovery-key show DEVICE_ID KEY_ID --reason TEXT        # audited; the device replaces the key
```

`recovery-key show` needs the whole 32-digit key ID (from `list`) and a
reason of 10 to 500 characters, and is recorded with the actor
`local-admin:<SUDO_USER, or root>`.

Reference: `boswas-cp(1)`.

## Authentication and roles

- **Devices:**
  - a client certificate issued by the device CA at enrollment;
  - it must be the certificate the registry holds for the device in the
    request path, and the device must be active;
  - re-enrollment revokes the old certificate; retirement revokes the device;
  - an enrolled device can only re-enroll with a token issued for its ID
    (`token create --device`); any other token is refused with
    `DEVICE_ALREADY_ENROLLED`.
- **Operators:**
  - `Authorization: Bearer bcp_<id>_<secret>`;
  - tokens are stored as scrypt hashes and shown once;
  - repeated failures from one address are throttled (HTTP 429). The
    limit is per address, so many failures behind one NAT also delay valid
    operators there for up to a minute; it protects the server from scrypt
    floods, since tokens themselves are not guessable.

  | Role | May |
  |------|-----|
  | viewer | Read everything |
  | operator | Also create and cancel commands |
  | admin | Also manage the catalog, policies, enrollment tokens, operators and devices, and retrieve escrowed disk recovery keys (ADR-0070) |

- **Single sign-on** (ADR-0065): operators may sign in to the dashboard
  with the organisation's OpenID Connect provider instead; see below.
  Boswas ID is not implemented.

### Single sign-on for the dashboard

With `OIDC_ISSUER` set, the dashboard's sign-in page offers "Sign in
with PROVIDER" (any provider that signs ID tokens with RS256: Microsoft
Entra ID, Okta, Google, Keycloak). Register a web application at the
provider with the redirect URL
`https://<operator address>:9443/api/v1/auth/oidc/callback` and the
authorization code flow.

- **Flow:** authorization code with PKCE (S256); the state is single-use,
  ten minutes, bound to the browser by a cookie; the ID token's signature
  (the provider's published keys), issuer, audience and `azp`, times and
  nonce are checked. Sign-ins in progress are limited to 10 per client
  (an IPv4 address or an IPv6 /64) and 10,000 in all; a new one pushes out
  the oldest instead of being refused, so nobody can lock others out of
  single sign-on by starting sign-ins without credentials (since the
  internal security review of round 8; someone with very many addresses
  starting more than 10,000 within another person's sign-in can still
  make that person start again). Multi-tenant Entra issuers are not supported: name
  one tenant (`https://login.microsoftonline.com/<tenant ID>/v2.0`).
- **Roles:** the claim `OIDC_ROLE_CLAIM` (`groups`, or `roles` for
  application roles, which Entra ID recommends for users in many groups)
  must hold one of the values configured for viewer, operator or admin;
  the highest wins, none is no access. Entra's "too many groups" answer
  is refused with that advice.
- **Sessions:** `bcs_...` tokens, kept in memory as hashes, 8 hours by
  default (`OIDC_SESSION_HOURS`, 1 to 24), revoked on sign-out; a restart
  of the service signs everyone out.
- **The client secret** is never in `control-plane.conf`: put it in
  systemd's credential store, `/etc/credstore/boswas-cp.oidc-client-secret`
  (root only; the unit has `ImportCredential=`), or, without systemd, in
  `OIDC_CLIENT_SECRET_FILE` (mode 0600 or 0640). A provider that needs no
  secret works without one (a public client).
- **Break-glass:** the local operator tokens keep working when the
  provider cannot be reached.
- **Audit:** each sign-in (`OPERATOR_CHANGED`, `signed-in`, with the
  provider's issuer and subject) and each refusal (`SECURITY_EVENT`,
  `sign-in-refused`, with the reason's code); refusals count towards the
  per-address throttle. The actor is `oidc:NAME#REF`: NAME the display
  claim (`preferred_username`, `email`, `upn`, `name` or the subject),
  REF the first 16 hex digits of the SHA-256 of `issuer#subject`, so two
  people with the same display name, or a person who changed theirs, are
  told apart (since the security review).

The routes are in `docs/architecture/platform-contracts.md`, section 5.

## API (`/api/v1`)

Requests and responses are JSON; errors are `{"error": {"code", "message"}}`.

### Device endpoints (device port, mutual TLS)

| Method and path | Purpose |
|-----------------|---------|
| `POST /enroll` | One-time token and CSR in; device certificate and pinned policy key out (no client certificate needed) |
| `POST /devices/{id}/heartbeat` | Liveness. Returns the current policy version, pending commands, next interval, inventory request, and `recovery_key_rotation` while a retrieved recovery key is still the device's (ADR-0070) |
| `POST /devices/{id}/certificate` | Certificate renewal (ADR-0069): a CSR for a new key in, a new certificate out, over the current, unexpired certificate. Refused for the current key (`KEY_REUSED`, keys compared in a canonical encoding), an expired certificate (`CERTIFICATE_EXPIRED`: enroll again) and a retired device. The replaced certificate works until the device first uses the new one. Since the security review a renewal is accepted only while the presented certificate is still the device's current or hand-over one, checked in the same transaction as the update: a re-enrolment or retirement during a renewal wins (`CERTIFICATE_REVOKED`), so a stolen certificate cannot outlive a re-enrolment |
| `GET /devices/{id}/recovery-key-escrow` | The escrow public key, its ID and algorithm (ADR-0070); 404 `ESCROW_NOT_CONFIGURED` without one |
| `POST /devices/{id}/recovery-keys` | A disk recovery key, as RSA-OAEP ciphertext (`boswas-recovery-key-escrow/1`); stored as ciphertext only, checked by decryption where the server holds the private key; a newer key of the same volume supersedes the older ones |
| `PUT /devices/{id}/inventory` | Allowlisted inventory |
| `POST /devices/{id}/status`, `POST /devices/{id}/compliance` | Posture (TELEMETRY_POLICY=security) |
| `POST /devices/{id}/events` | Device events |
| `GET /devices/{id}/commands/pending` | Queued commands (become SENT; delivered again until acknowledged) |
| `POST /devices/{id}/commands/{cid}/ack` | ACKNOWLEDGED or RUNNING |
| `POST /devices/{id}/commands/{cid}/result` | SUCCEEDED, FAILED or EXPIRED |
| `GET /devices/{id}/policy` | The signed policy assigned to the device |
| `GET /artifacts/{sha256}` | An installer of a catalogued application |

### Operator endpoints (operator port, Bearer token)

| Method and path | Role |
|-----------------|------|
| `GET /health` | public (both ports) |
| `GET /auth/methods`, `GET /auth/oidc/start`, `GET /auth/oidc/callback`, `POST /auth/oidc/session` | operator port, no credentials (the sign-in steps; ADR-0065) |
| `POST /auth/logout` | viewer (revokes the presented single sign-on session) |
| `GET /me`, `GET /summary` | viewer |
| `GET /devices`, `GET /devices/{id}`, `/status`, `/inventory`, `/applications`, `/commands`, `/events` | viewer |
| `PATCH /devices/{id}` (name, profile, policy), `POST /devices/{id}/retire` | admin |
| `POST /devices/{id}/commands`, `POST /devices/{id}/commands/{cid}/cancel` | operator |
| `GET /commands`, `GET /events`, `GET /applications`, `GET /artifacts`, `GET /policies[/{name}]` | viewer |
| `POST /applications`, `DELETE /applications/{id}`, `POST /artifacts`, `POST /policies` | admin |
| `GET /events/verify`, `GET/POST /enrollment-tokens`, `POST /enrollment-tokens/{id}/revoke`, `GET/POST /operators`, `POST /operators/{name}/disable` | admin |
| `GET /recovery-keys` (`device_id`, `key_id`: 8 or 32 hex digits, `state`), `GET /devices/{id}/recovery-keys` | viewer: IDs, dates, who retrieved a key and when; never a key (ADR-0070) |
| `POST /devices/{id}/recovery-keys/{key_id}/retrieve` | admin, with `{"reason": "..."}` (10 to 500 characters): the key, `Cache-Control: no-store`; audited before it is answered, and the device is asked to replace it |

## Typed commands

```http
POST /api/v1/devices/{id}/commands
{"type": "INSTALL_APPLICATION", "application_id": "com.example.app", "ttl_seconds": 86400,
 "idempotency_key": "rollout-42"}
```

- **Allowed fields:** `type`, `application_id`, `version` (UPDATE_AGENT),
  `ttl_seconds` (60 s to 7 days, default 24 h) and `idempotency_key`.
  Anything else is refused.
- **Payloads come from the Control Plane:**
  - the catalog for INSTALL/UPDATE;
  - the device's assigned policy for APPLY_POLICY.
- **Validation:** the device agent's code validates every command.
- **Refused:** application commands for unknown or non-installable catalog
  entries, and types the device's policy does not allow.
- **Idempotent:** the same idempotency key, or the same pending operation,
  returns the existing command.

Lifecycle:

```
QUEUED ─► SENT ─► ACKNOWLEDGED ─► RUNNING ─► SUCCEEDED | FAILED
  │         └──────────────────────────────► EXPIRED   (expiry passed before a result)
  └► CANCELLED (only while queued)
```

The sweeper:

- expires undelivered and unacknowledged commands at their expiry;
- marks commands still RUNNING a day after expiry as `FAILED` (`NO_RESULT`).

There is no command type that carries a shell command, script, program path
or code (ADR-0019). The tests check that the API refuses `EXECUTE_SHELL_COMMAND`
and untyped fields, and that a device rejects such a command even when it is
written straight into the database.

## Application catalog

- **Entries:** compatibility manifests (format v1) validated by boswas-compat's
  validator. Each must pin its installer's SHA-256, and that installer must
  have been uploaded (`POST /artifacts`).
- **Uploads:** stored content-addressed. The Control Plane reads the
  installer's type and PE or MSI architecture.
- **Support** is computed:

  | `support` | Meaning |
  |-----------|---------|
  | `SUPPORTED` | x86_64, no missing components: installable |
  | `UNSUPPORTED_ARCHITECTURE` | An architecture Boswas OS does not run (only x86_64 and x86 are installable) |
  | `MISSING_DEPENDENCIES` | Needs runtime components or winetricks verbs Boswas does not provide |

- **Architecture must match the installer (ADR-0022):**
  - a manifest's `architecture` (`x86_64` or `x86`) must match the uploaded
    installer's PE header; otherwise `ARCHITECTURE_MISMATCH`;
  - x86 entries are installable; a device whose 32-bit runtime
    (`wine32:i386`) was removed refuses them before downloading and reports
    `UNSUPPORTED_ARCHITECTURE`.

## Policies

- **Versions:** `POST /policies` publishes a new version of a named policy
  (sequence + 1, issued now), validated and signed with the Ed25519 policy
  key.
- **Assignment:** devices use the latest version of the policy assigned to
  them (`default` unless a token or an administrator chose another).
- **Delivery:** the heartbeat tells a device a newer version exists; the
  device fetches it, verifies it against the key pinned at enrollment and
  applies it (ADR-0020).
- **Contents:**
  - WinCompat rules: allowed catalog statuses, unlisted applications and
    their sandbox, installer size limit, blocked and allowed application
    IDs;
  - agent settings: heartbeat and inventory intervals, allowed command
    types;
  - agent updates (manual or managed);
  - since ADR-0069, optionally: `compat.direct_wine` (`deny`, the
    default, or `allow`: Wine outside the sandbox), `updates.channel`
    (`dev`, `qa`, `stable`: the device's APT channel) and
    `security.required_edr` (the EDR agent `boswas status` requires:
    `mdatp`, `wazuh-agent`, `falcon-sensor` or a systemd service name);
    since ADR-0070 `security.require_secure_boot` (`true`: an installed
    device with Secure Boot off fails its `secure-boot` check, is
    `NON_COMPLIANT` and its desktop says so) and `security.tpm_pcrs` (the
    PCRs a device seals its disk's TPM protector to: 7, plus any of 4, 9
    and 14; applied at the next sealing); and
    `security.max_update_pause_days` (0 to 35: the longest an
    administrator of a device may pause its automatic updates in Settings
    > Boswas Update; 0 means never; without it the device's own 35 days.
    In the policy editor: "Pausing updates in Settings". A pause that is
    longer ends when the device applies the policy; a paused device shows
    its `updates` check as a warning). They are left out unless set, so
    older agents keep accepting policies without them; an older agent
    refuses a policy that uses them.
- **Validation:** `require_apparmor` must be true; invalid policies are
  refused when published.

## Events and audit

- **Event types:**
  - device lifecycle: `DEVICE_REGISTERED`, `DEVICE_ONLINE`, `DEVICE_OFFLINE`;
  - applications: `APPLICATION_INSTALLED`, `APPLICATION_REMOVED`,
    `APPLICATION_LAUNCHED`, `APPLICATION_BLOCKED`, `APPLICATION_REPAIRED`;
  - policy and commands: `POLICY_UPDATED`, `COMMAND_CREATED`,
    `COMMAND_COMPLETED`, `COMMAND_FAILED`, `COMMAND_CANCELLED` (an
    operator cancelled a queued command);
  - security: `SECURITY_EVENT` (refused enrollments, rejected policies and
    commands, retirements, maintenance changes, refused single sign-ons,
    renewals refused because the certificate was replaced, failed
    recovery-key retrievals); `CERTIFICATE_RENEWED` (ADR-0069);
    `RECOVERY_KEY_ESCROWED`, `RECOVERY_KEY_RETRIEVED` (who, the key's short
    ID, the volume, the reason) and `RECOVERY_KEY_ROTATED` (ADR-0070; never
    a key or a ciphertext);
  - administration: `CATALOG_UPDATED`, `ARTIFACT_UPLOADED`,
    `ENROLLMENT_TOKEN_CREATED`, `OPERATOR_CHANGED`, `DEVICE_UPDATED`,
    `DEVICE_RETIRED`.
- **What each event records:** the actor (an operator, a device or the
  system), the device and the application.
- **Details are redacted:** no token, secret, password, private key or
  credential field is ever stored.
- **Hash chain:** every event stores the SHA-256 of its predecessor and its
  own content; `GET /events/verify` and `boswas-cp events verify` detect
  edited or removed rows.
- **Signed checkpoints** (ADR-0069): every `CHECKPOINT_EVERY_EVENTS`
  events, or every `CHECKPOINT_INTERVAL_SECONDS` while there are new
  events, the Ed25519 audit key signs the chain's head (sequence, time,
  event count, last event, head hash, the previous checkpoint's hash).
  Each checkpoint is kept in the database, appended to
  `/var/lib/boswas-control-plane/audit/checkpoints.jsonl` and written to
  the journal as `AUDIT_CHECKPOINT {...}`: forward the journal to a SIEM
  so that copies exist outside the server. `boswas-cp audit verify` (and
  `events verify`, `GET /events/verify`) checks the chain, every
  checkpoint and that the trail still holds exactly the events each
  covered; with `--checkpoints FILE` (the SIEM's copies or an export) and
  `--public-key FILE` (the published audit key, not read from the
  server) it also detects deleted checkpoints and a database rolled back
  or rewritten on the server. The dashboard's audit page shows the result.
- **Known limit:** changes after the newest checkpoint held outside the
  server (at most one interval), and changes by someone who holds the
  audit key and every copy of the checkpoints, are not detected.

## Dashboard

`https://<control-plane>:9443/` (the operator port):

- **Pages:**
  - overview (devices online/offline, applications, running applications,
    pending and failed commands, policy status, security events);
  - devices with details (identity, OS, agent, architecture, heartbeat,
    applications, inventory, commands, events, policy);
  - applications, policies, commands and events;
  - enrollment tokens and operators;
  - since round 8: a device's certificate (renewed when, renewal due),
    its Compliance panel with "Endpoint detection and response" and the
    new posture checks, the policy editor's "Device security and
    updates" (update channel, required EDR agent, direct Wine), the audit
    page with the checkpoint verification, and "Sign in with PROVIDER";
    since ADR-0070 the Recovery keys page (find a key by the 8 digits the
    device's boot screen shows), the device's recovery-key panel, the
    retrieve dialog with its reason field (administrators only), and
    "Require Secure Boot" and the TPM's PCRs in the policy editor.
- **Remote actions** on a device's applications create audited typed
  commands; there is no terminal or free-text command anywhere.
- **Hardening:**
  - a strict Content-Security-Policy (no inline script or style, nothing
    from other origins);
  - the operator token, or the single sign-on session token, is kept in
    session storage only and sent as a bearer token; no cookie
    authenticates an API call.

## Tests

| Suite | What it proves |
|-------|----------------|
| `control-plane/tests/test_cp_service.py` (27) | Enrollment (single-use, expiring, revocable and device-bound tokens; forced subject; client-auth only; refusals audited; secrets hashed); registry, re-enrollment and retirement; heartbeat and offline sweep; privacy of device documents; typed commands, lifecycle, expiry, cancellation, idempotency, policy limits; 32-bit catalog entries; policies; policy status and security events in the summary; retired devices read-only; hash chain; operators and roles |
| `control-plane/tests/test_cp_oidc.py` (30) | Single sign-on against a stand-in provider over HTTPS with openssl-signed tokens: the flow, PKCE, state binding, every refusal (signature, algorithm, key, issuer, audience, nonce, expiry, reused state, no role, too many groups), the hand-off cookie, sessions and sign-out (ADR-0065); since the security review, 1,000 starts without credentials not keeping anyone else out, the per-client limit by address and IPv6 /64, and the actor of two accounts with one display name |
| `control-plane/tests/test_cp_audit.py` (13) | Checkpoints and `audit verify`: edited, removed and reordered events, a recomputed chain, deleted and forged checkpoints, a rewrite re-signed on the server caught by an external copy (ADR-0069) |
| `control-plane/tests/test_cp_renewal.py` (10), `test_cp_policy_settings.py` (2), `test_cp_fuzz.py` (3) | Renewal's refusals and hand-over, and since the security review a re-enrolment and a retirement during a renewal, a renewal racing the first use of the new certificate, the same EC key in compressed form; the optional policy settings; random and mutated documents against the API (ADR-0069) |
| `control-plane/tests/test_cp_recovery_keys.py` (8) | Escrow (ADR-0070): only ciphertext stored, bad documents refused, a server without an escrow key, retrieval by an administrator with a reason, audited, then the device's rotation; nothing released without the private key; unknown keys; the routes and their roles; a schema 2 database migrated to 3 |
| `control-plane/tests/test_cp_integration.py` (13) | The real device agent against the real Control Plane over mutual TLS: enrollment, heartbeat, inventory, policy, commands, a remote install with the installer downloaded over mutual TLS, a rogue command rejected by the device, outage and recovery, retirement, authentication and authorisation, device and operator ports serving disjoint APIs, HTTP hygiene; certificate renewal over real mutual TLS (the old certificate refused once the new one was used; expiry leading to re-enrolment); the real agent escrowing its recovery key, its retrieval and the rotation that follows, and a policy requiring Secure Boot making the device `NON_COMPLIANT` (ADR-0070) |
| `control-plane/tests/test_dashboard.py` (15) | Dashboard: CSP-compatible files, no inline code, token in session storage, every API path exists |
| `tests/device/test_device_runtime.sh` | In the image with real Wine, and in the QEMU VM under AppArmor: the full device round trip |
