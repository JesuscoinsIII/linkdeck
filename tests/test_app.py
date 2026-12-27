"""Run with:  python -m unittest discover -s tests -v

The tests use a throwaway home, so they never touch real settings, files or the phone.
"""
import io
import os
import tempfile
import unittest
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["XDG_CONFIG_HOME"] = _tmp.name + "/config"
os.environ["XDG_DATA_HOME"] = _tmp.name + "/data"
os.environ["LINKDECK_PASSWORD"] = "test-password"
for key in list(os.environ):
    if key.startswith("LINKDECK_") and key != "LINKDECK_PASSWORD":
        del os.environ[key]

from linkdeck import config, create_app  # noqa: E402


class Base(unittest.TestCase):
    signed_in = True

    def setUp(self):
        self.shared = Path(tempfile.mkdtemp(dir=_tmp.name))
        self.app = create_app({"shared": str(self.shared), "kde_id": "", "phone_ip": "", "bt_mac": "", "owner": ""})
        self.c = self.app.test_client()
        if self.signed_in:
            r = self.c.post("/login", data={"password": "test-password"})
            self.assertEqual(r.status_code, 302)


class Auth(Base):
    signed_in = False

    def test_pages_need_login(self):
        r = self.c.get("/files/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_api_and_posts_get_401(self):
        self.assertEqual(self.c.get("/system/api/status").status_code, 401)
        self.assertEqual(self.c.post("/camera/stop").status_code, 401)

    def test_wrong_password(self):
        self.assertEqual(self.c.post("/login", data={"password": "nope"}).status_code, 401)
        self.assertEqual(self.c.get("/").status_code, 302)

    def test_login_never_redirects_off_site(self):
        r = self.c.post("/login", data={"password": "test-password", "next": "//evil.example/"})
        self.assertEqual(r.headers["Location"], "/")

    def test_cross_site_post_refused(self):
        self.c.post("/login", data={"password": "test-password"})
        r = self.c.post("/camera/stop", headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = self.c.post("/camera/stop", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)

    def test_tailscale_owner_header(self):
        self.app.config["LINKDECK"]["owner"] = "me@example.com"
        ok = self.c.get("/", headers={"Tailscale-User-Login": "me@example.com"})
        self.assertEqual(ok.status_code, 200)
        other = self.c.get("/", headers={"Tailscale-User-Login": "you@example.com"})
        self.assertEqual(other.status_code, 302)
        # the header only counts when the request comes from this machine (the tailscale proxy)
        far = self.c.get("/", headers={"Tailscale-User-Login": "me@example.com"},
                         environ_overrides={"REMOTE_ADDR": "192.0.2.7"})
        self.assertEqual(far.status_code, 302)


class Pages(Base):
    def test_every_tool_page_loads(self):
        self.assertGreaterEqual(len(self.app.config["TOOLS"]), 6)
        self.assertEqual(self.c.get("/").status_code, 200)
        for tool in self.app.config["TOOLS"]:
            with self.subTest(tool=tool.id):
                self.assertEqual(self.c.get("/%s/" % tool.id).status_code, 200)

    def test_system_status(self):
        j = self.c.get("/system/api/status").get_json()
        self.assertIn("host", j["overview"])
        self.assertEqual(len(j["phone"]), 3)

    def test_unknown_actions(self):
        self.assertEqual(self.c.post("/phone/run/rm-rf").status_code, 404)
        self.assertEqual(self.c.post("/camera/photo/laptop-screen").status_code, 404)
        self.assertEqual(self.c.get("/system/api/report/nope").status_code, 404)

    def test_phone_actions_explain_missing_settings(self):
        r = self.c.post("/phone/ring").get_json()
        self.assertFalse(r["ok"])
        self.assertIn("LINKDECK_KDE_ID", r["output"])


class Files(Base):
    def test_browse_search_download(self):
        (self.shared / "Docs").mkdir()
        (self.shared / "Docs" / "notes.txt").write_text("hello")
        self.assertIn(b"Docs", self.c.get("/files/").data)
        self.assertIn(b"notes.txt", self.c.get("/files/browse/Docs").data)
        self.assertIn(b"Docs/notes.txt", self.c.get("/files/?q=NOTES").data)
        r = self.c.get("/files/get/Docs/notes.txt")
        self.assertEqual(r.data, b"hello")
        self.assertIn("attachment", r.headers["Content-Disposition"])

    def test_cannot_leave_shared_folder(self):
        secret = Path(_tmp.name) / "secret.txt"
        secret.write_text("x")
        for path in ("/files/get/../secret.txt", "/files/get/%2e%2e/secret.txt", "/files/browse/..%2f"):
            with self.subTest(path=path):
                self.assertEqual(self.c.get(path).status_code, 404)
        (self.shared / "link").symlink_to(secret)
        self.assertEqual(self.c.get("/files/get/link").status_code, 404)

    def test_html_is_downloaded_not_shown(self):
        (self.shared / "page.html").write_text("<script>alert(1)</script>")
        r = self.c.get("/files/get/page.html?view=1")
        self.assertIn("attachment", r.headers["Content-Disposition"])

    def test_upload_never_overwrites(self):
        send = lambda body: self.c.post("/files/upload", headers={"Accept": "application/json"},  # noqa: E731
                                        data={"rel": "", "file": (io.BytesIO(body), "../a b.txt")})
        self.assertEqual(send(b"one").get_json()["saved"], ["a_b.txt"])
        self.assertEqual(send(b"two").get_json()["skipped"], ["a_b.txt"])
        self.assertEqual((self.shared / "a_b.txt").read_bytes(), b"one")


class Studio(Base):
    def test_upload_tag_and_list(self):
        r = self.c.post("/studio/api/upload", data={"kind": "photo", "file": (io.BytesIO(b"jpg"), "shot.jpg")})
        self.assertTrue(r.get_json()["ok"])
        self.assertTrue((self.shared / "Photos" / "shot.jpg").is_file())
        r = self.c.post("/studio/api/tags", json={"kind": "photo", "name": "shot.jpg",
                                                  "tags": ["Roof", "roof", " site "], "description": " north side "})
        self.assertEqual(r.get_json()["tags"], ["Roof", "site"])
        photo = self.c.get("/studio/api/media").get_json()["media"]["photo"][0]
        self.assertEqual((photo["name"], photo["tags"], photo["description"]), ("shot.jpg", ["Roof", "site"], "north side"))
        self.assertEqual(self.c.get("/studio/view/photo/shot.jpg").data, b"jpg")

    def test_bad_requests(self):
        self.assertEqual(self.c.post("/studio/api/upload", data={"kind": "exe", "file": (io.BytesIO(b"x"), "a")}).status_code, 400)
        self.assertEqual(self.c.post("/studio/api/tags", json={"kind": "photo", "name": "../x", "tags": []}).status_code, 404)
        self.assertEqual(self.c.get("/studio/view/photo/..%2f..%2fsecret.txt").status_code, 404)


class Syncthing(Base):
    def test_only_known_paths_and_only_this_machine(self):
        self.assertEqual(self.c.get("/syncthing/view/api/device-type").status_code, 404)
        self.assertEqual(self.c.get("/syncthing/view/../../etc/passwd").status_code, 404)
        self.assertEqual(self.c.post("/syncthing/view/api/snapshot").status_code, 405)
        self.app.config["LINKDECK"]["observatory_url"] = "http://example.com"
        self.assertEqual(self.c.get("/syncthing/view/").status_code, 502)

    def test_says_when_observatory_is_not_running(self):
        self.app.config["LINKDECK"]["observatory_url"] = "http://127.0.0.1:9"
        self.assertIn(b"not running", self.c.get("/syncthing/").data)
        self.assertEqual(self.c.get("/syncthing/view/api/snapshot").status_code, 502)


class Settings(unittest.TestCase):
    def test_parse_env(self):
        got = config.parse_env('# note\nLINKDECK_PORT=9000\nexport LINKDECK_PHONE_NAME="My Phone"\nLINKDECK_KDE_ID=abc # id\n')
        self.assertEqual(got, {"LINKDECK_PORT": "9000", "LINKDECK_PHONE_NAME": "My Phone", "LINKDECK_KDE_ID": "abc"})


if __name__ == "__main__":
    unittest.main()
