"""Files: browse, search, upload and download the shared folder, and push files to the phone."""
import mimetypes
import os
from pathlib import Path

from flask import (Blueprint, abort, current_app, jsonify, redirect, render_template, request,
                   send_file, url_for)
from werkzeug.utils import secure_filename

from .. import shell
from ..registry import Tool

bp = Blueprint("files", __name__)
HIDDEN = {".stfolder", ".stversions", ".git"}
SEARCH_LIMIT = 500
# Shown in the browser tab; everything else is downloaded, so an uploaded .html cannot run here.
INLINE = ("image/", "video/", "audio/", "text/plain", "application/pdf")


def root():
    r = current_app.config["LINKDECK"].path("shared").resolve()
    r.mkdir(parents=True, exist_ok=True)
    return r


def safe_path(rel):
    """Resolve a path inside the shared folder, or 404. Symlinks pointing outside are refused."""
    base = root()
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        abort(404)
    if any(part in HIDDEN for part in target.relative_to(base).parts):
        abort(404)
    return target


def safe_inline(name):
    """True for file types that cannot run script in this site when opened in a tab."""
    kind = mimetypes.guess_type(name)[0] or ""
    return kind.startswith(INLINE) and "svg" not in kind


def entry(p, base):
    st = p.stat()
    return {"name": p.name, "rel": p.relative_to(base).as_posix(), "dir": p.is_dir(),
            "size": st.st_size, "mtime": st.st_mtime}


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024


@bp.app_template_filter("human")
def human_filter(n):
    return human(n)


@bp.route("/")
@bp.route("/browse/<path:rel>")
def index(rel=""):
    base, here = root(), safe_path(rel)
    if not here.is_dir():
        abort(404)
    q = request.args.get("q", "").strip()
    items, truncated = [], False
    if q:
        needle = q.lower()
        for dirpath, dirnames, filenames in os.walk(here):
            dirnames[:] = [d for d in dirnames if d not in HIDDEN]
            for name in filenames:
                if needle in name.lower():
                    items.append(entry(Path(dirpath) / name, base))
                    if len(items) >= SEARCH_LIMIT:
                        truncated = True
                        break
            if truncated:
                break
        items.sort(key=lambda e: e["rel"].lower())
    else:
        for p in here.iterdir():
            if p.name in HIDDEN or not (p.is_dir() or p.is_file()):
                continue
            items.append(entry(p, base))
        items.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    rel = here.relative_to(base).as_posix() if here != base else ""
    crumbs, walk = [], ""
    for part in [p for p in rel.split("/") if p]:
        walk = (walk + "/" + part).lstrip("/")
        crumbs.append((part, walk))
    return render_template("files.html", items=items, rel=rel, crumbs=crumbs, q=q, truncated=truncated,
                           can_send=bool(current_app.config["LINKDECK"]["kde_id"]))


@bp.route("/get/<path:rel>")
def get(rel):
    p = safe_path(rel)
    if not p.is_file():
        abort(404)
    inline = request.args.get("view") == "1" and safe_inline(p.name)
    return send_file(p, as_attachment=not inline, conditional=True)


@bp.route("/upload", methods=["POST"])
def upload():
    here = safe_path(request.form.get("rel", ""))
    if not here.is_dir():
        abort(404)
    saved, skipped = [], []
    for f in request.files.getlist("file"):
        name = secure_filename(f.filename or "")
        if not name:
            continue
        dest = here / name
        if dest.exists():                       # never overwrite: the folder may be synced elsewhere
            skipped.append(name)
            continue
        f.save(dest)
        saved.append(name)
    if request.accept_mimetypes.best == "application/json":
        return jsonify(ok=bool(saved) or not skipped, saved=saved, skipped=skipped,
                       output="Saved %d file(s)%s" % (len(saved), (", skipped existing: " + ", ".join(skipped)) if skipped else ""))
    return redirect(url_for("files.index", rel=request.form.get("rel", "")) if request.form.get("rel")
                    else url_for("files.index"))


@bp.route("/send/<path:rel>", methods=["POST"])
def send(rel):
    p = safe_path(rel)
    kde_id = current_app.config["LINKDECK"]["kde_id"]
    if not p.is_file():
        abort(404)
    if not kde_id:
        return jsonify(ok=False, output="Set LINKDECK_KDE_ID to send files to the phone."), 400
    result = shell.run(["kdeconnect-cli", "-d", kde_id, "--share", str(p)], 30)
    if result["ok"]:
        result["output"] = "Sent %s to the phone." % p.name
    return jsonify(result), (200 if result["ok"] else 502)


TOOL = Tool("files", "Files", "📁", "Browse, search, upload and download the shared folder; push files to the phone.",
            bp, order=20, optional=["kdeconnect-cli"])
