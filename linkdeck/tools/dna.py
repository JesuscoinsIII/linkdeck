"""DNA: read a raw DNA file (23andMe, AncestryDNA) or a sequence with DNAnalyzer.

DNAnalyzer (https://github.com/VerisimilitudeX/DNAnalyzer, MIT, by Piyush Acharya and
contributors) ships web pages that do all their work in the browser. This tool serves those
pages from a copy on this computer (fetched with `python3 -m linkdeck dna-install`), behind
LinkDeck's sign-in. The file you pick is read by the page on the device you are holding: it is
not uploaded, not even to this computer.

The pages are somebody else's code running inside LinkDeck's site, so every reply carries a
content policy that keeps them in their box: they may only load and fetch things under /dna/,
so no trackers, fonts or scripts from other sites, and no calls to the other tools.
"""
import base64
import hashlib
import re
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, jsonify, render_template, request,
                   send_file, url_for)

from .. import config, shell
from ..registry import Tool

bp = Blueprint("dna", __name__)

# What may be served out of the copy, by file ending. Anything else is refused.
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json",
         ".txt": "text/plain", ".fa": "text/plain", ".md": "text/plain", ".svg": "image/svg+xml",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
         ".ico": "image/x-icon", ".ttf": "font/ttf", ".woff": "font/woff", ".woff2": "font/woff2",
         ".mp4": "video/mp4"}

# The pages worth opening, in the order shown. Each is listed only if the copy has it.
PAGES = (
    ("app/index.html", "My DNA", "Open a raw file from 23andMe or AncestryDNA: ancestry estimate, traits, "
                                 "polygenic scores, notable variants, and a report to save."),
    ("analyzer/analyzer.html", "Sequence tools", "Open a FASTA, FASTQ or plain-text sequence: base counts, GC content, "
                                                 "reading frames, proteins, reverse complement."),
    ("prs/index.html", "Polygenic score", "Score a raw file against one published risk-score table."),
)

# Scripts the pages ask other sites for. dna-install saves a copy next to the pages; when it is
# there (and is exactly the file expected) the page is pointed at it, otherwise it goes without.
VENDOR = {
    "chart.min.js": ("https://cdn.jsdelivr.net/npm/chart.js@3.7.1/dist/chart.min.js",
                     "12b674f4a9199f38e9a9c6a77b8482cb21ec2805ccbc80fdff1c1b97f02ad697"),
}

INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)


def home():
    """Folder holding the DNAnalyzer copy: <home>/web is what gets served."""
    return Path(current_app.config["LINKDECK"]["dnanalyzer_dir"] or config.data_dir() / "dnanalyzer")


def webroot():
    root = (home() / "web").resolve()
    return root if (root / PAGES[0][0]).is_file() else None


def safe_file(root, rel):
    """A servable file inside the copy, or 404. Hidden files, other endings and symlinks out are refused."""
    target = (root / rel).resolve()
    if root not in target.parents or not target.is_file():
        abort(404)
    if target.suffix.lower() not in TYPES or any(p.startswith(".") for p in target.relative_to(root).parts):
        abort(404)
    return target


def vendor_file(name):
    f = home() / "vendor" / name
    try:
        if hashlib.sha256(f.read_bytes()).hexdigest() == VENDOR[name][1]:
            return f
    except OSError:
        pass
    return None


def policy(script_hashes=()):
    """Content-Security-Policy for everything served from the copy."""
    # A source with a path limits the pages to this tool's own addresses. Browsers do not take
    # a path on 'self', so the host is spelled out (not possible for a bare IPv6 address).
    own = "'self'" if "[" in request.host else request.host + url_for("dna.index")
    scripts = " ".join([own] + ["'sha256-%s'" % h for h in script_hashes])
    return ("default-src 'none'; script-src %s; style-src %s 'unsafe-inline'; img-src %s data: blob:; "
            "font-src %s; media-src %s; connect-src %s; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'; object-src 'none'" % (scripts, own, own, own, own, own))


@bp.route("/")
def index():
    root = webroot()
    pages = [p for p in PAGES if root and (root / p[0]).is_file()]
    return render_template("dna.html", installed=bool(root), pages=pages, home=home(),
                           charts=bool(vendor_file("chart.min.js")))


@bp.route("/api/status")
def status():
    if not webroot():
        return jsonify(ok=False, output="DNAnalyzer is not installed in %s." % home())
    rev = shell.run(["git", "-C", str(home()), "log", "-1", "--format=%h from %cs"], 10)
    return jsonify(ok=True, output="DNAnalyzer copy: %s\nIn: %s\nCharts: %s"
                   % (rev["output"] if rev["ok"] else "version unknown", home(),
                      "yes" if vendor_file("chart.min.js") else "no (run dna-install)"))


@bp.route("/vendor/<name>")
def vendor(name):
    f = vendor_file(name) if name in VENDOR else None
    if not f:
        abort(404)
    resp = send_file(f, mimetype="text/javascript", conditional=True, max_age=86400)
    resp.headers["Content-Security-Policy"] = policy()
    return resp


@bp.route("/view/<path:rel>")
def view(rel):
    root = webroot()
    if not root:
        abort(404)
    f = safe_file(root, rel)
    kind = TYPES[f.suffix.lower()]
    if kind != "text/html":
        resp = send_file(f, mimetype=kind, conditional=True, max_age=3600)
        resp.headers["Content-Security-Policy"] = policy()
        return resp
    body = f.read_text(encoding="utf-8", errors="replace")
    for name, (url, _sha) in VENDOR.items():
        if vendor_file(name):
            body = body.replace(url, url_for("dna.vendor", name=name))
    # The pages' own short inline scripts (menu button, footer year) are allowed one by one,
    # by checksum, so nothing else written into a page can run.
    hashes = [base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode()
              for m in INLINE_SCRIPT.finditer(body)]
    return Response(body, mimetype="text/html",
                    headers={"Cache-Control": "no-store", "Content-Security-Policy": policy(hashes)})


TOOL = Tool("dna", "DNA", "🧬", "Read a raw DNA file or a sequence with DNAnalyzer. Runs in the browser; nothing is uploaded.",
            bp, order=55, optional=["git"])
