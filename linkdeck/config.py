"""Settings for LinkDeck.

One flat KEY=value file (shell syntax) holds every setting, so the Python app,
the bash helpers in linkdeck/scripts and systemd's EnvironmentFile= can all read
the same thing. Variables already set in the environment win over the file.
"""
import os
import secrets
from pathlib import Path

DEFAULTS = {
    "LINKDECK_HOST": "127.0.0.1",
    "LINKDECK_PORT": "8800",
    "LINKDECK_SHARED": "~/Shared",          # folder the Files and Studio tools work in
    "LINKDECK_PHONE_NAME": "Phone",
    "LINKDECK_KDE_ID": "",                  # kdeconnect-cli --list-devices
    "LINKDECK_BT_MAC": "",                  # phone's Bluetooth address
    "LINKDECK_PHONE_IP": "",                # phone's Tailscale (or LAN) address, for adb
    "LINKDECK_WEBCAM": "/dev/video0",
    "LINKDECK_WEBCAM_MIC": "",              # PulseAudio/PipeWire source name; empty = default
    "LINKDECK_TALK_PORT": "8790",
    "LINKDECK_OWNER": "",                   # Tailscale login allowed in without a password
    "LINKDECK_CLAUDE_DIR": "~",             # folder Claude Code runs in
    "LINKDECK_CLAUDE_MODE": "default",      # claude --permission-mode
    "LINKDECK_VOICE_PYTHON": "",            # python that has faster-whisper, if not this one
    "LINKDECK_VOICE_MODEL": "base.en",
    "LINKDECK_OBSERVATORY_URL": "http://127.0.0.1:8765",   # Observatory for Syncthing, on this machine
    "LINKDECK_MESH_NICKNAME": "",           # name shown to others on the Bluetooth mesh; empty = anonXXXX
    "LINKDECK_DNANALYZER_DIR": "",          # copy of DNAnalyzer for the DNA tool; empty = ~/.local/share/linkdeck/dnanalyzer
}


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "linkdeck"


def data_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / "linkdeck"


def config_file():
    return Path(os.environ.get("LINKDECK_CONFIG") or config_dir() / "linkdeck.env")


def parse_env(text):
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        out[key] = value
    return out


class Config(dict):
    """Settings by short lower-case name: cfg["shared"], cfg["kde_id"], ..."""

    def path(self, key):
        return Path(os.path.expanduser(self[key]))

    def env(self):
        """The settings as LINKDECK_* variables, for helper scripts."""
        return {"LINKDECK_" + k.upper(): str(v) for k, v in self.items()}


def load():
    values = dict(DEFAULTS)
    f = config_file()
    if f.is_file():
        values.update({k: v for k, v in parse_env(f.read_text()).items() if k in DEFAULTS})
    values.update({k: v for k, v in os.environ.items() if k in DEFAULTS})
    cfg = Config({k.removeprefix("LINKDECK_").lower(): v for k, v in values.items()})
    for key in ("shared", "claude_dir", "voice_python", "dnanalyzer_dir"):
        if cfg[key]:
            cfg[key] = os.path.expanduser(cfg[key])
    cfg["port"] = int(cfg["port"])
    return cfg


def _secret(name, nbytes):
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    if not f.exists():
        f.touch(mode=0o600)
        f.write_text(secrets.token_urlsafe(nbytes))
    return f.read_text().strip()


def password():
    """Login password; generated on first run and kept in ~/.config/linkdeck/password."""
    return os.environ.get("LINKDECK_PASSWORD") or _secret("password", 18)


def session_key():
    return _secret("session-key", 32)
