"""The host firewall (security/firewall/nftables.conf): its text, nft's own check, and its behaviour.

    python3 -m unittest discover -s security/firewall/tests

The behaviour is tested with real packets in network namespaces (root and
iproute2 needed; skipped otherwise): a host that loads the ruleset, a peer
on the same link (a bridge), and a remote machine behind a router. The peer
and the remote machine send UDP datagrams with a tag in them; a listener on
the host reports the tags that arrived. A tun device on the host stands for
a VPN tunnel: datagrams are written into it as the tunnel's far end would.

    link 192.0.2.0/24 (public addresses), 192.168.77.0/24 (private),
         fd00:b0::/64:                host .1   peer .2   router .254
    remote 198.51.100.0/24 (public), 10.77.0.0/24 (private, routed):
                                      router .254          remote .2
    tunnel 10.8.0.0/24:               host .2 (tun device)  far end .1
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
IPV6 = os.path.isdir("/proc/sys/net/ipv6")
RULESET = os.path.join(HERE, "..", "nftables.conf")

LISTENER = r"""
import json, select, socket, struct, sys, time
socks = []
v4 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
v4.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
v4.bind(("0.0.0.0", 5353))
v4.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton("224.0.0.251"), socket.inet_aton("192.0.2.1")))
socks.append(v4)
for port in (40000, 9999):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", port))
    socks.append(s)
probe = socks[1]
if sys.argv[2] == "6":
    v6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
    v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    v6.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    v6.bind(("::", 5353))
    index = socket.if_nametoindex("h0")
    v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_JOIN_GROUP, socket.inet_pton(socket.AF_INET6, "ff02::fb") + struct.pack("@I", index))
    socks.append(v6)
print("ready", flush=True)
tags = []
end = time.time() + float(sys.argv[1])
while time.time() < end:
    r, _, _ = select.select(socks + [sys.stdin], [], [], 0.1)
    for s in r:
        if s is sys.stdin:
            line = sys.stdin.readline().strip()
            if line.startswith("probe"):
                # A WS-Discovery probe to the multicast group: "probe" from port 40000 (a port of the dynamic
                # range, as a socket bound to port 0 gets), "probe 9999" from the listener's port 9999, or
                # "probe PORT" from a socket of another program that shares PORT (SO_REUSEADDR), e.g. avahi's 5353.
                port = int(line.split()[1]) if " " in line else 40000
                sender = {40000: socks[1], 9999: socks[2]}.get(port)
                if sender is None:
                    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    sender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sender.bind(("0.0.0.0", port))
                sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton("192.0.2.1"))
                sender.sendto(b"probe", ("239.255.255.250", 3702))
                if port not in (40000, 9999):
                    sender.close()
                print("probed", flush=True)
            elif line == "done":
                end = 0
            continue
        data, _ = s.recvfrom(2048)
        if b"TAG:" in data:
            tags.append(data.split(b"TAG:", 1)[1].decode())
print(json.dumps(tags), flush=True)
"""

SENDER = r"""
import socket, sys
family, dest, port, sport, ttl, qr, tag, ifname = sys.argv[1:9]
fam = socket.AF_INET6 if family == "6" else socket.AF_INET
s = socket.socket(fam, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("::" if fam == socket.AF_INET6 else "0.0.0.0", int(sport)))
if fam == socket.AF_INET:
    s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, int(ttl))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, int(ttl))
    target = (dest, int(port))
else:
    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_UNICAST_HOPS, int(ttl))
    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, int(ttl))
    index = socket.if_nametoindex(ifname)
    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_IF, index)
    target = (dest, int(port), 0, index)
# A DNS header: id 0, flags with QR set (an answer) or clear (a query), no records; then the tag.
flags = b"\x84\x00" if qr == "1" else b"\x00\x00"
s.sendto(b"\x00\x00" + flags + b"\x00" * 8 + b"TAG:" + tag.encode(), target)
"""


# Writes IPv4/UDP datagrams into the host's tun device, as the far end of a VPN tunnel would send them.
TUNNEL = r"""
import fcntl, os, socket, struct, sys
name, src, dst, port, sport, ttl, qr, tag = sys.argv[1:9]
fd = os.open("/dev/net/tun", os.O_RDWR)
fcntl.ioctl(fd, 0x400454ca, struct.pack("16sH", name.encode(), 0x0001 | 0x1000))   # TUNSETIFF, IFF_TUN|IFF_NO_PI
flags = b"\x84\x00" if qr == "1" else b"\x00\x00"
payload = b"\x00\x00" + flags + b"\x00" * 8 + b"TAG:" + tag.encode()
udp = struct.pack("!HHHH", int(sport), int(port), 8 + len(payload), 0) + payload
header = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, int(ttl), 17, 0, socket.inet_aton(src),
                     socket.inet_aton(dst))
words = sum(struct.unpack("!10H", header))
while words > 0xFFFF:
    words = (words & 0xFFFF) + (words >> 16)
header = header[:10] + struct.pack("!H", ~words & 0xFFFF) + header[12:]
os.write(fd, header + udp)
os.close(fd)
"""


def text() -> str:
    with open(RULESET, encoding="utf-8") as handle:
        return handle.read()


class RulesetText(unittest.TestCase):
    def test_inbound_and_forward_drop_by_default(self):
        ruleset = text()
        self.assertIn("type filter hook input priority filter; policy drop;", ruleset)
        self.assertIn("type filter hook forward priority filter; policy drop;", ruleset)
        self.assertIn("type filter hook output priority filter; policy accept;", ruleset)

    def test_mdns_is_accepted_only_as_answers_from_the_local_link(self):
        rules = [line.strip() for line in text().splitlines()
                 if "$MDNS_PORT" in line and line.strip().endswith("accept")]
        self.assertEqual(len(rules), 4, rules)
        for rule in rules:
            self.assertIn("@th,80,1 1", rule, "only DNS answers (the QR bit)")
            self.assertTrue("224.0.0.251" in rule or "ff02::fb" in rule or "ttl 255" in rule
                            or "hoplimit 255" in rule, f"not limited to the local link: {rule}")
        self.assertIn("define MDNS_PORT = 5353", text())

    def test_no_port_is_opened_for_anything_else(self):
        accepts = [line.strip() for line in text().splitlines() if line.strip().endswith(" accept")]
        for rule in accepts:
            self.assertNotRegex(rule, r"^tcp ", "no TCP port is open")
            self.assertNotRegex(rule, r"^udp dport [0-9$]", f"a UDP port open to every source: {rule}")
        self.assertIn("udp sport $WSD_PORT udp dport @wsd_probe_ports accept", text())

    def test_discovery_arrives_only_on_ethernet_and_wifi_never_through_a_tunnel(self):
        accepts = [line.strip() for line in text().splitlines()
                   if ("$MDNS_PORT" in line or "$WSD_PORT" in line) and line.strip().endswith(" accept")]
        self.assertEqual(len(accepts), 6, accepts)
        for rule in accepts:
            self.assertTrue(rule.startswith("meta iiftype ether "), rule)

    def test_wsd_replies_only_from_private_and_link_local_addresses(self):
        """Security review, round 8 (office-release finding 1): the reply rule had no source limit at all."""
        ruleset = text()
        self.assertIn("define LOCAL_NET4 = { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 }", ruleset)
        self.assertIn("define LOCAL_NET6 = { fe80::/10, fc00::/7 }", ruleset)
        replies = [line.strip() for line in ruleset.splitlines() if "@wsd_probe_ports accept" in line]
        self.assertEqual(replies, [
            "meta iiftype ether ip saddr $LOCAL_NET4 udp sport $WSD_PORT udp dport @wsd_probe_ports accept",
            "meta iiftype ether ip6 saddr $LOCAL_NET6 udp sport $WSD_PORT udp dport @wsd_probe_ports accept"])

    def test_only_ports_of_the_dynamic_range_are_recorded(self):
        """A probe sent from 5353 (avahi's port, shared with SO_REUSEADDR) or 3702 must not open that port."""
        ruleset = text()
        self.assertIn("define DYNAMIC_PORTS = 32768", ruleset)
        updates = [line.strip() for line in ruleset.splitlines() if "update @wsd_probe_ports" in line]
        self.assertEqual(len(updates), 2, updates)
        for rule in updates:
            self.assertIn("udp dport $WSD_PORT udp sport >= $DYNAMIC_PORTS update @wsd_probe_ports { udp sport }",
                          rule)
        self.assertLess(max(5353, 3702), 32768)

    def test_the_wsd_window_is_short_and_bounded(self):
        match = re.search(r"set wsd_probe_ports \{(.*?)\}", text(), re.S)
        self.assertIsNotNone(match)
        body = match.group(1)
        self.assertIn("flags timeout", body)
        seconds = int(re.search(r"timeout ([0-9]+)s", body).group(1))
        self.assertLessEqual(seconds, 30)
        self.assertRegex(body, r"size [0-9]+")
        self.assertIn("update @wsd_probe_ports { udp sport }", text())

    def test_queries_are_dropped_after_the_local_additions_and_before_the_log(self):
        ruleset = text()
        include = ruleset.index('include "/etc/boswas/firewall/input.d/*.nft"')
        drop = ruleset.index("ip daddr 224.0.0.251 udp dport $MDNS_PORT drop")
        log = ruleset.index('log prefix "boswas-fw drop: "')
        self.assertLess(include, drop)
        self.assertLess(drop, log)


def _nft() -> str | None:
    return shutil.which("nft") or next((p for p in ("/usr/sbin/nft", "/sbin/nft") if os.path.exists(p)), None)


class NftCheck(unittest.TestCase):
    def test_nft_accepts_the_ruleset(self):
        nft = _nft()
        if nft is None:
            self.skipTest("nft is not installed")
        result = subprocess.run([nft, "-c", "-f", RULESET], capture_output=True, text=True, timeout=60)
        if result.returncode != 0 and re.search(r"netlink|permission|not permitted|protocol not supported",
                                                result.stderr, re.I):
            self.skipTest(f"no netfilter access here: {result.stderr.strip()}")
        self.assertEqual(result.returncode, 0, result.stderr)


def _can_use_namespaces() -> str | None:
    if os.geteuid() != 0:
        return "needs root"
    if _nft() is None or shutil.which("ip") is None:
        return "needs nft and iproute2"
    probe = subprocess.run(["unshare", "-n", "true"], capture_output=True, timeout=30)
    if probe.returncode != 0:
        return "network namespaces are not available"
    return None


@unittest.skipIf(_can_use_namespaces() is not None, _can_use_namespaces() or "")
class Behaviour(unittest.TestCase):
    """Real datagrams from the link and from behind a router."""

    @classmethod
    def setUpClass(cls):
        cls.suffix = uuid.uuid4().hex[:6]
        cls.ns = {name: f"bwfw-{name}-{cls.suffix}" for name in ("host", "peer", "router", "remote", "link")}
        cls.created: list[str] = []
        try:
            cls._build()
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for name in reversed(cls.created):
            subprocess.run(["ip", "netns", "del", name], capture_output=True, timeout=30)

    @classmethod
    def ip(cls, ns: str | None, *args: str) -> None:
        command = (["ip", "netns", "exec", cls.ns[ns]] if ns else []) + list(args)
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(f"{command}: {result.stderr.strip()}")

    @classmethod
    def _build(cls):
        for name in cls.ns.values():
            cls.ip(None, "ip", "netns", "add", name)
            cls.created.append(name)
        for key in cls.ns:
            cls.ip(key, "ip", "link", "set", "lo", "up")
        cls.ip("link", "ip", "link", "add", "br0", "type", "bridge")
        cls.ip("link", "ip", "link", "set", "br0", "up")
        # host, peer and router on the bridge
        for key, dev, v4, private, v6 in (("host", "h0", "192.0.2.1/24", "192.168.77.1/24", "fd00:b0::1/64"),
                                          ("peer", "p0", "192.0.2.2/24", "192.168.77.2/24", "fd00:b0::2/64"),
                                          ("router", "r0", "192.0.2.254/24", "192.168.77.254/24", "fd00:b0::fe/64")):
            cls.ip("link", "ip", "link", "add", f"l{dev}", "type", "veth", "peer", "name", dev)
            cls.ip("link", "ip", "link", "set", dev, "netns", cls.ns[key])
            cls.ip("link", "ip", "link", "set", f"l{dev}", "master", "br0")
            cls.ip("link", "ip", "link", "set", f"l{dev}", "up")
            cls.ip(key, "ip", "addr", "add", v4, "dev", dev)
            cls.ip(key, "ip", "addr", "add", private, "dev", dev)
            if IPV6:
                cls.ip(key, "ip", "-6", "addr", "add", v6, "dev", dev, "nodad")
            cls.ip(key, "ip", "link", "set", dev, "up")
        # the remote machine behind the router: a public address, and a private one for the private link subnet
        cls.ip("router", "ip", "link", "add", "r1", "type", "veth", "peer", "name", "x0")
        cls.ip("router", "ip", "link", "set", "x0", "netns", cls.ns["remote"])
        cls.ip("router", "ip", "addr", "add", "198.51.100.254/24", "dev", "r1")
        cls.ip("router", "ip", "addr", "add", "10.77.0.254/24", "dev", "r1")
        cls.ip("router", "ip", "link", "set", "r1", "up")
        cls.ip("router", "sysctl", "-q", "-w", "net.ipv4.ip_forward=1")
        cls.ip("remote", "ip", "addr", "add", "198.51.100.2/24", "dev", "x0")
        cls.ip("remote", "ip", "addr", "add", "10.77.0.2/24", "dev", "x0")
        cls.ip("remote", "ip", "link", "set", "x0", "up")
        cls.ip("remote", "ip", "route", "add", "default", "via", "198.51.100.254")
        cls.ip("remote", "ip", "route", "add", "192.168.77.0/24", "via", "10.77.0.254", "src", "10.77.0.2")
        cls.ip("host", "ip", "route", "add", "default", "via", "192.0.2.254")
        cls.ip("peer", "ip", "route", "add", "default", "via", "192.0.2.254")
        # the host's end of a VPN tunnel (a tun device: no link layer, interface type "none")
        cls.ip("host", "ip", "tuntap", "add", "mode", "tun", "name", "bt0")
        cls.ip("host", "ip", "addr", "add", "10.8.0.2/24", "dev", "bt0")
        cls.ip("host", "ip", "link", "set", "bt0", "up")
        cls.ip("host", "nft", "-f", RULESET)
        time.sleep(0.5)

    def send(self, ns: str, family: str, dest: str, port: int, sport: int, ttl: int, qr: bool, tag: str,
             ifname: str = "p0") -> None:
        self.ip(ns, sys.executable, "-I", "-c", SENDER, family, dest, str(port), str(sport), str(ttl),
                "1" if qr else "0", tag, ifname)

    def setUp(self):
        # Each test starts without a recorded probe (they last 10 seconds, longer than a test).
        self.ip("host", "nft", "flush", "set", "inet", "boswas_filter", "wsd_probe_ports")

    def tunnel(self, src: str, dest: str, port: int, sport: int, ttl: int, qr: bool, tag: str) -> None:
        """A datagram that arrives through the host's tun device (a VPN tunnel), from its far end."""
        self.ip("host", sys.executable, "-I", "-c", TUNNEL, "bt0", src, dest, str(port), str(sport), str(ttl),
                "1" if qr else "0", tag)

    def run_case(self, cases, probe_first: bool | str = False) -> list[str]:
        """Send ``cases`` (send() arguments, or ("tunnel", tunnel() arguments...)) to the host's listener and return
        the tags that arrived. ``probe_first``: True for a WS-Discovery probe from port 40000 first, or a port
        number ("9999", "5353") to probe from."""
        listener = subprocess.Popen(["ip", "netns", "exec", self.ns["host"], sys.executable, "-I", "-c", LISTENER,
                                     "20", "6" if IPV6 else "4"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(listener.stdout.readline().strip(), "ready")
            if probe_first:
                listener.stdin.write("probe\n" if probe_first is True else f"probe {probe_first}\n")
                listener.stdin.flush()
                self.assertEqual(listener.stdout.readline().strip(), "probed")
            for case in cases:
                if case[0] == "tunnel":
                    self.tunnel(*case[1:])
                else:
                    self.send(*case)
            time.sleep(1.0)
            listener.stdin.write("done\n")
            listener.stdin.flush()
            return json.loads(listener.stdout.readline())
        finally:
            listener.kill()
            listener.wait(timeout=10)
            listener.stdin.close()
            listener.stdout.close()

    def test_mdns_answers_from_the_link_arrive_and_nothing_else(self):
        got = self.run_case([
            ("peer", "4", "224.0.0.251", 5353, 5353, 255, True, "v4-multicast-answer"),
            ("peer", "4", "224.0.0.251", 5353, 5353, 255, False, "v4-multicast-query"),
            ("peer", "4", "224.0.0.251", 5353, 5353, 1, True, "v4-multicast-answer-ttl1"),
            ("peer", "4", "192.0.2.1", 5353, 5353, 255, True, "v4-unicast-answer-link"),
            ("peer", "4", "192.0.2.1", 5353, 5353, 64, True, "v4-unicast-answer-ttl64"),
            ("peer", "4", "192.0.2.1", 5353, 5353, 255, False, "v4-unicast-query-link"),
            ("remote", "4", "192.0.2.1", 5353, 5353, 255, True, "v4-unicast-answer-routed"),
            ("peer", "4", "192.0.2.1", 9999, 5353, 255, True, "v4-other-port"),
        ])
        self.assertEqual(sorted(got), sorted(["v4-multicast-answer", "v4-multicast-answer-ttl1",
                                              "v4-unicast-answer-link"]))

    @unittest.skipUnless(IPV6, "this kernel has no IPv6")
    def test_mdns_answers_over_ipv6(self):
        got = self.run_case([
            ("peer", "6", "ff02::fb", 5353, 5353, 255, True, "v6-multicast-answer"),
            ("peer", "6", "ff02::fb", 5353, 5353, 255, False, "v6-multicast-query"),
            ("peer", "6", "fd00:b0::1", 5353, 5353, 255, True, "v6-unicast-answer-link"),
            ("peer", "6", "fd00:b0::1", 5353, 5353, 64, True, "v6-unicast-answer-hop64"),
        ])
        self.assertEqual(sorted(got), ["v6-multicast-answer", "v6-unicast-answer-link"])

    def test_wsd_replies_only_after_a_probe(self):
        before = self.run_case([("peer", "4", "192.168.77.1", 40000, 3702, 64, True, "wsd-unasked"),
                                ("remote", "4", "192.168.77.1", 40000, 3702, 64, True, "wsd-unasked-remote")])
        self.assertEqual(before, [])
        after = self.run_case([("peer", "4", "192.168.77.1", 40000, 3702, 64, True, "wsd-reply"),
                               ("peer", "4", "192.168.77.1", 40000, 3703, 64, True, "wsd-wrong-source-port"),
                               ("peer", "4", "192.168.77.1", 9999, 3702, 64, True, "wsd-other-port")],
                              probe_first=True)
        self.assertEqual(after, ["wsd-reply"])

    # Security review, round 8 (office-release finding 1): the reviewer's proofs, and the tunnel.
    def test_wsd_replies_from_the_internet_are_dropped(self):
        """A host behind a router with a public address, from source port 3702, to the probe's port."""
        got = self.run_case([("remote", "4", "192.0.2.1", 40000, 3702, 64, True, "wsd-routed-public")],
                            probe_first=True)
        self.assertEqual(got, [])

    def test_a_private_network_behind_a_router_is_not_told_apart(self):
        """What the source rule cannot do (documented in nftables.conf): a private network behind a router counts
        as local, and a scanner on the link with a public address is not found by WS-Discovery."""
        got = self.run_case([("remote", "4", "192.168.77.1", 40000, 3702, 64, True, "wsd-routed-private"),
                             ("peer", "4", "192.0.2.1", 40000, 3702, 64, True, "wsd-link-public")], probe_first=True)
        self.assertEqual(got, ["wsd-routed-private"])

    def test_a_probe_from_a_service_port_opens_nothing(self):
        """Any program can share avahi's 5353 (SO_REUSEADDR) and send one probe from it; that must not let other
        hosts' mDNS queries (or anything from source port 3702) in. Nor may a probe from a port below the dynamic
        range open it."""
        got = self.run_case([("peer", "4", "192.168.77.1", 5353, 3702, 64, False, "query-link-private"),
                             ("remote", "4", "192.0.2.1", 5353, 3702, 64, False, "query-routed-public")],
                            probe_first="5353")
        self.assertEqual(got, [])
        got = self.run_case([("peer", "4", "192.168.77.1", 9999, 3702, 64, True, "reply-to-low-port")],
                            probe_first="9999")
        self.assertEqual(got, [])

    def test_discovery_through_a_tunnel_is_dropped(self):
        """The far end of a VPN tunnel is not on this link: neither its WS-Discovery replies nor its mDNS answers
        (even with TTL 255) arrive. The same datagrams from the link do."""
        got = self.run_case([("tunnel", "10.8.0.1", "10.8.0.2", 40000, 3702, 64, True, "wsd-tunnel"),
                             ("tunnel", "10.8.0.1", "10.8.0.2", 5353, 5353, 255, True, "mdns-tunnel"),
                             ("peer", "4", "192.168.77.1", 40000, 3702, 64, True, "wsd-link"),
                             ("peer", "4", "192.168.77.1", 5353, 5353, 255, True, "mdns-link")], probe_first=True)
        self.assertEqual(sorted(got), ["mdns-link", "wsd-link"])


if __name__ == "__main__":
    unittest.main()
