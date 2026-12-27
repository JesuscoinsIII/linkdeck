"""Studio: capture photos, video and audio in the browser, and a tagged media library."""
import json
import sqlite3
from datetime import datetime

from flask import Blueprint, abort, current_app, jsonify, render_template, request, send_file
from werkzeug.utils import secure_filename

from .. import config
from ..registry import Tool
from .files import safe_inline

bp = Blueprint("studio", __name__)
KINDS = {"photo": "Photos", "video": "Videos", "audio": "Audio"}
LIBRARY_LIMIT = 200


def folder(kind):
    if kind not in KINDS:
        abort(404)
    d = (current_app.config["LINKDECK"].path("shared") / KINDS[kind]).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def media_file(kind, name):
    d = folder(kind)
    target = (d / name).resolve()
    if target.parent != d or not target.is_file():
        abort(404)
    return target


def db():
    path = current_app.config["LINKDECK"].get("tag_db") or config.data_dir() / "media_tags.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE IF NOT EXISTS media_tags (
        kind TEXT NOT NULL, filename TEXT NOT NULL,
        tags TEXT NOT NULL DEFAULT '[]', description TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (kind, filename))""")
    return conn


@bp.route("/")
def index():
    return render_template("studio.html")


@bp.route("/view/<kind>/<path:name>")
def view(kind, name):
    f = media_file(kind, name)
    download = request.args.get("download") == "1" or not safe_inline(f.name)
    return send_file(f, as_attachment=download, conditional=True)


@bp.route("/api/upload", methods=["POST"])
def upload():
    kind = request.form.get("kind", "")
    f = request.files.get("file")
    name = secure_filename(f.filename or "") if f else ""
    if kind not in KINDS or not name:
        return jsonify(ok=False, output="Invalid capture"), 400
    dest = folder(kind) / name
    if dest.exists():
        return jsonify(ok=False, output="File already exists"), 409
    f.save(dest)
    return jsonify(ok=True, file=name, output="Saved %s/%s" % (KINDS[kind], name))


@bp.route("/api/media")
def media():
    with db() as conn:
        meta = {(k, n): (json.loads(t), d) for k, n, t, d in
                conn.execute("SELECT kind, filename, tags, description FROM media_tags")}
    result = {}
    for kind in KINDS:
        files = [p for p in folder(kind).iterdir() if p.is_file()]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        result[kind] = []
        for p in files[:LIBRARY_LIMIT]:
            st = p.stat()
            tags, description = meta.get((kind, p.name), ([], ""))
            result[kind].append({
                "name": p.name, "size": st.st_size,
                "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                "tags": tags, "description": description,
            })
    return jsonify(ok=True, media=result)


@bp.route("/api/tags", methods=["POST"])
def save_tags():
    data = request.get_json(silent=True) or {}
    kind, name = data.get("kind", ""), data.get("name", "")
    tags, description = data.get("tags", []), data.get("description", "")
    if kind not in KINDS or not isinstance(name, str) or not isinstance(tags, list) or not isinstance(description, str):
        return jsonify(ok=False, output="Invalid request"), 400
    media_file(kind, name)
    clean = []
    for tag in tags[:20]:
        tag = tag.strip()[:30] if isinstance(tag, str) else ""
        if tag and tag.lower() not in (t.lower() for t in clean):
            clean.append(tag)
    description = description.strip()[:1000]
    with db() as conn:
        conn.execute("""INSERT INTO media_tags (kind, filename, tags, description) VALUES (?, ?, ?, ?)
                        ON CONFLICT(kind, filename) DO UPDATE SET tags=excluded.tags, description=excluded.description""",
                     (kind, name, json.dumps(clean), description))
    return jsonify(ok=True, tags=clean, description=description, output="Saved.")


TOOL = Tool("studio", "Studio", "🎬", "Capture photos, video and audio from this device's browser; tag and search the library.",
            bp, order=30)
