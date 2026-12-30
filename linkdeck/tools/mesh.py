"""Mesh: message people nearby over Bluetooth, with no internet and no account.

This computer becomes a node on the bitchat mesh (https://bitchat.free, an open protocol):
anyone in range running the bitchat app on Android or iPhone can talk to it, and every
device passes messages on for the others. The protocol lives in linkdeck/mesh; this file
is only the web page and its routes.

Nothing is sent or received until the node is switched on from the page. It then stays
on, across restarts too, until it is switched off there.
"""
import threading
import time

from flask import Blueprint, current_app, jsonify, render_template, request

from .. import config
from ..registry import Tool

bp = Blueprint("mesh", __name__)

try:
    from ..mesh import node as mesh_node
    MISSING = ""
except ImportError:                                  # no `cryptography`
    mesh_node = None
    MISSING = "The Python package 'cryptography' is not installed (pip install cryptography, or python3-cryptography)."


def bluetooth(node, log):
    from ..mesh import ble                           # needs PyGObject; only when switched on
    return ble.BleTransport(node, log)


class Service:
    """The one mesh node of this LinkDeck. Kept while the app runs, so messages survive
    switching the radio off and on."""

    def __init__(self, nickname, log):
        self.nickname, self.log = nickname, log
        self.lock = threading.Lock()
        self.node = None
        self.transport = None
        self.make_transport = bluetooth              # tests put a fake here

    @property
    def flag(self):
        return config.data_dir() / "mesh" / "on"

    @property
    def running(self):
        return bool(self.transport and self.transport.running)

    def start(self):
        if MISSING:
            return False, MISSING
        with self.lock:
            if self.running:
                return True, "The mesh is already on."
            if not self.node:
                identity = mesh_node.Identity.load(str(config.data_dir() / "mesh" / "identity.json"))
                self.node = mesh_node.Node(identity, self.nickname)
            try:
                transport = self.make_transport(self.node, self.log)
            except (ImportError, ValueError) as e:
                return False, "Bluetooth needs PyGObject (python3-gi) on this computer: %s" % e
            self.node.transport = transport
            if not transport.start():
                self.node.transport = mesh_node.NullTransport()
                return False, transport.error or "Bluetooth did not start."
            self.transport = transport
            self.flag.parent.mkdir(parents=True, exist_ok=True)
            self.flag.touch()
            self.node.announce()
            return True, "On the mesh as %s. People nearby with bitchat can see this computer now." % self.node.nickname

    def stop(self):
        with self.lock:
            self.flag.unlink(missing_ok=True)
            if not self.running:
                return True, "The mesh is off."
            self.node.leave()
            time.sleep(0.3)                          # let the goodbye go out
            self.transport.stop()
            self.node.transport = mesh_node.NullTransport()
            return True, "Off the mesh. Bluetooth is no longer advertising or scanning for it."

    def state(self, since=0):
        status = self.transport.status() if self.transport else {"running": False, "error": "", "links": 0}
        out = {"ok": True, "running": self.running, "error": status["error"] or MISSING, "links": status["links"],
               "me": None, "peers": [], "messages": [], "seq": 0}
        if self.node:
            out.update(self.node.snapshot(since))
        return out


def service():
    app = current_app._get_current_object()
    if "mesh" not in app.extensions:
        app.extensions["mesh"] = Service(app.config["LINKDECK"]["mesh_nickname"], app.logger.warning)
    return app.extensions["mesh"]


@bp.record_once
def resume(state):
    """Go back on the mesh after a restart, if it was on. A moment later, so that under
    `--debug` only the process that serves pages does it, not the one that watches files."""
    app = state.app

    def later():
        import os
        if app.debug and not os.environ.get("WERKZEUG_RUN_MAIN"):
            return
        with app.app_context():
            ok, text = service().start()
            if not ok:
                app.logger.warning("mesh: not resumed: %s", text)
    if (config.data_dir() / "mesh" / "on").exists() and not app.config.get("TESTING"):
        timer = threading.Timer(2, later)
        timer.daemon = True
        timer.start()


@bp.route("/")
def index():
    return render_template("mesh.html", missing=MISSING)


@bp.route("/api/state")
def state():
    since = request.args.get("since", "0")
    resp = jsonify(service().state(int(since) if since.isdigit() else 0))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/start", methods=["POST"])
def start():
    ok, text = service().start()
    return jsonify(ok=ok, output=text)


@bp.route("/stop", methods=["POST"])
def stop():
    ok, text = service().stop()
    return jsonify(ok=ok, output=text)


@bp.route("/send", methods=["POST"])
def send():
    body = request.get_json(silent=True) or {}
    text, to = str(body.get("text", "")), str(body.get("to", ""))
    svc = service()
    if not svc.running:
        return jsonify(ok=False, output="The mesh is off. Switch it on first.")
    ok, note = svc.node.send_private(to, text) if to else svc.node.send_public(text)
    return jsonify(ok=ok, output=note)


TOOL = Tool("mesh", "Mesh", "📡", "Message people nearby over Bluetooth, no internet needed (bitchat mesh).",
            bp, order=35)
