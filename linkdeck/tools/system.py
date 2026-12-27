"""System: a read-only health check of this computer and its links to the phone."""
import os
import shutil
import socket

from flask import Blueprint, current_app, jsonify, render_template

from .. import shell
from ..registry import Tool

bp = Blueprint("system", __name__)

SYSTEM_SERVICES = ["ssh", "tailscaled", "ufw", "NetworkManager", "bluetooth"]
USER_SERVICES = ["syncthing", "linkdeck"]


def _first_line(result):
    return (result["output"].splitlines() or [""])[0]


def overview():
    load = os.getloadavg()
    mem = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0]) * 1024
    disk = shutil.disk_usage("/")
    with open("/proc/uptime") as f:
        up = int(float(f.read().split()[0]))
    return {
        "host": socket.gethostname(),
        "uptime": "%dd %dh %dm" % (up // 86400, up % 86400 // 3600, up % 3600 // 60),
        "load": "%.2f %.2f %.2f" % load,
        "memory_used": mem["MemTotal"] - mem.get("MemAvailable", 0),
        "memory_total": mem["MemTotal"],
        "disk_used": disk.used,
        "disk_total": disk.total,
    }


def services():
    out = []
    for name in SYSTEM_SERVICES:
        out.append({"name": name, "state": _first_line(shell.run(["systemctl", "is-active", name], 10))})
    for name in USER_SERVICES:
        out.append({"name": name + " (user)",
                    "state": _first_line(shell.run(["systemctl", "--user", "is-active", name], 10))})
    return out


def phone_links():
    cfg = current_app.config["LINKDECK"]
    links = []
    if cfg["kde_id"]:
        r = shell.run(["kdeconnect-cli", "--list-available", "--id-only"], 10)
        links.append({"name": "KDE Connect", "ok": cfg["kde_id"] in r["output"],
                      "detail": "reachable" if cfg["kde_id"] in r["output"] else "phone not reachable"})
    else:
        links.append({"name": "KDE Connect", "ok": None, "detail": "LINKDECK_KDE_ID not set"})
    if cfg["phone_ip"]:
        r = shell.run(["tailscale", "ping", "--timeout=4s", "--c=1", cfg["phone_ip"]], 10)
        # a relayed (DERP) answer exits non-zero because no direct path was found, but the phone did answer
        links.append({"name": "Tailscale", "ok": r["ok"] or "pong from" in r["output"],
                      "detail": _first_line(r) or "no answer"})
    else:
        links.append({"name": "Tailscale", "ok": None, "detail": "LINKDECK_PHONE_IP not set"})
    if cfg["bt_mac"]:
        r = shell.run(["bluetoothctl", "info", cfg["bt_mac"]], 10)
        on = "Connected: yes" in r["output"]
        links.append({"name": "Bluetooth", "ok": on, "detail": "connected" if on else "not connected"})
    else:
        links.append({"name": "Bluetooth", "ok": None, "detail": "LINKDECK_BT_MAC not set"})
    return links


REPORTS = {
    "tailscale": (["tailscale", "status"], "Tailscale devices"),
    "network": (["ip", "-br", "address"], "Network addresses"),
    "kdeconnect": (["kdeconnect-cli", "--list-devices"], "KDE Connect devices"),
    "failed": (["systemctl", "--failed", "--no-legend", "--no-pager"], "Failed services"),
    "errors": (["journalctl", "-p", "3", "-b", "--since", "1 hour ago", "-o", "short", "--no-pager", "-q", "-n", "60"],
               "Errors in the last hour"),
    "listening": (["ss", "-ltnH"], "Listening ports"),
}


@bp.route("/")
def index():
    return render_template("system.html", reports=REPORTS)


@bp.route("/api/status")
def status():
    return jsonify(overview=overview(), services=services(), phone=phone_links())


@bp.route("/api/report/<name>")
def report(name):
    if name not in REPORTS:
        return jsonify(ok=False, output="Unknown report"), 404
    result = shell.run(REPORTS[name][0], 20)
    result["output"] = result["output"] or "(nothing to report)"
    return jsonify(result)


TOOL = Tool("system", "System", "🖥️", "Health of this computer, its services and its links to the phone.",
            bp, order=10, optional=["tailscale", "kdeconnect-cli", "bluetoothctl"])
