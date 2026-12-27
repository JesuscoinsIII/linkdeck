"""LinkDeck: one web page for the tools that tie a Linux desktop to an Android phone."""
from datetime import timedelta

from flask import Flask, render_template

from . import auth, config, registry

__version__ = "0.1.0"


def create_app(settings=None):
    app = Flask(__name__)
    cfg = config.load()
    cfg.update(settings or {})
    app.config["LINKDECK"] = cfg
    app.config.update(
        SECRET_KEY=config.session_key(),
        SESSION_COOKIE_NAME="linkdeck",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=2 * 1024 ** 3,
    )

    app.register_blueprint(auth.bp)
    tools = registry.discover()
    for tool in tools:
        app.register_blueprint(tool.blueprint, url_prefix="/" + tool.id)
    app.config["TOOLS"] = tools

    @app.context_processor
    def common():
        return {"tools": tools, "cfg": cfg, "version": __version__}

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.route("/")
    def home():
        return render_template("home.html")

    return app
