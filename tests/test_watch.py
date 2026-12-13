import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, HTTPServer

from driftwatch import alert, cli, probe, report, watch
from driftwatch.check import check_target
from driftwatch.scrub import scrub, scrub_text
from driftwatch.store import Store

EX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")


def load(rel):
    with open(os.path.join(EX, rel), encoding="utf-8") as f:
        return json.load(f)


class Feed:
    """A fake fetcher that returns whatever the test sets."""

    def __init__(self, value):
        self.value = value

    def __call__(self, target, base_dir):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.t = {"id": "book", "requires": ["$.slots[].start", "$.slots[].hold_token"]}

    def run_check(self, value, t=None, now=None):
        return check_target(self.store, t or self.t, fetcher=Feed(value), now=now)

    def test_lifecycle(self):
        v1, v2 = load("agentweb/availability_v1.json"), load("agentweb/availability_v2.json")
        self.assertEqual(self.run_check(v1)["verdict"], "new")
        same = dict(v1, party_size=6)
        r = self.run_check(same)
        self.assertEqual((r["status"], r["verdict"]), ("ok", "cosmetic"))
        r = self.run_check(v2)
        self.assertEqual(r["status"], "broken")
        self.assertEqual(r["affecting"], ["$.slots[].start"])
        self.assertEqual(len(self.store.versions("book")), 2)
        # still broken next time: the baseline did not move
        self.assertEqual(self.run_check(v2)["status"], "broken")

    def test_unrelated_breaking_change_is_only_changed(self):
        t = {"id": "b2", "requires": ["$.slots[].hold_token"]}
        self.run_check(load("agentweb/availability_v1.json"), t)
        r = self.run_check(load("agentweb/availability_v2.json"), t)
        self.assertEqual(r["status"], "changed")

    def test_additive_is_auto_accepted(self):
        t = {"id": "lin"}
        self.run_check({"a": 1}, t)
        r = self.run_check({"a": 1, "b": 2}, t)
        self.assertEqual((r["status"], r.get("accepted")), ("ok", True))
        self.assertEqual(self.run_check({"a": 5, "b": 0}, t)["verdict"], "cosmetic")

    def test_failing(self):
        r = self.run_check(probe.ProbeError("HTTP 503, expected 200"))
        self.assertEqual((r["status"], r["error"]), ("failing", "HTTP 503, expected 200"))

    def test_tree_target(self):
        t = {"id": "mail", "kind": "tree", "requires": ["**/AXTextArea#reply-body", "**/AXButton#send"]}
        self.assertEqual(self.run_check(load("opsis/mail_v1.json"), t)["status"], "ok")
        r = self.run_check(load("opsis/mail_v2.json"), t)
        self.assertEqual(r["status"], "broken")
        self.assertEqual(r["missing"], ["**/AXTextArea#reply-body", "**/AXButton#send (disabled or hidden)"])

    def test_tree_text_is_scrubbed_before_storage(self):
        t = {"id": "mail", "kind": "tree"}
        r = self.run_check(load("opsis/mail_v1.json"), t)
        stored = json.dumps(self.store.version("mail", r["fp"]))
        self.assertNotIn("4242", stored)
        self.assertNotIn("jordan@example.com", stored)
        self.assertEqual(r["scrubbed"], {"card": 1, "email": 1})


class ScrubTests(unittest.TestCase):
    def test_patterns(self):
        s = scrub_text("key sk-ant-api03-abcdefghijklmnopqrstu and ghp_" + "a" * 36 +
                       " to ana@example.com, card 4242 4242 4242 4242, not 1234 5678 9012 3456")
        for bad in ("sk-ant", "ghp_", "ana@", "4242"):
            self.assertNotIn(bad, s)
        self.assertIn("1234 5678 9012 3456", s)  # fails the card checksum, left alone

    def test_secret_keys_and_url_params(self):
        out = scrub({"password": "hunter2", "Authorization": "x", "next": "https://a.io/cb?code=abc&state=1",
                     "count": 3, "ok": True})
        self.assertEqual(out["password"], "[SECRET-FIELD]")
        self.assertEqual(out["Authorization"], "[SECRET-FIELD]")
        self.assertEqual(out["next"], "https://a.io/cb?code=[REDACTED]&state=1")
        self.assertEqual((out["count"], out["ok"]), (3, True))

    def test_keeps_dates_and_versions(self):
        self.assertEqual(scrub_text("2026-12-12 v1.2.3 order 1234567"), "2026-12-12 v1.2.3 order 1234567")


class WatchTests(unittest.TestCase):
    def test_interval(self):
        self.assertEqual(watch.interval("15m"), 900)
        self.assertEqual(watch.interval("1.5h"), 5400)
        with self.assertRaises(ValueError):
            watch.interval("soon")

    def test_schedule_and_alerts(self):
        store = Store()
        feed = {"a": Feed({"x": 1}), "b": Feed({"y": "s"})}
        cfg = {"_dir": ".", "targets": [{"id": "a", "every": "10s"}, {"id": "b", "every": "1m"}]}
        clock = [0.0]
        calls = []
        fetch = lambda t, d: calls.append(t["id"]) or feed[t["id"]](t, d)
        alerts = []

        def sleep(s):
            clock[0] += s

        watch.watch(store, cfg, clock=lambda: clock[0], sleep=sleep, loops=8, fetcher=fetch,
                    notify=lambda r, p: alerts.append((r["target"], p, r["status"])))
        self.assertEqual(calls.count("b"), 2)   # t=0 and t=60
        self.assertGreaterEqual(calls.count("a"), 6)
        self.assertEqual(alerts, [])
        feed["a"].value = {"x": "now a string"}
        watch.run_once(store, cfg, {"a"}, fetcher=fetch,
                       notify=lambda r, p: alerts.append((r["target"], p, r["status"])))
        self.assertEqual(alerts, [("a", "ok", "broken")])
        self.assertIn("is broken: $.x type changed", alert.message(store.last_check("a")["detail"], "ok"))

    def test_load_config_rejects_duplicates(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"targets": [{"id": "a"}, {"id": "a"}]}, f)
        try:
            with self.assertRaises(ValueError):
                watch.load_config(f.name)
        finally:
            os.unlink(f.name)


class Handler(BaseHTTPRequestHandler):
    body = b"{}"
    status = 200
    seen = []

    def do_GET(self):
        Handler.seen.append(self.headers.get("Authorization"))
        self.send_response(Handler.status)
        self.end_headers()
        self.wfile.write(Handler.body)

    def do_POST(self):
        Handler.seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_probe_http_and_env_header(self):
        Handler.body, Handler.status, Handler.seen = b'{"ok": true}', 200, []
        os.environ["DW_TEST_TOKEN"] = "Bearer abc"
        self.assertEqual(probe.fetch({"url": self.url, "headers": {"Authorization": "env:DW_TEST_TOKEN"}}),
                         {"ok": True})
        self.assertEqual(Handler.seen, ["Bearer abc"])
        Handler.status = 503
        with self.assertRaises(probe.ProbeError):
            probe.fetch({"url": self.url})
        with self.assertRaises(probe.ProbeError):
            probe.fetch({"url": self.url, "headers": {"X": "env:DW_NOT_SET_ANYWHERE"}})

    def test_webhook(self):
        Handler.seen = []
        res = {"target": "t", "status": "failing", "error": "HTTP 500", "changes": []}
        self.assertEqual(alert.post(self.url, res, "ok"), 204)
        self.assertEqual(Handler.seen[0]["text"], "t is failing: HTTP 500")


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue()

    def test_diff_exit_codes(self):
        v1, v2 = os.path.join(EX, "agentweb/availability_v1.json"), os.path.join(EX, "agentweb/availability_v2.json")
        self.assertEqual(self.run_cli("diff", v1, v2, "--requires", "$.slots[].start")[0], 1)
        code, out = self.run_cli("diff", v1, v2, "--requires", "$.party_size")
        self.assertEqual(code, 0)
        self.assertIn("safe for this reader", out)
        code, out = self.run_cli("diff", v1, v2, "--format", "json")
        self.assertEqual(json.loads(out)["verdict"], "breaking")

    def test_check_status_accept(self):
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "live.json")
            cfg = os.path.join(d, "cfg.json")
            with open(cfg, "w") as f:
                json.dump({"targets": [{"id": "live", "file": "live.json", "requires": ["$.a"]}]}, f)
            for value, want in (({"a": 1}, 0), ({"a": "x"}, 1)):
                with open(data, "w") as f:
                    json.dump(value, f)
                self.assertEqual(self.run_cli("check", cfg)[0], want)
            code, out = self.run_cli("status", cfg)
            self.assertIn("broken", out)
            self.assertEqual(self.run_cli("accept", cfg, "live")[0], 0)
            self.assertEqual(self.run_cli("check", cfg)[0], 0)
            html_path = os.path.join(d, "s.html")
            self.run_cli("status", cfg, "--html", html_path)
            with open(html_path) as f:
                self.assertIn("<table>", f.read())
            store = Store(os.path.join(d, "drift.db"))
            self.assertEqual([r["status"] for r in report.rows(store)], ["ok"])
            store.close()
