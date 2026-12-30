"""The DNA tool: serving a local copy of DNAnalyzer's web pages, boxed in by a content policy."""
import base64
import hashlib
import tempfile
from pathlib import Path

from test_app import Base, _tmp

from linkdeck.tools import dna

PAGE = ('<html><script src="https://cdn.jsdelivr.net/npm/chart.js@3.7.1/dist/chart.min.js"></script>'
        "<script>var year = 1;</script><script src=\"app.js\"></script></html>")


class Dna(Base):
    def setUp(self):
        super().setUp()
        self.home = Path(tempfile.mkdtemp(dir=_tmp.name))
        self.app.config["LINKDECK"]["dnanalyzer_dir"] = str(self.home)

    def install(self):
        web = self.home / "web"
        (web / "app").mkdir(parents=True)
        (web / "app" / "index.html").write_text(PAGE)
        (web / "app" / "app.js").write_text("var a = 1;")
        (web / "app" / "sample.fa").write_text(">x\nACGT\n")
        return web

    def test_not_installed(self):
        r = self.c.get("/dna/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"dna-install", r.data)
        self.assertEqual(self.c.get("/dna/view/app/index.html").status_code, 404)
        self.assertFalse(self.c.get("/dna/api/status").get_json()["ok"])

    def test_pages_are_listed_and_served(self):
        self.install()
        r = self.c.get("/dna/")
        self.assertIn(b"/dna/view/app/index.html", r.data)
        self.assertNotIn(b"analyzer.html", r.data)          # not in this copy, so not offered
        r = self.c.get("/dna/view/app/app.js")
        self.assertEqual(r.data, b"var a = 1;")
        self.assertTrue(r.headers["Content-Type"].startswith("text/javascript"))
        self.assertEqual(self.c.get("/dna/view/app/sample.fa").mimetype, "text/plain")

    def test_policy_keeps_pages_in_their_box(self):
        self.install()
        for path in ("/dna/view/app/index.html", "/dna/view/app/app.js"):
            csp = self.c.get(path).headers["Content-Security-Policy"]
            self.assertIn("default-src 'none'", csp)
            self.assertIn("connect-src localhost/dna/;", csp)
            self.assertIn("form-action 'none'", csp)
            self.assertNotIn("http", csp)
            self.assertNotIn("'unsafe-inline'", csp.split("script-src")[1].split(";")[0])
        # the page's own inline script is allowed by checksum
        digest = base64.b64encode(hashlib.sha256(b"var year = 1;").digest()).decode()
        self.assertIn("'sha256-%s'" % digest, self.c.get("/dna/view/app/index.html").headers["Content-Security-Policy"])

    def test_only_web_files_are_served(self):
        web = self.install()
        (self.home / "secret.txt").write_text("x")
        (web / ".htaccess").write_text("x")
        (web / "run.sh").write_text("x")
        (web / ".git").mkdir()
        (web / ".git" / "config.txt").write_text("x")
        (web / "link.txt").symlink_to(self.home / "secret.txt")
        for path in ("../secret.txt", "%2e%2e/secret.txt", ".htaccess", "run.sh", ".git/config.txt", "link.txt",
                     "app", "missing.html"):
            with self.subTest(path=path):
                self.assertEqual(self.c.get("/dna/view/" + path).status_code, 404)

    def test_chart_script_is_local_or_left_out(self):
        self.install()
        self.assertIn(b"cdn.jsdelivr.net", self.c.get("/dna/view/app/index.html").data)   # blocked by the policy
        self.assertEqual(self.c.get("/dna/vendor/chart.min.js").status_code, 404)
        (self.home / "vendor").mkdir()
        (self.home / "vendor" / "chart.min.js").write_text("not the real file")
        self.assertEqual(self.c.get("/dna/vendor/chart.min.js").status_code, 404)        # wrong checksum
        dna.VENDOR["chart.min.js"] = (dna.VENDOR["chart.min.js"][0], hashlib.sha256(b"not the real file").hexdigest())
        self.addCleanup(dna.VENDOR.__setitem__, "chart.min.js", dna.VENDOR["chart.min.js"])
        body = self.c.get("/dna/view/app/index.html").data
        self.assertNotIn(b"cdn.jsdelivr.net", body)
        self.assertIn(b'src="/dna/vendor/chart.min.js"', body)
        self.assertEqual(self.c.get("/dna/vendor/chart.min.js").data, b"not the real file")
        self.assertEqual(self.c.get("/dna/vendor/other.js").status_code, 404)


class DnaSignedOut(Base):
    signed_in = False

    def test_needs_login(self):
        self.assertEqual(self.c.get("/dna/view/app/index.html").status_code, 302)
        self.assertEqual(self.c.get("/dna/api/status").status_code, 401)
