"""Mixed cluster inventory exposes only the common, supported client fields."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
from cg_cluster_nodes import mh_proxy, neutral


class ClusterNodes(unittest.TestCase):
    def test_mixed_inventory(self):
        client = {"type": "anytls", "server": "example.org", "sni": "example.org",
                  "port": 443, "password": "fixture", "extra": "discard"}
        row = {"name": "AnyTLS", "kind": "anytls", "client": client}
        clean = mh_proxy(neutral(row))
        self.assertEqual(clean["password"], "fixture")
        self.assertNotIn("extra", clean)
        for override in ({"kind": "snell"}, {"pending_reload": True},
                         {"client": {**client, "skip-cert-verify": True}}, {"client": None}):
            self.assertIsNone(mh_proxy(neutral({**row, **override})))

    def test_mixed_naive_inventory(self):
        client = {"type": "naive", "server": "example.org", "sni": "example.org",
                  "port": 443, "username": "alice", "password": "secret",
                  "protocol": "https", "udp": True, "udp-over-tcp": True, "extra": "drop"}
        row = {"name": "Naive", "kind": "naive", "client": client}
        clean = mh_proxy(neutral(row))
        self.assertEqual(clean["type"], "naive")
        self.assertEqual(clean["username"], "alice")
        self.assertEqual(clean["protocol"], "https")
        self.assertTrue(clean["udp-over-tcp"])
        self.assertNotIn("extra", clean)
        quic = mh_proxy(neutral({**row, "client": {**client, "protocol": "quic"}}))
        self.assertEqual(quic["protocol"], "quic")
        for bad in ({"username": ""}, {"username": "a:b"}, {"protocol": "http"}):
            self.assertIsNone(mh_proxy(neutral({**row, "client": {**client, **bad}})))

