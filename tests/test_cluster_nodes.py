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
