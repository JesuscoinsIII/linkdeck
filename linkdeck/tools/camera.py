"""Camera: photos and recordings from the computer's webcam and screen and the phone's cameras and screen."""
from flask import Blueprint, jsonify, render_template

from .. import shell
from ..registry import Tool

bp = Blueprint("camera", __name__)

SOURCES = {
    "laptop": ("Computer webcam", True),
    "phone-back": ("Phone back camera", True),
    "phone-front": ("Phone front camera", True),
    "laptop-screen": ("Computer screen", False),
    "phone-screen": ("Phone screen", False),
}


@bp.route("/")
def index():
    return render_template("camera.html", sources=SOURCES)


@bp.route("/photo/<source>", methods=["POST"])
def photo(source):
    if source not in SOURCES or not SOURCES[source][1]:
        return jsonify(ok=False, output="Unknown camera"), 404
    return jsonify(shell.script("cam", "photo", source, timeout=120))


@bp.route("/record/<source>", methods=["POST"])
def record(source):
    if source not in SOURCES:
        return jsonify(ok=False, output="Unknown source"), 404
    return jsonify(shell.script("cam", "record", source, timeout=120))


@bp.route("/stop", methods=["POST"])
def stop():
    return jsonify(shell.script("cam", "stop", timeout=60))


@bp.route("/api/status")
def status():
    return jsonify(shell.script("cam", "status", timeout=20))


TOOL = Tool("camera", "Camera", "📷", "Take photos and record video from the webcam, the phone's cameras and either screen.",
            bp, order=40, needs=["ffmpeg"], optional=["scrcpy", "adb"])
