"""Who may use the app.

Two ways in:
  * the password (kept in ~/.config/linkdeck/password), which sets a session cookie;
  * `tailscale serve`, when LINKDECK_OWNER is set: the proxy adds a
    Tailscale-User-Login header and strips any copy the caller sent. It is only
    trusted on requests that arrive from this machine, which is where the proxy runs.

Every POST must also come from the app's own pages (see same_origin).
"""
import ipaddress
import secrets
from urllib.parse import urlsplit

from flask import (Blueprint, current_app, jsonify, redirect, render_template, request,
                   session, url_for)

from . import config

bp = Blueprint("auth", __name__)
OPEN_ENDPOINTS = {"auth.login", "static"}


def _from_this_machine():
    try:
        return ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


def signed_in():
    if session.get("ok"):
        return True
    owner = current_app.config["LINKDECK"]["owner"]
    return bool(owner) and _from_this_machine() and request.headers.get("Tailscale-User-Login") == owner


def same_origin():
    """Refuse POSTs sent by other web sites (CSRF). Browsers add these headers themselves."""
    site = request.headers.get("Sec-Fetch-Site")
    if site and site not in ("same-origin", "none"):
        return False
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        return False
    return True


def wants_json():
    return request.path.count("/api/") or request.accept_mimetypes.best == "application/json"


@bp.before_app_request
def guard():
    if request.method == "POST" and not same_origin():
        return jsonify(ok=False, output="Request came from another site."), 403
    if request.endpoint in OPEN_ENDPOINTS or signed_in():
        return None
    if request.method == "POST" or wants_json():
        return jsonify(ok=False, output="Sign in first."), 401
    return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))


@bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if secrets.compare_digest(request.form.get("password", "").encode(), config.password().encode()):
            session.permanent = True
            session["ok"] = True
            target = request.form.get("next", "")
            # only ever send people to a path on this site
            if not target.startswith("/") or target.startswith("//") or "\\" in target:
                target = url_for("home")
            return redirect(target)
        error = "Wrong password."
    return render_template("login.html", error=error, next=request.args.get("next", "")), (401 if error else 200)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
