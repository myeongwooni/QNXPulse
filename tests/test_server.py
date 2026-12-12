"""HTTP API of the dashboard."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from support import REPO_ROOT

from qnxpulse import server as S


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = S.make_server(REPO_ROOT, host="127.0.0.1", port=0)
        cls.port = cls.server.server_address[1]
        cls.server.RequestHandlerClass.log_message = lambda *args, **kwargs: None
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        url = f"http://127.0.0.1:{self.port}{path}"
        with urllib.request.urlopen(url, timeout=15) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read()

    def get_json(self, path):
        status, content_type, body = self.get(path)
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        return json.loads(body)

    def test_index_serves_the_dashboard(self):
        status, content_type, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", content_type)
        text = body.decode()
        self.assertIn("QNXPulse", text)
        self.assertIn("/static/app.js", text)
        self.assertNotIn("__VERSION__", text)
        self.assertNotIn("__PROJECTS__", text)

    def test_demo_flag_is_injected(self):
        _, _, body = self.get("/?demo=1")
        self.assertIn("window.DEMO = true", body.decode())

    def test_static_assets(self):
        for path, kind in (("/static/style.css", "text/css"), ("/static/app.js", "javascript")):
            status, content_type, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertIn(kind, content_type)
            self.assertGreater(len(body), 1000)

    def test_meta(self):
        payload = self.get_json("/api/meta")
        self.assertTrue(payload["ok"])
        self.assertIn("version", payload)
        self.assertGreater(payload["rules"], 30)
        ids = {item["id"] for item in payload["projects"]}
        self.assertIn(".", ids)
        self.assertIn("examples/sensor-fusion-node", ids)

    def test_scan(self):
        payload = self.get_json("/api/scan?project=examples/sensor-fusion-node")
        report = payload["report"]
        self.assertEqual(report["score"]["total"], 100)
        self.assertEqual(report["project"]["id"], "examples/sensor-fusion-node")

    def test_scan_legacy(self):
        payload = self.get_json("/api/scan?project=examples/legacy-linux-daemon")
        self.assertLess(payload["report"]["score"]["total"], 40)

    def test_scan_unknown_project(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/api/scan?project=../secrets")
        self.assertEqual(caught.exception.code, 404)

    def test_scan_does_not_escape_the_registry(self):
        for attempt in ("/etc", "../../etc", "examples/../../.."):
            with self.assertRaises(urllib.error.HTTPError):
                self.get(f"/api/scan?project={urllib.parse.quote(attempt)}")

    def test_buildfile(self):
        payload = self.get_json(
            "/api/buildfile?project=examples/legacy-linux-daemon&arch=x86_64&profile=qemu-x86_64")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["spec"]["arch"], "x86_64")
        self.assertIn("gcc_ntox86_64", payload["files"]["toolchain"])
        self.assertIn("procnto-smp", payload["files"]["buildfile"])
        self.assertTrue(payload["validation"]["buildfile"]["ok"])

    def test_buildfile_without_policy(self):
        payload = self.get_json(
            "/api/buildfile?project=examples/sensor-fusion-node&secpol=0&instrument=1")
        self.assertNotIn("secpol", payload["files"])
        self.assertIn("procnto-smp-instr", payload["files"]["buildfile"])

    def test_buildfile_bad_arch(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/api/buildfile?project=.&arch=mips")
        self.assertEqual(caught.exception.code, 400)

    def test_validate(self):
        payload = self.get_json("/api/validate?project=examples/sensor-fusion-node")
        self.assertTrue(payload["validation"]["ok"])
        self.assertEqual(payload["validation"]["files"], 3)

    def test_compare(self):
        payload = self.get_json("/api/compare")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["before"]["score"]["total"], 31)
        self.assertEqual(payload["after"]["score"]["total"], 100)
        self.assertEqual(payload["delta"], 69)
        self.assertIn("QPX101", payload["rules_fixed"])

    def test_rules(self):
        payload = self.get_json("/api/rules")
        self.assertTrue(payload["ok"])
        self.assertGreater(len(payload["rules"]), 30)
        self.assertTrue(all("docs" in rule for rule in payload["rules"]))

    def test_codelab(self):
        payload = self.get_json("/api/codelab")
        self.assertIn("# Codelab", payload["markdown"])
        self.assertIn("Step 1", payload["markdown"])

    def test_html_report(self):
        status, content_type, body = self.get("/api/report?project=examples/legacy-linux-daemon")
        self.assertEqual(status, 200)
        self.assertIn("text/html", content_type)
        self.assertIn(b"readiness", body)

    def test_unknown_route(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/api/nope")
        self.assertEqual(caught.exception.code, 404)

    def test_api_is_read_only(self):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/scan", method="POST", data=b"{}")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 405)

    def test_favicon(self):
        status, content_type, body = self.get("/favicon.ico")
        self.assertEqual(status, 200)
        self.assertIn(b"<svg", body)


if __name__ == "__main__":
    unittest.main()
