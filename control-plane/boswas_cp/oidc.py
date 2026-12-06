"""Single sign-on for the dashboard: OpenID Connect, authorization code flow with PKCE.

Any OpenID Connect provider (Microsoft Entra ID, Okta, Google, Keycloak, ...)
that signs its ID tokens with RS256. The flow:

  1. GET /api/v1/auth/oidc/start: a random state, nonce and PKCE verifier are
     kept on the server for ten minutes; the browser gets a cookie that binds
     the state to it (HttpOnly, Secure, SameSite=Lax) and is sent to the
     provider's authorization endpoint (code_challenge_method=S256).
  2. GET /api/v1/auth/oidc/callback?code&state: the state must be one this
     server issued to this browser, unused and not expired. The code is
     exchanged at the token endpoint over verified TLS (with the client
     secret, if one is configured, and the PKCE verifier). The ID token is
     verified: RS256 signature with a key of the provider's JWKS, issuer,
     audience (and azp), expiry, issue time, not-before and nonce. The role
     comes from a claim (OIDC_ROLE_CLAIM, e.g. groups or roles) whose values
     are mapped to viewer, operator or admin; no mapped value: no access.
  3. A session token (bcs_<id>_<secret>, kept only as a SHA-256 hash, valid
     OIDC_SESSION_HOURS) is handed to the dashboard through a one-time cookie
     (HttpOnly, Secure, SameSite=Strict, two minutes) that only
     POST /api/v1/auth/oidc/session reads. The dashboard keeps the token in
     sessionStorage like an operator token and sends it as a bearer token.

The local operator tokens stay as they are (the break-glass access when the
provider is unreachable). Cryptography: RSA PKCS#1 v1.5 signature
verification with SHA-256 in the standard library (a public-key check:
modular exponentiation and a comparison of the whole encoded block, no
parsing of the decrypted value); nothing is signed or decrypted here.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .auth import RANK, ROLES, Principal

CALLBACK_PATH = "/api/v1/auth/oidc/callback"
STATE_COOKIE = "bcp_oidc_state"
HANDOFF_COOKIE = "bcp_oidc_handoff"
STATE_TTL = 600.0
HANDOFF_TTL = 120.0
LEEWAY = 60
MAX_TOKEN_AGE = 600 + LEEWAY          # an ID token issued longer ago than this is refused
MAX_RESPONSE = 1024 * 1024
MAX_ID_TOKEN = 16 * 1024
HTTP_TIMEOUT = 10.0
DISCOVERY_TTL = 3600.0
JWKS_REFRESH_MIN = 60.0
# Sign-ins in progress: at most MAX_PENDING_PER_CLIENT for one client (an IPv4 address or an IPv6 /64), and
# MAX_PENDING in all. A new sign-in pushes out the oldest one (of its client, then of all) instead of being
# refused, so starting sign-ins without credentials cannot lock everyone else out of single sign-on.
MAX_PENDING = 10000
MAX_PENDING_PER_CLIENT = 10
MAX_SESSIONS = 10000
SECRET_CREDENTIAL = "boswas-cp.oidc-client-secret"
SESSION_TOKEN_RE = re.compile(r"^bcs_([0-9a-f]{12})_([A-Za-z0-9_-]{43})$")
CLAIM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:/-]{0,63}$")
# SHA-256 DigestInfo prefix of EMSA-PKCS1-v1_5 (RFC 8017, section 9.2, note 1).
SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


class OidcError(Exception):
    """A refused sign-in. ``code`` is shown to the person (no detail of the token or the provider's answer)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# --- configuration ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class OidcSettings:
    issuer: str
    client_id: str
    redirect_url: str
    client_secret: str | None = field(default=None, repr=False)
    scopes: tuple[str, ...] = ("openid", "profile", "email")
    role_claim: str = "groups"
    role_values: dict = field(default_factory=dict)        # role -> frozenset of claim values
    provider_name: str = "your organisation"
    ca_file: str | None = None
    session_hours: int = 8


def _https(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password \
        and not parts.fragment


def read_client_secret(credentials_dir: str | None, fallback: str) -> str | None:
    """The client secret: systemd's credential (ImportCredential=boswas-cp.oidc-client-secret), else ``fallback``.

    The file must be a regular file nobody else can read (no access for
    others); an unreadable or empty file is no secret (a public client).
    """
    for path in ([Path(credentials_dir) / SECRET_CREDENTIAL] if credentials_dir else []) + \
            ([Path(fallback)] if fallback else []):
        try:
            st = path.stat()
        except OSError:
            continue
        if not path.is_file() or st.st_mode & 0o007:
            raise ValueError(f"{path} must be a regular file that others cannot read (mode 0600 or 0640)")
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            if len(text) > 4096 or "\n" in text:
                raise ValueError(f"{path} must hold the client secret on one line")
            return text
    return None


def settings_from(values: dict, credentials_dir: str | None = None) -> OidcSettings | None:
    """The OIDC settings of control-plane.conf, None when OIDC_ISSUER is empty; ValueError when they are wrong."""
    issuer = values.get("OIDC_ISSUER", "").strip()
    if not issuer:
        return None
    client_id = values.get("OIDC_CLIENT_ID", "").strip()
    redirect = values.get("OIDC_REDIRECT_URL", "").strip()
    if not _https(issuer):
        raise ValueError("OIDC_ISSUER must be an https:// URL")
    if not client_id or len(client_id) > 255 or any(c.isspace() for c in client_id):
        raise ValueError("OIDC_CLIENT_ID is required")
    if not _https(redirect) or urllib.parse.urlsplit(redirect).path != CALLBACK_PATH or "?" in redirect:
        raise ValueError(f"OIDC_REDIRECT_URL must be https://<operator address>{CALLBACK_PATH}")
    scopes = tuple(values.get("OIDC_SCOPES", "openid profile email").split())
    if "openid" not in scopes or not all(re.fullmatch(r"[\x21\x23-\x5b\x5d-\x7e]{1,128}", s) for s in scopes):
        raise ValueError("OIDC_SCOPES must contain openid")
    claim = values.get("OIDC_ROLE_CLAIM", "groups").strip()
    if not CLAIM_RE.fullmatch(claim):
        raise ValueError("OIDC_ROLE_CLAIM is not a claim name")
    role_values = {}
    for role in ROLES:
        raw = values.get(f"OIDC_{role.upper()}_VALUES", "")
        role_values[role] = frozenset(v.strip() for v in raw.split(",") if v.strip())
    if not any(role_values.values()):
        raise ValueError("map at least one claim value to a role (OIDC_ADMIN_VALUES, OIDC_OPERATOR_VALUES, "
                         "OIDC_VIEWER_VALUES)")
    hours = values.get("OIDC_SESSION_HOURS", "8").strip()
    if not hours.isdigit() or not 1 <= int(hours) <= 24:
        raise ValueError("OIDC_SESSION_HOURS must be 1 to 24")
    ca_file = values.get("OIDC_CA_FILE", "").strip() or None
    if ca_file and not Path(ca_file).is_file():
        raise ValueError(f"OIDC_CA_FILE {ca_file} does not exist")
    name = " ".join(values.get("OIDC_PROVIDER_NAME", "").split())[:60] or "your organisation"
    secret = read_client_secret(credentials_dir, values.get("OIDC_CLIENT_SECRET_FILE", "").strip())
    return OidcSettings(issuer, client_id, redirect, secret, scopes, claim, role_values, name, ca_file, int(hours))


# --- tokens -------------------------------------------------------------------------------------------------

def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text) or len(text) % 4 == 1:
        raise OidcError("INVALID_TOKEN", "The sign-in token is malformed.")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int(text: str) -> int:
    return int.from_bytes(b64url_decode(text), "big")


def rsa_key(jwk: dict) -> tuple[int, int]:
    """(n, e) of an RSA signing key of a JWKS; anything else is refused."""
    if not isinstance(jwk, dict) or jwk.get("kty") != "RSA":
        raise OidcError("BAD_KEY", "The provider's key is not an RSA key.")
    if jwk.get("use", "sig") != "sig" or jwk.get("alg", "RS256") != "RS256":
        raise OidcError("BAD_KEY", "The provider's key is not an RS256 signing key.")
    n, e = _int(jwk.get("n", "")), _int(jwk.get("e", ""))
    if not 2048 <= n.bit_length() <= 8192 or e < 3 or e % 2 == 0 or e.bit_length() > 32:
        raise OidcError("BAD_KEY", "The provider's key is too weak or malformed.")
    return n, e


def rs256_verify(key: tuple[int, int], signing_input: bytes, signature: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256 (RFC 8017, 8.2.2): the whole encoded block is compared, never parsed."""
    n, e = key
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    digest_info = SHA256_DIGEST_INFO + hashlib.sha256(signing_input).digest()
    padding = k - len(digest_info) - 3
    if padding < 8:
        return False
    expected = b"\x00\x01" + b"\xff" * padding + b"\x00" + digest_info
    return hmac.compare_digest(em, expected)


def split_jwt(token: str) -> tuple[dict, dict, bytes, bytes]:
    """(header, claims, signing input, signature) of a compact JWS; malformed tokens are refused."""
    if not isinstance(token, str) or len(token) > MAX_ID_TOKEN or token.count(".") != 2:
        raise OidcError("INVALID_TOKEN", "The sign-in token is malformed.")
    head, body, sig = token.split(".")
    try:
        header = json.loads(b64url_decode(head))
        claims = json.loads(b64url_decode(body))
    except (ValueError, UnicodeDecodeError):
        raise OidcError("INVALID_TOKEN", "The sign-in token is malformed.") from None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise OidcError("INVALID_TOKEN", "The sign-in token is malformed.")
    return header, claims, f"{head}.{body}".encode("ascii"), b64url_decode(sig)


def check_claims(claims: dict, settings: OidcSettings, nonce: str, now: float) -> None:
    """OpenID Connect Core 1.0, 3.1.3.7: issuer, audience, authorised party, times, nonce, subject."""
    if claims.get("iss") != settings.issuer:
        raise OidcError("WRONG_ISSUER", "The sign-in token was not issued by the configured provider.")
    aud = claims.get("aud")
    audiences = [aud] if isinstance(aud, str) else aud if isinstance(aud, list) else []
    if settings.client_id not in audiences or not all(isinstance(a, str) for a in audiences):
        raise OidcError("WRONG_AUDIENCE", "The sign-in token is meant for another application.")
    azp = claims.get("azp")
    if (len(audiences) > 1 or azp is not None) and azp != settings.client_id:
        raise OidcError("WRONG_AUDIENCE", "The sign-in token is meant for another application.")
    exp, iat, nbf = claims.get("exp"), claims.get("iat"), claims.get("nbf")
    for value in (exp, iat):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise OidcError("INVALID_TOKEN", "The sign-in token has no valid times.")
    if exp <= now - LEEWAY:
        raise OidcError("EXPIRED", "The sign-in token has expired. Sign in again.")
    if iat > now + LEEWAY or iat < now - MAX_TOKEN_AGE:
        raise OidcError("EXPIRED", "The sign-in token was not issued just now. Check the clocks, then sign in again.")
    if nbf is not None and (isinstance(nbf, bool) or not isinstance(nbf, (int, float)) or nbf > now + LEEWAY):
        raise OidcError("EXPIRED", "The sign-in token is not valid yet. Check the clocks, then sign in again.")
    if not isinstance(claims.get("nonce"), str) or not hmac.compare_digest(claims["nonce"], nonce):
        raise OidcError("WRONG_NONCE", "The sign-in token does not belong to this sign-in.")
    sub = claims.get("sub")
    if not isinstance(sub, str) or not 1 <= len(sub) <= 255:
        raise OidcError("INVALID_TOKEN", "The sign-in token names no user.")


def role_for(claims: dict, settings: OidcSettings) -> str:
    """The highest role whose configured values the role claim contains; refused when there is none."""
    value = claims.get(settings.role_claim)
    if value is None and settings.role_claim == "groups" and "groups" in (claims.get("_claim_names") or {}):
        raise OidcError("TOO_MANY_GROUPS", "The provider left out the user's groups because there are too many. "
                                           "Map application roles instead (OIDC_ROLE_CLAIM=roles).")
    values = {value} if isinstance(value, str) else {v for v in value if isinstance(v, str)} \
        if isinstance(value, list) else set()
    granted = [role for role in ROLES if values & settings.role_values.get(role, frozenset())]
    if not granted:
        raise OidcError("NO_ROLE", "Your account has no role in the Control Plane. Ask an administrator.")
    return max(granted, key=lambda role: RANK[role])


def client_key(address: str | None) -> str:
    """Whom pending sign-ins are counted for: an IPv4 address, or the /64 of an IPv6 address (one machine can use
    any address of its /64)."""
    try:
        ip = ipaddress.ip_address((address or "").strip())
    except ValueError:
        return (address or "")[:64]
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def subject_ref(issuer: str, subject: str) -> str:
    """A short, stable reference to one account of one provider (the ID token's iss and sub): the first 16 hex
    digits of SHA-256("iss#sub"). Display claims (name, e-mail) can be edited and shared; this cannot."""
    return hashlib.sha256(f"{issuer}#{subject}".encode("utf-8")).hexdigest()[:16]


def display_name(claims: dict) -> str:
    for key in ("preferred_username", "email", "upn", "name", "sub"):
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            text = "".join(c for c in value.strip() if c.isprintable() and c not in "\"'<>\\")
            return text[:100] or "user"
    return "user"


# --- the provider -------------------------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):          # never follow: every endpoint is named exactly
        return None


class Provider:
    """The provider's metadata and keys, fetched over verified TLS, with caches."""

    def __init__(self, settings: OidcSettings, clock=time.time, opener=None):
        self.settings, self.clock = settings, clock
        context = ssl.create_default_context(cafile=settings.ca_file)
        self.opener = opener or urllib.request.build_opener(urllib.request.HTTPSHandler(context=context),
                                                            _NoRedirect())
        self._lock = threading.Lock()
        self._metadata: tuple[float, dict] | None = None
        self._keys: dict[str, tuple[int, int]] = {}
        self._keys_fetched = 0.0

    def _get(self, url: str, data: bytes | None = None, headers: dict | None = None) -> dict:
        if not _https(url):
            raise OidcError("PROVIDER_ERROR", "The provider named an address that is not https.")
        request = urllib.request.Request(url, data=data, headers={"Accept": "application/json", **(headers or {})},
                                         method="POST" if data is not None else "GET")
        try:
            with self.opener.open(request, timeout=HTTP_TIMEOUT) as response:
                body = response.read(MAX_RESPONSE + 1)
        except urllib.error.HTTPError as exc:
            raise OidcError("PROVIDER_ERROR", f"The provider refused the request (HTTP {exc.code}).") from None
        except (urllib.error.URLError, OSError, ValueError):
            raise OidcError("PROVIDER_UNREACHABLE", "The sign-in provider could not be reached. Use an operator "
                                                    "token, or try again later.") from None
        if len(body) > MAX_RESPONSE:
            raise OidcError("PROVIDER_ERROR", "The provider's answer is too large.")
        try:
            doc = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise OidcError("PROVIDER_ERROR", "The provider's answer is not JSON.") from None
        if not isinstance(doc, dict):
            raise OidcError("PROVIDER_ERROR", "The provider's answer is not a JSON object.")
        return doc

    def metadata(self) -> dict:
        with self._lock:
            cached = self._metadata
        if cached and self.clock() - cached[0] < DISCOVERY_TTL:
            return cached[1]
        doc = self._get(self.settings.issuer.rstrip("/") + "/.well-known/openid-configuration")
        if doc.get("issuer") != self.settings.issuer:
            raise OidcError("WRONG_ISSUER", "The provider's metadata names another issuer.")
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not isinstance(doc.get(key), str) or not _https(doc[key]):
                raise OidcError("PROVIDER_ERROR", f"The provider's metadata has no https {key}.")
        methods = doc.get("code_challenge_methods_supported")
        if isinstance(methods, list) and "S256" not in methods:
            raise OidcError("PROVIDER_ERROR", "The provider does not support PKCE with S256.")
        with self._lock:
            self._metadata = (self.clock(), doc)
        return doc

    def key(self, kid: str | None) -> tuple[int, int]:
        with self._lock:
            keys, fetched = dict(self._keys), self._keys_fetched
        if (kid in keys) or (kid is None and len(keys) == 1):
            return keys[kid] if kid in keys else next(iter(keys.values()))
        if self.clock() - fetched < JWKS_REFRESH_MIN and keys:
            raise OidcError("UNKNOWN_KEY", "The sign-in token is signed with a key the provider does not publish.")
        doc = self._get(self.metadata()["jwks_uri"])
        found: dict[str, tuple[int, int]] = {}
        for jwk in doc.get("keys", []) if isinstance(doc.get("keys"), list) else []:
            try:
                found[str(jwk.get("kid", ""))] = rsa_key(jwk)
            except OidcError:
                continue
        with self._lock:
            self._keys, self._keys_fetched = found, self.clock()
        if kid in found:
            return found[kid]
        if kid is None and len(found) == 1:
            return next(iter(found.values()))
        raise OidcError("UNKNOWN_KEY", "The sign-in token is signed with a key the provider does not publish.")

    def authorization_url(self, state: str, nonce: str, challenge: str) -> str:
        endpoint = self.metadata()["authorization_endpoint"]
        query = urllib.parse.urlencode({
            "response_type": "code", "client_id": self.settings.client_id, "redirect_uri": self.settings.redirect_url,
            "scope": " ".join(self.settings.scopes), "state": state, "nonce": nonce, "code_challenge": challenge,
            "code_challenge_method": "S256"})
        return endpoint + ("&" if "?" in endpoint else "?") + query

    def exchange(self, code: str, verifier: str) -> str:
        """The ID token for an authorization code."""
        meta = self.metadata()
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.settings.redirect_url,
                "code_verifier": verifier, "client_id": self.settings.client_id}
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        secret = self.settings.client_secret
        if secret:
            methods = meta.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
            if "client_secret_basic" in methods:
                pair = f"{urllib.parse.quote(self.settings.client_id, safe='')}:{urllib.parse.quote(secret, safe='')}"
                headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
            else:
                form["client_secret"] = secret
        doc = self._get(meta["token_endpoint"], urllib.parse.urlencode(form).encode(), headers)
        token = doc.get("id_token")
        if not isinstance(token, str):
            raise OidcError("PROVIDER_ERROR", "The provider sent no ID token.")
        return token

    def verify(self, token: str, nonce: str) -> dict:
        header, claims, signing_input, signature = split_jwt(token)
        if header.get("alg") != "RS256":
            raise OidcError("BAD_ALGORITHM", "The sign-in token is not signed with RS256.")
        if "crit" in header or header.get("typ", "JWT") not in ("JWT", "jwt"):
            raise OidcError("INVALID_TOKEN", "The sign-in token uses features this server does not know.")
        kid = header.get("kid")
        if kid is not None and not isinstance(kid, str):
            raise OidcError("INVALID_TOKEN", "The sign-in token is malformed.")
        if not rs256_verify(self.key(kid), signing_input, signature):
            raise OidcError("BAD_SIGNATURE", "The sign-in token's signature is not valid.")
        check_claims(claims, self.settings, nonce, self.clock())
        return claims


# --- state of sign-ins and sessions ---------------------------------------------------------------------------

def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Pending:
    nonce: str
    verifier: str
    binding: str          # SHA-256 of the browser's state cookie
    created: float
    client: str = ""      # client_key() of the address that started it


@dataclass(frozen=True)
class Session:
    actor: str
    role: str
    subject: str
    expires: float


class Sessions:
    """Dashboard sessions of OIDC sign-ins (in memory: a restart signs everyone out). Tokens are kept hashed."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[str, Session]] = {}       # prefix -> (sha256 of secret, session)

    def issue(self, actor: str, role: str, subject: str, hours: int) -> tuple[str, Session]:
        if role not in ROLES:
            raise ValueError(role)
        prefix, secret = secrets.token_hex(6), secrets.token_urlsafe(32)[:43].ljust(43, "A")
        session = Session(actor, role, subject, self.clock() + hours * 3600)
        with self._lock:
            self._expire()
            if len(self._sessions) >= MAX_SESSIONS:
                oldest = min(self._sessions, key=lambda p: self._sessions[p][1].expires)
                del self._sessions[oldest]
            self._sessions[prefix] = (_digest(secret), session)
        return f"bcs_{prefix}_{secret}", session

    def _expire(self) -> None:
        now = self.clock()
        for prefix in [p for p, (_h, s) in self._sessions.items() if s.expires <= now]:
            del self._sessions[prefix]

    def lookup(self, token: str) -> Session | None:
        m = SESSION_TOKEN_RE.fullmatch(token or "")
        if not m:
            return None
        with self._lock:
            entry = self._sessions.get(m.group(1))
        if entry is None or not hmac.compare_digest(entry[0], _digest(m.group(2))):
            return None
        if entry[1].expires <= self.clock():
            self.revoke(token)
            return None
        return entry[1]

    def revoke(self, token: str) -> bool:
        m = SESSION_TOKEN_RE.fullmatch(token or "")
        if not m:
            return False
        with self._lock:
            entry = self._sessions.get(m.group(1))
            if entry is not None and hmac.compare_digest(entry[0], _digest(m.group(2))):
                del self._sessions[m.group(1)]
                return True
        return False

    def principal(self, token: str) -> Principal | None:
        session = self.lookup(token)
        return Principal(actor=session.actor, role=session.role) if session else None


class OidcLogin:
    """The three steps of a sign-in (start, callback, handoff), with the state kept between them."""

    def __init__(self, settings: OidcSettings, sessions: Sessions, provider: Provider | None = None,
                 clock=time.time):
        self.settings, self.sessions, self.clock = settings, sessions, clock
        self.provider = provider or Provider(settings, clock)
        self._lock = threading.Lock()
        self._pending: dict[str, Pending] = {}
        self._handoffs: dict[str, tuple[float, str]] = {}       # sha256 of cookie -> (created, session token)

    def _expire(self) -> None:
        now = self.clock()
        for state in [s for s, p in self._pending.items() if now - p.created > STATE_TTL]:
            del self._pending[state]
        for key in [k for k, (created, _t) in self._handoffs.items() if now - created > HANDOFF_TTL]:
            del self._handoffs[key]

    def start(self, client: str | None = None) -> tuple[str, str]:
        """(the provider's authorization URL, the value of the state cookie for this browser).

        ``client`` is the address the request came from. A client with MAX_PENDING_PER_CLIENT sign-ins in progress
        loses its oldest one; when MAX_PENDING are in progress, the oldest of all goes. Nobody is refused."""
        state, nonce, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
        url = self.provider.authorization_url(state, nonce, challenge)
        key = client_key(client)
        with self._lock:
            self._expire()
            mine = [s for s, p in self._pending.items() if p.client == key]
            # Dicts keep insertion order, and entries are inserted in time order: the first ones are the oldest.
            for old in mine[:max(0, len(mine) - MAX_PENDING_PER_CLIENT + 1)]:
                del self._pending[old]
            while len(self._pending) >= MAX_PENDING:
                del self._pending[next(iter(self._pending))]
            self._pending[state] = Pending(nonce, verifier, _digest(binding), self.clock(), key)
        return url, binding

    def callback(self, state: str | None, code: str | None, cookie: str | None) -> tuple[str, Session, str]:
        """(session token, session, handoff cookie value) for the provider's answer, or OidcError."""
        with self._lock:
            self._expire()
            pending = self._pending.pop(state or "", None)     # single use, whatever happens next
        if pending is None:
            raise OidcError("UNKNOWN_STATE", "This sign-in expired or was not started here. Sign in again.")
        if not cookie or not hmac.compare_digest(pending.binding, _digest(cookie)):
            raise OidcError("UNKNOWN_STATE", "This sign-in was started in another browser. Sign in again.")
        if not code or len(code) > 4096 or not code.isprintable():
            raise OidcError("PROVIDER_ERROR", "The provider sent no authorization code.")
        claims = self.provider.verify(self.provider.exchange(code, pending.verifier), pending.nonce)
        role = role_for(claims, self.settings)
        # The display claim for people, the stable account reference for the audit trail.
        actor = f"oidc:{display_name(claims)}#{subject_ref(claims['iss'], claims['sub'])}"
        token, session = self.sessions.issue(actor, role, f"{claims['iss']}#{claims['sub']}",
                                             self.settings.session_hours)
        handoff = secrets.token_urlsafe(32)
        with self._lock:
            self._handoffs[_digest(handoff)] = (self.clock(), token)
        return token, session, handoff

    def take_handoff(self, cookie: str | None) -> str | None:
        """The session token for the one-time handoff cookie (once)."""
        if not cookie:
            return None
        with self._lock:
            self._expire()
            entry = self._handoffs.pop(_digest(cookie), None)
        return entry[1] if entry else None
