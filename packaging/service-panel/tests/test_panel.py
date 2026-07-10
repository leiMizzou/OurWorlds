import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import panel


class TestRegistry(unittest.TestCase):
    def test_load_registry_returns_categories(self):
        reg = panel.load_registry()
        self.assertGreaterEqual(len(reg["categories"]), 5)

    def test_all_labels_unique_and_allowlisted(self):
        labels = panel.allowed_labels()
        self.assertIn("app.ourworlds.play-tunnel", labels)
        self.assertEqual(len(labels), len(set(labels)))

    def test_unknown_label_rejected(self):
        self.assertFalse(panel.is_allowed("com.evil.injected"))


PRINT_DISABLED_SAMPLE = '''disabled services = {
\t"app.ourworlds.play-web" => disabled
\t"homebrew.mxcl.ollama" => enabled
\t"legacy.example" => true
}
'''
LIST_RUNNING = '{\n\t"PID" = 2996;\n\t"LastExitStatus" = 0;\n}'
LIST_CRASHED = '{\n\t"LastExitStatus" = 256;\n}'


class TestParsers(unittest.TestCase):
    def test_parse_disabled_set(self):
        d = panel.parse_disabled(PRINT_DISABLED_SAMPLE)
        self.assertTrue(d["app.ourworlds.play-web"])
        self.assertFalse(d["homebrew.mxcl.ollama"])
        self.assertTrue(d["legacy.example"])  # 旧版 true/false 格式

    def test_parse_list_running(self):
        st = panel.parse_launchctl_list(0, LIST_RUNNING)
        self.assertEqual(st, {"state": "running", "pid": 2996})

    def test_parse_list_crashed(self):
        st = panel.parse_launchctl_list(0, LIST_CRASHED)
        self.assertEqual(st, {"state": "error", "pid": None})

    def test_parse_list_not_loaded(self):
        st = panel.parse_launchctl_list(113, "")
        self.assertEqual(st, {"state": "stopped", "pid": None})

    def test_port_probe_closed(self):
        self.assertFalse(panel.port_open(1))  # port 1 必然关闭


COMPOSE_PS_TWO_UP_ONE_EXITED = (
    '{"Name":"screening2026-backend-1","State":"running"}\n'
    '{"Name":"screening2026-worker-1","State":"exited"}\n'
    '{"Name":"screening2026-preview-1","State":"running"}\n'
)


class TestDockerParsers(unittest.TestCase):
    def test_parse_compose_ps_counts(self):
        n = panel.parse_compose_ps(COMPOSE_PS_TWO_UP_ONE_EXITED)
        self.assertEqual(n, {"total": 3, "running": 2})

    def test_parse_compose_ps_empty(self):
        self.assertEqual(panel.parse_compose_ps(""), {"total": 0, "running": 0})

    def test_registry_docker_entries(self):
        colima = panel.registry_entry("colima")
        self.assertEqual(colima["kind"], "colima")
        comp = panel.registry_entry("compose:screening2026")
        self.assertEqual(comp["kind"], "compose")
        self.assertTrue(os.path.isdir(comp["dir"]))

    def test_autostart_rejected_for_docker_kinds(self):
        with self.assertRaises(ValueError):
            panel.svc_set_autostart("colima", True)
        with self.assertRaises(ValueError):
            panel.svc_set_autostart("compose:screening2026", False)


class TestActions(unittest.TestCase):
    def test_action_rejects_unknown_label(self):
        with self.assertRaises(ValueError):
            panel.svc_start("com.evil.injected")
        with self.assertRaises(ValueError):
            panel.svc_stop("com.evil.injected")
        with self.assertRaises(ValueError):
            panel.svc_set_autostart("com.evil.injected", True)

    def test_plist_path(self):
        self.assertEqual(
            panel.plist_path("app.ourworlds.play-web"),
            os.path.expanduser("~/Library/LaunchAgents/app.ourworlds.play-web.plist"))

    def test_tail_lines(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("\n".join(str(i) for i in range(100)))
        self.assertEqual(panel.tail_lines(f.name, 3), ["97", "98", "99"])


class TestHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import threading
        cls.srv = panel.make_server(port=0)  # 0 = 随机端口
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def _get(self, path):
        import urllib.request
        return urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10)

    def test_status_endpoint(self):
        data = json.loads(self._get("/api/status").read())
        self.assertIn("categories", data)

    def test_index_served(self):
        self.assertIn(b"service-panel", self._get("/").read())

    def test_action_bad_label_400(self):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/start",
            data=json.dumps({"label": "com.evil.x"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
