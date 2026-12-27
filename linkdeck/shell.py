"""Running commands and the bundled helper scripts."""
import os
import shutil
import subprocess
from pathlib import Path

from flask import current_app

SCRIPTS = Path(__file__).resolve().parent / "scripts"


def have(*programs):
    return all(shutil.which(p) for p in programs)


def base_env():
    env = dict(os.environ)
    # Services started by systemd or KDE Connect get a minimal environment.
    runtime = env.setdefault("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=%s/bus" % runtime)
    return env


def run(cmd, timeout=30, env=None, stdin=None):
    """Run a command (a list, never a shell string). Returns {ok, code, output}."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=env or base_env(), input=stdin)
        out = (r.stdout + r.stderr).strip()
        return {"ok": r.returncode == 0, "code": r.returncode, "output": out}
    except FileNotFoundError:
        return {"ok": False, "code": 127, "output": "%s is not installed" % cmd[0]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": 124, "output": "Timed out after %d seconds" % timeout}


def script(name, *args, timeout=120):
    """Run one of linkdeck/scripts with the current settings in its environment."""
    env = base_env()
    env.update(current_app.config["LINKDECK"].env())
    env["LINKDECK_NOTIFY"] = "0"      # the result is shown on the page, no need to ping the phone
    return run([str(SCRIPTS / name), *args], timeout=timeout, env=env)
