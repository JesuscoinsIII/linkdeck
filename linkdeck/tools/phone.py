"""Phone: audio, microphone, screen mirroring, remote desktop and KDE Connect actions."""
from flask import Blueprint, current_app, jsonify, render_template, request

from .. import shell
from ..registry import Tool

bp = Blueprint("phone", __name__)

# action -> (script, arguments, seconds to wait, button label). Grouped for the page.
GROUPS = [
    ("Phone sound on the computer (Bluetooth)", [
        ("audio-on", "phone-audio", ["on"], 100, "Sound on"),
        ("audio-off", "phone-audio", ["off"], 40, "Sound off"),
        ("audio-status", "phone-audio", ["status"], 20, "Status"),
        ("audio-repair", "phone-audio", ["repair"], 400, "Re-pair (5 min window)"),
    ]),
    ("Computer sound on the phone", [
        ("pc-audio-on", "pc-audio", ["on"], 30, "Sound to phone"),
        ("pc-audio-off", "pc-audio", ["off"], 30, "Sound back to computer (off)"),
        ("pc-audio-status", "pc-audio", ["status"], 15, "Status"),
    ]),
    ("Two-way talk", [
        ("talk", "phone-audio", ["talk"], 200, "Talk on"),
        ("talk-off", "phone-audio", ["talk-off"], 30, "Talk off"),
    ]),
    ("Phone microphone and screen (wireless debugging)", [
        ("mic", "phone-audio", ["mic"], 120, "Listen to phone mic"),
        ("mic-off", "phone-audio", ["mic-off"], 20, "Mic off"),
        ("screen", "phone-audio", ["screen"], 120, "Show phone screen on computer"),
        ("screen-off", "phone-audio", ["screen-off"], 20, "Screen off"),
    ]),
    ("Computer screen on the phone (RDP)", [
        ("desktop-show", "phone-audio", ["desktop-show"], 60, "Open on phone"),
        ("desktop-on", "phone-audio", ["desktop-on"], 30, "Remote desktop on"),
        ("desktop-off", "phone-audio", ["desktop-off"], 30, "Remote desktop off"),
    ]),
]
ACTIONS = {a[0]: a for _title, actions in GROUPS for a in actions}


def kde(*args):
    kde_id = current_app.config["LINKDECK"]["kde_id"]
    if not kde_id:
        return {"ok": False, "code": 2, "output": "Set LINKDECK_KDE_ID first (kdeconnect-cli --list-devices)."}
    return shell.run(["kdeconnect-cli", "-d", kde_id, *args], 30)


@bp.route("/")
def index():
    return render_template("phone.html", groups=GROUPS)


@bp.route("/run/<action>", methods=["POST"])
def run(action):
    if action not in ACTIONS:
        return jsonify(ok=False, output="Unknown action"), 404
    _id, script, args, timeout, _label = ACTIONS[action]
    return jsonify(shell.script(script, *args, timeout=timeout))


@bp.route("/ring", methods=["POST"])
def ring():
    result = kde("--ring")
    if result["ok"]:
        result["output"] = "Ringing the phone."
    return jsonify(result)


@bp.route("/message", methods=["POST"])
def message():
    text = (request.get_json(silent=True) or {}).get("text", "").strip()[:500]
    if not text:
        return jsonify(ok=False, output="Nothing to send."), 400
    result = kde("--ping-msg", text)
    if result["ok"]:
        result["output"] = "Sent as a notification."
    return jsonify(result)


@bp.route("/share", methods=["POST"])
def share():
    url = (request.get_json(silent=True) or {}).get("text", "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify(ok=False, output="Enter a link starting with http:// or https://"), 400
    result = kde("--share", url)
    if result["ok"]:
        result["output"] = "Link opened on the phone."
    return jsonify(result)


@bp.route("/clipboard", methods=["POST"])
def clipboard():
    result = kde("--send-clipboard")
    if result["ok"]:
        result["output"] = "Computer clipboard sent to the phone."
    return jsonify(result)


TOOL = Tool("phone", "Phone", "📱", "Phone audio, microphone and screen on the computer; ring it, message it, send it links.",
            bp, order=50, optional=["kdeconnect-cli", "bluetoothctl", "pactl", "scrcpy", "adb"])
