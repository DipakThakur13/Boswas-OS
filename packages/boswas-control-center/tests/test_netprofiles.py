"""802.1X and VPN profiles: NetworkManager's settings for each sign-in method and VPN kind, the checks of
certificate files, reading a profile back from nmcli, the bridge's new commands, and the dialogs and sections
that send them (on a fake bridge).

Run: QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_fixtures as fx  # noqa: E402,F401

from boswas_control_center import nmprofiles as nmp  # noqa: E402
from boswas_control_center import servicebridge as sb  # noqa: E402

try:
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    PYSIDE = True
except ImportError:
    PYSIDE = False

CERT = b"-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----\n"
# The markers are split so that the repository check for key material does not take a test for a key.
KEY = (b"-----BEGIN ENCRYPTED PRIVATE" b" KEY-----\nMIIFHDBOBgkqhkiG9w0BBQ0wQTApBgkqhkiG\n-----END ENCRYPTED PRIVATE"
       b" KEY-----\n")
P12 = bytes([0x30, 0x07, 0x02, 0x01, 0x03, 0x30, 0x02, 0x05, 0x00])
UUID = "6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70"


class Files:
    def __init__(self):
        self.dir = tempfile.TemporaryDirectory()

    def write(self, name: str, data: bytes) -> str:
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path


class EapTest(unittest.TestCase):
    def test_peap_with_a_remembered_password_and_the_system_authorities(self):
        settings = nmp.eap_settings(nmp.Eap(identity=" asha@example.com ", password="pw", domain="radius.example.com"))
        self.assertEqual(settings, {"eap": ["peap"], "identity": "asha@example.com", "phase2-auth": "mschapv2",
                                    "password-flags": 0, "password": "pw", "system-ca-certs": True,
                                    "domain-suffix-match": "radius.example.com"})

    def test_ttls_asked_every_time_and_not_validated(self):
        settings = nmp.eap_settings(nmp.Eap(method="ttls", inner="pap", identity="asha", password="typed",
                                            remember=False, anonymous="anonymous@example.com", ca="none",
                                            domain="ignored.example.com"))
        self.assertEqual(settings["password-flags"], 2)
        self.assertNotIn("password", settings, "a password that is asked each time is not saved")
        self.assertEqual((settings["phase2-auth"], settings["anonymous-identity"]), ("pap", "anonymous@example.com"))
        self.assertFalse(settings["system-ca-certs"])
        self.assertNotIn("domain-suffix-match", settings)
        self.assertNotIn("ca-cert", settings)

    def test_tls_with_certificate_files(self):
        files = Files()
        ca, cert, key, p12 = (files.write("ca.pem", CERT), files.write("me.pem", CERT), files.write("me.key", KEY),
                              files.write("me.p12", P12))
        settings = nmp.eap_settings(nmp.Eap(method="tls", identity="asha", ca="file", ca_file=ca, client_cert=cert,
                                            private_key=key, key_password="k", remember=True))
        self.assertEqual((settings["ca-cert"], settings["client-cert"], settings["private-key"]), (ca, cert, key))
        self.assertEqual((settings["private-key-password"], settings["private-key-password-flags"]), ("k", 0))
        self.assertNotIn("phase2-auth", settings)
        # One PKCS#12 file holds both.
        bundle = nmp.eap_settings(nmp.Eap(method="tls", identity="asha", client_cert=p12, remember=False,
                                          domain="radius.example.com"))
        self.assertEqual((bundle["client-cert"], bundle["private-key"], bundle["private-key-password-flags"]),
                         (p12, p12, 2))
        # The wrong file in the wrong place is refused before anything is sent.
        self.assertIn("key, not a certificate", nmp.eap_problem(nmp.Eap(method="tls", identity="a", ca="file",
                                                                         ca_file=key, client_cert=cert)))
        self.assertIn("certificate, not a private key",
                      nmp.eap_problem(nmp.Eap(method="tls", identity="a", client_cert=cert, private_key=cert,
                                              domain="radius.example.com")))

    def test_what_cannot_work_is_refused(self):
        for eap in (nmp.Eap(identity=""), nmp.Eap(identity="a\nb", password="p"), nmp.Eap(identity="a"),
                    nmp.Eap(identity="a", password="p", inner="pap"), nmp.Eap(method="leap", identity="a"),
                    nmp.Eap(identity="a", password="p", domain="not a domain"),
                    nmp.Eap(identity="a", password="p", ca="file", ca_file="relative.pem")):
            self.assertTrue(nmp.eap_problem(eap), eap)
            with self.assertRaises(ValueError):
                nmp.eap_settings(eap)
        # Editing: an empty password keeps the saved one.
        self.assertEqual(nmp.eap_problem(nmp.Eap(identity="a", domain="radius.example.com", editing=True)), "")
        self.assertNotIn("password", nmp.eap_settings(nmp.Eap(identity="a", domain="radius.example.com",
                                                              editing=True)))

    def test_the_system_authorities_are_trusted_only_for_a_domain(self):
        # Any public authority signs certificates for anybody: without a domain (or with a top-level one) a
        # look-alike network with any such certificate would receive the password.
        for domain in ("", "  ", "com", ".org", "*.net"):
            eap = nmp.Eap(identity="asha@example.com", password="pw", ca="system", domain=domain)
            self.assertEqual(nmp.eap_problem(eap), nmp.NO_DOMAIN, domain)
            with self.assertRaises(ValueError):
                nmp.eap_settings(eap)
        for domain in ("radius.example.com", "example.com", "nps.example.com;radius.example.org"):
            self.assertEqual(nmp.eap_problem(nmp.Eap(identity="a", password="p", domain=domain)), "", domain)
        # With the organisation's own authority, or (warned) none, the domain is up to the person.
        files = Files()
        ca = files.write("ca.pem", CERT)
        self.assertEqual(nmp.eap_problem(nmp.Eap(identity="a", password="p", ca="file", ca_file=ca)), "")
        self.assertEqual(nmp.eap_problem(nmp.Eap(identity="a", password="p", ca="none")), "")
        self.assertTrue(nmp.eap_problem(nmp.Eap(identity="a", password="p", ca="keep")), "nothing to keep")

    def test_editing_keeps_the_saved_certificate_and_domain(self):
        # The review's case: a profile that checks with a CA file and a domain, edited to change the password.
        shown = "\n".join([
            "connection.id:Office", "connection.uuid:" + UUID, "802-1x.eap:peap", "802-1x.identity:asha@example.com",
            "802-1x.anonymous-identity:", "802-1x.phase2-auth:mschapv2",
            "802-1x.domain-suffix-match:radius.example.com", "802-1x.system-ca-certs:no", "802-1x.ca-cert:<hidden>",
            "802-1x.password-flags:0 (none)",
        ])
        read = nmp.parse_8021x(shown)
        self.assertEqual((read.ca, read.domain), ("keep", "radius.example.com"))
        read.password = "new password"
        saved = nmp.eap_settings(read)
        self.assertEqual((saved["ca-cert"], saved["system-ca-certs"], saved["domain-suffix-match"]),
                         ({"keep": True}, False, "radius.example.com"))
        # A path (made with nmcli) is kept the same way; only a profile that checks nothing reads as "none".
        self.assertEqual(nmp.parse_8021x(shown.replace("<hidden>", "/etc/ssl/office-ca.pem")).ca, "keep")
        self.assertEqual(nmp.parse_8021x(shown.replace("802-1x.ca-cert:<hidden>", "802-1x.ca-cert:")).ca, "none")
        self.assertIn("802-1x.ca-cert", nmp.EAP_FIELDS)
        # Choosing otherwise is the person's to do.
        read.ca = "none"
        self.assertNotIn("ca-cert", nmp.eap_settings(read))

    def test_whole_profiles(self):
        wifi = nmp.wifi_enterprise_profile("Office", nmp.Eap(identity="a", password="p", domain="radius.example.com"))
        self.assertEqual(wifi["connection"], {"id": "Office", "type": "802-11-wireless"})
        self.assertEqual(wifi["802-11-wireless-security"], {"key-mgmt": "wpa-eap"})
        lab = nmp.Eap(identity="a", password="p", domain="lab.example.com")
        self.assertEqual(nmp.wifi_enterprise_profile("Lab", lab, suite_b=True)["802-11-wireless-security"]["key-mgmt"],
                         "wpa-eap-suite-b-192")
        wired = nmp.wired_enterprise_profile("Wired connection 1", nmp.Eap(identity="a", password="p", ca="none"))
        self.assertEqual(set(wired), {"connection", "802-1x"}, "the Ethernet setting of the profile stays as it is")
        with self.assertRaises(ValueError):
            nmp.wifi_enterprise_profile("x" * 33, nmp.Eap(identity="a", password="p", domain="radius.example.com"))


class CertificateTest(unittest.TestCase):
    def test_formats_by_structure(self):
        self.assertEqual(nmp.certificate_format(CERT), "cert")
        self.assertEqual(nmp.certificate_format(KEY), "key")
        self.assertEqual(nmp.certificate_format(CERT + KEY), "key")
        self.assertEqual(nmp.certificate_format(P12), "pkcs12")
        self.assertEqual(nmp.certificate_format(bytes([0x30, 0x07, 0x02, 0x01, 0x00, 0x30, 0x02, 0x05, 0x00])), "key")
        der = bytes([0x30, 0x08, 0x30, 0x03, 0x02, 0x01, 0x02, 0x05, 0x01, 0x00])
        self.assertEqual(nmp.certificate_format(der), "cert")
        for junk in (b"", b"hello", b"\x7fELF", b"-----BEGIN CERTIFICATE-----\nAAAA\n",
                     b"-----BEGIN OPENSSH PRIVATE" b" KEY-----\nAAAA\n-----END OPENSSH PRIVATE" b" KEY-----\n",
                     bytes([0x30, 0x02, 0x05, 0x00, 0xFF]), bytes([0x30, 0x84, 0xFF, 0xFF, 0xFF, 0xFF])):
            self.assertEqual(nmp.certificate_format(junk), "", junk)

    def test_what_networkmanager_reads_as_a_path_is_no_certificate(self):
        # NetworkManager takes bytes that start with these as a file path or a token's URI, whatever follows.
        files = Files()
        for prefix in (b"file:///home/asha/notes", b"pkcs11:token=x;"):
            data = prefix + CERT + b"\0"
            self.assertEqual(nmp.certificate_format(data), "", prefix)
            self.assertTrue(nmp.certificate_problem(files.write("odd.pem", data), "ca"))
        self.assertEqual(nmp.certificate_format(CERT + b"file://"), "cert")

    def test_files_are_opened_safely(self):
        files = Files()
        cert = files.write("ca.pem", CERT)
        self.assertEqual(nmp.certificate_problem(cert, "ca"), "")
        link = os.path.join(files.dir.name, "link.pem")
        os.symlink(cert, link)
        self.assertTrue(nmp.certificate_problem(link, "ca"), "a symbolic link is not followed")
        self.assertTrue(nmp.certificate_problem(files.dir.name, "ca"))
        big = files.write("big.pem", b"A" * (nmp.MAX_CERTIFICATE + 1))
        self.assertIn("too large", nmp.certificate_problem(big, "ca"))
        self.assertTrue(nmp.certificate_problem("ca.pem", "ca"))
        self.assertTrue(nmp.certificate_problem("/nonexistent-dir/ca.pem", "ca"))


class VpnTest(unittest.TestCase):
    def test_openconnect_keeps_no_secret(self):
        profile = nmp.vpn_profile(nmp.Vpn(kind="openconnect", name="Campus", gateway="vpn.example.com",
                                          protocol="gp", user="asha", password="never kept", remember=True))
        self.assertEqual(profile["connection"], {"id": "Campus", "type": "vpn", "autoconnect": False})
        vpn = profile["vpn"]
        self.assertEqual(vpn["service-type"], "org.freedesktop.NetworkManager.openconnect")
        self.assertEqual((vpn["data"]["gateway"], vpn["data"]["protocol"], vpn["data"]["cookie-flags"]),
                         ("vpn.example.com", "gp", "2"))
        self.assertNotIn("secrets", vpn, "the sign-in is done each time; nothing is stored")
        self.assertEqual(vpn["user-name"], "asha")

    def test_l2tp_vpnc_and_openvpn(self):
        l2tp = nmp.vpn_profile(nmp.Vpn(kind="l2tp", name="Office", gateway="203.0.113.5", user="asha",
                                       password="pw", remember=True, psk="shared"))["vpn"]
        self.assertEqual(l2tp["data"]["ipsec-enabled"], "yes")
        self.assertEqual(l2tp["secrets"], {"ipsec-psk": "shared", "password": "pw"})
        self.assertEqual(l2tp["data"]["password-flags"], "0")
        vpnc = nmp.vpn_profile(nmp.Vpn(kind="vpnc", name="HQ", gateway="vpn.example.com", user="asha", group="staff",
                                       group_password="grp", remember=False))["vpn"]
        self.assertEqual((vpnc["data"]["IPSec gateway"], vpnc["data"]["IPSec ID"], vpnc["data"]["Xauth username"]),
                         ("vpn.example.com", "staff", "asha"))
        self.assertEqual(vpnc["data"]["Xauth password-flags"], "2")
        self.assertEqual(vpnc["secrets"], {"IPSec secret": "grp"}, "the user's password is asked each time")
        files = Files()
        ca = files.write("ca.crt", CERT)
        openvpn = nmp.vpn_profile(nmp.Vpn(kind="openvpn", name="Provider", gateway="nl.example.net:1194",
                                          user="asha", ca_file=ca))["vpn"]
        self.assertEqual((openvpn["data"]["remote"], openvpn["data"]["connection-type"], openvpn["data"]["ca"]),
                         ("nl.example.net:1194", "password", ca))
        self.assertEqual(openvpn["data"]["password-flags"], "2")

    def test_what_cannot_work_is_refused(self):
        for vpn in (nmp.Vpn(name="", gateway="x"), nmp.Vpn(name="a", gateway="-oProxyCommand=x"),
                    nmp.Vpn(name="a", gateway="vpn example"), nmp.Vpn(kind="l2tp", name="a", gateway="g", user="u"),
                    nmp.Vpn(kind="vpnc", name="a", gateway="g", user="u"), nmp.Vpn(kind="ssh", name="a", gateway="g"),
                    nmp.Vpn(kind="openconnect", name="a", gateway="g", protocol="ssh"),
                    nmp.Vpn(kind="openvpn", name="a", gateway="g", user="u", remember=True)):
            self.assertTrue(nmp.vpn_problem(vpn), vpn)

    def test_reading_back_for_editing(self):
        text = ("connection.id:Office\nconnection.uuid:" + UUID + "\nvpn.service-type:"
                "org.freedesktop.NetworkManager.l2tp\nvpn.user-name:asha\nvpn.data:gateway = 203.0.113.5, "
                "ipsec-enabled = yes, password-flags = 2, user = asha\n")
        vpn = nmp.parse_vpn(text)
        self.assertEqual((vpn.kind, vpn.name, vpn.gateway, vpn.user, vpn.remember, vpn.editing),
                         ("l2tp", "Office", "203.0.113.5", "asha", False, True))
        self.assertEqual(vpn.data["ipsec-enabled"], "yes")
        # The data the page does not show is kept on save; an empty key keeps the saved one.
        saved = nmp.vpn_profile(vpn)["vpn"]
        self.assertNotIn("secrets", saved)
        self.assertIsNone(nmp.parse_vpn("vpn.service-type:org.example.other\n"))
        eap = nmp.parse_8021x("802-1x.eap:peap\n802-1x.identity:asha\n802-1x.phase2-auth:mschapv2\n"
                              "802-1x.system-ca-certs:yes\n802-1x.domain-suffix-match:radius.example.com\n"
                              "802-1x.password-flags:2 (not saved)\n")
        self.assertEqual((eap.method, eap.identity, eap.ca, eap.domain, eap.remember, eap.editing),
                         ("peap", "asha", "system", "radius.example.com", False, True))
        self.assertIsNone(nmp.parse_8021x("802-1x.eap:\n"))


class BridgeCommandsTest(unittest.TestCase):
    def test_new_commands_and_events(self):
        profile = nmp.vpn_profile(nmp.Vpn(kind="l2tp", name="Office", gateway="g", user="u", psk="s"))
        command = sb.command("profile-save", request=4, uuid=UUID, profile=profile)
        line = json.loads(sb.encode(command))
        self.assertEqual((line["cmd"], line["request"], line["uuid"]), ("profile-save", 4, UUID))
        self.assertNotIn("s", sb.describe(command).split("profile=")[1][:12], "the profile is withheld")
        self.assertIn("profile=<withheld>", sb.describe(command))
        self.assertEqual(sb.command("vpn-connect", uuid=UUID), {"cmd": "vpn-connect", "uuid": UUID})
        for bad in ({"cmd": "vpn-connect", "uuid": "../x"}, {"cmd": "profile-save", "request": 1, "profile": []},
                    {"cmd": "profile-save", "request": True, "profile": profile},
                    {"cmd": "profile-save", "request": 1, "profile": {"connection": "x"}}):
            with self.assertRaises(ValueError):
                sb.validated(bad)
        name, state = sb.parse_event({"event": "profile-saved", "request": 4, "ok": True, "uuid": UUID})
        self.assertEqual((name, state), ("profile-saved", sb.ProfileSaved(4, True, UUID, "")))
        _, refused = sb.parse_event({"event": "profile-saved", "request": 5, "ok": False, "message": "No."})
        self.assertEqual((refused.ok, refused.message), (False, "No."))
        _, network = sb.parse_event({"event": "network", "access_points": [{"ssid": "Office", "enterprise": True}],
                                     "vpns": [{"uuid": UUID, "name": "Office", "kind": "L2TP/IPsec", "active": True},
                                              {"uuid": "bad", "name": "x"}]})
        self.assertTrue(network.access_points[0].enterprise)
        self.assertEqual(network.vpns, (sb.VpnConnection(UUID, "Office", "L2TP/IPsec", True, False),))


if PYSIDE:
    import boswas_fluent as fluent
    from boswas_fluent import testing

    from boswas_control_center.ui import bridgeclient
    from boswas_control_center.ui.settings import connectivity, netprofiles

    class DialogCase(testing.FluentTestCase):
        def setUp(self):
            super().setUp()
            self.bridge = bridgeclient.FakeBridge()
            self.host = QWidget()
            QVBoxLayout(self.host)
            self.show(self.host, 900, 760)

    @unittest.skipUnless(PYSIDE, "PySide6 is not installed")
    class DialogsTest(DialogCase):
        def test_the_enterprise_dialog_shows_what_the_method_needs(self):
            dialog = netprofiles.EnterpriseDialog(self.host, "Sign in to Office")
            dialog.open()
            testing.process()
            self.assertFalse(dialog.primary_button.isEnabled())
            dialog.identity.setText("asha")
            dialog.password.setText("pw")
            testing.process()
            self.assertFalse(dialog.primary_button.isEnabled(), "the system certificates need the domain")
            self.assertEqual(dialog.problem.text(), nmp.NO_DOMAIN)
            dialog.domain.setText("radius.example.com")
            testing.process()
            self.assertTrue(dialog.primary_button.isEnabled())
            self.assertFalse(dialog.client_cert.isVisible())
            dialog.method.setCurrentIndex(dialog.method.findData("tls"))
            testing.process()
            self.assertTrue(dialog.client_cert.isVisible() and not dialog.password.isVisible())
            self.assertFalse(dialog.primary_button.isEnabled(), "TLS needs a certificate")
            dialog.method.setCurrentIndex(dialog.method.findData("ttls"))
            dialog.ca.setCurrentIndex(dialog.ca.findData("none"))
            testing.process()
            self.assertTrue(dialog.warning.isVisible() and not dialog.domain.isVisible())
            self.assertEqual(dialog.inner.count(), len(nmprofiles_inner("ttls")))
            eap = dialog.eap()
            self.assertEqual((eap.method, eap.ca, eap.identity, eap.password), ("ttls", "none", "asha", "pw"))
            dialog.reject()
            testing.process()
            self.assertEqual(dialog.password.text(), "", "the password box is emptied")

        def test_editing_offers_to_keep_the_saved_certificate(self):
            eap = nmp.Eap(identity="asha", ca="keep", domain="radius.example.com", editing=True)
            dialog = netprofiles.EnterpriseDialog(self.host, "Office", eap)
            dialog.open()
            testing.process()
            self.assertEqual((dialog.ca.currentData(), dialog.ca.currentText()), ("keep", nmp.CA_KEEP))
            self.assertTrue(dialog.domain.isVisible() and not dialog.ca_file.isVisible() and not dialog.warning.isVisible())
            self.assertTrue(dialog.primary_button.isEnabled(), "a new password is not needed to save")
            dialog.password.setText("new")
            saved = nmp.eap_settings(dialog.eap())
            self.assertEqual((saved["ca-cert"], saved["domain-suffix-match"]), ({"keep": True}, "radius.example.com"))
            dialog.reject()
            # A new profile has nothing to keep.
            fresh = netprofiles.EnterpriseDialog(self.host, "Office")
            self.assertEqual(fresh.ca.findData("keep"), -1)
            fresh.reject()

        def test_the_vpn_dialog_and_the_saver(self):
            dialog = netprofiles.VpnDialog(self.host)
            dialog.open()
            dialog.kind.setCurrentIndex(dialog.kind.findData("vpnc"))
            testing.process()
            self.assertTrue(dialog.group.isVisible() and not dialog.protocol.isVisible())
            for field, text in ((dialog.name, "HQ"), (dialog.gateway, "vpn.example.com"), (dialog.user, "asha"),
                                (dialog.group, "staff")):
                field.setText(text)
            testing.process()
            self.assertTrue(dialog.primary_button.isEnabled())
            saved = []
            saver = netprofiles.ProfileSaver(self.host, self.bridge)
            self.bridge.start()
            self.assertTrue(saver.save(nmp.vpn_profile(dialog.value()), lambda *answer: saved.append(answer)))
            command = self.bridge.commands("profile-save")[-1]
            self.assertEqual(command["profile"]["vpn"]["data"]["IPSec ID"], "staff")
            self.bridge.profile_saved.emit(sb.ProfileSaved(command["request"] + 100, True, UUID))
            self.assertEqual(saved, [], "another request's answer")
            self.bridge.profile_saved.emit(sb.ProfileSaved(command["request"], True, UUID))
            self.assertEqual(saved, [(True, UUID, "")])
            dialog.reject()

        def test_an_enterprise_network_is_signed_in_to_and_then_connected(self):
            office = sb.AccessPoint("Office", 80, True, False, False, False, True)
            self.bridge.set_state(sb.NETWORK, sb.NetworkState(True, "none", False, True, True, None, False, (office,)))
            wifi = connectivity.WifiSection(self.host, bridge=self.bridge)
            self.host.layout().addWidget(wifi)
            wifi.activate()
            testing.process()
            self.assertIn("Enterprise", wifi.networks.row("Office").description())
            wifi.connect_to("Office")
            testing.process()
            dialog = wifi.sign_in
            self.assertIsNotNone(dialog)
            self.assertEqual(self.bridge.commands("wifi-connect"), [], "no passphrase is asked for")
            dialog.identity.setText("asha@example.com")
            dialog.password.setText("pw")
            dialog.domain.setText("radius.example.com")
            testing.process()
            dialog.primary_button.click()
            testing.process()
            command = self.bridge.commands("profile-save")[-1]
            self.assertEqual(command["profile"]["802-1x"]["identity"], "asha@example.com")
            self.assertEqual(command["profile"]["802-11-wireless"]["ssid"], "Office")
            self.bridge.profile_saved.emit(sb.ProfileSaved(command["request"], True, UUID))
            testing.process()
            self.assertEqual(self.bridge.commands("wifi-connect"), [], "not before the network shows as saved")
            self.bridge.set_state(sb.NETWORK, access_points=(sb.AccessPoint("Office", 80, True, True, False, False,
                                                                            True),))
            testing.process()
            self.assertEqual(self.bridge.commands("wifi-connect")[-1], {"cmd": "wifi-connect", "ssid": "Office"})
            self.assertTrue(wifi.networks.row("Office").edit_button.isVisibleTo(self.host), "a saved one has Edit")
            wifi.deactivate()

    def nmprofiles_inner(method):
        return nmp.INNER_METHODS[method]


if __name__ == "__main__":
    unittest.main()
