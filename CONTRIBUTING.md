# Contributing to LinkDeck

Thanks for helping. The aim is a project a newcomer can read in one sitting: plain Flask,
server-rendered pages, a little vanilla JavaScript, no build step.

## Set up

```bash
git clone https://github.com/JesuscoinsIII/linkdeck.git && cd linkdeck
pip install -e .
python3 -m linkdeck --debug          # reloads when you change code
python3 -m unittest discover -s tests -v
```

You do not need a phone to work on most things: without phone settings the pages still load
and the buttons explain what is missing.

## Layout

```
linkdeck/
  __init__.py     create_app(): wires everything together
  config.py       settings (~/.config/linkdeck/linkdeck.env)
  auth.py         password / Tailscale login, cross-site POST check
  registry.py     Tool class and auto-discovery
  shell.py        run(cmd) and script(name, *args)
  tools/          one module per tool  <- most contributions go here
  mesh/           the bitchat Bluetooth mesh node behind the Mesh tool (protocol, encryption, BlueZ)
  genekeys/       the Gene Keys calculator behind that tool (key tables, profile from a birth time, matching)
  vendor/         other people's code, unchanged (Astronomy Engine, MIT)
  templates/      one page per tool, all extend base.html
  static/         app.css, app.js (shared button behaviour)
  scripts/        bash/python helpers that do the device work; usable on their own
tests/            unittest, runs without any hardware
```

## Adding a tool

1. Create `linkdeck/tools/battery.py`:

```python
from flask import Blueprint, current_app, jsonify, render_template

from .. import shell
from ..registry import Tool

bp = Blueprint("battery", __name__)


@bp.route("/")
def index():                        # every tool needs an `index` route
    return render_template("battery.html")


@bp.route("/api/level")
def level():
    kde_id = current_app.config["LINKDECK"]["kde_id"]
    return jsonify(shell.run(["kdeconnect-cli", "-d", kde_id, "--battery"], timeout=10))


TOOL = Tool("battery", "Battery", "🔋", "Phone battery level.", bp,
            order=70, needs=["kdeconnect-cli"])
```

2. Create `linkdeck/templates/battery.html`:

```html
{% extends "base.html" %}
{% block main %}
<h1>Battery</h1>
<button data-get="{{ url_for('battery.level') }}" data-out="out">Check</button>
<pre id="out" class="out" hidden></pre>
{% endblock %}
```

That is all: the tool is discovered, gets a menu entry and a card on the home page.
Buttons with `data-post` / `data-get` call your route and show the reply's `output`
(see the top of `static/app.js`).

3. Add a test in `tests/` for anything that takes input.

## Rules of the road

- **No personal details in the repo.** Device ids, addresses, host names and paths come from
  settings (`current_app.config["LINKDECK"]`, or `LINKDECK_*` in scripts). Add new settings to
  `DEFAULTS` in `config.py` and to `linkdeck.env.example`.
- **Routes return JSON `{ok, output}`** for actions; `output` is a sentence a person can read on a phone.
- **Never build shell strings from input.** Use `shell.run([...])` with a list, and map
  user-chosen actions through a fixed table (see `tools/phone.py`).
- **Changing state is a POST.** GET routes only read.
- **File paths from the browser** go through a check like `files.safe_path`.
- **Do not delete or overwrite the user's files** without an explicit, visible confirmation.
  The shared folder is often synced to other devices, where a deletion spreads.
- **No sudo.** If something needs root, show the command for the person to run.
- **Degrade politely.** If a program or setting is missing, say which one.
- Keep dependencies at Flask + the standard library unless there is a strong reason; make
  heavier ones optional.
- Pages must work on a phone screen first.

## Pull requests

- One change per PR, with what you tested and on what (distro, desktop, phone / Android version).
- Run the tests and `bash -n` on any script you touched.
- New to the project? Look for issues labelled `good first issue`, or pick something from
  [ROADMAP.md](ROADMAP.md).
