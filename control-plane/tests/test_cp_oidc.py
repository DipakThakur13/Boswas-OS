"""Single sign-on for the dashboard: OpenID Connect with a stand-in provider over HTTPS.

The stand-in publishes discovery metadata and a JWKS, and its token endpoint
checks the authorization code, the PKCE verifier (S256) and the client
secret, then returns an ID token signed with RS256 by `openssl` (a real RSA
key). Each test changes one thing about the token or the flow and checks
that the Control Plane refuses it: wrong audience, issuer, nonce,
expired, signed by another key, another algorithm, an unknown key, no role,
too many groups, a replayed or foreign state. The happy path goes from
/api/v1/auth/oidc/start to a session token that works as a bearer token
with the mapped role and stops working after sign-out; local operator tokens
keep working beside it.

Run: python3 -B -m unittest discover -s tests -p test_cp_oidc.py -v
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import ssl
import subprocess
import threading
import unittest
import urllib.parse
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cp_testlib import ControlPlaneCase

from boswas_cp import oidc
from boswas_cp.api import OPERATOR, DEVICE, Api, Request
from boswas_cp.auth import CompositeAuthenticator, LocalTokenAuthenticator

logging.getLogger("boswas-control-plane").addHandler(logging.NullHandler())    # refusals are logged; not here


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class RsaKey:
    """An RSA key made by openssl, signing with `openssl dgst -sha256 -sign`."""

    def __init__(self, directory: Path, name: str, bits: int = 2048):
        self.path = directory / f"{name}.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{bits}",
                        "-out", str(self.path)], check=True, capture_output=True)
        out = subprocess.run(["openssl", "rsa", "-in", str(self.path), "-noout", "-modulus"], check=True,
                             capture_output=True, text=True).stdout
        self.n = int(out.strip().split("=", 1)[1], 16)
        self.e = 65537

    def jwk(self, kid: str) -> dict:
        n = self.n.to_bytes((self.n.bit_length() + 7) // 8, "big")
        return {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": kid, "n": b64(n), "e": b64(b"\x01\x00\x01")}

    def sign(self, data: bytes) -> bytes:
        return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(self.path)], input=data, check=True,
                              capture_output=True).stdout


def jwt(key: RsaKey, header: dict, claims: dict) -> str:
    head, body = b64(json.dumps(header).encode()), b64(json.dumps(claims).encode())
    return f"{head}.{body}.{b64(key.sign(f'{head}.{body}'.encode()))}"


class StandInProvider:
    """An OpenID provider on 127.0.0.1 over TLS: discovery, JWKS and a token endpoint."""

    def __init__(self, directory: Path, key: RsaKey):
        self.key, self.kid = key, "key-1"
        self.cert, self.tls_key = directory / "idp.crt", directory / "idp.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                        "-keyout", str(self.tls_key), "-out", str(self.cert), "-days", "2", "-subj", "/CN=127.0.0.1",
                        "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
        self.codes: dict[str, dict] = {}          # code -> {"challenge", "nonce"}
        self.token_requests: list[dict] = []
        self.make_token = None                     # (nonce) -> id_token
        self.client_secret = "s3cret-of-the-client"
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_json(self, status: int, doc: dict) -> None:
                body = json.dumps(doc).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/.well-known/openid-configuration":
                    base = provider.issuer
                    self.send_json(200, {"issuer": base, "authorization_endpoint": f"{base}/authorize",
                                         "token_endpoint": f"{base}/token", "jwks_uri": f"{base}/jwks",
                                         "code_challenge_methods_supported": ["S256"],
                                         "token_endpoint_auth_methods_supported": ["client_secret_basic"]})
                elif self.path == "/jwks":
                    self.send_json(200, {"keys": [provider.key.jwk(provider.kid),
                                                  {"kty": "EC", "kid": "ec", "crv": "P-256", "x": "AA", "y": "AA"}]})
                else:
                    self.send_json(404, {})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                form = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode()))
                provider.token_requests.append({"form": form, "authorization": self.headers.get("Authorization")})
                expected = "Basic " + base64.b64encode(f"oidc-test-client:{provider.client_secret}".encode()).decode()
                grant = provider.codes.pop(form.get("code", ""), None)
                challenge = b64(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
                if self.headers.get("Authorization") != expected:
                    return self.send_json(401, {"error": "invalid_client"})
                if grant is None or grant["challenge"] != challenge:
                    return self.send_json(400, {"error": "invalid_grant"})
                self.send_json(200, {"token_type": "Bearer", "access_token": "opaque",
                                     "id_token": provider.make_token(grant["nonce"])})

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.tls_key)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.issuer = f"https://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def authorize(self, location: str) -> str:
        """What the provider does after the user signed in: remember the request, return a code."""
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))
        code = b64(os.urandom(16))
        self.codes[code] = {"challenge": query["code_challenge"], "nonce": query["nonce"]}
        return code

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class OidcCase(ControlPlaneCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls._keys = tempfile.TemporaryDirectory()
        cls.key = RsaKey(Path(cls._keys.name), "idp")
        cls.other = RsaKey(Path(cls._keys.name), "attacker")

    @classmethod
    def tearDownClass(cls):
        cls._keys.cleanup()

    def setUp(self):
        super().setUp()
        self.idp = StandInProvider(self.tmp, self.key)
        self.addCleanup(self.idp.close)
        self.values = {"OIDC_ISSUER": self.idp.issuer, "OIDC_CLIENT_ID": "oidc-test-client",
                       "OIDC_REDIRECT_URL": "https://cp.example:9443/api/v1/auth/oidc/callback",
                       "OIDC_ROLE_CLAIM": "groups", "OIDC_ADMIN_VALUES": "cp-admins", "OIDC_OPERATOR_VALUES": "cp-ops",
                       "OIDC_VIEWER_VALUES": "staff", "OIDC_PROVIDER_NAME": "Example SSO",
                       "OIDC_CA_FILE": str(self.idp.cert)}
        secret = self.tmp / "credentials" / oidc.SECRET_CREDENTIAL
        secret.parent.mkdir()
        secret.write_text(self.idp.client_secret + "\n")
        secret.chmod(0o400)
        self.settings = oidc.settings_from(self.values, str(secret.parent))
        clock = lambda: self.clock[0]                              # noqa: E731
        self.sessions = oidc.Sessions(clock)
        self.login = oidc.OidcLogin(self.settings, self.sessions, oidc.Provider(self.settings, clock), clock)
        self.api = Api(self.cp, CompositeAuthenticator(LocalTokenAuthenticator(self.store), self.sessions),
                       oidc_login=self.login)
        self.claims = {"iss": self.idp.issuer, "aud": "oidc-test-client", "sub": "00u1a2b3",
                       "preferred_username": "alice@example.org", "groups": ["staff", "cp-admins"]}
        self.header = {"alg": "RS256", "kid": "key-1", "typ": "JWT"}
        self.idp.make_token = self.token

    def token(self, nonce: str) -> str:
        now = int(self.clock[0])
        claims = {"iat": now, "exp": now + 3600, "nonce": nonce, **self.claims}
        return jwt(getattr(self, "signer", self.key), self.header, {k: v for k, v in claims.items() if v is not None})

    def request(self, method: str, path: str, *, query=None, headers=None, body: bytes = b"",
                listener: str = OPERATOR, client: str = "192.0.2.10") -> tuple:
        data = [body]

        def read(size: int) -> bytes:
            chunk, data[0] = data[0][:size], data[0][size:]
            return chunk
        req = Request(method, path, query or {}, {k.lower(): v for k, v in (headers or {}).items()}, client,
                      None, read, len(body) if body or method == "POST" else None, listener)
        return self.api.dispatch(req)

    @staticmethod
    def cookie_of(response, name: str) -> tuple[str, str]:
        header = response.headers.get("Set-Cookie", "")
        assert header.startswith(f"{name}="), header
        value, _, attributes = header.partition(";")
        return value.split("=", 1)[1], attributes

    @property
    def actor(self) -> str:
        """The audit actor of the signed-in account: its display claim and its stable iss#sub reference."""
        return f"oidc:{self.claims['preferred_username']}#{oidc.subject_ref(self.claims['iss'], self.claims['sub'])}"

    def sign_in(self, client: str = "192.0.2.10") -> tuple:
        """start -> the provider -> callback: (callback response, state cookie)."""
        start, _ = self.request("GET", "/api/v1/auth/oidc/start", client=client)
        self.assertEqual(start.status, 302)
        state_cookie, _ = self.cookie_of(start, oidc.STATE_COOKIE)
        location = start.headers["Location"]
        code = self.idp.authorize(location)
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))["state"]
        callback, _ = self.request("GET", "/api/v1/auth/oidc/callback", query={"code": [code], "state": [state]},
                                   headers={"Cookie": f"{oidc.STATE_COOKIE}={state_cookie}"}, client=client)
        return callback, state_cookie, state, code

    def refused(self, code: str) -> None:
        callback, *_ = self.sign_in()
        self.assertEqual(callback.status, 302)
        self.assertEqual(callback.headers["Location"], f"/#/signin-error/{code}")
        self.assertNotIn("Set-Cookie", callback.headers)
        refusals = [e for e in self.events("SECURITY_EVENT") if e["detail"].get("action") == "sign-in-refused"]
        self.assertEqual(refusals[0]["detail"]["reason"], code)


class SignInTest(OidcCase):
    def test_sign_in_gives_a_session_with_the_mapped_role(self):
        start, _ = self.request("GET", "/api/v1/auth/oidc/start")
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(start.headers["Location"]).query))
        self.assertTrue(start.headers["Location"].startswith(f"{self.idp.issuer}/authorize?"))
        self.assertEqual({k: query[k] for k in ("response_type", "client_id", "redirect_uri", "scope",
                                                "code_challenge_method")},
                         {"response_type": "code", "client_id": "oidc-test-client",
                          "redirect_uri": "https://cp.example:9443/api/v1/auth/oidc/callback",
                          "scope": "openid profile email", "code_challenge_method": "S256"})
        self.assertGreaterEqual(len(query["state"]), 40)
        self.assertGreaterEqual(len(query["nonce"]), 40)
        _value, attributes = self.cookie_of(start, oidc.STATE_COOKIE)
        for attribute in ("Path=/api/v1/auth/oidc", "Secure", "HttpOnly", "SameSite=Lax", "Max-Age=600"):
            self.assertIn(attribute, attributes)

        callback, *_ = self.sign_in()
        self.assertEqual(callback.headers["Location"], "/#/signed-in")
        handoff, attributes = self.cookie_of(callback, oidc.HANDOFF_COOKIE)
        for attribute in ("Path=/api/v1/auth/oidc/session", "Secure", "HttpOnly", "SameSite=Strict", "Max-Age=120"):
            self.assertIn(attribute, attributes)
        request = self.idp.token_requests[-1]
        self.assertEqual(request["form"]["grant_type"], "authorization_code")
        self.assertNotIn("client_secret", request["form"], "the secret goes in the Basic header")
        session, _ = self.request("POST", "/api/v1/auth/oidc/session", headers={
            "Cookie": f"{oidc.HANDOFF_COOKIE}={handoff}", "Content-Type": "application/json"}, body=b"{}")
        self.assertEqual(session.status, 200)
        doc = json.loads(session.body)
        self.assertRegex(doc["token"], oidc.SESSION_TOKEN_RE)
        self.assertEqual((doc["actor"], doc["role"]), (self.actor, "admin"))
        self.assertRegex(doc["actor"], r"^oidc:alice@example\.org#[0-9a-f]{16}$")
        self.assertIn("Max-Age=0", session.headers["Set-Cookie"])
        again, _ = self.request("POST", "/api/v1/auth/oidc/session", headers={
            "Cookie": f"{oidc.HANDOFF_COOKIE}={handoff}", "Content-Type": "application/json"}, body=b"{}")
        self.assertEqual(again.status, 401, "the handoff works once")

        bearer = {"Authorization": f"Bearer {doc['token']}"}
        me, actor = self.request("GET", "/api/v1/me", headers=bearer)
        self.assertEqual(json.loads(me.body), {"actor": self.actor, "role": "admin"})
        self.assertEqual(actor, self.actor)
        self.assertEqual(self.request("GET", "/api/v1/operators", headers=bearer)[0].status, 200)
        secret = doc["token"].split("_")[2]
        self.assertNotIn(secret, repr(self.sessions._sessions), "sessions are kept as hashes")
        signed_in = [e for e in self.events("OPERATOR_CHANGED") if e["detail"].get("action") == "signed-in"]
        self.assertEqual(signed_in[0]["actor"], self.actor)
        self.assertEqual((signed_in[0]["detail"]["issuer"], signed_in[0]["detail"]["subject"]),
                         (self.idp.issuer, "00u1a2b3"))
        self.assertNotIn(doc["token"], json.dumps(self.cp.events(limit=1000)))

        out, _ = self.request("POST", "/api/v1/auth/logout", headers={**bearer, "Content-Type": "application/json"},
                              body=b"{}")
        self.assertEqual(json.loads(out.body), {"signed_out": True})
        self.assertEqual(self.request("GET", "/api/v1/me", headers=bearer)[0].status, 401)

    def test_roles_follow_the_claim(self):
        self.claims["groups"] = ["staff"]
        callback, *_ = self.sign_in()
        handoff, _ = self.cookie_of(callback, oidc.HANDOFF_COOKIE)
        token = self.login.take_handoff(handoff)
        self.assertEqual(self.sessions.lookup(token).role, "viewer")
        bearer = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.request("GET", "/api/v1/operators", headers=bearer)[0].status, 403)
        self.assertEqual(self.request("GET", "/api/v1/devices", headers=bearer)[0].status, 200)

    def test_sessions_end(self):
        callback, *_ = self.sign_in()
        token = self.login.take_handoff(self.cookie_of(callback, oidc.HANDOFF_COOKIE)[0])
        self.clock[0] += 8 * 3600 + 1
        self.assertIsNone(self.sessions.lookup(token))
        self.assertEqual(self.request("GET", "/api/v1/me", headers={"Authorization": f"Bearer {token}"})[0].status,
                         401)

    def test_local_operator_tokens_still_work(self):
        token = self.cp.add_operator("operator:admin", "breakglass", "admin")["token"]
        me, _ = self.request("GET", "/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(json.loads(me.body)["actor"], "operator:breakglass")
        forged = "bcs_0123456789ab_" + "A" * 43
        self.assertEqual(self.request("GET", "/api/v1/me", headers={"Authorization": f"Bearer {forged}"})[0].status,
                         401)

    def test_sign_in_routes_are_on_the_operator_port_only(self):
        response, _ = self.request("GET", "/api/v1/auth/oidc/start", listener=DEVICE)
        self.assertEqual(json.loads(response.body)["error"]["code"], "WRONG_PORT")
        methods, _ = self.request("GET", "/api/v1/auth/methods")
        self.assertEqual(json.loads(methods.body), {"token": True, "oidc": {"enabled": True, "provider": "Example SSO"}})
        plain = Api(self.cp, LocalTokenAuthenticator(self.store))
        self.api = plain
        self.assertEqual(json.loads(self.request("GET", "/api/v1/auth/methods")[0].body)["oidc"]["enabled"], False)
        self.assertEqual(self.request("GET", "/api/v1/auth/oidc/start")[0].status, 404)


class RefusalTest(OidcCase):
    def test_wrong_audience(self):
        self.claims["aud"] = "another-app"
        self.refused("WRONG_AUDIENCE")

    def test_several_audiences_need_the_authorised_party(self):
        self.claims["aud"] = ["oidc-test-client", "another-app"]
        self.refused("WRONG_AUDIENCE")

    def test_wrong_issuer(self):
        self.claims["iss"] = "https://evil.example"
        self.refused("WRONG_ISSUER")

    def test_wrong_nonce(self):
        self.idp.make_token = lambda nonce: self.token("not-the-nonce")
        self.refused("WRONG_NONCE")

    def test_expired(self):
        self.idp.make_token = lambda nonce: jwt(self.key, self.header, {
            **self.claims, "nonce": nonce, "iat": int(self.clock[0]) - 7200, "exp": int(self.clock[0]) - 3600})
        self.refused("EXPIRED")

    def test_signed_by_another_key(self):
        self.signer = self.other
        self.refused("BAD_SIGNATURE")

    def test_other_algorithms(self):
        self.header = {"alg": "HS256", "kid": "key-1"}
        self.refused("BAD_ALGORITHM")

    def test_unsigned(self):
        def unsigned(nonce):
            head = b64(json.dumps({"alg": "none"}).encode())
            body = b64(json.dumps({**self.claims, "nonce": nonce, "iat": int(self.clock[0]),
                                   "exp": int(self.clock[0]) + 60}).encode())
            return f"{head}.{body}."
        self.idp.make_token = unsigned
        self.refused("BAD_ALGORITHM")

    def test_unknown_key(self):
        self.header = {**self.header, "kid": "rotated-away"}
        self.refused("UNKNOWN_KEY")

    def test_no_role(self):
        self.claims["groups"] = ["somebody-else"]
        self.refused("NO_ROLE")

    def test_too_many_groups(self):
        self.claims["groups"] = None
        self.claims["_claim_names"] = {"groups": "src1"}
        self.refused("TOO_MANY_GROUPS")

    def test_a_state_works_once_and_only_in_its_browser(self):
        callback, cookie, state, _code = self.sign_in()
        self.assertEqual(callback.headers["Location"], "/#/signed-in")
        code = b64(os.urandom(8))
        self.idp.codes[code] = {"challenge": "x", "nonce": "y"}
        replay, _ = self.request("GET", "/api/v1/auth/oidc/callback", query={"code": [code], "state": [state]},
                                 headers={"Cookie": f"{oidc.STATE_COOKIE}={cookie}"})
        self.assertEqual(replay.headers["Location"], "/#/signin-error/UNKNOWN_STATE")
        start, _ = self.request("GET", "/api/v1/auth/oidc/start")
        location = start.headers["Location"]
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))["state"]
        foreign, _ = self.request("GET", "/api/v1/auth/oidc/callback",
                                  query={"code": [self.idp.authorize(location)], "state": [state]},
                                  headers={"Cookie": f"{oidc.STATE_COOKIE}=attackers-own-cookie"})
        self.assertEqual(foreign.headers["Location"], "/#/signin-error/UNKNOWN_STATE")

    def test_the_provider_said_no(self):
        response, _ = self.request("GET", "/api/v1/auth/oidc/callback", query={"error": ["access_denied"]})
        self.assertEqual(response.headers["Location"], "/#/signin-error/PROVIDER_REFUSED")

    def test_a_wrong_pkce_verifier_gets_no_token(self):
        start, _ = self.request("GET", "/api/v1/auth/oidc/start")
        cookie, _ = self.cookie_of(start, oidc.STATE_COOKIE)
        location = start.headers["Location"]
        code = self.idp.authorize(location)
        self.idp.codes[code]["challenge"] = b64(hashlib.sha256(b"some other verifier").digest())
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))["state"]
        response, _ = self.request("GET", "/api/v1/auth/oidc/callback", query={"code": [code], "state": [state]},
                                   headers={"Cookie": f"{oidc.STATE_COOKIE}={cookie}"})
        self.assertEqual(response.headers["Location"], "/#/signin-error/PROVIDER_ERROR")

    def test_an_unreachable_provider(self):
        self.idp.close()
        self.login.provider._metadata = None
        start, _ = self.request("GET", "/api/v1/auth/oidc/start")
        self.assertEqual(start.headers["Location"], "/#/signin-error/PROVIDER_UNREACHABLE")

    def test_repeated_failures_are_throttled(self):
        for _ in range(20):
            self.request("GET", "/api/v1/auth/oidc/callback", query={"state": ["nope"], "code": ["x"]})
        self.assertEqual(self.request("GET", "/api/v1/auth/oidc/start")[0].status, 429)


class AbuseTest(OidcCase):
    """Security review, round 8 (identity findings 2 and 3): the reviewer's proofs, turned around."""

    def location_of(self, response) -> str:
        self.assertEqual(response.status, 302)
        return response.headers["Location"]

    def test_unauthenticated_starts_do_not_lock_others_out(self):
        # One client, no credentials: more starts than the whole table held before, within the ten minutes.
        for _ in range(1000):
            self.location_of(self.request("GET", "/api/v1/auth/oidc/start", client="203.0.113.66")[0])
        self.assertLessEqual(len(self.login._pending), oidc.MAX_PENDING_PER_CLIENT)
        self.clock[0] += 300
        # A real administrator, five minutes later, from elsewhere: sent to the provider, and signed in.
        callback, *_ = self.sign_in(client="198.51.100.7")
        self.assertEqual(self.location_of(callback), "/#/signed-in")
        self.assertEqual([e for e in self.events("SECURITY_EVENT") if e["detail"].get("reason") == "BUSY"], [])

    def test_a_client_keeps_only_its_newest_sign_ins(self):
        first, _ = self.request("GET", "/api/v1/auth/oidc/start", client="203.0.113.66")
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(first.headers["Location"]).query))["state"]
        cookie, _ = self.cookie_of(first, oidc.STATE_COOKIE)
        for _ in range(oidc.MAX_PENDING_PER_CLIENT):
            self.request("GET", "/api/v1/auth/oidc/start", client="203.0.113.66")
        callback, _ = self.request("GET", "/api/v1/auth/oidc/callback", query={"code": ["x"], "state": [state]},
                                   headers={"Cookie": f"{oidc.STATE_COOKIE}={cookie}"}, client="203.0.113.66")
        self.assertEqual(self.location_of(callback), "/#/signin-error/UNKNOWN_STATE")
        # One IPv6 client is its /64: rotating addresses does not give it more.
        for host in range(3 * oidc.MAX_PENDING_PER_CLIENT):
            self.request("GET", "/api/v1/auth/oidc/start", client=f"2001:db8:1:2::{host + 1:x}")
        self.assertEqual(sum(p.client == "2001:db8:1:2::/64" for p in self.login._pending.values()),
                         oidc.MAX_PENDING_PER_CLIENT)

    def test_a_full_table_pushes_out_the_oldest_not_the_newest(self):
        with mock.patch.object(oidc, "MAX_PENDING", 40):
            for client in range(60):                         # many clients, a few starts each
                for _ in range(2):
                    self.request("GET", "/api/v1/auth/oidc/start", client=f"10.0.{client}.1")
            self.assertEqual(len(self.login._pending), 40)
            callback, *_ = self.sign_in(client="198.51.100.7")
            self.assertEqual(self.location_of(callback), "/#/signed-in")

    def test_two_accounts_with_the_same_display_claim_are_two_actors(self):
        self.claims = {**self.claims, "sub": "victim-sub", "preferred_username": "alice@example.org"}
        self.sign_in()
        self.claims = {**self.claims, "sub": "mallory-sub", "preferred_username": "alice@example.org",
                       "groups": ["cp-ops"]}
        self.sign_in()
        signed_in = [e for e in self.events("OPERATOR_CHANGED") if e["detail"].get("action") == "signed-in"]
        self.assertEqual(len({e["actor"] for e in signed_in}), 2, [e["actor"] for e in signed_in])
        self.assertEqual(sorted(e["detail"]["subject"] for e in signed_in), ["mallory-sub", "victim-sub"])
        for event in signed_in:
            self.assertEqual(event["actor"], f"oidc:alice@example.org#"
                                             f"{oidc.subject_ref(self.idp.issuer, event['detail']['subject'])}")


class PiecesTest(OidcCase):
    def test_rs256(self):
        key = (self.key.n, self.key.e)
        signature = self.key.sign(b"payload")
        self.assertTrue(oidc.rs256_verify(key, b"payload", signature))
        self.assertFalse(oidc.rs256_verify(key, b"payload!", signature))
        self.assertFalse(oidc.rs256_verify(key, b"payload", signature[:-1]))
        self.assertFalse(oidc.rs256_verify(key, b"payload", self.other.sign(b"payload")))
        too_big = (self.key.n + 1).to_bytes(len(signature), "big") if self.key.n + 1 < 1 << (8 * len(signature)) \
            else b"\xff" * len(signature)
        self.assertFalse(oidc.rs256_verify(key, b"payload", too_big))

    def test_keys(self):
        self.assertEqual(oidc.rsa_key(self.key.jwk("k")), (self.key.n, self.key.e))
        weak = RsaKey(self.tmp, "weak", 1024)
        for bad in ({**self.key.jwk("k"), "kty": "EC"}, {**self.key.jwk("k"), "use": "enc"},
                    {**self.key.jwk("k"), "alg": "RS512"}, weak.jwk("w"), {**self.key.jwk("k"), "e": b64(b"\x02")},
                    {**self.key.jwk("k"), "n": "!!"}):
            with self.assertRaises(oidc.OidcError, msg=bad):
                oidc.rsa_key(bad)

    def test_settings(self):
        self.assertEqual(self.settings.client_secret, self.idp.client_secret)
        self.assertNotIn(self.idp.client_secret, repr(self.settings))
        self.assertIsNone(oidc.settings_from({"OIDC_ISSUER": ""}))
        for key, value in (("OIDC_ISSUER", "http://idp.example"), ("OIDC_CLIENT_ID", ""),
                           ("OIDC_REDIRECT_URL", "https://cp.example:9443/elsewhere"),
                           ("OIDC_REDIRECT_URL", "http://cp.example/api/v1/auth/oidc/callback"),
                           ("OIDC_SCOPES", "profile email"), ("OIDC_ROLE_CLAIM", "groups; drop"),
                           ("OIDC_SESSION_HOURS", "72"), ("OIDC_CA_FILE", "/nonexistent/ca.pem")):
            with self.assertRaises(ValueError, msg=key):
                oidc.settings_from({**self.values, key: value})
        with self.assertRaises(ValueError):
            oidc.settings_from({**self.values, "OIDC_ADMIN_VALUES": "", "OIDC_OPERATOR_VALUES": "",
                                "OIDC_VIEWER_VALUES": ""})
        readable = self.tmp / "secret-for-all"
        readable.write_text("x")
        readable.chmod(0o644)
        with self.assertRaises(ValueError):
            oidc.settings_from({**self.values, "OIDC_CLIENT_SECRET_FILE": str(readable)})
        public = oidc.settings_from({**self.values, "OIDC_CLIENT_SECRET_FILE": str(self.tmp / "absent")})
        self.assertIsNone(public.client_secret, "no secret: a public client with PKCE")

    def test_client_keys_and_subject_references(self):
        self.assertEqual(oidc.client_key("192.0.2.10"), "192.0.2.10")
        self.assertEqual(oidc.client_key("2001:db8::1"), "2001:db8::/64")
        self.assertEqual(oidc.client_key("::ffff:192.0.2.10"), "192.0.2.10")
        self.assertEqual(oidc.subject_ref("https://idp.example", "a"), oidc.subject_ref("https://idp.example", "a"))
        self.assertNotEqual(oidc.subject_ref("https://idp.example", "a"), oidc.subject_ref("https://idp2.example", "a"))
        self.assertRegex(oidc.subject_ref("https://idp.example", "a"), r"^[0-9a-f]{16}$")

    def test_display_names_are_plain_text(self):
        self.assertEqual(oidc.display_name({"preferred_username": "<script>alice\n"}), "scriptalice")
        self.assertEqual(oidc.display_name({"sub": "x" * 300}), "x" * 100)


if __name__ == "__main__":
    unittest.main()
