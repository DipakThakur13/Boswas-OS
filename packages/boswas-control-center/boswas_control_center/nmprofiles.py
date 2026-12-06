"""Connection profiles for NetworkManager that Settings makes: 802.1X ("enterprise") Wi-Fi and wired networks,
and VPNs typed in by hand (OpenConnect, L2TP/IPsec, Cisco IPsec through vpnc, OpenVPN). Without Qt.

A profile is NetworkManager's own shape: settings (``connection``, ``802-1x``, ``vpn``, ...) of keys and
values. It goes to the services bridge as the ``profile`` of a ``profile-save`` command; the bridge checks
every setting and key against its allowlist (boswas_services::profile::parse), reads the certificate files
named here (as the user, no symbolic links, at most 256 KiB, PEM, DER or PKCS#12 by their structure) and
gives NetworkManager their bytes, which NetworkManager keeps in its own storage and parses again.
certificate_problem() makes the same structural check first, so that a wrong file is reported at once.

Secrets: a password the person asked to be remembered is part of the profile (flag 0: NetworkManager keeps
it, readable by administrators only); otherwise its flag is "not saved" (2) and the desktop's secret agent
asks for it each time the connection starts. No profile asks for agent-owned storage: the image has no
keyring.

Reading a profile to edit it uses nmcli's terse query (parse_8021x, parse_vpn); secrets are never read.
A saved CA certificate cannot be read back (nmcli shows NetworkManager's copy as "<hidden>"), so editing
offers "Keep the current certificate", sent as ``{"keep": true}``: the services put the saved one back. An
edit never checks the server less than the saved profile did unless the person chooses so.

The system's certificate authorities are used only together with a domain (``domain-suffix-match``):
without one, any certificate any public authority issued to anybody would pass, and a look-alike network
nearby would receive the password.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field

from . import netconfig

MAX_CERTIFICATE = 256 * 1024
MAX_TEXT = 1024
FLAG_SAVED, FLAG_NOT_SAVED = 0, 2

EAP_METHODS = {"peap": "Protected EAP (PEAP)", "ttls": "Tunneled TLS (TTLS)", "tls": "Certificate (TLS)"}
INNER_METHODS = {"peap": ("mschapv2", "gtc"), "ttls": ("mschapv2", "pap", "chap", "mschap", "gtc")}
INNER_LABELS = {"mschapv2": "MSCHAPv2", "gtc": "GTC", "pap": "PAP", "chap": "CHAP", "mschap": "MSCHAP"}
CA_CHOICES = {"system": "Use system certificates", "file": "Use a certificate file", "none": "Do not validate"}
CA_KEEP = "Keep the current certificate"      # offered when an edited profile has one
NO_DOMAIN = "Type the domain of the network's certificate, such as radius.example.com."

VPN_SERVICES = {
    "openconnect": "org.freedesktop.NetworkManager.openconnect",
    "l2tp": "org.freedesktop.NetworkManager.l2tp",
    "vpnc": "org.freedesktop.NetworkManager.vpnc",
    "openvpn": "org.freedesktop.NetworkManager.openvpn",
}
VPN_LABELS = {"openconnect": "OpenConnect (AnyConnect and compatible)", "l2tp": "L2TP/IPsec with a pre-shared key",
              "vpnc": "Cisco IPsec (vpnc)", "openvpn": "OpenVPN with a user name and password"}
OPENCONNECT_PROTOCOLS = {"anyconnect": "Cisco AnyConnect or openconnect", "gp": "Palo Alto GlobalProtect",
                         "nc": "Juniper Network Connect", "pulse": "Pulse Connect Secure", "f5": "F5 BIG-IP",
                         "fortinet": "Fortinet FortiGate", "array": "Array Networks"}
GATEWAY_RE = re.compile(r"^[A-Za-z0-9._~:/?#\[\]@!$&()*+,;=%-]{1,512}$")
DOMAIN_RE = re.compile(r"^[A-Za-z0-9*.-]{1,253}(;[A-Za-z0-9*.-]{1,253})*$")
IFNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
PEM_LABELS = {"CERTIFICATE": "cert", "TRUSTED CERTIFICATE": "cert", "X509 CERTIFICATE": "cert",
              "PRIVATE KEY": "key", "ENCRYPTED PRIVATE KEY": "key", "RSA PRIVATE KEY": "key", "EC PRIVATE KEY": "key",
              "DSA PRIVATE KEY": "key"}


def _plain(text: str, empty: bool = False) -> bool:
    return isinstance(text, str) and (empty or bool(text)) and len(text) <= MAX_TEXT and \
        not any(ord(c) < 32 or ord(c) == 127 for c in text)


# --- certificates --------------------------------------------------------------------------------------------

def _der_sequence(data: bytes) -> tuple[bytes, bytes] | None:
    if len(data) < 2 or data[0] != 0x30:
        return None
    first = data[1]
    if first < 0x80:
        length, rest = first, data[2:]
    else:
        count = first & 0x7F
        if count == 0 or count > 4 or len(data) < 2 + count:
            return None
        length, rest = int.from_bytes(data[2:2 + count], "big"), data[2 + count:]
    if len(rest) < length:
        return None
    return rest[:length], rest[length:]


def certificate_format(data: bytes) -> str:
    """"cert", "key", "pkcs12" or "" for bytes that are none of them (PEM, DER or PKCS#12 by structure)."""
    # NetworkManager takes bytes that start so as a file path or a token's URI, whatever follows.
    if data.startswith((b"file://", b"pkcs11:")):
        return ""
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        text = ""
    if "-----BEGIN " in text:
        found, rest, blocks = "", text, 0
        while "-----BEGIN " in rest:
            after = rest[rest.index("-----BEGIN ") + 11:]
            if "-----" not in after:
                return ""
            label = after[:after.index("-----")]
            end = f"-----END {label}-----"
            if end not in after or label not in PEM_LABELS:
                return ""
            body = after[len(label) + 5:after.index(end)].strip()
            if not body or not re.fullmatch(r"[A-Za-z0-9+/=\s:,-]+", body):
                return ""
            kind = PEM_LABELS[label]
            found = kind if found in ("", kind) else "key"
            blocks += 1
            if blocks > 64:
                return ""
            rest = after[after.index(end) + len(end):]
        return found
    outer = _der_sequence(data)
    if outer is None or outer[1]:
        return ""
    body = outer[0]
    if body[:4] == b"\x02\x01\x03\x30":
        return "pkcs12"
    if len(body) >= 4 and body[:2] == b"\x02\x01" and body[2] in (0, 1) and body[3] in (0x30, 0x02, 0x04):
        return "key"
    if body[:1] == b"\x30":
        inner = _der_sequence(body)
        return "cert" if inner is not None and inner[1] else ""
    return ""


def certificate_problem(path: str, kind: str) -> str:
    """Why the file cannot be the ``kind`` ("ca", "client" or "key") NetworkManager needs ("" when it can)."""
    if not path or not os.path.isabs(path):
        return "Choose the certificate file."
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        return f"The file could not be opened ({exc.strerror or exc})."
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        return "This is not a regular file."
    with os.fdopen(fd, "rb") as handle:
        if info.st_size > MAX_CERTIFICATE:
            return "This file is too large to be a certificate."
        data = handle.read(MAX_CERTIFICATE + 1)
    found = certificate_format(data)
    if not found:
        return "This file is not a certificate or key in PEM, DER or PKCS#12 format."
    wanted = {"ca": ("cert",), "client": ("cert", "pkcs12"), "key": ("key", "pkcs12")}[kind]
    if found not in wanted:
        return {"ca": "This file holds a key, not a certificate.", "client": "This file holds a key, not your "
                "certificate.", "key": "This file holds a certificate, not a private key."}[kind]
    return ""


# --- 802.1X --------------------------------------------------------------------------------------------------

@dataclass
class Eap:
    """What the person chose for 802.1X."""

    method: str = "peap"              # peap, ttls, tls
    inner: str = "mschapv2"           # inside PEAP or TTLS
    identity: str = ""
    password: str = ""                # "" keeps the saved one when a profile is edited
    remember: bool = True             # NetworkManager keeps the password; otherwise asked every time
    anonymous: str = ""
    ca: str = "system"                # system, file, none; keep (an edited profile's saved certificate)
    ca_file: str = ""
    domain: str = ""                  # the server certificate must be for this domain
    client_cert: str = ""             # TLS
    private_key: str = ""             # TLS (may be the same PKCS#12 file as the certificate)
    key_password: str = ""
    editing: bool = False             # an existing profile: an empty password keeps the saved one


def narrowing_domain(text: str) -> bool:
    """A domain that narrows the system's authorities to one organisation's server: every name of at least
    two labels (example.com, not com, which any certificate under it would match). As the services check."""
    return bool(text) and bool(DOMAIN_RE.fullmatch(text)) and all(
        len([label for label in name.strip(".*").split(".") if label]) >= 2 for name in text.split(";"))


def eap_problem(eap: Eap) -> str:
    """Why these 802.1X settings cannot be used ("" when they can)."""
    if eap.method not in EAP_METHODS:
        return "Choose how the network signs you in."
    if not _plain(eap.identity.strip()):
        return "Type your user name (identity)."
    if eap.method in INNER_METHODS:
        if eap.inner not in INNER_METHODS[eap.method]:
            return "Choose the sign-in inside the tunnel."
        if eap.remember and not eap.password and not eap.editing:
            return "Type your password, or let the device ask for it each time."
    if not _plain(eap.anonymous, empty=True):
        return "The anonymous identity cannot be used."
    if eap.ca == "file":
        problem = certificate_problem(eap.ca_file, "ca")
        if problem:
            return f"CA certificate: {problem}"
    elif eap.ca not in ("system", "none") and not (eap.ca == "keep" and eap.editing):
        return "Choose how the network's certificate is checked."
    if eap.ca != "none" and eap.domain.strip() and not DOMAIN_RE.fullmatch(eap.domain.strip()):
        return "The domain is a name such as radius.example.com."
    # Every public authority signs certificates for somebody: only the domain narrows them to this network's.
    if eap.ca == "system" and not narrowing_domain(eap.domain.strip()):
        return NO_DOMAIN
    if eap.method == "tls":
        problem = certificate_problem(eap.client_cert, "client")
        if problem:
            return f"Your certificate: {problem}"
        problem = certificate_problem(eap.private_key or eap.client_cert, "key")
        if problem:
            return f"Your private key: {problem}"
    if len(eap.password) > MAX_TEXT or len(eap.key_password) > MAX_TEXT:
        return "This password is too long."
    return ""


def eap_settings(eap: Eap) -> dict:
    """The ``802-1x`` setting for ``eap`` (eap_problem must be empty)."""
    problem = eap_problem(eap)
    if problem:
        raise ValueError(problem)
    settings: dict = {"eap": [eap.method], "identity": eap.identity.strip()}
    if eap.method == "tls":
        settings["client-cert"] = eap.client_cert
        settings["private-key"] = eap.private_key or eap.client_cert
        settings["private-key-password-flags"] = FLAG_SAVED if eap.remember and eap.key_password else FLAG_NOT_SAVED
        if eap.remember and eap.key_password:
            settings["private-key-password"] = eap.key_password
    else:
        settings["phase2-auth"] = eap.inner
        settings["password-flags"] = FLAG_SAVED if eap.remember else FLAG_NOT_SAVED
        if eap.remember and eap.password:
            settings["password"] = eap.password
    if eap.anonymous:
        settings["anonymous-identity"] = eap.anonymous.strip()
    settings["system-ca-certs"] = eap.ca == "system"
    if eap.ca == "file":
        settings["ca-cert"] = eap.ca_file
    elif eap.ca == "keep":
        settings["ca-cert"] = {"keep": True}      # the services put the saved certificate back
    if eap.ca != "none" and eap.domain.strip():
        settings["domain-suffix-match"] = eap.domain.strip()
    return settings


def wifi_enterprise_profile(ssid: str, eap: Eap, suite_b: bool = False) -> dict:
    """A WPA2/WPA3-Enterprise Wi-Fi profile, named after its network."""
    if not ssid or len(ssid.encode("utf-8")) > 32 or "\0" in ssid:
        raise ValueError("The network name must be 1 to 32 bytes.")
    return {
        "connection": {"id": ssid, "type": "802-11-wireless"},
        "802-11-wireless": {"ssid": ssid, "mode": "infrastructure"},
        "802-11-wireless-security": {"key-mgmt": "wpa-eap-suite-b-192" if suite_b else "wpa-eap"},
        "802-1x": eap_settings(eap),
    }


def wired_enterprise_profile(name: str, eap: Eap) -> dict:
    """802.1X for a wired connection, saved over the adapter's profile: the profile keeps its other settings
    (its Ethernet setting is not named, so its hardware address and MTU stay)."""
    if not _plain(name):
        raise ValueError("The connection needs a name.")
    return {"connection": {"id": name, "type": "802-3-ethernet"}, "802-1x": eap_settings(eap)}


# --- VPN -----------------------------------------------------------------------------------------------------

@dataclass
class Vpn:
    kind: str = "openconnect"         # openconnect, l2tp, vpnc, openvpn
    name: str = ""
    gateway: str = ""
    user: str = ""
    password: str = ""
    remember: bool = False            # not for OpenConnect, which signs in each time
    protocol: str = "anyconnect"      # OpenConnect
    group: str = ""                   # vpnc: the group name (IPSec ID)
    group_password: str = ""          # vpnc: the group password (IPSec secret)
    psk: str = ""                     # L2TP: the IPsec pre-shared key
    ca_file: str = ""                 # OpenVPN: the server's CA
    editing: bool = False
    data: dict = field(default_factory=dict)    # vpn.data of the profile being edited, kept


def vpn_problem(vpn: Vpn) -> str:
    """Why this VPN cannot be saved ("" when it can)."""
    if vpn.kind not in VPN_SERVICES:
        return "Choose the kind of VPN."
    if not _plain(vpn.name.strip()) or len(vpn.name) > 120:
        return "Give the connection a name."
    if not GATEWAY_RE.fullmatch(vpn.gateway.strip()) or vpn.gateway.strip().startswith("-"):
        return "Type the server's name or address, such as vpn.example.com."
    if not _plain(vpn.user.strip(), empty=vpn.kind == "openconnect"):
        return "Type your user name."
    if vpn.kind == "openconnect" and vpn.protocol not in OPENCONNECT_PROTOCOLS:
        return "Choose the kind of server."
    if vpn.kind == "vpnc" and not _plain(vpn.group.strip()):
        return "Type the group name your organisation gave you."
    if vpn.kind == "l2tp" and not vpn.psk and not vpn.editing:
        return "Type the pre-shared key your organisation gave you."
    if vpn.kind == "openvpn" and vpn.ca_file:
        problem = certificate_problem(vpn.ca_file, "ca")
        if problem:
            return f"CA certificate: {problem}"
    if vpn.kind != "openconnect" and vpn.remember and not vpn.password and not vpn.editing:
        return "Type your password, or let the device ask for it each time."
    for secret in (vpn.password, vpn.group_password, vpn.psk):
        if len(secret) > MAX_TEXT or "\0" in secret:
            return "A password is too long."
    return ""


def vpn_profile(vpn: Vpn) -> dict:
    """The NetworkManager profile for ``vpn`` (vpn_problem must be empty)."""
    problem = vpn_problem(vpn)
    if problem:
        raise ValueError(problem)
    gateway, user = vpn.gateway.strip(), vpn.user.strip()
    data = {key: value for key, value in vpn.data.items() if isinstance(key, str) and isinstance(value, str)}
    secrets: dict = {}
    flags = str(FLAG_SAVED if vpn.remember else FLAG_NOT_SAVED)
    if vpn.kind == "openconnect":
        data.update({"gateway": gateway, "protocol": vpn.protocol})
        # The session cookie is fetched at each sign-in and never kept.
        data.update({"cookie-flags": str(FLAG_NOT_SAVED), "gwcert-flags": str(FLAG_NOT_SAVED),
                     "gateway-flags": str(FLAG_NOT_SAVED)})
    elif vpn.kind == "l2tp":
        data.update({"gateway": gateway, "user": user, "password-flags": flags, "ipsec-enabled": "yes",
                     "ipsec-psk-flags": str(FLAG_SAVED)})
        if vpn.psk:
            secrets["ipsec-psk"] = vpn.psk
    elif vpn.kind == "vpnc":
        data.update({"IPSec gateway": gateway, "IPSec ID": vpn.group.strip(), "Xauth username": user,
                     "Xauth password-flags": flags, "xauth-password-type": "save" if vpn.remember else "ask",
                     "IPSec secret-flags": str(FLAG_SAVED), "ipsec-secret-type": "save"})
        if vpn.group_password:
            secrets["IPSec secret"] = vpn.group_password
    else:
        data.update({"remote": gateway, "connection-type": "password", "username": user, "password-flags": flags})
        if vpn.ca_file:
            data["ca"] = vpn.ca_file
    if vpn.remember and vpn.password and vpn.kind != "openconnect":
        secrets["Xauth password" if vpn.kind == "vpnc" else "password"] = vpn.password
    setting: dict = {"service-type": VPN_SERVICES[vpn.kind], "data": data}
    if user:
        setting["user-name"] = user
    if secrets:
        setting["secrets"] = secrets
    return {"connection": {"id": vpn.name.strip(), "type": "vpn", "autoconnect": False}, "vpn": setting,
            "ipv4": {"method": "auto"}}


# --- reading a profile to edit it ----------------------------------------------------------------------------

EAP_FIELDS = ("connection.id,connection.uuid,802-1x.eap,802-1x.identity,802-1x.anonymous-identity,"
              "802-1x.phase2-auth,802-1x.domain-suffix-match,802-1x.system-ca-certs,802-1x.ca-cert,"
              "802-1x.password-flags")
VPN_FIELDS = "connection.id,connection.uuid,vpn.service-type,vpn.user-name,vpn.data"


def parse_8021x(text: str) -> Eap | None:
    """The 802.1X settings of `nmcli -t -f EAP_FIELDS connection show uuid UUID` (None: the profile has none)."""
    fields = netconfig.parse_fields(text)
    first = lambda key: (fields.get(key) or [""])[0]
    method = first("802-1x.eap").split(",")[0]
    if not method:
        return None
    flags = first("802-1x.password-flags")
    # A CA certificate shows as "<hidden>" (NetworkManager's copy of its bytes), a path or a token's URI: it
    # is kept as it is unless the person chooses otherwise. "Do not validate" only when nothing checks.
    if first("802-1x.system-ca-certs") == "yes":
        ca = "system"
    elif first("802-1x.ca-cert"):
        ca = "keep"
    else:
        ca = "none"
    return Eap(method=method if method in EAP_METHODS else "peap", inner=first("802-1x.phase2-auth") or "mschapv2",
               identity=first("802-1x.identity"), anonymous=first("802-1x.anonymous-identity"), ca=ca,
               domain=first("802-1x.domain-suffix-match"),
               remember=not flags.startswith(("1", "2", "3")) and "not saved" not in flags, editing=True)


def parse_vpn(text: str) -> Vpn | None:
    """A VPN of `nmcli -t -f VPN_FIELDS connection show uuid UUID` that this page can edit (None otherwise)."""
    fields = netconfig.parse_fields(text)
    first = lambda key: (fields.get(key) or [""])[0]
    kind = next((k for k, service in VPN_SERVICES.items() if service == first("vpn.service-type")), "")
    if not kind:
        return None
    data: dict[str, str] = {}
    for item in ",".join(fields.get("vpn.data", [])).split(","):
        key, sep, value = item.strip().partition(" = ")
        if sep and key:
            data[key.strip()] = value.strip()
    gateway = data.get({"openconnect": "gateway", "l2tp": "gateway", "vpnc": "IPSec gateway", "openvpn": "remote"}[kind],
                       "")
    user = first("vpn.user-name") or data.get("user", data.get("username", data.get("Xauth username", "")))
    flags = data.get("Xauth password-flags" if kind == "vpnc" else "password-flags", "0")
    return Vpn(kind=kind, name=first("connection.id"), gateway=gateway, user=user, protocol=data.get("protocol",
               "anyconnect"), group=data.get("IPSec ID", ""), ca_file=data.get("ca", ""),
               remember=flags == "0" and kind != "openconnect", editing=True, data=data)
