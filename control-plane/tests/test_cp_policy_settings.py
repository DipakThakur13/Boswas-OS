"""Policies with the optional settings: direct Wine, the update channel, the required EDR agent.

Run: python3 -m unittest discover -s tests   (needs the openssl command)

The Control Plane signs them only when valid, leaves them out when they are
not set (policies stay valid for older agents), records them in the audit
trail. The round trip with a real agent over mutual TLS is in
test_cp_integration.py.
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cp_testlib import ADMIN, ControlPlaneCase  # noqa: E402

from boswas_agent import policydoc  # noqa: E402
from boswas_cp.service import ServiceError  # noqa: E402


def body(**extra):
    doc = policydoc.default_policy(name="engineering")
    out = {k: doc[k] for k in ("name", "description", "compat", "agent", "updates")}
    out.update(extra)
    return out


class PublishTests(ControlPlaneCase):
    def test_settings_are_signed_when_set_and_absent_otherwise(self):
        plain = self.cp.publish_policy(ADMIN, body())["document"]
        self.assertNotIn("security", plain)
        self.assertNotIn("channel", plain["updates"])
        self.assertNotIn("direct_wine", plain["compat"])
        b = body(security={"required_edr": "wazuh-agent"})
        b["updates"] = {**b["updates"], "channel": "qa"}
        b["compat"] = {**b["compat"], "direct_wine": "allow"}
        doc = self.cp.publish_policy(ADMIN, b)["document"]
        self.assertEqual((doc["security"], doc["updates"]["channel"], doc["compat"]["direct_wine"]),
                         ({"required_edr": "wazuh-agent"}, "qa", "allow"))
        envelope = json.loads(self.cp.current_policy("engineering")["envelope"])
        self.assertEqual(policydoc.open_envelope(envelope, self.pki.policy_public_key()), doc)
        detail = self.events("POLICY_UPDATED")[0]["detail"]
        self.assertEqual((detail["required_edr"], detail["update_channel"], detail["direct_wine"]),
                         ("wazuh-agent", "qa", "allow"))

    def test_invalid_settings_are_refused(self):
        for bad in (body(security={"required_edr": "not a service"}), body(security={"edr": "x"}),
                    body(other={})):
            with self.assertRaises(ServiceError) as ctx:
                self.cp.publish_policy(ADMIN, bad)
            self.assertIn(ctx.exception.code, ("INVALID_POLICY", "INVALID_REQUEST"))
        b = body()
        b["updates"] = {**b["updates"], "channel": "beta"}
        with self.assertRaises(ServiceError):
            self.cp.publish_policy(ADMIN, b)


if __name__ == "__main__":
    unittest.main()
