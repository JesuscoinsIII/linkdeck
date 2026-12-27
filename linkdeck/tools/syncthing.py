"""Syncthing: which devices have which folders, shown by Observatory for Syncthing.

Observatory (https://github.com/dergigi/syncthing-observatory, MIT, by dergigi) is a separate
read-only dashboard that listens on loopback and answers only to its own address. This tool
passes its pages through LinkDeck, so they are behind LinkDeck's sign-in and reachable from
the phone. Only reads are passed on: nothing can be changed through here.
"""
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from flask import Blueprint, Response, current_app, jsonify, render_template, request

from .. import shell
from ..registry import Tool

bp = Blueprint("syncthing", __name__)

# The only paths Observatory serves. Anything else is refused here.
ASSETS = {"": "text/html", "app.js": "text/javascript", "slices.js": "text/javascript",
          "style.css": "text/css", "observatory.svg": "image/svg+xml"}
API = ("api/snapshot", "api/tree")


def upstream():
    """Observatory's address. Must be on this machine: it has no sign-in of its own."""
    url = urlsplit(current_app.config["LINKDECK"]["observatory_url"])
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1"):
        return None
    return "http://%s" % url.netloc


def fetch(path, timeout=60):
    base = upstream()
    if not base:
        return None, "LINKDECK_OBSERVATORY_URL must be an http address on this computer."
    req = urllib.request.Request(base + "/" + path, headers={"X-Observatory": "1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), None
    except urllib.error.HTTPError as e:
        return None, "Observatory answered %d." % e.code
    except OSError:
        return None, "Observatory is not running on this computer."


@bp.route("/")
def index():
    _body, error = fetch("observatory.svg", timeout=5)
    return render_template("syncthing.html", error=error)


@bp.route("/api/status")
def status():
    state = shell.run(["systemctl", "--user", "is-active", "syncthing"], 10)["output"].splitlines()
    _body, error = fetch("observatory.svg", timeout=5)
    return jsonify(ok=not error, output="Syncthing service: %s\nObservatory: %s"
                   % ((state or ["unknown"])[0], error or "running"))


@bp.route("/view/")
@bp.route("/view/<path:path>")
def view(path=""):
    if path not in ASSETS and path not in API:
        return Response("Not found", 404)
    query = request.query_string.decode()
    body, error = fetch(path + ("?" + query if query and path in API else ""))
    if error:
        return (jsonify(error=error), 502) if path in API else Response(error, 502, mimetype="text/plain")
    if path in API:
        return Response(body, mimetype="application/json", headers={"Cache-Control": "no-store"})
    # Observatory assumes it lives at the top of its own site: make its links relative
    # so they stay under /syncthing/view/.
    if path == "":
        for name in ASSETS:
            if name:
                body = body.replace(b'="/%s"' % name.encode(), b'="%s"' % name.encode())
    elif path.endswith(".js"):
        body = body.replace(b'"/api/', b'"api/')
    resp = Response(body, mimetype=ASSETS[path], headers={"Cache-Control": "no-store"})
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                                               "base-uri 'none'; form-action 'none'")
    return resp


TOOL = Tool("syncthing", "Syncthing", "🔄", "Which devices have a copy of each synced folder, what is stuck, and disk use.",
            bp, order=25, optional=["syncthing"])
