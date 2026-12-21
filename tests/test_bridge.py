"""Exercise the interop contract and permissions without contacting any VPS."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
import cg_bridge as B


class Handler(B.BridgeRoutesMixin):
    def __init__(self):
        self.headers = {}
        self.path = ""
        self.current = (None, None)

    def send(self, code, body, *_):
        return code, json.loads(body)

    def redirect(self, path, cookie=None):
        return path, cookie

    def session(self):
        return self.current

    def _session_cookie(self, token):
        return token

    def _local_inbounds_summary(self):
        return [{"name":"local","kind":"hysteria2","client":{"type":"hysteria2","server":"cg.example.org",
                 "port":24443,"sni":"cg.example.org","password":"fixture-local","alpn":["h3"]}},
                {"name":"unsupported","kind":"vless-reality","client":{}},
                {"name":"draft","kind":"anytls","pending_reload":True}]

    def is_https(self):
        return True


class BridgeTest(unittest.TestCase):
    def test_bound_single_use_login_and_import(self):
        with tempfile.TemporaryDirectory() as root:
            store, sessions = [], {}
            def write(path, data, mode):
                Path(path).write_text(data)
                os.chmod(path,mode)
            def save(cluster_nodes):
                store[:] = cluster_nodes
            p = SimpleNamespace(
                CS_ROOT=root, VERSION="1.66", SESSION_TTL=3600, LOCK=threading.Lock(),
                _SESSION_LOCK=threading.Lock(), Panel=SimpleNamespace(sessions=sessions),
                local_cluster_url=lambda:"https://cg.example.org", load_cluster=lambda:{"links":[{"url":"https://member.example.org"}]},
                atomic_write=write, _save_sessions_file=lambda _:None, remember_session=sessions.__setitem__,
                forget_session=lambda t:sessions.pop(t,None), load_client_routing=lambda:{"cluster_nodes":store},
                save_client_routing=save, sync_client_files=lambda **kw:None,
                _prune_cluster_client_nodes=lambda instances:save([n for n in store if n["instance"] not in instances]))
            with patch.object(B,"_panel",return_value=p), patch.object(B,"_TICKETS",{}):
                h=Handler()
                peer,key="https://sg.example.org","a"*64
                manage=lambda action,**q:h.do_bridge_manage({},{"action":action,"origin":peer,**q})
                self.assertEqual(manage("save",key=key),(200,{"ok":True,"links":[peer]}))
                self.assertEqual(os.stat(B._path()).st_mode & 0o777,0o600)
                h.headers={"X-Bridge-Product":"singgate","X-Bridge-Origin":peer,"Authorization":"Bearer "+"b"*64}
                self.assertEqual(h.do_bridge_peer("snapshot")[0],403)
                h.headers["Authorization"]="Bearer "+key
                self.assertEqual(h.do_bridge_peer("sync-config")[0],403)
                code,snapshot=h.do_bridge_peer("snapshot")
                self.assertEqual(code,200)
                self.assertEqual([n["name"] for n in snapshot["nodes"]],["local","unsupported"])
                self.assertEqual(snapshot["nodes"][0]["password"],"fixture-local")
                self.assertNotIn("password",snapshot["nodes"][1])
                tok=h.do_bridge_peer("sso")[1]["token"]
                h.path="/bridge/v1/login?token="+tok
                got=h.do_bridge_login()
                self.assertEqual(got[0],"/")
                self.assertEqual(sessions[got[1]]["bridge_peer"],peer)
                self.assertEqual(h.do_bridge_login()[0],"/login")
                self.assertEqual(h.do_bridge_manage(sessions[got[1]],{"action":"remove","origin":peer})[0],400)
                h.path=""
                nodes=[{"name":"peer","kind":"hysteria2","server":"sg.example.org","port":24444,
                        "sni":"sg.example.org","password":"fixture-remote"},
                       {"name":"unsupported","kind":"vless-reality"}]
                with patch.object(B,"call_peer",side_effect=lambda *args: {"token":"d"*64} if args[-1]=="sso" else
                                  {"version":"0.19","nodes":nodes,"members":["https://more.example.org"]}):
                    view=manage("read")[1]
                    self.assertNotIn("fixture-remote",json.dumps(view))
                    self.assertTrue(view["nodes"][0]["compatible"])
                    self.assertFalse(view["nodes"][1]["compatible"])
                    self.assertEqual(view["members"],["https://more.example.org"])
                    self.assertEqual(manage("open")[1]["url"],peer+"/bridge/v1/login?token="+"d"*64)
                    self.assertEqual(manage("import",name="peer")[0],200)
                    self.assertEqual(store[0]["client"]["password"],"fixture-remote")
                    self.assertEqual(manage("import",name="unsupported")[0],400)
                self.assertEqual(manage("remove")[0],200)
                self.assertEqual(store,[])
                self.assertEqual(sessions,{})
